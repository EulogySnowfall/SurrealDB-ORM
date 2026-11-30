"""
Integration tests for v0.40.0 — SurrealDB 4.x on ``main``.

``CreateIndex`` and one index kind (#585)
-----------------------------------------
SurrealDB 4.x refuses a ``DEFINE INDEX`` that combines ``UNIQUE``, ``FULLTEXT``
and ``HNSW``. ``migrate()`` checks every operation it is about to run before the
first operation statement, so a bad index in a later migration leaves the
database exactly as it was: not even the earlier migrations are applied or
recorded.

``first()`` orders by ``id`` (#583)
-----------------------------------
Without ``ORDER BY`` an indexed filter returns its rows in index order, so
``first()`` used to return the row with the smallest indexed value, not the
smallest id. It adds ``ORDER BY id`` when no ordering is set.

``SchemaChangeRefusedError`` (#584)
-----------------------------------
A database created by SurrealDB 4.x is at compatibility level 4, where the
server refuses to narrow a field of a populated SCHEMAFULL table or to add a
field whose type does not accept ``NONE``. The executor and ``define_table()``
raise ``SchemaChangeRefusedError`` for that refusal; an empty table or a
database at level 3 accepts the same statements, and a refusal that is not the
compatibility-level one (``TYPE RELATION`` on a table holding records) stays a
plain ``MigrationStatementError``. ``DatabaseIntrospector`` reads the level
into ``SchemaState.compatibility``.

Buckets and the global bucket (#586)
------------------------------------
SurrealDB 4.x refuses a ``DEFINE BUCKET`` without ``BACKEND`` (``needs a
BACKEND``). ``DefineBucket(backend=None)`` renders ``BACKEND 'global://'``,
which parses: a server started without ``SURREAL_GLOBAL_BUCKET`` (the test
servers) refuses it because no global bucket is configured.

``FileInfo.etag`` (#586)
------------------------
SurrealDB 4.x reports an ``etag`` in every ``file::head()`` / ``file::list()``
entry; ``FileInfo`` carries it. File storage needs no server flag on 4.x.

The upgrade guide's SurrealQL (#589)
------------------------------------
Every ``surql`` block of ``docs/upgrading-to-surrealdb-4.md`` runs on the pin,
each in a fresh database of its own: every statement succeeds, except those the
guide marks ``-- refused: <text>`` (an error containing that text), and a
``-- returns: <value>`` statement returns that value.

The unit half is ``tests/test_v040_unit.py``.
"""

import shutil
import tempfile
from collections.abc import AsyncIterator, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from src import surreal_orm
from src.surreal_orm import BaseSurrealModel, SurrealConfigDict
from src.surreal_orm.migrations.constants import MIGRATIONS_TABLE
from src.surreal_orm.migrations.db_introspector import DatabaseIntrospector
from src.surreal_orm.migrations.executor import MigrationExecutor, MigrationStatementError, SchemaChangeRefusedError
from src.surreal_orm.migrations.generator import MigrationGenerator
from src.surreal_orm.migrations.migration import Migration
from src.surreal_orm.migrations.operations import (
    AddField,
    AlterField,
    AlterTable,
    CreateIndex,
    CreateTable,
    DefineBucket,
    Operation,
)
from src.surreal_orm.migrations.state import SchemaState
from surreal_sdk.files import FileInfo, FileRef
from tests.conftest import SURREALDB_NAMESPACE, SURREALDB_PASS, SURREALDB_URL, SURREALDB_USER
from tests.upgrade_guide import GUIDE, parse_block, surql_blocks

SURREALDB_DATABASE = "test_v040"

IX_TABLE = "v40_ix"
PERSON_TABLE = "v40_person"
BOOK_TABLE = "v40_book"
LOOSE_TABLE = "v40_loose"
PLAIN_TABLE = "v40_plain"
EDGE_END_TABLE = "v40_a"
TABLES = [IX_TABLE, PERSON_TABLE, BOOK_TABLE, LOOSE_TABLE, PLAIN_TABLE, EDGE_END_TABLE, MIGRATIONS_TABLE]

#: A database switched to compatibility level 3 (I-C4), removed after the test.
LEVEL3_DATABASE = "v40_level3"


class V40Person(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name=PERSON_TABLE)

    id: str | None = None
    age: int


