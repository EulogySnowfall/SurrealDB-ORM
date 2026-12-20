"""
WebSocket Connection Implementation for SurrealDB SDK.

Provides stateful WebSocket-based connection for real-time features.
"""

import asyncio
import contextlib
import json
import logging
import random
import re
from collections import deque
from collections.abc import Callable, Coroutine, Iterator
from typing import TYPE_CHECKING, Any, Self

import aiohttp
from aiohttp import ClientWSTimeout

from .base import BaseSurrealConnection

if TYPE_CHECKING:
    from ..streaming.live_select import LiveSelectStream, LiveSubscriptionParams
    from ..transaction import WebSocketTransaction
import builtins

from ..exceptions import ConnectionError, LiveQueryError, QueryError, TimeoutError
from ..protocol import cbor as cbor_module
from ..protocol.rpc import RPCRequest, RPCResponse, _live_select_sql
from ..utils import _rpc_record_id, require_int

logger = logging.getLogger(__name__)

_SAFE_TABLE_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*\Z")

# Type alias for live query callbacks
LiveCallback = Callable[[dict[str, Any]], Coroutine[Any, Any, None]]

#: How many notifications for a live id not registered yet are kept while a
#: ``LIVE SELECT`` is in flight (see ``WebSocketConnection._hold_live_notifications``).
#: The oldest is dropped beyond it, so the read loop never grows memory without bound.
_HELD_LIVE_NOTIFICATIONS_MAX = 128


def _live_query_id(response: Any) -> str:
    """The live query id in the reply to a ``LIVE SELECT``, or ``LiveQueryError``."""
    if response.results:
        first_result = response.results[0]
        if first_result.is_ok:
            result_data = first_result.result
            if isinstance(result_data, str):
                return result_data
            if isinstance(result_data, dict) and "result" in result_data:
                return str(result_data["result"])
            if hasattr(result_data, "__str__"):
                # Handle UUID objects from CBOR decoding
                return str(result_data)
            raise LiveQueryError("Invalid live query response")
    raise LiveQueryError("No live query ID returned")


class _ConnectionLost(ConnectionError):
    """A request was pending when the socket dropped: raised to its caller as is."""


