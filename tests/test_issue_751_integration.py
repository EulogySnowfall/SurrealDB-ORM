"""
Integration tests for #751 against the pinned SurrealDB server.

Two ``.cache()`` reads whose ``Prefetch`` querysets filter the edge on
different values each get their own related records; before the fix the
second was served the first one's entry.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any
from unittest.mock import patch

import pytest

from src import surreal_orm
from src.surreal_orm.cache import QueryCache
from src.surreal_orm.model_base import BaseSurrealModel, SurrealConfigDict
from src.surreal_orm.prefetch import Prefetch
from tests.conftest import SURREALDB_NAMESPACE, SURREALDB_PASS, SURREALDB_URL, SURREALDB_USER

SURREALDB_DATABASE = "test_issue_751"


@pytest.fixture(scope="module", autouse=True)
async def _connection() -> AsyncGenerator[None, None]:
    surreal_orm.SurrealDBConnectionManager.set_connection(
        SURREALDB_URL,
        SURREALDB_USER,
        SURREALDB_PASS,
        SURREALDB_NAMESPACE,
        SURREALDB_DATABASE,
    )
    client = await surreal_orm.SurrealDBConnectionManager.get_client()
    await client.query(
        f"DEFINE NAMESPACE IF NOT EXISTS {SURREALDB_NAMESPACE}; DEFINE DATABASE IF NOT EXISTS {SURREALDB_DATABASE};"
    )
    yield
    await surreal_orm.SurrealDBConnectionManager.unset_connection()


class I751IntAuthor(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="i751_int_authors")
    id: str | None = None
    name: str = ""


class I751IntWrote(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="i751_int_wrote")
    id: str | None = None
    kind: str = ""


@pytest.mark.integration
class TestI751CachedPrefetchQuerysets:
    @pytest.fixture(autouse=True)
    async def _data(self) -> AsyncGenerator[None, None]:
        QueryCache.clear()
        client = await surreal_orm.SurrealDBConnectionManager.reconnect()
        assert client is not None
        await client.query(
            "REMOVE TABLE IF EXISTS i751_int_authors; REMOVE TABLE IF EXISTS i751_int_books;"
            "REMOVE TABLE IF EXISTS i751_int_wrote;"
        )
        await client.query(
            "CREATE i751_int_authors:ann SET name = 'Ann';"
            "CREATE i751_int_books:b1 SET title = 'Novel';"
            "CREATE i751_int_books:b2 SET title = 'Essay';"
            "RELATE i751_int_authors:ann->i751_int_wrote->i751_int_books:b1 SET kind = 'novel';"
            "RELATE i751_int_authors:ann->i751_int_wrote->i751_int_books:b2 SET kind = 'essay';"
        )
        yield
        QueryCache.clear()

    @staticmethod
    async def _titles(**filters: Any) -> list[str]:
        prefetch = Prefetch("i751_int_wrote", queryset=I751IntWrote.objects().filter(**filters), to_attr="books")
        authors = await I751IntAuthor.objects().prefetch_related(prefetch).cache(ttl=60).exec()
        return sorted(node["out"]["title"] for author in authors for node in author.books)

    async def test_each_prefetch_filter_gets_its_own_records(self) -> None:
        assert await self._titles(kind="novel") == ["Novel"]
        assert await self._titles(kind="essay") == ["Essay"]
        assert await self._titles() == ["Essay", "Novel"]

    async def test_repeating_a_read_is_a_cache_hit(self) -> None:
        assert await self._titles(kind="novel") == ["Novel"]
        assert await self._titles(kind="essay") == ["Essay"]

        client = await surreal_orm.SurrealDBConnectionManager.get_client()
        with patch.object(type(client), "query", side_effect=AssertionError("query sent on a cache hit")):
            assert await self._titles(kind="novel") == ["Novel"]
            assert await self._titles(kind="essay") == ["Essay"]

    async def test_a_declared_variable_value_gets_its_own_records(self) -> None:
        async def titles(kind: str) -> list[str]:
            inner = I751IntWrote.objects().filter(kind="$k").variables(k=kind)
            prefetch = Prefetch("i751_int_wrote", queryset=inner, to_attr="books")
            authors = await I751IntAuthor.objects().prefetch_related(prefetch).cache(ttl=60).exec()
            return [node["out"]["title"] for author in authors for node in author.books]

        assert await titles("novel") == ["Novel"]
        assert await titles("essay") == ["Essay"]
