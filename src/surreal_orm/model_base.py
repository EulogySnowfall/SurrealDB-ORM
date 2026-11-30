import logging
import weakref
from collections.abc import Collection
from datetime import UTC, datetime
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    Self,
    TypeVar,
    get_args,
    get_origin,
    overload,
)
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, PrivateAttr, model_validator

from surreal_sdk.exceptions import PayloadTooLargeError, QueryError, TransactionConflictError
from surreal_sdk.files import FileInfo, FileRef
from surreal_sdk.protocol.cbor import RecordId
from surreal_sdk.types import QueryResponse

from . import signals as model_signals
from .cache import QueryCache
from .connection_manager import SurrealDBConnectionManager
from .debug import _elapsed_ms, _log_query, _start_timer
from .surreal_function import SurrealFunc
from .types import SchemaMode, TableType
from .utils import SAFE_IDENTIFIER_RE as _SAFE_IDENTIFIER_RE
from .utils import format_thing, parse_record_id

if TYPE_CHECKING:
    from surreal_sdk.connection.base import BaseSurrealConnection
    from surreal_sdk.transaction import BaseTransaction, HTTPTransaction

    from .fields.file import _FileMarker
    from .graph import GraphDirection
    from .q import Q
    from .query_set import QuerySet


class SurrealDbError(Exception):
    """Error from SurrealDB operations."""

    pass


logger = logging.getLogger(__name__)

# Raised when an update/merge affects no records. SurrealDB returns an empty
# result both when the target row does not exist and when row-level
# PERMISSIONS deny the write; in either case the update did not happen, so we
# surface it instead of silently no-opping (mirrors the create-path guard).
_UPDATE_NO_RECORD_MSG = (
    "Can't update data, no record affected for {thing} (record may not exist or the write was denied by permissions)."
)


def _has_image_signature(data: bytes | bytearray | memoryview) -> bool:
    """Whether *data* starts with a PNG, JPEG, GIF or WebP signature (what ``ImageField`` accepts)."""
    head = bytes(memoryview(data)[:12])
    return head.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a")) or (
        head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    )


def _key_segment(text: str) -> str:
    """Write *text* as exactly one segment of a file key.

    Every character but letters, digits and ``_.-~`` is percent-encoded
    (``/`` → ``%2F``, ``%`` → ``%25``), and a segment that would read ``.`` or
    ``..`` has its dots encoded too, so two different texts never give the
    same segment and no text gives a segment that ``FileRef`` refuses.
    """
    segment = quote(text, safe="")
    return segment.replace(".", "%2E") if segment in (".", "..") else segment


def _raise_on_statement_error(response: QueryResponse, query: str) -> None:
    """Raise if SurrealDB rejected a statement of *response*.

    ``client.query()`` raises only on an RPC-level failure. A statement the
    server rejects — a write conflict, a failed ``ASSERT``, an argument of the
    wrong type — comes back inside a *successful* RPC as ``status: ERR``, with
    no records. Reading only the records turns that rejection into ``[]``,
    indistinguishable from an update that matched nothing, and hides a conflict
    from ``@retry_on_conflict`` (#233).

    Raises:
        TransactionConflictError: The server reported a retryable conflict.
        QueryError: Any other rejected statement; carries the server message
            and the query.
    """
    for statement in response.results:
        if statement.is_error:
            error = QueryError(str(statement.result), query=query)
            if TransactionConflictError.is_conflict_error(error):
                raise TransactionConflictError(error.message) from error
            raise error


# Names a query attached to each instance (annotations, ``_knn_distance``,
# ``Prefetch(to_attr=...)``), which save(), update() and QuerySet.bulk_upsert()
# never write. Keyed by ``id(instance)`` (a model instance is not hashable) and
# dropped by a ``weakref.finalize`` when the instance is collected, so an id is
# never reused while its entry exists. Kept outside the model data: validated
# input can neither supply nor change it. See _attached_names().
_ATTACHED_NAMES: dict[int, frozenset[str]] = {}

# Key that the attached names were once stored under in the instance data. A
# value under this key in validated input names nothing and is never written.
_ATTACHED_KEY = "_sorm_attached"

# Key of the attached names in an instance's pickle state (see __getstate__).
# Pickle state is not validated input: Pydantic's own keys all start with "__".
_PICKLED_NAMES_KEY = "_sorm_attached_names"

# Global registry of all SurrealDB models for migration introspection
_MODEL_REGISTRY: list[type["BaseSurrealModel"]] = []

# TypeVar for @overload on get_related() — binds to any BaseSurrealModel subclass
_M = TypeVar("_M", bound="BaseSurrealModel")


def get_registered_models() -> list[type["BaseSurrealModel"]]:
    """
    Get all registered SurrealDB models.

    Returns:
        List of all model classes that inherit from BaseSurrealModel
    """
    return _MODEL_REGISTRY.copy()


def clear_model_registry() -> None:
    """
    Clear the model registry. Useful for testing.
    """
    _MODEL_REGISTRY.clear()


def _parse_record_id(record_id: Any) -> str | None:
    """
    Parse a record ID from various formats.
    SurrealDB returns IDs as 'table:id' strings or RecordId objects (with CBOR).
    """
    if record_id is None:
        return None

    # Handle RecordId objects from CBOR responses
    # Import here to avoid circular imports
    from surreal_sdk.protocol.cbor import RecordId

    if isinstance(record_id, RecordId):
        # RecordId.id can be a string or another RecordId (nested)
        id_value = record_id.id
        if isinstance(id_value, RecordId):
            # Nested RecordId - extract the innermost id
            return str(id_value.id)
        return str(id_value)

    record_str = str(record_id)
    if ":" in record_str:
        return record_str.split(":", 1)[1]
    return record_str


