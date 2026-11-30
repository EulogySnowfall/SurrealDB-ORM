"""
Migration executor for applying migrations to the database.

This module handles:
- Tracking applied migrations in the database
- Applying pending migrations
- Rolling back migrations
- Executing data migrations (upgrade command)
"""

import importlib.util
import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from ..connection_manager import SurrealDBConnectionManager
from .constants import MIGRATIONS_TABLE
from .migration import Migration, parse_migration_name
from .operations import DataMigration, Operation

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)

# Table name for tracking migrations


class MigrationStatementError(RuntimeError):
    """A statement inside a migration was rejected by SurrealDB."""


#: The compatibility-level-4 refusal of a field change (SurrealDB 4.0.0 / 4.0.1):
#: ``Cannot change field <idiom> of table `<raw name>`: the table is SCHEMAFULL in a
#: database at compatibility level 4 and has rows, and <reason>``. The field is
#: the idiom as SurrealQL writes it (escaped parts keep their backticks) inside
#: one more pair of backticks; the table is the raw name in one pair. Both
#: groups stop at the first fixed separator: an escaped backtick inside the
#: field is preceded by a backslash, so it never forms `` ` of table ` ``.
_LEVEL_REFUSAL_RE = re.compile(
    r"Cannot change field `(?P<field>.+?)` of table `(?P<table>.+?)`: the table is SCHEMAFULL in a database "
    r"at compatibility level (?P<level>\d+) and has rows, and (?P<rest>.*)\Z",
    re.DOTALL,
)
_LEVEL_REFUSAL_PREFIX = "Cannot change field `"
# One part of a field idiom as the server writes it: backtick-delimited (backslash escapes) or plain.
_IDIOM_PART_RE = re.compile(r"`(?:[^`\\]|\\.)*`|[^.`]+", re.DOTALL)
_IDIOM_ESCAPE_RE = re.compile(r"\\(.)", re.DOTALL)

_NARROWING_REST = "the new definition does not accept every value"
_REQUIRES_VALUE_REST = "the field's TYPE does not accept NONE"

_WHY: dict[str, str] = {
    "narrowing": (
        "The new definition does not accept every value the old one did; the server compares the two definitions "
        "and does not read the stored values, so this is refused even when every row would fit. "
    ),
    "requires_value": (
        "The field's type does not accept NONE; the server refuses this on a populated table without reading the "
        "stored values (even when every row already holds a valid value), and a DEFAULT does not change that. "
    ),
    "other": "",
}
_MIGRATION_REMEDY = (
    "Add MIGRATE EXISTING ROWS to the field definition (a RawSQL operation until MigrateExistingRows ships in "
    "0.41.0), or apply the change to an empty table."
)
_DEFINE_TABLE_REMEDY = (
    "define_table() cannot add MIGRATE EXISTING ROWS: apply this change through a migration with a RawSQL "
    "operation that adds it to the field definition, or apply it to an empty table."
)

_RefusalReason = Literal["narrowing", "requires_value", "other"]


class SchemaChangeRefusedError(MigrationStatementError):
    """SurrealDB refused to change a field of a populated SCHEMAFULL table (compatibility level 4).

    The server decides from the old and new definitions alone, without reading
    the stored values: a change is refused even when every row would fit.

    Attributes:
        table: The table named by the server (its raw name).
        field: The field named by the server, read back from SurrealQL: each
            escaped part unescaped, parts joined with "." (``"a-b"``,
            ``"meta.k"``, ``"tags.*"``). A field whose own name contains a dot
            reads like a nested path; ``server_message`` keeps the exact text.
        level: The database's compatibility level, as the server reports it.
        reason: "narrowing" (the new definition does not accept every value
            the old one did), "requires_value" (the new type does not accept
            NONE) or "other".
        server_message: The server's text, unchanged.
    """

    def __init__(
        self,
        message: str,
        *,
        table: str,
        field: str,
        level: int,
        reason: _RefusalReason,
        server_message: str,
    ) -> None:
        super().__init__(message)
        self.table = table
        self.field = field
        self.level = level
        self.reason: _RefusalReason = reason
        self.server_message = server_message

    def __reduce__(self) -> tuple[Any, ...]:
        # The keyword-only constructor cannot be rebuilt by BaseException's
        # default reduction (``type(e)(*e.args)`` raises TypeError), so pickle,
        # copy.copy and copy.deepcopy go through a module-level rebuilder.
        return (
            _rebuild_schema_change_refused,
            (self.args[0], self.table, self.field, self.level, self.reason, self.server_message),
        )


