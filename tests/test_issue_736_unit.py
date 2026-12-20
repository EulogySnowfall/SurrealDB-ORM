"""
Unit tests for #736: follow-ups from the 0.39.11 reviews (``v3`` line).

1. ``WebSocketConnection.close()`` cleared its live state only after
   ``_cleanup()`` returned, so a ``close()`` cancelled during the cleanup (or a
   cleanup that raised) kept every live subscription, and a later
   ``connect()`` followed by a drop re-created them.
2. ``kill()`` dropped the callback only once the ``kill`` request was answered,
   so a notification arriving while the request was in flight still reached it.
3. A ``.cache()`` read with ``prefetch_related()`` stored the prefetched rows
   but was indexed, and generation-checked, under the main table only: a write
   to the edge or target table neither dropped the entry nor stopped a read in
   flight from storing it.
4. ``refresh_access_token()``: both session-read failures give the same hint,
   and the revocation of the refresh token passed in is not asserted.

The SDK items run against an in-process aiohttp WebSocket server on
``127.0.0.1`` (JSON protocol, no network needed), or a never-connected
connection with ``query()`` / ``rpc()`` replaced, as in
``tests/sdk/test_issue_652_unit.py``.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Callable, Iterator
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest
from aiohttp import web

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

LIVE_TABLE = "i736_live_items"


# --------------------------------------------------------------------------- helpers (SDK)


class _Recorder:
    """An async callback that keeps what it receives."""

    def __init__(self) -> None:
        self.received: list[Any] = []

    async def __call__(self, item: Any) -> None:
        self.received.append(item)


async def _drain_callback_tasks(conn: WebSocketConnection) -> None:
    for _ in range(3):
        if conn._callback_tasks:
            await asyncio.wait(set(conn._callback_tasks), timeout=1.0)


@dataclass
class _WsServer:
    """An in-process SurrealDB stand-in (JSON protocol): ``LIVE SELECT`` gets the next id, the rest ``null``."""

    live_ids: list[str] = field(default_factory=list)
    url: str = ""
    connections: int = 0
    live_selects: int = 0
    sockets: list[web.WebSocketResponse] = field(default_factory=list)

    async def handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(protocols=["json"], max_msg_size=0)
        await ws.prepare(request)
        self.connections += 1
        self.sockets.append(ws)
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            req = json.loads(msg.data)
            result: Any = None
            if req.get("method") == "query" and str(req["params"][0]).startswith("LIVE SELECT"):
                self.live_selects += 1
                result = [{"status": "OK", "time": "1ms", "result": self.live_ids.pop(0)}]
            elif req.get("method") == "query":
                result = [{"status": "OK", "time": "1ms", "result": 1}]
            await ws.send_str(json.dumps({"id": req["id"], "result": result}))
        return ws

    async def notify(self, live_id: str) -> None:
        payload = {"result": {"action": "CREATE", "id": live_id, "result": {"id": f"{LIVE_TABLE}:n"}}}
        await self.sockets[-1].send_str(json.dumps(payload))


@pytest.fixture
async def ws_server() -> AsyncGenerator[_WsServer, None]:
    fake = _WsServer()
    app = web.Application()
    app.router.add_get("/rpc", fake.handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    fake.url = f"ws://127.0.0.1:{port}"
    try:
        yield fake
    finally:
        for ws in fake.sockets:
            await ws.close()
        await runner.cleanup()


async def _wait_for(predicate: Callable[[], bool], what: str, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, what
        await asyncio.sleep(0.01)


def _reconnected(conn: WebSocketConnection) -> bool:
    task = conn._reconnect_task
    return task is not None and task.done() and conn._session_ready.is_set()


def _connection(url: str) -> WebSocketConnection:
    return WebSocketConnection(url, "ns", "db", protocol="json", timeout=5, reconnect_interval=0.01)


def _assert_no_live_state(conn: WebSocketConnection) -> None:
    assert conn._live_subscriptions == {}
    assert conn._live_callbacks == {}
    assert conn._live_id_aliases == {}
    assert len(conn._held_notifications) == 0
    assert conn.live_queries == []


# --------------------------------------------------------------------------- item 1


class TestI736InterruptedCloseDropsLiveState:
    """Item 1 — ``close()`` drops the live state even when its cleanup does not finish."""

    @staticmethod
    async def _interrupted_close(conn: WebSocketConnection, how: str) -> None:
        """Run ``close()`` with the socket close hanging (then cancelled) or raising."""
        ws = conn._ws
        session = conn._session
        assert ws is not None and session is not None
        gate = asyncio.Event()
        entered = asyncio.Event()

        async def hanging_close(*args: Any, **kwargs: Any) -> bool:
            entered.set()
            await gate.wait()
            return True

        async def raising_close(*args: Any, **kwargs: Any) -> bool:
            raise RuntimeError("boom-736")

        with patch.object(type(ws), "close", hanging_close if how == "cancelled" else raising_close):
            if how == "cancelled":
                task = asyncio.create_task(conn.close())
                await asyncio.wait_for(entered.wait(), timeout=5.0)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                with pytest.raises(RuntimeError, match="boom-736"):
                    await conn.close()
        # Release what the interrupted cleanup left open (the test's own housekeeping).
        await ws.close()
        await session.close()
        conn._ws = None
        conn._session = None

    @pytest.mark.parametrize("how", ["cancelled", "raising"])
    async def test_live_state_is_dropped(self, ws_server: _WsServer, how: str) -> None:
        ws_server.live_ids = ["live-1", "live-2", "live-3"]
        conn = _connection(ws_server.url)
        recorder = _Recorder()
        await conn.connect()
        try:
            assert await conn.live(LIVE_TABLE, recorder) == "live-1"
            await conn._resubscribe_all()  # gives it an alias (live-1 -> live-2)
            conn._held_notifications.append(("live-9", {"action": "CREATE", "id": "live-9"}))
            assert conn._live_subscriptions and conn._live_callbacks and conn._live_id_aliases

            await self._interrupted_close(conn, how)

            _assert_no_live_state(conn)
        finally:
            await conn.close()

    @pytest.mark.parametrize("how", ["cancelled", "raising"])
    async def test_a_reconnect_after_connect_recreates_nothing(self, ws_server: _WsServer, how: str) -> None:
        ws_server.live_ids = ["live-1", "live-2"]
        conn = _connection(ws_server.url)
        recorder = _Recorder()
        await conn.connect()
        try:
            assert await conn.live(LIVE_TABLE, recorder) == "live-1"
            await self._interrupted_close(conn, how)

            await conn.connect()
            connections = ws_server.connections
            # Drop the socket from the server side: the read loop starts _reconnect().
            await ws_server.sockets[-1].close()
            await _wait_for(lambda: ws_server.connections == connections + 1, "the connection did not reopen")
            await _wait_for(lambda: _reconnected(conn), "the reconnect did not finish")

            assert ws_server.live_selects == 1  # only the first live()
            _assert_no_live_state(conn)
            await ws_server.notify("live-1")
            await conn.query("RETURN 1")  # the notification above is read before its reply
            await _drain_callback_tasks(conn)
            assert recorder.received == []
        finally:
            await conn.close()


# --------------------------------------------------------------------------- item 2


class TestI736KillStopsTheCallbackBeforeTheRequest:
    """Item 2 — a notification arriving while the ``kill`` request is in flight is not dispatched."""

    @staticmethod
    def _fake_live_select(conn: WebSocketConnection) -> None:
        async def query(sql: str, vars: dict[str, Any] | None = None) -> QueryResponse:
            return QueryResponse.from_rpc_result([{"status": "OK", "result": "live-1", "time": "1ms"}])

        conn.query = query  # type: ignore[method-assign]

    @pytest.mark.parametrize("outcome", ["ok", "error"])
    async def test_in_flight_notification_is_not_dispatched(self, outcome: str) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        self._fake_live_select(conn)
        recorder = _Recorder()
        live_id = await conn.live(LIVE_TABLE, recorder)

        async def rpc(method: str, params: Any = None) -> Any:
            assert method == "kill"
            # The server's notification for the id comes in before the kill reply.
            await conn._process_message({"action": "CREATE", "id": live_id, "result": {"id": f"{LIVE_TABLE}:x"}})
            if outcome == "error":
                raise ConnectionError("socket gone")
            return None

        conn.rpc = rpc  # type: ignore[method-assign]
        if outcome == "error":
            with pytest.raises(ConnectionError):
                await conn.kill(live_id)
        else:
            await conn.kill(live_id)
        await _drain_callback_tasks(conn)

        assert recorder.received == []
        assert conn.live_queries == []
        assert conn._live_subscriptions == {}


# --------------------------------------------------------------------------- item 3

_AUTHORS = "i736_authors"
_EDGE = "i736_wrote"
_POSTS = "i736_posts"


class I736Author(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name=_AUTHORS)
    id: str | None = None
    name: str = ""


class I736Post(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name=_POSTS)
    id: str | None = None
    title: str = ""


@pytest.fixture
def _reset_cache() -> Iterator[None]:
    QueryCache.clear()
    QueryCache._enabled = True
    yield
    QueryCache.clear()


def _ok(records: list[dict[str, Any]]) -> QueryResponse:
    return QueryResponse(results=[QueryResult(status=ResponseStatus.OK, result=records)])


def _is_prefetch(sql: str) -> bool:
    return sql.lstrip().startswith("SELECT in, out.*")


class _Db:
    """A client answering the author read and the ``i736_wrote`` prefetch; either reply can be held."""

    def __init__(self, *, target_id: Any = None, hold: str | None = None, dangling: bool = False) -> None:
        self.title = "before"
        self.target_id = target_id if target_id is not None else RecordId(table=_POSTS, id="p1")
        self.dangling = dangling
        self.hold = hold
        self.sent = asyncio.Event()
        self.release = asyncio.Event()
        self.reads = 0
        self.prefetches = 0
        self.client = AsyncMock()
        self.client.query = AsyncMock(side_effect=self._query)

    async def _query(self, sql: str, *args: Any, **kwargs: Any) -> QueryResponse:
        if _is_prefetch(sql):
            self.prefetches += 1
            out = None if self.dangling else {"id": self.target_id, "title": self.title}
            rows = [{"in": RecordId(table=_AUTHORS, id="a"), "out": out}]
            stage = "prefetch"
        else:
            self.reads += 1
            rows = [{"id": f"{_AUTHORS}:a", "name": "A"}]
            stage = "main"
        if self.hold == stage:
            self.hold = None  # only the first such reply is held
            self.sent.set()
            await self.release.wait()
        return _ok(rows)


async def _titles() -> list[str]:
    qs = I736Author.objects().prefetch_related(Prefetch(_EDGE, to_attr="posts")).cache(ttl=60)
    authors = await qs.exec()
    return [post["out"]["title"] for author in authors for post in author.posts]  # type: ignore[attr-defined]


def _drop_posts() -> None:
    QueryCache.invalidate(I736Post)


def _drop_edge() -> None:
    QueryCache._invalidate_table_for_write(_EDGE)


_I736_DROPS: dict[str, Callable[[], None]] = {"target": _drop_posts, "edge": _drop_edge}


@pytest.mark.usefixtures("_reset_cache")
class TestI736PrefetchedTablesInTheCache:
    """Item 3 — a prefetching cached read follows the edge and target tables too."""

    @pytest.mark.parametrize("drop", list(_I736_DROPS))
    async def test_a_later_write_drops_the_entry(self, drop: str) -> None:
        db = _Db()
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=db.client)):
            assert await _titles() == ["before"]
            assert await _titles() == ["before"]
            assert db.reads == 1  # the second read was served from the cache

            db.title = "after"
            _I736_DROPS[drop]()

            assert await _titles() == ["after"]
            assert db.reads == 2

    @pytest.mark.parametrize("stage", ["main", "prefetch"])
    @pytest.mark.parametrize("drop", list(_I736_DROPS))
    async def test_a_write_in_flight_is_not_stored(self, drop: str, stage: str) -> None:
        db = _Db(hold=stage)
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=db.client)):
            read = asyncio.create_task(_titles())
            await asyncio.wait_for(db.sent.wait(), timeout=5.0)
            if stage == "main":
                # The prefetch is sent after the write: it reads the new rows,
                # but the main reply may predate the write.
                db.title = "after"
                _I736_DROPS[drop]()
                db.release.set()
                assert await read == ["after"]
            else:
                _I736_DROPS[drop]()
                db.release.set()
                assert await read == ["before"]
                db.title = "after"

            assert QueryCache.stats()["entries"] == 0
            assert await _titles() == ["after"]
            assert db.reads == 2

    async def test_a_string_target_id_is_followed_too(self) -> None:
        """Under ``protocol="json"`` the target id is a ``table:id`` string."""
        db = _Db(target_id=f"{_POSTS}:p1")
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=db.client)):
            assert await _titles() == ["before"]
            db.title = "after"
            _drop_posts()
            assert await _titles() == ["after"]
            assert db.reads == 2

    async def test_a_write_to_another_table_keeps_the_entry(self) -> None:
        db = _Db()
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=db.client)):
            assert await _titles() == ["before"]
            QueryCache._invalidate_table("i736_unrelated")
            assert await _titles() == ["before"]
            assert db.reads == 1

    @pytest.mark.parametrize(
        "how",
        ["dangling_edge", "unreadable_string_id"],
    )
    async def test_an_untold_target_table_is_never_cached(self, how: str) -> None:
        """A prefetched record whose table cannot be told leaves the read uncached (#746 on main)."""
        db = _Db(dangling=True) if how == "dangling_edge" else _Db(target_id="not a record reference")
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=db.client)):
            qs = I736Author.objects().prefetch_related(Prefetch(_EDGE, to_attr="posts")).cache(ttl=60)
            authors = await qs.exec()
            # The rows are still attached as before: only the cache decision changes.
            assert len(authors[0].posts) == 1  # type: ignore[attr-defined]
            assert QueryCache.stats()["entries"] == 0

            await qs.exec()
            assert db.reads == 2

            # The reviewer's scenario: the target is created, then its table
            # dropped; the next read must query the database.
            QueryCache.invalidate(I736Post)
            await qs.exec()
            assert db.reads == 3

    def test_set_indexes_the_entry_under_every_generation_table(self) -> None:
        captured = QueryCache._capture_generations(_AUTHORS, _POSTS)
        QueryCache.set("k", ["v"], _AUTHORS, generations=captured)
        QueryCache.set("k2", ["v"], _AUTHORS, generations=QueryCache._capture_generations(_AUTHORS))
        assert QueryCache._invalidate_table(_POSTS) == 1
        assert QueryCache.get("k") is None
        assert QueryCache.get("k2") == ["v"]
        # The entry is gone from every bucket, not only from the dropped one.
        assert all("k" not in keys for keys in QueryCache._table_keys.values())


