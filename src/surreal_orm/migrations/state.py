"""
Schema state tracking and diffing for migrations.

This module provides classes to represent the current schema state
and compute the differences between two states to generate migrations.
"""

from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from .constants import MIGRATIONS_TABLE

if TYPE_CHECKING:
    from .operations import CreateIndex, Operation


@dataclass
class FieldState:
    """
    Represents the state of a single field in a table.

    Attributes:
        name: Field name
        field_type: SurrealDB type (string, int, etc.)
        nullable: Whether the field can be null
        default: Default value if any
        assertion: Validation assertion
        encrypted: Whether the field is encrypted
        flexible: Whether the field accepts additional types
        readonly: Whether the field is read-only
        value: VALUE clause for computed fields
        reference: SurrealDB 3.0 REFERENCE clause
        on_delete: ON DELETE strategy for a REFERENCE column
        comment: COMMENT text attached to the field
    """

    name: str
    field_type: str
    nullable: bool = True
    default: Any = None
    assertion: str | None = None
    encrypted: bool = False
    flexible: bool = False
    readonly: bool = False
    value: str | None = None
    reference: bool = False
    on_delete: str | None = None
    comment: str | None = None

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, FieldState):
            return False
        return (
            self.name == other.name
            and self.field_type == other.field_type
            and self.nullable == other.nullable
            and self.default == other.default
            and self.assertion == other.assertion
            and self.encrypted == other.encrypted
            and self.flexible == other.flexible
            and self.readonly == other.readonly
            and self.value == other.value
            and self.reference == other.reference
            and self.on_delete == other.on_delete
            and self.comment == other.comment
        )

    def has_changed(self, other: "FieldState") -> bool:
        """Check if field definition has changed from other."""
        return self != other


@dataclass
class IndexState:
    """
    Represents the state of an index on a table.

    Attributes:
        name: Index name
        fields: List of field names in the index
        unique: Whether the index enforces uniqueness
        search_analyzer: Full-text search analyzer if any
        bm25: BM25 parameters as ``(k1, b)`` tuple, ``True`` for defaults, or None
        highlights: Whether FTS highlighting is enabled
        hnsw: Whether this is an HNSW vector index
        dimension: Vector dimension for HNSW indexes
        dist: Distance metric (COSINE, EUCLIDEAN, etc.)
        vector_type: Storage type (F32, F64, I16, etc.)
        efc: HNSW build-time ef parameter
        m: HNSW max connections per node
        concurrently: Whether to build the index non-blocking
    """

    name: str
    fields: list[str]
    unique: bool = False
    search_analyzer: str | None = None
    bm25: tuple[float, float] | bool | None = None
    highlights: bool = False
    hnsw: bool = False
    dimension: int | None = None
    dist: str | None = None
    vector_type: str | None = None
    efc: int | None = None
    m: int | None = None
    concurrently: bool = False

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, IndexState):
            return False
        return (
            self.name == other.name
            and self.fields == other.fields
            and self.unique == other.unique
            and self.search_analyzer == other.search_analyzer
            and self.bm25 == other.bm25
            and self.highlights == other.highlights
            and self.hnsw == other.hnsw
            and self.dimension == other.dimension
            and self.dist == other.dist
            and self.vector_type == other.vector_type
            and self.efc == other.efc
            and self.m == other.m
            and self.concurrently == other.concurrently
        )


@dataclass
class AccessState:
    """
    Represents the state of an access definition for authentication.

    Attributes:
        name: Access name
        table: Associated table (empty for BEARER access)
        signup_fields: Fields set during signup (RECORD only)
        signin_where: WHERE clause for signin (RECORD only)
        duration_token: Token duration
        duration_session: Session duration
        access_type: "RECORD" or "BEARER"
        duration_grant: Grant duration (BEARER only)
    """

    name: str
    table: str = ""
    signup_fields: dict[str, str] = field(default_factory=dict)
    signin_where: str = ""
    duration_token: str = "15m"
    duration_session: str = "12h"
    access_type: str = "RECORD"
    duration_grant: str | None = None

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, AccessState):
            return False
        return (
            self.name == other.name
            and self.table == other.table
            and self.signup_fields == other.signup_fields
            and self.signin_where == other.signin_where
            and self.duration_token == other.duration_token
            and self.duration_session == other.duration_session
            and self.access_type == other.access_type
            and self.duration_grant == other.duration_grant
        )


