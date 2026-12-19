"""
Unit tests for v0.40.0 — SurrealDB 4.x on ``main``.

``CreateIndex`` and one index kind (#585)
-----------------------------------------
SurrealDB 4.x accepts one index kind per ``DEFINE INDEX``: ``UNIQUE``,
``FULLTEXT`` or ``HNSW``. A ``CreateIndex`` combining two of them used to render
a statement 3.x stored as one kind (silently dropping the others) and 4.x
refuses at parse time. ``forwards()`` raises now, and ``migrate()`` checks every
operation it is about to run before sending the first operation statement, so a
bad index in a later migration leaves the database untouched.

Construction does not check: a migration file holding such an operation, applied
on 3.x, must still import, roll back (``backwards()`` is a harmless
``REMOVE INDEX``) and be listed by ``get_migration_status()``.

``first()`` orders by ``id`` (#583)
-----------------------------------
Without ``order_by()``, ``first()`` adds ``ORDER BY id`` before ``LIMIT 1``; an
``order_by()`` or a ``similar_to()`` distance order is kept, and the GROUP BY
path (``values()`` + aggregation) is unchanged.

``SchemaChangeRefusedError`` (#584)
-----------------------------------
At compatibility level 4, SurrealDB refuses to change a field of a populated
SCHEMAFULL table when the new definition narrows the old one or does not accept
``NONE``. ``_check_statements()`` raises ``SchemaChangeRefusedError`` (a
``MigrationStatementError``) for that refusal, with the table and field read
back from the server's text (escaped names unescaped), the level and a reason;
the remedy depends on the caller (a migration, or ``define_table()``).
``DatabaseIntrospector`` reads the level from ``INFO FOR DB`` into
``SchemaState.compatibility``, which equality and ``diff()`` ignore.

Buckets and the global bucket (#586)
------------------------------------
SurrealDB 4.x refuses a ``DEFINE BUCKET`` without a ``BACKEND`` clause.
``backend=None`` keeps meaning the server's global bucket and renders
``BACKEND 'global://'``; ``parse_define_bucket()`` reads that clause back as
``None`` and ``BucketState`` equality treats ``'global://'`` as ``None``, so the
render round-trips and a database read compares equal to a model state.

``FileInfo.etag`` (#586)
------------------------
SurrealDB 4.x adds an ``etag`` to every ``file::head()`` / ``file::list()``
entry. ``FileInfo.from_result()`` keeps it when it is a string (quotes
included), else ``None``; it takes no part in equality or hashing, so a
``FileInfo`` built by hand still equals the server's.

Upgrade guide and docs (#589, #585)
-----------------------------------
``docs/upgrading-to-surrealdb-4.md`` covers every item of the upgrade (which
ORM line, the order of the upgrade with the server-side claims cited from
SurrealDB's own 4.0 guide, the behaviour changes, compatibility level 4 and the
two ways through a populated SCHEMALESS → SCHEMAFULL switch, the known
limitations) and is linked from the README documentation table. Its ``surql``
blocks hold one statement per line (``tests/upgrade_guide.py``), so the
integration half can run each of them on the pin. ``docs/orm.md``,
``docs/migrations.md``, ``docs/sdk.md`` and the ``FieldPath`` /
``_render_element_types()`` docstrings state the 4.x behaviour.

Notebooks (#590, #660)
----------------------
Notebooks 00, 02, 13, 15 and 18 carry their SurrealDB 4.x section and are
committed without outputs; notebook 15's ``User`` declares the ``signup_fields``
its ``signup()`` call needs. Running them is ``test-dbs.sh notebooks``.

The live-server half is ``tests/test_v040_integration.py``.
"""

import ast
import copy
import dataclasses
import inspect
import json
import pickle
import re
import textwrap
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.surreal_orm import BaseSurrealModel, Count, FieldPath, SurrealConfigDict
from src.surreal_orm.connection_manager import SurrealDBConnectionManager
from src.surreal_orm.migrations.constants import MIGRATIONS_TABLE
from src.surreal_orm.migrations.db_introspector import DatabaseIntrospector
from src.surreal_orm.migrations.define_parser import parse_define_bucket
from src.surreal_orm.migrations.executor import (
    MigrationExecutor,
    MigrationStatementError,
    SchemaChangeRefusedError,
    _check_statements,
    _read_server_field,
)
from src.surreal_orm.migrations.generator import MigrationGenerator
from src.surreal_orm.migrations.migration import Migration
from src.surreal_orm.migrations.operations import (
    AlterBucket,
    AlterField,
    CreateIndex,
    CreateTable,
    DataMigration,
    DefineBucket,
    Operation,
    _render_element_types,
)
from src.surreal_orm.migrations.state import BucketState, SchemaState, normalize_bucket_backend
from src.surreal_sdk.files import FileInfo, FileRef
from src.surreal_sdk.types import QueryResponse, QueryResult, ResponseStatus
from tests.upgrade_guide import GUIDE, guide_text, parse_block, surql_blocks

# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #

#: Keyword arguments switching each index kind on, in the E-I1 order.
KIND_KWARGS: dict[str, dict[str, Any]] = {
    "UNIQUE": {"unique": True},
    "FULLTEXT": {"search_analyzer": "v40_az", "bm25": True},
    "HNSW": {"hnsw": True, "dimension": 3, "dist": "COSINE"},
}

COMBINATIONS = [
    ("UNIQUE", "FULLTEXT"),
    ("UNIQUE", "HNSW"),
    ("FULLTEXT", "HNSW"),
    ("UNIQUE", "FULLTEXT", "HNSW"),
]


def _index(*kinds: str, name: str = "v40_idx", table: str = "v40_t") -> CreateIndex:
    kwargs: dict[str, Any] = {}
    for kind in kinds:
        kwargs.update(KIND_KWARGS[kind])
    return CreateIndex(table=table, name=name, fields=["f"], **kwargs)


def _e_i1(name: str, table: str, kinds: tuple[str, ...]) -> str:
    return (
        f"CreateIndex {name!r} on {table!r} combines {' and '.join(kinds)}: "
        "SurrealDB 4.x accepts one index kind per DEFINE INDEX. Define one index per kind."
    )


class _FakeClient:
    """Records every query; answers the applied-list ``SELECT`` with ``applied``."""

    def __init__(self, applied: list[str] | None = None) -> None:
        self.applied = list(applied or [])
        self.queries: list[str] = []

    async def query(self, sql: str, variables: dict[str, Any] | None = None) -> Any:
        self.queries.append(sql)
        if sql.startswith(f"SELECT name, applied_at FROM {MIGRATIONS_TABLE}"):
            records = [{"name": n} for n in self.applied]
            return SimpleNamespace(results=[], is_empty=not records, all_records=records)
        if sql.startswith(f"CREATE {MIGRATIONS_TABLE}"):
            assert variables is not None
            self.applied.append(variables["name"])
        elif sql.startswith(f"DELETE {MIGRATIONS_TABLE}"):
            assert variables is not None
            self.applied.remove(variables["name"])
        return SimpleNamespace(results=[], is_empty=True, all_records=[])


def _is_bookkeeping(sql: str) -> bool:
    """The migrations-table DDL and the applied-list read: sent before any check can run."""
    return f"DEFINE TABLE IF NOT EXISTS {MIGRATIONS_TABLE}" in sql or sql.startswith(
        f"SELECT name, applied_at FROM {MIGRATIONS_TABLE}"
    )


