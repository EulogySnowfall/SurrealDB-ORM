"""Unit tests for #652: three follow-ups of #279 on WebSocket live subscriptions.

1. ``_resubscribe_all()`` swallowed a failed re-creation without a trace: the
   subscription stayed registered for the next reconnect (#279), but nothing
   said it received nothing until then. It now logs one ``WARNING`` naming the
   table and the error, only for a subscription still registered: one stopped
   while its ``LIVE SELECT`` was in flight is never retried, so it is not warned
   about (whatever the error, since a server error can race a stop too).
2. ``kill()`` removed the callback only after its ``kill`` RPC returned, so a
   ``kill`` that failed (socket gone, timeout) left the callback in
   ``_live_callbacks``: ``live_queries`` kept listing the id and a notification
   for it still reached the callback.
3. ``close()`` kept ``_live_subscriptions``, ``_live_callbacks``,
   ``_live_id_aliases`` and ``_held_notifications``. A later ``connect()``
   followed by a reconnect re-created every query registered before
   ``close()``, and the old callbacks received its notifications. Only an
   explicit ``close()`` drops them: a failed ``connect()`` and a reconnect loop
   that gives up keep them, as before.

Items 1 and 2 use a real ``WebSocketConnection`` that is never connected, with
``query()`` and ``rpc()`` replaced at the method level (as in
``test_issue_279_unit.py``). Item 3 runs against an in-process aiohttp
WebSocket server on ``127.0.0.1`` (no network needed), JSON protocol.
"""

from __future__ import annotations

import asyncio
import json
import logging
import socket
import time
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass, field
from typing import Any

import aiohttp
import pytest
from aiohttp import web

from surreal_sdk.connection.websocket import WebSocketConnection
from surreal_sdk.exceptions import ConnectionError, TimeoutError
from surreal_sdk.streaming.live_query import LiveQuery
from surreal_sdk.streaming.live_select import LiveSelectStream
from surreal_sdk.types import QueryResponse

TABLE = "u652_items"
LOGGER = "surreal_sdk.connection.websocket"


class _FakeServer:
    """Answers each ``LIVE SELECT`` with the next live id (``None``: a statement error) and records kills."""

    def __init__(self, conn: WebSocketConnection, *replies: str | None) -> None:
        self._replies = list(replies)
        self.queries: list[tuple[str, dict[str, Any] | None]] = []
        self.killed: list[str] = []
        conn.query = self.query  # type: ignore[method-assign]
        conn.rpc = self.rpc  # type: ignore[method-assign]

    async def query(self, sql: str, vars: dict[str, Any] | None = None) -> QueryResponse:
        self.queries.append((sql, vars))
        reply = self._replies.pop(0)
        if reply is None:
            return QueryResponse.from_rpc_result([{"status": "ERR", "result": "The table is gone", "time": "1ms"}])
        return QueryResponse.from_rpc_result([{"status": "OK", "result": reply, "time": "1ms"}])

    async def rpc(self, method: str, params: Any = None) -> Any:
        assert method == "kill", method
        self.killed.append(params[0])
        return None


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


def _resubscribe_warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]


# --------------------------------------------------------------------------- item 1