@dataclass
class AnalyzerState:
    """
    Represents the state of a full-text search analyzer.

    Attributes:
        name: Analyzer name
        tokenizers: List of tokenizer names (e.g., ``["blank", "class"]``)
        filters: List of filter names (e.g., ``["lowercase", "snowball(english)"]``)
    """

    name: str
    tokenizers: list[str] = field(default_factory=list)
    filters: list[str] = field(default_factory=list)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, AnalyzerState):
            return False
        return self.name == other.name and self.tokenizers == other.tokenizers and self.filters == other.filters


#: The two bucket permission keywords; anything else is a ``WHERE`` expression.
BUCKET_PERMISSION_KEYWORDS = frozenset({"FULL", "NONE"})


def normalize_bucket_permissions(permissions: str | None) -> str:
    """
    Read a bucket's permissions the way the server stores them.

    ``None`` (no ``PERMISSIONS`` clause) is the server's default ``FULL``, and
    the keywords are case-insensitive; an expression is kept as written
    (stripped), since only the server knows its canonical form.

    Args:
        permissions: ``None``, ``"FULL"`` / ``"NONE"`` in any case, or an expression

    Returns:
        ``"FULL"``, ``"NONE"`` or the stripped expression
    """
    if permissions is None:
        return "FULL"
    text = permissions.strip()
    return text.upper() if text.upper() in BUCKET_PERMISSION_KEYWORDS else text


#: The backend string that names the server's global bucket (SurrealDB 4.x).
GLOBAL_BUCKET_BACKEND = "global://"


def normalize_bucket_backend(backend: str | None) -> str | None:
    """
    Read a bucket's backend the way the ORM stores it.

    ``None`` is the server's global bucket, which SurrealDB 4.x requires to be
    written ``BACKEND 'global://'``; that string reads back as ``None`` so a
    bucket defined with ``backend=None`` equals what ``INFO FOR DB`` reports
    for it. Anything else is kept as given.

    Args:
        backend: Backend string, or ``None``

    Returns:
        ``None`` for the global bucket, else *backend* unchanged
    """
    return None if backend == GLOBAL_BUCKET_BACKEND else backend


@dataclass
class BucketState:
    """
    Represents the state of a file storage bucket (``DEFINE BUCKET``).

    A ``None`` backend is the server's global bucket, rendered
    ``BACKEND 'global://'``; the server refuses it (``No global bucket has
    been configured``) unless started with ``SURREAL_GLOBAL_BUCKET``.
    SurrealDB 4.x requires a ``BACKEND``.

    Equality reads ``None`` permissions as ``"FULL"`` (the server's default)
    and the keywords case-insensitively, so a bucket defined without a
    ``PERMISSIONS`` clause equals the ``PERMISSIONS FULL`` the server reports
    for it; a ``'global://'`` backend equals ``None`` (the global bucket). An expression is compared as text: write it as ``INFO FOR DB``
    prints it, or the diff proposes an ``AlterBucket`` on every run.

    Attributes:
        name: Bucket name
        backend: Backend string passed to the server (``'memory'``,
            ``'file:/dir'``…), or ``None`` for the server's global bucket
        readonly: Whether the bucket is ``READONLY``
        permissions: ``"FULL"``, ``"NONE"`` or the ``WHERE`` expression
            without the keyword
        comment: ``COMMENT`` text
    """

    name: str
    backend: str | None = None
    readonly: bool = False
    permissions: str = "FULL"
    comment: str | None = None

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, BucketState):
            return False
        return (
            self.name == other.name
            and normalize_bucket_backend(self.backend) == normalize_bucket_backend(other.backend)
            and self.readonly == other.readonly
            and normalize_bucket_permissions(self.permissions) == normalize_bucket_permissions(other.permissions)
            and self.comment == other.comment
        )


@dataclass
class EventState:
    """
    Represents the state of a server-side event (trigger) on a table.

    Attributes:
        name: Event name
        table: Table the event is defined on
        when: SurrealQL condition (e.g., ``"$event = 'CREATE'"``)
        then: SurrealQL action block
    """

    name: str
    table: str
    when: str
    then: str

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, EventState):
            return False
        return self.name == other.name and self.table == other.table and self.when == other.when and self.then == other.then