def _rebuild_schema_change_refused(
    message: str, table: str, field: str, level: int, reason: str, server_message: str
) -> SchemaChangeRefusedError:
    """Rebuild a pickled or copied :class:`SchemaChangeRefusedError`."""
    return SchemaChangeRefusedError(
        message,
        table=table,
        field=field,
        level=level,
        reason=cast(_RefusalReason, reason),
        server_message=server_message,
    )


def _read_server_field(display: str) -> str:
    r"""Read a field idiom back from the way SurrealQL writes it.

    Each part is either plain (``meta``, ``*``) or backtick-delimited with
    backslash escapes (```a-b```, ```c\`d```); parts are separated by exactly
    one ``.``. Returns the unescaped parts joined with ``"."``, or ``display``
    unchanged when it is not such an idiom (never raises).
    """
    parts: list[str] = []
    pos = 0
    while True:
        match = _IDIOM_PART_RE.match(display, pos)
        if match is None:
            return display
        part = match.group(0)
        if part.startswith("`"):
            # A callable replacement: the name is text, never a template.
            part = _IDIOM_ESCAPE_RE.sub(lambda m: m.group(1), part[1:-1])
        parts.append(part)
        pos = match.end()
        if pos == len(display):
            return ".".join(parts)
        if display[pos] != ".":
            return display
        pos += 1


def _level_refusal(text: str, sql: str, context: str, in_migration: bool, others: list[str]) -> SchemaChangeRefusedError | None:
    """The named error for a compatibility-level refusal, or ``None`` when ``text`` is another error."""
    if not text.startswith(_LEVEL_REFUSAL_PREFIX):
        return None
    match = _LEVEL_REFUSAL_RE.match(text)
    if match is None:
        return None

    table = match.group("table")
    field = _read_server_field(match.group("field"))
    level = int(match.group("level"))
    rest = match.group("rest")
    reason: _RefusalReason
    if rest.startswith(_NARROWING_REST):
        reason = "narrowing"
    elif rest.startswith(_REQUIRES_VALUE_REST):
        reason = "requires_value"
    else:
        reason = "other"
    remedy = _MIGRATION_REMEDY if in_migration else _DEFINE_TABLE_REMEDY

    message = (
        f"{context}: SurrealDB refused to change field `{field}` of table `{table}`: the table is SCHEMAFULL, "
        f"has rows, and the database is at compatibility level {level}. {_WHY[reason]}{remedy}\n"
        f"Server: {text}\n"
        f"SQL: {sql.strip()[:500]}"
    )
    if others:
        message += f"\nOther errors: {'; '.join(others)}"
    return SchemaChangeRefusedError(message, table=table, field=field, level=level, reason=reason, server_message=text)


def _check_statements(response: Any, sql: str, context: str, *, in_migration: bool = True) -> None:
    """Raise if any statement in a multi-statement response reported ERR.

    ``client.query()`` only raises on an RPC-level failure. A statement that
    SurrealDB rejects comes back as a perfectly successful RPC carrying
    ``status: ERR`` per statement, so without this check a migration reports
    success while having changed nothing (#162)::

        DEFINE FIELD f ON t TYPE int;
        -> [(ResponseStatus.ERR, "The field 'f' already exists")]

    That is how `AlterField` stayed a silent no-op, and it hid statement-level
    failures in `DataMigration` bodies just as effectively.

    When any error is SurrealDB 4.x's compatibility-level refusal of a field
    change (a populated SCHEMAFULL table, a narrowing or a type that does not
    accept NONE), the first such error raises :class:`SchemaChangeRefusedError`
    instead, the other errors listed after it. Its remedy depends on the
    caller: ``in_migration=False`` is ``define_table()``, which has no
    migration to add ``MIGRATE EXISTING ROWS`` to.
    """
    results = getattr(response, "results", None)
    if not results:
        return

    errors = [str(r.result) for r in results if getattr(getattr(r, "status", None), "value", None) == "ERR"]
    if errors:
        for index, text in enumerate(errors):
            refused = _level_refusal(text, sql, context, in_migration, errors[:index] + errors[index + 1 :])
            if refused is not None:
                raise refused
        detail = "; ".join(errors)
        raise MigrationStatementError(f"{context}: {detail}\nSQL: {sql.strip()[:500]}")


