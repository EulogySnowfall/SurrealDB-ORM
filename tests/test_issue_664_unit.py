"""
Unit tests for #664: follow-ups from the 0.39.3 reviews.

1. A ``.cache()`` read whose reply arrives after a write dropped its table no
   longer stores that reply: ``QueryCache`` keeps a generation per table,
   bumped by every drop, and ``set()`` refuses an entry whose generation moved
   since the read captured it.
2. ``refresh_access_token()``: a failure to read ``$auth`` after the server
   accepted the refresh token is not reported as a failed refresh.
3. The sign-up warning names required read-only fields apart, without
   suggesting ``signup_fields`` (which refuses them).
"""

from __future__ import annotations

import asyncio
import warnings
from collections.abc import Awaitable, Callable, Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import Field

from src.surreal_orm.auth.access import build_signup_fields
from src.surreal_orm.auth.mixins import AuthenticatedUserMixin
from src.surreal_orm.cache import QueryCache
from src.surreal_orm.connection_manager import SurrealDBConnectionManager
from src.surreal_orm.fields import Encrypted
from src.surreal_orm.model_base import BaseSurrealModel, SurrealConfigDict, SurrealDbError
from src.surreal_orm.types import TableType
from surreal_sdk.transaction import HTTPTransaction
from surreal_sdk.types import QueryResponse, QueryResult, ResponseStatus

_TABLE = "i664_cache_users"


class I664CacheUser(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name=_TABLE)
    id: str | None = None
    name: str = ""


@pytest.fixture(autouse=True)
def _reset_cache() -> Iterator[None]:
    QueryCache.clear()
    QueryCache._enabled = True
    yield
    QueryCache.clear()


def _ok(records: list[dict[str, Any]]) -> QueryResponse:
    return QueryResponse(results=[QueryResult(status=ResponseStatus.OK, result=records)])


async def _names() -> list[str]:
    return [user.name for user in await I664CacheUser.objects().cache(ttl=60).exec()]


_I664_DROPS: dict[str, Callable[[], Awaitable[Any] | None]] = {
    "atomic_append": lambda: I664CacheUser.atomic_append("r1", "tags", "x"),
    "invalidate": lambda: QueryCache.invalidate(I664CacheUser),
    "invalidate_for_write": lambda: QueryCache._invalidate_table_for_write(_TABLE),
    "clear": QueryCache.clear,
}


class TestI664InFlightCachedRead:
    """Item 1 — a reply that arrives after its table was dropped is not cached."""

    @staticmethod
    def _held_client(rows: list[dict[str, Any]], sent: asyncio.Event, release: asyncio.Event) -> AsyncMock:
        """A client whose first ``SELECT`` reply is held until *release* is set."""
        selects = 0

        async def _query(sql: str, *args: Any, **kwargs: Any) -> QueryResponse:
            nonlocal selects
            if not sql.lstrip().upper().startswith("SELECT"):
                return _ok([])
            selects += 1
            snapshot = [dict(row) for row in rows]
            if selects == 1:
                # The server answered with the rows before the write; the
                # reply is held until the write has dropped the table.
                sent.set()
                await release.wait()
            return _ok(snapshot)

        client = AsyncMock()
        client.query = AsyncMock(side_effect=_query)
        return client

    @staticmethod
    def _selects(client: AsyncMock) -> int:
        return sum(1 for call in client.query.await_args_list if call.args[0].lstrip().upper().startswith("SELECT"))

    @pytest.mark.parametrize("drop", list(_I664_DROPS))
    async def test_reply_after_a_drop_is_not_stored(self, drop: str) -> None:
        rows = [{"id": f"{_TABLE}:r1", "name": "before"}]
        sent = asyncio.Event()
        release = asyncio.Event()
        client = self._held_client(rows, sent, release)
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=client)):
            read = asyncio.create_task(_names())
            await sent.wait()
            rows[0]["name"] = "after"
            result = _I664_DROPS[drop]()
            if isinstance(result, Awaitable):
                await result
            release.set()

            # The read in flight still returns what the server sent ...
            assert await read == ["before"]
            # ... but does not cache it: the next read asks the database.
            assert QueryCache.stats()["entries"] == 0
            assert await _names() == ["after"]
            assert self._selects(client) == 2

    async def test_reply_after_the_commit_drop_is_not_stored(self) -> None:
        """The second drop, run by the commit, also refuses a reply in flight."""
        rows = [{"id": f"{_TABLE}:r1", "name": "before"}]
        sent = asyncio.Event()
        release = asyncio.Event()
        client = self._held_client(rows, sent, release)
        tx = HTTPTransaction(MagicMock())
        tx._active = True
        # The tx= write is queued (first drop) before the read starts.
        QueryCache._invalidate_table_for_write(_TABLE, tx)
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=client)):
            read = asyncio.create_task(_names())
            await sent.wait()
            rows[0]["name"] = "after"
            tx._committed = True
            tx._end_commit_callbacks()
            release.set()

            assert await read == ["before"]
            assert QueryCache.stats()["entries"] == 0
            assert await _names() == ["after"]
            assert self._selects(client) == 2

    async def test_reply_without_a_drop_is_stored(self) -> None:
        client = AsyncMock()
        client.query = AsyncMock(return_value=_ok([{"id": f"{_TABLE}:r1", "name": "n"}]))
        with patch.object(SurrealDBConnectionManager, "get_client", AsyncMock(return_value=client)):
            assert await _names() == ["n"]
            assert await _names() == ["n"]
        assert client.query.await_count == 1