@pytest.fixture(scope="module", autouse=True)
def setup_surrealdb() -> None:
    """Point the ORM at this file's database."""
    surreal_orm.SurrealDBConnectionManager.set_connection(
        SURREALDB_URL,
        SURREALDB_USER,
        SURREALDB_PASS,
        SURREALDB_NAMESPACE,
        SURREALDB_DATABASE,
    )


@pytest.fixture(autouse=True)
async def clean_database() -> AsyncIterator[None]:
    """Drop this file's tables and the migration records before and after each test."""

    async def cleanup() -> None:
        client = await surreal_orm.SurrealDBConnectionManager.get_client()
        for table in TABLES:
            await client.query(f"REMOVE TABLE IF EXISTS {table};")

    await cleanup()
    yield
    await cleanup()


@pytest.fixture
def migrations_dir() -> Iterator[Path]:
    """A throwaway migrations directory."""
    path = Path(tempfile.mkdtemp())
    yield path
    shutil.rmtree(path)


async def _query(sql: str, variables: dict[str, Any] | None = None) -> Any:
    client = await surreal_orm.SurrealDBConnectionManager.get_client()
    return await client.query(sql, variables or {})


async def _tables() -> set[str]:
    info = (await _query("INFO FOR DB;")).first_result
    assert info is not None and isinstance(info.result, dict)
    return set(info.result["tables"])


@pytest.mark.integration
async def test_a_two_kind_index_in_a_later_migration_sends_nothing(migrations_dir: Path) -> None:
    """I-I1: ``0001`` creates the table, ``0002`` combines UNIQUE and FULLTEXT on it."""
    generator = MigrationGenerator(migrations_dir)
    first = generator.generate(name="create_v40_ix", operations=[CreateTable(name=IX_TABLE)]).stem
    second = generator.generate(
        name="bad_index",
        operations=[CreateIndex(table=IX_TABLE, name="v40_ix_both", fields=["f"], unique=True, search_analyzer="v40_az")],
        dependencies=[first],
    ).stem

    with pytest.raises(ValueError) as exc:
        await MigrationExecutor(migrations_dir).migrate()

    assert str(exc.value) == (
        "CreateIndex 'v40_ix_both' on 'v40_ix' combines UNIQUE and FULLTEXT: "
        "SurrealDB 4.x accepts one index kind per DEFINE INDEX. Define one index per kind."
    )
    assert IX_TABLE not in await _tables()
    recorded = (await _query(f"SELECT VALUE name FROM {MIGRATIONS_TABLE};")).all_records
    assert first not in recorded
    assert second not in recorded
    assert recorded == []


@pytest.mark.integration
async def test_the_first_migration_alone_still_applies(migrations_dir: Path) -> None:
    """Only the operations about to run are checked: a target before the bad one applies."""
    generator = MigrationGenerator(migrations_dir)
    first = generator.generate(name="create_v40_ix", operations=[CreateTable(name=IX_TABLE)]).stem
    generator.generate(
        name="bad_index",
        operations=[CreateIndex(table=IX_TABLE, name="v40_ix_both", fields=["f"], unique=True, hnsw=True)],
        dependencies=[first],
    )

    assert await MigrationExecutor(migrations_dir).migrate(target=first) == [first]

    assert IX_TABLE in await _tables()
    assert (await _query(f"SELECT VALUE name FROM {MIGRATIONS_TABLE};")).all_records == [first]


@pytest.mark.integration
async def test_first_orders_by_id_on_an_indexed_filter() -> None:
    """I-F1: index order would give ``v40_person:14`` (age 86); ``first()`` gives id 1."""
    await _query(f"DEFINE INDEX v40_person_age ON {PERSON_TABLE} FIELDS age;")
    for n in range(1, 21):
        await _query(f"CREATE {PERSON_TABLE}:{n} SET age = $age;", {"age": 100 - n})

    person = await V40Person.objects().filter(age__gt=85).first()

    assert person.age == 99
    assert person.id == "1"


# --------------------------------------------------------------------------- #
# SchemaChangeRefusedError — the compatibility-level-4 refusal (#584)
# --------------------------------------------------------------------------- #


class V40Book(BaseSurrealModel):
    """``v40_book`` with a required field the populated table does not have yet (I-C6)."""

    model_config = SurrealConfigDict(table_name=BOOK_TABLE, schema_mode="SCHEMAFULL")

    id: str | None = None
    title: str
    pages: int