@dataclass
class ApiState:
    """
    Represents the state of a REST API endpoint (SurrealDB 3.0+).

    Attributes:
        name: API path (e.g., ``"/users/list"``)
        method: HTTP method (get, post, put, patch, delete), or None for all
        handler: SurrealQL query or code block (the THEN body)
    """

    name: str
    method: str | None = None
    handler: str = ""
    middleware: list[str] = field(default_factory=list)
    permissions: str | None = None

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ApiState):
            return False
        return (
            self.name == other.name
            and self.method == other.method
            and self.handler == other.handler
            and self.middleware == other.middleware
            and self.permissions == other.permissions
        )


@dataclass
class GraphQLConfigState:
    """
    Represents the state of a GraphQL configuration (SurrealDB 3.0+).

    Attributes:
        tables: Table inclusion mode — "AUTO", "NONE", or list of table names
        tables_mode: "AUTO", "NONE", "INCLUDE", or "EXCLUDE"
        tables_list: List of table names when mode is INCLUDE/EXCLUDE
        functions: Function inclusion mode — "AUTO", "NONE", or list of function names
        functions_mode: "AUTO", "NONE", "INCLUDE", or "EXCLUDE"
        functions_list: List of function names when mode is INCLUDE/EXCLUDE
    """

    tables_mode: str = "AUTO"
    tables_list: list[str] = field(default_factory=list)
    functions_mode: str = "AUTO"
    functions_list: list[str] = field(default_factory=list)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, GraphQLConfigState):
            return False
        return (
            self.tables_mode == other.tables_mode
            and self.tables_list == other.tables_list
            and self.functions_mode == other.functions_mode
            and self.functions_list == other.functions_list
        )


@dataclass
class TableState:
    """
    Represents the complete state of a table.

    Attributes:
        name: Table name
        schema_mode: SCHEMAFULL or SCHEMALESS
        table_type: Table type classification (normal, user, stream, hash, relation, any)
        fields: Dict of field name to FieldState
        indexes: Dict of index name to IndexState
        events: Dict of event name to EventState
        changefeed: Changefeed duration if enabled
        permissions: Dict of action to WHERE condition
        access: Access definition if this is a USER table
        view_query: AS SELECT ... clause for materialized views
        relation_in: IN table(s) for TYPE RELATION (pipe-separated if multiple)
        relation_out: OUT table(s) for TYPE RELATION (pipe-separated if multiple)
        enforced: Whether the relation constraint is enforced
        comment: COMMENT text attached to the table
    """

    name: str
    schema_mode: str = "SCHEMAFULL"
    table_type: str = "normal"
    fields: dict[str, FieldState] = field(default_factory=dict)
    indexes: dict[str, IndexState] = field(default_factory=dict)
    events: dict[str, "EventState"] = field(default_factory=dict)
    changefeed: str | None = None
    permissions: dict[str, str] = field(default_factory=dict)
    access: AccessState | None = None
    view_query: str | None = None
    relation_in: str | None = None
    relation_out: str | None = None
    enforced: bool = False
    comment: str | None = None

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, TableState):
            return False
        return (
            self.name == other.name
            and self.schema_mode == other.schema_mode
            and self.table_type == other.table_type
            and self.fields == other.fields
            and self.indexes == other.indexes
            and self.events == other.events
            and self.changefeed == other.changefeed
            and self.permissions == other.permissions
            and self.access == other.access
            and self.view_query == other.view_query
            and self.relation_in == other.relation_in
            and self.relation_out == other.relation_out
            and self.enforced == other.enforced
            and self.comment == other.comment
        )