class TestI664SetGenerations:
    """Item 1 — ``set()`` with the generations a read captured."""

    def test_unchanged_generation_is_stored(self) -> None:
        captured = QueryCache._capture_generations(_TABLE)
        QueryCache.set("k", ["v"], _TABLE, generations=captured)
        assert QueryCache.get("k") == ["v"]

    def test_moved_generation_is_refused(self) -> None:
        captured = QueryCache._capture_generations(_TABLE)
        QueryCache.invalidate(I664CacheUser)
        QueryCache.set("k", ["v"], _TABLE, generations=captured)
        assert QueryCache.get("k") is None

    def test_drop_of_another_table_does_not_refuse(self) -> None:
        captured = QueryCache._capture_generations(_TABLE)
        QueryCache._invalidate_table("i664_other")
        QueryCache.set("k", ["v"], _TABLE, generations=captured)
        assert QueryCache.get("k") == ["v"]

    def test_every_captured_table_is_checked(self) -> None:
        captured = QueryCache._capture_generations(_TABLE, "i664_other")
        QueryCache._invalidate_table("i664_other")
        QueryCache.set("k", ["v"], _TABLE, generations=captured)
        assert QueryCache.get("k") is None

    def test_without_generations_set_stores_as_before(self) -> None:
        QueryCache.invalidate(I664CacheUser)
        QueryCache.set("k", ["v"], _TABLE)
        assert QueryCache.get("k") == ["v"]

    def test_every_drop_moves_the_generation(self) -> None:
        first = QueryCache._capture_generations(_TABLE)
        QueryCache._invalidate_table(_TABLE)
        second = QueryCache._capture_generations(_TABLE)
        QueryCache._invalidate_table(_TABLE)
        third = QueryCache._capture_generations(_TABLE)
        assert first != second != third != first


# ── Item 2: refresh_access_token() ──────────────────────────────────────────


class I664RefreshUser(AuthenticatedUserMixin, BaseSurrealModel):
    model_config = SurrealConfigDict(table_type=TableType.USER, table_name="i664_refresh_users", identifier_field="email")
    id: str | None = None
    email: str
    password: Encrypted


def _refresh_ephemeral() -> AsyncMock:
    ephemeral = AsyncMock()
    ephemeral.signin = AsyncMock(
        return_value=MagicMock(success=True, token="jwt_664", refresh_token="refresh_664", raw={}),
    )
    ephemeral.close = AsyncMock()
    return ephemeral


