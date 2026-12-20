"""
Unit tests for #751: the cache key of a ``.cache()`` read covers the
querysets of its ``Prefetch`` entries.

The key used to carry ``relation:to_attr`` only, so two cached reads that
differed only by a ``Prefetch(..., queryset=...)`` shared one entry and the
second was served the related records of the first. The key is captured where
``exec()`` looks it up, so no query is sent.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest

from src.surreal_orm.cache import QueryCache
from src.surreal_orm.model_base import BaseSurrealModel, SurrealConfigDict
from src.surreal_orm.prefetch import Prefetch
from src.surreal_orm.q import Q
from src.surreal_orm.query_set import QuerySet
from surreal_sdk.protocol.cbor import RecordId


class I751Author(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="i751_authors")
    id: str | None = None
    name: str = ""


class I751Wrote(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="i751_wrote")
    id: str | None = None
    kind: str = ""
    year: int = 0
    note: Any = None


class _KeyCaptured(Exception):
    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


def _raise_key(key: str) -> None:
    raise _KeyCaptured(key)


@pytest.fixture(autouse=True)
def _clean_cache() -> Iterator[None]:
    QueryCache.clear()
    yield
    QueryCache.clear()


async def _key(qs: QuerySet[Any]) -> str:
    """The key ``exec()`` looks up for *qs*; nothing is sent."""
    with patch.object(QueryCache, "get", side_effect=_raise_key):
        with pytest.raises(_KeyCaptured) as captured:
            await qs.cache(ttl=60).exec()
    return captured.value.key


def _authors(*prefetch: str | Prefetch) -> QuerySet[Any]:
    return I751Author.objects().prefetch_related(*prefetch)


def _wrote(qs: QuerySet[Any], to_attr: str = "books") -> QuerySet[Any]:
    return _authors(Prefetch("i751_wrote", queryset=qs, to_attr=to_attr))


class TestI751PrefetchQuerysetInKey:
    async def test_a_different_filter_value_gives_another_key(self) -> None:
        novel = await _key(_wrote(I751Wrote.objects().filter(kind="novel")))
        essay = await _key(_wrote(I751Wrote.objects().filter(kind="essay")))
        assert novel != essay

    async def test_a_filter_against_no_filter_gives_another_key(self) -> None:
        filtered = await _key(_wrote(I751Wrote.objects().filter(kind="novel")))
        unfiltered = await _key(_wrote(I751Wrote.objects()))
        assert filtered != unfiltered

    async def test_a_different_filter_field_gives_another_key(self) -> None:
        by_kind = await _key(_wrote(I751Wrote.objects().filter(kind="x")))
        by_note = await _key(_wrote(I751Wrote.objects().filter(note="x")))
        assert by_kind != by_note

    async def test_a_different_q_filter_gives_another_key(self) -> None:
        either = await _key(_wrote(I751Wrote.objects().filter(Q(kind="novel") | Q(kind="essay"))))
        both = await _key(_wrote(I751Wrote.objects().filter(Q(kind="novel") & Q(kind="essay"))))
        negated = await _key(_wrote(I751Wrote.objects().filter(~Q(kind="novel"))))
        assert len({either, both, negated}) == 3

    async def test_a_different_declared_variable_value_gives_another_key(self) -> None:
        novel = await _key(_wrote(I751Wrote.objects().filter(kind="$k").variables(k="novel")))
        essay = await _key(_wrote(I751Wrote.objects().filter(kind="$k").variables(k="essay")))
        assert novel != essay

    async def test_a_different_ordering_limit_or_offset_gives_another_key(self) -> None:
        keys = {
            await _key(_wrote(I751Wrote.objects())),
            await _key(_wrote(I751Wrote.objects().order_by("year"))),
            await _key(_wrote(I751Wrote.objects().order_by("-year"))),
            await _key(_wrote(I751Wrote.objects().limit(1))),
            await _key(_wrote(I751Wrote.objects().limit(2))),
            await _key(_wrote(I751Wrote.objects().offset(1))),
        }
        assert len(keys) == 6

    async def test_the_same_queryset_built_twice_gives_the_same_key(self) -> None:
        def build() -> QuerySet[Any]:
            inner = (
                I751Wrote.objects()
                .filter(Q(kind="novel") | Q(year__gte="$y"), note__isnull=False)
                .variables(y=1990)
                .order_by("-year")
                .limit(3)
            )
            return _wrote(inner)

        assert await _key(build()) == await _key(build())

    async def test_one_queryset_keyed_twice_gives_the_same_key(self) -> None:
        # The fingerprint renders the filters with a fresh $_fN counter, as the
        # prefetch query does, so rendering does not move the key.
        qs = _wrote(I751Wrote.objects().filter(kind="novel", year__gt=2000))
        assert await _key(qs) == await _key(qs)

    async def test_the_position_of_the_queryset_counts(self) -> None:
        first = await _key(
            _authors(
                Prefetch("i751_wrote", queryset=I751Wrote.objects().filter(kind="novel"), to_attr="a"),
                Prefetch("i751_wrote", to_attr="b"),
            )
        )
        second = await _key(
            _authors(
                Prefetch("i751_wrote", to_attr="a"),
                Prefetch("i751_wrote", queryset=I751Wrote.objects().filter(kind="novel"), to_attr="b"),
            )
        )
        assert first != second


class TestI751ValuesThatPrintAlike:
    """Values ``str()`` writes the same way are told apart (``json`` ``default=str``)."""

    @pytest.mark.parametrize(
        ("left", "right"),
        [
            ("i751_x:1", RecordId("i751_x", "1")),
            (RecordId("i751_x", 1), RecordId("i751_x", "1")),
            (Decimal("1"), "1"),
            (Decimal("1"), 1),
            (datetime(2026, 1, 1, tzinfo=UTC), str(datetime(2026, 1, 1, tzinfo=UTC))),
            ((1, 2), [1, 2]),
            (["list", [1]], [1]),
            (True, 1),
            (1, 1.0),
            ({"a": 1}, [["a", 1]]),
        ],
    )
    async def test_two_values_get_two_keys(self, left: Any, right: Any) -> None:
        left_key = await _key(_wrote(I751Wrote.objects().filter(note=left)))
        right_key = await _key(_wrote(I751Wrote.objects().filter(note=right)))
        assert left_key != right_key


class TestI751UnchangedKeys:
    """A string prefetch and a ``Prefetch`` without a queryset keep their key."""

    @staticmethod
    def _previous_key(qs: QuerySet[Any], fingerprint: str) -> str:
        # The formula of every release before #751.
        query = qs._compile_query()
        return QueryCache.make_key(
            query,
            {**qs._variables, "_pfp": fingerprint},
            qs._model_table,
            connection=QueryCache._connection_identity(qs.model),
        )

    async def test_a_string_prefetch_keeps_its_key(self) -> None:
        qs = _authors("i751_wrote").filter(name="Ann")
        assert await _key(qs) == self._previous_key(qs, "i751_wrote")

    async def test_a_prefetch_without_queryset_keeps_its_key(self) -> None:
        qs = _authors(Prefetch("i751_wrote", to_attr="books"), "i751_other").filter(name="Ann")
        assert await _key(qs) == self._previous_key(qs, "i751_wrote:books|i751_other")

    async def test_no_prefetch_keeps_its_key(self) -> None:
        qs = I751Author.objects().filter(name="Ann")
        query = qs._compile_query()
        expected = QueryCache.make_key(
            query, qs._variables, qs._model_table, connection=QueryCache._connection_identity(qs.model)
        )
        assert await _key(qs) == expected


class TestI751SharedRendering:
    """The key and the prefetch query render the custom queryset the same way."""

    def test_prefetch_filter_renders_filters_and_declared_variables(self) -> None:
        inner = I751Wrote.objects().filter(kind="novel", year__gte="$y").variables(y=1990)
        where, variables = inner._prefetch_filter()
        assert where == " AND kind = $_f0 AND year >= $y"
        assert variables == {"_f0": "novel", "y": 1990}
        # Rendering again starts from $_f0 again.
        assert inner._prefetch_filter() == (where, variables)

    def test_prefetch_filter_without_filters_is_empty(self) -> None:
        assert I751Wrote.objects()._prefetch_filter() == ("", {})