class _InMemoryExecutor(MigrationExecutor):
    """Serves the given migrations instead of reading files (the code under test is the apply path)."""

    def __init__(self, *migrations: Migration) -> None:
        super().__init__(Path(tempfile.gettempdir()) / "v40-no-migrations-dir")
        self._migrations = {m.name: m for m in migrations}

    def get_available_migrations(self) -> list[str]:
        return sorted(self._migrations)

    def load_migration(self, name: str) -> Migration:
        return self._migrations[name]


async def _migrate(*operations: Operation) -> list[str]:
    """Apply one migration holding ``operations`` through the executor."""
    return await _InMemoryExecutor(Migration(name="0001_v40_change", operations=list(operations))).migrate()


async def _ok(sql: str) -> None:
    """Run SQL and fail the test on any statement-level error."""
    response = await _query(sql)
    errors = [str(r.result) for r in response.results if r.status.value == "ERR"]
    assert errors == [], f"{errors}\nSQL: {sql}"


async def _fields(table: str) -> dict[str, str]:
    info = (await _query(f"INFO FOR TABLE {table};")).first_result
    assert info is not None and isinstance(info.result, dict)
    return dict(info.result["fields"])


async def _populated_book() -> None:
    """SCHEMAFULL ``v40_book`` (``title``, ``tags array<string>``) holding one row."""
    await _ok(
        f"DEFINE TABLE {BOOK_TABLE} SCHEMAFULL;"
        f"DEFINE FIELD title ON {BOOK_TABLE} TYPE string;"
        f"DEFINE FIELD tags ON {BOOK_TABLE} TYPE array<string>;"
        f"CREATE {BOOK_TABLE}:1 SET title = 'x', tags = ['a'];"
    )


NARROW_TAGS = AlterField(table=BOOK_TABLE, name="tags", field_type="array<int>", previous_type="array<string>")


def _add_price(default: Decimal | None) -> AddField:
    return AddField(table=BOOK_TABLE, name="price", field_type="decimal", default=default)


@pytest.mark.integration
async def test_narrowing_a_populated_field_is_refused_by_name() -> None:
    """I-C1: ``array<string>`` → ``array<int>`` on a populated SCHEMAFULL table."""
    await _populated_book()

    with pytest.raises(SchemaChangeRefusedError) as exc:
        await _migrate(NARROW_TAGS)

    error = exc.value
    assert isinstance(error, MigrationStatementError)
    assert (error.table, error.field, error.level, error.reason) == (BOOK_TABLE, "tags", 4, "narrowing")
    assert str(error).startswith(
        f"Migration failed at {NARROW_TAGS.describe()}: SurrealDB refused to change field `tags` of table "
        f"`{BOOK_TABLE}`: the table is SCHEMAFULL, has rows, and the database is at compatibility level 4. "
    )
    assert "a RawSQL operation until MigrateExistingRows ships in 0.41.0" in str(error)
    assert (await _fields(BOOK_TABLE))["tags"].startswith(f"DEFINE FIELD tags ON {BOOK_TABLE} TYPE array<string>")
    assert (await _query(f"SELECT VALUE name FROM {MIGRATIONS_TABLE};")).all_records == []


@pytest.mark.integration
@pytest.mark.parametrize("default", [None, Decimal(0)], ids=["no-default", "default"])
async def test_a_required_field_on_a_populated_table_is_refused_by_name(default: Decimal | None) -> None:
    """I-C2: a non-nullable ``decimal`` is refused, with or without a ``DEFAULT`` (M5)."""
    await _populated_book()

    with pytest.raises(SchemaChangeRefusedError) as exc:
        await _migrate(_add_price(default))

    assert (exc.value.table, exc.value.field, exc.value.level, exc.value.reason) == (
        BOOK_TABLE,
        "price",
        4,
        "requires_value",
    )
    assert "price" not in await _fields(BOOK_TABLE)


@pytest.mark.integration
async def test_an_empty_table_accepts_both_changes() -> None:
    """I-C3."""
    await _ok(f"DEFINE TABLE {BOOK_TABLE} SCHEMAFULL;DEFINE FIELD tags ON {BOOK_TABLE} TYPE array<string>;")

    assert await _migrate(NARROW_TAGS, _add_price(None)) == ["0001_v40_change"]

    fields = await _fields(BOOK_TABLE)
    assert fields["tags"].startswith(f"DEFINE FIELD tags ON {BOOK_TABLE} TYPE array<int>")
    assert fields["price"].startswith(f"DEFINE FIELD price ON {BOOK_TABLE} TYPE decimal")