class TestI664RefreshSessionRead:
    """Item 2 — the ``$auth`` read after a successful refresh has its own error."""

    async def test_session_read_failure_is_not_refresh_failed(self) -> None:
        # The mixin imports the SDK as ``surreal_sdk``; raise that module's class.
        from surreal_sdk.exceptions import QueryError

        ephemeral = _refresh_ephemeral()
        ephemeral.query = AsyncMock(side_effect=QueryError(message="denied"))
        root = AsyncMock()
        config = MagicMock(namespace="ns", database="db")

        with (
            patch.object(I664RefreshUser, "_create_auth_client", new=AsyncMock(return_value=ephemeral)),
            patch(
                "src.surreal_orm.connection_manager.SurrealDBConnectionManager",
                new=MagicMock(get_config=MagicMock(return_value=config), get_client=AsyncMock(return_value=root)),
            ),
            pytest.raises(SurrealDbError) as excinfo,
        ):
            await I664RefreshUser.refresh_access_token("surreal-refresh-old")

        message = str(excinfo.value)
        assert message.startswith("Token refresh succeeded but the session record could not be read: ")
        assert "denied" in message
        assert "sign in again" in message
        assert "Token refresh failed" not in message
        ephemeral.signin.assert_awaited_once()
        ephemeral.close.assert_awaited_once()
        root.query.assert_not_awaited()

    async def test_rejected_refresh_still_refresh_failed(self) -> None:
        from surreal_sdk.exceptions import AuthenticationError

        ephemeral = _refresh_ephemeral()
        ephemeral.signin = AsyncMock(side_effect=AuthenticationError("expired"))
        config = MagicMock(namespace="ns", database="db")

        with (
            patch.object(I664RefreshUser, "_create_auth_client", new=AsyncMock(return_value=ephemeral)),
            patch(
                "src.surreal_orm.connection_manager.SurrealDBConnectionManager",
                new=MagicMock(get_config=MagicMock(return_value=config)),
            ),
            pytest.raises(SurrealDbError, match="^Token refresh failed: "),
        ):
            await I664RefreshUser.refresh_access_token("surreal-refresh-old")

        ephemeral.query.assert_not_awaited()
        ephemeral.close.assert_awaited_once()


# ── Item 3: sign-up warning ─────────────────────────────────────────────────


def _warnings_of(model: type[BaseSurrealModel]) -> list[str]:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        build_signup_fields(model)
    return [str(w.message) for w in caught if w.category is UserWarning]


class TestI664ReadOnlyHint:
    """Item 3 — read-only required fields are named apart, never pointed at signup_fields."""

    def test_both_groups_in_one_model(self) -> None:
        class I664Mixed(BaseSurrealModel):
            model_config = SurrealConfigDict(table_type=TableType.USER, table_name="i664_mixed")
            id: str | None = None
            email: str
            password: Encrypted
            name: str
            tenant: str = Field(frozen=True)
            region: str = Field(json_schema_extra={"readonly": True})

        messages = _warnings_of(I664Mixed)

        assert len(messages) == 1
        message = messages[0]
        writable, _, read_only = message.partition("Read-only")
        assert read_only, message
        # The writable field keeps the existing hint.
        assert "'name'" in writable
        assert "signup_fields" in writable
        assert "'tenant'" not in writable
        assert "'region'" not in writable
        # The read-only fields get a hint without signup_fields.
        assert "'tenant', 'region'" in read_only
        assert "'name'" not in read_only
        assert "signup_fields" not in read_only
        assert "server_fields" in read_only
        assert "default" in read_only

    def test_read_only_only(self) -> None:
        class I664ReadOnlyOnly(BaseSurrealModel):
            model_config = SurrealConfigDict(table_type=TableType.USER, table_name="i664_read_only_only")
            id: str | None = None
            email: str
            password: Encrypted
            tenant: str = Field(frozen=True)

        messages = _warnings_of(I664ReadOnlyOnly)

        assert len(messages) == 1
        assert "'tenant'" in messages[0]
        assert "signup_fields" not in messages[0]
        assert "server_fields" in messages[0]

    def test_writable_only_hint_unchanged(self) -> None:
        class I664WritableOnly(BaseSurrealModel):
            model_config = SurrealConfigDict(table_type=TableType.USER, table_name="i664_writable_only")
            id: str | None = None
            email: str
            password: Encrypted
            name: str

        messages = _warnings_of(I664WritableOnly)

        assert messages == [
            "I664WritableOnly has required fields that the SIGNUP clause never sets: 'name'. "
            "A sign-up cannot give them a value. List the ones a caller provides in "
            "SurrealConfigDict(signup_fields=[...]), the ones the server sets in server_fields, "
            "or give them a default."
        ]
