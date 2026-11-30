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

The live-server half is ``tests/test_v040_integration.py``.
"""

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from src.surreal_orm import BaseSurrealModel, Count, SurrealConfigDict
from src.surreal_orm.connection_manager import SurrealDBConnectionManager
from src.surreal_orm.migrations.constants import MIGRATIONS_TABLE
from src.surreal_orm.migrations.executor import MigrationExecutor
from src.surreal_orm.migrations.generator import MigrationGenerator
from src.surreal_orm.migrations.migration import Migration
from src.surreal_orm.migrations.operations import CreateIndex, CreateTable, DataMigration, Operation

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