class MigrationExecutor:
    """
    Executes migrations against the database.

    Handles applying, rolling back, and tracking migrations.
    """

    def __init__(self, migrations_dir: Path | str):
        """
        Initialize the executor.

        Args:
            migrations_dir: Path to the migrations directory
        """
        self.migrations_dir = Path(migrations_dir)

    async def ensure_migrations_table(self) -> None:
        """Create the migrations tracking table if it doesn't exist."""
        client = await SurrealDBConnectionManager.get_client()

        await client.query(f"""
            DEFINE TABLE IF NOT EXISTS {MIGRATIONS_TABLE} SCHEMAFULL;
            DEFINE FIELD name ON {MIGRATIONS_TABLE} TYPE string;
            DEFINE FIELD applied_at ON {MIGRATIONS_TABLE} TYPE datetime DEFAULT time::now();
            DEFINE INDEX migration_name ON {MIGRATIONS_TABLE} FIELDS name UNIQUE;
        """)

    async def get_applied_migrations(self) -> list[str]:
        """
        Get list of already applied migration names.

        Returns:
            List of migration names that have been applied
        """
        await self.ensure_migrations_table()

        client = await SurrealDBConnectionManager.get_client()
        result = await client.query(f"SELECT name, applied_at FROM {MIGRATIONS_TABLE} ORDER BY applied_at;")

        if result.is_empty:
            return []

        return [r["name"] for r in result.all_records]

    def get_available_migrations(self) -> list[str]:
        """
        Get list of all migration files in the migrations directory.

        Returns:
            List of migration names sorted by number
        """
        if not self.migrations_dir.exists():
            return []

        migrations = []
        for filepath in self.migrations_dir.glob("*.py"):
            name = filepath.stem
            if name.startswith("_"):
                continue
            try:
                parse_migration_name(name)
                migrations.append(name)
            except ValueError:
                continue

        return sorted(migrations)

    def get_pending_migrations(self, applied: list[str]) -> list[str]:
        """
        Get list of migrations that haven't been applied yet.

        Args:
            applied: List of already applied migration names

        Returns:
            List of pending migration names
        """
        available = self.get_available_migrations()
        return [m for m in available if m not in applied]

    def load_migration(self, name: str) -> Migration:
        """
        Load a migration from file.

        Args:
            name: Migration name (e.g., "0001_initial")

        Returns:
            Migration object

        Raises:
            FileNotFoundError: If migration file doesn't exist
            ImportError: If migration file is invalid
        """
        filepath = self.migrations_dir / f"{name}.py"

        if not filepath.exists():
            raise FileNotFoundError(f"Migration file not found: {filepath}")

        spec = importlib.util.spec_from_file_location(name, filepath)
        if not spec or not spec.loader:
            raise ImportError(f"Could not load migration: {name}")

        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        migration = getattr(module, "migration", None)
        # Check by class name to handle different import paths (src.surreal_orm vs surreal_orm)
        if migration is None or type(migration).__name__ != "Migration":
            raise ImportError(f"Migration file must define 'migration' variable: {name}")

        return migration  # type: ignore[no-any-return]

    @staticmethod
    def _operations_to_run(migration: Migration, schema_only: bool) -> list[Operation]:
        """The operations ``migrate()`` runs for ``migration``: DDL only when ``schema_only``."""
        return migration.schema_operations if schema_only else migration.operations

    def _sort_by_dependencies(self, migrations: list[Migration]) -> list[Migration]:
        """
        Topologically sort migrations by dependencies.

        Args:
            migrations: List of migrations to sort

        Returns:
            Sorted list of migrations
        """
        sorted_migrations: list[Migration] = []
        remaining = migrations.copy()
        seen: set[str] = set()
        max_iterations = len(migrations) * 2

        iteration = 0
        while remaining and iteration < max_iterations:
            iteration += 1
            for m in remaining:
                if all(dep in seen for dep in m.dependencies):
                    sorted_migrations.append(m)
                    seen.add(m.name)
                    remaining.remove(m)
                    break

        if remaining:
            raise ValueError(f"Circular dependency detected in migrations: {[m.name for m in remaining]}")

        return sorted_migrations

    async def migrate(
        self,
        target: str | None = None,
        fake: bool = False,
        schema_only: bool = True,
    ) -> list[str]:
        """
        Apply pending migrations.

        Args:
            target: Optional target migration name. If None, apply all pending.
            fake: If True, mark as applied without executing.
            schema_only: If True, only apply schema operations (DDL).
                        If False, also apply data migrations (DML).

        Returns:
            List of applied migration names

        Raises:
            ValueError: An operation about to run refuses itself (for example a
                ``CreateIndex`` combining index kinds). Unless ``fake``, every
                operation of every pending migration is checked before the
                first operation statement, so nothing is applied or recorded.
        """
        await self.ensure_migrations_table()

        applied = await self.get_applied_migrations()
        pending_names = self.get_pending_migrations(applied)

        if target:
            # Filter to migrations up to and including target
            pending_names = [n for n in pending_names if n <= target]

        if not pending_names:
            logger.info("No migrations to apply.")
            return []

        # Load and sort migrations
        pending_migrations = [self.load_migration(name) for name in pending_names]
        sorted_migrations = self._sort_by_dependencies(pending_migrations)

        client = await SurrealDBConnectionManager.get_client()
        applied_names: list[str] = []

        if not fake:
            # Check every operation about to run, across all pending
            # migrations, before the first operation statement: a definition
            # the server refuses (two index kinds on 4.x) in a later migration
            # must not leave the earlier ones applied. Only the bookkeeping
            # reads above have been sent at this point.
            for migration in sorted_migrations:
                for op in self._operations_to_run(migration, schema_only):
                    op._check_forwards()

        for migration in sorted_migrations:
            logger.info(f"Applying migration: {migration.name}")

            if not fake:
                # Execute each operation
                for op in self._operations_to_run(migration, schema_only):
                    sql = op.forwards()
                    if sql:
                        logger.debug(f"Executing: {sql[:100]}...")
                        try:
                            response = await client.query(sql)
                            _check_statements(response, sql, f"Migration failed at {op.describe()}")
                        except Exception as e:
                            logger.error(f"Migration failed at {op.describe()}: {e}")
                            raise

                    # Handle async data migrations
                    if isinstance(op, DataMigration) and op.forwards_func:
                        await op.forwards_func()

            # Record migration as applied. Checked like any other statement: a
            # rejected CREATE here leaves the migration applied but unrecorded,
            # so the next `migrate()` would replay it against a schema it has
            # already changed.
            record_sql = f"CREATE {MIGRATIONS_TABLE} SET name = $name;"
            response = await client.query(record_sql, {"name": migration.name})
            _check_statements(response, record_sql, f"Failed to record migration {migration.name} as applied")

            applied_names.append(migration.name)
            logger.info(f"Applied: {migration.name}")

        return applied_names

    async def rollback(self, target: str) -> list[str]:
        """
        Rollback migrations to target.

        Args:
            target: Target migration name to rollback to.
                    Migrations after this will be rolled back.

        Returns:
            List of rolled back migration names
        """
        await self.ensure_migrations_table()

        applied = await self.get_applied_migrations()

        # Get migrations to rollback (in reverse order)
        to_rollback = [name for name in reversed(applied) if name > target]

        if not to_rollback:
            logger.info("No migrations to rollback.")
            return []

        client = await SurrealDBConnectionManager.get_client()
        rolled_back: list[str] = []

        for name in to_rollback:
            migration = self.load_migration(name)

            if not migration.is_reversible:
                raise ValueError(f"Migration {name} is not reversible")

            logger.info(f"Rolling back: {name}")

            # Execute backwards SQL
            for sql in migration.backwards_sql():
                if sql:
                    logger.debug(f"Executing: {sql[:100]}...")
                    try:
                        response = await client.query(sql)
                        _check_statements(response, sql, f"Rollback failed for migration {name}")
                    except MigrationStatementError as e:
                        # Raised as is, like migrate() does. Wrapping it in a plain
                        # RuntimeError hid SchemaChangeRefusedError (the rollback of
                        # a widening is its typical case) from an `except` on it.
                        # Its message already names the migration, and it is
                        # still a RuntimeError.
                        logger.error(f"Rollback failed for migration {name}, SQL: {sql[:200]}... Error: {e}")
                        raise
                    except Exception as e:
                        logger.error(f"Rollback failed for migration {name}, SQL: {sql[:200]}... Error: {e}")
                        raise RuntimeError(f"Rollback failed for migration {name}: {e}") from e

            # Handle async data migrations backwards
            for op in reversed(migration.operations):
                if isinstance(op, DataMigration) and op.backwards_func:
                    await op.backwards_func()

            # Remove migration record — checked for the mirror reason: an
            # unrecorded rollback leaves the migration listed as applied.
            record_sql = f"DELETE {MIGRATIONS_TABLE} WHERE name = $name;"
            response = await client.query(record_sql, {"name": name})
            _check_statements(response, record_sql, f"Failed to un-record rolled back migration {name}")

            rolled_back.append(name)
            logger.info(f"Rolled back: {name}")

        return rolled_back

    async def upgrade(self, target: str | None = None) -> list[str]:
        """
        Apply data migrations only.

        This is separate from schema migrations to allow running
        data transformations independently.

        Args:
            target: Optional target migration name

        Returns:
            List of migrations whose data operations were applied
        """
        await self.ensure_migrations_table()

        applied = await self.get_applied_migrations()
        applied_names: list[str] = []

        client = await SurrealDBConnectionManager.get_client()

        to_run: list[Migration] = []
        for name in applied:
            if target and name > target:
                break

            migration = self.load_migration(name)
            if migration.has_data_migrations:
                to_run.append(migration)

        # Same rule as migrate(): check everything before the first statement.
        for migration in to_run:
            for op in migration.data_operations:
                op._check_forwards()

        for migration in to_run:
            name = migration.name
            logger.info(f"Running data migrations for: {name}")

            for op in migration.data_operations:
                sql = op.forwards()
                if sql:
                    logger.debug(f"Executing: {sql[:100]}...")
                    response = await client.query(sql)
                    _check_statements(response, sql, f"Data migration failed at {op.describe()}")

                if isinstance(op, DataMigration) and op.forwards_func:
                    await op.forwards_func()

            applied_names.append(name)

        return applied_names

    async def get_migration_status(self) -> dict[str, dict[str, bool | int]]:
        """
        Get status of all migrations.

        Returns:
            Dict mapping migration name to status info
        """
        applied = await self.get_applied_migrations()
        available = self.get_available_migrations()

        status = {}
        for name in available:
            is_applied = name in applied
            migration = self.load_migration(name)
            status[name] = {
                "applied": is_applied,
                "reversible": migration.is_reversible,
                "has_data": migration.has_data_migrations,
                "operations": len(migration.operations),
            }

        return status

    async def show_sql(self, name: str) -> str:
        """
        Show the SQL that would be executed for a migration.

        Args:
            name: Migration name

        Returns:
            SQL statements as a string
        """
        migration = self.load_migration(name)
        statements = migration.forwards_sql()
        return "\n\n".join(statements)