@pytest.fixture
async def level3_database() -> AsyncIterator[None]:
    """``v40_level3`` at compatibility level 3, active through ``using()``; removed afterwards."""
    manager = surreal_orm.SurrealDBConnectionManager
    manager.add_connection(
        LEVEL3_DATABASE,
        url=SURREALDB_URL,
        user=SURREALDB_USER,
        password=SURREALDB_PASS,
        namespace=SURREALDB_NAMESPACE,
        database=LEVEL3_DATABASE,
    )
    try:
        async with manager.using(LEVEL3_DATABASE):
            await _ok("ALTER DATABASE COMPATIBILITY 3;")
            info = (await _query("INFO FOR DB;")).first_result
            assert info is not None and isinstance(info.result, dict)
            assert info.result["compatibility"] == 3
            yield
    finally:
        await manager.remove_connection(LEVEL3_DATABASE)
        await _ok(f"REMOVE DATABASE IF EXISTS {LEVEL3_DATABASE};")


@pytest.mark.integration
async def test_level_3_accepts_both_changes_on_a_populated_table(level3_database: None) -> None:
    """I-C4: the I-C1 / I-C2 operations are applied, as on 3.x."""
    await _populated_book()

    assert await _migrate(NARROW_TAGS, _add_price(Decimal(0))) == ["0001_v40_change"]

    fields = await _fields(BOOK_TABLE)
    assert fields["tags"].startswith(f"DEFINE FIELD tags ON {BOOK_TABLE} TYPE array<int>")
    assert fields["price"].startswith(f"DEFINE FIELD price ON {BOOK_TABLE} TYPE decimal")


@pytest.mark.integration
async def test_define_table_names_the_refusal_with_its_own_remedy() -> None:
    """I-C6: ``define_table()`` cannot add MIGRATE EXISTING ROWS; the remedy says to use a migration."""
    await _populated_book()

    with pytest.raises(SchemaChangeRefusedError) as exc:
        await V40Book.define_table()

    error = exc.value
    assert (error.table, error.field, error.reason) == (BOOK_TABLE, "pages", "requires_value")
    assert str(error).startswith("define_table(V40Book): SurrealDB refused to change field `pages` of table ")
    assert (
        "define_table() cannot add MIGRATE EXISTING ROWS: apply this change through a migration with a RawSQL "
        "operation that adds it to the field definition, or apply it to an empty table."
    ) in str(error)
    assert "RawSQL operation until" not in str(error)


@pytest.mark.integration
async def test_schemaless_to_schemafull_leaves_the_documented_partial_state() -> None:
    """I-C7 (M18): the table becomes SCHEMAFULL, the field is refused, and writes to it fail."""
    await _ok(f"DEFINE TABLE {LOOSE_TABLE} SCHEMALESS;CREATE {LOOSE_TABLE}:1 SET a = 'x';CREATE {LOOSE_TABLE}:2 SET a = 'x';")

    with pytest.raises(SchemaChangeRefusedError) as exc:
        await _migrate(
            AlterTable(name=LOOSE_TABLE, schema_mode="SCHEMAFULL", previous_schema_mode="SCHEMALESS"),
            AddField(table=LOOSE_TABLE, name="a", field_type="string"),
        )

    assert (exc.value.table, exc.value.field, exc.value.reason) == (LOOSE_TABLE, "a", "requires_value")
    info = (await _query(f"INFO FOR TABLE {LOOSE_TABLE}; INFO FOR DB;")).results
    assert "a" not in info[0].result["fields"]
    assert "SCHEMAFULL" in info[1].result["tables"][LOOSE_TABLE]
    write = (await _query(f"UPDATE {LOOSE_TABLE}:1 SET a = 'y';")).results[0]
    assert write.status.value == "ERR"
    assert "no such field exists" in str(write.result)


@pytest.mark.integration
async def test_type_relation_refusal_stays_a_plain_statement_error() -> None:
    """I-C8 (M19), guard: not a compatibility-level message, so not the subclass."""
    await _ok(f"DEFINE TABLE {EDGE_END_TABLE};DEFINE TABLE {PLAIN_TABLE};CREATE {PLAIN_TABLE}:1 SET v = 1;")

    with pytest.raises(MigrationStatementError) as exc:
        await _migrate(
            AlterTable(name=PLAIN_TABLE, table_type="RELATION", relation_in=EDGE_END_TABLE, relation_out=EDGE_END_TABLE)
        )

    assert type(exc.value) is MigrationStatementError
    assert "Cannot make" in str(exc.value)
    assert "TYPE RELATION" in str(exc.value)


