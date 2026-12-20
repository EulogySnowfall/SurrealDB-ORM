"""
Integration tests for #753 (``v3`` port of ``main``'s #743 integration tests).

- A refresh revokes the refresh token it was given: a second refresh with it
  is refused, which is what ``refresh_access_token()``'s "is revoked; sign in
  again" message after a failed session read relies on.
- A ``.cache()`` read with ``prefetch_related()`` is dropped by a write to a
  prefetched record, so the next read sees the new row.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest

from src import surreal_orm
from src.surreal_orm.auth import AuthenticatedUserMixin
from src.surreal_orm.cache import QueryCache
from src.surreal_orm.fields import Encrypted
from src.surreal_orm.model_base import BaseSurrealModel, SurrealConfigDict, SurrealDbError
from src.surreal_orm.types import TableType
from tests.conftest import SURREALDB_NAMESPACE, SURREALDB_PASS, SURREALDB_URL, SURREALDB_USER

SURREALDB_DATABASE = "test_issue_753"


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


class I753IntUser(AuthenticatedUserMixin, BaseSurrealModel):
    model_config = SurrealConfigDict(
        table_type=TableType.USER,
        table_name="I753IntUser",
        identifier_field="email",
        password_field="password",
        access_name="i753_auth",
    )
    id: str | None = None
    email: str
    password: Encrypted


class I753IntAuthor(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="i753_int_authors")
    id: str | None = None
    name: str = ""


class I753IntBook(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="i753_int_books")
    id: str | None = None
    title: str = ""


@pytest.mark.integration
class TestI753RefreshRevokesTheOldToken:
    @pytest.fixture(autouse=True)
    async def _schema(self) -> AsyncGenerator[None, None]:
        client = await surreal_orm.SurrealDBConnectionManager.reconnect()
        assert client is not None
        await client.query("REMOVE ACCESS IF EXISTS i753_auth ON DATABASE; REMOVE TABLE IF EXISTS I753IntUser;")
        await client.query("""
            DEFINE TABLE I753IntUser SCHEMAFULL;
            DEFINE FIELD email ON I753IntUser TYPE string;
            DEFINE FIELD password ON I753IntUser TYPE string;
            DEFINE ACCESS i753_auth ON DATABASE TYPE RECORD
                SIGNUP (CREATE I753IntUser SET
                    email = $email,
                    password = crypto::argon2::generate($password)
                )
                SIGNIN (SELECT * FROM I753IntUser WHERE
                    email = $email AND
                    crypto::argon2::compare(password, $password)
                )
                WITH REFRESH
                DURATION FOR TOKEN 1h, FOR SESSION 24h;
        """)
        yield
        client = await surreal_orm.SurrealDBConnectionManager.reconnect()
        if client is not None:
            await client.query("REMOVE ACCESS IF EXISTS i753_auth ON DATABASE; REMOVE TABLE IF EXISTS I753IntUser;")

    async def test_the_refresh_token_passed_in_is_refused_after_a_refresh(self) -> None:
        signed_up = await I753IntUser.signup(email="i753@example.com", password="secret753")
        assert signed_up.refresh_token

        refreshed = await I753IntUser.refresh_access_token(signed_up.refresh_token)
        assert refreshed.refresh_token
        assert refreshed.refresh_token != signed_up.refresh_token

        with pytest.raises(SurrealDbError, match="^Token refresh failed: "):
            await I753IntUser.refresh_access_token(signed_up.refresh_token)

        # The rotated one still works.
        again = await I753IntUser.refresh_access_token(refreshed.refresh_token)
        assert again.user.email == "i753@example.com"


@pytest.mark.integration
class TestI753CachedPrefetch:
    @pytest.fixture(autouse=True)
    async def _data(self) -> AsyncGenerator[None, None]:
        QueryCache.clear()
        client = await surreal_orm.SurrealDBConnectionManager.reconnect()
        assert client is not None
        await client.query(
            "REMOVE TABLE IF EXISTS i753_int_authors; REMOVE TABLE IF EXISTS i753_int_books;"
            "REMOVE TABLE IF EXISTS i753_int_wrote;"
        )
        await client.query(
            "CREATE i753_int_authors:ann SET name = 'Ann';"
            "CREATE i753_int_books:b1 SET title = 'Dune';"
            "RELATE i753_int_authors:ann->i753_int_wrote->i753_int_books:b1;"
        )
        yield
        QueryCache.clear()

    @staticmethod
    async def _titles() -> list[str]:
        authors = await I753IntAuthor.objects().prefetch_related("i753_int_wrote").cache(ttl=60).exec()
        return [node["out"]["title"] for author in authors for node in author.i753_int_wrote]

    async def test_a_save_of_a_prefetched_record_drops_the_cached_read(self) -> None:
        assert await self._titles() == ["Dune"]
        assert await self._titles() == ["Dune"]  # served from the cache

        book = await I753IntBook.objects().get("b1")
        book.title = "Dune Messiah"
        await book.save()

        assert await self._titles() == ["Dune Messiah"]

    async def test_a_relate_drops_the_cached_read(self) -> None:
        assert await self._titles() == ["Dune"]
        client = await surreal_orm.SurrealDBConnectionManager.get_client()
        await client.query("CREATE i753_int_books:b2 SET title = 'Emma';")
        author = await I753IntAuthor.objects().get("ann")
        book = await I753IntBook.objects().get("b2")
        await author.relate("i753_int_wrote", book)

        assert sorted(await self._titles()) == ["Dune", "Emma"]