@pytest.fixture
def fake_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[_FakeClient]:
    client = _FakeClient()

    async def get_client(cls: Any = None, *args: Any, **kwargs: Any) -> _FakeClient:
        return client

    monkeypatch.setattr(SurrealDBConnectionManager, "get_client", classmethod(get_client))
    yield client


def _write_pair(migrations_dir: Path) -> tuple[str, str]:
    """``0001`` creates ``v40_ix``; ``0002`` adds a UNIQUE + FULLTEXT index on it."""
    generator = MigrationGenerator(migrations_dir)
    first = generator.generate(name="create_v40_ix", operations=[CreateTable(name="v40_ix")]).stem
    second = generator.generate(
        name="bad_index",
        operations=[_index("UNIQUE", "FULLTEXT", name="v40_ix_both", table="v40_ix")],
        dependencies=[first],
    ).stem
    return first, second


# --------------------------------------------------------------------------- #
# U-I1 — forwards() refuses two kinds; construction and backwards() do not
# --------------------------------------------------------------------------- #


class TestCreateIndexOneKind:
    """U-I1."""

    @pytest.mark.parametrize("kinds", COMBINATIONS, ids=["+".join(c) for c in COMBINATIONS])
    def test_forwards_raises_e_i1(self, kinds: tuple[str, ...]) -> None:
        op = _index(*kinds)  # construction succeeds
        with pytest.raises(ValueError) as exc:
            op.forwards()
        assert str(exc.value) == _e_i1("v40_idx", "v40_t", kinds)

    @pytest.mark.parametrize("kinds", COMBINATIONS, ids=["+".join(c) for c in COMBINATIONS])
    def test_check_forwards_raises_the_same_error(self, kinds: tuple[str, ...]) -> None:
        with pytest.raises(ValueError) as exc:
            _index(*kinds)._check_forwards()
        assert str(exc.value) == _e_i1("v40_idx", "v40_t", kinds)

    @pytest.mark.parametrize("kinds", COMBINATIONS, ids=["+".join(c) for c in COMBINATIONS])
    def test_backwards_still_removes_the_index(self, kinds: tuple[str, ...]) -> None:
        op = _index(*kinds)
        assert op.backwards() == "REMOVE INDEX v40_idx ON v40_t;"
        assert op.reversible is True

    def test_names_are_repr_quoted(self) -> None:
        op = CreateIndex(table="my-t", name="it's", fields=["f"], unique=True, hnsw=True)
        with pytest.raises(ValueError) as exc:
            op.forwards()
        assert str(exc.value).startswith("CreateIndex \"it's\" on 'my-t' combines UNIQUE and HNSW: ")

    @pytest.mark.parametrize(
        ("kinds", "expected"),
        [
            ((), "DEFINE INDEX v40_idx ON v40_t FIELDS f;"),
            (("UNIQUE",), "DEFINE INDEX v40_idx ON v40_t FIELDS f UNIQUE;"),
            (("FULLTEXT",), "DEFINE INDEX v40_idx ON v40_t FIELDS f FULLTEXT ANALYZER v40_az BM25;"),
            (("HNSW",), "DEFINE INDEX v40_idx ON v40_t FIELDS f HNSW DIMENSION 3 DIST COSINE;"),
        ],
        ids=["plain", "unique", "fulltext", "hnsw"],
    )
    def test_single_kind_renders_as_before(self, kinds: tuple[str, ...], expected: str) -> None:
        op = _index(*kinds)
        op._check_forwards()
        assert op.forwards() == expected

    def test_unused_parameters_are_not_checked(self) -> None:
        """``bm25`` without ``search_analyzer`` is ignored, as before; it is not a kind."""
        op = CreateIndex(table="t", name="i", fields=["f"], unique=True, bm25=True, dimension=3)
        assert op.forwards() == "DEFINE INDEX i ON t FIELDS f UNIQUE;"

    def test_base_operation_check_is_a_no_op(self) -> None:
        assert Operation._check_forwards(CreateTable(name="t")) is None
        CreateTable(name="t")._check_forwards()

    def test_no_post_init(self) -> None:
        """D15: the check lives in ``forwards()``, never at construction."""
        assert "__post_init__" not in vars(CreateIndex)

    def test_migration_forwards_sql_raises(self) -> None:
        """``show_sql()`` goes through ``forwards()``: the SQL shown would be refused."""
        migration = Migration(name="0001_x", operations=[_index("UNIQUE", "HNSW")])
        with pytest.raises(ValueError, match="combines UNIQUE and HNSW"):
            migration.forwards_sql()
        assert migration.backwards_sql() == ["REMOVE INDEX v40_idx ON v40_t;"]


# --------------------------------------------------------------------------- #
# U-I2 — migrate() checks every pending operation before the first statement
# --------------------------------------------------------------------------- #


class TestMigrateChecksBeforeSending:
    """U-I2."""

    async def test_nothing_but_bookkeeping_is_sent(self, tmp_path: Path, fake_client: _FakeClient) -> None:
        _write_pair(tmp_path)

        with pytest.raises(ValueError) as exc:
            await MigrationExecutor(tmp_path).migrate()

        assert str(exc.value) == _e_i1("v40_ix_both", "v40_ix", ("UNIQUE", "FULLTEXT"))
        assert fake_client.queries, "the bookkeeping reads run first"
        assert all(_is_bookkeeping(sql) for sql in fake_client.queries), fake_client.queries
        sent = "\n".join(fake_client.queries)
        assert "v40_ix" not in sent
        assert "DEFINE INDEX v40_ix_both" not in sent
        assert f"CREATE {MIGRATIONS_TABLE}" not in sent
        assert fake_client.applied == []

    async def test_schema_only_false_checks_too(self, tmp_path: Path, fake_client: _FakeClient) -> None:
        _write_pair(tmp_path)

        with pytest.raises(ValueError, match="combines UNIQUE and FULLTEXT"):
            await MigrationExecutor(tmp_path).migrate(schema_only=False)

        assert all(_is_bookkeeping(sql) for sql in fake_client.queries), fake_client.queries

    async def test_target_before_the_bad_migration_applies(self, tmp_path: Path, fake_client: _FakeClient) -> None:
        """Only the operations about to run are checked."""
        first, _second = _write_pair(tmp_path)

        applied = await MigrationExecutor(tmp_path).migrate(target=first)

        assert applied == [first]
        assert fake_client.applied == [first]
        assert any(sql.startswith("DEFINE TABLE v40_ix") for sql in fake_client.queries)

    async def test_fake_records_both_without_checking(self, tmp_path: Path, fake_client: _FakeClient) -> None:
        first, second = _write_pair(tmp_path)

        applied = await MigrationExecutor(tmp_path).migrate(fake=True)

        assert applied == [first, second]
        assert fake_client.applied == [first, second]
        assert not any("v40_ix" in sql and not sql.startswith("CREATE") for sql in fake_client.queries)


# --------------------------------------------------------------------------- #
# U-I3 — an applied two-kind migration still rolls back and is listed
# --------------------------------------------------------------------------- #


