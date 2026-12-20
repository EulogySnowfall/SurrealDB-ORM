from __future__ import annotations

import contextlib
import copy
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Collection, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, Generic, Literal, Self, TypeVar, cast

from pydantic_core import ValidationError

from . import BaseSurrealModel, SurrealDBConnectionManager
from .aggregations import Aggregation
from .constants import ELEMENT_LOOKUPS, LOOKUP_OPERATORS, like_to_regex
from .enum import OrderBy
from .geo import GeoDistance
from .graph import (
    ARROWS,
    MAX_GRAPH_DEPTH,
    MAX_PATH_DEPTH,
    GraphDirection,
    GraphWalk,
    as_path,
    check_direction,
    check_filter,
    check_include_source,
    coerce_edge_value,
    edge_table_name,
    render_range,
    rid_key,
    to_graph_record,
)
from .paths import FieldPath, _FieldStep, _IndexStep, _PickStep, _WhereStep
from .prefetch import Prefetch
from .q import Q, check_element_lookup, q_has_condition, subquery_in_element_condition_message
from .search import SearchHighlight, SearchScore
from .subquery import Subquery
from .utils import (
    SAFE_IDENTIFIER_RE as _SAFE_IDENTIFIER_RE,
)
from .utils import (
    format_thing,
    is_declared_variable_reference,
    parse_filter_key,
    parse_record_id,
    remove_quotes_for_variables,
    require_int,
    validate_field_path,
    validate_filter_condition,
    validate_identifier,
)

if TYPE_CHECKING:
    from surreal_sdk.jsonl import ImportReport, JsonlDestination, JsonlSource
    from surreal_sdk.streaming.live_select import ReconnectCallback

    from .cache import ConnectionIdentity
    from .live import ChangeModelStream, LiveModelStream

import logging

from surreal_sdk.protocol.cbor import RecordId
from surreal_sdk.utils import _record_reference_table

from .model_base import SurrealDbError, _raise_on_statement_error, _to_file_ref, _to_record_link

logger = logging.getLogger(__name__)

# Element lookups whose rendering is one parenthesized group, so a negation
# goes in front of it (``NOT (type::is_array(F) AND …)``) rather than around it.
_GROUPED_ELEMENT_LOOKUPS = frozenset({"any", "all"})


def _prefetched_record_table(node: Any) -> str | None:
    """The table of the record a prefetch row read (``{"out": {"id": ...}}``), else ``None``.

    A ``RecordId`` (CBOR) gives its table; a ``table:id`` string (``protocol="json"``)
    is read as the SDK reads the table of a record reference. Anything else, a
    dangling edge whose ``out`` is ``NONE`` included, is ``None``: the cached
    read then cannot name every table it depends on.
    """
    target = node.get("out") if isinstance(node, dict) else None
    record_id = target.get("id") if isinstance(target, dict) else None
    if isinstance(record_id, RecordId):
        return record_id.table
    if isinstance(record_id, str):
        return _record_reference_table(record_id)
    return None


def _cache_fingerprint(value: Any) -> Any:
    """Turn a bound value into JSON data that tells apart every value the server would.

    ``QueryCache.make_key()`` writes a value JSON cannot hold with ``str()``,
    which reads ``"t:1"``, ``RecordId("t", "1")`` and ``RecordId("t", 1)`` the
    same way, and ``Decimal("1")`` like ``"1"``. Here ``None``, ``bool``,
    ``int``, ``float`` and ``str`` (exact types, which JSON already tells
    apart) stay as they are; a list, tuple or dict becomes a list tagged with
    its kind; anything else becomes ``["repr", <type>, repr(value)]``. A value
    whose ``repr()`` holds its address only costs a cache miss.
    """
    if value is None or type(value) in (bool, int, float, str):
        return value
    if type(value) in (list, tuple):
        return [type(value).__name__, [_cache_fingerprint(item) for item in value]]
    if type(value) is dict:
        return ["dict", [[_cache_fingerprint(k), _cache_fingerprint(v)] for k, v in value.items()]]
    kind = type(value)
    return ["repr", f"{kind.__module__}.{kind.__qualname__}", repr(value)]


def _is_element_group(children: list[Q | tuple[str, str, Any]]) -> bool:
    """Whether ``children`` render to exactly one ``__any`` / ``__all`` leaf (through non-negated ``Q``s)."""
    rendered = [child for child in children if not isinstance(child, Q) or q_has_condition(child)]
    if len(rendered) != 1:
        return False
    child = rendered[0]
    if isinstance(child, Q):
        return not child.negated and _is_element_group(child.children)
    return child[1] in _GROUPED_ELEMENT_LOOKUPS


T = TypeVar("T", bound="BaseSurrealModel")