@dataclass
class SchemaState:
    """
    Represents the complete database schema state.

    This class tracks all tables and their definitions, and can compute
    the operations needed to transform one state into another.

    Attributes:
        tables: Dict of table name to TableState
        applied_migrations: List of already applied migration names
        buckets: File storage buckets by name, or ``None`` when this state
            does not describe buckets. ``DatabaseIntrospector`` always sets a
            dict; ``ModelIntrospector`` leaves ``None`` (models never declare
            buckets); a hand-built state opts in by setting a dict, which then
            lists every bucket (``{}``: none).
        compatibility: The database's compatibility level (``4`` for a
            database created by SurrealDB 4.x, ``3`` for one upgraded from
            3.x until ``ALTER DATABASE COMPATIBILITY 4``); ``None`` when not
            read from a database. ``DatabaseIntrospector`` sets it from
            ``INFO FOR DB``; it is informational only: equality and
            ``diff()`` ignore it.
    """

    tables: dict[str, TableState] = field(default_factory=dict)
    applied_migrations: list[str] = field(default_factory=list)
    analyzers: dict[str, "AnalyzerState"] = field(default_factory=dict)
    apis: dict[str, "ApiState"] = field(default_factory=dict)
    graphql_config: "GraphQLConfigState | None" = None
    buckets: "dict[str, BucketState] | None" = None
    compatibility: int | None = field(default=None, compare=False)

    def diff(self, target: "SchemaState") -> list["Operation"]:
        """
        Compute operations needed to transform this state into target state.

        Buckets are compared only when ``target.buckets`` is a dict: a state
        that does not describe buckets (``None``, as every model-built state)
        yields no bucket operation in either direction. Otherwise every
        database bucket, the project's own included, would come out as an
        irreversible ``RemoveBucket`` on each run, and ``makemigrations
        --drop-missing`` would delete its files. Bucket definitions and
        alterations come first, removals last.

        Args:
            target: The desired schema state

        Returns:
            List of operations to apply (CreateTable, AddField, etc.)
        """
        from .operations import (
            AddField,
            AlterBucket,
            AlterField,
            AlterTable,
            CreateTable,
            DefineAccess,
            DefineAnalyzer,
            DefineApi,
            DefineBucket,
            DefineEvent,
            DefineGraphQLConfig,
            DropField,
            DropIndex,
            DropTable,
            RemoveAccess,
            RemoveAnalyzer,
            RemoveApi,
            RemoveBucket,
            RemoveEvent,
            RemoveGraphQLConfig,
            _effective_permissions,
        )

        operations: list[Operation] = []

        # ── Buckets, only when the target describes them ──
        deferred_remove_buckets: list[RemoveBucket] = []
        if target.buckets is not None:
            current_buckets = self.buckets or {}
            for bucket_name, target_bucket in target.buckets.items():
                current_bucket = current_buckets.get(bucket_name)
                if current_bucket is None:
                    operations.append(DefineBucket.from_bucket_state(target_bucket))
                elif current_bucket != target_bucket:
                    operations.append(AlterBucket.from_bucket_states(current_bucket, target_bucket))
            deferred_remove_buckets = [
                RemoveBucket(name=bucket_name) for bucket_name in current_buckets if bucket_name not in target.buckets
            ]

        # ── Analyzers to create/update first (indexes may reference them) ──
        for analyzer_name, target_analyzer in target.analyzers.items():
            if analyzer_name not in self.analyzers or self.analyzers[analyzer_name] != target_analyzer:
                operations.append(
                    DefineAnalyzer(
                        name=target_analyzer.name,
                        tokenizers=target_analyzer.tokenizers,
                        filters=target_analyzer.filters,
                    )
                )

        # Collect analyzers to remove — these are deferred until after all
        # index operations so that we don't remove an analyzer still
        # referenced by an existing index that hasn't been dropped yet.
        deferred_remove_analyzers: list[RemoveAnalyzer] = []
        for analyzer_name in self.analyzers:
            if analyzer_name not in target.analyzers:
                deferred_remove_analyzers.append(RemoveAnalyzer(name=analyzer_name))

        # Tables to create (in target but not in self)
        for table_name, target_table in target.tables.items():
            if table_name not in self.tables:
                # Create the table
                operations.append(CreateTable.from_table_state(target_table))
                # Add all fields
                for _field_name, field_state in target_table.fields.items():
                    operations.append(AddField.from_field_state(table_name, field_state))
                # Add all indexes
                for _index_name, index_state in target_table.indexes.items():
                    operations.append(self._create_index_from_state(table_name, index_state))
                # Add all events
                for _event_name, event_state in target_table.events.items():
                    operations.append(
                        DefineEvent(
                            name=event_state.name,
                            table=table_name,
                            when=event_state.when,
                            then=event_state.then,
                        )
                    )
                # Add access definition if present
                if target_table.access:
                    operations.append(
                        DefineAccess(
                            name=target_table.access.name,
                            table=table_name,
                            signup_fields=target_table.access.signup_fields,
                            signin_where=target_table.access.signin_where,
                            duration_token=target_table.access.duration_token,
                            duration_session=target_table.access.duration_session,
                        )
                    )

        # Tables to drop (in self but not in target). The ORM's own migration
        # history is never a candidate: dropping it erases the record of what
        # has been applied, and DropTable is irreversible. This is an invariant,
        # not a policy — callers decide whether to *act* on the other drops.
        for table_name in self.tables:
            if table_name not in target.tables and table_name != MIGRATIONS_TABLE:
                operations.append(DropTable(name=table_name))

        # Tables to modify (in both)
        for table_name, target_table in target.tables.items():
            if table_name in self.tables:
                current_table = self.tables[table_name]

                # Check if table definition changed
                if (
                    current_table.schema_mode != target_table.schema_mode
                    or current_table.changefeed != target_table.changefeed
                    or _effective_permissions(current_table.permissions) != _effective_permissions(target_table.permissions)
                    or current_table.comment != target_table.comment
                    or current_table.view_query != target_table.view_query
                    or current_table.relation_in != target_table.relation_in
                    or current_table.relation_out != target_table.relation_out
                    or current_table.enforced != target_table.enforced
                ):
                    # Redefine the table. A plain DEFINE TABLE is NOT idempotent
                    # — the server rejects it once the table exists — and its
                    # rollback would be REMOVE TABLE, destroying every row.
                    operations.append(AlterTable.from_table_states(current_table, target_table))

                # Fields to add
                for field_name, field_state in target_table.fields.items():
                    if field_name not in current_table.fields:
                        operations.append(AddField.from_field_state(table_name, field_state))
                    elif current_table.fields[field_name] != field_state:
                        # Field changed
                        current_field = current_table.fields[field_name]
                        operations.append(AlterField.from_field_states(table_name, current_field, field_state))

                # Fields to drop
                for field_name in current_table.fields:
                    if field_name not in target_table.fields:
                        operations.append(DropField(table=table_name, name=field_name))

                # Indexes to add.  A database index that satisfies a target
                # UNIQUE index under another name is kept as it is: proposing
                # the same constraint a second time would double the write
                # cost, and renaming it would mean an irreversible drop.
                satisfied_by: set[str] = set()
                for index_name, index_state in target_table.indexes.items():
                    if index_name not in current_table.indexes:
                        equivalent = self._find_equivalent_unique_index(
                            index_state,
                            current_table.indexes,
                            exclude=set(target_table.indexes) | satisfied_by,
                        )
                        if equivalent is not None:
                            satisfied_by.add(equivalent)
                            continue
                        operations.append(self._create_index_from_state(table_name, index_state))
                    elif current_table.indexes[index_name] != index_state:
                        # Index changed - drop and recreate
                        operations.append(DropIndex(table=table_name, name=index_name))
                        operations.append(self._create_index_from_state(table_name, index_state))

                # Indexes to drop
                for index_name in current_table.indexes:
                    if index_name not in target_table.indexes and index_name not in satisfied_by:
                        operations.append(DropIndex(table=table_name, name=index_name))

                # Access definition changes
                if target_table.access and not current_table.access:
                    # Add access
                    operations.append(
                        DefineAccess(
                            name=target_table.access.name,
                            table=table_name,
                            signup_fields=target_table.access.signup_fields,
                            signin_where=target_table.access.signin_where,
                            duration_token=target_table.access.duration_token,
                            duration_session=target_table.access.duration_session,
                        )
                    )
                elif current_table.access and not target_table.access:
                    # Remove access
                    operations.append(RemoveAccess(name=current_table.access.name))
                elif target_table.access and current_table.access and target_table.access != current_table.access:
                    # Update access (remove old, add new)
                    operations.append(RemoveAccess(name=current_table.access.name))
                    operations.append(
                        DefineAccess(
                            name=target_table.access.name,
                            table=table_name,
                            signup_fields=target_table.access.signup_fields,
                            signin_where=target_table.access.signin_where,
                            duration_token=target_table.access.duration_token,
                            duration_session=target_table.access.duration_session,
                        )
                    )

                # Event changes
                for event_name, event_state in target_table.events.items():
                    if event_name not in current_table.events:
                        # New event
                        operations.append(
                            DefineEvent(
                                name=event_state.name,
                                table=table_name,
                                when=event_state.when,
                                then=event_state.then,
                            )
                        )
                    elif current_table.events[event_name] != event_state:
                        # Event changed — remove old, define new
                        operations.append(RemoveEvent(name=event_name, table=table_name))
                        operations.append(
                            DefineEvent(
                                name=event_state.name,
                                table=table_name,
                                when=event_state.when,
                                then=event_state.then,
                            )
                        )

                # Events to drop
                for event_name in current_table.events:
                    if event_name not in target_table.events:
                        operations.append(RemoveEvent(name=event_name, table=table_name))

        # ── Deferred analyzer removals (after all index ops) ────────
        operations.extend(deferred_remove_analyzers)

        # ── API endpoints (SurrealDB 3.0+) ──────────────────────
        for api_key, target_api in target.apis.items():
            if api_key not in self.apis or self.apis[api_key] != target_api:
                operations.append(
                    DefineApi(
                        name=target_api.name,
                        method=target_api.method,
                        handler=target_api.handler,
                    )
                )

        for api_key in self.apis:
            if api_key not in target.apis:
                current_api = self.apis[api_key]
                operations.append(RemoveApi(name=current_api.name, method=current_api.method))

        # ── GraphQL configuration (SurrealDB 3.0+) ───────────────
        if target.graphql_config and target.graphql_config != self.graphql_config:
            operations.append(
                DefineGraphQLConfig(
                    tables_mode=target.graphql_config.tables_mode,
                    tables_list=target.graphql_config.tables_list,
                    functions_mode=target.graphql_config.functions_mode,
                    functions_list=target.graphql_config.functions_list,
                )
            )
        elif self.graphql_config and not target.graphql_config:
            operations.append(RemoveGraphQLConfig())

        # ── Bucket removals last (irreversible: a memory bucket loses its files) ──
        operations.extend(deferred_remove_buckets)

        return operations

    @staticmethod
    def _find_equivalent_unique_index(
        target: IndexState,
        candidates: dict[str, IndexState],
        exclude: set[str],
    ) -> str | None:
        """
        Find a database index that already enforces a target UNIQUE index.

        Only a ``UNIQUE`` target qualifies: its purpose is the constraint, which
        any index with the same definition enforces whatever its name.  Other
        indexes keep being matched by name, so renaming one is still a change.

        Args:
            target: The index the models require
            candidates: The indexes the database holds for the table, by name
            exclude: Names that must not be reused — indexes the models declare
                themselves, or that already satisfy another target index

        Returns:
            The name of the equivalent database index, or None when there is none
        """
        if not target.unique:
            return None
        for name, candidate in candidates.items():
            if name in exclude:
                continue
            if replace(candidate, name=target.name) == target:
                return name
        return None

    @staticmethod
    def _create_index_from_state(table_name: str, idx: IndexState) -> "CreateIndex":
        """Build a ``CreateIndex`` operation from an ``IndexState``."""
        from .operations import CreateIndex

        return CreateIndex(
            table=table_name,
            name=idx.name,
            fields=idx.fields,
            unique=idx.unique,
            search_analyzer=idx.search_analyzer,
            bm25=idx.bm25,
            highlights=idx.highlights,
            hnsw=idx.hnsw,
            dimension=idx.dimension,
            dist=idx.dist,
            vector_type=idx.vector_type,
            efc=idx.efc,
            m=idx.m,
            concurrently=idx.concurrently,
        )

    def clone(self) -> "SchemaState":
        """Create a deep copy of this schema state."""
        import copy

        return copy.deepcopy(self)

    def add_table(self, table: TableState) -> None:
        """Add a table to the schema."""
        self.tables[table.name] = table

    def remove_table(self, name: str) -> None:
        """Remove a table from the schema."""
        if name in self.tables:
            del self.tables[name]

    def get_table(self, name: str) -> TableState | None:
        """Get a table by name."""
        return self.tables.get(name)

    def __repr__(self) -> str:
        return f"SchemaState(tables={list(self.tables.keys())}, migrations={len(self.applied_migrations)})"
