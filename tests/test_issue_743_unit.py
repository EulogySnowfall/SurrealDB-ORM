"""
Unit tests for #743: follow-ups from the 0.39.11 reviews, on ``main``.

1. ``WebSocketConnection.close()`` drops the live state (subscriptions,
   callbacks, id aliases, held notifications) even when it is cancelled
   during ``_cleanup()`` or ``_cleanup()`` raises.
2. ``kill()`` removes the callback before its ``kill`` request, so a
   notification that arrives while the request is in flight is not delivered.
3. A ``.cache()`` read with ``prefetch_related()`` is indexed under each table
   it read (the edge table and the tables of the prefetched records) and
   refused when one of them is dropped while the read is in flight.
4. ``refresh_access_token()``: both session-read failures after a successful
   refresh give the same "sign in again" hint.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.surreal_orm.auth.mixins import AuthenticatedUserMixin
from src.surreal_orm.cache import QueryCache
from src.surreal_orm.connection_manager import SurrealDBConnectionManager
from src.surreal_orm.fields import Encrypted
from src.surreal_orm.model_base import BaseSurrealModel, SurrealConfigDict, SurrealDbError
from src.surreal_orm.prefetch import Prefetch
from src.surreal_orm.types import TableType
from surreal_sdk.connection.websocket import WebSocketConnection
from surreal_sdk.protocol.cbor import RecordId
from surreal_sdk.types import QueryResponse, QueryResult, ResponseStatus

# ── Items 1 and 2: live state on close() and kill() ─────────────────────────

_LIVE_TABLE = "i743_items"


class _Recorder:
    """An async callback that keeps what it receives."""

    def __init__(self) -> None:
        self.received: list[Any] = []

    async def __call__(self, item: Any) -> None:
        self.received.append(item)


def _live_reply(live_id: str) -> QueryResponse:
    return QueryResponse.from_rpc_result([{"status": "OK", "result": live_id, "time": "1ms"}])


async def _drain_callback_tasks(conn: WebSocketConnection) -> None:
    for _ in range(3):
        if conn._callback_tasks:
            await asyncio.wait(set(conn._callback_tasks), timeout=1.0)


async def _connection_with_live_state() -> WebSocketConnection:
    """A connection holding one live query of each kind of state ``close()`` drops."""
    conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
    conn.query = AsyncMock(return_value=_live_reply("live-1"))  # type: ignore[method-assign]
    await conn.live(_LIVE_TABLE, _Recorder())
    conn._live_id_aliases["live-0"] = "live-1"
    conn._held_notifications.append(("live-9", {"action": "CREATE", "id": "live-9"}))
    assert conn._live_subscriptions and conn._live_callbacks
    return conn


def _assert_live_state_dropped(conn: WebSocketConnection) -> None:
    assert conn._live_subscriptions == {}
    assert conn._live_callbacks == {}
    assert conn._live_id_aliases == {}
    assert list(conn._held_notifications) == []


class TestI743CloseDropsLiveStateOnEveryExit:
    """Item 1 — the live state goes even when ``_cleanup()`` does not return."""

    async def test_a_close_cancelled_during_cleanup_drops_the_live_state(self) -> None:
        conn = await _connection_with_live_state()
        closing = asyncio.Event()

        async def slow_ws_close() -> None:
            closing.set()
            await asyncio.Event().wait()  # never returns: the socket close hangs

        conn._ws = MagicMock(close=AsyncMock(side_effect=slow_ws_close))
        task = asyncio.create_task(conn.close())
        await closing.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        _assert_live_state_dropped(conn)

    async def test_a_close_whose_cleanup_raises_drops_the_live_state(self) -> None:
        conn = await _connection_with_live_state()
        conn._ws = MagicMock(close=AsyncMock(side_effect=RuntimeError("socket close failed")))

        with pytest.raises(RuntimeError, match="socket close failed"):
            await conn.close()

        _assert_live_state_dropped(conn)

    async def test_a_reconnect_after_a_cancelled_close_recreates_nothing(self) -> None:
        conn = await _connection_with_live_state()
        conn._ws = MagicMock(close=AsyncMock(side_effect=asyncio.CancelledError))

        with pytest.raises(asyncio.CancelledError):
            await conn.close()

        # A later connect() and drop: the reconnect finds a ready session.
        conn._closing = False
        conn._session_ready.set()
        conn.query = AsyncMock(return_value=_live_reply("live-2"))  # type: ignore[method-assign]
        await conn._resubscribe_all()
        conn.query.assert_not_awaited()


class TestI743KillStopsDeliveryBeforeTheRequest:
    """Item 2 — a notification arriving while ``kill`` is in flight reaches nobody."""

    async def test_a_notification_during_the_kill_request_is_not_delivered(self) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        conn.query = AsyncMock(return_value=_live_reply("live-1"))  # type: ignore[method-assign]
        recorder = _Recorder()
        live_id = await conn.live(_LIVE_TABLE, recorder)
        killed: list[str] = []

        async def rpc(method: str, params: Any = None) -> Any:
            assert method == "kill", method
            # The server sends one more notification before it answers the kill.
            await conn._process_message({"action": "CREATE", "id": live_id, "result": {"id": f"{_LIVE_TABLE}:x"}})
            killed.append(params[0])
            return None

        conn.rpc = rpc  # type: ignore[method-assign]
        await conn.kill(live_id)
        await _drain_callback_tasks(conn)

        assert killed == ["live-1"]
        assert recorder.received == []
        assert conn.live_queries == []
        assert conn._live_subscriptions == {}

    async def test_the_callback_is_gone_while_the_request_is_in_flight(self) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        conn.query = AsyncMock(return_value=_live_reply("live-1"))  # type: ignore[method-assign]
        live_id = await conn.live(_LIVE_TABLE, _Recorder())
        seen: list[list[str]] = []

        async def rpc(method: str, params: Any = None) -> Any:
            seen.append(conn.live_queries)
            return None

        conn.rpc = rpc  # type: ignore[method-assign]
        await conn.kill(live_id)

        assert seen == [[]]

    async def test_a_kill_by_the_first_id_after_a_reconnect_stops_the_current_callback(self) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        conn.query = AsyncMock(side_effect=[_live_reply("live-1"), _live_reply("live-2")])  # type: ignore[method-assign]
        recorder = _Recorder()
        first = await conn.live(_LIVE_TABLE, recorder)
        await conn._resubscribe_all()
        assert conn.live_queries == ["live-2"]

        async def rpc(method: str, params: Any = None) -> Any:
            await conn._process_message({"action": "CREATE", "id": "live-2", "result": {"id": f"{_LIVE_TABLE}:x"}})
            return None

        conn.rpc = rpc  # type: ignore[method-assign]
        await conn.kill(first)
        await _drain_callback_tasks(conn)

        assert recorder.received == []
        assert conn.live_queries == []


# ── Item 3: prefetched rows in a cached read ────────────────────────────────

_AUTHORS = "i743_authors"
_EDGE = "i743_wrote"
_BOOKS = "i743_books"
_OTHER_EDGE = "i743_liked"
_FILMS = "i743_films"


class I743Author(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name=_AUTHORS)
    id: str | None = None
    name: str = ""


class I743Book(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name=_BOOKS)
    id: str | None = None
    title: str = ""


@pytest.fixture(autouse=True)
def _reset_cache() -> Iterator[None]:
    QueryCache.clear()
    QueryCache._enabled = True
    yield
    QueryCache.clear()


def _ok(records: list[Any]) -> QueryResponse:
    return QueryResponse(results=[QueryResult(status=ResponseStatus.OK, result=records)])


class _Server:
    """Answers the main ``SELECT`` and the prefetch queries; a reply can be held."""

    def __init__(self, edges: dict[str, list[dict[str, Any]]]) -> None:
        self.authors = [{"id": RecordId(_AUTHORS, "a1"), "name": "Ann"}]
        self.edges = edges
        self.sent: dict[str, asyncio.Event] = {}
        self.release: dict[str, asyncio.Event] = {}
        self.selects = 0
        self.client = AsyncMock()
        self.client.query = AsyncMock(side_effect=self._query)

    def hold(self, table: str) -> tuple[asyncio.Event, asyncio.Event]:
        """Hold the next reply of the query reading *table* until released."""
        self.sent[table] = asyncio.Event()
        self.release[table] = asyncio.Event()
        return self.sent[table], self.release[table]

    async def _query(self, sql: str, *args: Any, **kwargs: Any) -> QueryResponse:
        if not sql.lstrip().upper().startswith("SELECT"):
            return _ok([])
        self.selects += 1
        table = next((name for name in self.edges if f"FROM {name} " in sql), _AUTHORS)
        rows = [dict(row) for row in (self.authors if table == _AUTHORS else self.edges[table])]
        if table in self.sent:
            sent, release = self.sent.pop(table), self.release.pop(table)
            sent.set()
            await release.wait()
        return _ok(rows)


def _book_edge(book_id: Any = None, title: str = "Dune") -> dict[str, Any]:
    target = RecordId(_BOOKS, "b1") if book_id is None else book_id
    return {"in": RecordId(_AUTHORS, "a1"), "out": {"id": target, "title": title}}


async def _titles(*relations: str | Prefetch) -> list[str]:
    rows = await I743Author.objects().prefetch_related(*(relations or (_EDGE,))).cache(ttl=60).exec()
    return [node["out"]["title"] for row in rows for node in getattr(row, _EDGE)]


class TestI743PrefetchedTablesIndexTheEntry:
    """Item 3 — a drop of a prefetched table removes the cached read."""

    @pytest.mark.parametrize("table", [_EDGE, _BOOKS])
    async def test_a_drop_of_a_prefetched_table_removes_the_entry(self, table: str) -> None:
        server = _Server({_EDGE: [_book_edge()]})
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            assert await _titles() == ["Dune"]
            assert QueryCache.stats()["entries"] == 1

            server.edges[_EDGE] = [_book_edge(title="Dune Messiah")]
            QueryCache._invalidate_table(table)

            assert QueryCache.stats()["entries"] == 0
            assert await _titles() == ["Dune Messiah"]

    async def test_a_save_of_a_prefetched_record_removes_the_entry(self) -> None:
        server = _Server({_EDGE: [_book_edge()]})
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            await _titles()
            assert QueryCache.stats()["entries"] == 1

            QueryCache._invalidate_for_write(I743Book, None)

            assert QueryCache.stats()["entries"] == 0

    async def test_a_drop_of_another_table_keeps_the_entry(self) -> None:
        server = _Server({_EDGE: [_book_edge()]})
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            await _titles()
            QueryCache._invalidate_table("i743_unrelated")
            assert QueryCache.stats()["entries"] == 1
            assert await _titles() == ["Dune"]
        assert server.selects == 2  # main + prefetch, once

    async def test_a_string_record_id_indexes_its_table(self) -> None:
        """Under ``protocol="json"`` the prefetched id is a ``table:id`` string."""
        server = _Server({_EDGE: [_book_edge(book_id=f"{_BOOKS}:b1")]})
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            await _titles()
            QueryCache._invalidate_table(_BOOKS)
            assert QueryCache.stats()["entries"] == 0

    @pytest.mark.parametrize("book_id", ["no-table", 42], ids=["no-colon", "not-a-reference"])
    async def test_an_unreadable_record_id_is_not_cached(self, book_id: Any) -> None:
        """A prefetched record whose table cannot be told is never cached (fail safe)."""
        server = _Server({_EDGE: [_book_edge(book_id=book_id)]})
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            assert await _titles() == ["Dune"]
            assert QueryCache.stats()["entries"] == 0

    async def test_a_dangling_edge_is_not_cached(self) -> None:
        """An edge whose target is gone reads ``out`` as ``NONE``: its table is unknown."""
        server = _Server({_EDGE: [{"in": RecordId(_AUTHORS, "a1"), "out": None}]})
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            await I743Author.objects().prefetch_related(_EDGE).cache(ttl=60).exec()
            assert QueryCache.stats()["entries"] == 0

    async def test_a_record_id_with_an_array_key_indexes_its_table(self) -> None:
        server = _Server({_EDGE: [_book_edge(book_id=f"{_BOOKS}:['a', 1]")]})
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            await _titles()
            assert QueryCache.stats()["entries"] == 1
            QueryCache._invalidate_table(_BOOKS)
            assert QueryCache.stats()["entries"] == 0

    async def test_no_prefetched_record_keeps_the_entry_on_main_and_edge(self) -> None:
        server = _Server({_EDGE: []})
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            await I743Author.objects().prefetch_related(_EDGE).cache(ttl=60).exec()
            assert QueryCache.stats()["entries"] == 1
            QueryCache._invalidate_table(_EDGE)
            assert QueryCache.stats()["entries"] == 0

    async def test_every_prefetch_is_indexed(self) -> None:
        film = {"in": RecordId(_AUTHORS, "a1"), "out": {"id": RecordId(_FILMS, "f1"), "title": "Alien"}}
        server = _Server({_EDGE: [_book_edge()], _OTHER_EDGE: [film]})
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            await I743Author.objects().prefetch_related(_EDGE, Prefetch(_OTHER_EDGE, to_attr="liked")).cache(ttl=60).exec()
            assert QueryCache.stats()["entries"] == 1
            QueryCache._invalidate_table(_FILMS)
            assert QueryCache.stats()["entries"] == 0

    async def test_the_entry_is_gone_from_every_bucket_once_dropped(self) -> None:
        server = _Server({_EDGE: [_book_edge()]})
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            await _titles()
            QueryCache._invalidate_table(_EDGE)
        assert QueryCache._table_keys == {}
        assert QueryCache.stats()["tables"] == 0


class TestI743PrefetchedTablesInFlight:
    """Item 3 — a drop of a prefetched table while the read is in flight refuses ``set()``."""

    @pytest.mark.parametrize(
        ("held", "dropped"),
        [
            (_AUTHORS, _EDGE),  # edge dropped while the main query is in flight
            (_AUTHORS, _BOOKS),  # target dropped while the main query is in flight
            (_EDGE, _BOOKS),  # target dropped while the prefetch query is in flight
            (_EDGE, _EDGE),
        ],
    )
    async def test_a_drop_during_the_read_is_not_stored(self, held: str, dropped: str) -> None:
        server = _Server({_EDGE: [_book_edge()]})
        sent, release = server.hold(held)
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            read = asyncio.create_task(_titles())
            await sent.wait()
            QueryCache._invalidate_table(dropped)
            release.set()

            assert await read == ["Dune"]
            assert QueryCache.stats()["entries"] == 0

    async def test_a_drop_of_another_table_during_the_read_is_stored(self) -> None:
        server = _Server({_EDGE: [_book_edge()]})
        sent, release = server.hold(_EDGE)
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=server.client)):
            read = asyncio.create_task(_titles())
            await sent.wait()
            QueryCache._invalidate_table("i743_unrelated")
            release.set()
            await read
        assert QueryCache.stats()["entries"] == 1


class TestI743SetIndexesGenerationTables:
    """Item 3 — ``set()`` indexes the entry under every table of ``generations``."""

    def test_the_entry_is_indexed_under_each_captured_table(self) -> None:
        captured = QueryCache._capture_generations(_AUTHORS, _EDGE)
        QueryCache.set("k", ["v"], _AUTHORS, generations=captured)
        QueryCache._invalidate_table(_EDGE)
        assert QueryCache.get("k") is None
        assert QueryCache._table_keys == {}

    def test_without_generations_only_the_table_indexes_it(self) -> None:
        QueryCache.set("k", ["v"], _AUTHORS)
        QueryCache._invalidate_table(_EDGE)
        assert QueryCache.get("k") == ["v"]


# ── Item 4: refresh_access_token() messages ─────────────────────────────────


class I743RefreshUser(AuthenticatedUserMixin, BaseSurrealModel):
    model_config = SurrealConfigDict(table_type=TableType.USER, table_name="i743_refresh_users", identifier_field="email")
    id: str | None = None
    email: str
    password: Encrypted


async def _refresh_error(ephemeral_query: AsyncMock) -> str:
    ephemeral = AsyncMock()
    ephemeral.signin = AsyncMock(
        return_value=MagicMock(success=True, token="jwt_743", refresh_token="refresh_743", raw={}),
    )
    ephemeral.close = AsyncMock()
    ephemeral.query = ephemeral_query
    config = MagicMock(namespace="ns", database="db")
    with (
        patch.object(I743RefreshUser, "_create_auth_client", new=AsyncMock(return_value=ephemeral)),
        patch(
            "src.surreal_orm.connection_manager.SurrealDBConnectionManager",
            new=MagicMock(get_config=MagicMock(return_value=config), get_client=AsyncMock()),
        ),
        pytest.raises(SurrealDbError) as excinfo,
    ):
        await I743RefreshUser.refresh_access_token("surreal-refresh-old")
    ephemeral.close.assert_awaited_once()
    return str(excinfo.value)


_HINT = "The refresh token passed in is revoked; sign in again."


class TestI743RefreshSessionReadMessages:
    """Item 4 — one hint for both session-read failures after a successful refresh."""

    async def test_a_failed_auth_read_gives_the_hint(self) -> None:
        from surreal_sdk.exceptions import QueryError

        message = await _refresh_error(AsyncMock(side_effect=QueryError(message="denied")))

        assert message.startswith("Token refresh succeeded but the session record could not be read: denied")
        assert message.endswith(_HINT)

    async def test_an_empty_auth_gives_the_same_hint(self) -> None:
        empty = QueryResponse(results=[QueryResult(status=ResponseStatus.OK, result=None)])
        message = await _refresh_error(AsyncMock(return_value=empty))

        assert message.startswith("Token refresh succeeded but the session record could not be read ($auth is empty).")
        assert message.endswith(_HINT)
