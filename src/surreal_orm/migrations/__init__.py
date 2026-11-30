"""
SurrealDB ORM Migration System.

This module provides Django-style migrations for SurrealDB, including:
- Schema versioning with migration files
- Auto-detection of model changes
- Forward and backward migrations
- Data migrations for record transformations

Usage:
    # Generate migrations from model changes
    await manager.makemigrations(name="initial")

    # Apply pending migrations
    await manager.migrate()

    # Rollback to a specific migration
    await manager.rollback("0001_initial")
"""

from .db_introspector import DatabaseIntrospector
from .define_parser import (
    parse_define_access,
    parse_define_bucket,
    parse_define_field,
    parse_define_index,
    parse_define_table,
)
from .executor import MigrationExecutor, MigrationStatementError, SchemaChangeRefusedError
from .migration import Migration
from .model_generator import ModelCodeGenerator
from .operations import (
    AddField,
    AlterBucket,
    AlterField,
    AlterTable,
    CreateIndex,
    CreateTable,
    DataMigration,
    DefineAccess,
    DefineBearerAccess,
    DefineBucket,
    DefineGraphQLConfig,
    DropField,
    DropIndex,
    DropTable,
    Operation,
    RawSQL,
    RebuildIndex,
    RemoveAccess,
    RemoveBucket,
    RemoveGraphQLConfig,
    split_destructive,
)
from .state import BucketState

__all__ = [
    "split_destructive",
    # Introspection
    "DatabaseIntrospector",
    "ModelCodeGenerator",
    "parse_define_field",
    "parse_define_table",
    "parse_define_index",
    "parse_define_access",
    "parse_define_bucket",
    # Migrations
    "Migration",
    "Operation",
    "AlterTable",
    "CreateTable",
    "DropTable",
    "AddField",
    "DropField",
    "AlterField",
    "CreateIndex",
    "DropIndex",
    "DefineAccess",
    "DefineBearerAccess",
    "RemoveAccess",
    "DataMigration",
    "RawSQL",
    "RebuildIndex",
    "DefineGraphQLConfig",
    "RemoveGraphQLConfig",
    # File storage buckets (experimental: SurrealDB's ``files`` capability)
    "DefineBucket",
    "AlterBucket",
    "RemoveBucket",
    "BucketState",
    # Execution
    "MigrationExecutor",
    "MigrationStatementError",
    "SchemaChangeRefusedError",
]