class WebSocketConnection(BaseSurrealConnection):
    """
    WebSocket-based connection to SurrealDB.

    This connection is stateful - session is maintained across requests.
    Required for Live Queries and session variables.
    Ideal for real-time applications, dashboards, and collaborative features.
    """

    _transport_name = "WebSocket"
    _server_size_setting = "SURREAL_WEBSOCKET_MAX_MESSAGE_SIZE"

    def __init__(
        self,
        url: str,
        namespace: str,
        database: str,
        timeout: float = 30.0,
        auto_reconnect: bool = True,
        reconnect_interval: float = 1.0,
        max_reconnect_attempts: int = 5,
        protocol: str = "cbor",
        *,
        max_message_size: int | None = None,
        max_request_size: int | None = 128 * 1024 * 1024,
    ):
        """
        Initialize WebSocket connection.

        Args:
            url: SurrealDB WebSocket URL (e.g., "ws://localhost:8000")
            namespace: Target namespace
            database: Target database
            timeout: Request timeout in seconds
            auto_reconnect: Whether to automatically reconnect on disconnect
            reconnect_interval: Seconds between reconnection attempts
            max_reconnect_attempts: Maximum reconnection attempts
            protocol: Serialization protocol ("cbor" or "json").
                CBOR is the default and recommended protocol as it properly
                handles binary data and avoids string interpretation issues
                (e.g., 'data:xxx' values being interpreted as record links).
                Use "json" only for debugging or compatibility reasons.
            max_message_size: The largest message the client accepts, in bytes.
                ``None`` (the default) sets no client-side cap, like the HTTP
                transport. A reply above the cap ends the socket, and the
                request waiting for it raises ``ConnectionError``. It does not
                limit what the client sends: that is ``max_request_size``.
            max_request_size: The largest request the client sends, in bytes.

                Experimental: follows SurrealDB's experimental ``files`` capability.
                File uploads need a server started with
                ``--allow-experimental=files``. Only ``file_put()`` checks it,
                before sending: an upload over it raises
                ``PayloadTooLargeError`` and nothing is sent. The default,
                128 MiB, is the server's WebSocket message limit
                (``SURREAL_WEBSOCKET_MAX_MESSAGE_SIZE``); a larger message
                makes the server close the socket, which fails every request
                pending on it. Raise both together. ``None`` disables the
                check; ``query()`` and the other methods are not checked. It
                does not limit what the client accepts: that is
                ``max_message_size``.

        Raises:
            TypeError: If ``max_message_size`` or ``max_request_size`` is not an
                ``int`` (a ``bool`` included).
            ValueError: If ``max_message_size`` or ``max_request_size`` is below
                1, or ``protocol`` is unknown.
        """
        if max_message_size is not None:
            max_message_size = require_int("max_message_size", max_message_size, minimum=1)
        if max_request_size is not None:
            max_request_size = require_int("max_request_size", max_request_size, minimum=1)

        # Normalize URL to WebSocket
        if url.startswith("http://"):
            url = url.replace("http://", "ws://", 1)
        elif url.startswith("https://"):
            url = url.replace("https://", "wss://", 1)

        # Ensure /rpc suffix
        if not url.endswith("/rpc"):
            url = url.rstrip("/") + "/rpc"

        super().__init__(url, namespace, database, timeout)

        # Validate and set protocol
        if protocol not in ("json", "cbor"):
            raise ValueError(f"Invalid protocol '{protocol}'. Must be 'json' or 'cbor'.")
        self.protocol = "json" if protocol == "json" else "cbor"

        self.auto_reconnect = auto_reconnect
        self.reconnect_interval = reconnect_interval
        self.max_reconnect_attempts = max_reconnect_attempts
        self.max_message_size = max_message_size
        self.max_request_size = max_request_size

        self._session: aiohttp.ClientSession | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._request_id = 0
        self._pending: dict[int, asyncio.Future[RPCResponse]] = {}
        self._live_callbacks: dict[str, LiveCallback] = {}
        self._live_subscriptions: dict[str, LiveSubscriptionParams] = {}
        # The first id of a live query a reconnect re-created -> its current id,
        # so a kill() with the id live() returned still ends it. One entry per
        # subscription, removed when it is unregistered.
        self._live_id_aliases: dict[str, str] = {}
        self._reader_task: asyncio.Task[None] | None = None
        self._reconnect_task: asyncio.Task[None] | None = None
        self._closing = False
        self._callback_tasks: set[asyncio.Task[Any]] = set()  # Track fire-and-forget callback tasks
        # LIVE SELECT requests whose reply has not been handled yet, and the
        # notifications received meanwhile for an id with no handler (see
        # _hold_live_notifications()).
        self._live_selects_in_flight = 0
        self._held_notifications: deque[tuple[str, dict[str, Any]]] = deque(maxlen=_HELD_LIVE_NOTIFICATIONS_MAX)
        # Cleared from the moment the socket drops until a reconnect has restored the
        # session on the new one (authenticate and use() succeeded); a request waits
        # on it. ``_connected`` stays True through a reconnect. Set initially: before
        # connect() it is ``_connected`` that refuses requests.
        self._session_ready = asyncio.Event()
        self._session_ready.set()

    def _max_msg_size(self) -> int:
        """The ``max_msg_size`` given to aiohttp: ``0`` means no cap.

        aiohttp caps a received message at 4 MiB unless told otherwise; a
        larger reply then ended the socket instead of arriving.
        """
        return 0 if self.max_message_size is None else self.max_message_size

    def _next_request_id(self) -> int:
        """Generate next request ID."""
        self._request_id += 1
        return self._request_id

    async def connect(self) -> Self:
        """Establish WebSocket connection. Returns self for fluent API."""
        if self._connected:
            return self

        self._closing = False
        self._session = aiohttp.ClientSession()

        try:
            # Specify protocol format explicitly to avoid deprecation warning
            # SurrealDB 2.0+ requires explicit format specification (json or cbor)
            self._ws = await self._session.ws_connect(
                self.url,
                timeout=ClientWSTimeout(ws_close=self.timeout),
                protocols=[self.protocol],  # Use configured protocol (json or cbor)
                max_msg_size=self._max_msg_size(),
            )
            self._connected = True
            self._session_ready.set()

            # Start message reader loop
            self._reader_task = asyncio.create_task(self._read_loop())

            # Yield to event loop to allow read loop to start
            await asyncio.sleep(0)

            # Set namespace and database
            await self.use(self.namespace, self.database)

            return self

        except aiohttp.ClientError as e:
            await self._cleanup()
            raise ConnectionError(f"WebSocket connection failed: {e}")

    async def close(self) -> None:
        """Close WebSocket connection and drop its live subscriptions.

        Every live query registered on the connection is forgotten: its
        callback, the parameters a reconnect would re-create it from, the ids it
        was first created with and the notifications held for an id not
        registered yet. A later ``connect()`` starts with no live query, and a
        reconnect after it re-creates nothing registered before ``close()``;
        a ``LiveSelectStream`` or ``LiveQuery`` bound to the closed connection
        receives nothing more (its ``stop()`` / ``unsubscribe()`` stays
        harmless). A failed ``connect()`` and a reconnect that gives up keep
        them: only an explicit ``close()`` drops them, including one cancelled
        during its cleanup or whose cleanup raises (the error or the
        cancellation still reaches the caller).
        """
        self._closing = True
        try:
            await self._cleanup()
        finally:
            # After the cleanup, so a live() that resumes during it is dropped too.
            self._live_subscriptions.clear()
            self._live_callbacks.clear()
            self._live_id_aliases.clear()
            self._held_notifications.clear()

    async def _cleanup(self) -> None:
        """Clean up connection resources."""
        self._connected = False
        self._authenticated = False
        self._session_ready.clear()

        # Cancel reader task
        if self._reader_task:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except asyncio.CancelledError:
                pass
            self._reader_task = None

        # Cancel reconnect task
        if self._reconnect_task:
            self._reconnect_task.cancel()
            try:
                await self._reconnect_task
            except asyncio.CancelledError:
                pass
            self._reconnect_task = None

        # Fail all pending requests
        for future in self._pending.values():
            if not future.done():
                future.set_exception(ConnectionError("Connection closed"))
        self._pending.clear()

        # Cancel all callback tasks
        for task in self._callback_tasks:
            task.cancel()
        self._callback_tasks.clear()

        # Close WebSocket
        if self._ws:
            await self._ws.close()
            self._ws = None

        # Close session
        if self._session:
            await self._session.close()
            self._session = None

    async def _read_loop(self) -> None:
        """Background task to read WebSocket messages.

        When the socket ends (closed by the server, an aiohttp ``ERROR`` such as
        a message above ``max_message_size``, or an exception) every request
        still waiting for a reply fails with ``ConnectionError`` at once: no
        reply for it can arrive on the socket a reconnect opens, so it would
        otherwise wait for its whole timeout. ``close()`` (and the cancellation
        it does) is left to :meth:`_cleanup`.
        """
        ws = self._ws
        if not ws:
            return

        error: BaseException | None = None
        ended = False
        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await self._handle_message_json(msg.data)
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    # CBOR protocol uses binary messages
                    await self._handle_message_cbor(msg.data)
                elif (
                    msg.type == aiohttp.WSMsgType.ERROR
                    or msg.type == aiohttp.WSMsgType.CLOSED
                    or msg.type == aiohttp.WSMsgType.CLOSE
                ):
                    # aiohttp hands a protocol error (e.g. "Message size …
                    # exceeds limit …") in the ERROR message, not in exception().
                    if isinstance(msg.data, BaseException):
                        error = msg.data
                    break
            ended = True

        except asyncio.CancelledError:
            raise
        except Exception as exc:
            error = exc
            ended = True
        finally:
            if ended:
                # Nothing more can be sent on this socket's session.
                self._session_ready.clear()
            if ended and not self._closing:
                self._fail_pending(self._lost_reason(ws, error))
            # A reader cancelled by close() or by an abandoned restore did not see
            # the socket end; and while a reconnect runs, it retries on its own.
            if ended and not self._closing and self.auto_reconnect and not self._reconnecting():
                self._reconnect_task = asyncio.create_task(self._reconnect())

    def _reconnecting(self) -> bool:
        """Whether a reconnect task is running."""
        task = self._reconnect_task
        return task is not None and not task.done()

    @staticmethod
    def _lost_reason(ws: aiohttp.ClientWebSocketResponse, error: BaseException | None) -> str:
        """Why the socket ended: its exception or the ERROR message's, else its close code."""
        exception = ws.exception() or error
        if exception is not None:
            return str(exception)
        return f"closed with code {ws.close_code}"

    def _fail_pending(self, reason: str) -> None:
        """Fail every request still waiting for a reply on the socket that ended."""
        pending = list(self._pending.values())
        self._pending.clear()
        for future in pending:
            if not future.done():
                future.set_exception(_ConnectionLost(f"WebSocket connection lost: {reason}"))

    async def _handle_message_json(self, data: str) -> None:
        """Handle incoming JSON WebSocket message."""
        try:
            message = json.loads(data)
        except json.JSONDecodeError:
            return

        await self._process_message(message)

    async def _handle_message_cbor(self, data: bytes) -> None:
        """Handle incoming CBOR WebSocket message."""
        try:
            message = cbor_module.decode(data)
        except Exception:
            return

        await self._process_message(message)

    async def _process_message(self, message: dict[str, Any]) -> None:
        """Process a decoded message (from JSON or CBOR)."""
        msg_id = message.get("id")

        # Check if this is a response to a pending request
        # Convert msg_id to int for comparison since SurrealDB may return string IDs
        if msg_id is not None:
            try:
                msg_id_int = int(msg_id)
            except (ValueError, TypeError):
                msg_id_int = None

            if msg_id_int is not None and msg_id_int in self._pending:
                response = RPCResponse.from_dict(message)
                future = self._pending.pop(msg_id_int)
                if not future.done():
                    future.set_result(response)
                return

        # Check if this is a live query notification.
        # SurrealDB may send notifications in two formats:
        #   1. Top-level: {"action": "CREATE", "id": <uuid>, "result": {...}}
        #   2. Wrapped:   {"result": {"action": "CREATE", "id": <uuid>, "result": {...}}}
        notification = None
        if "action" in message:
            notification = message
        elif isinstance(message.get("result"), dict) and "action" in message["result"]:
            notification = message["result"]

        if notification is not None:
            live_id = notification.get("id")
            # CBOR returns UUID objects; callbacks are keyed by str
            if live_id is not None:
                live_id = str(live_id)
            if not live_id:
                return
            callback = self._live_callbacks.get(live_id)
            if callback is not None:
                self._dispatch_live_notification(callback, notification)
            elif self._live_selects_in_flight:
                # Possibly the first event of a live query whose LIVE SELECT reply
                # came in the same read: its handler is registered once the
                # caller resumes, which replays it (_register_live_callback()).
                self._held_notifications.append((live_id, notification))

    def _dispatch_live_notification(self, callback: LiveCallback, notification: dict[str, Any]) -> None:
        """Run *callback* on *notification* in a task tracked for cleanup on close."""
        task = asyncio.create_task(callback(notification))
        self._callback_tasks.add(task)
        task.add_done_callback(self._callback_tasks.discard)

    @contextlib.contextmanager
    def _hold_live_notifications(self) -> Iterator[None]:
        """Keep notifications for unknown live ids while a ``LIVE SELECT`` is in flight.

        Wraps the ``LIVE SELECT`` request and the registration of its handler
        (``LiveSelectStream.start()``, ``LiveQuery.subscribe()``, :meth:`live`
        and the resubscribe after a reconnect). aiohttp hands the read loop a
        message already buffered without yielding, so when the reply and the
        first notification for the new id arrive in one read, the notification
        is processed before the caller has the id. It is kept here (at most
        ``_HELD_LIVE_NOTIFICATIONS_MAX``, oldest dropped first) and
        :meth:`_register_live_callback` replays it. Once no ``LIVE SELECT`` is
        in flight, what is left belongs to no live query and is dropped.
        """
        self._live_selects_in_flight += 1
        try:
            yield
        finally:
            self._live_selects_in_flight -= 1
            if not self._live_selects_in_flight:
                self._held_notifications.clear()

    def _register_live_callback(self, live_id: str, callback: LiveCallback) -> None:
        """Route notifications for *live_id* to *callback*, replaying any held for it."""
        self._live_callbacks[live_id] = callback
        if not any(held_id == live_id for held_id, _ in self._held_notifications):
            return
        held = list(self._held_notifications)
        self._held_notifications.clear()
        for held_id, notification in held:
            if held_id == live_id:
                self._dispatch_live_notification(callback, notification)
            else:
                self._held_notifications.append((held_id, notification))

    async def _reconnect(self) -> None:
        """Reopen the socket and restore the session after a disconnection.

        Requests issued meanwhile wait in :meth:`_send_rpc` until the session is
        ready again: the socket open, the token re-authenticated and
        ``use(namespace, database)`` answered. Those restore requests go
        through :meth:`_restore_rpc`, which does not wait. A failed step
        abandons that socket and the next attempt starts over; once every
        attempt failed the connection is closed and waiting requests fail with
        ``ConnectionError``. Live queries are re-created after the session is
        ready.
        """
        attempts = 0
        while attempts < self.max_reconnect_attempts and not self._closing:
            # Not ready until this attempt restores the session, whatever the
            # previous attempt left behind.
            self._session_ready.clear()
            attempts += 1
            delay = min(self.reconnect_interval * (2 ** (attempts - 1)), 30.0)
            jitter = delay * random.uniform(0.5, 1.0)
            await asyncio.sleep(jitter)
            if self._closing:
                return

            try:
                await self._open_socket()

                # Re-authenticate if we had a token
                if self._token:
                    await self._restore_rpc("authenticate", [self._token])

                # Set namespace and database
                await self._restore_rpc("use", [self.namespace, self.database])
            except Exception:
                await self._abandon_socket()
                continue

            reader = self._reader_task
            if reader is None or reader.done():
                # The new socket ended right after answering the restore (its reply
                # and its close came in one read). Its reader saw this reconnect
                # running and left the retry to it: never mark a dead socket ready.
                await self._abandon_socket()
                continue

            self._session_ready.set()

            # Re-establish live queries with auto-resubscribe
            await self._resubscribe_all()

            reader = self._reader_task
            if not self._session_ready.is_set() or (reader is not None and reader.done()):
                # The new socket ended while live queries were being re-created. Its
                # reader saw this reconnect running and left the retry to it; the
                # subscriptions not re-created yet are kept for the next attempt.
                continue
            return

        if not self._closing:
            # Every attempt failed: stop accepting requests and wake those waiting.
            await self._abandon_socket()
            self._connected = False
            self._authenticated = False

    async def _open_socket(self) -> None:
        """Open a new socket (and HTTP session) and start its read loop."""
        # Close old session before creating new one
        if self._session and not self._session.closed:
            try:
                await self._session.close()
            except Exception:
                pass  # Best-effort cleanup of old session before reconnect

        self._session = aiohttp.ClientSession()
        self._ws = await self._session.ws_connect(
            self.url,
            timeout=ClientWSTimeout(ws_close=self.timeout),
            protocols=[self.protocol],  # Use configured protocol
            max_msg_size=self._max_msg_size(),
        )
        self._reader_task = asyncio.create_task(self._read_loop())

    async def _abandon_socket(self) -> None:
        """Drop the socket of a failed restore attempt; the connection stays not ready.

        Unlike :meth:`_cleanup`, it leaves the reconnect task (the caller) and
        ``_connected`` alone, so the next attempt can run.
        """
        reader, self._reader_task = self._reader_task, None
        if reader is not None and not reader.done():
            reader.cancel()
            await asyncio.wait({reader})
        self._fail_pending("session restore abandoned")
        ws, self._ws = self._ws, None
        if ws is not None:
            try:
                await ws.close()
            except Exception:
                pass  # Best-effort: the socket is being dropped anyway
        session, self._session = self._session, None
        if session is not None:
            try:
                await session.close()
            except Exception:
                pass  # Best-effort: the session is being dropped anyway

    async def _restore_rpc(self, method: str, params: list[Any]) -> Any:
        """Send one session-restore request on the new socket, without waiting for readiness."""
        response = await self._send_on_socket(RPCRequest(method=method, params=params))
        if response.is_error:
            message = response.error.message if response.error else "Unknown error"
            code = response.error.code if response.error else None
            raise QueryError(message=message, code=code)
        return response.result

    async def _resubscribe_all(self) -> None:
        """Re-establish all live subscriptions after reconnect.

        Each subscription stays registered under its previous id until its
        ``LIVE SELECT`` succeeds on the new socket; only then is it moved to the
        new id. So a subscription whose resubscribe fails (an error from the
        server, a timeout, a reply with no id, the session lost again) is
        re-created by the next reconnect instead of being dropped. One stopped
        meanwhile (``kill()``, ``LiveSelectStream.stop()``,
        ``LiveQuery.unsubscribe()``) is unregistered and not re-created.

        Stops as soon as the session is lost again (the new socket ended), so
        the next reconnect attempt starts at once instead of after one timeout
        per remaining subscription. Each failed re-creation of a subscription
        that is still registered is logged as a ``WARNING`` naming the table
        and the error; it is not retried before the next reconnect. One stopped
        while its re-creation was in flight is not warned about.
        """
        self._live_callbacks.clear()

        for old_id, params in list(self._live_subscriptions.items()):
            if not self._session_ready.is_set():
                return
            if self._live_subscriptions.get(old_id) is not params:
                continue  # Stopped since the reconnect began
            try:
                new_id = await self._resubscribe_one(params, old_id)
            except Exception as exc:
                # Read the registry, not the exception type: a timeout or a
                # server error can race a stop() too. Only a subscription still
                # registered under old_id is retried by the next reconnect (and
                # receives nothing until then), so only that one is warned about.
                if self._live_subscriptions.get(old_id) is not params:
                    logger.debug("Live query on table %s was stopped during the resubscribe: %s", params.table, exc)
                    continue
                logger.warning(
                    "Live query on table %s was not re-created after the reconnect (retried on the next reconnect): %s",
                    params.table,
                    exc,
                )
                continue

            # Call reconnect callback if provided
            if params.on_reconnect:
                task = asyncio.create_task(params.on_reconnect(old_id, new_id))
                self._callback_tasks.add(task)
                task.add_done_callback(self._callback_tasks.discard)

    async def _resubscribe_one(self, params: "LiveSubscriptionParams", old_id: str | None = None) -> str:
        """Resubscribe a single live query.

        With *old_id*, the subscription registered under that id is moved to
        the new one, provided it is still registered when the reply arrives;
        if it was unregistered meanwhile (stopped while its ``LIVE SELECT`` was
        in flight), the re-created query is killed and ``LiveQueryError`` is
        raised.
        """
        if not _SAFE_TABLE_RE.fullmatch(params.table):
            raise ValueError(f"Invalid table name: {params.table!r}")
        # Same text as LiveSelectStream.start()
        sql = _live_select_sql(params.table, params.where, params.diff)

        with self._hold_live_notifications():
            # Same bound values as the original subscription (see LiveSelectStream.start)
            response = await self.query(sql, params.params or None)
            new_id = _live_query_id(response)

            # The subscription adopts the new id and its handler is registered
            # right here, with no await in between, as start() does for the
            # first id. From the on_reconnect task it would be too late:
            # notifications would be dropped and a stop() would kill the old id
            # meanwhile. A subscription stopped while this query was being
            # re-created (even with that stop() still waiting on its own kill)
            # refuses it, and the query is ended below.
            wanted = old_id is None or self._live_subscriptions.get(old_id) is params
            if wanted and (params._on_resubscribed is None or params._on_resubscribed(new_id)):
                if old_id is not None:
                    del self._live_subscriptions[old_id]
                    self._alias_live_id(old_id, new_id)
                # Re-register callback if provided
                if params.callback:
                    self._register_live_callback(new_id, params.callback)  # type: ignore[arg-type]
                # Store subscription params for future reconnects
                self._live_subscriptions[new_id] = params
                return new_id
            if wanted and old_id is not None:
                # Refused by its owner, already stopping: never retried.
                self._unregister_live_subscription(old_id)

        try:
            await self.kill(new_id)
        except Exception:
            pass  # The query ends with the session if the socket is gone again
        raise LiveQueryError("Live subscription was stopped while it was being re-created")

    def _register_live_subscription(self, live_id: str, params: "LiveSubscriptionParams") -> None:
        """Register a live subscription for auto-resubscribe."""
        self._live_subscriptions[live_id] = params

    def _unregister_live_subscription(self, live_id: str) -> None:
        """Unregister a live subscription, by its current id or the id it was first created with."""
        current = self._current_live_id(live_id)
        self._live_subscriptions.pop(current, None)
        self._live_id_aliases = {former: now for former, now in self._live_id_aliases.items() if now != current}

    def _current_live_id(self, live_id: str) -> str:
        """The current id of the live query first created as *live_id*, else *live_id*."""
        return self._live_id_aliases.get(live_id, live_id)

    def _alias_live_id(self, old_id: str, new_id: str) -> None:
        """Record that the live query *old_id* was re-created as *new_id*.

        Only the first id is kept as an alias (the one ``live()`` or
        ``start()`` handed out); the ids in between are not.
        """
        first = next((former for former, current in self._live_id_aliases.items() if current == old_id), old_id)
        self._live_id_aliases[first] = new_id

    async def _send_rpc(self, request: RPCRequest) -> RPCResponse:
        """
        Send RPC request via WebSocket.

        While a reconnect restores the session, the request waits until it is
        ready (authenticated, namespace and database selected) before anything
        is sent, for at most ``timeout`` seconds.

        Args:
            request: The RPC request to send

        Returns:
            The RPC response

        Raises:
            ConnectionError: If not connected, if the session is not restored
                within ``timeout`` (or the reconnect gives up, or ``close()``
                is called meanwhile), or if the socket drops while the request
                waits for its reply
            TimeoutError: If request times out
            TypeError, ValueError: If the request cannot be encoded (a value
                the protocol has no form for); nothing is sent then
        """
        if not self._session_ready.is_set():
            await self._wait_for_session()
        return await self._send_on_socket(request)

    async def _wait_for_session(self) -> None:
        """Wait until the session is ready, or raise ``ConnectionError``.

        Wakes when the reconnect task ends too (gave up, cancelled by
        ``close()``), so a caller never waits past it. The reconnect task itself
        (re-creating live queries) never waits: the session it is restoring was
        lost again, and only that same task can restore it, so it fails at once
        and moves on to its next attempt.
        """
        if self._reconnect_task is not None and asyncio.current_task() is self._reconnect_task:
            raise ConnectionError("WebSocket connection lost while restoring the session")
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.timeout
        while not self._session_ready.is_set():
            if self._closing or not self._connected:
                raise ConnectionError("Not connected. Call connect() first.")
            reconnect = self._reconnect_task
            if reconnect is None or reconnect.done():
                raise ConnectionError("WebSocket connection lost and not being restored")
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise ConnectionError(f"WebSocket session not restored within {self.timeout}s")
            ready = asyncio.ensure_future(self._session_ready.wait())
            try:
                await asyncio.wait({ready, reconnect}, timeout=remaining, return_when=asyncio.FIRST_COMPLETED)
            finally:
                ready.cancel()

    async def _send_on_socket(self, request: RPCRequest) -> RPCResponse:
        """Send *request* on the current socket and wait for its reply (see :meth:`_send_rpc`)."""
        if not self._ws or not self._connected:
            raise ConnectionError("Not connected. Call connect() first.")

        request.id = self._next_request_id()

        # Encode before registering the reply future and outside the try below:
        # a value the encoder refuses is the caller's error, raised as is, not
        # a ConnectionError, and it leaves nothing pending.
        payload: bytes | str = request.to_cbor() if self.protocol == "cbor" else request.to_json()

        # Create future for response
        loop = asyncio.get_running_loop()
        future: asyncio.Future[RPCResponse] = loop.create_future()
        self._pending[request.id] = future

        try:
            # Send request using configured protocol
            if isinstance(payload, bytes):
                await self._ws.send_bytes(payload)
            else:
                await self._ws.send_str(payload)

            # Wait for response with timeout
            response = await asyncio.wait_for(future, timeout=self.timeout)
            return response

        except builtins.TimeoutError:
            self._pending.pop(request.id, None)
            raise TimeoutError(f"Request timed out after {self.timeout}s")
        except _ConnectionLost:
            raise
        except Exception as e:
            self._pending.pop(request.id, None)
            raise ConnectionError(f"Request failed: {e}")

    # WebSocket-specific methods

    async def live(
        self,
        table: str,
        callback: LiveCallback,
        diff: bool = False,
    ) -> str:
        """
        Start a live query subscription.

        The subscription survives a reconnect: once the session is restored,
        the connection re-creates the live query and *callback* receives its
        notifications under the new id (:attr:`live_queries` lists the current
        ids). ``kill()`` ends it, with the id returned here or the current one,
        and it is not re-created after that. A re-creation that fails is
        retried on the next reconnect.

        Args:
            table: Table to watch
            callback: Async callback for change notifications
            diff: If True, receive only changed fields

        Returns:
            Live query UUID

        Raises:
            LiveQueryError: If live query fails to start
        """
        from ..streaming.live_select import LiveSubscriptionParams

        if not _SAFE_TABLE_RE.fullmatch(table):
            raise ValueError(f"Invalid table name: {table!r}")
        sql = _live_select_sql(table, diff=diff)

        try:
            with self._hold_live_notifications():
                response = await self.query(sql)
                live_id = _live_query_id(response)
                self._register_live_callback(live_id, callback)
                subscription = LiveSubscriptionParams(
                    table=table,
                    where=None,
                    params={},
                    diff=diff,
                    callback=callback,  # type: ignore[arg-type]
                    on_reconnect=None,
                )
                self._register_live_subscription(live_id, subscription)
                return live_id

        except Exception as e:
            raise LiveQueryError(f"Failed to start live query: {e}")

    async def kill(self, live_id: str) -> None:
        """
        Stop a live query subscription.

        The subscription is unregistered and its callback removed before the
        request is sent, so a live query killed here is never re-created by a
        later reconnect, and no notification reaches the callback from then on
        (one the server sends while the request is in flight included), even
        if the ``kill`` request itself fails (the socket dropped, a timeout, or
        the id ended with a previous socket). The error still reaches the
        caller, and :attr:`live_queries` no longer lists the id.

        Args:
            live_id: Live query UUID to stop: the current one, or the one it
                was first created with (before a reconnect re-created it)
        """
        live_id = self._current_live_id(live_id)
        self._unregister_live_subscription(live_id)
        self._live_callbacks.pop(live_id, None)
        await self.rpc("kill", [live_id])

    async def let(self, name: str, value: Any) -> None:
        """
        Set a session variable.

        Args:
            name: Variable name
            value: Variable value
        """
        await self.rpc("let", [name, value])

    async def unset(self, name: str) -> None:
        """
        Remove a session variable.

        Args:
            name: Variable name to remove
        """
        await self.rpc("unset", [name])

    @property
    def live_queries(self) -> list[str]:
        """Get list of active live query IDs."""
        return list(self._live_callbacks.keys())

    async def kill_all_live_queries(self) -> None:
        """Stop all active live queries, and those waiting to be re-created by a reconnect."""
        for live_id in list(dict.fromkeys([*self._live_callbacks, *self._live_subscriptions])):
            try:
                await self.kill(live_id)
            except Exception:
                pass

    # Transaction support

    def transaction(self) -> "WebSocketTransaction":
        """
        Create a new WebSocket transaction.

        WebSocket transactions use server-side state with BEGIN/COMMIT/ROLLBACK.
        Operations are executed immediately within the transaction context.

        Usage:
            async with conn.transaction() as tx:
                await tx.create("users", {"name": "Alice"})
                await tx.create("orders", {"user": "users:alice"})
                # Committed on successful exit, rolled back on exception

        Returns:
            WebSocketTransaction context manager
        """
        from ..transaction import WebSocketTransaction

        return WebSocketTransaction(self)

    # Live Select Stream API

    def live_select(
        self,
        table: str,
        where: str | None = None,
        params: dict[str, Any] | None = None,
        diff: bool = False,
        auto_resubscribe: bool = True,
        on_reconnect: Callable[[str, str], Coroutine[Any, Any, None]] | None = None,
    ) -> "LiveSelectStream":
        """
        Create a live select stream for real-time change notifications.

        This method returns an async iterator that yields LiveChange objects
        whenever records matching the query are created, updated, or deleted.

        Args:
            table: Table to watch (e.g., "players", "game_tables")
            where: Optional WHERE clause filter (e.g., "table_id = $id")
            params: Values for the ``$name`` references in *where*, sent as bound
                query variables (e.g., {"id": "game_tables:xyz"})
            diff: If True, receive only changed fields
            auto_resubscribe: If True, automatically resubscribe on reconnect
            on_reconnect: Optional callback when resubscribed (old_id, new_id)

        Returns:
            LiveSelectStream async context manager and iterator

        Usage:
            async with conn.live_select("players", where="table_id = $id", params={"id": table_id}) as stream:
                async for change in stream:
                    match change.action:
                        case LiveAction.CREATE:
                            print(f"New player: {change.result}")
                        case LiveAction.UPDATE:
                            print(f"Player updated: {change.record_id}")
                        case LiveAction.DELETE:
                            print(f"Player left: {change.record_id}")
        """
        from ..streaming.live_select import LiveSelectStream

        return LiveSelectStream(
            connection=self,
            table=table,
            where=where,
            params=params,
            diff=diff,
            auto_resubscribe=auto_resubscribe,
            on_reconnect=on_reconnect,
        )

    # CBOR-aware CRUD overrides ────────────────────────────────────────

    def _to_thing(self, thing: Any) -> Any:
        """
        Convert a thing reference to the value an RPC call takes.

        Under CBOR, a ``table:id`` string becomes a ``RecordId`` read by
        :func:`surreal_sdk.utils._parse_record_reference`, the reading
        ``HTTPTransaction`` uses: ``t:1`` is the integer ID 1, ``t:`a b``` and
        ``t:\u27e8a b\u27e9`` the string ID ``"a b"``. The table is data in
        the ``RecordId``, so it need not be an identifier (``user-profiles:abc``).
        A bare table, any reference under JSON, and a value that is not a string
        (a ``RecordId``) are passed as they are.

        Raises:
            ValueError: Under CBOR, if the reference is malformed or its ID is
                an ID generator (``t:ulid()``).
        """
        if self.protocol == "cbor" and isinstance(thing, str) and ":" in thing:
            from ..protocol.cbor import RecordId

            table, record_id = _rpc_record_id(thing)
            return RecordId(table=table, id=record_id)
        return thing

    async def select(self, thing: str) -> Any:
        """Select records with CBOR-aware thing conversion."""
        from ..types import RecordsResponse

        result = await self.rpc("select", [self._to_thing(thing)])
        return RecordsResponse.from_rpc_result(result)

    async def create(self, thing: str, data: dict[str, Any] | None = None) -> Any:
        """Create a record with CBOR-aware thing conversion."""
        from ..types import RecordResponse

        params: list[Any] = [self._to_thing(thing)]
        if data:
            params.append(data)
        result = await self.rpc("create", params)
        return RecordResponse.from_rpc_result(result)

    async def insert(self, table: str, data: list[dict[str, Any]] | dict[str, Any]) -> Any:
        """Insert records (table name only, no thing conversion)."""
        from ..types import RecordsResponse

        result = await self.rpc("insert", [table, data])
        return RecordsResponse.from_rpc_result(result)

    async def update(self, thing: str, data: dict[str, Any]) -> Any:
        """Update records with CBOR-aware thing conversion."""
        from ..types import RecordsResponse

        result = await self.rpc("update", [self._to_thing(thing), data])
        return RecordsResponse.from_rpc_result(result)

    async def upsert(self, thing: str, data: dict[str, Any]) -> Any:
        """Upsert records with CBOR-aware thing conversion."""
        from ..types import RecordsResponse

        result = await self.rpc("upsert", [self._to_thing(thing), data])
        return RecordsResponse.from_rpc_result(result)

    async def merge(self, thing: str, data: dict[str, Any]) -> Any:
        """Merge records with CBOR-aware thing conversion."""
        from ..types import RecordsResponse

        result = await self.rpc("merge", [self._to_thing(thing), data])
        return RecordsResponse.from_rpc_result(result)

    async def patch(self, thing: str, patches: list[dict[str, Any]]) -> Any:
        """Apply JSON Patch with CBOR-aware thing conversion."""
        from ..types import RecordsResponse

        result = await self.rpc("patch", [self._to_thing(thing), patches])
        return RecordsResponse.from_rpc_result(result)

    async def delete(self, thing: str) -> Any:
        """Delete records with CBOR-aware thing conversion."""
        from ..types import DeleteResponse

        result = await self.rpc("delete", [self._to_thing(thing)])
        return DeleteResponse.from_rpc_result(result)

    async def relate(
        self,
        from_thing: str,
        relation: str,
        to_thing: str,
        data: dict[str, Any] | None = None,
    ) -> Any:
        """Create a graph relation with CBOR-aware thing conversion."""
        from ..types import RecordResponse

        params: list[Any] = [self._to_thing(from_thing), relation, self._to_thing(to_thing)]
        if data:
            params.append(data)
        result = await self.rpc("relate", params)
        return RecordResponse.from_rpc_result(result)
