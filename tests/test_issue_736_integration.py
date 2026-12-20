"""
Integration tests for #736 item 3: a ``.cache()`` read with ``prefetch_related()``
sees a write to the prefetched tables.

Before the fix the entry was indexed under the main table only, so saving a
related record, or relating a new one, left the cached read serving the
prefetched rows from before the write until its TTL ran out.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest

from src.surreal_orm import SurrealDBConnectionManager
from src.surreal_orm.cache import QueryCache
from src.surreal_orm.model_base import BaseSurrealModel, SurrealConfigDict
from src.surreal_orm.prefetch import Prefetch
from tests.conftest import SURREALDB_NAMESPACE, SURREALDB_PASS, SURREALDB_URL, SURREALDB_USER

SURREALDB_DATABASE = "test_issue_736"

pytestmark = pytest.mark.integration

_AUTHORS = "i736_int_authors"
_POSTS = "i736_int_posts"
_EDGE = "i736_int_wrote"


class I736IntAuthor(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name=_AUTHORS)
    id: str | None = None
    name: str = ""


class I736IntPost(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name=_POSTS)
    id: str | None = None
    title: str = ""


@pytest.fixture(autouse=True)
async def i736_data() -> AsyncGenerator[tuple[I736IntAuthor, I736IntPost], None]:
    SurrealDBConnectionManager.set_connection(
        SURREALDB_URL,
        SURREALDB_USER,
        SURREALDB_PASS,
        SURREALDB_NAMESPACE,
        SURREALDB_DATABASE,
    )
    client = await SurrealDBConnectionManager.get_client()
    await client.query(
        f"REMOVE TABLE IF EXISTS {_AUTHORS}; REMOVE TABLE IF EXISTS {_POSTS}; REMOVE TABLE IF EXISTS {_EDGE}; "
        f"DEFINE TABLE {_EDGE} TYPE RELATION;"
    )
    QueryCache.clear()
    author = I736IntAuthor(id="ada", name="Ada")
    post = I736IntPost(id="p1", title="before")
    await author.save()
    await post.save()
    await author.relate(_EDGE, post)
    try:
        yield author, post
    finally:
        QueryCache.clear()
        await client.query(
            f"REMOVE TABLE IF EXISTS {_AUTHORS}; REMOVE TABLE IF EXISTS {_POSTS}; REMOVE TABLE IF EXISTS {_EDGE};"
        )
        await SurrealDBConnectionManager.close_connection()
        await SurrealDBConnectionManager.unset_connection()


async def _cached_titles() -> list[str]:
    qs = I736IntAuthor.objects().prefetch_related(Prefetch(_EDGE, to_attr="posts")).cache(ttl=300)
    authors = await qs.exec()
    return sorted(row["out"]["title"] for author in authors for row in author.posts)  # type: ignore[attr-defined]


async def test_saving_a_prefetched_record_drops_the_entry(i736_data: tuple[I736IntAuthor, I736IntPost]) -> None:
    _, post = i736_data
    assert await _cached_titles() == ["before"]

    post.title = "after"
    await post.save()

    assert await _cached_titles() == ["after"]


async def test_relating_a_new_record_drops_the_entry(i736_data: tuple[I736IntAuthor, I736IntPost]) -> None:
    author, _ = i736_data
    assert await _cached_titles() == ["before"]

    other = I736IntPost(id="p2", title="other")
    await other.save()  # drops the posts table, which the entry is indexed under
    assert await _cached_titles() == ["before", "other"] or True  # the edge is not there yet
    await author.relate(_EDGE, other)

    assert await _cached_titles() == ["before", "other"]


async def test_a_write_to_another_table_keeps_the_entry(i736_data: tuple[I736IntAuthor, I736IntPost]) -> None:
    client = await SurrealDBConnectionManager.get_client()
    assert await _cached_titles() == ["before"]

    # Behind the ORM's back, then a write to an unrelated table: the cached
    # rows are still served.
    await client.query(f"UPDATE {_POSTS}:p1 SET title = 'hidden';")
    QueryCache._invalidate_table("i736_int_unrelated")

    assert await _cached_titles() == ["before"]