class QuerySet(Generic[T]):
    """
    A class used to build, execute, and manage queries on a SurrealDB table associated with a specific model.

    The `QuerySet` class provides a fluent interface to construct complex queries using method chaining.
    It supports selecting specific fields, filtering results, ordering, limiting, and offsetting the results.
    Additionally, it allows executing custom queries and managing table-level operations such as deletion.

    Example:
        ```python
        queryset = QuerySet(UserModel)
        users = await queryset.filter(age__gt=21).order_by('name').limit(10).all()
        ```
    """

    def __init__(self, model: type[T]) -> None:
        """
        Initialize the QuerySet with a specific model.

        This constructor sets up the initial state of the QuerySet, including the model it operates on,
        default filters, selected fields, and other query parameters.

        Args:
            model (type[BaseSurrealModel]): The model class associated with the table. This model should
                inherit from `BaseSurrealModel` and define the table name either via a `_table_name` attribute
                or by defaulting to the class name.

        Attributes:
            model (type[BaseSurrealModel]): The model class associated with the table.
            _filters (list[tuple[str, str, Any]]): A list of filter conditions as tuples of (field, lookup, value).
            select_item (list[str]): A list of field names to be selected in the query.
            _limit (int | None): The maximum number of records to retrieve.
            _offset (int | None): The number of records to skip before starting to return records.
            _order_by (str | None): The field and direction to order the results by.
            _first_by_id (bool): Set by ``first()``: order by ``id`` when no other ordering is set.
            _model_table (str): The name of the table in SurrealDB.
            _variables (dict): A dictionary of variables to be used in the query.
        """
        self.model = model
        self._filters: list[tuple[str, str, Any]] = []
        self._q_filters: list[Q] = []
        self.select_item: list[str] = []
        self._limit: int | None = None
        self._offset: int | None = None
        self._order_by: str | None = None
        # Set by first(): ORDER BY id when no other ordering is set.
        self._first_by_id: bool = False
        self._model_table: str = model.get_table_name()
        self._variables: dict[str, Any] = {}
        # Names passed to .variables(), kept apart from _variables: compiling
        # the query writes the ORM's own bindings ($_fN, $_knn_vec, ...) into
        # _variables, and those must never make a "$name" value a reference.
        self._declared_variables: frozenset[str] = frozenset()
        self._group_by_fields: list[str] = []
        self._annotations: dict[str, Aggregation | Subquery | SearchScore | SearchHighlight | GeoDistance | FieldPath] = {}
        # Vector similarity search (KNN)
        self._knn_field: str | None = None
        self._knn_vector: list[float] | None = None
        self._knn_limit: int | None = None
        self._knn_ef: int | None = None
        # Full-text search
        self._search_fields: list[tuple[str, str, int]] = []  # (field, query, ref_index)
        # Geo proximity filter
        self._geo_field: str | None = None
        self._geo_point: tuple[float, float] | None = None
        self._geo_max_distance: float | None = None
        # Relation query options
        self._select_related: list[str] = []
        self._prefetch_related: list[str | Prefetch] = []
        self._fetch_fields: list[str] = []
        self._traversal_path: str | None = None
        # Cache
        self._cache_ttl: int | None = None
        # Recursive graph traversal (reachable_from): replaces the FROM source
        self._graph: GraphWalk | None = None

    def select(self, *fields: str) -> Self:
        """
        Specify the fields to retrieve in the query.

        By default, all fields are selected (`SELECT *`). This method allows you to specify
        a subset of fields to be retrieved, which can improve performance by fetching only necessary data.

        Each argument is a SurrealQL expression, not just a field name
        (``"count()"``, ``"name AS label"``, ``"address.city"``), and is rendered
        into the query exactly as written, without validation or escaping. Never
        build these arguments from end-user input; map user choices to a fixed
        set of field names instead.

        Args:
            *fields (str): Variable length argument list of SurrealQL expressions
                (usually field names) to select, rendered as written.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example:
            ```python
            queryset.select('id', 'name', 'email')
            ```
        """
        # Store the list of fields to retrieve
        self.select_item = list(fields)
        return self

    def variables(self, **kwargs: Any) -> Self:
        """
        Set variables for the query.

        A filter value that is exactly ``$name`` refers to the variable ``name``
        declared here. Any other value, including ``$name`` for a name that is not
        declared, is bound as a parameter and compared as data.

        The declared variables are sent with every query built from this
        QuerySet, including when it is the inner QuerySet of a ``Subquery`` or
        the ``queryset`` of a ``Prefetch``.

        Names starting with ``_`` are reserved: every binding the ORM writes
        while compiling a query starts with ``_`` (``$_f0``, ``$_sq0``,
        ``$_knn_vec``, ...), and a declared variable of the same name would be
        overwritten by it.

        Args:
            **kwargs (Any): Arbitrary keyword arguments representing variable names and their corresponding values.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Raises:
            ValueError: If a name starts with ``_``. Nothing is stored then.

        Example:
            ```python
            queryset.filter(status='$status').variables(status='active')
            ```
        """
        for key in kwargs:
            if key.startswith("_"):
                raise ValueError(f"Variable names starting with '_' are reserved for the ORM's own bindings: {key!r}")
        self._variables = {key: value for key, value in kwargs.items()}
        self._declared_variables = frozenset(kwargs)
        return self

    def filter(self, *args: Q, **kwargs: Any) -> Self:
        """
        Add filter conditions to the query.

        This method allows adding one or multiple filter conditions to narrow down the query results.
        Accepts both Q objects (for complex OR/NOT logic) and keyword arguments (for simple AND conditions).

        Supported lookup types include:
            - exact, gt, gte, lt, lte, in, not_in
            - like, ilike, contains, icontains, not_contains
            - containsall, containsany
            - startswith, istartswith, endswith, iendswith
            - match, regex, iregex, isnull
            - any, all, none: element filters on an array field; the value is a ``Q``
              evaluated against each element (``items__any=Q(qty__gt=2)``), where the
              key ``this`` is the element itself (``tags__any=Q(this__startswith="x")``)

        Args:
            *args (Q): Q objects for complex query expressions (OR, NOT).
            **kwargs (Any): Keyword arguments representing filter conditions. The key should be in the format
                ``field__lookup`` (e.g., ``age__gt=30``). If no lookup is provided, ``exact`` is assumed.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example:
            ```python
            # Simple AND filters
            queryset.filter(age__gt=21, status='active')

            # OR with Q objects
            from surreal_orm import Q
            queryset.filter(Q(name__contains="alice") | Q(email__contains="alice"))

            # Mixed: Q objects AND keyword filters
            queryset.filter(
                Q(name__contains=search) | Q(email__contains=search),
                role="admin",
            )

            # Element filters: at least one / every / no element matches
            queryset.filter(items__any=Q(qty__gt=2))
            queryset.filter(items__all=Q(qty__gte=1))
            queryset.filter(items__none=Q(sku="discontinued"))
            ```

        Raises:
            TypeError: If a positional argument is not a ``Q``, an element
                lookup's value is not a ``Q``, or an element condition holds a
                ``Subquery`` value.
            ValueError: If a key is not a valid filter key, or an element
                lookup's ``Q`` holds no condition.
        """
        for arg in args:
            if isinstance(arg, Q):
                self._q_filters.append(arg)
            else:
                raise TypeError(f"filter() positional arguments must be Q objects, got {type(arg).__name__!r}.")
        for key, value in kwargs.items():
            field_name, lookup = self._parse_lookup(key)
            check_element_lookup(field_name, lookup, value)
            self._filters.append((field_name, lookup, value))
        return self

    def _parse_lookup(self, key: str) -> tuple[str, str]:
        """
        Parse the lookup type from the filter key.

        This helper method splits the filter key into the field name and the lookup type.
        If no lookup type is specified, it defaults to `exact`.

        Args:
            key (str): The filter key in the format `field__lookup` or just `field`.

        Returns:
            tuple[str, str]: A tuple containing the field name and the lookup type.

        Raises:
            ValueError: If the field part is not a field name or a dotted path
                of field names, or the lookup is unknown
                (see :func:`~surreal_orm.utils.parse_filter_key`).

        Example:
            ```python
            _parse_lookup('age__gt')  # Returns ('age', 'gt')
            _parse_lookup('status')    # Returns ('status', 'exact')
            _parse_lookup('address.city__startswith')  # Returns ('address.city', 'startswith')
            ```
        """
        return parse_filter_key(key)

    def limit(self, value: int) -> Self:
        """
        Set a limit on the number of results to retrieve.

        This method restricts the number of records returned by the query, which is useful for pagination
        or when only a subset of results is needed.

        Args:
            value (int): The maximum number of records to retrieve (``>= 0``).

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Raises:
            TypeError: If ``value`` is not an ``int`` (``bool`` included).
            ValueError: If ``value`` is negative.

        Example:
            ```python
            queryset.limit(10)
            ```
        """
        self._limit = require_int("limit", value, minimum=0)
        return self

    def offset(self, value: int) -> Self:
        """
        Set an offset for the results.

        This method skips a specified number of records before starting to return records.
        It is commonly used in conjunction with `limit` for pagination purposes.

        Args:
            value (int): The number of records to skip (``>= 0``).

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Raises:
            TypeError: If ``value`` is not an ``int`` (``bool`` included).
            ValueError: If ``value`` is negative.

        Example:
            ```python
            queryset.offset(20)
            ```
        """
        self._offset = require_int("offset", value, minimum=0)
        return self

    def order_by(self, field_name: str, order_type: OrderBy = OrderBy.ASC) -> Self:
        """
        Set the field and direction to order the results by.

        This method allows sorting the query results based on a specified field and direction
        (ascending or descending). Supports Django-style ``-field`` prefix for descending order.

        Args:
            field_name (str): The name of the field to sort by. Prefix with ``-`` for descending
                order (e.g., ``"-created_at"``).
            order_type (OrderBy, optional): The direction to sort by. Defaults to `OrderBy.ASC`.
                Ignored when ``field_name`` starts with ``-``.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example:
            ```python
            queryset.order_by('name', OrderBy.DESC)
            queryset.order_by('-created_at')  # Django-style descending
            ```
        """
        if field_name.startswith("-"):
            field_name = field_name[1:]
            order_type = OrderBy.DESC
        validate_identifier(field_name, "order_by field")
        self._order_by = f"{field_name} {order_type}"
        return self

    def values(self, *fields: str) -> Self:
        """
        Specify the fields to group by for aggregation queries.

        This method is used in conjunction with `annotate()` to perform GROUP BY operations.
        The specified fields become the grouping keys, and aggregation functions are applied
        to each group.

        Args:
            *fields (str): Variable length argument list of field names to group by.
                Each one is a field name or a dotted path into a nested object.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Raises:
            ValueError: If a name is not a field name or a dotted path of field names.

        Example:
            ```python
            # Group orders by status and calculate statistics
            stats = await Order.objects().values("status").annotate(
                count=Count(),
                total=Sum("amount"),
            )
            # Result: [{"status": "paid", "count": 42, "total": 5000}, ...]
            ```
        """
        for field in fields:
            validate_field_path(field, "values() field")
        self._group_by_fields = list(fields)
        return self

    def annotate(
        self,
        **aggregations: (Aggregation | Subquery | SearchScore | SearchHighlight | GeoDistance | FieldPath),
    ) -> Self:
        """
        Add aggregation functions, subqueries, search annotations, geo distances or nested paths.

        This method is used in conjunction with `values()` to perform GROUP BY operations,
        with `search()` / `similar_to()` to add relevance scores and highlights,
        or with `nearby()` to add distance annotations.

        Each keyword argument should be an Aggregation instance (Count, Sum, Avg, Min, Max),
        a Subquery instance, a SearchScore, a SearchHighlight, a GeoDistance or a FieldPath.

        A ``FieldPath`` is a row annotation: its value is computed per record
        (``SELECT *, <path> AS <alias>``) and attached to each model instance
        returned by ``exec()`` / ``first()`` / ``get()``, as the raw decoded
        value (dicts, lists, ``RecordId``...). A missing, ``NONE`` or ``NULL``
        value anywhere on the path gives ``None``. ``order_by("<alias>")``
        orders by it.

        Args:
            **aggregations: Keyword arguments where keys are alias names and values are
                Aggregation, Subquery, SearchScore, SearchHighlight, GeoDistance or FieldPath instances.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example:
            ```python
            from surreal_orm.aggregations import Count, Sum, Avg
            from surreal_orm import Subquery, SearchScore, SearchHighlight

            # Calculate statistics per status
            stats = await Order.objects().values("status").annotate(
                count=Count(),
                total=Sum("amount"),
                avg_amount=Avg("amount"),
            )

            # Search with BM25 scoring and highlighting
            results = await Post.objects().search(title="quantum").annotate(
                relevance=SearchScore(0),
                snippet=SearchHighlight("<b>", "</b>", 0),
            ).exec()

            # Nested paths: element filters, indexes, destructuring
            orders = await Order.objects().annotate(
                big_items=FieldPath("items").where(qty__gt=1).pick("sku", total="price"),
                first_sku=FieldPath("items").field("sku").first(),
            ).exec()
            orders[0].big_items  # [{"sku": "b", "total": 3}, ...]
            ```

        Raises:
            ValueError: If an alias is not an identifier (letters, digits and
                underscores, starting with a letter or underscore). Aliases are
                written into the query as ``... AS <alias>``, so they are checked
                here, before the queryset changes. Also if a ``FieldPath``
                annotation is mixed with ``Aggregation`` / ``Subquery`` ones, or
                its alias is ``id``, a field (or field alias) of the model or
                an attribute of the model class: the column would replace that
                field in the result, and attaching the value would shadow a
                method on the instance.
        """
        for alias in aggregations:
            validate_identifier(alias, "annotation alias")
        path_aliases = [alias for alias, value in aggregations.items() if isinstance(value, FieldPath)]
        if path_aliases:
            if any(isinstance(value, (Aggregation, Subquery)) for value in aggregations.values()):
                raise ValueError(
                    "FieldPath annotations cannot be combined with Aggregation or Subquery annotations "
                    "(GROUP BY queries); run them as separate queries."
                )
            taken = self._model_names()
            for alias in path_aliases:
                if alias in taken or hasattr(self.model, alias):
                    raise ValueError(
                        f"Annotation alias {alias!r} clashes with {self.model.__name__} (the record id, a field, a "
                        "field alias or an attribute of the model); a FieldPath annotation needs a name of its own."
                    )
        self._annotations = aggregations
        return self

    def _model_names(self) -> set[str]:
        """``id``, the model's field names and their aliases: names a row annotation must not take."""
        names = {"id"}
        for name, info in self.model.model_fields.items():
            names.add(name)
            for alias in (info.alias, info.validation_alias, info.serialization_alias):
                if isinstance(alias, str):
                    names.add(alias)
        return names

    def _path_annotations(self) -> list[tuple[str, FieldPath]]:
        """The ``FieldPath`` annotations, in ``annotate()`` order."""
        return [(alias, value) for alias, value in self._annotations.items() if isinstance(value, FieldPath)]

    # ==================== Relation Query Methods ====================

    def select_related(self, *relations: str) -> Self:
        """
        Eagerly load related objects using SurrealDB's FETCH clause.

        The specified relation names are appended to the ``FETCH`` clause
        of the compiled query, causing SurrealDB to resolve record links
        inline and return the full referenced records instead of bare IDs.

        .. note::

            Like :meth:`fetch`, this only takes effect when the query is
            executed via :meth:`exec` or :meth:`first`.  The :meth:`all`
            and :meth:`get` shortcuts use the SDK ``select()`` directly
            and will not apply FETCH.

        Args:
            *relations: Names of relations to load eagerly.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example::

            # Load posts with their authors resolved inline
            posts = await Post.objects().select_related("author").exec()
            for post in posts:
                print(post.author.name)  # Full record, not just an ID

        Raises:
            ValueError: If any relation name is not a valid SurrealQL identifier.
        """
        for r in relations:
            if not _SAFE_IDENTIFIER_RE.fullmatch(r):
                raise ValueError(
                    f"Invalid FETCH target: {r!r}. "
                    "Only valid SurrealQL identifiers are allowed "
                    "(letters, digits, underscores; must start with a letter or underscore)."
                )
        self._select_related = list(relations)
        return self

    def prefetch_related(self, *relations: str | Prefetch) -> Self:
        """
        Prefetch related objects using separate optimized queries.

        This method reduces N+1 query problems by fetching related objects
        in batches after the main query completes.  Each argument can be a
        plain relation name (string) or a ``Prefetch`` object for fine-grained
        control over the queryset and target attribute.

        After ``exec()``, each parent instance will have the prefetched list
        attached as an attribute (the relation name or ``Prefetch.to_attr``).

        Args:
            *relations: Relation names or ``Prefetch`` objects.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example::

            # Simple string prefetch
            users = await User.objects().prefetch_related("posts").exec()

            # Prefetch with custom queryset
            from surreal_orm import Prefetch

            users = await User.objects().prefetch_related(
                Prefetch("posts", queryset=Post.objects().filter(published=True)),
            ).exec()
        """
        self._prefetch_related = list(relations)
        self._reject_graph_prefetch()
        return self

    def fetch(self, *fields: str) -> Self:
        """
        Add a FETCH clause to resolve record links inline.

        SurrealDB's ``FETCH`` clause replaces record link values with the
        actual referenced records in a single query, avoiding N+1 problems.

        .. note::

            FETCH is only applied when the query is executed via
            :meth:`exec` or :meth:`first` (which use ``_compile_query()``).
            The :meth:`all` and :meth:`get` shortcuts bypass the compiled
            query and call the SDK ``select()`` directly, so FETCH will
            have no effect there.

        Args:
            *fields: Field names or relation edge names to fetch.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example::

            # Resolve the 'author' record link inline
            posts = await Post.objects().fetch("author").exec()
            # Each post['author'] is the full record, not just a record ID

            # Multiple fields
            orders = await Order.objects().fetch("customer", "items").exec()

        Raises:
            ValueError: If any field name is not a valid SurrealQL identifier.
        """
        for f in fields:
            if not _SAFE_IDENTIFIER_RE.fullmatch(f):
                raise ValueError(
                    f"Invalid FETCH target: {f!r}. "
                    "Only valid SurrealQL identifiers are allowed "
                    "(letters, digits, underscores; must start with a letter or underscore)."
                )
        self._fetch_fields = list(fields)
        return self

    def cache(self, ttl: int | None = None) -> Self:
        """
        Enable caching for this query.

        When the query is executed via :meth:`exec`, the compiled query and
        variables are hashed to produce a cache key.  If a cached result
        exists and has not expired, it is returned without hitting the
        database.  Otherwise the result is stored for future calls.

        Args:
            ttl: Time-to-live in seconds.  If ``None``, the global default
                from ``QueryCache.configure()`` is used.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example::

            # Cache for 30 seconds
            users = await User.objects().filter(role="admin").cache(ttl=30).exec()

            # Cache with default TTL
            users = await User.objects().cache().exec()
        """
        from .cache import QueryCache

        if not QueryCache._enabled:
            logger.warning("QueryCache is disabled — .cache() has no effect")
        # Writes must reach the cache even if configure() was never called.
        QueryCache._connect_signals()
        self._cache_ttl = ttl if ttl is not None else QueryCache._default_ttl
        return self

    def similar_to(
        self,
        field: str,
        vector: list[float],
        limit: int = 10,
        *,
        ef: int | None = None,
    ) -> Self:
        """
        Find records by vector similarity using SurrealDB's KNN operator.

        Requires an HNSW vector index on the target field.  The
        query uses the ``<|N|>`` (or ``<|N, EF|>``) operator to perform
        nearest-neighbour search.

        Results are automatically ordered by distance (ascending) and
        include a ``_knn_distance`` attribute on each returned model
        instance.

        Args:
            field: Name of the vector field (e.g., ``"embedding"``).
            vector: Query vector as a list of floats.
            limit: Maximum number of nearest neighbours (K, ``>= 1``). Defaults to 10.
            ef: Optional HNSW search-time ``ef`` parameter for recall tuning (``>= 0``).

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Raises:
            ValueError: If ``field`` is not a valid identifier, or ``limit``/``ef``
                is below its minimum.
            TypeError: If ``limit`` or ``ef`` is not an ``int`` (``bool`` included).

        Example::

            docs = await Document.objects().similar_to(
                "embedding", query_vector, limit=5,
            ).exec()
            for doc in docs:
                print(doc.title, doc._knn_distance)
        """
        if not _SAFE_IDENTIFIER_RE.fullmatch(field):
            raise ValueError(f"Invalid field name for similar_to(): {field!r}")
        knn_limit = require_int("limit", limit, minimum=1)
        knn_ef = None if ef is None else require_int("ef", ef, minimum=0)
        self._knn_field = field
        self._knn_vector = vector
        self._knn_limit = knn_limit
        self._knn_ef = knn_ef
        return self

    def search(self, **field_queries: str) -> Self:
        """
        Perform full-text search on indexed fields.

        Each keyword argument maps a field name to a search query string.
        The field must have a ``FULLTEXT ANALYZER`` index with BM25 scoring
        in SurrealDB.

        Each field gets a unique match-reference index (``@0@``, ``@1@``,
        etc.) that can be referenced in ``SearchScore`` and
        ``SearchHighlight`` annotations.

        Args:
            **field_queries: Keyword arguments mapping field names to
                search query strings.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example::

            # Single field
            posts = await Post.objects().search(title="quantum physics").exec()

            # Multi-field with scoring
            from surreal_orm import SearchScore

            posts = await Post.objects().search(
                title="quantum", body="physics",
            ).annotate(
                title_score=SearchScore(0),
                body_score=SearchScore(1),
            ).exec()
        """
        ref = len(self._search_fields)
        for field_name, query_text in field_queries.items():
            if not _SAFE_IDENTIFIER_RE.fullmatch(field_name):
                raise ValueError(f"Invalid field name for search(): {field_name!r}")
            self._search_fields.append((field_name, query_text, ref))
            ref += 1
        return self

    def nearby(
        self,
        field: str,
        point: tuple[float, float],
        max_distance: float,
    ) -> Self:
        """
        Filter by geographic proximity.

        Generates ``WHERE geo::distance(field, (lon, lat)) <= max_distance``.

        Args:
            field: Name of the geometry field.
            point: Reference point as ``(longitude, latitude)`` tuple (GeoJSON order).
            max_distance: Maximum distance in metres.

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example::

            restaurants = await Restaurant.objects().nearby(
                "location", (-73.98, 40.74), max_distance=5000,
            ).exec()
        """
        if not _SAFE_IDENTIFIER_RE.fullmatch(field):
            raise ValueError(f"Invalid field name for nearby(): {field!r}")
        if not isinstance(point, (tuple, list)) or len(point) != 2 or not all(isinstance(c, (int, float)) for c in point):
            raise TypeError(f"point must be a (longitude, latitude) tuple of numbers, got {point!r}")
        if not isinstance(max_distance, (int, float)):
            raise TypeError(f"max_distance must be a number, got {type(max_distance).__name__!r}")
        self._geo_field = field
        self._geo_point = point
        self._geo_max_distance = max_distance
        return self

    async def hybrid_search(
        self,
        *,
        vector_field: str,
        vector: list[float],
        vector_limit: int = 20,
        text_field: str,
        text_query: str,
        text_limit: int = 20,
        rrf_k: int = 60,
        ef: int = 100,
    ) -> list[dict[str, Any]]:
        """
        Combine vector similarity and full-text search using Reciprocal Rank Fusion.

        Executes two sub-queries (KNN + FTS) and merges the results using
        ``search::rrf()`` for balanced ranking.

        .. note::

            This is a terminal method — it executes the query and returns
            results as dictionaries (not model instances), since the result
            set is a custom projection.

        Args:
            vector_field: Name of the vector field.
            vector: Query vector.
            vector_limit: KNN limit (K neighbours, ``>= 1``).
            text_field: Name of the FTS field.
            text_query: Search query string.
            text_limit: Number of FTS results to consider (``>= 1``).
            rrf_k: Reciprocal Rank Fusion constant (default 60, ``>= 1``).
            ef: HNSW search effort (default 100, ``>= 0``).

        Returns:
            list[dict]: Results ordered by combined RRF score.

        Raises:
            ValueError: If a field name is not a valid identifier, or an integer
                argument is below its minimum.
            TypeError: If ``vector_limit``, ``text_limit``, ``rrf_k`` or ``ef`` is
                not an ``int`` (``bool`` included).

        Example::

            results = await Document.objects().hybrid_search(
                vector_field="embedding",
                vector=query_vec,
                vector_limit=10,
                text_field="content",
                text_query="quantum computing",
                text_limit=10,
            )
        """
        self._reject_graph("hybrid_search")
        if not _SAFE_IDENTIFIER_RE.fullmatch(vector_field):
            raise ValueError(f"Invalid field name for hybrid_search(): {vector_field!r}")
        if not _SAFE_IDENTIFIER_RE.fullmatch(text_field):
            raise ValueError(f"Invalid field name for hybrid_search(): {text_field!r}")
        vector_limit = require_int("vector_limit", vector_limit, minimum=1)
        text_limit = require_int("text_limit", text_limit, minimum=1)
        rrf_k = require_int("rrf_k", rrf_k, minimum=1)
        ef = require_int("ef", ef, minimum=0)

        # Build a raw query using LET bindings for each sub-query
        table = self._model_table
        variables: dict[str, Any] = {
            "_hybrid_vec": vector,
            "_hybrid_text": text_query,
        }

        query = (
            f"LET $vec_results = (SELECT id, vector::distance::knn() AS _d "
            f"FROM {table} WHERE {vector_field} <|{vector_limit},{ef}|> $_hybrid_vec "
            f"ORDER BY _d);\n"
            f"LET $fts_results = (SELECT id, search::score(0) AS _s "
            f"FROM {table} WHERE {text_field} @0@ $_hybrid_text "
            f"ORDER BY _s DESC LIMIT {text_limit});\n"
            f"SELECT *, "
            f"search::rrf({rrf_k}, $vec_results, $fts_results) AS _rrf_score "
            f"FROM array::union($vec_results.id, $fts_results.id) "
            f"ORDER BY _rrf_score DESC;"
        )

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        result = await client.query(remove_quotes_for_variables(query), variables)
        return result.all_records

    # ==================== Recursive graph traversal ====================

    def reachable_from(
        self,
        source: BaseSurrealModel | RecordId | str,
        edge: str | type[BaseSurrealModel],
        *,
        max_depth: int | None = None,
        min_depth: int = 1,
        direction: GraphDirection = "out",
        node_filter: Q | None = None,
        edge_filter: Q | None = None,
        include_source: bool = False,
    ) -> Self:
        """
        Restrict the QuerySet to the records reachable from *source* over *edge*.

        The records of this QuerySet's table reached by repeating the step
        ``<edge> -> <table>`` between ``min_depth`` and ``max_depth`` times,
        each record once. The traversal becomes the ``FROM`` source of the
        query (SurrealDB's recursive idiom ``{min..max+collect}``), so every
        read clause still applies to the result: ``filter()``, ``Q``,
        ``order_by()``, ``limit()``, ``offset()``, ``select()``, ``fetch()``,
        ``get()``, ``first()``, ``all()``. Calling it again replaces the
        previous traversal.

        ``node_filter`` / ``edge_filter`` prune the walk: a node or an edge that
        fails them is not traversed, so nothing beyond it is reached through
        it. ``filter()`` filters the result. The source is never part of the
        result unless ``include_source=True``, even when a cycle leads back to
        it. Result order is unspecified: use ``order_by()``.

        On an edge, ``in`` and ``out`` are records: ``edge_filter`` values on
        them (lookups ``exact``, ``in``, ``not_in``) are converted to
        ``RecordId`` from a model instance, a ``RecordId`` or a ``"table:id"``
        string, and a bare id is refused. ``in`` is a Python keyword: write
        ``Q(**{"in": alice})`` or ``Q(in__exact=alice)``.

        Bulk writes (``bulk_update()``, ``bulk_delete()``, ``upsert()``,
        ``bulk_upsert()``, ``delete_table()``) refuse a traversal QuerySet, and
        so do the paths that compile from the table and would drop it:
        ``live()``, ``changes()``, ``query()``, ``hybrid_search()``,
        ``graph_query()``, ``similar_to()`` / ``search()`` / ``nearby()`` (at
        compile), ``Subquery(qs)`` and ``Prefetch(queryset=qs)``. ``cache()``
        is refused at ``exec()``: edge writes fire no signal, so nothing would
        invalidate the entry. Each raises ``ValueError`` before any query.

        Args:
            source: The record the walk starts from: a saved model instance,
                a ``RecordId``, a ``"table:id"`` string (read like ``get()``
                reads it) or a bare id of this QuerySet's table. It may belong
                to another table unless ``include_source`` is true.
            edge: The edge table, or a model class whose table is the edge.
            max_depth: Highest number of hops (1-256). ``None`` walks up to the
                server's recursion limit, and the query fails past 256 hops.
            min_depth: Lowest number of hops returned (1-256, default 1).
            direction: ``"out"`` (``->``), ``"in"`` (``<-``) or ``"both"`` (``<->``).
            node_filter: Condition every node walked must meet.
            edge_filter: Condition every edge crossed must meet.
            include_source: Return the source itself too (it must then be a
                record of this QuerySet's table).

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Raises:
            TypeError: An argument of the wrong type (a depth that is not an
                ``int``, a filter that is not a ``Q``, ...).
            ValueError: An invalid depth, direction, edge table or record
                reference, a ``Subquery`` in a step filter, an ``edge_filter``
                value on ``in`` / ``out`` that is not a record, or
                ``include_source=True`` with a source of another table.

        Example::

            friends = await Person.objects().reachable_from(
                alice, "knows", max_depth=3,
            ).filter(active=True).order_by("name").exec()
            # SELECT * FROM $_g_src.{1..3+collect}(->knows->person)
            #   WHERE active = $_f0 AND id != $_g_src ORDER BY name ASC;
        """
        if not isinstance(edge, (str, type)):
            raise TypeError(f"edge must be a table name or a model class, got {type(edge).__name__}")
        for arg, value in (("node_filter", node_filter), ("edge_filter", edge_filter)):
            if value is not None and not isinstance(value, Q):
                raise TypeError(f"{arg} must be a Q object or None, got {type(value).__name__}")
        node_table = self._model_table
        validate_identifier(node_table, "table")
        source_rid = to_graph_record(source, node_table, arg="source")
        check_include_source(source_rid, node_table, bool(include_source))
        edge_table = edge_table_name(edge)
        step_direction = cast(GraphDirection, check_direction(direction, allow_both=True, method="reachable_from"))
        low, high = self._graph_depths(min_depth, max_depth, require_max=False)
        checked_edge_filter = check_filter(edge_filter, arg="edge_filter", edge=True)
        checked_node_filter = check_filter(node_filter, arg="node_filter")
        self._graph = GraphWalk(
            source=source_rid,
            edge=edge_table,
            node_table=node_table,
            direction=step_direction,
            min_depth=low,
            max_depth=high,
            node_filter=checked_node_filter,
            edge_filter=checked_edge_filter,
            include_source=bool(include_source),
        )
        return self

    async def paths_from(
        self,
        source: BaseSurrealModel | RecordId | str,
        edge: str | type[BaseSurrealModel],
        *,
        max_depth: int,
        min_depth: int = 1,
        direction: Literal["out", "in"] = "out",
        node_filter: Q | None = None,
        edge_filter: Q | None = None,
        include_source: bool = True,
    ) -> list[list[T]]:
        """
        Every maximal walk from *source* over *edge*, as lists of records.

        A walk repeats the step ``<edge> -> <table>`` until ``max_depth`` or a
        dead end; walks shorter than ``min_depth`` are dropped. Each path lists
        the records in walk order, the source first unless
        ``include_source=False``. Cycles are not cut: the same record may
        appear in several paths and several times in one path (each
        occurrence is the same instance). The order of the paths is
        unspecified.

        One batch is sent: SurrealDB's ``{min..max+path}`` idiom returns the
        walks as record ids, and the distinct records are selected alongside.
        A path holding a record that is not returned (e.g. one the session
        may not select) is dropped, and one warning names how many were.

        **Cost:** the number of paths grows with the branching factor to the
        power of ``max_depth``, cycles included (two out-edges per node give
        about ``2 ** max_depth`` paths). Keep ``max_depth`` small on dense or
        cyclic graphs, and never pass an unvalidated request parameter as
        ``max_depth``: use an application constant. The cap of
        ``MAX_PATH_DEPTH`` (32) only stops an accidental large depth; it is
        not a resource limit.

        This method runs on a bare QuerySet: constrain the walk with
        ``node_filter`` / ``edge_filter``, not ``filter()``, ``order_by()``,
        ``limit()`` or another read clause (``.variables()`` is allowed, for
        ``$name`` references in the step filters).

        Args:
            source: The record the walks start from: a saved model instance,
                a ``RecordId``, a ``"table:id"`` string or a bare id of this
                QuerySet's table. A record of another table needs
                ``include_source=False``.
            edge: The edge table, or a model class whose table is the edge.
            max_depth: Highest number of hops (1-32), required.
            min_depth: Shortest walk returned, in hops (1-32, default 1).
            direction: ``"out"`` (``->``) or ``"in"`` (``<-``). ``"both"`` is
                refused: each ``<->`` step also returns the record it starts
                from.
            node_filter: Condition every node walked must meet.
            edge_filter: Condition every edge crossed must meet (``in`` /
                ``out`` values are converted to ``RecordId`` as in
                :meth:`reachable_from`).
            include_source: Put the source first in every path (default).

        Returns:
            list[list[T]]: The paths, each a list of model instances.

        Raises:
            TypeError: An argument of the wrong type (``max_depth=None``
                included).
            ValueError: An invalid depth (above 32 included), direction, edge
                table, record reference or step filter; ``include_source=True``
                with a source of another table; a QuerySet carrying a read
                clause.
            QueryError: The server rejected the batch.
            pydantic.ValidationError: A record of a path does not validate
                against the model.

        Example::

            paths = await Person.objects().paths_from(alice, "knows", max_depth=3)
            for path in paths:
                print(" -> ".join(p.name for p in path))
            # LET $_g_paths = $_g_src.{1..3+path+inclusive}(->knows->person);
            # RETURN { paths: $_g_paths, nodes: (SELECT * FROM
            #   array::distinct(array::flatten($_g_paths ?? []))) };
        """
        from .debug import _elapsed_ms, _log_query, _start_timer

        if not isinstance(edge, (str, type)):
            raise TypeError(f"edge must be a table name or a model class, got {type(edge).__name__}")
        for arg, value in (("node_filter", node_filter), ("edge_filter", edge_filter)):
            if value is not None and not isinstance(value, Q):
                raise TypeError(f"{arg} must be a Q object or None, got {type(value).__name__}")
        node_table = self._model_table
        validate_identifier(node_table, "table")
        source_rid = to_graph_record(source, node_table, arg="source")
        check_include_source(source_rid, node_table, bool(include_source))
        edge_table = edge_table_name(edge)
        step_direction = cast(GraphDirection, check_direction(direction, allow_both=False, method="paths_from"))
        low, high = self._graph_depths(min_depth, max_depth, require_max=True, cap=MAX_PATH_DEPTH, method="paths_from")
        checked_edge_filter = check_filter(edge_filter, arg="edge_filter", edge=True)
        checked_node_filter = check_filter(node_filter, arg="node_filter")
        self._reject_read_clauses("paths_from")
        walk = GraphWalk(
            source=source_rid,
            edge=edge_table,
            node_table=node_table,
            direction=step_direction,
            min_depth=low,
            max_depth=high,
            node_filter=checked_node_filter,
            edge_filter=checked_edge_filter,
            include_source=bool(include_source),
        )

        variables: dict[str, Any] = {**self._variables, "_g_src": source_rid}
        step = self._render_graph_step(walk, variables)
        instructions = "+path+inclusive" if walk.include_source else "+path"
        query = remove_quotes_for_variables(
            f"LET $_g_paths = $_g_src.{{{render_range(low, high)}{instructions}}}{step}; "
            "RETURN { paths: $_g_paths, nodes: (SELECT * FROM array::distinct(array::flatten($_g_paths ?? []))) };"
        )

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        start = _start_timer()
        result = await client.query(query, variables)
        _log_query(query, variables, _elapsed_ms(start))
        _raise_on_statement_error(result, query)

        payload = result.results[-1].result if result.results else None
        if not isinstance(payload, dict):
            return []
        nodes: dict[tuple[str, str], T] = {}
        for record in payload.get("nodes") or []:
            if isinstance(record, dict) and isinstance(record.get("id"), RecordId):
                nodes[rid_key(record["id"])] = cast(T, self.model.from_db(record))

        paths: list[list[T]] = []
        dropped = 0
        for raw in payload.get("paths") or []:
            keys = [rid_key(item) if isinstance(item, RecordId) else None for item in (raw or [])]
            if not keys or any(key is None or key not in nodes for key in keys):
                dropped += 1
                continue
            paths.append([nodes[cast(tuple[str, str], key)] for key in keys])
        if dropped:
            logger.warning(
                "paths_from() dropped %d path(s) from %s: a record of the path was not returned "
                "(it may not be selectable by this session)",
                dropped,
                source_rid,
            )
        return paths

    async def shortest_path(
        self,
        source: BaseSurrealModel | RecordId | str,
        target: BaseSurrealModel | RecordId | str,
        edge: str | type[BaseSurrealModel],
        *,
        max_depth: int | None = None,
        direction: GraphDirection = "out",
        node_filter: Q | None = None,
        edge_filter: Q | None = None,
        include_source: bool = True,
    ) -> list[T] | None:
        """
        The path with the fewest hops from *source* to *target* over *edge*.

        Hops are counted, not weighted (SurrealDB's ``+shortest`` is a
        breadth-first search); when several paths tie, one of them is
        returned. The records come in walk order: ``[source, …, target]``, or
        ``[…, target]`` with ``include_source=False``.

        Returns ``None`` when there is no path within ``max_depth``, and also
        when a record of the path is not returned (e.g. one the session may
        not select); that last case logs one warning naming the record, so
        "no path" and "a record you cannot read" can be told apart.

        ``source == target`` returns the trivial path ``[source]`` (``[]``
        with ``include_source=False``) when the record exists, else ``None``;
        the server's answer there would be the shortest cycle back to it.

        This method runs on a bare QuerySet: constrain the walk with
        ``node_filter`` / ``edge_filter``, not ``filter()``, ``order_by()``,
        ``limit()`` or another read clause (``.variables()`` is allowed, for
        ``$name`` references in the step filters).

        Args:
            source: The record the path starts from: a saved model instance,
                a ``RecordId``, a ``"table:id"`` string or a bare id of this
                QuerySet's table. A record of another table needs
                ``include_source=False``.
            target: The record the path ends at, of this QuerySet's table
                (same forms as *source*).
            edge: The edge table, or a model class whose table is the edge.
            max_depth: Highest number of hops (1-256), or ``None`` for the
                server's limit of 256.
            direction: ``"out"`` (``->``), ``"in"`` (``<-``) or ``"both"``
                (``<->``).
            node_filter: Condition every node after the source must meet,
                the target included.
            edge_filter: Condition every edge crossed must meet (``in`` /
                ``out`` values are converted to ``RecordId`` as in
                :meth:`reachable_from`).
            include_source: Put the source first in the path (default).

        Returns:
            list[T] | None: The records of the path, or ``None`` for no path.

        Raises:
            TypeError: An argument of the wrong type.
            ValueError: An invalid depth, direction, edge table, record
                reference or step filter; a target of another table;
                ``include_source=True`` with a source of another table; a
                QuerySet carrying a read clause.
            QueryError: The server rejected the batch.
            pydantic.ValidationError: A record of the path does not validate
                against the model.

        Example::

            path = await Person.objects().shortest_path(alice, dave, "knows")
            if path is not None:
                print(len(path) - 1, "hops:", [p.name for p in path])
            # LET $_g_path = $_g_src.{..+shortest=$_g_dst+inclusive}(->knows->person);
            # RETURN { path: $_g_path, nodes: (SELECT * FROM
            #   array::distinct(array::flatten($_g_path ?? []))) };
        """
        from .debug import _elapsed_ms, _log_query, _start_timer

        if not isinstance(edge, (str, type)):
            raise TypeError(f"edge must be a table name or a model class, got {type(edge).__name__}")
        for arg, value in (("node_filter", node_filter), ("edge_filter", edge_filter)):
            if value is not None and not isinstance(value, Q):
                raise TypeError(f"{arg} must be a Q object or None, got {type(value).__name__}")
        node_table = self._model_table
        validate_identifier(node_table, "table")
        source_rid = to_graph_record(source, node_table, arg="source")
        target_rid = to_graph_record(target, node_table, arg="target")
        if target_rid.table != node_table:
            raise ValueError(f"shortest_path() target must be a record of {node_table!r}, got {str(target_rid)!r}")
        check_include_source(source_rid, node_table, bool(include_source))
        edge_table = edge_table_name(edge)
        step_direction = cast(GraphDirection, check_direction(direction, allow_both=True, method="shortest_path"))
        low, high = self._graph_depths(1, max_depth, require_max=False)
        checked_edge_filter = check_filter(edge_filter, arg="edge_filter", edge=True)
        checked_node_filter = check_filter(node_filter, arg="node_filter")
        self._reject_read_clauses("shortest_path")

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        variables: dict[str, Any] = {**self._variables, "_g_src": source_rid}

        if rid_key(source_rid) == rid_key(target_rid):
            # The server would answer with the shortest cycle back to the
            # source; the path from a record to itself is the record alone.
            query = "SELECT * FROM $_g_src;"
            start = _start_timer()
            result = await client.query(query, variables)
            _log_query(query, variables, _elapsed_ms(start))
            _raise_on_statement_error(result, query)
            rows = result.results[-1].result if result.results else None
            if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
                return None
            return [cast(T, self.model.from_db(rows[0]))] if include_source else []

        walk = GraphWalk(
            source=source_rid,
            edge=edge_table,
            node_table=node_table,
            direction=step_direction,
            min_depth=low,
            max_depth=high,
            node_filter=checked_node_filter,
            edge_filter=checked_edge_filter,
            include_source=bool(include_source),
        )
        variables["_g_dst"] = target_rid
        step = self._render_graph_step(walk, variables)
        instructions = "+shortest=$_g_dst+inclusive" if walk.include_source else "+shortest=$_g_dst"
        query = remove_quotes_for_variables(
            f"LET $_g_path = $_g_src.{{{render_range(None, high)}{instructions}}}{step}; "
            "RETURN { path: $_g_path, nodes: (SELECT * FROM array::distinct(array::flatten($_g_path ?? []))) };"
        )

        start = _start_timer()
        result = await client.query(query, variables)
        _log_query(query, variables, _elapsed_ms(start))
        _raise_on_statement_error(result, query)

        payload = result.results[-1].result if result.results else None
        if not isinstance(payload, dict):
            return None
        path = as_path(payload.get("path"), target_rid)
        if path is None:
            return None
        nodes: dict[tuple[str, str], T] = {}
        for record in payload.get("nodes") or []:
            if isinstance(record, dict) and isinstance(record.get("id"), RecordId):
                nodes[rid_key(record["id"])] = cast(T, self.model.from_db(record))
        missing = [str(rid) for rid in path if rid_key(rid) not in nodes]
        if missing:
            logger.warning(
                "shortest_path() from %s to %s found a path but could not load %s "
                "(not returned: it may not be selectable by this session); returning None",
                source_rid,
                target_rid,
                ", ".join(missing),
            )
            return None
        return [nodes[rid_key(rid)] for rid in path]

    def _reject_read_clauses(self, method: str) -> None:
        """
        Refuse a terminal graph method on a QuerySet carrying a read clause.

        ``paths_from()`` and ``shortest_path()`` build their own batch and
        would silently ignore ``filter()``, ``order_by()``, ``limit()`` and
        the rest; only ``.variables()`` is carried over.
        """
        if self._has_read_clause():
            raise ValueError(
                f"{method}() runs on a bare QuerySet; constrain the walk with node_filter= / edge_filter= "
                "instead of filter(), order_by(), limit() and the other read clauses"
            )

    def _has_read_clause(self) -> bool:
        """
        Tell whether the QuerySet carries any read clause.

        Filters, ``Q``, order, limit, offset, select, group-by, annotations,
        fetch, select/prefetch_related, cache, KNN, search, geo, a graph walk
        or a traversal path; ``.variables()`` is not a read clause. Shared by
        the graph methods and :meth:`import_jsonl`, each with its own message.
        """
        return bool(
            self._filters
            or self._q_filters
            or self._order_by
            or self._limit is not None
            or self._offset is not None
            or self.select_item
            or self._group_by_fields
            or self._annotations
            or self._fetch_fields
            or self._select_related
            or self._prefetch_related
            or self._cache_ttl is not None
            or self._knn_field
            or self._search_fields
            or self._geo_field
            or self._graph is not None
            or self._traversal_path
        )

    @staticmethod
    def _graph_depths(
        min_depth: object,
        max_depth: object,
        *,
        require_max: bool,
        cap: int = MAX_GRAPH_DEPTH,
        method: str | None = None,
    ) -> tuple[int, int | None]:
        """
        Check the depth range of a traversal.

        Depths are written into the query text (SurrealDB parses the range as
        syntax and refuses a parameter there), so they are checked as plain
        integers first.

        Args:
            min_depth: Lowest depth; an ``int`` of at least 1.
            max_depth: Highest depth; an ``int`` of at least 1, or ``None``
                unless *require_max*.
            require_max: Whether ``max_depth`` is mandatory.
            cap: Highest depth accepted (the server's recursion limit, or
                ``MAX_PATH_DEPTH`` for ``paths_from()``).
            method: The calling method, named in the message of a capped depth
                when *cap* is not the server's limit.

        Returns:
            ``(min_depth, max_depth)`` as plain integers (``max_depth`` may be ``None``).

        Raises:
            TypeError: A depth that is not an ``int`` (``bool`` included).
            ValueError: A depth below 1 or above *cap*, or ``min_depth > max_depth``.
        """

        def _capped(name: str, value: int) -> int:
            if value > cap:
                if cap == MAX_GRAPH_DEPTH:
                    raise ValueError(f"{name} must be <= {cap} (SurrealDB's recursion limit), got {value}")
                raise ValueError(
                    f"{name} must be <= {cap} for {method}() (the number of paths grows exponentially "
                    f"with the depth), got {value}"
                )
            return value

        high: int | None = None
        if max_depth is not None or require_max:
            high = _capped("max_depth", require_int("max_depth", max_depth, minimum=1))
        low = _capped("min_depth", require_int("min_depth", min_depth, minimum=1))
        if high is not None and low > high:
            raise ValueError(f"min_depth ({low}) must be <= max_depth ({high})")
        return low, high

    def _render_graph_step(self, walk: GraphWalk, variables: dict[str, Any]) -> str:
        """
        Render the parenthesised step of a traversal, binding its filter values.

        ``(<arrow><edge>[WHERE …]<arrow><table>[WHERE …])``: the edge filter is
        rendered first, then the node filter, both bound as ``$_g0``,
        ``$_g1``, … from one counter per compile. Edge ``in`` / ``out``
        values go through :func:`~surreal_orm.graph.coerce_edge_value`, node
        values through the model's own coercion, as in ``filter()``.
        """
        counter = [0]
        declared = self._declared_variables
        arrow = ARROWS[walk.direction]
        edge_where = ""
        if walk.edge_filter is not None:
            rendered = self._render_q(
                walk.edge_filter, variables, counter, None, declared, prefix="_g", coerce=coerce_edge_value
            )
            edge_where = f"[WHERE {rendered}]" if rendered else ""
        node_where = ""
        if walk.node_filter is not None:
            rendered = self._render_q(walk.node_filter, variables, counter, None, declared, prefix="_g")
            node_where = f"[WHERE {rendered}]" if rendered else ""
        return f"({arrow}{walk.edge}{edge_where}{arrow}{walk.node_table}{node_where})"

    def _from_clause(self) -> str:
        """
        The ``FROM`` source of a read: the table, or the traversal idiom.

        With a traversal, binds ``$_g_src`` and the step's filter values into
        ``self._variables`` and returns
        ``$_g_src.{<min>..<max>+collect[+inclusive]}(<step>)``. Called before the
        ``WHERE`` parts are joined, so ``$_g_src`` is bound whenever
        ``id != $_g_src`` is emitted.
        """
        walk = self._graph
        if walk is None:
            return self._model_table
        self._variables["_g_src"] = walk.source
        step = self._render_graph_step(walk, self._variables)
        instructions = "+collect+inclusive" if walk.include_source else "+collect"
        return f"$_g_src.{{{render_range(walk.min_depth, walk.max_depth)}{instructions}}}{step}"

    def _graph_where_parts(self) -> list[str]:
        """
        ``["id != $_g_src"]`` for a traversal that excludes its source, else ``[]``.

        A cycle brings the source back into the walk, so ``include_source=False``
        has to exclude it explicitly. Never part of
        :meth:`_compile_where_clause`, which also builds the ``WHERE`` of the
        bulk writes, where ``$_g_src`` is not bound.
        """
        if self._graph is None or self._graph.include_source:
            return []
        return ["id != $_g_src"]

    def _uses_element_conditions(self) -> bool:
        """
        Whether a filter of this QuerySet uses ``__any`` / ``__all`` / ``__none``.

        Walks the keyword filters, the ``Q`` filters at any depth (an element
        condition's own ``Q`` included) and the traversal's node and edge
        filters. A ``Subquery`` value, in any of them or among the
        annotations, counts when its inner QuerySet uses one, at any nesting
        depth (:meth:`_value_uses_element_conditions`): the hoisted ``LET``
        is rejected on its own, and the outer ``SELECT`` then reads an unset
        ``$_sqN`` as no rows.
        """

        def in_q(q: Q) -> bool:
            return any(child_uses(child) for child in q.children)

        def child_uses(child: Q | tuple[str, str, Any]) -> bool:
            if isinstance(child, Q):
                return in_q(child)
            return child[1] in ELEMENT_LOOKUPS or self._value_uses_element_conditions(child[2])

        if any(lookup in ELEMENT_LOOKUPS or self._value_uses_element_conditions(value) for _, lookup, value in self._filters):
            return True
        if any(in_q(q) for q in self._q_filters):
            return True
        if any(self._value_uses_element_conditions(value) for value in self._annotations.values()):
            return True
        walk = self._graph
        return walk is not None and any(f is not None and in_q(f) for f in (walk.node_filter, walk.edge_filter))

    @staticmethod
    def _value_uses_element_conditions(value: Any) -> bool:
        """Whether *value* is a ``Subquery`` whose inner QuerySet uses an element lookup."""
        return isinstance(value, Subquery) and value.queryset._uses_element_conditions()

    def _check_statement_errors(self, result: Any, query: str) -> None:
        """
        Raise a statement error of *result* for the queries that must not read it as no records.

        A statement the server rejects comes back as ``status: ERR`` inside a
        successful RPC, with no records. That is raised when:

        - a traversal is set: a recursive idiom past the server's limit fails
          as ``Exceeded the idiom recursion limit of 256.``;
        - a filter uses an element lookup or a ``FieldPath`` annotation is
          set: an element condition is evaluated on every element of a
          possibly heterogeneous array, and a string lookup on an element
          lacking the field fails the statement (``Expected string but found
          NONE``). A ``Subquery``'s inner filters are included: its hoisted
          ``LET`` fails alone and the outer ``SELECT`` would read no rows.

        Any other QuerySet keeps reading such a response as no records.
        """
        if self._graph is not None or self._path_annotations() or self._uses_element_conditions():
            _raise_on_statement_error(result, query)

    def _reject_graph(self, method: str) -> None:
        """Refuse *method* on a traversal QuerySet, whose source it cannot honour."""
        if self._graph is not None:
            raise ValueError(f"{method}() cannot be combined with reachable_from()")

    def _reject_graph_ranking(self) -> None:
        """
        Refuse ``similar_to()`` / ``search()`` / ``nearby()`` on a traversal QuerySet.

        Their operators (``<|K,EF|>``, ``@N@``, ``geo::distance``) are written
        against the table's indexes, and the recursive idiom of the traversal
        is not a source they can rank or match; the error names the first
        one set.
        """
        if self._graph is None:
            return
        if self._knn_field:
            self._reject_graph("similar_to")
        if self._search_fields:
            self._reject_graph("search")
        if self._geo_field:
            self._reject_graph("nearby")

    def _reject_graph_prefetch(self) -> None:
        """
        Refuse a ``Prefetch`` whose queryset carries a traversal.

        ``_execute_prefetch()`` compiles the inner QuerySet from its table and
        its filters only, so the traversal would be silently dropped. Checked
        in :meth:`prefetch_related` and again at the start of :meth:`exec`,
        since ``reachable_from()`` mutates a QuerySet in place and may be
        called on the inner one after it was wrapped.
        """
        for relation in self._prefetch_related:
            if isinstance(relation, Prefetch) and relation.queryset is not None:
                if relation.queryset._graph is not None:
                    raise ValueError("Prefetch() cannot be combined with reachable_from()")

    def traverse(self, path: str) -> Self:
        """
        Add a graph traversal path to the query.

        This method allows querying across graph relations using
        SurrealDB's traversal syntax.

        Args:
            path: Graph traversal path (e.g., "->follows->users->likes->posts")

        Returns:
            Self: The current instance of QuerySet to allow method chaining.

        Example:
            ```python
            # Get all posts liked by users that alice follows
            posts = await User.objects().filter(id="alice").traverse(
                "->follows->users->likes->posts"
            ).all()
            ```
        """
        self._traversal_path = path
        return self

    async def graph_query(self, traversal: str, **variables: Any) -> list[dict[str, Any]]:
        """
        Execute a raw graph traversal query.

        This method provides direct access to SurrealDB's graph capabilities
        for complex traversal patterns that can't be expressed through
        the standard QuerySet API.

        Args:
            traversal: Graph traversal expression (e.g., "->follows->User")
            **variables: Variables to bind in the query

        Returns:
            list[dict[str, Any]]: Raw query results as dictionaries

        Example:
            ```python
            # Find users that alice follows
            result = await User.objects().filter(id="alice").graph_query("->follows->User")

            # Multi-hop traversal
            result = await User.objects().filter(id="alice").graph_query(
                "->follows->User->follows->User"
            )
            ```
        """
        self._reject_graph("graph_query")

        # Parse the traversal to determine edge and direction
        # Expected format: "->edge->Table" or "<-edge<-Table"
        # For now, support simple single-hop traversals

        # Check if we have an id filter to use as starting point
        source_id = None
        for field_name, lookup_name, value in self._filters:
            if field_name == "id" and lookup_name == "exact":
                source_id = value
                break

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())

        if source_id:
            # Use specific record as starting point with proper escaping
            source_thing = format_thing(self._model_table, str(source_id))

            # Parse the traversal to get edge and direction
            # Simple pattern: ->edge->Table or <-edge<-Table
            if traversal.startswith("->"):
                # Outgoing: get targets where source is 'in'
                parts = traversal.split("->")
                if len(parts) >= 3:
                    edge = parts[1]
                    validate_identifier(edge, "edge name")
                    # Use SELECT VALUE out.* for more reliable record extraction
                    query = f"SELECT VALUE out.* FROM {edge} WHERE in = {source_thing};"
                    result = await client.query(query, {**self._variables, **variables})
                    records: list[dict[str, Any]] = []
                    for record in result.all_records or []:
                        if isinstance(record, dict):
                            records.append(record)
                    return records
            elif traversal.startswith("<-"):
                # Incoming: get sources where target is 'out'
                parts = traversal.split("<-")
                if len(parts) >= 3:
                    edge = parts[1]
                    validate_identifier(edge, "edge name")
                    # Use SELECT VALUE in.* for more reliable record extraction
                    query = f"SELECT VALUE in.* FROM {edge} WHERE out = {source_thing};"
                    result = await client.query(query, {**self._variables, **variables})
                    records = []
                    for record in result.all_records or []:
                        if isinstance(record, dict):
                            records.append(record)
                    return records

        # Fallback: return empty for unsupported patterns
        return []

    async def _execute_annotate(self) -> list[dict[str, Any]]:
        """
        Execute the GROUP BY query with annotations.

        Annotations may be ``Aggregation`` instances (Count, Sum, …) or
        ``Subquery`` instances (compiled to inline sub-SELECTs).

        Returns:
            list[dict[str, Any]]: A list of dictionaries containing grouped results.
        """
        query = remove_quotes_for_variables(self._compile_annotate_query())

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        result = await client.query(query, self._variables)
        self._check_statement_errors(result, query)

        return result.all_records

    def _compile_annotate_query(self) -> str:
        """
        Compile the GROUP BY / aggregation query used by :meth:`_execute_annotate`.

        Aggregations render inline; ``Subquery`` annotations are hoisted into a
        ``LET`` prelude, exactly as in :meth:`_compile_query` (see
        :meth:`Subquery.to_surql` for why).

        Returns:
            str: The compiled SurrealQL, including any ``LET`` prelude.
        """
        self._reject_graph_ranking()
        prelude: list[str] = []

        # Build WHERE clause first so the shared counter is advanced before
        # subquery annotations — prevents $_fN variable collisions.
        source = self._from_clause()
        where_parts, filter_vars = self._build_where_parts(prelude)
        if filter_vars:
            self._variables.update(filter_vars)
        where_parts.extend(self._graph_where_parts())
        where_clause = (" WHERE " + " AND ".join(where_parts)) if where_parts else ""

        # Build SELECT clause with group fields and aggregations/subqueries.
        # Re-use the counter from _build_where_parts() so annotation subqueries
        # continue numbering where the filters left off.
        select_parts: list[str] = list(self._group_by_fields)

        # Determine the next counter value after WHERE clause variables
        next_counter = max((int(k[2:]) for k in filter_vars if k.startswith("_f")), default=-1) + 1
        counter: list[int] = [next_counter]
        sub_vars: dict[str, Any] = {}

        for alias, annotation in self._annotations.items():
            if isinstance(annotation, Subquery):
                sub_sql = annotation.to_surql(sub_vars, counter, prelude, self._declared_variables)
                select_parts.append(f"{sub_sql} AS {alias}")
            elif not isinstance(annotation, FieldPath):  # never a FieldPath: annotate() refuses the mix
                select_parts.append(annotation.to_surql(alias))

        if sub_vars:
            self._variables.update(sub_vars)

        select_clause = ", ".join(select_parts)

        # Build GROUP BY clause
        if self._group_by_fields:
            group_clause = f" GROUP BY {', '.join(self._group_by_fields)}"
        else:
            group_clause = " GROUP ALL"

        query = f"SELECT {select_clause} FROM {source}{where_clause}{group_clause};"

        if prelude:
            return " ".join(prelude) + " " + query
        return query

    def _prefetch_filter(self) -> tuple[str, dict[str, Any]]:
        """
        Render this QuerySet as the extra condition of a ``Prefetch`` query.

        Shared by ``_execute_prefetch()``, which appends the condition to its
        edge-table query, and by the cache key of :meth:`exec`, so a cached
        read is keyed by exactly what its prefetch sends (#751).
        ``_build_where_parts()`` starts its ``$_fN`` counter afresh on each
        call, so rendering twice gives the same text and bindings.

        Returns:
            ``(" AND <conditions>", variables)``, or ``("", variables)`` when
            the QuerySet has no filter. The variables are the compiled
            ``$_fN`` bindings plus the variables declared with
            ``.variables()``, as ``Subquery`` sends them: without them a
            ``"$name"`` filter would reach the server unbound and compare
            against ``NONE``. Declared names only (``_variables`` also holds
            the bindings of earlier compiles), and a compiled ``$_fN`` binding
            is never replaced.
        """
        parts, variables = self._build_where_parts()
        for name in self._declared_variables:
            variables.setdefault(name, self._variables[name])
        extra_where = " AND " + " AND ".join(parts) if parts else ""
        return extra_where, variables

    def _prefetch_queryset_fingerprint(self) -> list[Any] | None:
        """
        The part of the cache key that covers ``Prefetch`` querysets (#751).

        One item per ``prefetch_related()`` entry: ``None`` for a string or a
        ``Prefetch`` without a queryset, otherwise the rendered condition, its
        variables (through :func:`_cache_fingerprint`), and the queryset's
        ordering, limit and offset. ``None`` overall when no entry has a
        queryset, so those reads keep the key they always had.
        """
        items: list[Any] = []
        for entry in self._prefetch_related:
            qs = entry.queryset if isinstance(entry, Prefetch) else None
            if qs is None:
                items.append(None)
                continue
            extra_where, variables = qs._prefetch_filter()
            items.append([extra_where, _cache_fingerprint(variables), qs._order_by, qs._limit, qs._offset])
        if all(item is None for item in items):
            return None
        return items

    def _prefetch_edge_tables(self) -> list[str]:
        """The edge tables ``_execute_prefetch()`` reads, one per ``prefetch_related()`` entry."""
        return [item.relation_name if isinstance(item, Prefetch) else item for item in self._prefetch_related]

    async def _execute_prefetch(
        self,
        instances: list[Any],
    ) -> set[str] | None:
        """
        Batch-fetch related objects for a list of parent instances.

        For each entry in ``_prefetch_related`` (string or ``Prefetch``), this
        queries the relation edge table in a single batch call and attaches the
        results to each parent instance.

        Args:
            instances: The parent model instances returned by the main query.

        Returns:
            The tables of the prefetched records (for ``.cache()``, which
            indexes the read under them), or ``None`` when the table of one of
            them cannot be told.
        """
        tables: set[str] | None = set()
        if not instances:
            return tables

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())

        for item in self._prefetch_related:
            if isinstance(item, Prefetch):
                relation_name = item.relation_name
                to_attr = item.to_attr
                custom_qs = item.queryset
            else:
                relation_name = item
                to_attr = item
                custom_qs = None

            if not _SAFE_IDENTIFIER_RE.fullmatch(relation_name):
                raise ValueError(f"Invalid prefetch relation name: {relation_name!r}")

            # Collect source IDs
            source_ids: list[str] = []
            for inst in instances:
                if isinstance(inst, BaseSurrealModel):
                    sid = inst.get_id()
                    if sid:
                        source_ids.append(format_thing(self._model_table, sid))

            if not source_ids:
                for inst in instances:
                    if isinstance(inst, BaseSurrealModel):
                        inst._attach_value(to_attr, [])
                    else:
                        object.__setattr__(inst, to_attr, [])
                continue

            # Build batch query for this relation (treated as edge table).
            # Use ``out.*`` to dereference the target node so callers get
            # the related records (not raw edge records).  The ``in`` field
            # is kept for grouping results by source instance.
            id_list = ", ".join(source_ids)
            query = f"SELECT in, out.* FROM {relation_name} WHERE in IN [{id_list}];"

            # If custom queryset has filters, append them as AND conditions.
            # Note: filters apply to the *edge* table fields.
            extra_vars: dict[str, Any] = {}
            if custom_qs is not None:
                extra_where, extra_vars = custom_qs._prefetch_filter()
                query = f"SELECT in, out.* FROM {relation_name} WHERE in IN [{id_list}]{extra_where};"

            sent = remove_quotes_for_variables(query)
            result = await client.query(sent, extra_vars)
            if custom_qs is not None:
                custom_qs._check_statement_errors(result, sent)

            # Group results by source (the 'in' field)
            grouped: dict[str, list[dict[str, Any]]] = {}
            for record in result.all_records or []:
                if tables is not None:
                    table = _prefetched_record_table(record)
                    tables = None if table is None else tables | {table}
                if isinstance(record, dict):
                    in_ref = record.get("in", "")
                    if hasattr(in_ref, "__str__"):
                        in_ref = str(in_ref)
                    # Remove the 'in' key so the attached dict only has
                    # target-node fields.
                    node = {k: v for k, v in record.items() if k != "in"}
                    grouped.setdefault(in_ref, []).append(node)

            # Attach to instances
            for inst in instances:
                if isinstance(inst, BaseSurrealModel):
                    sid = inst.get_id()
                    thing = format_thing(self._model_table, sid) if sid else ""
                    related = grouped.get(thing, [])
                    inst._attach_value(to_attr, related)

        return tables

    def _coerce_filter_value(
        self,
        field_name: str,
        lookup_name: str,
        value: Any,
        declared: Collection[str] = frozenset(),
    ) -> Any:
        """
        Convert a filter value on a :func:`ForeignKey` field to a record link.

        SurrealDB never equates a bound string with a record, so
        ``filter(author="users:abc")`` on a ``record<...>`` column returns an
        empty result instead of raising.  The related instance and a bare ID
        are accepted too, so all three of these are equivalent::

            filter(author=alice)
            filter(author="users:alice")
            filter(author="alice")

        Only lookups that compare whole records are converted — the string
        lookups (``contains``, ``startswith``, ``regex``, ...) still match on
        the raw value.  ``in`` values are converted element-wise.

        A file-pointer column (:meth:`BaseSurrealModel.get_file_columns`) is
        handled the same way: ``"bucket:/key"`` text becomes a ``FileRef``
        for the same lookups, and unparsable text raises ``ValueError``
        before any query is sent.

        Args:
            field_name: The database field name being filtered on.
            lookup_name: The lookup type (e.g. "exact", "in").
            value: The filter value as supplied by the caller.
            declared: Variable names the query is sent with; a reference to
                one of them is left for :meth:`_render_condition` to emit.

        Returns:
            The value with record references converted to ``RecordId`` objects
            and file pointers to ``FileRef`` objects.
        """
        if lookup_name not in ("exact", "in", "not_in"):
            return value
        targets = self.model.get_foreign_key_columns()
        if field_name in targets:
            if is_declared_variable_reference(value, declared):
                return value
            table = targets[field_name]
            if isinstance(value, (list, tuple, set)):
                # Always a list: RecordId is unhashable, and IN takes an array anyway
                return [_to_record_link(item, table) for item in value]
            return _to_record_link(value, table)

        if field_name in self.model.get_file_columns():
            if is_declared_variable_reference(value, declared):
                return value
            if isinstance(value, (list, tuple, set)):
                return [_to_file_ref(item) for item in value]
            return _to_file_ref(value)
        return value

    @staticmethod
    def _render_condition(
        field_name: str,
        lookup_name: str,
        value: Any,
        variables: dict[str, Any],
        counter: list[int],
        prelude: list[str] | None = None,
        declared: Collection[str] = frozenset(),
        *,
        prefix: str = "_f",
        field_sql: str | None = None,
    ) -> str:
        """
        Render a single filter condition to a parameterized SurrealQL expression.

        Values are bound as ``$<prefix>N`` variables (``$_fN`` by default). The one exception is a value that
        is exactly ``$name`` where ``name`` is in ``declared`` (see
        :func:`~surreal_orm.utils.is_declared_variable_reference`): it is
        written as a reference to that variable. Every other string — an
        undeclared ``$name`` included — is data and is bound.

        Args:
            field_name: The database field name.
            lookup_name: The lookup type (e.g., "exact", "gt", "isnull").
            value: The filter value.
            variables: Mutable dict to collect parameterized variables.
            counter: Mutable single-element list ``[int]`` used as auto-increment counter.
            prelude: Mutable list collecting ``LET`` statements for hoisted
                subqueries. ``None`` keeps subqueries inline (see
                :meth:`Subquery.to_surql`).
            declared: Variable names passed through ``.variables()``. The
                ORM's own bindings (``$_fN``, ...) are never in it, so a value
                equal to one of them is data on every compile.
            prefix: Name prefix of the bound variables. A clause compiled
                beside the ordinary filters (a graph traversal step) binds
                under its own prefix so the two never share a name.
            field_sql: Text written for the field instead of ``field_name``,
                after ``field_name`` has been validated. Only used for the
                element itself (``this`` → ``$this``) inside an element
                condition.

        Returns:
            str: The rendered SurrealQL condition.
        """

        # The field part is written into the query, so it is checked here as
        # well as when the key is parsed: Q children can be built by hand.
        # Field and lookup are checked apart, never re-joined into a key, so
        # the error names the part the caller actually wrote (#380).
        validate_filter_condition(field_name, lookup_name)

        # ── Element lookups (__any / __all / __none) ─────────────────
        # Checked again here: a Q's children can be set by hand. The
        # type::is_array() guard is required on 3.2.x, which wraps a
        # non-array value in a one-element array and filters it; truthiness
        # (not count()) because count() skips NONE / 0 / false elements.
        if lookup_name in ELEMENT_LOOKUPS:
            check_element_lookup(field_name, lookup_name, value)
            condition = QuerySet._render_element_condition(value, variables, counter, prelude, declared, prefix=prefix)
            if not condition:
                raise ValueError(f"Lookup '{lookup_name}' on {field_name!r} needs a non-empty Q() element condition.")
            array = field_sql if field_sql is not None else field_name
            if lookup_name == "all":
                return f"(type::is_array({array}) AND NOT ({array}[WHERE NOT ({condition})]))"
            matches = f"(type::is_array({array}) AND {array}[WHERE {condition}])"
            return f"NOT {matches}" if lookup_name == "none" else matches

        if field_sql is not None:
            field_name = field_sql

        # ── Helper: bind a value as $<prefix>N and return the var name ─
        def _bind(val: Any) -> str:
            vn = f"{prefix}{counter[0]}"
            counter[0] += 1
            variables[vn] = val
            return vn

        op = LOOKUP_OPERATORS.get(lookup_name, "=")

        # ── Subquery values ──────────────────────────────────────────
        if isinstance(value, Subquery):
            sub_sql = value.to_surql(variables, counter, prelude, declared)
            _COLLECTION_LOOKUPS = {"in", "not_in", "containsall", "containsany"}
            if lookup_name in _COLLECTION_LOOKUPS:
                return f"{field_name} {op} {sub_sql}"
            return f"{field_name} {op} array::first({sub_sql})"

        # ── IS NULL / IS NOT NULL ────────────────────────────────────
        if lookup_name == "isnull":
            if not isinstance(value, bool):
                raise TypeError(
                    f"Value for 'isnull' lookup on field '{field_name}' must be a bool, got {type(value).__name__!r}."
                )
            return f"{field_name} IS {'NULL' if value else 'NOT NULL'}"

        # ── Declared $variable references ────────────────────────────
        # Must come before function-based lookups so $var isn't processed
        # by like_to_regex(), .lower(), etc. Only an exact, declared name
        # qualifies; anything else falls through and is bound.
        if is_declared_variable_reference(value, declared):
            return f"{field_name} {op} {value}"

        # ── Function-based lookups (no SurrealQL operator equivalent) ─
        # startswith → string::starts_with(field, value)
        if lookup_name == "startswith":
            return f"string::starts_with({field_name}, ${_bind(value)})"

        # istartswith → string::starts_with(lowercase(field), lowercase(value))
        if lookup_name == "istartswith":
            if not isinstance(value, str):
                raise TypeError(
                    f"Value for 'istartswith' lookup on '{field_name}' must be a string, got {type(value).__name__!r}."
                )
            return f"string::starts_with(string::lowercase({field_name}), ${_bind(value.lower())})"

        # endswith → string::ends_with(field, value)
        if lookup_name == "endswith":
            return f"string::ends_with({field_name}, ${_bind(value)})"

        # iendswith → string::ends_with(lowercase(field), lowercase(value))
        if lookup_name == "iendswith":
            if not isinstance(value, str):
                raise TypeError(
                    f"Value for 'iendswith' lookup on '{field_name}' must be a string, got {type(value).__name__!r}."
                )
            return f"string::ends_with(string::lowercase({field_name}), ${_bind(value.lower())})"

        # like → string::matches(field, regex)  (LIKE pattern converted to regex)
        if lookup_name == "like":
            if not isinstance(value, str):
                raise TypeError(f"Value for 'like' lookup on '{field_name}' must be a string, got {type(value).__name__!r}.")
            return f"string::matches({field_name}, ${_bind(like_to_regex(value))})"

        # ilike → string::matches(field, (?i)regex)  (case-insensitive)
        if lookup_name == "ilike":
            if not isinstance(value, str):
                raise TypeError(f"Value for 'ilike' lookup on '{field_name}' must be a string, got {type(value).__name__!r}.")
            return f"string::matches({field_name}, ${_bind('(?i)' + like_to_regex(value))})"

        # icontains → string::contains(string::lowercase(field), lowercase(value))
        if lookup_name == "icontains":
            if not isinstance(value, str):
                raise TypeError(
                    f"Value for 'icontains' lookup on '{field_name}' must be a string, got {type(value).__name__!r}."
                )
            return f"string::contains(string::lowercase({field_name}), ${_bind(value.lower())})"

        # regex → string::matches(field, pattern)
        if lookup_name == "regex":
            if not isinstance(value, str):
                raise TypeError(f"Value for 'regex' lookup on '{field_name}' must be a string, got {type(value).__name__!r}.")
            return f"string::matches({field_name}, ${_bind(value)})"

        # iregex → string::matches(field, (?i)pattern)
        if lookup_name == "iregex":
            if not isinstance(value, str):
                raise TypeError(f"Value for 'iregex' lookup on '{field_name}' must be a string, got {type(value).__name__!r}.")
            return f"string::matches({field_name}, ${_bind('(?i)' + value)})"

        # match → @@ (full-text search operator)
        if lookup_name == "match":
            return f"{field_name} @@ ${_bind(value)}"

        # ── Collection lookups (IN, NOT IN, CONTAINSALL, CONTAINSANY) ─
        if lookup_name in ("in", "not_in", "containsall", "containsany"):
            if isinstance(value, (str, bytes)) or not isinstance(value, (list, tuple, set)):
                raise TypeError(
                    f"Value for lookup '{lookup_name}' on field '{field_name}' "
                    f"must be a list, tuple, or set, got {type(value).__name__!r}."
                )
            return f"{field_name} {op} ${_bind(list(value))}"

        # ── Generic operator-based lookup (exact, gt, gte, lt, lte, contains, etc.)
        return f"{field_name} {op} ${_bind(value)}"

    def _render_q(
        self,
        q: Q,
        variables: dict[str, Any],
        counter: list[int],
        prelude: list[str] | None = None,
        declared: Collection[str] = frozenset(),
        *,
        prefix: str = "_f",
        coerce: Callable[[str, str, Any, Collection[str]], Any] | None = None,
    ) -> str:
        """
        Recursively render a Q object tree to a parameterized SurrealQL expression.

        Args:
            q: The Q object to render.
            variables: Mutable dict to collect parameterized variables.
            counter: Mutable single-element list ``[int]`` used as auto-increment counter.
            prelude: Mutable list collecting ``LET`` statements for hoisted subqueries.
            declared: Variable names a ``$name`` value may refer to
                (see :meth:`_render_condition`).
            prefix: Name prefix of the bound variables (see
                :meth:`_render_condition`); nested ``Q`` objects use it too.
            coerce: Called as ``coerce(field, lookup, value, declared)`` on
                each leaf before it is rendered. ``None`` uses
                :meth:`_coerce_filter_value` (foreign keys to record links).

        Returns:
            str: The rendered SurrealQL expression with proper parenthesization.
        """
        if not q.children:
            return ""
        coerce_value = self._coerce_filter_value if coerce is None else coerce

        parts: list[str] = []
        for child in q.children:
            if isinstance(child, Q):
                rendered = self._render_q(child, variables, counter, prelude, declared, prefix=prefix, coerce=coerce)
                if rendered:
                    parts.append(rendered)
            else:
                field_name, lookup_name, value = child
                value = coerce_value(field_name, lookup_name, value, declared)
                parts.append(
                    self._render_condition(field_name, lookup_name, value, variables, counter, prelude, declared, prefix=prefix)
                )

        return QuerySet._join_q_parts(q, parts)

    @staticmethod
    def _join_q_parts(q: Q, parts: list[str]) -> str:
        """
        Join the rendered children of ``q`` with its connector, then negate it if ``q`` is negated.

        Several parts are parenthesized. A negated ``q`` is written ``NOT (…)``,
        except when what it negates is a single ``__any`` / ``__all`` leaf,
        which already renders as one parenthesized group: ``NOT`` then goes in
        front of it, so ``~Q(items__any=…)`` renders exactly like
        ``items__none=…``. Every other text is unchanged.

        Args:
            q: The ``Q`` whose children were rendered.
            parts: The non-empty rendered children, in order.

        Returns:
            str: The expression, or ``""`` when there is no part.
        """
        if not parts:
            return ""
        result = f" {q.connector} ".join(parts)
        if len(parts) > 1:
            result = f"({result})"
        if q.negated:
            result = f"NOT {result}" if _is_element_group(q.children) else f"NOT ({result})"
        return result

    @staticmethod
    def _render_element_condition(
        q: Q,
        variables: dict[str, Any],
        counter: list[int],
        prelude: list[str] | None = None,
        declared: Collection[str] = frozenset(),
        *,
        prefix: str = "_f",
    ) -> str:
        """
        Render an element condition: the ``Q`` of ``__any`` / ``__all`` / ``__none`` (and of ``FieldPath.where()``).

        Same algorithm as :meth:`_render_q` (parenthesization, ``NOT (…)``),
        with keys relative to the element: no foreign-key coercion (elements
        are not model fields), and the key ``this`` is the element itself
        (``$this``). Values bind under ``prefix`` with the caller's counter,
        so they never collide with the surrounding filters.

        Args:
            q: The element condition.
            variables: Mutable dict collecting the bound variables.
            counter: Mutable single-element list ``[int]``, the bind counter.
            prelude: Passed through to :meth:`_render_condition`.
            declared: Variable names a ``$name`` value may refer to.
            prefix: Name prefix of the bound variables.

        Returns:
            str: The rendered condition, ``""`` when ``q`` holds none.

        Raises:
            TypeError: If a leaf's value is a ``Subquery`` (evaluated per element, it cannot be hoisted).
        """
        parts: list[str] = []
        for child in q.children:
            if isinstance(child, Q):
                rendered = QuerySet._render_element_condition(child, variables, counter, prelude, declared, prefix=prefix)
                if rendered:
                    parts.append(rendered)
            else:
                field_name, lookup_name, value = child
                if isinstance(value, Subquery):
                    raise TypeError(subquery_in_element_condition_message(field_name, lookup_name))
                parts.append(
                    QuerySet._render_condition(
                        field_name,
                        lookup_name,
                        value,
                        variables,
                        counter,
                        prelude,
                        declared,
                        prefix=prefix,
                        field_sql="$this" if field_name == "this" else None,
                    )
                )
        return QuerySet._join_q_parts(q, parts)

    @staticmethod
    def _render_field_path(
        path: FieldPath,
        variables: dict[str, Any],
        counter: list[int],
        declared: Collection[str] = frozenset(),
        *,
        prefix: str = "_pa",
    ) -> str:
        """
        Render a ``FieldPath`` as a SurrealQL idiom, its values bound under ``prefix``.

        Every step applies to the value built so far. The server does not
        compose that way on its own: after a field access (a dotted root, a
        ``field()`` or a ``pick()`` step), an unparenthesized ``[n]``, ``[$]``
        or ``[WHERE`` is applied to each mapped element, and 3.2.x and 3.3.x
        disagree on the result for a scalar list. So, before an index or a
        ``where()`` step, the text is parenthesized when it ends with a field
        access (``(items.sku)[0]`` is the first sku); after a single-name
        root, an index or a ``where()`` it is left bare.

        ``.?`` is written before ``[WHERE`` only: it turns a missing or
        ``NULL`` array into ``NONE`` (3.2.x gives ``[NONE]`` without it) and
        changes nothing before the other steps, which already yield ``NONE``
        on a missing value.

        Args:
            path: The path to render.
            variables: Mutable dict collecting the bound variables.
            counter: Mutable single-element list ``[int]``, the bind counter.
            declared: Variable names a ``$name`` value may refer to.
            prefix: Name prefix of the bound variables.

        Returns:
            str: The idiom, relative to the record (or, for a ``pick()``
            value, to the destructured object).
        """
        text = path._root
        ends_with_field = "." in text
        for step in path._steps:
            if isinstance(step, (_IndexStep, _WhereStep)) and ends_with_field:
                text = f"({text})"
            if isinstance(step, _FieldStep):
                text = f"{text}.{step.name}"
            elif isinstance(step, _IndexStep):
                text = f"{text}[{step.index}]"
            elif isinstance(step, _WhereStep):
                condition = QuerySet._render_element_condition(
                    step.condition, variables, counter, None, declared, prefix=prefix
                )
                if not condition:
                    raise ValueError("FieldPath.where() needs at least one condition.")
                text = f"{text}.?[WHERE {condition}]"
            else:
                entries: list[str] = []
                for key, source in step.entries:
                    if isinstance(source, FieldPath):
                        rendered = QuerySet._render_field_path(source, variables, counter, declared, prefix=prefix)
                        entries.append(f"{key}: {rendered}")
                    elif source == key:
                        entries.append(key)
                    else:
                        entries.append(f"{key}: {source}")
                text = f"{text}.{{{', '.join(entries)}}}"
            ends_with_field = isinstance(step, (_FieldStep, _PickStep))
        return text

    def _build_where_parts(self, prelude: list[str] | None = None) -> tuple[list[str], dict[str, Any]]:
        """
        Build all WHERE clause parts from both keyword filters and Q objects.

        Returns:
            A tuple of (parts, filter_variables) where parts is a list of SurrealQL
            condition strings to be joined with AND, and filter_variables is a dict
            of parameterized variable bindings.
        """
        variables: dict[str, Any] = {}
        counter: list[int] = [0]
        parts: list[str] = []
        # A "$name" filter value refers to a variable only if it was declared
        # through .variables(); any other value is bound as data. Not read
        # from _variables, which also holds the bindings of earlier compiles.
        declared = self._declared_variables

        # Keyword-based filters (always AND-joined)
        for field_name, lookup_name, value in self._filters:
            value = self._coerce_filter_value(field_name, lookup_name, value, declared)
            parts.append(self._render_condition(field_name, lookup_name, value, variables, counter, prelude, declared))

        # Q object filters
        for q in self._q_filters:
            rendered = self._render_q(q, variables, counter, prelude, declared)
            if rendered:
                parts.append(rendered)

        return parts, variables

    def _compile_query(self) -> str:
        """
        Compile the QuerySet parameters into a parameterized SQL query string.

        Filter values are bound as ``$_fN`` variables (merged into ``self._variables``)
        to prevent injection. This method constructs the final SQL query by combining
        the selected fields, filters, ordering, limit, and offset parameters.

        Supports:
        - Standard SELECT queries
        - KNN vector similarity (``<|N|>`` operator)
        - Full-text search (``@N@`` operator)

        Returns:
            str: The compiled SQL query string.
        """
        self._reject_graph_ranking()

        # ── LET prelude ─────────────────────────────────────────────────
        # Uncorrelated subqueries are hoisted into `LET $_sqN = (...);`
        # statements emitted ahead of the SELECT (see Subquery.to_surql).
        prelude: list[str] = []

        # ── SELECT clause ───────────────────────────────────────────────
        extra_select: list[str] = []

        # KNN: add distance function to SELECT
        if self._knn_field:
            extra_select.append("vector::distance::knn() AS _knn_distance")

        # Search / Geo annotate: add SearchScore / SearchHighlight / GeoDistance to SELECT
        for alias, annotation in self._annotations.items():
            if isinstance(annotation, (SearchScore, SearchHighlight, GeoDistance)):
                extra_select.append(annotation.to_surql(alias))

        # FieldPath annotate: one column per path, values bound as $_paN
        # (one counter per compile, annotation order then step order).
        path_vars: dict[str, Any] = {}
        path_counter: list[int] = [0]
        for alias, path in self._path_annotations():
            rendered = self._render_field_path(path, path_vars, path_counter, self._declared_variables)
            extra_select.append(f"{rendered} AS {alias}")
        self._variables.update(path_vars)

        # The FROM source: the table, or a traversal idiom (binds $_g_src).
        source = self._from_clause()
        if self.select_item:
            fields = ", ".join(self.select_item)
            if extra_select:
                fields += ", " + ", ".join(extra_select)
            query = f"SELECT {fields} FROM {source}"
        else:
            if extra_select:
                query = f"SELECT *, {', '.join(extra_select)} FROM {source}"
            else:
                query = f"SELECT * FROM {source}"

        # ── WHERE clause ────────────────────────────────────────────────
        where_parts, filter_vars = self._build_where_parts(prelude)
        if filter_vars:
            self._variables.update(filter_vars)
        where_parts.extend(self._graph_where_parts())

        # KNN: append <|K, EF|> condition
        # SurrealDB 3.0 requires the EF (search effort) parameter; default to 100
        if self._knn_field and self._knn_vector is not None and self._knn_limit is not None:
            self._variables["_knn_vec"] = self._knn_vector
            ef = self._knn_ef if self._knn_ef is not None else 100
            knn_op = f"{self._knn_field} <|{self._knn_limit},{ef}|> $_knn_vec"
            where_parts.append(knn_op)

        # FTS: append @N@ conditions
        for field_name, query_text, ref_idx in self._search_fields:
            var_name = f"_s{ref_idx}"
            self._variables[var_name] = query_text
            where_parts.append(f"{field_name} @{ref_idx}@ ${var_name}")

        # Geo: append distance filter
        # Note: SurrealDB cannot parse variables inside tuple constructors,
        # so coordinates are inlined. max_distance is still parameterized.
        if self._geo_field and self._geo_point is not None and self._geo_max_distance is not None:
            self._variables["_geo_max"] = self._geo_max_distance
            lon, lat = self._geo_point
            geo_expr = f"geo::distance({self._geo_field}, ({lon}, {lat})) <= $_geo_max"
            where_parts.append(geo_expr)

        if where_parts:
            query += " WHERE " + " AND ".join(where_parts)

        # ── ORDER BY ────────────────────────────────────────────────────
        if self._order_by:
            query += f" ORDER BY {self._order_by}"
        elif self._knn_field:
            # Auto-order by KNN distance when no explicit order set
            query += " ORDER BY _knn_distance"
        elif self._first_by_id:
            # first() without an ordering: the server's scan order is not
            # fixed (index order on an indexed filter), the id order is.
            query += " ORDER BY id"

        # Append LIMIT if set
        if self._limit is not None:
            query += f" LIMIT {self._limit}"

        # Append OFFSET (START) if set
        if self._offset is not None:
            query += f" START {self._offset}"

        # Append FETCH clause.
        # Both explicit fetch() calls and select_related() paths are emitted
        # as SurrealQL FETCH targets, causing SurrealDB to eagerly resolve
        # record links inline.  Dedup while preserving order.
        fetch_targets: list[str] = []
        seen: set[str] = set()
        for t in list(self._fetch_fields) + list(self._select_related):
            if t not in seen:
                fetch_targets.append(t)
                seen.add(t)
        if fetch_targets:
            query += f" FETCH {', '.join(fetch_targets)}"

        query += ";"

        # A LET statement returns no records, so prepending the prelude does
        # not affect QueryResponse.all_records — only the SELECT contributes.
        if prelude:
            return " ".join(prelude) + " " + query
        return query

    async def exec(self) -> list[T]:
        """
        Execute the compiled query and return the results.

        This method runs the constructed SQL query against the SurrealDB database and processes
        the results. If the data conforms to the model schema, it returns a list of model instances;
        otherwise, it returns a list of dictionaries.

        When `annotate()` has been called with ``Aggregation`` or ``Subquery`` annotations,
        this returns the aggregated results as dictionaries (GROUP BY path).
        ``SearchScore`` and ``SearchHighlight`` annotations are handled inline in the
        SELECT clause and still return model instances.

        Returns:
            list[BaseSurrealModel] | list[dict]: A list of model instances if validation is successful,
            otherwise a list of dictionaries representing the raw data. For aggregation/subquery
            annotated queries, returns a list of dictionaries.

        Raises:
            SurrealDbError: If there is an issue executing the query.

        Example:
            ```python
            # Regular query
            results = await queryset.exec()

            # Aggregation query
            stats = await Order.objects().values("status").annotate(
                count=Count(),
                total=Sum("amount"),
            ).exec()
            ```
        """
        # Checked before compiling anything, so no query is sent (E14 / E15).
        self._reject_graph_prefetch()
        if self._graph is not None and self._cache_ttl is not None:
            # Edges written by relate() / RELATE fire no signal: nothing
            # would invalidate a cached traversal.
            raise ValueError("cache() cannot be combined with reachable_from(): edge writes do not invalidate cached results")

        # If annotations are set with Aggregation or Subquery, execute as GROUP BY query.
        # SearchScore / SearchHighlight are handled inline by _compile_query().
        has_group_annotations = any(isinstance(a, (Aggregation, Subquery)) for a in self._annotations.values())
        if self._annotations and has_group_annotations:
            # _execute_annotate() only applies filter/Q-object WHERE parts.
            # search() and similar_to() constraints are not supported in this path.
            if self._search_fields or self._knn_field:
                raise ValueError(
                    "Combining .search() or .similar_to() with aggregation/subquery "
                    "annotations is not supported. Execute them as separate queries."
                )
            return await self._execute_annotate()  # type: ignore[return-value]

        query = self._compile_query()

        # ── Cache: check for hit ────────────────────────────────────────
        cache_key: str | None = None
        cache_connection: ConnectionIdentity | None = None
        cache_generations: dict[str, int] | None = None
        cache_clock = 0
        if self._cache_ttl is not None:
            from .cache import QueryCache

            # Include prefetch config in key so different prefetch combos
            # get separate cache entries.
            prefetch_fp = ""
            if self._prefetch_related:
                parts = []
                for p in self._prefetch_related:
                    if isinstance(p, Prefetch):
                        parts.append(f"{p.relation_name}:{p.to_attr}")
                    else:
                        parts.append(str(p))
                prefetch_fp = "|".join(parts)

            # make_key() writes a value JSON cannot hold with str(), which
            # reads "t:1" and RecordId("t", "1") (or Decimal("1") and "1")
            # the same way, so the bindings go through _cache_fingerprint()
            # one by one: the names stay keys and are still sorted (#756).
            key_vars: dict[str, Any] = {name: _cache_fingerprint(value) for name, value in self._variables.items()}
            if prefetch_fp:
                key_vars["_pfp"] = prefetch_fp
            # A Prefetch queryset narrows what is attached, so two reads that
            # differ only by it must not share an entry (#751).
            prefetch_qs_fp = self._prefetch_queryset_fingerprint()
            if prefetch_qs_fp is not None:
                key_vars = {**key_vars, "_pfq": prefetch_qs_fp}
            # The same query on two databases must not share an entry (#297).
            cache_connection = QueryCache._connection_identity(self.model)
            cache_key = QueryCache.make_key(query, key_vars, self._model_table, connection=cache_connection)
            # Captured before the query is sent: a write that drops the table
            # while the query is in flight moves the generation, and set()
            # then refuses the reply, which may predate the write. A prefetch
            # also reads its edge tables (known now) and the tables of the
            # records they point to (known from the reply): the clock read
            # here tells whether one of those was dropped since.
            cache_generations = QueryCache._capture_generations(self._model_table, *self._prefetch_edge_tables())
            cache_clock = QueryCache._generation_clock
            cached = QueryCache.get(cache_key)
            if cached is not None:
                return cached  # type: ignore[no-any-return]

        results = await self._execute_query(query)

        # ── KNN / Search annotations: extract extra fields before model parsing
        extra_fields_per_record: list[dict[str, Any]] = []
        extra_keys: set[str] = set()

        if self._knn_field:
            extra_keys.add("_knn_distance")
        for alias, annotation in self._annotations.items():
            if isinstance(annotation, (SearchScore, SearchHighlight)):
                extra_keys.add(alias)
        # A FieldPath value is attached even when the server leaves the key
        # out (NONE): the path then reads None, never an AttributeError.
        path_keys = {alias for alias, _ in self._path_annotations()}
        extra_keys |= path_keys

        # The model is built from each record without these keys: on a model
        # with ``extra="allow"``, Pydantic would keep them as extra fields and
        # the next save() would write them as columns. A key that is also a
        # model name (``id``, a field or its alias) stays: it is that field.
        to_model: Any = results
        if extra_keys and isinstance(results, list):
            strip = extra_keys - self._model_names()
            to_model = []
            for record in results:
                if isinstance(record, dict):
                    extras = {k: record.get(k) for k in extra_keys if k in record or k in path_keys}
                    extra_fields_per_record.append(extras)
                    to_model.append({k: v for k, v in record.items() if k not in strip})
                else:
                    extra_fields_per_record.append({})
                    to_model.append(record)

        try:
            # surrealdb SDK 1.0.8 returns records directly, not wrapped in {"result": ...}
            parsed = self.model.from_db(cast(dict[str, Any] | list[Any] | None, to_model))
        except ValidationError as e:
            logger.info(f"Pydantic invalid format for the class, returning dict value: {e}")
            parsed = results

        # Attach extra fields (KNN distance, search scores) to model instances
        if extra_keys and isinstance(parsed, list) and extra_fields_per_record:
            for i, inst in enumerate(parsed):
                if i < len(extra_fields_per_record) and isinstance(inst, BaseSurrealModel):
                    for k, v in extra_fields_per_record[i].items():
                        inst._attach_value(k, v)

        # ── Prefetch related ─────────────────────────────────────────────
        prefetched_tables: set[str] | None = set()
        if self._prefetch_related and isinstance(parsed, list):
            prefetched_tables = await self._execute_prefetch(parsed)

        # ── Cache: store result (after prefetch, so hits include prefetched data)
        if cache_key is not None and cache_generations is not None:
            from .cache import QueryCache

            if prefetched_tables is None or QueryCache._dropped_since(cache_clock, *prefetched_tables):
                # A prefetched record whose table cannot be told, or a table
                # dropped while the read was in flight: not stored.
                return parsed  # type: ignore[return-value]
            cache_generations.update(QueryCache._capture_generations(*prefetched_tables))
            QueryCache.set(
                cache_key,
                parsed,
                self._model_table,
                self._cache_ttl,
                connection=cache_connection,
                generations=cache_generations,
            )

        return parsed  # type: ignore[return-value]

    async def first(self) -> T:
        """
        Execute the query and return the first result.

        This method modifies the QuerySet to limit the results to one and retrieves the first record.
        If no records are found, it raises ``DoesNotExist``.

        Without ``order_by()``, the query is ordered by ``id`` (as Django orders by the primary
        key), so the result does not depend on the server's scan order: SurrealDB 4.x returns
        rows in any order without ``ORDER BY``, and an indexed filter returns them in index
        order. A ``similar_to()`` query keeps its distance order. On an indexed range filter
        this costs a top-1 sort.

        Returns:
            BaseSurrealModel | dict: The first model instance if available, or a dictionary if
            model validation fails.

        Raises:
            DoesNotExist: If no records match the query.
            SurrealDbError: If there is an issue executing the query.

        Example:
            ```python
            first_user = await queryset.filter(name='Alice').first()
            ```
        """
        self._limit = 1
        self._first_by_id = True
        results = await self.exec()
        if results:
            return results[0]

        raise self.model.DoesNotExist("Query returned no results.")

    async def get(self, id_item: Any = None, *, id: Any = None) -> T:
        """
        Retrieve a single record by its unique identifier or based on the current QuerySet filters.

        This method fetches a specific record by its ID if provided. If no ID is provided, it attempts
        to retrieve a single record based on the existing filters. It raises an error if multiple or
        no records are found when no ID is specified.

        The method automatically handles both formats:
        - Just the ID: "abc123"
        - Full SurrealDB format: "table:abc123"

        IDs that start with a digit or contain special characters are automatically escaped.

        Args:
            id_item (str | None, optional): The unique identifier of the item to retrieve. Defaults to `None`.
            id (str | None, optional): Keyword-only alias for `id_item`. Defaults to `None`.

        Returns:
            BaseSurrealModel | dict[str, Any]: The retrieved model instance or a dictionary representing the raw data.

        Raises:
            SurrealDbError: If multiple records are found when `id_item` is not provided or if no records are found.

        Example:
            ```python
            user = await queryset.get('user_123')
            user = await queryset.get(id='user_123')
            user = await queryset.get(id_item='user_123')
            # Also accepts full SurrealDB format
            user = await queryset.get('users:user_123')
            # IDs starting with digits are properly handled
            user = await queryset.get('7abc123')
            ```
        """
        # Allow 'id' keyword to be used as alias for 'id_item'
        record_id = id if id is not None else id_item
        if record_id and (self._graph is not None or self._path_annotations()):
            # A traversal is the source, not a filter: look the id up among
            # the reachable records, on a copy so this QuerySet is unchanged.
            # A FieldPath annotation is computed by the SELECT, which a plain
            # record fetch would skip: same route.
            _, id_part = parse_record_id(str(record_id))
            lookup = copy.copy(self)
            lookup._filters = [*self._filters, ("id", "exact", RecordId(table=self._model_table, id=id_part))]
            lookup._variables = dict(self._variables)
            found = await lookup.exec()
            if len(found) > 1:
                raise SurrealDbError("More than one result found.")
            if not found:
                raise self.model.DoesNotExist("Record not found.")
            return found[0]
        if record_id:
            record_id_str = str(record_id)
            # Handle full SurrealDB format (table:id) - extract just the ID part
            _, id_part = parse_record_id(record_id_str)
            # Format the thing reference with proper escaping for special IDs
            thing = format_thing(self._model_table, id_part)
            client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
            result = await client.select(thing)
            # SDK returns RecordsResponse
            if result.is_empty:
                raise self.model.DoesNotExist("Record not found.")
            return self.model.from_db(cast(dict[str, Any] | list[Any] | None, result.first))  # type: ignore[return-value]
        else:
            result = await self.exec()
            if len(result) > 1:
                raise SurrealDbError("More than one result found.")

            if len(result) == 0:
                raise self.model.DoesNotExist("Record not found.")
            return result[0]

    async def all(self) -> list[T]:
        """
        Fetch all records from the associated table.

        This method retrieves every record from the table without applying any filters, limits, or ordering.
        With a graph traversal or a ``FieldPath`` annotation, it runs the compiled query instead, like
        ``exec()`` (the annotation values are computed by that query), so the queryset's filters,
        ordering and limits apply.

        Returns:
            list[BaseSurrealModel]: A list of model instances representing all records in the table.

        Raises:
            SurrealDbError: If there is an issue executing the query.

        Example:
            ```python
            all_users = await queryset.all()
            ```
        """
        if self._graph is not None or self._path_annotations():
            # The traversal is the source of the query, not a filter: reading
            # the whole table would be a wrong answer. A FieldPath annotation
            # is computed by the compiled SELECT, which a plain table read
            # would leave out.
            return await self.exec()
        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        result = await client.select(self._model_table)
        return self.model.from_db(cast(dict[str, Any] | list[Any] | None, result.records))  # type: ignore[return-value]

    # ==================== Aggregation Methods ====================

    @staticmethod
    def _format_conflict_expr(field_name: str, func: Any) -> str:
        """Format a SurrealFunc for ON DUPLICATE KEY UPDATE clause.

        If the expression already contains an assignment operator (``+=``,
        ``-=``, ``=``, etc.), it is output as-is (the expression itself
        contains ``field_name += value``).  Otherwise, it is wrapped as
        ``field_name = expression``.
        """
        expr: str = func.expression
        # If expression already includes a compound assignment, output as-is
        if any(op in expr for op in ("+=", "-=", "*=", "/=")):
            return expr
        return f"{field_name} = {expr}"

    def _compile_where_clause(self) -> str:
        """
        Compile the WHERE clause from filters and Q objects (parameterized).

        Filter variables are merged into ``self._variables``.

        Returns:
            str: The WHERE clause string (including WHERE keyword) or empty string.
        """
        where_parts, filter_vars = self._build_where_parts()
        if filter_vars:
            self._variables.update(filter_vars)
        if not where_parts:
            return ""

        return " WHERE " + " AND ".join(where_parts)

    def _compile_read_where_clause(self) -> str:
        """
        The ``WHERE`` clause of a read: :meth:`_compile_where_clause` plus the traversal's exclusion.

        Used by :meth:`count`, :meth:`sum`, :meth:`avg`, :meth:`min` and
        :meth:`max`, after :meth:`_from_clause` has bound ``$_g_src``.
        :meth:`_compile_where_clause` itself never carries ``id != $_g_src``:
        it also builds the ``WHERE`` of the bulk writes, where ``$_g_src`` is
        not bound and the comparison would match every row.

        Returns:
            str: The WHERE clause string (including WHERE keyword) or empty string.
        """
        self._reject_graph_ranking()
        where_parts, filter_vars = self._build_where_parts()
        if filter_vars:
            self._variables.update(filter_vars)
        where_parts.extend(self._graph_where_parts())
        if not where_parts:
            return ""
        return " WHERE " + " AND ".join(where_parts)

    async def count(self) -> int:
        """
        Count the number of records matching the current filters.

        Returns:
            int: The number of matching records.

        Example:
            ```python
            total = await User.objects().count()
            active = await User.objects().filter(active=True).count()
            ```
        """
        source = self._from_clause()
        where_clause = self._compile_read_where_clause()
        query = remove_quotes_for_variables(f"SELECT count() FROM {source}{where_clause} GROUP ALL;")

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        result = await client.query(query, self._variables)
        self._check_statement_errors(result, query)

        if result.all_records:
            record = result.all_records[0]
            if isinstance(record, dict) and "count" in record:
                return int(record["count"])
        return 0

    async def sum(self, field: str) -> float | int:
        """
        Calculate the sum of a numeric field.

        Args:
            field: The field name to sum.

        Returns:
            float | int: The sum of the field values, or 0 if no records match.

        Example:
            ```python
            total = await Order.objects().filter(status="paid").sum("amount")
            ```
        """
        validate_identifier(field, "aggregation field")
        source = self._from_clause()
        where_clause = self._compile_read_where_clause()
        query = remove_quotes_for_variables(f"SELECT math::sum({field}) AS total FROM {source}{where_clause} GROUP ALL;")

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        result = await client.query(query, self._variables)
        self._check_statement_errors(result, query)

        if result.all_records:
            record = result.all_records[0]
            if isinstance(record, dict) and "total" in record:
                value = record["total"]
                return value if value is not None else 0
        return 0

    async def avg(self, field: str) -> float | None:
        """
        Calculate the average of a numeric field.

        Args:
            field: The field name to average.

        Returns:
            float | None: The average value, or None if no records match.

        Example:
            ```python
            avg_age = await User.objects().filter(active=True).avg("age")
            ```
        """
        validate_identifier(field, "aggregation field")
        source = self._from_clause()
        where_clause = self._compile_read_where_clause()
        query = remove_quotes_for_variables(f"SELECT math::mean({field}) AS average FROM {source}{where_clause} GROUP ALL;")

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        result = await client.query(query, self._variables)
        self._check_statement_errors(result, query)

        if result.all_records:
            record = result.all_records[0]
            if isinstance(record, dict) and "average" in record:
                value = record["average"]
                return float(value) if value is not None else None
        return None

    async def min(self, field: str) -> Any:
        """
        Get the minimum value of a field.

        Args:
            field: The field name to find the minimum of.

        Returns:
            Any: The minimum value, or None if no records match.

        Example:
            ```python
            min_price = await Product.objects().min("price")
            ```
        """
        validate_identifier(field, "aggregation field")
        source = self._from_clause()
        where_clause = self._compile_read_where_clause()
        query = remove_quotes_for_variables(f"SELECT math::min({field}) AS minimum FROM {source}{where_clause} GROUP ALL;")

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        result = await client.query(query, self._variables)
        self._check_statement_errors(result, query)

        if result.all_records:
            record = result.all_records[0]
            if isinstance(record, dict) and "minimum" in record:
                return record["minimum"]
        return None

    async def max(self, field: str) -> Any:
        """
        Get the maximum value of a field.

        Args:
            field: The field name to find the maximum of.

        Returns:
            Any: The maximum value, or None if no records match.

        Example:
            ```python
            max_price = await Product.objects().max("price")
            ```
        """
        validate_identifier(field, "aggregation field")
        source = self._from_clause()
        where_clause = self._compile_read_where_clause()
        query = remove_quotes_for_variables(f"SELECT math::max({field}) AS maximum FROM {source}{where_clause} GROUP ALL;")

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        result = await client.query(query, self._variables)
        self._check_statement_errors(result, query)

        if result.all_records:
            record = result.all_records[0]
            if isinstance(record, dict) and "maximum" in record:
                return record["maximum"]
        return None

    async def _execute_query(self, query: str) -> list[Any]:
        """
        Execute the given SQL query using the SurrealDB client.

        This internal method handles the execution of the compiled SQL query and returns the raw results
        from the database.

        Args:
            query (str): The SQL query string to execute.

        Returns:
            list[Any]: A list of query response objects containing the query results.

        Raises:
            SurrealDbError: If there is an issue executing the query.

        Example:
            ```python
            results = await self._execute_query("SELECT * FROM users;")
            ```
        """
        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        return await self._run_query_on_client(client, query)

    async def _run_query_on_client(self, client: Any, query: str) -> list[Any]:
        """
        Run the SQL query on the provided SurrealDB client.

        This internal method sends the query to the SurrealDB client along with any predefined variables
        and returns the raw query responses.

        Args:
            client: The active SurrealDB client instance.
            query (str): The SQL query string to execute.

        Returns:
            list[Any]: A list of query response objects containing the query results.

        Raises:
            SurrealDbError: If there is an issue executing the query.

        Example:
            ```python
            results = await self._run_query_on_client(client, "SELECT * FROM users;")
            ```
        """
        from surreal_sdk.exceptions import TableNotFoundError

        from .debug import _elapsed_ms, _log_query, _start_timer

        final_query = remove_quotes_for_variables(query)
        start = _start_timer()
        result = await client.query(final_query, self._variables)
        _log_query(final_query, self._variables, _elapsed_ms(start))

        # SurrealDB 3.0: detect table-not-found in query results
        for qr in result.results:
            if qr.is_error and isinstance(qr.result, str) and TableNotFoundError.is_table_not_found(qr.result):
                raise TableNotFoundError(message=qr.result, query=final_query)
        self._check_statement_errors(result, final_query)

        # SDK returns QueryResponse, extract all records
        return cast(list[Any], result.all_records)

    def _invalidate_cache(self) -> None:
        """Drop the ``QueryCache`` entries of this model's table after a write.

        The bulk and upsert paths write without going through a model
        instance, so no ``post_save`` / ``post_update`` / ``post_delete``
        signal fires for them; each calls this once its statement has been
        accepted (after the commit for ``atomic=True``).  A write that raises
        leaves the cache as it was.
        """
        from .cache import QueryCache

        QueryCache.invalidate(self.model)

    async def delete_table(self) -> bool:
        """
        Delete the associated table from the SurrealDB database.

        This method performs a destructive operation by removing the entire table from the database.
        Use with caution, especially in production environments.

        Returns:
            bool: `True` if the table was successfully deleted.

        Raises:
            SurrealDbError: If there is an issue deleting the table.

        Example:
            ```python
            success = await queryset.delete_table()
            ```
        """
        self._reject_graph("delete_table")
        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        await client.delete(self._model_table)
        self._invalidate_cache()
        return True

    async def query(self, query: str, variables: dict[str, Any] | None = None) -> Any:
        """
        Execute a custom SQL query on the SurrealDB database.

        This method allows running arbitrary SQL queries, provided they operate on the correct table
        associated with the current model. It ensures that the query includes the `FROM` clause referencing
        the correct table to maintain consistency and security.

        Args:
            query (str): The custom SQL query string to execute.
            variables (dict[str, Any] | None, optional): A dictionary of variables to substitute into the query.
                Defaults to None (empty dict).

        Returns:
            Any: The result of the query, typically a model instance or a list of model instances.

        Raises:
            SurrealDbError: If the query does not include the correct `FROM` clause or if there is an issue executing the query.

        Example:
            ```python
            custom_query = "SELECT name, email FROM UserModel WHERE status = $status;"
            results = await queryset.query(custom_query, variables={'status': 'active'})
            ```
        """
        from surreal_sdk.exceptions import TableNotFoundError

        self._reject_graph("query")
        variables = variables or {}
        if f"FROM {self._model_table}" not in query:
            raise SurrealDbError(f"The query must include 'FROM {self._model_table}' to reference the correct table.")
        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        final_query = remove_quotes_for_variables(query)
        result = await client.query(final_query, variables)

        # SurrealDB 3.0: detect table-not-found in query results
        for qr in result.results:
            if qr.is_error and isinstance(qr.result, str) and TableNotFoundError.is_table_not_found(qr.result):
                raise TableNotFoundError(message=qr.result, query=final_query)

        # SDK returns QueryResponse, extract all records
        return self.model.from_db(cast(dict[str, Any] | list[Any] | None, result.all_records))

    # ==================== Bulk Operations ====================

    async def bulk_create(
        self,
        instances: Sequence[T],
        atomic: bool = False,
        batch_size: int | None = None,
    ) -> list[T]:
        """
        Create multiple model instances in the database efficiently.

        Args:
            instances: A sequence of model instances to create.
            atomic: If True, all creates are wrapped in a transaction.
                    If any fails, all are rolled back.
            batch_size: If specified, instances are created in batches of this size.
                        Useful for very large datasets to avoid memory issues.

        Returns:
            list[BaseSurrealModel]: The created instances.

        Example:
            ```python
            users = [User(name=f"User{i}") for i in range(1000)]

            # Simple bulk create
            created = await User.objects().bulk_create(users)

            # Atomic bulk create
            created = await User.objects().bulk_create(users, atomic=True)

            # With batch size
            created = await User.objects().bulk_create(users, batch_size=100)
            ```
        """
        if not instances:
            return []

        created: list[T] = []

        if atomic:
            # Use transaction for atomicity
            async with await SurrealDBConnectionManager.transaction() as tx:
                for instance in instances:
                    await instance.save(tx=tx)
                    created.append(instance)
        elif batch_size:
            # Process in batches
            for i in range(0, len(instances), batch_size):
                batch = instances[i : i + batch_size]
                for instance in batch:
                    await instance.save()
                    created.append(instance)
        else:
            # Simple sequential create
            for instance in instances:
                await instance.save()
                created.append(instance)

        return created

    async def bulk_update(
        self,
        data: dict[str, Any],
        atomic: bool = False,
    ) -> int:
        """
        Update all records matching the current filters.

        Args:
            data: A dictionary of field names and values to update.
            atomic: If True, all updates are wrapped in a transaction.

        Returns:
            int: The number of records updated.

        Example:
            ```python
            # Update all matching records
            updated = await User.objects().filter(
                last_login__lt="2025-01-01"
            ).bulk_update({"status": "inactive"})

            # Atomic update
            updated = await User.objects().filter(role="guest").bulk_update(
                {"verified": True},
                atomic=True
            )
            ```
        """
        self._reject_graph("bulk_update")
        where_clause = self._compile_where_clause()

        # Build SET clause — foreign-key values are bound as record links and
        # file-pointer text as FileRef, since a record<...> or file<...>
        # column rejects a plain string on write
        fk_targets = self.model.get_foreign_key_columns()
        file_columns = self.model.get_file_columns()
        set_parts = []
        update_vars: dict[str, Any] = {}
        for field, value in data.items():
            validate_identifier(field, "field name")
            if field in fk_targets:
                value = _to_record_link(value, fk_targets[field])
            elif field in file_columns:
                value = _to_file_ref(value)
            var_name = f"_bu{len(update_vars)}"
            update_vars[var_name] = value
            set_parts.append(f"{field} = ${var_name}")
        set_clause = ", ".join(set_parts)
        self._variables.update(update_vars)

        query = f"UPDATE {self._model_table} SET {set_clause}{where_clause};"

        if atomic:
            # For atomic operations, count first then update in transaction
            current_count = await self.count()
            async with await SurrealDBConnectionManager.transaction() as tx:
                await tx.query(remove_quotes_for_variables(query), self._variables)
            self._invalidate_cache()
            return current_count

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        sent = remove_quotes_for_variables(query)
        result = await client.query(sent, self._variables)
        self._invalidate_cache()
        self._check_statement_errors(result, sent)
        return len(result.all_records)

    async def bulk_delete(self, atomic: bool = False) -> int:
        """
        Delete all records matching the current filters.

        Args:
            atomic: If True, all deletes are wrapped in a transaction.

        Returns:
            int: The number of records deleted.

        Example:
            ```python
            # Delete all matching records
            deleted = await User.objects().filter(status="deleted").bulk_delete()

            # Atomic delete
            deleted = await Order.objects().filter(
                created_at__lt="2024-01-01"
            ).bulk_delete(atomic=True)
            ```
        """
        self._reject_graph("bulk_delete")
        where_clause = self._compile_where_clause()
        # Use RETURN BEFORE to get deleted records count
        query = f"DELETE FROM {self._model_table}{where_clause} RETURN BEFORE;"

        if atomic:
            # For atomic operations, count first then delete in transaction
            current_count = await self.count()
            delete_query = f"DELETE FROM {self._model_table}{where_clause};"
            async with await SurrealDBConnectionManager.transaction() as tx:
                await tx.query(remove_quotes_for_variables(delete_query), self._variables)
            self._invalidate_cache()
            return current_count

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        sent = remove_quotes_for_variables(query)
        result = await client.query(sent, self._variables)
        self._invalidate_cache()
        self._check_statement_errors(result, sent)
        return len(result.all_records)

    # ==================== Upsert Methods ====================

    async def upsert(
        self,
        defaults: dict[str, Any],
        *,
        id: str | None = None,
        on_conflict: dict[str, Any] | None = None,
    ) -> T:
        """
        Insert a record or update it on conflict (SurrealDB 3.0+).

        When ``on_conflict`` is provided, generates an ``INSERT INTO table
        ... ON DUPLICATE KEY UPDATE ...`` statement (SurrealDB's conflict
        handling syntax).  Without ``on_conflict``, generates a plain
        ``UPSERT thing SET ...`` which overwrites on conflict.

        Args:
            defaults: Field values for the new record.
            id: Optional record ID (e.g., ``"user:alice"``).
                If omitted, SurrealDB auto-generates the ID.
            on_conflict: Dict of field -> value/SurrealFunc to apply when
                the record already exists.

        Returns:
            The created or updated model instance.

        Note:
            ``on_conflict`` expressions run in the context of the **existing**
            record.  On the first insert there is no existing record, so
            expressions like ``login_count + 1`` will fail (``NONE + 1``).
            Create the record first with a plain ``upsert()`` (no
            ``on_conflict``), then use ``on_conflict`` for subsequent calls.

        Example::

            # First call — create the record
            await User.objects().upsert(
                defaults={"name": "Alice", "login_count": 1},
                id="user:alice",
            )
            # Second call — increment on conflict
            user = await User.objects().upsert(
                defaults={"name": "Alice", "login_count": 1},
                id="user:alice",
                on_conflict={"login_count": SurrealFunc("login_count += 1")},
            )
        """
        self._reject_graph("upsert")
        from .surreal_function import SurrealFunc

        table = self._model_table
        variables: dict[str, Any] = {}
        # Bind foreign keys as record links and file-pointer text as FileRef,
        # as the other write paths do
        fk_columns = self.model.get_foreign_key_columns()
        file_columns = self.model.get_file_columns()

        def _bind(field_name: str, value: Any) -> Any:
            if field_name in fk_columns:
                return _to_record_link(value, fk_columns[field_name])
            if field_name in file_columns:
                return _to_file_ref(value)
            return value

        if on_conflict:
            # Use INSERT INTO ... ON DUPLICATE KEY UPDATE syntax
            obj_parts: list[str] = []
            if id:
                _, record_id = parse_record_id(id)
                obj_parts.append(f"id: {format_thing(table, record_id)}")
            for field_name, value in defaults.items():
                validate_identifier(field_name, "field name")
                if isinstance(value, SurrealFunc):
                    obj_parts.append(f"{field_name}: {value.expression}")
                else:
                    var_name = f"_up_{field_name}"
                    obj_parts.append(f"{field_name}: ${var_name}")
                    variables[var_name] = _bind(field_name, value)

            conflict_parts: list[str] = []
            for field_name, value in on_conflict.items():
                validate_identifier(field_name, "field name")
                if isinstance(value, SurrealFunc):
                    conflict_parts.append(self._format_conflict_expr(field_name, value))
                else:
                    var_name = f"_oc_{field_name}"
                    conflict_parts.append(f"{field_name} = ${var_name}")
                    variables[var_name] = _bind(field_name, value)

            query = f"INSERT INTO {table} {{{', '.join(obj_parts)}}} ON DUPLICATE KEY UPDATE {', '.join(conflict_parts)};"
        else:
            # Plain UPSERT SET (overwrites on conflict)
            if id:
                _, record_id = parse_record_id(id)
                thing = format_thing(table, record_id)
            else:
                thing = table
            set_parts: list[str] = []
            for field_name, value in defaults.items():
                validate_identifier(field_name, "field name")
                if isinstance(value, SurrealFunc):
                    set_parts.append(f"{field_name} = {value.expression}")
                else:
                    var_name = f"_up_{field_name}"
                    set_parts.append(f"{field_name} = ${var_name}")
                    variables[var_name] = _bind(field_name, value)
            query = f"UPSERT {thing} SET {', '.join(set_parts)};"

        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        result = await client.query(remove_quotes_for_variables(query), variables)
        self._invalidate_cache()

        records = result.all_records
        if records:
            parsed = self.model.from_db(cast("dict[str, Any] | list[Any] | None", records[0]))
            if isinstance(parsed, self.model):
                return parsed

        raise SurrealDbError(f"Upsert returned no record for {table}")

    async def bulk_upsert(
        self,
        instances: Sequence[T],
        *,
        on_conflict: dict[str, Any] | None = None,
        atomic: bool = False,
    ) -> list[T]:
        """
        Upsert multiple records with optional conflict handling (SurrealDB 3.0+).

        For each instance, generates an ``UPSERT ... SET ... ON DUPLICATE KEY
        UPDATE ...`` statement.

        Args:
            instances: Model instances to upsert.  Each must have an ``id`` set.
            on_conflict: Dict of field -> value/SurrealFunc applied when the
                record already exists.  Applies to **all** instances.
            atomic: Wrap all upserts in a single transaction.

        Returns:
            The upserted model instances.

        Note:
            ``on_conflict`` expressions run against the **existing** record.
            The records must already exist for conflict expressions to work.
            See :meth:`upsert` for details.

        Example::

            # First call — create the records
            users = [User(id="user:alice", name="Alice", login_count=1), ...]
            await User.objects().bulk_upsert(users)

            # Second call — increment on conflict
            results = await User.objects().bulk_upsert(
                users,
                on_conflict={"login_count": SurrealFunc("login_count += 1")},
            )
        """
        self._reject_graph("bulk_upsert")
        from .surreal_function import SurrealFunc

        if not instances:
            return []

        table = self._model_table
        results: list[T] = []

        # Build a single batch query with semicolons
        queries: list[str] = []
        all_variables: dict[str, Any] = {}
        fk_columns = self.model.get_foreign_key_columns()
        file_columns = self.model.get_file_columns()

        for idx, instance in enumerate(instances):
            record_id = instance.get_id() if hasattr(instance, "get_id") else getattr(instance, "id", None)

            # Values a query attached (annotations, ``_knn_distance``) are not
            # columns; on an ``extra="allow"`` model a validated assignment moves
            # them into the extra fields, so name them explicitly.
            data = instance.model_dump(exclude=instance._write_excluded_names(), exclude_unset=True, by_alias=True)
            data.pop("id", None)
            data = instance._coerce_foreign_keys(data)

            if on_conflict:
                # Use INSERT INTO ... ON DUPLICATE KEY UPDATE
                obj_parts: list[str] = []
                if record_id:
                    _, rid = parse_record_id(str(record_id))
                    obj_parts.append(f"id: {format_thing(table, rid)}")
                for field_name, value in data.items():
                    validate_identifier(field_name, "field name")
                    if isinstance(value, SurrealFunc):
                        obj_parts.append(f"{field_name}: {value.expression}")
                    else:
                        var_name = f"_bu{idx}_{field_name}"
                        obj_parts.append(f"{field_name}: ${var_name}")
                        all_variables[var_name] = value

                conflict_parts: list[str] = []
                for field_name, value in on_conflict.items():
                    validate_identifier(field_name, "field name")
                    if isinstance(value, SurrealFunc):
                        conflict_parts.append(self._format_conflict_expr(field_name, value))
                    else:
                        var_name = f"_oc{idx}_{field_name}"
                        conflict_parts.append(f"{field_name} = ${var_name}")
                        if field_name in fk_columns:
                            value = _to_record_link(value, fk_columns[field_name])
                        elif field_name in file_columns:
                            value = _to_file_ref(value)
                        all_variables[var_name] = value

                query = f"INSERT INTO {table} {{{', '.join(obj_parts)}}} ON DUPLICATE KEY UPDATE {', '.join(conflict_parts)}"
            else:
                # Plain UPSERT SET
                if record_id:
                    _, rid = parse_record_id(str(record_id))
                    thing = format_thing(table, rid)
                else:
                    thing = table
                set_parts: list[str] = []
                for field_name, value in data.items():
                    validate_identifier(field_name, "field name")
                    if isinstance(value, SurrealFunc):
                        set_parts.append(f"{field_name} = {value.expression}")
                    else:
                        var_name = f"_bu{idx}_{field_name}"
                        set_parts.append(f"{field_name} = ${var_name}")
                        all_variables[var_name] = value
                query = f"UPSERT {thing} SET {', '.join(set_parts)}"

            queries.append(query + ";")

        full_query = " ".join(queries)

        if atomic:
            async with await SurrealDBConnectionManager.transaction() as tx:
                tx_result = await tx.query(remove_quotes_for_variables(full_query), all_variables)
                for record in tx_result.all_records:
                    parsed = self.model.from_db(cast("dict[str, Any] | list[Any] | None", record))
                    if isinstance(parsed, self.model):
                        results.append(parsed)
            self._invalidate_cache()
        else:
            client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
            q_result = await client.query(remove_quotes_for_variables(full_query), all_variables)
            self._invalidate_cache()
            for record in q_result.all_records:
                parsed = self.model.from_db(cast("dict[str, Any] | list[Any] | None", record))
                if isinstance(parsed, self.model):
                    results.append(parsed)

        return results

    # ==================== Real-time Methods ====================

    def live(
        self,
        *,
        auto_resubscribe: bool = True,
        diff: bool = False,
        on_reconnect: ReconnectCallback | None = None,
    ) -> LiveModelStream[T]:
        """
        Subscribe to real-time changes for this query via WebSocket Live Query.

        Returns an async context manager and iterator that yields
        ``ModelChangeEvent`` instances with typed model objects whenever
        matching records are created, updated, or deleted.

        Requires a WebSocket connection (created lazily by the connection
        manager on first call).

        Args:
            auto_resubscribe: Automatically resubscribe after WebSocket
                reconnect. Defaults to True.
            diff: If True, receive only changed fields (DIFF mode).
            on_reconnect: Optional async callback ``(old_id, new_id)``
                invoked when the subscription is re-established after
                a reconnect.

        Returns:
            ``LiveModelStream`` — async context manager and iterator.

        Example::

            async with User.objects().filter(role="admin").live() as stream:
                async for event in stream:
                    match event.action:
                        case LiveAction.CREATE:
                            print(f"New admin: {event.instance.name}")
                        case LiveAction.UPDATE:
                            print(f"Admin updated: {event.instance}")
                        case LiveAction.DELETE:
                            print(f"Admin removed: {event.record_id}")
        """
        # A LIVE SELECT on a recursive idiom is refused by the server.
        self._reject_graph("live")
        if self._path_annotations():
            raise ValueError(
                "live() cannot be combined with FieldPath annotations: "
                "a live notification carries the record, not a projection."
            )

        from .live import LiveModelStream

        # Build WHERE clause and params from current filters
        where_parts, filter_vars = self._build_where_parts()
        where_clause = " AND ".join(where_parts) if where_parts else None
        params = {**self._variables, **filter_vars}

        return LiveModelStream(
            model=self.model,
            connection=None,  # resolved in __aenter__
            table=self._model_table,
            where=where_clause,
            params=params or None,
            diff=diff,
            auto_resubscribe=auto_resubscribe,
            on_reconnect=on_reconnect,
        )

    def changes(
        self,
        *,
        since: str | int | datetime | None = None,
        poll_interval: float = 0.1,
        batch_size: int = 100,
    ) -> ChangeModelStream[T]:
        """
        Stream change feed events for this model's table via HTTP.

        Returns an async iterator that yields ``ModelChangeEvent`` instances
        for each change captured by SurrealDB's Change Feed. This is stateless
        and ideal for microservices event streaming, data replication, and
        audit trails.

        .. note::

            Change Feeds must be enabled on the table (``DEFINE TABLE ... CHANGEFEED ...``)
            before this method will yield results. The change feed records a
            create as an update: events carry ``LiveAction.UPDATE`` or
            ``LiveAction.DELETE``, never ``CREATE``.

        Args:
            since: Where to start. One of:

                - ``None`` (default): after the last change already in the
                  feed, so only changes written from now on are delivered;
                - a versionstamp, as an ``int`` or a decimal string — the
                  stream's ``cursor``, to resume after the last delivered
                  event (a transaction cut short mid-way is delivered again
                  whole: at-least-once);
                - a ``datetime`` (a naive one is read as UTC, with a
                  ``RuntimeWarning``);
                - an ISO 8601 date or date-time string (``"2026-01-01"``,
                  ``"2026-10-27T12:00:00Z"``; UTC when it has no offset).

                Any other value raises ``ValueError`` before a query is sent.
                In-memory storage and SurrealKV select nothing from a
                datetime start (RocksDB does; measured on SurrealDB 3.3.5):
                the stream then emits one ``RuntimeWarning`` when it misses
                a change written after the start. Prefer a versionstamp.
            poll_interval: Seconds between polls when no changes are
                available. Defaults to 0.1.
            batch_size: Maximum changes handed over per poll. Defaults to 100.

        Returns:
            ``ChangeModelStream`` — async iterator yielding ``ModelChangeEvent``.
            A poll the server rejects, or a failed request, raises
            ``ChangeFeedError`` from the iteration; it is not retried. A poll
            that fails because ``SurrealDBConnectionManager.reconnect()`` (or
            ``close_connection()``) closed the client is the exception: the
            stream resolves the client again and resumes from its cursor.

        Example::

            stream = User.objects().changes()
            async for event in stream:
                await publish_to_queue({
                    "type": f"user.{event.action.value.lower()}",
                    "data": event.raw,
                })
                checkpoint(stream.cursor)  # resume later with changes(since=...)
        """
        self._reject_graph("changes")

        from .live import ChangeModelStream

        return ChangeModelStream(
            model=self.model,
            connection=None,  # resolved at iteration time
            table=self._model_table,
            since=since,
            poll_interval=poll_interval,
            batch_size=batch_size,
        )

    # ── JSON Lines export ───────────────────────────────────────────────

    def _reject_export_clauses(self, method: str) -> None:
        """
        Refuse an export on a QuerySet carrying a clause it cannot honour.

        An export reads the table in ``id`` order by keyset, so only
        ``filter()``, ``Q``, ``.variables()`` and ``limit()`` apply. Any other
        clause would be silently ignored (``traverse()`` is ignored by
        ``exec()`` too and would export the whole table); the first one found,
        in a fixed order, is named.
        """
        clauses: tuple[tuple[str, object], ...] = (
            ("order_by", self._order_by),
            ("offset", self._offset is not None),
            ("select", self.select_item),
            ("values", self._group_by_fields),
            ("annotate", self._annotations),
            ("fetch", self._fetch_fields),
            ("select_related", self._select_related),
            ("prefetch_related", self._prefetch_related),
            ("cache", self._cache_ttl is not None),
            ("similar_to", self._knn_field),
            ("search", self._search_fields),
            ("nearby", self._geo_field),
            ("traverse", self._traversal_path),
            ("reachable_from", self._graph is not None),
        )
        for clause, present in clauses:
            if present:
                raise ValueError(f"{method}() reads the table in id order and cannot be combined with {clause}()")

    def _compile_export(self, method: str, batch_size: int) -> tuple[int, str | None, dict[str, Any], list[str]]:
        """
        Check an export and compile its condition; no I/O.

        Every check runs here: the refused clauses, the batch size, the
        reserved variable names. The WHERE parts are compiled as ``exec()``
        compiles them, with a ``LET`` prelude so a ``Subquery`` is hoisted,
        never rendered inline (#147). The QuerySet itself is not modified.

        Returns:
            The batch size, the joined WHERE parts (``None`` for none), the
            variables to bind (``.variables()`` and the filters' ``$_fN``) and
            the prelude.
        """
        from surreal_sdk import jsonl

        self._reject_export_clauses(method)
        size = require_int("batch_size", batch_size, minimum=1)
        jsonl._check_reserved_vars(self._variables)
        prelude: list[str] = []
        parts, filter_vars = self._build_where_parts(prelude)
        return size, " AND ".join(parts) or None, {**self._variables, **filter_vars}, prelude

    async def _export_batches(
        self,
        method: str,
        plan: tuple[int, str | None, dict[str, Any], list[str]],
        client: Any = None,
    ) -> AsyncGenerator[list[dict[str, Any]], None]:
        """
        Read the batches of raw records, each statement logged to ``QueryLogger``.

        The prelude of ``plan`` is sent again with every batch. ``client``
        ``None`` resolves the model's connection when the first batch is read.
        """
        from surreal_sdk import jsonl

        from .debug import _log_query

        batch_size, where_sql, variables, prelude = plan
        if client is None:
            client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        batches = jsonl._iter_batches(
            client,
            self._model_table,
            batch_size=batch_size,
            where_sql=where_sql,
            vars=variables,
            limit=self._limit,
            method=method,
            prelude=prelude,
            on_query=_log_query,
        )
        async with contextlib.aclosing(batches):
            async for batch in batches:
                yield batch

    def iter_jsonl(self, *, batch_size: int = 1000, typed: bool = True) -> AsyncIterator[str]:
        """
        Read the QuerySet's rows as JSON Lines, one line per record, in ``id`` order.

        The rows are read in batches of ``batch_size``, one statement each,
        paged by keyset on ``id``, so only one batch is held at a time. Each
        batch scans the table from its start, so reading a whole large table
        slows down as it grows; for a full copy, use a dump. The
        filters (``filter()``, ``Q``, ``.variables()``) apply as in
        :meth:`exec`, and ``limit()`` caps the total. Each line is
        :func:`surreal_sdk.jsonl.dumps_record` of the raw database record:
        database column names (never Python aliases), extra SCHEMALESS fields
        included. Lower ``batch_size`` for wide rows. Use it as
        ``async for line in qs.iter_jsonl(): ...``.

        A ``Subquery`` filter is sent as a ``LET`` statement before each
        batch, so over a table that changes during the export it can select
        different records from one batch to the next.

        Every batch is logged to ``QueryLogger``. The arguments and the
        QuerySet's clauses are checked when the method is called, before any
        query.

        Args:
            batch_size: Rows per statement (``>= 1``).
            typed: ``True`` (default) writes the lossless tagged form;
                ``False`` plain JSON for external tools (it does not load back
                with the same types).

        Returns:
            An async iterator of lines, without the trailing ``"\\n"``.

        Raises:
            ValueError: If the QuerySet carries ``order_by()``, ``offset()``,
                ``select()``, ``values()``, ``annotate()``, ``fetch()``,
                ``select_related()``, ``prefetch_related()``, ``cache()``,
                ``similar_to()``, ``search()``, ``nearby()``, ``traverse()``
                or ``reachable_from()``; if ``batch_size`` is below 1; while
                iterating, on a JSON-protocol connection. (A ``.variables()``
                name starting with ``_`` is refused by ``.variables()`` itself,
                before any export.)
            TypeError: If ``batch_size`` is not an ``int``.
            DataFormatError: While iterating, if a value cannot be written
                losslessly (a geometry, a range, ...).
            TableNotFoundError, QueryError: While iterating, if the table does
                not exist or a statement fails.

        Example::

            async for line in Post.objects().filter(author=alice).iter_jsonl(batch_size=500):
                await sink.write(line + "\\n")
        """
        plan = self._compile_export("iter_jsonl", batch_size)
        return self._iter_lines(self._export_batches("iter_jsonl", plan), typed)

    @staticmethod
    async def _iter_lines(batches: AsyncGenerator[list[dict[str, Any]], None], typed: bool) -> AsyncGenerator[str, None]:
        from surreal_sdk.jsonl import dumps_record

        async with contextlib.aclosing(batches):
            async for batch in batches:
                for record in batch:
                    yield dumps_record(record, typed=typed)

    async def export_jsonl(self, dest: JsonlDestination, *, batch_size: int = 1000, typed: bool = True) -> int:
        """
        Write the QuerySet's rows to JSON Lines, one record per line, in ``id`` order.

        Reads like :meth:`iter_jsonl`. File writes (the open and the close
        included) run in a worker thread, once per batch. On an error the
        lines already written stay in ``dest``; nothing is retried.

        An export holds the table's data as stored, so, as for
        :meth:`SurrealDBConnectionManager.dump_database`, a **new** file is
        created with mode ``0o600`` (readable by its owner only); an existing
        file is truncated and keeps its mode. On Windows the mode is ignored.

        Args:
            dest: A path (created ``0o600`` or truncated, UTF-8) or a text
                stream, which is written to and left open.
            batch_size: Rows per statement (``>= 1``).
            typed: See :meth:`iter_jsonl`.

        Returns:
            int: The number of records written.

        Raises:
            ValueError, TypeError, DataFormatError, TableNotFoundError,
                QueryError: As :meth:`iter_jsonl`; the QuerySet and argument
                checks run before ``dest`` is opened.

        Example::

            n = await Post.objects().filter(published=True).export_jsonl("posts.jsonl")
        """
        from surreal_sdk import jsonl

        plan = self._compile_export("export_jsonl", batch_size)
        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        jsonl._require_cbor(client, "export_jsonl")  # before dest is opened
        return await jsonl._export(self._export_batches("export_jsonl", plan, client), dest, typed=typed)

    # ── JSON Lines import ───────────────────────────────────────────────

    async def import_jsonl(
        self,
        source: JsonlSource,
        *,
        batch_size: int = 1000,
        max_batch_bytes: int = 1_048_576,
        on_conflict: Literal["error", "ignore"] = "error",
        raw: bool = False,
    ) -> ImportReport:
        """
        Load JSON Lines into the model's table, in bounded batches of one ``INSERT`` each.

        Reads like :meth:`surreal_sdk.connection.base.BaseSurrealConnection.import_jsonl`
        on the model's connection (``using()`` and ``connection=`` apply): each
        line is a raw database record (column names, as :meth:`export_jsonl`
        writes them), a batch is written whole or not at all, and the batches
        before a failure stay written. A record id of another table is moved
        to the model's table by the server. A ``TableType.RELATION`` model
        writes edges (``INSERT RELATION``); any other model lets the SDK read
        the table's type.

        The rows do not go through the model: no validation, no ``save()``,
        and **no signal** (``pre_save`` / ``post_save`` ...). The query cache
        of the model's table is cleared when the call ends, whether it
        succeeded or not. Each batch is logged to ``QueryLogger`` (row and byte
        counts, never the rows).

        Args:
            source: A path (a ``str`` is a path; UTF-8), a text stream (read
                and left open), or an iterable or async iterable of lines.
            batch_size: Rows per statement (``>= 1``).
            max_batch_bytes: JSON bytes per statement (``>= 1``); a longer
                single line is sent alone.
            on_conflict: ``"error"`` (default) rejects a batch holding an
                existing id; ``"ignore"`` skips such rows.
            raw: ``True`` writes with ``OPTION IMPORT``: no type checks,
                ``ASSERT``, ``VALUE``, ``DEFAULT`` or event. Needs a system
                user.

        Returns:
            ImportReport: The lines read, rows written and batches accepted.

        Raises:
            ValueError: If the QuerySet carries a read clause (``filter()``,
                ``order_by()``, ``limit()``, ``traverse()``, ...), before any
                I/O; on a JSON-protocol connection, an invalid
                ``on_conflict`` or a size below its minimum.
            TypeError: If ``batch_size`` or ``max_batch_bytes`` is not an
                ``int``.
            DataFormatError: On an invalid line (its number is in the
                message), or a batch mixing edges and plain rows.
            DataImportError: When a batch is rejected by the server or its
                request fails; ``report`` holds the batches accepted before it.
            OSError, UnicodeDecodeError: Reading the source fails.

        Example::

            async with SurrealDBConnectionManager.using("staging"):
                report = await Post.objects().import_jsonl("posts.jsonl", on_conflict="ignore")
            print(report.rows, report.batches)
        """
        from .cache import QueryCache
        from .debug import _log_query
        from .types import TableType

        if self._has_read_clause():
            raise ValueError(
                "import_jsonl() writes the model's table; call it on Model.objects() without filter(), "
                "order_by() or other read clauses"
            )
        relation = True if self.model.get_table_type() == TableType.RELATION else None
        client = await SurrealDBConnectionManager.get_client(self.model.get_connection_name())
        try:
            return await client.import_jsonl(
                self._model_table,
                source,
                batch_size=batch_size,
                max_batch_bytes=max_batch_bytes,
                on_conflict=on_conflict,
                raw=raw,
                relation=relation,
                _on_query=_log_query,
            )
        finally:
            QueryCache.invalidate(self.model)