class TestFailedResubscribeIsLogged:
    async def test_an_error_raised_by_the_resubscribe_is_logged(self, caplog: pytest.LogCaptureFixture) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        _FakeServer(conn, "live-1")
        recorder = _Recorder()
        assert await conn.live(TABLE, recorder) == "live-1"

        async def failing(params: Any, old_id: str | None = None) -> str:
            raise RuntimeError("boom-652")

        conn._resubscribe_one = failing  # type: ignore[method-assign]
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            await conn._resubscribe_all()

        records = _resubscribe_warnings(caplog)
        assert len(records) == 1
        message = records[0].getMessage()
        assert TABLE in message
        assert "boom-652" in message
        # #279: kept under its previous id for the next reconnect.
        assert list(conn._live_subscriptions) == ["live-1"]
        assert conn._live_subscriptions["live-1"].callback is recorder

    async def test_a_statement_error_is_logged_and_retried_by_the_next_reconnect(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        server = _FakeServer(conn, "live-1", None, "live-3")
        stream = LiveSelectStream(conn, TABLE)
        await stream.start()

        with caplog.at_level(logging.WARNING, logger=LOGGER):
            await conn._resubscribe_all()
        records = _resubscribe_warnings(caplog)
        assert len(records) == 1
        assert TABLE in records[0].getMessage()
        # The error _live_query_id() raises for a statement error (LiveQueryError).
        assert "No live query ID returned" in records[0].getMessage()
        assert list(conn._live_subscriptions) == ["live-1"]

        caplog.clear()
        with caplog.at_level(logging.WARNING, logger=LOGGER):
            await conn._resubscribe_all()
        assert _resubscribe_warnings(caplog) == []
        assert stream.live_id == "live-3"
        assert len(server.queries) == 3
        await stream.stop()

    async def test_a_successful_resubscribe_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        _FakeServer(conn, "live-1", "live-2")
        await conn.live(TABLE, _Recorder())

        with caplog.at_level(logging.DEBUG, logger=LOGGER):
            await conn._resubscribe_all()

        assert [r for r in caplog.records if r.name == LOGGER] == []
        assert list(conn._live_subscriptions) == ["live-2"]


class _GatedServer(_FakeServer):
    """A ``_FakeServer`` whose ``LIVE SELECT`` replies wait, after the first one, until ``release()``."""

    def __init__(self, conn: WebSocketConnection, *replies: str | None) -> None:
        super().__init__(conn, *replies)
        self.entered = asyncio.Event()
        self._gate = asyncio.Event()

    def release(self) -> None:
        self._gate.set()

    async def query(self, sql: str, vars: dict[str, Any] | None = None) -> QueryResponse:
        if self.queries:  # Only the re-creation waits, not the first LIVE SELECT
            self.entered.set()
            await self._gate.wait()
        return await super().query(sql, vars)


async def _stop_while_resubscribing(conn: WebSocketConnection, server: _GatedServer, stop: Callable[[], Any]) -> None:
    """Run ``_resubscribe_all()``, call *stop* while its ``LIVE SELECT`` is in flight, then let it finish."""
    task = asyncio.create_task(conn._resubscribe_all())
    await asyncio.wait_for(server.entered.wait(), timeout=5.0)
    await stop()
    server.release()
    await asyncio.wait_for(task, timeout=5.0)


class TestStoppedDuringTheResubscribeIsNotWarned:
    """A subscription stopped while its re-creation is in flight is not retried, so no WARNING says it is."""

    async def test_a_stream_stopped_while_its_live_select_is_in_flight(self, caplog: pytest.LogCaptureFixture) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        server = _GatedServer(conn, "live-1", "live-2")
        stream = LiveSelectStream(conn, TABLE)
        await stream.start()

        with caplog.at_level(logging.DEBUG, logger=LOGGER):
            await _stop_while_resubscribing(conn, server, stream.stop)

        assert _resubscribe_warnings(caplog) == []
        assert conn._live_subscriptions == {}
        # The re-created query was ended, not adopted.
        assert server.killed == ["live-1", "live-2"]

    async def test_a_query_killed_by_its_first_id_while_its_live_select_is_in_flight(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        server = _GatedServer(conn, "live-1", "live-2")
        assert await conn.live(TABLE, _Recorder()) == "live-1"

        with caplog.at_level(logging.DEBUG, logger=LOGGER):
            await _stop_while_resubscribing(conn, server, lambda: conn.kill("live-1"))

        assert _resubscribe_warnings(caplog) == []
        assert conn._live_subscriptions == {}
        assert conn._live_callbacks == {}
        assert server.killed == ["live-1", "live-2"]

    async def test_a_server_error_that_races_a_stop_is_not_warned_either(self, caplog: pytest.LogCaptureFixture) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        server = _GatedServer(conn, "live-1", None)
        unsubscribed: list[str] = []
        query = LiveQuery(conn, TABLE)
        await query.subscribe(_Recorder())

        async def unsubscribe() -> None:
            await query.unsubscribe()
            unsubscribed.append("done")

        with caplog.at_level(logging.DEBUG, logger=LOGGER):
            await _stop_while_resubscribing(conn, server, unsubscribe)

        assert unsubscribed == ["done"]
        # The error is the server's (no live id), not "stopped": the registry decides.
        assert _resubscribe_warnings(caplog) == []
        assert conn._live_subscriptions == {}
        assert server.killed == ["live-1"]


# --------------------------------------------------------------------------- item 2


class TestFailedKillDropsTheCallback:
    @pytest.mark.parametrize(
        "error",
        [ConnectionError("socket gone"), TimeoutError("Request timed out after 30.0s")],
        ids=["connection-error", "timeout"],
    )
    async def test_the_error_reaches_the_caller_and_the_callback_is_gone(self, error: Exception) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        server = _FakeServer(conn, "live-1", "live-2")
        recorder = _Recorder()
        live_id = await conn.live(TABLE, recorder)

        async def failing_rpc(method: str, params: Any = None) -> Any:
            raise error

        conn.rpc = failing_rpc  # type: ignore[method-assign]
        with pytest.raises(type(error)) as excinfo:
            await conn.kill(live_id)
        assert excinfo.value is error

        assert conn._live_callbacks == {}
        assert conn.live_queries == []
        assert conn._live_subscriptions == {}
        # A notification still in flight for the killed id reaches nobody.
        await conn._process_message({"action": "CREATE", "id": live_id, "result": {"id": f"{TABLE}:x"}})
        await _drain_callback_tasks(conn)
        assert recorder.received == []
        # And it is not re-created by a later reconnect.
        conn.rpc = server.rpc  # type: ignore[method-assign]
        await conn._resubscribe_all()
        assert len(server.queries) == 1

    async def test_a_failed_kill_after_a_reconnect_drops_the_current_callback(self) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        _FakeServer(conn, "live-1", "live-2")
        first = await conn.live(TABLE, _Recorder())
        await conn._resubscribe_all()
        assert conn.live_queries == ["live-2"]

        async def failing_rpc(method: str, params: Any = None) -> Any:
            raise ConnectionError("socket gone")

        conn.rpc = failing_rpc  # type: ignore[method-assign]
        with pytest.raises(ConnectionError):
            await conn.kill(first)

        assert conn.live_queries == []
        assert conn._live_subscriptions == {}
        assert conn._live_id_aliases == {}

    async def test_a_successful_kill_is_unchanged(self) -> None:
        conn = WebSocketConnection("ws://localhost:8000", "ns", "db")
        server = _FakeServer(conn, "live-1")
        live_id = await conn.live(TABLE, _Recorder())

        await conn.kill(live_id)

        assert server.killed == ["live-1"]
        assert conn.live_queries == []
        assert conn._live_subscriptions == {}


# --------------------------------------------------------------------------- item 3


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
        """Send a live notification for *live_id* on the newest socket."""
        payload = {"result": {"action": "CREATE", "id": live_id, "result": {"id": f"{TABLE}:n"}}}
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


def _connection(url: str, **kwargs: Any) -> WebSocketConnection:
    return WebSocketConnection(url, "ns", "db", protocol="json", timeout=5, reconnect_interval=0.01, **kwargs)


class TestCloseDropsLiveSubscriptions:
    async def test_close_empties_the_live_state(self, ws_server: _WsServer) -> None:
        ws_server.live_ids = ["live-1", "live-2", "live-3", "live-4"]
        conn = _connection(ws_server.url)
        await conn.connect()
        try:
            await conn.live(TABLE, _Recorder())
            stream = LiveSelectStream(conn, TABLE)
            await stream.start()
            await conn._resubscribe_all()  # gives both an alias (first id -> current id)
        except BaseException:
            await conn.close()
            raise
        conn._held_notifications.append(("live-9", {"action": "CREATE", "id": "live-9"}))
        assert conn._live_subscriptions and conn._live_callbacks and conn._live_id_aliases

        await conn.close()

        assert conn._live_subscriptions == {}
        assert conn._live_callbacks == {}
        assert conn._live_id_aliases == {}
        assert len(conn._held_notifications) == 0
        assert conn.live_queries == []

    async def test_a_reconnect_after_close_and_connect_recreates_nothing(self, ws_server: _WsServer) -> None:
        ws_server.live_ids = ["live-1", "live-2"]
        conn = _connection(ws_server.url)
        recorder = _Recorder()
        await conn.connect()
        try:
            assert await conn.live(TABLE, recorder) == "live-1"
            await conn.close()

            await conn.connect()
            # Drop the socket from the server side: the read loop starts _reconnect().
            await ws_server.sockets[-1].close()
            await _wait_for(lambda: ws_server.connections == 3, "the connection did not reopen")
            await _wait_for(lambda: _reconnected(conn), "the reconnect did not finish")

            assert ws_server.live_selects == 1  # only the first live()
            assert conn.live_queries == []
            assert conn._live_subscriptions == {}

            # Neither the first id nor the one a re-created query would have got
            # reaches the callback registered before close().
            await ws_server.notify("live-1")
            await ws_server.notify("live-2")
            await conn.query("RETURN 1")  # the notifications above are read before its reply
            await _drain_callback_tasks(conn)
            assert recorder.received == []
        finally:
            await conn.close()

    async def test_stop_and_unsubscribe_after_close_are_no_ops(self, ws_server: _WsServer) -> None:
        ws_server.live_ids = ["live-1", "live-2"]
        conn = _connection(ws_server.url)
        await conn.connect()
        try:
            stream = LiveSelectStream(conn, TABLE)
            await stream.start()
            query = LiveQuery(conn, TABLE)
            await query.subscribe(_Recorder())
        finally:
            await conn.close()

        await stream.stop()
        await query.unsubscribe()

        assert not stream.is_active
        assert not query.is_active
        assert conn._live_subscriptions == {}
        assert conn._live_callbacks == {}


class TestOnlyAnExplicitCloseDropsThem:
    """A failed ``connect()`` and a reconnect loop that gives up keep the subscriptions, as before."""

    async def test_a_failed_connect_keeps_them(self) -> None:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        conn = _connection(f"ws://127.0.0.1:{port}")
        _FakeServer(conn, "live-1")
        await conn.live(TABLE, _Recorder())

        with pytest.raises(ConnectionError):
            await conn.connect()

        assert list(conn._live_subscriptions) == ["live-1"]
        assert list(conn._live_callbacks) == ["live-1"]

    async def test_an_exhausted_reconnect_loop_keeps_them(self, ws_server: _WsServer) -> None:
        ws_server.live_ids = ["live-1"]
        conn = _connection(ws_server.url, max_reconnect_attempts=2)
        await conn.connect()
        try:
            await conn.live(TABLE, _Recorder())
            # Point the reconnect at a port nobody listens on, then drop the socket.
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                conn.url = f"ws://127.0.0.1:{probe.getsockname()[1]}/rpc"
            await ws_server.sockets[-1].close()
            await _wait_for(
                lambda: conn._reconnect_task is not None and conn._reconnect_task.done(),
                "the reconnect loop did not give up",
            )

            assert not conn.is_connected
            assert list(conn._live_subscriptions) == ["live-1"]
        finally:
            await conn.close()
