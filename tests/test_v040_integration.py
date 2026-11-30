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

The unit half is ``tests/test_v040_unit.py``.
"""

import shutil
import tempfile
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest

from src import surreal_orm
from src.surreal_orm import BaseSurrealModel, SurrealConfigDict
from src.surreal_orm.migrations.constants import MIGRATIONS_TABLE
from src.surreal_orm.migrations.executor import MigrationExecutor
from src.surreal_orm.migrations.generator import MigrationGenerator
from src.surreal_orm.migrations.operations import CreateIndex, CreateTable
from tests.conftest import SURREALDB_NAMESPACE, SURREALDB_PASS, SURREALDB_URL, SURREALDB_USER

SURREALDB_DATABASE = "test_v040"

IX_TABLE = "v40_ix"
PERSON_TABLE = "v40_person"
TABLES = [IX_TABLE, PERSON_TABLE, MIGRATIONS_TABLE]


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