@pytest.mark.integration
async def test_introspection_reads_level_4() -> None:
    """I-C5: a database created by SurrealDB 4.x is at level 4."""
    assert (await DatabaseIntrospector().introspect()).compatibility == 4


@pytest.mark.integration
async def test_introspection_reads_level_3(level3_database: None) -> None:
    """I-C5: ``v40_level3`` after ``ALTER DATABASE COMPATIBILITY 3``."""
    state = await DatabaseIntrospector().introspect()

    assert state.compatibility == 3
    assert state == SchemaState(buckets={})


# --------------------------------------------------------------------------- #
# Buckets: backend=None is BACKEND 'global://' (#586)
# --------------------------------------------------------------------------- #

GLOBAL_BUCKET = "v40_global"


@pytest.mark.integration
async def test_the_global_bucket_statement_parses_and_names_the_missing_configuration() -> None:
    """I-B1: no ``SURREAL_GLOBAL_BUCKET`` on the test server, so the server says so (not ``needs a BACKEND``)."""
    try:
        with pytest.raises(MigrationStatementError) as exc:
            await _migrate(DefineBucket(GLOBAL_BUCKET))

        assert "No global bucket has been configured" in str(exc.value)
        assert "needs a BACKEND" not in str(exc.value)
        assert f"DEFINE BUCKET {GLOBAL_BUCKET} BACKEND 'global://';" in str(exc.value)
    finally:
        await _ok(f"REMOVE BUCKET IF EXISTS {GLOBAL_BUCKET};")


# --------------------------------------------------------------------------- #
# FileInfo.etag (#586)
# --------------------------------------------------------------------------- #

ETAG_BUCKET = "v40_files"


@pytest.mark.integration
async def test_file_head_and_file_list_carry_the_etag() -> None:
    """I-B2: every ``FileInfo`` from a ``memory`` bucket has a non-empty ``str`` etag."""
    client = await surreal_orm.SurrealDBConnectionManager.get_client()
    try:
        await _ok(f"DEFINE BUCKET OVERWRITE {ETAG_BUCKET} BACKEND 'memory';")
        for key in ("/e/a.txt", "/e/b.txt"):
            await client.file_put(FileRef(ETAG_BUCKET, key), key.encode())

        head = await client.file_head(FileRef(ETAG_BUCKET, "/e/a.txt"))
        listed = await client.file_list(ETAG_BUCKET, prefix="/e/")

        assert isinstance(head, FileInfo)
        assert [info.key for info in listed] == ["/e/a.txt", "/e/b.txt"]
        for info in (head, *listed):
            assert isinstance(info.etag, str) and info.etag, info
        assert listed[0] == head
    finally:
        await _ok(f"REMOVE BUCKET IF EXISTS {ETAG_BUCKET};")


# --------------------------------------------------------------------------- #
# The upgrade guide's SurrealQL (#589)
# --------------------------------------------------------------------------- #

#: Read at collection; the unit half fails when the guide or its blocks are missing.
GUIDE_BLOCKS = surql_blocks() if GUIDE.exists() else []


@pytest.mark.integration
@pytest.mark.parametrize("index", range(len(GUIDE_BLOCKS)), ids=[f"block-{i}" for i in range(len(GUIDE_BLOCKS))])
async def test_every_upgrade_guide_snippet_runs_as_documented(index: int) -> None:
    """Each block in a fresh database: refusals and returned values as the guide states them."""
    statements = parse_block(GUIDE_BLOCKS[index])
    database = f"v40_guide_{index}"
    manager = surreal_orm.SurrealDBConnectionManager
    await _ok(f"REMOVE DATABASE IF EXISTS {database};")
    manager.add_connection(
        database,
        url=SURREALDB_URL,
        user=SURREALDB_USER,
        password=SURREALDB_PASS,
        namespace=SURREALDB_NAMESPACE,
        database=database,
    )
    try:
        async with manager.using(database):
            response = await _query("\n".join(s.sql for s in statements))
    finally:
        await manager.remove_connection(database)
        await _ok(f"REMOVE DATABASE IF EXISTS {database};")

    assert len(response.results) == len(statements)
    for statement, result in zip(statements, response.results, strict=True):
        failed = result.status.value == "ERR"
        if statement.refused is not None:
            assert failed and statement.refused in str(result.result), (statement.sql, result.result)
            continue
        assert not failed, (statement.sql, result.result)
        if statement.checks_value:
            assert result.result == statement.returns, (statement.sql, result.result)