class TestAppliedTwoKindMigration:
    """U-I3: applied on 3.x, which stored it as one kind."""

    async def test_rollback_sends_remove_index_and_unrecords(self, tmp_path: Path, fake_client: _FakeClient) -> None:
        first, second = _write_pair(tmp_path)
        fake_client.applied = [first, second]

        rolled_back = await MigrationExecutor(tmp_path).rollback(first)

        assert rolled_back == [second]
        assert "REMOVE INDEX v40_ix_both ON v40_ix;" in fake_client.queries
        assert fake_client.applied == [first]

    async def test_status_lists_it(self, tmp_path: Path, fake_client: _FakeClient) -> None:
        first, second = _write_pair(tmp_path)
        fake_client.applied = [first, second]

        status = await MigrationExecutor(tmp_path).get_migration_status()

        assert status[second] == {"applied": True, "reversible": True, "has_data": False, "operations": 1}

    async def test_show_sql_raises_e_i1(self, tmp_path: Path) -> None:
        _first, second = _write_pair(tmp_path)
        with pytest.raises(ValueError, match="combines UNIQUE and FULLTEXT"):
            await MigrationExecutor(tmp_path).show_sql(second)


# --------------------------------------------------------------------------- #
# upgrade() — same pre-pass over its data operations
# --------------------------------------------------------------------------- #


class _RefusingData(DataMigration):
    """A data operation whose check refuses, to observe the ``upgrade()`` pre-pass."""

    def _check_forwards(self) -> None:
        raise ValueError("refused before sending")


class TestUpgradeChecksBeforeSending:
    async def test_upgrade_runs_the_pre_pass(self, monkeypatch: pytest.MonkeyPatch, fake_client: _FakeClient) -> None:
        ok = Migration(name="0001_ok", operations=[DataMigration(forwards_sql="UPDATE v40_a SET x = 1;")])
        bad = Migration(name="0002_bad", operations=[_RefusingData(forwards_sql="UPDATE v40_b SET x = 1;")])
        migrations = {m.name: m for m in (ok, bad)}
        fake_client.applied = list(migrations)
        executor = MigrationExecutor("unused")
        monkeypatch.setattr(executor, "load_migration", lambda name: migrations[name])

        with pytest.raises(ValueError, match="refused before sending"):
            await executor.upgrade()

        assert all(_is_bookkeeping(sql) for sql in fake_client.queries), fake_client.queries

    async def test_upgrade_target_skips_later_migrations(
        self, monkeypatch: pytest.MonkeyPatch, fake_client: _FakeClient
    ) -> None:
        ok = Migration(name="0001_ok", operations=[DataMigration(forwards_sql="UPDATE v40_a SET x = 1;")])
        bad = Migration(name="0002_bad", operations=[_RefusingData(forwards_sql="UPDATE v40_b SET x = 1;")])
        migrations = {m.name: m for m in (ok, bad)}
        fake_client.applied = list(migrations)
        executor = MigrationExecutor("unused")
        monkeypatch.setattr(executor, "load_migration", lambda name: migrations[name])

        assert await executor.upgrade(target="0001_ok") == ["0001_ok"]
        assert "UPDATE v40_a SET x = 1;" in fake_client.queries


# --------------------------------------------------------------------------- #
# first() orders by id when no ordering is set (#583)
# --------------------------------------------------------------------------- #


class V40FirstItem(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="v40_first_item")

    id: str | None = None
    a: int | None = None
    g: str | None = None
    e: list[float] | None = None


class _CapturingClient:
    """Records every query with its bindings and answers it with ``rows``."""

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def query(self, sql: str, variables: dict[str, Any] | None = None) -> Any:
        self.calls.append((sql, dict(variables or {})))
        return SimpleNamespace(results=[], is_empty=not self.rows, all_records=list(self.rows))


@pytest.fixture
def capturing_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[_CapturingClient]:
    client = _CapturingClient([{"a": 2, "g": "x"}])

    async def get_client(cls: Any = None, *args: Any, **kwargs: Any) -> _CapturingClient:
        return client

    monkeypatch.setattr(SurrealDBConnectionManager, "get_client", classmethod(get_client))
    yield client


class TestFirstOrdersById:
    """U-F1 (C-1, C-4): without ``order_by()``, ``first()`` sends ``ORDER BY id`` before ``LIMIT 1``."""

    async def test_filtered(self, capturing_client: _CapturingClient) -> None:
        item = await V40FirstItem.objects().filter(a__gt=1).first()

        assert isinstance(item, V40FirstItem)
        assert capturing_client.calls == [("SELECT * FROM v40_first_item WHERE a > $_f0 ORDER BY id LIMIT 1;", {"_f0": 1})]

    async def test_bare(self, capturing_client: _CapturingClient) -> None:
        await V40FirstItem.objects().first()

        assert capturing_client.calls == [("SELECT * FROM v40_first_item ORDER BY id LIMIT 1;", {})]

    async def test_no_row_still_raises(self, capturing_client: _CapturingClient) -> None:
        capturing_client.rows = []

        with pytest.raises(V40FirstItem.DoesNotExist):
            await V40FirstItem.objects().first()

        assert capturing_client.calls[0][0] == "SELECT * FROM v40_first_item ORDER BY id LIMIT 1;"

    async def test_exec_alone_is_not_ordered(self, capturing_client: _CapturingClient) -> None:
        """C-F4: only ``first()`` adds the order; ``exec()`` and ``limit()`` are unchanged."""
        await V40FirstItem.objects().limit(1).exec()

        assert capturing_client.calls == [("SELECT * FROM v40_first_item LIMIT 1;", {})]


class TestFirstKeepsAnExplicitOrder:
    """U-F2 (C-2, C-3): an ``order_by()`` or a ``similar_to()`` order is kept as it was."""

    async def test_order_by(self, capturing_client: _CapturingClient) -> None:
        await V40FirstItem.objects().order_by("-a").first()

        assert capturing_client.calls == [("SELECT * FROM v40_first_item ORDER BY a DESC LIMIT 1;", {})]

    async def test_similar_to(self, capturing_client: _CapturingClient) -> None:
        await V40FirstItem.objects().similar_to("e", [0.1, 0.2], limit=3).first()

        sql = capturing_client.calls[0][0]
        assert sql.endswith(" ORDER BY _knn_distance LIMIT 1;"), sql
        assert "ORDER BY id" not in sql


class TestFirstOnTheGroupPath:
    """U-F3 (C-F3): ``values()`` + aggregation sends the same GROUP BY text as before."""

    async def test_unchanged(self, capturing_client: _CapturingClient) -> None:
        capturing_client.rows = [{"g": "x", "n": 3}]

        row = await V40FirstItem.objects().values("g").annotate(n=Count()).first()

        assert row == {"g": "x", "n": 3}
        assert capturing_client.calls == [("SELECT g, count() AS n FROM v40_first_item GROUP BY g;", {})]


# --------------------------------------------------------------------------- #
# SchemaChangeRefusedError — the compatibility-level-4 refusal (#584)
# --------------------------------------------------------------------------- #

#: The server's text after the table name, for each reason (SurrealDB 4.0.0 and 4.0.1, M5).
NARROWING_TAIL = (
    ": the table is SCHEMAFULL in a database at compatibility level 4 and has rows, and the new definition "
    "does not accept every value the old one did: add MIGRATE EXISTING ROWS"
)
REQUIRES_VALUE_TAIL = (
    ": the table is SCHEMAFULL in a database at compatibility level 4 and has rows, and the "
    "field's TYPE does not accept NONE: add MIGRATE EXISTING ROWS to say what existing rows hold"
)

