"""
Integration tests for #756 against the pinned SurrealDB server.

Two ``.cache()`` reads whose filter values ``str()`` writes the same way (a
``"table:id"`` string and a ``RecordId``, a ``Decimal`` and a string) each get
the rows the server returns for them; before the fix the second was served
the first one's entry.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from decimal import Decimal
from typing import Any

import pytest

from src import surreal_orm
from src.surreal_orm.cache import QueryCache
from src.surreal_orm.model_base import BaseSurrealModel, SurrealConfigDict
from surreal_sdk.protocol.cbor import RecordId
from tests.conftest import SURREALDB_NAMESPACE, SURREALDB_PASS, SURREALDB_URL, SURREALDB_USER

SURREALDB_DATABASE = "test_issue_756"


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


class I756IntItem(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="i756_int_items")
    id: str | None = None
    note: Any = None


@pytest.mark.integration
class TestI756CachedValuesThatPrintAlike:
    @pytest.fixture(autouse=True)
    async def _data(self) -> AsyncGenerator[None, None]:
        QueryCache.clear()
        client = await surreal_orm.SurrealDBConnectionManager.reconnect()
        assert client is not None
        await client.query("REMOVE TABLE IF EXISTS i756_int_items;")
        await client.query(
            "CREATE i756_int_items:as_text SET note = 'i756_x:1';"
            "CREATE i756_int_items:as_record SET note = i756_x:1;"
            "CREATE i756_int_items:as_decimal SET note = 1dec;"
            "CREATE i756_int_items:as_digit SET note = '1';"
        )
        yield
        QueryCache.clear()

    @staticmethod
    async def _ids(value: Any) -> list[str]:
        items = await I756IntItem.objects().filter(note=value).cache(ttl=60).exec()
        return sorted(str(item.id) for item in items)

    async def test_a_string_and_a_record_id_each_get_their_rows(self) -> None:
        assert await self._ids("i756_x:1") == ["as_text"]
        assert await self._ids(RecordId("i756_x", 1)) == ["as_record"]
        # Both entries are served from the cache on a second read.
        assert await self._ids("i756_x:1") == ["as_text"]
        assert await self._ids(RecordId("i756_x", 1)) == ["as_record"]

    async def test_a_decimal_and_a_string_each_get_their_rows(self) -> None:
        assert await self._ids(Decimal("1")) == ["as_decimal"]
        assert await self._ids("1") == ["as_digit"]
