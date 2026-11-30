"""
SurrealDB ORM - A Django-style ORM for SurrealDB.

This package provides:
- Model definitions with Pydantic validation
- Query building with fluent interface
- Migration system with version control
- JWT authentication support
- CLI tools for schema management
"""

# Re-export LiveAction, TableNotFoundError, the data I/O and the file storage names from SDK for convenience
from surreal_sdk.exceptions import (
    DataFormatError,
    DataImportError,
    FilesNotEnabledError,
    PayloadTooLargeError,
    TableNotFoundError,
)
from surreal_sdk.files import FileInfo, FileRef
from surreal_sdk.jsonl import ImportReport
from surreal_sdk.streaming.live_select import LiveAction

from .aggregations import Aggregation, Avg, Count, Max, Min, Sum
from .auth import AuthenticatedUserMixin, AuthResult
from .cache import QueryCache
from .connection_config import ConnectionConfig
from .connection_manager import SurrealDBConnectionManager
from .debug import QueryLogger
from .enum import OrderBy
from .fields import (
    Computed,
    Encrypted,
    FileField,
    ForeignKey,
    GeoField,
    ImageField,
    LineStringField,
    ManyToMany,
    MultiPointField,
    OnDelete,
    PointField,
    PolygonField,
    ReferencesField,
    Relation,
    RelationInfo,
    VectorField,
    get_relation_info,
    is_foreign_key,
    is_graph_relation,
    is_many_to_many,
    is_relation_field,
)
from .geo import GeoDistance
from .graph import MAX_GRAPH_DEPTH, MAX_PATH_DEPTH, GraphDirection
from .introspection import generate_models_from_db, schema_diff
from .live import ChangeModelStream, LiveModelStream, ModelChangeEvent
from .migrations.operations import (
    AlterBucket,
    DefineAnalyzer,
    DefineApi,
    DefineBearerAccess,
    DefineBucket,
    DefineEvent,
    DefineGraphQLConfig,
    RebuildIndex,
    RemoveApi,
    RemoveBucket,
    RemoveEvent,
    RemoveGraphQLConfig,
)
from .model_base import (
    BaseSurrealModel,
    SurrealConfigDict,
    SurrealDbError,
    get_registered_models,
)
from .paths import FieldPath
from .prefetch import Prefetch
from .q import Q
from .query_set import QuerySet
from .search import SearchHighlight, SearchScore
from .signals import (
    # Around signals (generator-based middleware pattern)
    AroundSignal,
    Signal,
    around_delete,
    around_save,
    around_update,
    post_delete,
    post_live_change,
    post_save,
    post_update,
    pre_delete,
    pre_save,
    pre_update,
)
from .subquery import Subquery
from .surreal_function import SurrealFunc
from .types import (
    AccessType,
    EncryptionAlgorithm,
    FieldType,
    SchemaMode,
    TableType,
)
from .utils import retry_on_conflict

__all__ = [
    # Connection
    "ConnectionConfig",
    "SurrealDBConnectionManager",
    # Models
    "BaseSurrealModel",
    "SurrealConfigDict",
    "SurrealDbError",
    "TableNotFoundError",
    "get_registered_models",
    # Query
    "QuerySet",
    "OrderBy",
    "Q",
    "FieldPath",
    # Aggregations
    "Aggregation",
    "Count",
    "Sum",
    "Avg",
    "Min",
    "Max",
    # Types
    "AccessType",
    "TableType",
    "SchemaMode",
    "FieldType",
    "EncryptionAlgorithm",
    # Fields
    "Computed",
    "Encrypted",
    "VectorField",
    "ReferencesField",
    # File storage (experimental: SurrealDB files capability)
    "FileField",
    "ImageField",
    "FileRef",
    "FileInfo",
    "FilesNotEnabledError",
    "PayloadTooLargeError",
    # Geometry
    "GeoField",
    "PointField",
    "PolygonField",
    "LineStringField",
    "MultiPointField",
    "GeoDistance",
    # Relations
    "ForeignKey",
    "ManyToMany",
    "OnDelete",
    "Relation",
    "RelationInfo",
    "get_relation_info",
    "is_foreign_key",
    "is_graph_relation",
    "is_many_to_many",
    "is_relation_field",
    # Auth
    "AuthenticatedUserMixin",
    "AuthResult",
    # Signals
    "Signal",
    "pre_save",
    "post_save",
    "pre_delete",
    "post_delete",
    "pre_update",
    "post_update",
    "post_live_change",
    # Around Signals (generator-based)
    "AroundSignal",
    "around_save",
    "around_delete",
    "around_update",
    # Live / Real-time
    "LiveModelStream",
    "ModelChangeEvent",
    "ChangeModelStream",
    "LiveAction",
    # Data import/export (JSON Lines)
    "ImportReport",
    "DataFormatError",
    "DataImportError",
    # Graph
    "GraphDirection",
    "MAX_GRAPH_DEPTH",
    "MAX_PATH_DEPTH",
    # Subqueries
    "Subquery",
    # Cache
    "QueryCache",
    # Prefetch
    "Prefetch",
    # Search
    "SearchScore",
    "SearchHighlight",
    # Server-side functions
    "SurrealFunc",
    # Introspection
    "generate_models_from_db",
    "schema_diff",
    # Migrations
    "AlterBucket",
    "DefineAnalyzer",
    "DefineApi",
    "DefineBearerAccess",
    "DefineBucket",
    "DefineEvent",
    "DefineGraphQLConfig",
    "RebuildIndex",
    "RemoveApi",
    "RemoveBucket",
    "RemoveEvent",
    "RemoveGraphQLConfig",
    # Debug
    "QueryLogger",
    # Utilities
    "retry_on_conflict",
]

__version__ = "0.39.10"