NARROWING_WHY = (
    "The new definition does not accept every value the old one did; the server compares the two definitions "
    "and does not read the stored values, so this is refused even when every row would fit. "
)
REQUIRES_VALUE_WHY = (
    "The field's type does not accept NONE; the server refuses this on a populated table without reading the "
    "stored values (even when every row already holds a valid value), and a DEFAULT does not change that. "
)
MIGRATION_REMEDY = (
    "Add MIGRATE EXISTING ROWS to the field definition (a RawSQL operation until MigrateExistingRows ships in "
    "0.41.0), or apply the change to an empty table."
)
DEFINE_TABLE_REMEDY = (
    "define_table() cannot add MIGRATE EXISTING ROWS: apply this change through a migration with a RawSQL "
    "operation that adds it to the field definition, or apply it to an empty table."
)

BOOK_NARROWING = "Cannot change field `tags` of table `book`" + NARROWING_TAIL
BOOK_REQUIRES_VALUE = "Cannot change field `price` of table `book`" + REQUIRES_VALUE_TAIL
SQL = "  ALTER FIELD tags ON book TYPE array<int>;  "

#: M17 (spec §3.2), verbatim: (field as the server writes it, table as the server writes it) -> (field, table).
M17 = [  # (field as the server writes it, table as the server writes it) -> (field, table)
    ("``a-b``", "`my-book`", "a-b", "my-book"),  # DEFINE FIELD `a-b` ON `my-book`
    ("``c\\`d``", "`my-book`", "c`d", "my-book"),  # field c`d
    ("``x y``", "`my-book`", "x y", "my-book"),
    ("``p.q``", "`my-book`", "p.q", "my-book"),  # one field named "p.q"
    ("`meta.k`", "`book`", "meta.k", "book"),  # nested
    ("`meta.`a-b``", "`t`x`", "meta.a-b", "t`x"),  # nested, escaped part; table t`x is raw
    ("`n`", "`t`x`", "n", "t`x"),
    ("``é``", "`t`x`", "é", "t`x"),
    ("``a-b`.`c-d``", "`u`", "a-b.c-d", "u"),  # two escaped parts
    ("``x\\\\y``", "`u`", "x\\y", "u"),  # field x\y (one backslash)
    ("`tags.*`", "`u`", "tags.*", "u"),
]


def _err(*texts: str) -> QueryResponse:
    """A successful RPC whose statements each report ``ERR`` with ``text``."""
    return QueryResponse(results=[QueryResult(status=ResponseStatus.ERR, result=t) for t in texts])


def _e_c1(context: str, field: str, table: str, why: str, remedy: str, server: str, sql: str = SQL) -> str:
    return (
        f"{context}: SurrealDB refused to change field `{field}` of table `{table}`: the table is SCHEMAFULL, "
        f"has rows, and the database is at compatibility level 4. {why}{remedy}\n"
        f"Server: {server}\n"
        f"SQL: {sql.strip()[:500]}"
    )


def _raise(response: QueryResponse, *, in_migration: bool | None = None) -> MigrationStatementError:
    kwargs = {} if in_migration is None else {"in_migration": in_migration}
    with pytest.raises(MigrationStatementError) as exc:
        _check_statements(response, SQL, "Migration failed at Alter field tags on book", **kwargs)
    return exc.value


class TestLevelRefusalNarrowing:
    """U-C1."""

    def test_raises_the_subclass_with_e_c1(self) -> None:
        error = _raise(_err(BOOK_NARROWING))

        assert type(error) is SchemaChangeRefusedError
        assert isinstance(error, MigrationStatementError)
        assert error.table == "book"
        assert error.field == "tags"
        assert error.level == 4
        assert error.reason == "narrowing"
        assert error.server_message == BOOK_NARROWING
        assert str(error) == _e_c1(
            "Migration failed at Alter field tags on book", "tags", "book", NARROWING_WHY, MIGRATION_REMEDY, BOOK_NARROWING
        )

    def test_level_is_read_from_the_text(self) -> None:
        text = BOOK_NARROWING.replace("compatibility level 4", "compatibility level 12")
        error = _raise(_err(text))
        assert isinstance(error, SchemaChangeRefusedError)
        assert error.level == 12
        assert "the database is at compatibility level 12. " in str(error)

    def test_exported_from_the_migrations_package(self) -> None:
        from src.surreal_orm import migrations

        assert migrations.SchemaChangeRefusedError is SchemaChangeRefusedError
        assert "SchemaChangeRefusedError" in migrations.__all__


class TestLevelRefusalRequiresValue:
    """U-C2."""

    def test_raises_the_subclass_with_e_c1(self) -> None:
        error = _raise(_err(BOOK_REQUIRES_VALUE))

        assert isinstance(error, SchemaChangeRefusedError)
        assert (error.table, error.field, error.level, error.reason) == ("book", "price", 4, "requires_value")
        assert str(error) == _e_c1(
            "Migration failed at Alter field tags on book",
            "price",
            "book",
            REQUIRES_VALUE_WHY,
            MIGRATION_REMEDY,
            BOOK_REQUIRES_VALUE,
        )
        assert "without reading the stored values" in str(error)


class TestLevelRefusalOtherAndUnrelated:
    """U-C3, U-C4."""

    def test_unknown_tail_is_other_without_why(self) -> None:
        text = (
            "Cannot change field `tags` of table `book`: the table is SCHEMAFULL in a database at compatibility "
            "level 4 and has rows, and something new happened"
        )
        error = _raise(_err(text))

        assert isinstance(error, SchemaChangeRefusedError)
        assert error.reason == "other"
        assert str(error) == _e_c1("Migration failed at Alter field tags on book", "tags", "book", "", MIGRATION_REMEDY, text)

    @pytest.mark.parametrize(
        "text",
        [
            "The field 'ghost' does not exist",
            "Cannot make `u` TYPE RELATION: it holds u:1, which is not an edge. Delete the record first, "
            "or define the table TYPE ANY",
            # The fixed separators are missing: not the level refusal.
            "Cannot change field `tags` of table `book`: something else",
            # Not at the start of the text.
            "Oops: " + BOOK_NARROWING,
        ],
        ids=["unrelated", "type-relation", "other-cannot-change", "not-at-start"],
    )
    def test_unrelated_error_keeps_the_plain_error_and_text(self, text: str) -> None:
        error = _raise(_err(text))

        assert type(error) is MigrationStatementError
        assert str(error) == f"Migration failed at Alter field tags on book: {text}\nSQL: {SQL.strip()}"

    def test_two_errors_one_matching(self) -> None:
        other = "Found field 'tags.*', but the parent is mismatched"
        error = _raise(_err(other, BOOK_NARROWING))

        assert isinstance(error, SchemaChangeRefusedError)
        assert error.server_message == BOOK_NARROWING
        assert str(error) == (
            _e_c1(
                "Migration failed at Alter field tags on book",
                "tags",
                "book",
                NARROWING_WHY,
                MIGRATION_REMEDY,
                BOOK_NARROWING,
            )
            + f"\nOther errors: {other}"
        )

    def test_first_matching_error_wins_and_the_rest_are_listed(self) -> None:
        first = "Cannot change field `a` of table `book`" + NARROWING_TAIL
        error = _raise(_err("e0", first, BOOK_REQUIRES_VALUE, "e3"))

        assert isinstance(error, SchemaChangeRefusedError)
        assert error.field == "a"
        assert str(error).endswith(f"\nOther errors: e0; {BOOK_REQUIRES_VALUE}; e3")

    def test_ok_statements_do_not_raise(self) -> None:
        ok = QueryResponse(results=[QueryResult(status=ResponseStatus.OK, result=None)])
        _check_statements(ok, SQL, "ctx")
        _check_statements(QueryResponse(), SQL, "ctx")