def _parse_datetime(value: Any) -> Any:
    """
    Parse a datetime value from SurrealDB.

    SurrealDB returns datetime in different formats depending on the protocol:
    - JSON: ISO 8601 strings (e.g., "2026-02-02T13:21:23.641315924Z")
    - CBOR: Can be Python datetime objects, or [seconds, nanoseconds] arrays
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            # Try parsing ISO format (with or without timezone)
            # SurrealDB returns format like "2026-02-02T13:21:23.641315924Z"
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            pass
    if isinstance(value, (list, tuple)) and len(value) == 2:
        # CBOR format: [seconds_since_epoch, nanoseconds]
        try:
            seconds, nanoseconds = value
            # Convert nanoseconds to microseconds (Python datetime precision)
            microseconds = nanoseconds // 1000
            return datetime.fromtimestamp(seconds, tz=UTC).replace(microsecond=microseconds)
        except (TypeError, ValueError, OSError):
            pass
    return value  # Return as-is if we can't parse


def _is_datetime_field(field_type: Any) -> bool:
    """Check if a field type is datetime or Optional[datetime]."""
    import types
    from typing import Union

    origin = get_origin(field_type)
    if origin is not None:
        # Only check Union types (Optional, X | Y) — not list, dict, etc.
        if origin is Union or origin is getattr(types, "UnionType", None):
            args = get_args(field_type)
            return datetime in args
        return False
    return field_type is datetime


def _escape_column(column: str) -> str:
    r"""Write *column* as a SurrealQL field name.

    An identifier is written as it is. Any other name is written in the
    backtick-delimited form, where SurrealDB reads ``\`` as an escape
    character: a backslash becomes ``\\`` and a backtick ``\``` (backslash
    first, so the one added before a backtick is not doubled), the rule
    ``escape_record_id()`` applies to record ids.
    """
    if _SAFE_IDENTIFIER_RE.fullmatch(column):
        return column
    escaped = column.replace("\\", "\\\\").replace("`", "\\`")
    return f"`{escaped}`"


def _convert_record_id_to_string(value: Any) -> Any:
    """
    Convert a RecordId object to its string representation.

    For non-id fields (like foreign keys), RecordId objects should be
    converted to "table:id" string format.

    Args:
        value: Any value, possibly a RecordId object

    Returns:
        String "table:id" if value is a RecordId, otherwise the original value
    """
    # Check if value is a RecordId from surreal_sdk (duck typing with module validation)
    # This avoids import path issues between src.surreal_sdk and surreal_sdk
    if (
        hasattr(value, "table")
        and hasattr(value, "id")
        and value.__class__.__name__ == "RecordId"
        and "surreal" in value.__class__.__module__
    ):
        return str(value)  # Returns "table:id" format
    return value


def to_record_id(value: Any) -> Any:
    """
    Convert a full record-ID string (table:id) into a ``RecordId`` object.

    A ``record<...>`` column rejects a bound string, so writes and filters on
    record links must send a ``RecordId``.  Anything that is not a full
    record-ID string is returned unchanged.

    Args:
        value: The value to convert

    Returns:
        A ``RecordId`` for a record-ID string, otherwise the original value

    Examples:
        to_record_id("users:abc123")   # RecordId(table="users", id="abc123")
        to_record_id("users:`7abc`")   # RecordId(table="users", id="7abc")
        to_record_id("abc123")         # "abc123"
    """
    if not isinstance(value, str):
        return value

    table, id_part = parse_record_id(value)
    if table is None or not _SAFE_IDENTIFIER_RE.fullmatch(table):
        return value

    return RecordId(table=table, id=id_part)


def record_link_to_str(value: Any) -> Any:
    """
    Render a model instance or ``RecordId`` as a ``"table:id"`` string.

    Inverse of :func:`to_record_id`.  Values that are neither are returned
    unchanged.

    Args:
        value: The value to convert

    Returns:
        The record link as a string, otherwise the original value

    Raises:
        ValueError: If a model instance has no ID yet.  An unsaved record
            cannot be referenced, and reporting it here beats the string
            schema's "Input should be a valid string".

    Examples:
        record_link_to_str(user_instance)                    # "users:alice"
        record_link_to_str(RecordId(table="users", id="a"))  # "users:a"
        record_link_to_str("users:alice")                    # "users:alice"
    """
    # Duck-typed like _convert_record_id_to_string: avoids import path
    # issues between src.surreal_orm and surreal_orm. The isinstance guard
    # keeps unrelated objects with a plain `record_id` attribute untouched.
    record_id = getattr(value, "record_id", None)
    if isinstance(record_id, RecordId):
        return str(record_id)
    if isinstance(value, RecordId):
        return str(value)
    if record_id is None and callable(getattr(value, "get_id", None)):
        raise ValueError(f"cannot reference an unsaved {type(value).__name__}; save it first")
    return value


def _to_record_link(value: Any, table: str | None) -> Any:
    """
    Convert a foreign-key value into a record link.

    Accepts the related model instance, a ``RecordId``, a full ``"table:id"``
    string, or - when the target table is known - a bare ID.  Anything else is
    returned unchanged.

    Args:
        value: The foreign-key value
        table: The target table, used to qualify a bare ID

    Returns:
        A ``RecordId``, or the original value
    """
    if isinstance(value, RecordId):
        return value

    value = record_link_to_str(value)

    # A bare ID is only resolvable against a known target table. A declared
    # "$var" filter reference never gets here: QuerySet._coerce_filter_value
    # leaves it alone, and every write path binds its values.
    if isinstance(value, str) and table:
        value_table, id_part = parse_record_id(value)
        if value_table is None:
            return RecordId(table=table, id=id_part)

    return to_record_id(value)


def _to_file_ref(value: Any) -> Any:
    """
    Convert a file-column value given as text into a ``FileRef``.

    SurrealDB never equates a bound string with a file pointer, so a filter,
    a ``QuerySet`` write or a :meth:`BaseSurrealModel.merge` given the
    ``"bucket:/key"`` text a model accepts would match nothing or be rejected
    (``merge()`` takes its keywords without Pydantic validation; it converts
    them in ``_coerce_foreign_keys()``).  The text is read with
    :meth:`FileRef.parse`, the one reader of that form; anything else (a
    ``FileRef``, ``None``) is returned unchanged.  No bucket check: a pointer
    to another bucket simply matches no row, and a typed column's own check
    rejects it on write.

    Args:
        value: The file-column value

    Returns:
        A ``FileRef``, or the original value

    Raises:
        ValueError: *value* is a string that is not a valid pointer.
    """
    if isinstance(value, str):
        return FileRef.parse(value)
    return value


def _resolve_target_table(model_name: str) -> str | None:
    """
    Resolve a :func:`ForeignKey` target model name to its table name.

    ``ForeignKey("Article")`` names the model, which may configure a different
    ``table_name``.  The table name itself is accepted too.  Returns ``None``
    when nothing matches, in which case a bare ID cannot be qualified.

    Walks the subclass tree rather than ``_MODEL_REGISTRY``, which
    :func:`clear_model_registry` empties.  The first match wins when two models
    share a name.

    Args:
        model_name: The target model name given to ForeignKey

    Returns:
        The target table name, or ``None`` when the target is unknown
    """
    models: list[type[BaseSurrealModel]] = []
    pending = BaseSurrealModel.__subclasses__()
    while pending:
        model = pending.pop()
        models.append(model)
        pending.extend(model.__subclasses__())

    for model in models:
        if model.__name__ == model_name:
            return model.get_table_name()
    for model in models:
        if model.get_table_name() == model_name:
            return model_name
    return None


class SurrealConfigDict(ConfigDict):
    """
    SurrealConfigDict is a configuration dictionary for SurrealDB models.

    Extends Pydantic's ConfigDict with SurrealDB-specific options for
    table types, schema modes, and authentication settings.

    Attributes:
        primary_key: The primary key field name for the model
        table_name: Override the default table name (default: class name)
        table_type: Table classification (NORMAL, USER, STREAM, HASH)
        schema_mode: Schema enforcement mode (SCHEMAFULL, SCHEMALESS)
        changefeed: Changefeed duration for STREAM tables (e.g., "7d")
        permissions: Table-level permissions dict {"select": "...", "update": "..."}
        identifier_field: Field used for signin (USER type, default: "email")
        password_field: Field containing password (USER type, default: "password")
        access_name: Custom DEFINE ACCESS name (USER type, default: "{table}_auth")
        token_duration: JWT token duration (USER type, default: "15m")
        session_duration: Session duration (USER type, default: "12h")
        signup_fields: Fields a caller may set at sign-up, besides the
            identifier and the password (USER type, e.g., ``["name"]``).  The
            ``SIGNUP`` clause of the access definition assigns only the
            identifier, the password, these fields and ``created_at``
            (``time::now()``); every other field keeps its schema ``DEFAULT``
            or model default, and ``signup()`` rejects any other keyword.
            Computed, ``server_fields``, read-only, ``id``, identifier,
            password and unknown names raise ``ValueError``.
        server_fields: List of field names that are server-generated and should
            be excluded from save/update operations (e.g., ["created_at", "updated_at"]).
            These fields are populated by SurrealDB's VALUE clause and should not be
            sent back during updates.
        connection: Named connection to use for this model (e.g., "analytics").
            When set, all queries for this model use the specified connection
            instead of "default".  Can be overridden at runtime with
            ``SurrealDBConnectionManager.using("name")``.
        view_query: AS SELECT ... clause for materialized views.  When set,
            the model is read-only (save/delete/merge/update raise TypeError).
        relation_in: IN table(s) for TYPE RELATION constraint.
        relation_out: OUT table(s) for TYPE RELATION constraint.
        enforced: Whether the TYPE RELATION constraint is enforced.
        comment: COMMENT text attached to the table definition.
        flexible_fields: List of field names that should use ``FLEXIBLE TYPE``
            in migrations.  FLEXIBLE allows nested structures (arrays inside
            objects, etc.) that would otherwise be stripped by SCHEMAFULL tables.
        with_refresh: Enable refresh tokens on the access definition
            (SurrealDB 3.0+).  When True, ``WITH REFRESH`` is added to the
            ``DEFINE ACCESS`` statement and signup/signin return a refresh
            token alongside the access token.
        grant_duration: Lifetime of refresh tokens (SurrealDB 3.0+, e.g.,
            ``"30d"``).  Only relevant when ``with_refresh=True``.  Maps to
            ``DURATION FOR GRANT`` in the access definition.
    """

    primary_key: str | None
    table_name: str | None
    table_type: TableType | None
    schema_mode: SchemaMode | None
    changefeed: str | None
    permissions: dict[str, str] | None
    identifier_field: str | None
    password_field: str | None
    access_name: str | None
    token_duration: str | None
    session_duration: str | None
    signup_fields: list[str] | None
    server_fields: list[str] | None
    connection: str | None
    view_query: str | None
    relation_in: str | list[str] | None
    relation_out: str | list[str] | None
    enforced: bool | None
    comment: str | None
    flexible_fields: list[str] | None
    with_refresh: bool | None
    grant_duration: str | None


class BaseSurrealModel(BaseModel):
    """
    Base class for models interacting with SurrealDB.

    All models that interact with SurrealDB should inherit from this class.
    Models are automatically registered for migration introspection.

    Field aliases are supported for mapping Python field names to different
    database column names:

    Example:
        class User(BaseSurrealModel):
            model_config = SurrealConfigDict(
                table_type=TableType.USER,
                schema_mode=SchemaMode.SCHEMAFULL,
            )

            id: str | None = None
            email: str
            password: Encrypted

        # With field alias (password in Python, password_hash in DB):
        class User(BaseSurrealModel):
            password: str = Field(alias="password_hash")
    """

    # Default config:
    # - populate_by_name: Accept both field name and alias when loading from DB
    # - validate_assignment: Auto-validate field assignments (e.g., ISO string → datetime)
    model_config = ConfigDict(
        populate_by_name=True,
        validate_assignment=True,
    )

    # Private attribute to track if this instance has been persisted to the database.
    # This helps distinguish between create (first save) and update (subsequent saves).
    _db_persisted: bool = PrivateAttr(default=False)

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """Register subclasses and process computed field defaults."""
        # Process computed fields BEFORE Pydantic processes the class.
        # __init_subclass__ runs inside type.__new__, before ModelMetaclass
        # calls complete_model_class(), so modifications here are visible
        # to Pydantic's field processing.
        from .fields.computed import _ComputedDefault, _get_computed_marker

        _computed: dict[str, str] = {}
        annotations = getattr(cls, "__annotations__", {})
        for name in list(vars(cls)):
            val = vars(cls).get(name)
            if isinstance(val, _ComputedDefault):
                _computed[name] = val.expression
                # Replace sentinel with None so Pydantic sees a valid default
                setattr(cls, name, None)
                # Store the expression on the marker inside the annotation
                marker = _get_computed_marker(annotations.get(name))
                if marker is not None:
                    marker.expression = val.expression
        if _computed:
            cls._computed_expressions = _computed  # type: ignore[attr-defined]

        super().__init_subclass__(**kwargs)
        # Only register concrete models, not intermediate base classes
        if cls.__name__ != "BaseSurrealModel" and not cls.__name__.startswith("_"):
            if cls not in _MODEL_REGISTRY:
                _MODEL_REGISTRY.append(cls)

    @classmethod
    def get_table_name(cls) -> str:
        """
        Get the table name for the model.

        Returns the table_name from model_config if set,
        otherwise returns the class name.
        """
        if hasattr(cls, "model_config"):
            table_name = cls.model_config.get("table_name", None)
            if isinstance(table_name, str):
                return table_name
        return cls.__name__

    @classmethod
    def _is_view(cls) -> bool:
        """Return True if this model is a read-only materialized view."""
        if hasattr(cls, "model_config"):
            return cls.model_config.get("view_query") is not None
        return False

    def _check_not_view(self) -> None:
        """Raise ``TypeError`` if this model is a materialized view."""
        if self.__class__._is_view():
            raise TypeError(f"Cannot modify materialized view '{self.__class__.get_table_name()}'")

    @classmethod
    def get_connection_name(cls) -> str:
        """Return the connection name for this model.

        Priority:
        1. ``using()`` context-manager override (contextvars)
        2. ``connection`` key in ``model_config``
        3. ``"default"``
        """
        # Context-var override takes highest priority
        active = SurrealDBConnectionManager.get_active_connection_name()
        if active is not None:
            return active
        # Model-level config
        if hasattr(cls, "model_config"):
            conn = cls.model_config.get("connection", None)
            if isinstance(conn, str):
                return conn
        return "default"

    @classmethod
    def get_table_type(cls) -> TableType:
        """
        Get the table type classification for the model.

        Returns:
            TableType enum value (default: NORMAL)
        """
        if hasattr(cls, "model_config"):
            table_type = cls.model_config.get("table_type", None)
            if isinstance(table_type, TableType):
                return table_type
        return TableType.NORMAL

    @classmethod
    def get_schema_mode(cls) -> SchemaMode:
        """
        Get the schema mode for the model.

        USER tables are always SCHEMAFULL.
        HASH tables default to SCHEMALESS.
        All others default to SCHEMAFULL.

        Returns:
            SchemaMode enum value
        """
        table_type = cls.get_table_type()

        # USER tables must be SCHEMAFULL
        if table_type == TableType.USER:
            return SchemaMode.SCHEMAFULL

        if hasattr(cls, "model_config"):
            schema_mode = cls.model_config.get("schema_mode", None)
            if isinstance(schema_mode, SchemaMode):
                return schema_mode

        # HASH tables default to SCHEMALESS
        if table_type == TableType.HASH:
            return SchemaMode.SCHEMALESS

        return SchemaMode.SCHEMAFULL

    @classmethod
    def get_changefeed(cls) -> str | None:
        """
        Get the changefeed duration for the model.

        Returns:
            Changefeed duration string (e.g., "7d") or None
        """
        if hasattr(cls, "model_config"):
            changefeed = cls.model_config.get("changefeed", None)
            return str(changefeed) if changefeed is not None else None
        return None

    @classmethod
    def get_permissions(cls) -> dict[str, str]:
        """
        Get the table permissions for the model.

        Returns:
            Dict of permission type to condition expression
        """
        if hasattr(cls, "model_config"):
            permissions = cls.model_config.get("permissions", None)
            if isinstance(permissions, dict):
                return permissions
        return {}

    @classmethod
    def get_identifier_field(cls) -> str:
        """
        Get the identifier field for USER type tables.

        Returns:
            Field name used for signin (default: "email")
        """
        if hasattr(cls, "model_config"):
            field = cls.model_config.get("identifier_field", None)
            if isinstance(field, str):
                return field
        return "email"

    @classmethod
    def get_password_field(cls) -> str:
        """
        Get the password field for USER type tables.

        Returns:
            Field name containing password (default: "password")
        """
        if hasattr(cls, "model_config"):
            field = cls.model_config.get("password_field", None)
            if isinstance(field, str):
                return field
        return "password"

    @classmethod
    async def define_table(cls) -> str:
        """
        Generate and apply DEFINE TABLE + DEFINE FIELD statements for this model.

        Introspects the model's fields and config to produce the complete
        schema definition, then executes it against the database.

        Returns:
            The combined SurrealQL statements that were executed.

        Example::

            class User(BaseSurrealModel):
                model_config = SurrealConfigDict(
                    table_name="users",
                    table_type=TableType.USER,
                )
                email: str
                name: str
                password: Encrypted

            await User.define_table()
            # Executes, per field, a create-or-update pair:
            #   DEFINE TABLE OVERWRITE users SCHEMAFULL;
            #   DEFINE FIELD IF NOT EXISTS email ON users TYPE string;
            #   ALTER FIELD email ON users TYPE string DROP FLEXIBLE ... DROP COMMENT;
            #   ...

        Each field is created when missing and otherwise altered, so calling
        this twice is not an error, and clauses the model does not describe —
        a field ``PERMISSIONS`` set by hand — are left as the database has them.
        """
        from .migrations.executor import _check_statements
        from .migrations.introspector import ModelIntrospector
        from .migrations.operations import AddField, AlterTable, _render_create_or_alter_field

        introspector = ModelIntrospector([cls])
        table_state = introspector._introspect_model(cls)

        # OVERWRITE, so that calling this twice is not an error: a plain
        # DEFINE TABLE is rejected once the table exists ("The table 'x'
        # already exists"), which meant a changed PERMISSIONS clause never
        # reached an existing table.  The state carries every definition field,
        # including the view and relation clauses, so there is nothing to spell
        # out here a second time.
        statements = [AlterTable.from_table_state(table_state).forwards()]

        # For USER tables, skip the VALUE clause on encrypted fields
        # because define_access() SIGNUP already handles password hashing.
        # Having both causes double-hashing (argon2(argon2(plaintext))).
        is_user_table = table_state.table_type == TableType.USER.value

        for _field_name, field_state in table_state.fields.items():
            add_field = AddField.from_field_state(table_state.name, field_state)
            if is_user_table and add_field.encrypted:
                add_field.encrypted = False
            # Applying a model's schema twice must not fail with "The field 'x'
            # already exists", yet DEFINE FIELD OVERWRITE reset every clause the
            # model does not describe — a field's PERMISSIONS went back to FULL
            # on every call (#195). Create if missing, then alter.
            statements.append(_render_create_or_alter_field(add_field))

        combined_sql = "\n".join(statements)

        conn_name = cls.get_connection_name()
        client = await SurrealDBConnectionManager.get_client(conn_name)
        response = await client.query(combined_sql)
        # client.query() only raises on an RPC-level failure; a rejected
        # statement comes back as a successful RPC carrying status: ERR, so
        # without this the schema silently failed to apply. in_migration=False:
        # a compatibility-level-4 refusal cannot be fixed from here (no
        # MIGRATE EXISTING ROWS), so its remedy points to a migration.
        _check_statements(response, combined_sql, f"define_table({cls.__name__})", in_migration=False)

        return combined_sql

    @classmethod
    def get_index_primary_key(cls) -> str | None:
        """
        Get the primary key field name for the model.
        """
        if hasattr(cls, "model_config"):  # pragma: no cover
            primary_key = cls.model_config.get("primary_key", None)
            if isinstance(primary_key, str):
                return primary_key

        return None

    @classmethod
    def get_server_fields(cls) -> set[str]:
        """
        Get the list of server-generated field names.

        Server fields are populated by SurrealDB (e.g., via VALUE time::now())
        and should be excluded from save/update operations.  Computed fields
        (defined with :class:`~surreal_orm.fields.Computed`) are automatically
        included.

        Returns:
            Set of field names to exclude from save/update operations.
        """
        fields: set[str] = set()
        if hasattr(cls, "model_config"):
            server_fields = cls.model_config.get("server_fields", None)
            if isinstance(server_fields, list):
                fields.update(server_fields)
        # Auto-include computed fields
        computed = getattr(cls, "_computed_expressions", None)
        if computed:
            fields.update(computed.keys())
        return fields

    def _attach_value(self, name: str, value: Any) -> None:
        """Attach a value computed by a query (an annotation, a prefetch) to the instance.

        The value is set without validation and the name is remembered, so
        ``save()`` (and ``QuerySet.bulk_create()``, which saves through it),
        ``update()`` and ``QuerySet.bulk_upsert()`` never write it: on a model with
        ``extra="allow"``, the next validated assignment would otherwise move it
        into the model's extra fields, and the next save would store it as a
        column. A model field is set but never remembered.
        """
        object.__setattr__(self, name, value)
        if name not in type(self).model_fields:
            self._set_attached_names(self._attached_names() | {name})

    def _set_attached_names(self, names: frozenset[str]) -> None:
        """Record ``names`` as this instance's attached names (replacing any previous set)."""
        key = id(self)
        if key not in _ATTACHED_NAMES:
            # The callback only cleans this dict: nothing to do at interpreter exit.
            weakref.finalize(self, _ATTACHED_NAMES.pop, key, None).atexit = False
        _ATTACHED_NAMES[key] = names

    def _attached_names(self) -> frozenset[str]:
        """The names attached by :meth:`_attach_value` that are not model fields.

        The names are kept outside the model data, in a module registry keyed by
        the instance. Not in a Pydantic private attribute: ``BaseModel.__eq__``
        compares ``__pydantic_private__``, so an instance with an attached value
        would no longer equal the same record loaded without it. Not in the
        instance ``__dict__`` either: on a model with ``extra="allow"`` a
        validated assignment moves every non-field ``__dict__`` key into the
        extra fields, where validated input can supply the same key. Nothing
        that :meth:`model_validate`, ``__init__`` or :meth:`from_db` accepts can
        change this set; copies get their own entry (see :meth:`__copy__`).
        """
        names = _ATTACHED_NAMES.get(id(self), frozenset())
        return names - type(self).model_fields.keys()

    def _write_excluded_names(self) -> set[str]:
        """Names every write path leaves out of the dump, on top of ``id`` and server fields.

        The attached names, plus the reserved ``_sorm_attached`` key so that an
        extra value under it is never stored.
        """
        return {*self._attached_names(), _ATTACHED_KEY}

    def __copy__(self) -> Self:
        """Shallow copy (``copy.copy``, ``model_copy()``) carrying the attached names.

        The copy carries the attached values in its own ``__dict__``, so it gets
        the same names under its own registry entry: an attach on one never
        changes what the other's writes exclude.
        """
        copied = super().__copy__()
        names = self._attached_names()
        if names:
            copied._set_attached_names(names)
        return copied

    def __deepcopy__(self, memo: dict[int, Any] | None = None) -> Self:
        """Deep copy (``copy.deepcopy``, ``model_copy(deep=True)``) carrying the attached names."""
        copied = super().__deepcopy__(memo)
        names = self._attached_names()
        if names:
            copied._set_attached_names(names)
        return copied

    def __getstate__(self) -> dict[Any, Any]:
        """Pickle state: Pydantic's, plus the attached names.

        The registry is keyed by ``id(self)``, which does not survive pickling,
        while the attached values travel in ``__dict__``. Without the names, an
        unpickled instance on a model with ``extra="allow"`` would write those
        values as columns once a validated assignment moves them into the extra
        fields.
        """
        state = super().__getstate__()
        names = self._attached_names()
        if names:
            state[_PICKLED_NAMES_KEY] = sorted(names)
        return state

    def __setstate__(self, state: dict[Any, Any]) -> None:
        """Restore the Pydantic state and re-register the attached names it carries.

        Only ``str`` names that are not model fields are kept.
        """
        state = dict(state)
        pickled = state.pop(_PICKLED_NAMES_KEY, None)
        super().__setstate__(state)
        if isinstance(pickled, list):
            fields = type(self).model_fields.keys()
            names = frozenset(name for name in pickled if isinstance(name, str) and name not in fields)
            if names:
                self._set_attached_names(names)

    @classmethod
    def get_foreign_key_targets(cls) -> dict[str, str | None]:
        """
        Map each :func:`ForeignKey` field to the table it points at.

        These fields hold record links, so their values must reach SurrealDB as
        ``RecordId`` objects rather than strings.  The table is ``None`` when
        the target model is not registered, in which case only fully-qualified
        ``"table:id"`` values can be resolved.

        An optional foreign key — ``ForeignKey("User") | None`` or
        ``Optional[ForeignKey("User")]`` — is included: the marker is looked up
        through the union as well, the same way the migrations introspector
        finds it.

        Returns:
            Dict mapping foreign-key field name to target table name.
        """
        # Local import: fields.relation imports record_link_to_str from this
        # module at load time, so importing it at the top would be circular.
        from .fields.relation import _find_marker, _ForeignKeyMarker

        # A bare ForeignKey's marker is in FieldInfo.metadata; one wrapped in a
        # union stays on FieldInfo.annotation, which _find_marker searches too.
        targets: dict[str, str | None] = {}
        for name, field_info in cls.model_fields.items():
            marker = _find_marker(field_info.annotation, field_info.metadata, _ForeignKeyMarker)
            if marker is not None:
                targets[name] = _resolve_target_table(marker.to)
        return targets

    @classmethod
    def get_foreign_key_columns(cls) -> dict[str, str | None]:
        """
        Map each foreign-key *column* name to its target table.

        Filters and bulk writes address database columns, so an aliased
        :func:`ForeignKey` must be resolvable under its alias too.

        Returns:
            Dict mapping foreign-key column name — the field name and, when
            declared, its alias — to the target table name.
        """
        columns: dict[str, str | None] = {}
        for field_name, table in cls.get_foreign_key_targets().items():
            columns[field_name] = table
            alias = cls.model_fields[field_name].alias
            if alias:
                columns[alias] = table
        return columns

    @classmethod
    def get_file_columns(cls) -> dict[str, tuple[str, ...] | None]:
        """
        Map each file-pointer *column* name to the buckets it accepts.

        Experimental: follows SurrealDB's experimental ``files`` capability.

        Covers :class:`~surreal_orm.fields.FileField` /
        :class:`~surreal_orm.fields.ImageField` (also inside ``| None``) and a
        bare ``FileRef`` annotation.  Like :meth:`get_foreign_key_columns`,
        each field is listed under its name and, when declared, its alias, so
        filters and bulk writes can coerce ``"bucket:/key"`` text.

        Returns:
            Dict mapping column name to the field's bucket names, or ``None``
            for a bare ``FileRef`` annotation (any bucket).
        """
        # Local import: fields.relation imports record_link_to_str from this
        # module at load time, so importing it at the top would be circular.
        from .fields.file import _FileMarker
        from .fields.relation import _find_marker, _unwrap_union

        columns: dict[str, tuple[str, ...] | None] = {}
        for name, field_info in cls.model_fields.items():
            marker = _find_marker(field_info.annotation, field_info.metadata, _FileMarker)
            if marker is not None:
                buckets: tuple[str, ...] | None = marker.buckets
            elif FileRef in _unwrap_union(field_info.annotation):
                buckets = None
            else:
                continue
            columns[name] = buckets
            if field_info.alias:
                columns[field_info.alias] = buckets
        return columns

    def get_id(self) -> str | None:
        """
        Get the ID of the model instance.
        """
        if hasattr(self, "id"):
            id_value = self.id
            return str(id_value) if id_value is not None else None

        if hasattr(self, "model_config"):
            primary_key = self.model_config.get("primary_key", None)
            if isinstance(primary_key, str) and hasattr(self, primary_key):
                primary_key_value = getattr(self, primary_key)
                return str(primary_key_value) if primary_key_value is not None else None

        return None  # pragma: no cover

    @property
    def record_id(self) -> RecordId | None:
        """
        This record's full identity as a ``RecordId`` — the ``Model.pk`` analog.

        Use it wherever a value is bound against a ``record<...>`` column,
        e.g. ``variables={"a": author.record_id}``; ``str(instance.record_id)``
        gives the ``"table:id"`` string form.  Not a Pydantic field, so it is
        never serialized; a model that declares its own ``record_id`` field
        shadows it (Pydantic warns).

        Returns:
            The ``RecordId``, or ``None`` when the instance has no ID yet.
        """
        record_id = self.get_id()
        if record_id is None:
            return None
        return RecordId(table=self.get_table_name(), id=record_id)

    @classmethod
    def from_db(cls, record: dict[str, Any] | list[Any] | None) -> Self | list[Self]:
        """
        Create an instance from a SurrealDB record.

        This method handles type coercion for fields that need special handling:
        - datetime fields: SurrealDB may return ISO strings or Python datetime objects
          with timezone info that needs normalization for Pydantic validation.
        - id field: RecordId objects from CBOR responses are converted to strings.
        """
        if record is None:
            raise cls.DoesNotExist("Record not found.")

        if isinstance(record, list):
            return [cls.from_db(rs) for rs in record]  # type: ignore

        # Preprocess record data before Pydantic validation
        # This handles datetime parsing and RecordId conversion
        processed_record = cls._preprocess_db_record(record)

        instance = cls(**processed_record)
        instance._db_persisted = True
        # Clear fields_set so DB-loaded fields aren't considered "user-set"
        # This allows exclude_unset=True to work correctly on subsequent saves
        object.__setattr__(instance, "__pydantic_fields_set__", set())
        return instance

    @classmethod
    def _preprocess_db_record(cls, record: dict[str, Any]) -> dict[str, Any]:
        """
        Preprocess a database record before Pydantic validation.

        Handles type coercion for:
        - datetime fields: Parse ISO strings and normalize timezone-aware datetimes
        - id field: Convert RecordId objects to just the ID part (strips table prefix)
        - Other fields with RecordId: Convert to "table:id" string format

        This preprocessing ensures that values from SurrealDB (especially via CBOR)
        are in formats that Pydantic can validate correctly.
        """
        field_types = cls.model_fields
        processed: dict[str, Any] = {}

        for key, value in record.items():
            if key == "id":
                # For the 'id' field, extract just the ID part (strip table prefix)
                value = _parse_record_id(value)
            else:
                # For other fields, convert RecordId objects to "table:id" strings
                # This is needed for foreign key fields that reference other records
                value = _convert_record_id_to_string(value)

                # Check if this field is a datetime type and parse if needed
                if key in field_types:
                    field_info = field_types[key]
                    if _is_datetime_field(field_info.annotation):
                        value = _parse_datetime(value)

            processed[key] = value

        return processed

    @model_validator(mode="before")
    @classmethod
    def set_data(cls, data: Any) -> Any:
        """
        Parse the ID from SurrealDB format (table:id) to just id.
        """
        if isinstance(data, dict):  # pragma: no cover
            if "id" in data:
                data["id"] = _parse_record_id(data["id"])
            return data
        return data  # Always return data, even for non-dict input

    def _update_from_db(self, record: dict[str, Any]) -> None:
        """
        Update instance fields from a database record without marking them as user-set.

        This preserves the original __pydantic_fields_set__ so that exclude_unset=True
        continues to work correctly on subsequent saves.

        Also handles type coercion for datetime fields (SurrealDB returns ISO strings).

        Args:
            record: Dictionary of field values from the database.
        """
        # Store original fields_set to preserve user-set tracking
        original_fields_set = self.__pydantic_fields_set__.copy()

        # Get field type annotations for datetime parsing
        field_types = self.__class__.model_fields
        # An aliased field is stored in its alias column; a column named after
        # the field itself is read only when the alias column is absent.
        field_of = self._alias_columns()

        for column, value in record.items():
            key = field_of.get(column, column)
            info = field_types.get(column)
            if key == column and info is not None and info.alias and info.alias in record:
                continue
            if key == "id":
                # For the 'id' field, extract just the ID part (strip table prefix)
                value = _parse_record_id(value)
            else:
                # For other fields, convert RecordId objects to "table:id" strings
                value = _convert_record_id_to_string(value)

                # Check if this field is a datetime type and parse if needed
                if key in field_types:
                    field_info = field_types[key]
                    if _is_datetime_field(field_info.annotation):
                        value = _parse_datetime(value)

            if hasattr(self, key):
                setattr(self, key, value)

        # Restore original fields_set - only user-set fields should be marked
        # DB-loaded fields should not be considered as "set" for exclude_unset
        object.__setattr__(self, "__pydantic_fields_set__", original_fields_set)

        # Mark as persisted since we just loaded data from DB
        self._db_persisted = True

    async def refresh(self) -> None:
        """
        Refresh the model instance from the database.
        """
        record_id = self.get_id()
        if not record_id:
            raise SurrealDbError("Can't refresh data, not recorded yet.")  # pragma: no cover

        client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
        thing = format_thing(self.get_table_name(), record_id)
        result = await client.select(thing)

        # SDK returns RecordsResponse with .records list
        if result.is_empty:
            raise SurrealDbError("Can't refresh data, no record found.")  # pragma: no cover

        record = result.first
        if record is None:
            raise SurrealDbError("Can't refresh data, no record found.")  # pragma: no cover

        # Update instance fields without marking them as user-set
        self._update_from_db(record)
        return None

    def _restore_datetime_fields(self, data: dict[str, Any]) -> dict[str, Any]:
        """Re-inject ``datetime`` objects that Pydantic may have stringified.

        ``model_dump(mode="python")`` preserves ``datetime`` by default, but
        custom Pydantic serializers or sub-model configs can convert them to
        ISO strings.  This method detects such cases and restores the original
        ``datetime`` object from the model instance so that the CBOR encoder
        sends a datetime rather than a string. A naive one is read as UTC
        there, with a ``RuntimeWarning``.

        Handles aliased fields: when ``model_dump(by_alias=True)`` is used,
        dict keys may be aliases rather than Python field names.
        """
        field_types = self.__class__.model_fields
        # Build alias → field_name mapping so aliased keys are resolved
        alias_to_field: dict[str, str] = {}
        for field_name, field_info in field_types.items():
            if field_info.alias:
                alias_to_field[field_info.alias] = field_name
        for key, value in data.items():
            if isinstance(value, str):
                field_name = alias_to_field.get(key, key)
                if field_name in field_types:
                    if _is_datetime_field(field_types[field_name].annotation):
                        original = getattr(self, field_name, None)
                        if isinstance(original, datetime):
                            data[key] = original
        return data

    def _coerce_foreign_keys(self, data: dict[str, Any]) -> dict[str, Any]:
        """Wrap foreign-key and file-pointer values before writing.

        ``model_dump()`` renders a :func:`ForeignKey` as a ``"table:id"``
        string, which a ``record<...>`` column rejects.  A bare ID is qualified
        with the target model's table.

        A file column (:meth:`get_file_columns`) given as ``"bucket:/key"``
        text becomes a ``FileRef`` through :func:`_to_file_ref`.  ``save()``
        and ``update()`` already hold a ``FileRef`` (Pydantic validated the
        field), but :meth:`merge` takes its keywords as they are: without this
        step the text was stored as a string, which a ``file<...>`` column
        rejects and no file filter matches.  Invalid text raises
        ``ValueError`` here, before any request.

        Handles aliased fields: when ``model_dump(by_alias=True)`` is used,
        dict keys may be aliases rather than Python field names.

        Returns:
            A new dict with foreign-key and file values converted (*data*
            itself when the model has neither).
        """
        fk_targets = self.__class__.get_foreign_key_targets()
        file_columns = self.__class__.get_file_columns()
        if not fk_targets and not file_columns:
            return data

        coerced = dict(data)
        for field_name, table in fk_targets.items():
            alias = self.__class__.model_fields[field_name].alias
            key = alias if alias and alias in coerced else field_name
            if key in coerced:
                coerced[key] = _to_record_link(coerced[key], table)
        for column in file_columns:
            if column in coerced:
                coerced[column] = _to_file_ref(coerced[column])
        return coerced

    async def save(
        self,
        tx: "BaseTransaction | None" = None,
        server_values: dict[str, "SurrealFunc"] | None = None,
        extra_vars: dict[str, Any] | None = None,
    ) -> Self:
        """
        Save the model instance to the database.

        For persisted records: uses merge() for partial update, only sending
        explicitly set fields (preserving server-side values like timestamps).
        For new records with ID: uses upsert() to create or fully replace.
        For new records without ID: uses create() to auto-generate an ID.

        Signals:
            - pre_save: Sent before the save operation.
            - around_save: Wraps the DB operation (generator-based).
            - post_save: Sent after the save operation completes.

        Args:
            tx: Optional transaction to use for this operation.
                If provided, the operation will be part of the transaction.
            server_values: Optional dict of field names to :class:`SurrealFunc`
                instances. These values are embedded as raw SurrealQL expressions
                in the query (e.g., ``time::now()``). Only use with developer-controlled
                values, never with user input.
            extra_vars: Optional dict of additional query variables to bind.
                Use this when ``server_values`` contain ``SurrealFunc`` expressions
                that reference bound parameters (e.g.,
                ``SurrealFunc("crypto::argon2::generate($password)")``).

        Example:
            # Without transaction
            await user.save()

            # With server-side functions
            from surreal_orm import SurrealFunc
            await player.save(server_values={
                "joined_at": SurrealFunc("time::now()"),
                "last_ping": SurrealFunc("time::now()"),
            })

            # With bound parameter references
            await user.save(
                server_values={
                    "password_hash": SurrealFunc("crypto::argon2::generate($password)"),
                },
                extra_vars={"password": raw_password},
            )

            # With transaction
            async with await SurrealDBConnectionManager.transaction() as tx:
                await user.save(tx=tx)
        """
        self._check_not_view()

        # Determine if this is a create or update
        created = not self._db_persisted

        # Send pre_save signal
        await model_signals.pre_save.send(
            sender=self.__class__,
            instance=self,
            created=created,
            tx=tx,
        )

        # Build exclude set: always exclude 'id' and any server-generated fields,
        # and the values a query attached to the instance (never columns).
        exclude_fields = {"id"} | self.get_server_fields()
        id = self.get_id()
        table = self.get_table_name()
        data = self.model_dump(exclude=exclude_fields | self._write_excluded_names(), exclude_unset=True, by_alias=True)
        data = self._restore_datetime_fields(data)
        data = self._coerce_foreign_keys(data)

        # Merge server-side function values
        if server_values:
            for key, val in server_values.items():
                if not _SAFE_IDENTIFIER_RE.fullmatch(key):
                    raise ValueError(f"Invalid server_values key {key!r}; keys must be valid identifiers.")
                if key in exclude_fields:
                    raise ValueError(f"server_values may not set reserved or server-generated field: {key!r}")
                if not isinstance(val, SurrealFunc):
                    raise TypeError(
                        f"All server_values must be SurrealFunc instances; got {type(val).__name__!r} for key {key!r}."
                    )
            data.update(server_values)

        # Wrap the DB operation with around_save signal
        async with model_signals.around_save.wrap(
            sender=self.__class__,
            instance=self,
            created=created,
            tx=tx,
        ):
            await self._execute_save(tx, table, id, data, created, extra_vars)

        # Send post_save signal
        await model_signals.post_save.send(
            sender=self.__class__,
            instance=self,
            created=created,
            tx=tx,
        )
        return self

    @staticmethod
    def _has_surreal_funcs(data: dict[str, Any]) -> bool:
        """Check if any values in the data dict are SurrealFunc instances."""
        return any(isinstance(v, SurrealFunc) for v in data.values())

    @staticmethod
    def _has_complex_nested_data(data: dict[str, Any]) -> bool:
        """Check if any values contain deeply nested structures.

        Returns ``True`` if any value is a dict with nested dicts/lists, or a
        list containing dicts.  These structures can trigger SurrealDB v2.6
        CBOR parameter-binding issues where nested objects are silently
        replaced with empty objects (GitHub Issue #55).
        """
        for value in data.values():
            if isinstance(value, dict) and value:
                for v in value.values():
                    if isinstance(v, (dict, list)):
                        return True
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        return True
        return False

    @staticmethod
    def _build_set_clause(
        data: dict[str, Any],
        *,
        escaped_columns: Collection[str] = (),
    ) -> tuple[str, dict[str, Any]]:
        """
        Build a ``SET field = value, ...`` clause from a data dict.

        SurrealFunc values are inlined as raw expressions; other values are
        bound as ``$_sv_<field>`` parameters.

        Args:
            data: Column names mapped to their values.
            escaped_columns: Names that may be written although they are not
                identifiers (a model field's alias such as ``first-name``).
                Such a column is written backtick-delimited and its value is
                bound as ``$_svq_<n>``, a name no ``_sv_<field>`` can take.
                Any other name that is not an identifier raises.

        Returns:
            A tuple of (set_clause_str, variables_dict).
        """
        set_parts: list[str] = []
        variables: dict[str, Any] = {}
        escaped = 0
        for field, value in data.items():
            if _SAFE_IDENTIFIER_RE.fullmatch(field):
                column, var_name = field, f"_sv_{field}"
            elif field in escaped_columns:
                column, var_name = _escape_column(field), f"_svq_{escaped}"
                escaped += 1
            else:
                raise ValueError(f"Invalid field name: {field!r}")
            if isinstance(value, SurrealFunc):
                set_parts.append(f"{column} = {value.expression}")
            else:
                set_parts.append(f"{column} = ${var_name}")
                variables[var_name] = value
        return ", ".join(set_parts), variables

    async def _execute_save_using_query(
        self,
        tx: "BaseTransaction | None",
        table: str,
        id: str | None,
        data: dict[str, Any],
        extra_vars: dict[str, Any] | None = None,
    ) -> None:
        """Build a SET-clause query from *data* and execute it.

        Shared implementation for :meth:`_execute_save_with_funcs` and
        :meth:`_execute_save_with_set_clause`.
        """
        set_clause, variables = self._build_set_clause(data)
        if extra_vars:
            conflicting = set(variables) & set(extra_vars)
            if conflicting:
                raise ValueError(
                    "extra_vars contains keys that conflict with internal "
                    f"bindings: {sorted(conflicting)}. "
                    "Use different variable names."
                )
            variables.update(extra_vars)

        is_update = self._db_persisted and id is not None
        thing: str | None = None
        if is_update:
            thing = format_thing(table, id)  # type: ignore[arg-type]
            query = f"UPDATE {thing} SET {set_clause};"
        elif id is not None:
            thing = format_thing(table, id)
            query = f"UPSERT {thing} SET {set_clause};"
        else:
            query = f"CREATE {table} SET {set_clause};"

        if tx is not None:
            start = _start_timer()
            result = await tx.query(query, variables)
            _log_query(query, variables, _elapsed_ms(start))
        else:
            client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
            start = _start_timer()
            result = await client.query(query, variables)
            _log_query(query, variables, _elapsed_ms(start))

        # A persisted UPDATE that affects no rows is a denied/missing write —
        # surface it (skipped for deferred HTTP transactions). Mirrors the
        # plain merge guard for the SurrealFunc / complex-nested-data paths.
        if is_update:
            self._raise_if_no_record_affected(result, thing or table, tx)

        if not self._db_persisted and result.all_records:
            record = result.all_records[0]
            if isinstance(record, dict):
                self._update_from_db(record)

        self._db_persisted = True

    async def _execute_save_with_funcs(
        self,
        tx: "BaseTransaction | None",
        table: str,
        id: str | None,
        data: dict[str, Any],
        created: bool,
        extra_vars: dict[str, Any] | None = None,
    ) -> None:
        """Execute save using raw query when data contains SurrealFunc values."""
        await self._execute_save_using_query(tx, table, id, data, extra_vars)

    async def _execute_save_with_set_clause(
        self,
        tx: "BaseTransaction | None",
        table: str,
        id: str | None,
        data: dict[str, Any],
        created: bool,
        extra_vars: dict[str, Any] | None = None,
    ) -> None:
        """Execute save using explicit SET clause for complex nested data.

        This path is used when data contains deeply nested dicts/lists to work
        around SurrealDB v2.6 CBOR variable-binding limitations where nested
        objects are silently replaced with empty objects (GitHub Issue #55).

        Each field is bound as a separate ``$_sv_<field>`` query variable via
        :meth:`_build_set_clause`, which SurrealDB handles more reliably than
        a single monolithic data parameter.
        """
        await self._execute_save_using_query(tx, table, id, data, extra_vars)

    def _raise_if_no_record_affected(
        self,
        result: Any,
        thing: str,
        tx: "BaseTransaction | None" = None,
    ) -> None:
        """Raise ``SurrealDbError`` when an update/merge affected no records.

        SurrealDB returns an empty result both when the target row is missing
        and when row-level ``PERMISSIONS`` deny the write; in either case the
        update did not happen, so we surface it instead of silently no-opping
        (mirrors the create-path "no record returned" guard).

        The check is skipped for transactions whose results are *deferred*:
        HTTP transactions batch statements and return an empty placeholder from
        each operation until ``commit()``, so an empty placeholder there is not
        a denied write and must not be treated as one.
        """
        if tx is not None and tx.defers_results:
            return
        if result is None or result.is_empty:
            raise SurrealDbError(_UPDATE_NO_RECORD_MSG.format(thing=thing))

    async def _execute_save(
        self,
        tx: "BaseTransaction | None",
        table: str,
        id: str | None,
        data: dict[str, Any],
        created: bool,
        extra_vars: dict[str, Any] | None = None,
    ) -> None:
        """Execute the actual save operation (wrapped by around_save signal)."""
        # If data contains SurrealFunc values, use raw query path
        if self._has_surreal_funcs(data):
            await self._execute_save_with_funcs(tx, table, id, data, created, extra_vars)
            return

        # If data contains complex nested dicts/lists, use SET-clause path
        # to work around SurrealDB v2.6 CBOR variable-binding limitations
        # (GitHub Issue #55).
        if self._has_complex_nested_data(data):
            await self._execute_save_with_set_clause(tx, table, id, data, created, extra_vars)
            return

        if tx is not None:
            # Use transaction
            if self._db_persisted and id is not None:
                # Already persisted: use merge for partial update
                thing = format_thing(table, id)
                result = await tx.merge(thing, data)
                # Surface a denied/missing update (skipped for deferred HTTP tx).
                self._raise_if_no_record_affected(result, thing, tx)
            elif id is not None:
                # New record with user-provided ID: use upsert
                thing = format_thing(table, id)
                await tx.upsert(thing, data)
                self._db_persisted = True
            else:
                # Auto-generate ID
                await tx.create(table, data)
                self._db_persisted = True
            return

        # Without transaction
        client = await SurrealDBConnectionManager.get_client(self.get_connection_name())

        if self._db_persisted and id is not None:
            # Already persisted: use merge for partial update
            thing = format_thing(table, id)
            start = _start_timer()
            result = await client.merge(thing, data)
            _log_query(f"MERGE {thing}", data, _elapsed_ms(start))
            # Mirror the create guard: a permission-denied (or missing-record)
            # update returns no affected records. Surface it instead of
            # silently no-opping, so callers can distinguish denied from done.
            self._raise_if_no_record_affected(result, thing)
            return

        if id is not None:
            # New record with user-provided ID: use upsert
            thing = format_thing(table, id)
            start = _start_timer()
            await client.upsert(thing, data)
            _log_query(f"UPSERT {thing}", data, _elapsed_ms(start))
            self._db_persisted = True
            return

        # Auto-generate the ID
        start = _start_timer()
        result = await client.create(table, data)
        _log_query(f"CREATE {table}", data, _elapsed_ms(start))

        # SDK returns RecordResponse
        if not result.exists:
            raise SurrealDbError("Can't save data, no record returned.")  # pragma: no cover

        # Update self's attributes from the database response
        record = result.record
        if isinstance(record, dict):
            self._update_from_db(record)
            return

        raise SurrealDbError("Can't save data, no record returned.")  # pragma: no cover

    async def update(self, tx: "BaseTransaction | None" = None) -> Any:
        """
        Update the model instance to the database.

        Uses merge() to only update the specified fields, preserving
        any fields that weren't explicitly set.

        Signals:
            - pre_update: Sent before the update operation.
            - around_update: Wraps the DB operation (generator-based).
            - post_update: Sent after the update operation completes.

        Args:
            tx: Optional transaction to use for this operation.
        """
        self._check_not_view()

        # Build exclude set: always exclude 'id' and any server-generated fields,
        # and the values a query attached to the instance (never columns).
        exclude_fields = {"id"} | self.get_server_fields() | self._write_excluded_names()
        data = self.model_dump(exclude=exclude_fields, exclude_unset=True, by_alias=True)
        data = self._restore_datetime_fields(data)
        # data keeps the original values for signals; only the wire copy is coerced
        wire_data = self._coerce_foreign_keys(data)
        record_id = self.get_id()

        if record_id is None:
            raise SurrealDbError("Can't update data, no id found.")

        # Send pre_update signal
        await model_signals.pre_update.send(
            sender=self.__class__,
            instance=self,
            update_fields=data,
            tx=tx,
        )

        thing = format_thing(self.get_table_name(), record_id)
        result_records: Any = None

        # Wrap the DB operation with around_update signal
        async with model_signals.around_update.wrap(
            sender=self.__class__,
            instance=self,
            update_fields=data,
            tx=tx,
        ):
            if tx is not None:
                start = _start_timer()
                await tx.merge(thing, wire_data)
                _log_query(f"UPDATE MERGE {thing}", wire_data, _elapsed_ms(start))
            else:
                client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
                start = _start_timer()
                result = await client.merge(thing, wire_data)
                _log_query(f"UPDATE MERGE {thing}", wire_data, _elapsed_ms(start))
                result_records = result.records

        # Send post_update signal
        await model_signals.post_update.send(
            sender=self.__class__,
            instance=self,
            update_fields=data,
            tx=tx,
        )
        return result_records

    @classmethod
    def get(cls, item: str) -> str:
        """
        Get the table name for the model.
        """
        return f"{cls.__name__}:{item}"

    async def merge(
        self,
        tx: "BaseTransaction | None" = None,
        refresh: bool = True,
        extra_vars: dict[str, Any] | None = None,
        **data: Any,
    ) -> Self:
        """
        Merge (partial update) the model instance in the database.

        Supports :class:`SurrealFunc` values for server-side expressions::

            await player.merge(last_ping=SurrealFunc("time::now()"))

        Signals:
            - pre_update: Sent before the merge operation.
            - around_update: Wraps the DB operation (generator-based).
            - post_update: Sent after the merge operation completes.

        Args:
            tx: Optional transaction to use for this operation.
            refresh: If True (default), refreshes the instance from the database
                after the update. Set to False to skip the extra SELECT round-trip
                when you don't need the updated values (e.g., fire-and-forget
                operations like presence pings). The instance may be stale after
                ``merge(refresh=False)``.
            extra_vars: Optional dict of additional query variables to bind.
                Use this when data contains :class:`SurrealFunc` expressions
                that reference bound parameters.
            **data: Fields to update. Values may be :class:`SurrealFunc` instances
                for server-side expressions. They skip Pydantic validation, so
                a foreign key is wrapped into a record link and a file column
                given as ``"bucket:/key"`` text into a ``FileRef`` before the
                request (invalid text raises ``ValueError`` first). A field
                declared with an alias may be given under its name or its alias
                and is written to the alias column, as :meth:`save` writes it
                (``first_name`` and ``**{"first-name": ...}`` both write
                ``first-name``); a keyword that is not a model field is written
                as given. The ``update_fields`` of the update signals carry
                the column names sent.

        Returns:
            Self: The updated model instance.

        Raises:
            ValueError: A field is given under both its name and its alias
                (before any request).
        """
        return await self._merge_columns(self._columns_by_alias(data), tx=tx, refresh=refresh, extra_vars=extra_vars)

    @classmethod
    def _columns_by_alias(cls, data: dict[str, Any]) -> dict[str, Any]:
        """Key *data* by column: a model field that has an alias becomes the alias.

        Alias keys and keys that are not model fields are kept as they are.

        Raises:
            ValueError: Two keys name the same column (a field and its alias).
        """
        columns: dict[str, Any] = {}
        given_as: dict[str, str] = {}
        for key, value in data.items():
            info = cls.model_fields.get(key)
            column = info.alias if info is not None and info.alias else key
            if column in columns:
                first = given_as[column]
                field = key if column != key else first
                raise ValueError(
                    f"merge() got field {field!r} under both its name and its alias {column!r}; pass only one of them."
                )
            columns[column] = value
            given_as[column] = key
        return columns

    @classmethod
    def _alias_columns(cls) -> dict[str, str]:
        """Map each model field alias to its field name."""
        return {info.alias: name for name, info in cls.model_fields.items() if info.alias}

    async def _merge_columns(
        self,
        data: dict[str, Any],
        *,
        tx: "BaseTransaction | None" = None,
        refresh: bool = True,
        extra_vars: dict[str, Any] | None = None,
    ) -> Self:
        """
        Merge ``data`` into the record: the body of :meth:`merge`.

        The columns come as a dict rather than as keywords, so a column named
        ``tx``, ``refresh`` or ``extra_vars`` is written like any other (the
        file helpers write one column whose name is the caller's field).
        Signals, ``QueryLogger`` entries, foreign-key and file coercion and the
        no-record-affected check are those of :meth:`merge`.

        Args:
            data: Columns to update. Not modified.
            tx: Optional transaction to use for this operation.
            refresh: Refresh the instance from the database after the update.
            extra_vars: Additional query variables for :class:`SurrealFunc`
                expressions.

        Returns:
            Self: The updated model instance.
        """
        self._check_not_view()

        data_set = {key: value for key, value in data.items()}
        # data_set keeps the original values for signals and the local setattr
        wire_data = self._coerce_foreign_keys(data_set)

        record_id = self.get_id()
        if not record_id:
            raise SurrealDbError(f"No Id for the data to merge: {data}")

        # Send pre_update signal
        await model_signals.pre_update.send(
            sender=self.__class__,
            instance=self,
            update_fields=data_set,
            tx=tx,
        )

        thing = format_thing(self.get_table_name(), record_id)

        # Wrap the DB operation with around_update signal
        async with model_signals.around_update.wrap(
            sender=self.__class__,
            instance=self,
            update_fields=data_set,
            tx=tx,
        ):
            result: Any
            if self._has_surreal_funcs(data_set):
                # Use raw query path for SurrealFunc values
                set_clause, variables = self._build_set_clause(wire_data, escaped_columns=self._alias_columns())
                if extra_vars:
                    conflicting = set(variables) & set(extra_vars)
                    if conflicting:
                        raise ValueError(
                            "extra_vars contains keys that conflict with "
                            f"internal bindings: {sorted(conflicting)}. "
                            "Use different variable names."
                        )
                    variables.update(extra_vars)
                query = f"UPDATE {thing} SET {set_clause};"
                if tx is not None:
                    start = _start_timer()
                    result = await tx.query(query, variables)
                    _log_query(query, variables, _elapsed_ms(start))
                else:
                    client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
                    start = _start_timer()
                    result = await client.query(query, variables)
                    _log_query(query, variables, _elapsed_ms(start))
                # Surface a denied/missing update (skipped for deferred HTTP tx).
                self._raise_if_no_record_affected(result, thing, tx)
                if refresh:
                    await self.refresh()
            elif tx is not None:
                start = _start_timer()
                field_of = self._alias_columns()
                non_identifiers = [key for key in wire_data if not _SAFE_IDENTIFIER_RE.fullmatch(key)]
                if not non_identifiers or any(key not in field_of for key in non_identifiers):
                    # Identifier keys only, or a non-identifier key that is not a
                    # declared alias (``x-y``, ``a.b``): tx.merge() checks the
                    # keys itself, and HTTPTransaction raises before queueing.
                    result = await tx.merge(thing, wire_data)
                    _log_query(f"MERGE {thing}", wire_data, _elapsed_ms(start))
                else:
                    # HTTPTransaction.merge() writes each key into the statement
                    # text and rejects one that is not an identifier, such as an
                    # alias column (``first-name``). One bound object keeps the
                    # MERGE semantics and never puts a key in the statement text.
                    # It is taken only when every such key is a declared alias,
                    # the names the SET path accepts (``escaped_columns``).
                    query = f"UPDATE {thing} MERGE $_mq;"
                    variables = {"_mq": wire_data}
                    result = await tx.query(query, variables)
                    _log_query(query, variables, _elapsed_ms(start))
                self._raise_if_no_record_affected(result, thing, tx)
                # Update local instance with merged data — from wire_data, so a
                # foreign key given as a model instance lands as "table:id".
                # An alias column is set through its field name.
                for key, value in wire_data.items():
                    name = field_of.get(key, key)
                    if hasattr(self, name):
                        setattr(self, name, _convert_record_id_to_string(value))
            else:
                client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
                start = _start_timer()
                result = await client.merge(thing, wire_data)
                _log_query(f"MERGE {thing}", wire_data, _elapsed_ms(start))
                # A permission-denied (or missing-record) merge affects no
                # records. Raise rather than silently returning self, so a
                # denied write is never mistaken for a successful one.
                self._raise_if_no_record_affected(result, thing)
                if refresh:
                    await self.refresh()

        # Send post_update signal
        await model_signals.post_update.send(
            sender=self.__class__,
            instance=self,
            update_fields=data_set,
            tx=tx,
        )
        return self

    async def delete(self, tx: "BaseTransaction | None" = None) -> None:
        """
        Delete the model instance from the database.

        Signals:
            - pre_delete: Sent before the delete operation.
            - around_delete: Wraps the DB operation (generator-based).
            - post_delete: Sent after the delete operation completes.

        Args:
            tx: Optional transaction to use for this operation.
        """
        self._check_not_view()

        record_id = self.get_id()
        if not record_id:
            raise SurrealDbError("Can't delete record without an ID.")

        # Send pre_delete signal
        await model_signals.pre_delete.send(
            sender=self.__class__,
            instance=self,
            tx=tx,
        )

        thing = format_thing(self.get_table_name(), record_id)

        # Wrap the DB operation with around_delete signal
        async with model_signals.around_delete.wrap(
            sender=self.__class__,
            instance=self,
            tx=tx,
        ):
            if tx is not None:
                start = _start_timer()
                await tx.delete(thing)
                _log_query(f"DELETE {thing}", {}, _elapsed_ms(start))
                logger.info(f"Record deleted (in transaction) -> {thing}.")
            else:
                client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
                start = _start_timer()
                result = await client.delete(thing)
                _log_query(f"DELETE {thing}", {}, _elapsed_ms(start))

                if not result.success:
                    raise SurrealDbError(f"Can't delete Record id -> '{record_id}' not found!")

                logger.info(f"Record deleted -> {result.deleted!r}.")

        # Send post_delete signal
        await model_signals.post_delete.send(
            sender=self.__class__,
            instance=self,
            tx=tx,
        )

    # ------------------------------------------------------------------
    # File storage helpers (experimental ``files`` capability)
    # ------------------------------------------------------------------

    def _file_field(self, field: str) -> "tuple[_FileMarker, str]":
        """The file marker and the column of the Python field *field*.

        Raises:
            ValueError: *field* is not a model field carrying a
                ``FileField`` / ``ImageField`` marker.
        """
        from .fields.file import _FileMarker
        from .fields.relation import _find_marker

        info = type(self).model_fields.get(field)
        marker = _find_marker(info.annotation, info.metadata, _FileMarker) if info is not None else None
        if info is None or marker is None:
            raise ValueError(f"{type(self).__name__}.{field} is not a FileField or ImageField")
        return marker, info.alias or field

    def _require_id_for(self, method: str) -> str:
        """The record id, or ``ValueError`` naming the helper that needs it."""
        record_id = self.get_id()
        if not record_id:
            raise ValueError(f"{type(self).__name__} instance has no id: save it before {method}()")
        return record_id

    async def upload_file(
        self,
        field: str,
        data: bytes | bytearray | memoryview,
        *,
        key: str | None = None,
        bucket: str | None = None,
        overwrite: bool = True,
    ) -> FileRef:
        """
        Store *data* as a file and point the file field *field* at it.

        Experimental: follows SurrealDB's experimental ``files`` capability.
        The server must be started with ``--allow-experimental=files``
        (``SURREAL_CAPS_ALLOW_EXPERIMENTAL=files``). A bucket defined without
        ``PERMISSIONS`` is ``FULL``: every record user can read and write
        every file in it.

        The file goes to *bucket*, or to the field's first bucket, under
        *key*, or under ``/<table>/<id>/<column>`` by default (the column is
        the field's alias when it has one; the id is percent-encoded into one
        segment, so ``a/b`` gives ``/<table>/a%2Fb/<column>`` and two records
        never share a default key). Then the record's column is set
        to the new pointer, through the same path as :meth:`merge` (update
        signals, ``QueryCache`` invalidation, ``QueryLogger``), without a
        refresh, and the local field is set. An ``ImageField`` accepts PNG,
        JPEG, GIF or WebP data only (checked on the first bytes).

        The upload uses the model's connection; when it is over that HTTP
        client's ``max_request_size`` (4 MiB by default), it goes over the
        WebSocket client of the same named connection (128 MiB by default)
        instead. The whole payload is held in memory. ``QueryLogger``
        records the file statement with the data replaced by ``"<N bytes>"``.

        **Not transactional.** File writes are not undone by a transaction,
        so the helper takes no ``tx=``. If the record update fails after the
        file was written (record deleted, permission denied), the error is
        raised and the file stays: it is not deleted, since the key may be
        the one the record already points to.

        **overwrite=False.** The helper first asks whether a file exists
        under the key, on the client it will upload with, and raises
        ``FileExistsError`` if one does: nothing is written, the record and
        the local field are unchanged and no signal is sent. Otherwise the
        file is written with ``file::put_if_not_exists``. Another writer that
        creates the file between the check and the put wins:
        ``put_if_not_exists`` keeps that writer's content, no error is
        raised, and the record then points at that writer's content. Use a
        unique ``key=`` when this matters.

        Args:
            field: The Python name of a ``FileField`` / ``ImageField``.
            data: The content.
            key: The file key (a leading ``/`` is added); default
                ``/<table>/<id>/<column>``.
            bucket: One of the field's buckets; default the first one.
            overwrite: ``True`` (default) replaces an existing file.

        Returns:
            The pointer now stored in the field.

        Raises:
            TypeError: The model is a materialized view, or *data* is not
                bytes, ``bytearray`` or ``memoryview``.
            ValueError: *field* is not a file field, the instance has no id,
                *bucket* is not one of the field's, *key* is invalid, or an
                ``ImageField`` got data without an image signature.
            FileExistsError: ``overwrite=False`` and a file exists under the
                key.
            PayloadTooLargeError: The upload is over the WebSocket client's
                ``max_request_size`` too.
            FilesNotEnabledError: The server's ``files`` capability is off.
            QueryError: The server rejected the write (missing or read-only
                bucket, permission denied).
            SurrealDbError: The record update affected no record.
        """
        from .fields.file import _bucket_not_allowed

        self._check_not_view()
        marker, column = self._file_field(field)
        record_id = self._require_id_for("upload_file")
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError(f"File data must be bytes, bytearray or memoryview, got {type(data).__name__}")

        ref = FileRef(
            bucket if bucket is not None else marker.buckets[0],
            key or f"/{self.get_table_name()}/{_key_segment(record_id)}/{column}",
        )
        if ref.bucket not in marker.buckets:
            raise ValueError(_bucket_not_allowed(ref, marker.buckets))
        if marker.image and not _has_image_signature(data):
            raise ValueError(f"{type(self).__name__}.{field} accepts PNG, JPEG, GIF or WebP data only")

        name = self.get_connection_name()
        client: BaseSurrealConnection = await SurrealDBConnectionManager.get_client(name)
        try:
            client._check_request_size(ref, data)
        except PayloadTooLargeError:
            client = await SurrealDBConnectionManager.get_ws_client(name)

        if not overwrite:
            sql = "RETURN file::exists($_file);"
            start = _start_timer()
            exists = await client.file_exists(ref)
            _log_query(sql, {"_file": ref}, _elapsed_ms(start))
            if exists:
                raise FileExistsError(f"{ref} already exists: pass overwrite=True or another key=")

        sql = "file::put($_file, $_data);" if overwrite else "file::put_if_not_exists($_file, $_data);"
        start = _start_timer()
        await client.file_put(ref, data, overwrite=overwrite)
        _log_query(sql, {"_file": ref, "_data": f"<{memoryview(data).nbytes} bytes>"}, _elapsed_ms(start))

        await self._merge_columns({column: ref}, refresh=False)
        setattr(self, field, ref)
        return ref

    async def download_file(self, field: str) -> bytes:
        """
        Read the content of the file the field *field* points to.

        Experimental: follows SurrealDB's experimental ``files`` capability.
        The server must be started with ``--allow-experimental=files``.

        Reads the local value of the field (no refresh) over the model's
        HTTP connection, which caps no download size; the whole file is
        held in memory.

        Raises:
            ValueError: *field* is not a file field, or it holds no pointer.
            FileNotFoundError: No file exists under the pointer.
            FilesNotEnabledError: The server's ``files`` capability is off.
            QueryError: The server rejected the read (missing bucket,
                permission denied).
        """
        self._file_field(field)
        ref: FileRef | None = getattr(self, field)
        if ref is None:
            raise ValueError(f"{type(self).__name__}.{field} has no file")
        client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
        start = _start_timer()
        content = await client.file_get(ref)
        _log_query("RETURN file::get($_file);", {"_file": ref}, _elapsed_ms(start))
        if content is None:
            raise FileNotFoundError(f"{ref} does not exist")
        return content

    async def delete_file(self, field: str) -> None:
        """
        Delete the file the field *field* points to, then clear the field.

        Experimental: follows SurrealDB's experimental ``files`` capability.
        The server must be started with ``--allow-experimental=files``.

        The file is deleted first (deleting a missing file succeeds), then
        the record's column is removed (``NONE``) through the same path as
        :meth:`merge` (update signals, ``QueryCache`` invalidation,
        ``QueryLogger``) and the local field is set to ``None``. A field
        holding no pointer is a no-op. Not transactional: the helper takes
        no ``tx=``, and a failed record update leaves the file deleted.

        Raises:
            TypeError: The model is a materialized view.
            ValueError: *field* is not a file field, or the instance has no
                id while the field holds a pointer.
            FilesNotEnabledError: The server's ``files`` capability is off.
            QueryError: The server rejected the delete (missing or read-only
                bucket, permission denied).
            SurrealDbError: The record update affected no record.
        """
        self._check_not_view()
        _, column = self._file_field(field)
        ref: FileRef | None = getattr(self, field)
        if ref is None:
            return
        self._require_id_for("delete_file")
        client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
        start = _start_timer()
        await client.file_delete(ref)
        _log_query("file::delete($_file);", {"_file": ref}, _elapsed_ms(start))
        await self._merge_columns({column: None}, refresh=False)
        setattr(self, field, None)

    async def file_info(self, field: str) -> FileInfo | None:
        """
        Read the metadata (size, last write) of the file the field *field* points to.

        Experimental: follows SurrealDB's experimental ``files`` capability.
        The server must be started with ``--allow-experimental=files``.

        Returns:
            The file's ``FileInfo``, or ``None`` when the field holds no
            pointer or no file exists under it.

        Raises:
            ValueError: *field* is not a file field.
            FilesNotEnabledError: The server's ``files`` capability is off.
            QueryError: The server rejected the call.
        """
        self._file_field(field)
        ref: FileRef | None = getattr(self, field)
        if ref is None:
            return None
        client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
        start = _start_timer()
        info = await client.file_head(ref)
        _log_query("RETURN file::head($_file);", {"_file": ref}, _elapsed_ms(start))
        return info

    @model_validator(mode="after")
    def check_config(self) -> Self:
        """
        Check the model configuration.
        """

        if not self.get_index_primary_key() and not hasattr(self, "id"):
            raise SurrealDbError(  # pragma: no cover
                "Can't create model, the model needs either 'id' field or primary_key in 'model_config'."
            )

        return self

    @classmethod
    def objects(cls) -> "QuerySet[Self]":
        """
        Return a QuerySet for the model class.
        """
        from .query_set import QuerySet

        return QuerySet(cls)

    @classmethod
    async def transaction(cls) -> "HTTPTransaction":
        """
        Create a transaction context manager for atomic operations.

        This is a convenience method that delegates to SurrealDBConnectionManager.

        Usage:
            async with await User.transaction() as tx:
                user1 = User(id="1", name="Alice")
                await user1.save(tx=tx)
                user2 = User(id="2", name="Bob")
                await user2.save(tx=tx)
                # Auto-commit on success, auto-rollback on exception

        Returns:
            HTTPTransaction context manager
        """
        return await SurrealDBConnectionManager.transaction()

    @classmethod
    async def raw_query(
        cls,
        query: str,
        variables: dict[str, Any] | None = None,
        *,
        inline_dicts: bool = False,
    ) -> list[dict[str, Any]]:
        """
        Execute a raw SurrealQL query.

        This method provides direct access to SurrealDB for executing
        arbitrary SurrealQL queries when the ORM abstractions are insufficient.

        Args:
            query: The raw SurrealQL query string to execute.
            variables: Optional dictionary of variables to bind in the query.
                Use $variable_name syntax in the query to reference them.
            inline_dicts: If ``True``, automatically convert complex dict/list
                variables to inline JSON in the query string.  Use this when
                CBOR parameter binding fails for large nested structures
                (SurrealDB v2.6 limitation, GitHub Issue #55).

        Returns:
            list[dict[str, Any]]: Raw query results as a list of dictionaries.

        Example:
            # Simple query
            results = await User.raw_query("SELECT * FROM users WHERE age > 21")

            # With variables (safe from injection)
            results = await User.raw_query(
                "SELECT * FROM users WHERE status = $status AND age > $min_age",
                variables={"status": "active", "min_age": 18}
            )

            # Large nested dict with inline_dicts
            results = await User.raw_query(
                "UPDATE game_tables:abc SET game_state = $state;",
                variables={"state": large_nested_dict},
                inline_dicts=True,
            )

            # Complex graph query
            results = await User.raw_query(
                "SELECT ->follows->users AS following FROM users:alice"
            )

            # Delete with return
            deleted = await User.raw_query(
                "DELETE FROM users WHERE status = 'inactive' RETURN BEFORE"
            )

        Note:
            This method returns raw dictionaries, not model instances.
            Use this for edge cases where the standard QuerySet API is insufficient.
        """
        client = await SurrealDBConnectionManager.get_client(cls.get_connection_name())
        vars_ = dict(variables) if variables else {}

        if inline_dicts and vars_:
            from .utils import inline_dict_variables

            query, vars_ = inline_dict_variables(query, vars_)

        start = _start_timer()
        result = await client.query(query, vars_)
        _log_query(query, vars_, _elapsed_ms(start))
        return list(result.all_records) if result.all_records else []

    # ==================== Stored Function Calls ====================

    @classmethod
    async def call_function(
        cls,
        function: str,
        params: dict[str, Any] | None = None,
        return_type: type | None = None,
    ) -> Any:
        """
        Call a SurrealDB stored function.

        Convenience method that delegates to
        :meth:`SurrealDBConnectionManager.call_function`.

        Args:
            function: Function name (e.g., ``"acquire_game_lock"`` or
                ``"fn::acquire_game_lock"``). The ``fn::`` prefix is added
                automatically if not present.
            params: Named parameters to pass to the function.
            return_type: Optional Pydantic model or dataclass to convert
                the result to.

        Returns:
            The function return value, optionally converted to *return_type*.

        Example::

            locked = await GameTable.call_function(
                "acquire_game_lock",
                params={"table_id": "tables:abc", "pod_id": "pod-1", "ttl": 30},
            )
        """
        return await SurrealDBConnectionManager.call_function(function, params=params, return_type=return_type)

    # ==================== Atomic Array Operations ====================

    @classmethod
    async def atomic_append(
        cls,
        record_id: str,
        field: str,
        value: Any,
    ) -> list[dict[str, Any]]:
        """Atomically append a value to an array field (allows duplicates).

        Uses SurrealDB's ``array::append()`` in an UPDATE statement,
        avoiding read-modify-write conflicts in concurrent environments.
        A record without the field gets ``[value]``. A list *value* is
        appended as one nested element.

        Args:
            record_id: The record ID (just ID or "table:id" format).
            field: The array field name to append to.
            value: The value to append.

        Returns:
            The updated record(s) as a list of dicts (empty when no record
            matches *record_id*).

        Raises:
            ValueError: *field* is not a plain identifier.
            TransactionConflictError: The write conflicted with a concurrent
                transaction; ``@retry_on_conflict`` retries it.
            QueryError: SurrealDB rejected the statement (e.g. a failed
                ``ASSERT``); the message is the server's.

        Example:
            await Event.atomic_append(event_id, "processed_by", pod_id)
        """
        if not _SAFE_IDENTIFIER_RE.fullmatch(field):
            raise ValueError(f"Invalid field name: {field!r}")
        _, id_part = parse_record_id(str(record_id))
        thing = format_thing(cls.get_table_name(), id_part)

        # array::append() rejects NONE, so a missing field starts from [].
        query = f"UPDATE {thing} SET {field} = array::append({field} ?? [], $value);"
        client = await SurrealDBConnectionManager.get_client(cls.get_connection_name())
        start = _start_timer()
        result = await client.query(query, {"value": value})
        _log_query(query, {"value": value}, _elapsed_ms(start))
        _raise_on_statement_error(result, query)
        QueryCache.invalidate(cls)
        return list(result.all_records) if result.all_records else []

    @classmethod
    async def atomic_remove(
        cls,
        record_id: str,
        field: str,
        value: Any,
    ) -> list[dict[str, Any]]:
        """Atomically remove all occurrences of a value from an array field.

        Uses SurrealDB's ``-=`` operator in an UPDATE statement. A record
        without the field is left unchanged.

        Args:
            record_id: The record ID (just ID or "table:id" format).
            field: The array field name to remove from.
            value: The value to remove.

        Returns:
            The updated record(s) as a list of dicts (empty when no record
            matches *record_id*).

        Raises:
            ValueError: *field* is not a plain identifier.
            TransactionConflictError: The write conflicted with a concurrent
                transaction; ``@retry_on_conflict`` retries it.
            QueryError: SurrealDB rejected the statement (e.g. a failed
                ``ASSERT``); the message is the server's.

        Example:
            await Event.atomic_remove(event_id, "tags", "deprecated")
        """
        if not _SAFE_IDENTIFIER_RE.fullmatch(field):
            raise ValueError(f"Invalid field name: {field!r}")
        _, id_part = parse_record_id(str(record_id))
        thing = format_thing(cls.get_table_name(), id_part)

        query = f"UPDATE {thing} SET {field} -= $value;"
        client = await SurrealDBConnectionManager.get_client(cls.get_connection_name())
        start = _start_timer()
        result = await client.query(query, {"value": value})
        _log_query(query, {"value": value}, _elapsed_ms(start))
        _raise_on_statement_error(result, query)
        QueryCache.invalidate(cls)
        return list(result.all_records) if result.all_records else []

    @classmethod
    async def atomic_set_add(
        cls,
        record_id: str,
        field: str,
        value: Any,
    ) -> list[dict[str, Any]]:
        """Atomically add a value to an array or set field only if not already present.

        Uses SurrealDB's ``array::add()``, which adds only values the field
        does not already hold, so calling it twice with the same value leaves
        one copy. A field holding a ``set`` (the ``set<T>`` type migrations
        generate for a Python ``set[T]``) stays a set. A record without the
        field gets ``[value]``. A list *value* is spread: each of its elements
        is added if absent. Ideal for "claim" patterns where each worker marks
        a record as processed.

        This method used to run ``SET field += $value``. On a set, ``+=``
        skips a value already present; on an array it appends, so an array
        field collected duplicates.

        On SurrealDB 3.2 a ``set<T>`` field that is still unset rejects the
        new ``[value]``: that server does not coerce an array into a set
        (3.3 does). Give such a field an initial value.

        Args:
            record_id: The record ID (just ID or "table:id" format).
            field: The array or set field name.
            value: The value to add (skipped if already present).

        Returns:
            The updated record(s) as a list of dicts (empty when no record
            matches *record_id*).

        Raises:
            ValueError: *field* is not a plain identifier.
            TransactionConflictError: The write conflicted with a concurrent
                transaction; ``@retry_on_conflict`` retries it.
            QueryError: SurrealDB rejected the statement (e.g. a failed
                ``ASSERT``); the message is the server's.

        Example:
            await Event.atomic_set_add(event_id, "processed_by", pod_id)
        """
        if not _SAFE_IDENTIFIER_RE.fullmatch(field):
            raise ValueError(f"Invalid field name: {field!r}")
        _, id_part = parse_record_id(str(record_id))
        thing = format_thing(cls.get_table_name(), id_part)

        # array::add() rejects a set, so a set goes through <array> and back
        # through <set>: the result stays a set without relying on the field
        # type to coerce it (3.2 does not) or when there is none (SCHEMALESS).
        query = (
            f"UPDATE {thing} SET {field} = IF type::is_set({field}) "
            f"{{ <set> array::add(<array> {field}, $value) }} "
            f"ELSE {{ array::add({field} ?? [], $value) }};"
        )
        client = await SurrealDBConnectionManager.get_client(cls.get_connection_name())
        start = _start_timer()
        result = await client.query(query, {"value": value})
        _log_query(query, {"value": value}, _elapsed_ms(start))
        _raise_on_statement_error(result, query)
        QueryCache.invalidate(cls)
        return list(result.all_records) if result.all_records else []

    # ==================== Graph Relation Methods ====================

    async def relate(
        self,
        relation: str,
        to: "BaseSurrealModel",
        reverse: bool = False,
        tx: "BaseTransaction | None" = None,
        **edge_data: Any,
    ) -> dict[str, Any]:
        """
        Create a graph relation (edge) to another record.

        This method creates a SurrealDB RELATE edge between this record
        and the target record. Optional edge data can be stored on the relation.

        Args:
            relation: Name of the edge table (e.g., "follows", "likes")
            to: Target model instance to relate to
            reverse: If True, creates the relation in reverse direction
                (to -> relation -> self instead of self -> relation -> to).
                Useful when the schema defines the edge with a different
                direction than the calling context. Default: False.
            tx: Optional transaction to use for this operation
            **edge_data: Additional data to store on the edge record

        Returns:
            dict: The created edge record

        Example:
            # Normal: game_tables:abc -> created -> users:xyz
            await table.relate("created", creator)

            # Reverse: users:xyz -> created -> game_tables:abc
            await table.relate("created", creator, reverse=True)

            # With edge data
            await alice.relate("follows", bob, since="2025-01-01", strength="strong")

            # In a transaction
            async with User.transaction() as tx:
                await alice.relate("follows", bob, tx=tx)
                await alice.relate("follows", charlie, tx=tx)

        SurrealQL equivalent:
            RELATE users:alice->follows->users:bob SET since = '2025-01-01';
        """
        if not _SAFE_IDENTIFIER_RE.fullmatch(relation):
            raise ValueError(f"Invalid relation name: {relation!r}")

        source_id = self.get_id()
        target_id = to.get_id()

        if not source_id:
            raise SurrealDbError("Cannot create relation from unsaved instance")
        if not target_id:
            raise SurrealDbError("Cannot create relation to unsaved instance")

        source_table = self.get_table_name()
        target_table = to.get_table_name()

        from_thing = format_thing(source_table, source_id)
        to_thing = format_thing(target_table, target_id)

        # When reverse=True, swap direction: to -> relation -> self
        if reverse:
            from_thing, to_thing = to_thing, from_thing

        if tx is not None:
            try:
                await tx.relate(from_thing, relation, to_thing, edge_data if edge_data else None)
            finally:
                # Dropped now and again once the transaction commits.
                QueryCache._invalidate_table_for_write(relation, tx)
            return {"in": from_thing, "out": to_thing, **edge_data}

        client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
        try:
            result = await client.relate(
                from_thing,
                relation,
                to_thing,
                edge_data if edge_data else None,
            )
        finally:
            # Once the statement is sent, the edge table may have changed even
            # if the call raises: dropping too much only costs a re-query.
            QueryCache._invalidate_table_for_write(relation)

        if result.exists and result.record:
            return dict(result.record)
        return {"in": from_thing, "out": to_thing, **edge_data}

    async def remove_relation(
        self,
        relation: str,
        to: "BaseSurrealModel | str",
        reverse: bool = False,
        tx: "BaseTransaction | None" = None,
    ) -> None:
        """
        Remove a graph relation (edge) to another record.

        This method deletes the edge record(s) between this record
        and the target record.

        Args:
            relation: Name of the edge table (e.g., "follows", "likes")
            to: Target model instance or string ID to unrelate.
                String IDs can be in any format:
                - Just the ID: "abc123"
                - Full SurrealDB format: "table:abc123"
            reverse: If True, looks for the relation in reverse direction
                (to -> relation -> self instead of self -> relation -> to).
                Must match the direction used when creating the relation.
                Default: False.
            tx: Optional transaction to use for this operation

        Example:
            # Remove relation with model instance
            await alice.remove_relation("follows", bob)

            # Remove reverse relation
            await table.remove_relation("created", creator, reverse=True)

            # Remove relation with string ID
            await table.remove_relation("has_player", "players:abc123")
            await table.remove_relation("has_player", "abc123")

            # In a transaction
            async with User.transaction() as tx:
                await alice.remove_relation("follows", bob, tx=tx)
                await alice.remove_relation("follows", "users:charlie", tx=tx)
        """
        if not _SAFE_IDENTIFIER_RE.fullmatch(relation):
            raise ValueError(f"Invalid relation name: {relation!r}")

        source_id = self.get_id()

        if not source_id:
            raise SurrealDbError("Cannot remove relation from unsaved instance")

        source_table = self.get_table_name()
        source_thing = format_thing(source_table, source_id)

        # Handle both model instances and string IDs
        if isinstance(to, str):
            # String ID - could be "table:id" or just "id"
            target_table, target_id = parse_record_id(to)

            if target_table:
                # Full format: "table:id"
                target_thing = format_thing(target_table, target_id)
            else:
                # Just ID - we don't know the target table, so we query by out ID only
                # Use record::id() to extract the ID part from the record link
                # Use parameterized query to safely pass the ID
                if reverse:
                    query = f"DELETE {relation} WHERE out = {source_thing} AND record::id(in) = $target_id;"
                else:
                    query = f"DELETE {relation} WHERE in = {source_thing} AND record::id(out) = $target_id;"

                await self._write_relation_tables(query, [relation], tx, {"target_id": target_id})
                return
        else:
            # Model instance
            model_target_id = to.get_id()
            if not model_target_id:
                raise SurrealDbError("Cannot remove relation to unsaved instance")
            target_table = to.get_table_name()
            target_thing = format_thing(target_table, model_target_id)

        # Delete edge where in=source and out=target (or reversed)
        if reverse:
            query = f"DELETE {relation} WHERE in = {target_thing} AND out = {source_thing};"
        else:
            query = f"DELETE {relation} WHERE in = {source_thing} AND out = {target_thing};"

        await self._write_relation_tables(query, [relation], tx)

    async def remove_all_relations(
        self,
        relation: str | list[str],
        direction: Literal["out", "in", "both"] = "out",
        tx: "BaseTransaction | None" = None,
    ) -> None:
        """
        Remove all graph relations (edges) of a given type from this record.

        This deletes all edge records of the specified relation type(s)
        connected to this record, without needing to specify individual targets.

        Args:
            relation: Name of the edge table (e.g., "has_player", "created"),
                or a list of edge table names to remove in a single call.
            direction: Which edges to delete:
                - "out": Edges going FROM this record (``self -> relation -> *``)
                - "in": Edges coming TO this record (``* -> relation -> self``)
                - "both": All edges in both directions
            tx: Optional transaction to use for this operation

        Example:
            # Delete all has_player edges from this table
            await table.remove_all_relations("has_player")

            # Delete multiple relation types at once
            await table.remove_all_relations(
                ["has_player", "has_action", "has_state"],
                direction="out",
            )

            # Delete all 'created' edges pointing to this table
            await table.remove_all_relations("created", direction="in")

            # Delete both directions
            await table.remove_all_relations("has_player", direction="both")

            # In a transaction
            async with await GameTable.transaction() as tx:
                await table.remove_all_relations(
                    ["has_player", "has_action", "has_state"], tx=tx,
                )
        """
        relations = [relation] if isinstance(relation, str) else list(relation)

        for rel in relations:
            if not _SAFE_IDENTIFIER_RE.fullmatch(rel):
                raise ValueError(f"Invalid relation name: {rel!r}")

        source_id = self.get_id()
        if not source_id:
            raise SurrealDbError("Cannot remove relations from unsaved instance")

        source_table = self.get_table_name()
        source_thing = format_thing(source_table, source_id)

        queries: list[str] = []
        for rel in relations:
            if direction in ("out", "both"):
                queries.append(f"DELETE {rel} WHERE in = {source_thing};")
            if direction in ("in", "both"):
                queries.append(f"DELETE {rel} WHERE out = {source_thing};")

        if not queries:
            raise ValueError(f"Invalid direction: {direction!r}. Expected one of 'out', 'in', or 'both'.")

        await self._write_relation_tables(queries, relations, tx)

    async def _write_relation_tables(
        self,
        queries: str | list[str],
        tables: list[str],
        tx: "BaseTransaction | None",
        variables: dict[str, Any] | None = None,
    ) -> None:
        """Run the edge-table *queries*, then drop the cached entries of *tables*.

        With *tx*, the queries are queued on (or, over WebSocket, run inside)
        the transaction, and the tables are dropped at once and again once the
        transaction commits; a rollback drops nothing more. Without it, they
        run on the instance's connection. Either way the tables are dropped even
        if a query raises: an earlier one may already have changed the edge
        table, and dropping too much only costs a re-query.
        """
        statements = [queries] if isinstance(queries, str) else queries
        # Bindings only when there are some: the call keeps its historical shape.
        args: tuple[dict[str, Any], ...] = (variables,) if variables is not None else ()
        if tx is not None:
            try:
                for query in statements:
                    await tx.query(query, *args)
            finally:
                for table in tables:
                    QueryCache._invalidate_table_for_write(table, tx)
            return

        client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
        try:
            for query in statements:
                await client.query(query, *args)
        finally:
            for table in tables:
                QueryCache._invalidate_table_for_write(table)

    @overload
    async def get_related(
        self,
        relation: str,
        direction: Literal["out", "in", "both"] = ...,
        model_class: type[_M] = ...,
    ) -> list[_M]: ...

    @overload
    async def get_related(
        self,
        relation: str,
        direction: Literal["out", "in", "both"] = ...,
        model_class: None = ...,
    ) -> list[dict[str, Any]]: ...

    async def get_related(
        self,
        relation: str,
        direction: Literal["out", "in", "both"] = "out",
        model_class: type["BaseSurrealModel"] | None = None,
    ) -> list[Any]:
        """
        Get records related through a graph relation.

        This method queries SurrealDB's graph traversal capabilities
        to find related records.

        Args:
            relation: Name of the edge table (e.g., "follows", "likes")
            direction: Traversal direction
                - "out": Outgoing edges (this record -> relation -> target)
                - "in": Incoming edges (source -> relation -> this record)
                - "both": Both directions
            model_class: Optional model class to convert results to instances

        Returns:
            List of related model instances or dicts if model_class is None

        Example:
            # Get users this user follows
            following = await alice.get_related("follows", direction="out")

            # Get users who follow this user
            followers = await alice.get_related("follows", direction="in")

            # With model class for typed results
            followers = await alice.get_related("follows", direction="in", model_class=User)

        SurrealQL equivalent:
            - out: SELECT VALUE out.* FROM follows WHERE in = users:alice;
            - in: SELECT VALUE in.* FROM follows WHERE out = users:alice;
        """
        if not _SAFE_IDENTIFIER_RE.fullmatch(relation):
            raise ValueError(f"Invalid relation name: {relation!r}")

        source_id = self.get_id()
        if not source_id:
            raise SurrealDbError("Cannot query relations from unsaved instance")

        source_table = self.get_table_name()
        source_thing = format_thing(source_table, source_id)

        client = await SurrealDBConnectionManager.get_client(self.get_connection_name())
        records: list[dict[str, Any]] = []

        # Query edge table and fetch related records
        # Use SELECT VALUE field.* to get the full related records directly
        # This is more reliable than FETCH for extracting nested records
        # For outgoing: get 'out' field where 'in' matches source
        # For incoming: get 'in' field where 'out' matches source
        if direction == "out":
            # Get records that this record points TO
            query = f"SELECT VALUE out.* FROM {relation} WHERE in = {source_thing};"
            result = await client.query(query)
            for record in result.all_records or []:
                if isinstance(record, dict):
                    records.append(record)
        elif direction == "in":
            # Get records that point TO this record
            query = f"SELECT VALUE in.* FROM {relation} WHERE out = {source_thing};"
            result = await client.query(query)
            for record in result.all_records or []:
                if isinstance(record, dict):
                    records.append(record)
        else:  # both
            # Get both outgoing and incoming relations
            query_out = f"SELECT VALUE out.* FROM {relation} WHERE in = {source_thing};"
            query_in = f"SELECT VALUE in.* FROM {relation} WHERE out = {source_thing};"
            result_out = await client.query(query_out)
            result_in = await client.query(query_in)
            for record in result_out.all_records or []:
                if isinstance(record, dict):
                    records.append(record)
            for record in result_in.all_records or []:
                if isinstance(record, dict):
                    records.append(record)

        if model_class is not None:
            instances: list[BaseSurrealModel] = []
            for record in records:
                instance = model_class.from_db(record)
                if isinstance(instance, list):
                    instances.extend(instance)
                else:
                    instances.append(instance)
            return instances

        return records

    # ==================== Recursive graph traversal shortcuts ====================

    @overload
    async def get_reachable(
        self,
        edge: "str | type[BaseSurrealModel]",
        *,
        model_class: None = ...,
        max_depth: int | None = ...,
        min_depth: int = ...,
        direction: "GraphDirection" = ...,
        node_filter: "Q | None" = ...,
        edge_filter: "Q | None" = ...,
        include_source: bool = ...,
    ) -> list[Self]: ...

    @overload
    async def get_reachable(
        self,
        edge: "str | type[BaseSurrealModel]",
        *,
        model_class: type[_M],
        max_depth: int | None = ...,
        min_depth: int = ...,
        direction: "GraphDirection" = ...,
        node_filter: "Q | None" = ...,
        edge_filter: "Q | None" = ...,
        include_source: bool = ...,
    ) -> list[_M]: ...

    async def get_reachable(
        self,
        edge: "str | type[BaseSurrealModel]",
        *,
        model_class: "type[BaseSurrealModel] | None" = None,
        max_depth: int | None = None,
        min_depth: int = 1,
        direction: "GraphDirection" = "out",
        node_filter: "Q | None" = None,
        edge_filter: "Q | None" = None,
        include_source: bool = False,
    ) -> list[Any]:
        """
        Records reachable from this one over *edge*, each record once.

        Shortcut for ``QuerySet.reachable_from()`` on ``model_class.objects()``
        (default: this instance's own model), run with ``exec()``. Every
        argument means what it means there, and the same errors are raised
        (an unsaved instance is a ``ValueError``). Use the QuerySet method to
        add ``filter()``, ``order_by()``, ``limit()`` or an aggregate.

        Args:
            edge: The edge table, or a model class whose table is the edge.
            model_class: Model of the records reached (default: this model).
            max_depth: Highest number of hops (1-256), ``None`` for the
                server's limit.
            min_depth: Lowest number of hops returned (default 1).
            direction: ``"out"``, ``"in"`` or ``"both"``.
            node_filter: Condition every node walked must meet.
            edge_filter: Condition every edge crossed must meet.
            include_source: Return this record too (it must then be a record
                of ``model_class``'s table).

        Returns:
            The records reached, in unspecified order.

        Example:
            friends = await alice.get_reachable("knows", max_depth=3)
            posts = await alice.get_reachable("wrote", max_depth=1, model_class=Post)

        SurrealQL equivalent:
            SELECT * FROM $src.{1..3+collect}(->knows->person) WHERE id != $src;
        """
        queryset = (model_class or type(self)).objects()
        return await queryset.reachable_from(
            self,
            edge,
            max_depth=max_depth,
            min_depth=min_depth,
            direction=direction,
            node_filter=node_filter,
            edge_filter=edge_filter,
            include_source=include_source,
        ).exec()

    @overload
    async def get_paths(
        self,
        edge: "str | type[BaseSurrealModel]",
        *,
        max_depth: int,
        model_class: None = ...,
        min_depth: int = ...,
        direction: Literal["out", "in"] = ...,
        node_filter: "Q | None" = ...,
        edge_filter: "Q | None" = ...,
        include_source: bool = ...,
    ) -> list[list[Self]]: ...

    @overload
    async def get_paths(
        self,
        edge: "str | type[BaseSurrealModel]",
        *,
        max_depth: int,
        model_class: type[_M],
        min_depth: int = ...,
        direction: Literal["out", "in"] = ...,
        node_filter: "Q | None" = ...,
        edge_filter: "Q | None" = ...,
        include_source: bool = ...,
    ) -> list[list[_M]]: ...

    async def get_paths(
        self,
        edge: "str | type[BaseSurrealModel]",
        *,
        max_depth: int,
        model_class: "type[BaseSurrealModel] | None" = None,
        min_depth: int = 1,
        direction: Literal["out", "in"] = "out",
        node_filter: "Q | None" = None,
        edge_filter: "Q | None" = None,
        include_source: bool = True,
    ) -> list[list[Any]]:
        """
        Every maximal walk from this record over *edge*, as lists of records.

        Shortcut for ``QuerySet.paths_from()`` on ``model_class.objects()``
        (default: this instance's own model); same arguments, same errors,
        same cost warning: the number of paths grows with the branching
        factor to the power of ``max_depth`` (1-32), so pass an application
        constant, never a request parameter. With ``model_class`` of another
        table, pass ``include_source=False``: this record cannot be returned
        as a record of that table.

        Args:
            edge: The edge table, or a model class whose table is the edge.
            max_depth: Highest number of hops (1-32), required.
            model_class: Model of the records walked (default: this model).
            min_depth: Shortest walk returned, in hops (default 1).
            direction: ``"out"`` or ``"in"``.
            node_filter: Condition every node walked must meet.
            edge_filter: Condition every edge crossed must meet.
            include_source: Put this record first in every path (default).

        Returns:
            The paths, in unspecified order.

        Example:
            for path in await alice.get_paths("knows", max_depth=3):
                print(" -> ".join(p.name for p in path))

        SurrealQL equivalent:
            $src.{1..3+path+inclusive}(->knows->person)
        """
        queryset = (model_class or type(self)).objects()
        return await queryset.paths_from(
            self,
            edge,
            max_depth=max_depth,
            min_depth=min_depth,
            direction=direction,
            node_filter=node_filter,
            edge_filter=edge_filter,
            include_source=include_source,
        )

    async def get_shortest_path(
        self,
        target: _M,
        edge: "str | type[BaseSurrealModel]",
        *,
        max_depth: int | None = None,
        direction: "GraphDirection" = "out",
        node_filter: "Q | None" = None,
        edge_filter: "Q | None" = None,
        include_source: bool = True,
    ) -> list[_M] | None:
        """
        The path with the fewest hops from this record to *target* over *edge*.

        Shortcut for ``QuerySet.shortest_path()`` on ``type(target).objects()``;
        same arguments, same errors. Returns ``None`` when there is no path
        within ``max_depth``. With a *target* of another table, pass
        ``include_source=False``: this record cannot be returned as a record
        of that table.

        The path is read as records of the target's model, so *target* must
        be a model instance; for a ``RecordId`` or a ``"table:id"`` string,
        call ``Model.objects().shortest_path(self, target, edge)``.

        Args:
            target: The saved model instance the path ends at.
            edge: The edge table, or a model class whose table is the edge.
            max_depth: Highest number of hops (1-256), or ``None`` for the
                server's limit.
            direction: ``"out"``, ``"in"`` or ``"both"``.
            node_filter: Condition every node after this one must meet, the
                target included.
            edge_filter: Condition every edge crossed must meet.
            include_source: Put this record first in the path (default).

        Returns:
            ``[self, …, target]`` (``[…, target]`` without the source), or
            ``None`` for no path.

        Raises:
            TypeError: *target* is not a model instance (checked before any
                query); the other errors are those of ``shortest_path()``.

        Example:
            path = await alice.get_shortest_path(dave, "knows")

        SurrealQL equivalent:
            $src.{..+shortest=$dst+inclusive}(->knows->person)
        """
        if not isinstance(target, BaseSurrealModel):
            got = f"the class {target.__name__}" if isinstance(target, type) else type(target).__name__
            raise TypeError(
                "get_shortest_path() target must be a model instance (its class is the model the path is read as), "
                f"got {got}; for a RecordId or a 'table:id' string use Model.objects().shortest_path(source, target, edge)"
            )
        return (
            await type(target)
            .objects()
            .shortest_path(
                self,
                target,
                edge,
                max_depth=max_depth,
                direction=direction,
                node_filter=node_filter,
                edge_filter=edge_filter,
                include_source=include_source,
            )
        )

    class DoesNotExist(Exception):
        """
        Exception raised when a model instance does not exist.
        """

        pass