# --------------------------------------------------------------------------- item 4


class I736RefreshUser(AuthenticatedUserMixin, BaseSurrealModel):
    model_config = SurrealConfigDict(table_type=TableType.USER, table_name="i736_refresh_users", identifier_field="email")
    id: str | None = None
    email: str
    password: Encrypted


_HINT = "The refresh token passed in may already be revoked; sign in again."


class TestI736RefreshSessionReadMessages:
    """Item 4 — both session-read failures after a successful refresh give the same hint."""

    @staticmethod
    async def _refresh(query: AsyncMock) -> str:
        ephemeral = AsyncMock()
        ephemeral.signin = AsyncMock(
            return_value=MagicMock(success=True, token="jwt_736", refresh_token="refresh_736", raw={}),
        )
        ephemeral.close = AsyncMock()
        ephemeral.query = query
        config = MagicMock(namespace="ns", database="db")
        with (
            patch.object(I736RefreshUser, "_create_auth_client", new=AsyncMock(return_value=ephemeral)),
            patch(
                "src.surreal_orm.connection_manager.SurrealDBConnectionManager",
                new=MagicMock(get_config=MagicMock(return_value=config), get_client=AsyncMock()),
            ),
            pytest.raises(SurrealDbError) as excinfo,
        ):
            await I736RefreshUser.refresh_access_token("surreal-refresh-old")
        ephemeral.close.assert_awaited_once()
        return str(excinfo.value)

    async def test_read_error(self) -> None:
        from surreal_sdk.exceptions import QueryError

        message = await self._refresh(AsyncMock(side_effect=QueryError(message="denied")))
        assert message == f"Token refresh succeeded but the session record could not be read: denied. {_HINT}"

    async def test_empty_auth(self) -> None:
        empty = QueryResponse(results=[QueryResult(status=ResponseStatus.OK, result=None)])
        message = await self._refresh(AsyncMock(return_value=empty))
        assert message == (f"Token refresh succeeded but the session record could not be read ($auth is empty). {_HINT}")