class TestPickling:
    """U-C8: the keyword-only constructor needs ``__reduce__`` to pickle and copy."""

    @pytest.mark.parametrize(
        "clone",
        [lambda e: pickle.loads(pickle.dumps(e)), copy.copy, copy.deepcopy],
        ids=["pickle", "copy", "deepcopy"],
    )
    def test_round_trip(self, clone: Any) -> None:
        error = _raise(_err(BOOK_REQUIRES_VALUE))
        assert isinstance(error, SchemaChangeRefusedError)

        copied = clone(error)

        assert type(copied) is SchemaChangeRefusedError
        assert str(copied) == str(error)
        assert copied.args == error.args
        assert (copied.table, copied.field, copied.level, copied.reason, copied.server_message) == (
            error.table,
            error.field,
            error.level,
            error.reason,
            error.server_message,
        )


class TestEscapedNamesAreReadBack:
    """U-C9: every M17 text (spec §3.2), as the server writes it."""

    @pytest.mark.parametrize(("shown_field", "shown_table", "field", "table"), M17, ids=[row[2] for row in M17])
    def test_narrowing(self, shown_field: str, shown_table: str, field: str, table: str) -> None:
        text = f"Cannot change field {shown_field} of table {shown_table}" + NARROWING_TAIL
        error = _raise(_err(text))

        assert isinstance(error, SchemaChangeRefusedError)
        assert (error.field, error.table, error.reason) == (field, table, "narrowing")
        assert str(error) == _e_c1(
            "Migration failed at Alter field tags on book", field, table, NARROWING_WHY, MIGRATION_REMEDY, text
        )

    @pytest.mark.parametrize(
        ("shown_field", "shown_table", "field", "table"),
        [row for row in M17 if row[2] in ("p.q", "meta.a-b")],
        ids=["p.q", "meta.a-b"],
    )
    def test_requires_value(self, shown_field: str, shown_table: str, field: str, table: str) -> None:
        text = f"Cannot change field {shown_field} of table {shown_table}" + REQUIRES_VALUE_TAIL
        error = _raise(_err(text))

        assert isinstance(error, SchemaChangeRefusedError)
        assert (error.field, error.table, error.reason) == (field, table, "requires_value")
        assert str(error) == _e_c1(
            "Migration failed at Alter field tags on book", field, table, REQUIRES_VALUE_WHY, MIGRATION_REMEDY, text
        )

    @pytest.mark.parametrize(
        "display",
        ["`unclosed", "a..b", "a.", ".a", "a`b", "`a`b", "`a`.", "`a` .b"],
    )
    def test_reader_returns_an_unreadable_name_unchanged(self, display: str) -> None:
        assert _read_server_field(display) == display

    def test_reader_unescapes_with_a_callable(self) -> None:
        r"""A ``\g<0>`` or ``\1`` in the name is text, never a replacement template."""
        assert _read_server_field("`a\\g<0>\\1`") == "ag<0>1"


class TestRemedyByCaller:
    """U-C10: ``define_table()`` has no migration to add a ``RawSQL`` to."""

    def test_define_table_remedy(self) -> None:
        error = _raise(_err(BOOK_NARROWING), in_migration=False)

        assert isinstance(error, SchemaChangeRefusedError)
        assert str(error) == _e_c1(
            "Migration failed at Alter field tags on book",
            "tags",
            "book",
            NARROWING_WHY,
            DEFINE_TABLE_REMEDY,
            BOOK_NARROWING,
        )
        assert "RawSQL operation until" not in str(error)

    def test_default_is_the_migration_remedy(self) -> None:
        assert str(_raise(_err(BOOK_NARROWING))) == str(_raise(_err(BOOK_NARROWING), in_migration=True))
        assert "RawSQL operation until MigrateExistingRows ships in 0.41.0" in str(_raise(_err(BOOK_NARROWING)))

    def test_unrelated_error_ignores_in_migration(self) -> None:
        error = _raise(_err("boom"), in_migration=False)
        assert type(error) is MigrationStatementError
        assert str(error) == f"Migration failed at Alter field tags on book: boom\nSQL: {SQL.strip()}"


class _RefusingClient(_FakeClient):
    """Answers every ``ALTER FIELD`` with the given per-statement ``ERR`` text."""

    def __init__(self, refusal: str, applied: list[str] | None = None) -> None:
        super().__init__(applied)
        self.refusal = refusal

    async def query(self, sql: str, variables: dict[str, Any] | None = None) -> Any:
        if sql.startswith("ALTER FIELD"):
            self.queries.append(sql)
            return _err(self.refusal)
        return await super().query(sql, variables)


class TestRollbackRaisesTheNamedError:
    """``rollback()`` raises the statement error itself, not a ``RuntimeError`` wrapping it.

    The rollback of a widening is the typical level-4 refusal (``array<string | int>``
    back to ``array<string>``), so ``except SchemaChangeRefusedError`` must see it.
    """

    @staticmethod
    def _write_widening(migrations_dir: Path) -> tuple[str, str]:
        generator = MigrationGenerator(migrations_dir)
        first = generator.generate(name="create_book", operations=[CreateTable(name="book")]).stem
        second = generator.generate(
            name="widen_tags",
            operations=[AlterField(table="book", name="tags", field_type="array<string | int>", previous_type="array<string>")],
            dependencies=[first],
        ).stem
        return first, second

    @staticmethod
    def _install(monkeypatch: pytest.MonkeyPatch, client: _FakeClient) -> None:
        async def get_client(cls: Any = None, *args: Any, **kwargs: Any) -> _FakeClient:
            return client

        monkeypatch.setattr(SurrealDBConnectionManager, "get_client", classmethod(get_client))

    async def test_level_refusal_is_schema_change_refused_error(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        first, second = self._write_widening(tmp_path)
        refusal = "Cannot change field `tags` of table `book`" + NARROWING_TAIL
        client = _RefusingClient(refusal, applied=[first, second])
        self._install(monkeypatch, client)

        with pytest.raises(SchemaChangeRefusedError) as exc:
            await MigrationExecutor(tmp_path).rollback(first)

        error = exc.value
        assert isinstance(error, RuntimeError)  # `except RuntimeError` keeps catching it
        assert (error.table, error.field, error.level, error.reason) == ("book", "tags", 4, "narrowing")
        assert error.server_message == refusal
        assert str(error).startswith(f"Rollback failed for migration {second}: SurrealDB refused to change field")
        assert client.applied == [first, second]  # not un-recorded

    async def test_other_statement_error_is_migration_statement_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        first, second = self._write_widening(tmp_path)
        client = _RefusingClient("boom", applied=[first, second])
        self._install(monkeypatch, client)

        with pytest.raises(MigrationStatementError) as exc:
            await MigrationExecutor(tmp_path).rollback(first)

        assert type(exc.value) is MigrationStatementError
        assert str(exc.value).startswith(f"Rollback failed for migration {second}: boom\nSQL: ALTER FIELD tags ON book")

    async def test_rpc_failure_is_still_wrapped(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        first, second = self._write_widening(tmp_path)

        class _Broken(_FakeClient):
            async def query(self, sql: str, variables: dict[str, Any] | None = None) -> Any:
                if sql.startswith("ALTER FIELD"):
                    raise ConnectionError("socket closed")
                return await super().query(sql, variables)

        self._install(monkeypatch, _Broken([first, second]))

        with pytest.raises(RuntimeError, match=f"^Rollback failed for migration {second}: socket closed$") as exc:
            await MigrationExecutor(tmp_path).rollback(first)

        assert type(exc.value) is RuntimeError
        assert isinstance(exc.value.__cause__, ConnectionError)


# --------------------------------------------------------------------------- #
# SchemaState.compatibility (#584, U-S1)
# --------------------------------------------------------------------------- #


class _InfoClient:
    """Answers ``INFO FOR DB`` with ``db_info``; any other query gets an empty response."""

    def __init__(self, db_info: dict[str, Any]) -> None:
        self.db_info = db_info

    async def query(self, sql: str, variables: dict[str, Any] | None = None) -> QueryResponse:
        if sql.strip().rstrip(";") == "INFO FOR DB":
            return QueryResponse(results=[QueryResult(status=ResponseStatus.OK, result=self.db_info)])
        return QueryResponse(results=[])


async def _introspected_level(db_info: dict[str, Any]) -> int | None:
    conn: Any = _InfoClient(db_info)
    return (await DatabaseIntrospector(connection=conn).introspect()).compatibility


class TestSchemaStateCompatibility:
    """U-S1: the level is read from ``INFO FOR DB`` and never compared."""

    def test_default_is_none(self) -> None:
        assert SchemaState().compatibility is None

    def test_not_compared(self) -> None:
        assert SchemaState(compatibility=4) == SchemaState()
        assert SchemaState(compatibility=4) == SchemaState(compatibility=3)

    def test_clone_carries_it(self) -> None:
        assert SchemaState(compatibility=3).clone().compatibility == 3

    def test_diff_ignores_it(self) -> None:
        assert SchemaState(compatibility=3).diff(SchemaState(compatibility=4)) == []

    @pytest.mark.parametrize("level", [4, 3])
    async def test_read_from_info_for_db(self, level: int) -> None:
        assert await _introspected_level({"compatibility": level, "tables": {}}) == level

    async def test_read_without_tables(self) -> None:
        """Set before the early return of a database reporting no ``tables`` dict."""
        assert await _introspected_level({"compatibility": 4}) == 4

    @pytest.mark.parametrize(
        "db_info",
        [{"tables": {}}, {"compatibility": True, "tables": {}}, {"compatibility": "4", "tables": {}}],
        ids=["missing", "bool", "str"],
    )
    async def test_anything_but_an_int_is_none(self, db_info: dict[str, Any]) -> None:
        assert await _introspected_level(db_info) is None

    async def test_unreadable_info_is_none(self) -> None:
        """``INFO FOR DB`` failing: the introspector logs it and returns an empty state."""

        async def failing(sql: str, variables: dict[str, Any] | None = None) -> QueryResponse:
            raise RuntimeError("down")

        conn: Any = SimpleNamespace(query=failing)
        assert (await DatabaseIntrospector(connection=conn).introspect()).compatibility is None


# --------------------------------------------------------------------------- #
# Buckets: backend=None is BACKEND 'global://' (#586)
# --------------------------------------------------------------------------- #


class TestGlobalBucketRender:
    """U-B1: 4.x refuses a ``DEFINE BUCKET`` without ``BACKEND``; ``None`` names the global bucket."""

    def test_define_bucket(self) -> None:
        """C-5."""
        assert DefineBucket("b").forwards() == "DEFINE BUCKET b BACKEND 'global://';"

    def test_alter_bucket_backwards_to_the_global_bucket(self) -> None:
        """C-6: the permission clause renders as before."""
        op = AlterBucket("b", backend=None, previous_backend=None, previous_permissions="FULL")
        assert op.backwards() == "DEFINE BUCKET OVERWRITE b BACKEND 'global://' PERMISSIONS FULL;"

    def test_alter_bucket_forwards_to_the_global_bucket(self) -> None:
        op = AlterBucket("b", backend=None, previous_backend="memory", previous_permissions="FULL")
        assert op.forwards() == "DEFINE BUCKET OVERWRITE b BACKEND 'global://';"
        assert op.backwards() == "DEFINE BUCKET OVERWRITE b BACKEND 'memory' PERMISSIONS FULL;"

    def test_clause_order_with_the_global_bucket(self) -> None:
        op = DefineBucket("b", readonly=True, permissions="NONE", comment="c")
        assert op.forwards() == "DEFINE BUCKET b READONLY BACKEND 'global://' PERMISSIONS NONE COMMENT 'c';"

    def test_an_explicit_backend_is_unchanged(self) -> None:
        assert DefineBucket("b", backend="memory").forwards() == "DEFINE BUCKET b BACKEND 'memory';"


class TestGlobalBucketReadBack:
    """U-B2: ``'global://'`` reads and compares as ``None``."""

    @pytest.mark.parametrize(
        ("backend", "expected"),
        [("global://", None), (None, None), ("memory", "memory"), ("file:/srv", "file:/srv"), ("GLOBAL://", "GLOBAL://")],
    )
    def test_normalize_bucket_backend(self, backend: str | None, expected: str | None) -> None:
        assert normalize_bucket_backend(backend) == expected

    @pytest.mark.parametrize(
        "statement",
        [
            "DEFINE BUCKET b BACKEND 'global://' PERMISSIONS FULL",
            'DEFINE BUCKET b BACKEND "global://"',
            "DEFINE BUCKET OVERWRITE b BACKEND 'global://';",
        ],
    )
    def test_parser_reads_none(self, statement: str) -> None:
        assert parse_define_bucket(statement).backend is None

    def test_parser_keeps_another_backend(self) -> None:
        assert parse_define_bucket("DEFINE BUCKET b BACKEND 'memory'").backend == "memory"

    def test_equality(self) -> None:
        assert BucketState(name="b", backend="global://") == BucketState(name="b")
        assert BucketState(name="b") == BucketState(name="b", backend="global://")
        assert BucketState(name="b", backend="global://") != BucketState(name="b", backend="memory")

    def test_diff_proposes_nothing_for_the_reported_global_bucket(self) -> None:
        """A database read (``'global://'`` as written by hand) against a model state (``None``)."""
        current = SchemaState(buckets={"b": BucketState(name="b", backend="global://")})
        target = SchemaState(buckets={"b": BucketState(name="b")})
        assert current.diff(target) == []

    @pytest.mark.parametrize(
        "state",
        [
            BucketState(name="b"),
            BucketState(name="b", readonly=True, permissions="NONE", comment="it's"),
            BucketState(name="my-b", permissions="$action INSIDE ['get', 'head']"),
        ],
    )
    def test_round_trip(self, state: BucketState) -> None:
        assert parse_define_bucket(DefineBucket.from_bucket_state(state).forwards()) == state
        assert parse_define_bucket(DefineBucket.from_bucket_state(state).forwards()).backend is None
        altered = AlterBucket.from_bucket_states(BucketState(name=state.name, backend="memory"), state)
        assert parse_define_bucket(altered.forwards()) == state


# --------------------------------------------------------------------------- #
# FileInfo.etag (#586)
# --------------------------------------------------------------------------- #

ETAG_UPDATED = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def _file_entry(**extra: Any) -> dict[str, Any]:
    """One ``file::head()`` / ``file::list()`` entry as the CBOR decoder hands it over."""
    return {"file": FileRef("v40_b", "/a.txt"), "size": 2, "updated": ETAG_UPDATED, **extra}


class TestFileInfoEtag:
    """U-B3: the etag SurrealDB 4.x reports, kept as sent and never compared."""

    def test_read_as_sent(self) -> None:
        assert FileInfo.from_result(_file_entry(etag='"5a"')).etag == '"5a"'

    def test_absent_is_none(self) -> None:
        assert FileInfo.from_result(_file_entry()).etag is None

    @pytest.mark.parametrize("etag", [None, 5, b'"5a"', ["5a"], True])
    def test_not_a_str_is_none(self, etag: Any) -> None:
        assert FileInfo.from_result(_file_entry(etag=etag)).etag is None

    def test_defaults_to_none(self) -> None:
        assert FileInfo(file=FileRef("v40_b", "/a.txt"), size=2, updated=ETAG_UPDATED).etag is None

    def test_not_compared(self) -> None:
        with_etag = FileInfo.from_result(_file_entry(etag='"5a"'))
        other_etag = FileInfo.from_result(_file_entry(etag='"6b"'))
        by_hand = FileInfo(file=FileRef("v40_b", "/a.txt"), size=2, updated=ETAG_UPDATED)
        assert with_etag == other_etag == by_hand
        assert hash(with_etag) == hash(other_etag) == hash(by_hand)

    def test_other_fields_still_compared(self) -> None:
        assert FileInfo.from_result(_file_entry(etag='"5a"')) != FileInfo.from_result({**_file_entry(etag='"5a"'), "size": 3})

    def test_last_field_and_frozen_slotted(self) -> None:
        assert [f.name for f in dataclasses.fields(FileInfo)] == ["file", "size", "updated", "etag"]
        info = FileInfo.from_result(_file_entry(etag='"5a"'))
        with pytest.raises(dataclasses.FrozenInstanceError):
            info.etag = '"6b"'  # type: ignore[misc]
        assert not hasattr(info, "__dict__")


# --------------------------------------------------------------------------- #
# Upgrade guide and docs (#589, #585)
# --------------------------------------------------------------------------- #

REPO = GUIDE.parent.parent
OFFICIAL_UPGRADE_GUIDE = "https://surrealdb.com/docs/operate/upgrading/3x-to-4x"

#: The §13 items of the upgrade, each with the phrases the guide must hold for it.
GUIDE_ITEMS: dict[str, tuple[str, ...]] = {
    "1-which-line": ("0.40", "`v3` branch", "0.39.x", "SurrealDB-ORM-lite", "floor"),
    "2-order": (
        "0.38.5",
        "SURREAL_EXPERIMENTAL_UPGRADE_FROM_3X",
        "SurrealKV",
        "SurrealML",
        "DEFINE MODEL",
        "--allow-experimental=files",
        OFFICIAL_UPGRADE_GUIDE,
    ),
    "3-behaviour": (
        "ORDER BY id",
        "order_by()",
        "CreateIndex",
        "one index kind",
        "show_sql()",
        "rollback()",
        "BACKEND 'global://'",
        "SURREAL_GLOBAL_BUCKET",
        "[$]",
        "BM25",
        "grant_bearer_key()",
        "tags.*",
    ),
    "4-compatibility": (
        "ALTER DATABASE COMPATIBILITY 4",
        "INFO FOR DB",
        "SchemaChangeRefusedError",
        "SchemaState.compatibility",
        "define_table()",
        "MIGRATE EXISTING ROWS",
        "array::map",
        "FALLBACK",
        "RawSQL",
        "0.41.0",
        "SCHEMALESS",
        "no such field exists",
        "verification",
        "undeclared",
        "TYPE RELATION",
    ),
    "5-limitations": (
        "RelationManager.first()",
        "RelationQuerySet.first()",
        "INFO FOR TABLE",
        "Define `meta` first",
        "limit()",
        "offset()",
    ),
}


class TestUpgradeGuide:
    """AC 10: the guide exists, is linked from the README, and covers every §13 item."""

    def test_linked_from_the_readme_documentation_table(self) -> None:
        readme = (REPO / "README.md").read_text(encoding="utf-8")
        table = readme.split("\n## Documentation\n", 1)[1].split("\n## ", 1)[0]
        assert "| [Upgrading to SurrealDB 4](docs/upgrading-to-surrealdb-4.md)" in table

    @pytest.mark.parametrize("item", sorted(GUIDE_ITEMS))
    def test_covers_the_item(self, item: str) -> None:
        text = guide_text()
        missing = [phrase for phrase in GUIDE_ITEMS[item] if phrase not in text]
        assert missing == []

    def test_server_upgrade_claims_cite_surrealdb(self) -> None:
        # The three claims an in-memory server cannot check sit next to the link to SurrealDB's guide.
        text = guide_text()
        section = text.split("## Upgrade order", 1)[1].split("\n## ", 1)[0]
        for claim in ("SURREAL_EXPERIMENTAL_UPGRADE_FROM_3X", "SurrealKV", "SurrealML"):
            assert claim in section, claim
        assert OFFICIAL_UPGRADE_GUIDE in section

    def test_every_python_snippet_parses(self) -> None:
        blocks = re.findall(r"^[ ]*```python\n(.*?)^[ ]*```", guide_text(), flags=re.DOTALL | re.MULTILINE)
        assert len(blocks) >= 4
        for block in blocks:
            ast.parse(textwrap.dedent(block))

    def test_every_surql_block_is_one_statement_per_line(self) -> None:
        blocks = surql_blocks()
        assert len(blocks) >= 6
        statements = [statement for block in blocks for statement in parse_block(block)]
        assert any(s.refused for s in statements)
        assert any(s.checks_value for s in statements)

    def test_no_experimental_flag_in_a_server_command(self) -> None:
        for line in guide_text().splitlines():
            if "surreal start" in line or "surreal db start" in line:
                assert "--allow-experimental" not in line, line


class TestUpgradeGuideFormat:
    """``tests/upgrade_guide.py`` reads the annotations the integration test checks."""

    def test_annotations(self) -> None:
        statements = parse_block(
            "-- a comment line\n"
            "\n"
            "DEFINE TABLE t;\n"
            "ALTER FIELD a ON t TYPE int;  -- refused: does not accept NONE\n"
            "RETURN {a: 1}[$];  -- returns: NONE (3.x: { a: 1 })\n"
            "RETURN [1, 2][$];  -- returns: 2\n"
            "INFO FOR DB;  -- prose about the answer\n"
        )
        assert [s.sql for s in statements] == [
            "DEFINE TABLE t;",
            "ALTER FIELD a ON t TYPE int;",
            "RETURN {a: 1}[$];",
            "RETURN [1, 2][$];",
            "INFO FOR DB;",
        ]
        assert [s.refused for s in statements] == [None, "does not accept NONE", None, None, None]
        assert [s.checks_value for s in statements] == [False, False, True, True, False]
        assert (statements[2].returns, statements[3].returns) == (None, 2)

    @pytest.mark.parametrize("line", ["DEFINE TABLE t", "DEFINE TABLE t; DEFINE TABLE u;"])
    def test_one_statement_per_line(self, line: str) -> None:
        with pytest.raises(ValueError, match="one statement per line"):
            parse_block(line + "\n")


def _doc(name: str) -> str:
    return (REPO / "docs" / name).read_text(encoding="utf-8")


class TestDocsState4x:
    """§12: the guides say what SurrealDB 4.x changes for their topic."""

    @pytest.mark.parametrize(
        ("doc", "phrases"),
        [
            (
                "orm.md",
                (
                    "ORDER BY id LIMIT 1",
                    "RelationManager.first()",
                    "on a value that is not an array",
                    "Without `order_by()`, SurrealDB 4.x",
                    "upgrading-to-surrealdb-4.md",
                ),
            ),
            (
                "migrations.md",
                (
                    "SchemaChangeRefusedError",
                    "compatibility level 4",
                    "SchemaState.compatibility",
                    "One index kind per `CreateIndex`",
                    "MIGRATE EXISTING ROWS",
                    "TYPE RELATION",
                    "BACKEND 'global://'",
                    "upgrading-to-surrealdb-4.md",
                ),
            ),
            (
                "sdk.md",
                ("FileInfo.etag", "FilesNotEnabledError", "422 on SurrealDB 4.x", "--allow-experimental=files"),
            ),
        ],
    )
    def test_doc_mentions(self, doc: str, phrases: tuple[str, ...]) -> None:
        text = _doc(doc)
        assert [p for p in phrases if p not in text] == []

    def test_migrations_md_drops_the_3x_element_rule(self) -> None:
        # 3.x: ALTER FIELD on the column did not update tags.*; 4.x re-derives it.
        assert "which `ALTER FIELD`\non the column does not update" not in _doc("migrations.md")

    def test_sdk_md_drops_the_3x_import_status(self) -> None:
        assert "(422 on 3.3, 200 on 3.2)" not in _doc("sdk.md")


class TestDocstrings4x:
    """§3.7: ``FieldPath`` index steps and ``_render_element_types()`` describe SurrealDB 4.x."""

    @pytest.mark.parametrize("method", [FieldPath.last, FieldPath.at])
    def test_index_step_on_a_non_array(self, method: Any) -> None:
        doc = " ".join((inspect.getdoc(method) or "").split())
        assert "On a value that is not an array, SurrealDB 4.x returns NONE." in doc

    def test_render_element_types_describes_4x(self) -> None:
        doc = " ".join((inspect.getdoc(_render_element_types) or "").split())
        for phrase in (
            "SurrealDB 4.x",
            "re-derives",
            "keeps its PERMISSIONS",
            "nothing under a union",
            "removes the element",
        ):
            assert phrase in doc, phrase
        assert "does not: it leaves ``tags.*`` at ``string``" not in (_render_element_types.__doc__ or "")


# --------------------------------------------------------------------------- #
# Notebooks (#590, #660)
# --------------------------------------------------------------------------- #

#: The thematic notebooks that gained a SurrealDB 4.x section (D11), with phrases each must hold.
NOTEBOOKS_4X: dict[str, tuple[str, ...]] = {
    "00_setup.ipynb": ("SurrealDB 4.x", "surrealdb/surrealdb:v4.0.2 start --user root --pass root memory"),
    "02_queries_filters.ipynb": ("QueryLogger", "ORDER BY id LIMIT 1", "order_by()", "relation manager's `first()`"),
    "13_migrations_schema.ipynb": (
        "surrealdb/surrealdb:v4.0.2 start --user root --pass root memory",
        "state.compatibility",
        "except SchemaChangeRefusedError",
        "exc.reason",
        "MIGRATE EXISTING ROWS",
        "FALLBACK",
        "RawSQL(",
        "combines UNIQUE and FULLTEXT",
        "REMOVE TABLE IF EXISTS nb13_book;",
    ),
    "15_surrealdb3_features.ipynb": ('signup_fields=["name"]',),
    "18_file_storage.ipynb": ("SurrealDB 4.x", "BACKEND 'global://'", "info.etag"),
}


def _notebook(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((REPO / "examples" / name).read_text(encoding="utf-8"))
    return data


def _cell_text(cell: dict[str, Any]) -> str:
    source = cell["source"]
    return source if isinstance(source, str) else "".join(source)


class TestNotebooks4x:
    """AC 11: the thematic notebooks carry their 4.x section, committed without outputs; #660 is fixed."""

    @pytest.mark.parametrize("name", sorted(NOTEBOOKS_4X))
    def test_committed_without_outputs(self, name: str) -> None:
        for cell in _notebook(name)["cells"]:
            if cell["cell_type"] == "code":
                assert (cell["outputs"], cell["execution_count"]) == ([], None), (name, cell["id"])

    @pytest.mark.parametrize("name", sorted(NOTEBOOKS_4X))
    def test_code_cells_parse_with_top_level_await(self, name: str) -> None:
        flags = ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
        for cell in _notebook(name)["cells"]:
            if cell["cell_type"] == "code":
                compile(_cell_text(cell), f"<{name} {cell['id']}>", "exec", flags=flags)

    @pytest.mark.parametrize("name", sorted(NOTEBOOKS_4X))
    def test_holds_its_4x_section(self, name: str) -> None:
        text = "".join(_cell_text(cell) for cell in _notebook(name)["cells"])
        assert [p for p in NOTEBOOKS_4X[name] if p not in text] == []

    def test_no_server_command_carries_the_3x_files_flag(self) -> None:
        # A 4.x server does not start with --allow-experimental=files; only prose may name it.
        for name in NOTEBOOKS_4X:
            for cell in _notebook(name)["cells"]:
                for line in _cell_text(cell).splitlines():
                    if "docker " in line or "surreal start" in line:
                        assert "--allow-experimental" not in line, (name, cell["id"], line)

    def test_notebook_15_signup_keywords_are_in_the_signup_set(self) -> None:
        """#660: every keyword ``User.signup()`` gets is the identifier, the password or a declared sign-up field."""
        flags = ast.PyCF_ONLY_AST | ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
        declared: set[str] = set()
        passed: set[str] = set()
        for cell in _notebook("15_surrealdb3_features.ipynb")["cells"]:
            if cell["cell_type"] != "code":
                continue
            for node in ast.walk(compile(_cell_text(cell), "<cell>", "exec", flags=flags)):
                if isinstance(node, ast.keyword) and node.arg == "signup_fields":
                    declared |= set(ast.literal_eval(node.value))
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "signup"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "User"
                ):
                    passed |= {keyword.arg for keyword in node.keywords if keyword.arg is not None}
        assert passed, "notebook 15 calls User.signup()"
        assert passed - {"email", "password"} <= declared
