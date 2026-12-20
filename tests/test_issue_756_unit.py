"""
Unit tests for #756: the cache key of a ``.cache()`` read tells apart the
values of the main query that ``str()`` writes the same way.

``QueryCache.make_key()`` serialises the bindings with ``json.dumps(...,
default=str)``, so ``"t:1"``, ``RecordId("t", "1")`` and ``RecordId("t", 1)``
(or ``Decimal("1")`` and ``"1"``) gave one key, and the second read was served
the rows of the first. The key is captured where ``exec()`` looks it up, so no
query is sent.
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
from src.surreal_orm.query_set import QuerySet
from surreal_sdk.protocol.cbor import RecordId


class I756Item(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="i756_items")
    id: str | None = None
    name: str = ""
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


def _previous_key(qs: QuerySet[Any]) -> str:
    """The formula of every release before #756: the bindings as they are."""
    query = qs._compile_query()
    return QueryCache.make_key(
        query, dict(qs._variables), qs._model_table, connection=QueryCache._connection_identity(qs.model)
    )


# The pairs of ``TestI751ValuesThatPrintAlike``, on the main query this time.
_PRINT_ALIKE = [
    ("i756_x:1", RecordId("i756_x", "1")),
    (RecordId("i756_x", 1), RecordId("i756_x", "1")),
    (Decimal("1"), "1"),
    (Decimal("1"), 1),
    (datetime(2026, 1, 1, tzinfo=UTC), str(datetime(2026, 1, 1, tzinfo=UTC))),
    ((1, 2), [1, 2]),
    (["list", [1]], [1]),
    (True, 1),
    (1, 1.0),
    ({"a": 1}, [["a", 1]]),
]


class TestI756ValuesThatPrintAlike:
    """Values ``str()`` writes the same way get two keys."""

    @pytest.mark.parametrize(("left", "right"), _PRINT_ALIKE)
    async def test_a_filter_value_gets_its_own_key(self, left: Any, right: Any) -> None:
        left_key = await _key(I756Item.objects().filter(note=left))
        right_key = await _key(I756Item.objects().filter(note=right))
        assert left_key != right_key

    @pytest.mark.parametrize(("left", "right"), _PRINT_ALIKE)
    async def test_a_value_inside_a_list_gets_its_own_key(self, left: Any, right: Any) -> None:
        left_key = await _key(I756Item.objects().filter(note__in=[left]))
        right_key = await _key(I756Item.objects().filter(note__in=[right]))
        assert left_key != right_key

    async def test_a_declared_variable_gets_its_own_key(self) -> None:
        def build(value: Any) -> QuerySet[Any]:
            return I756Item.objects().filter(note="$target").variables(target=value)

        assert await _key(build("i756_x:1")) != await _key(build(RecordId("i756_x", "1")))


class TestI756SameValueSameKey:
    """A repeated read finds its entry."""

    @pytest.mark.parametrize("value", [right for _, right in _PRINT_ALIKE] + [left for left, _ in _PRINT_ALIKE])
    async def test_the_same_queryset_built_twice_gives_the_same_key(self, value: Any) -> None:
        assert await _key(I756Item.objects().filter(note=value)) == await _key(I756Item.objects().filter(note=value))

    async def test_one_queryset_compiled_twice_gives_the_same_key(self) -> None:
        qs = I756Item.objects().filter(note=RecordId("i756_x", 1), name="Ann").order_by("name").limit(5)
        first = await _key(qs)
        qs._compile_query()
        assert await _key(qs) == first

    async def test_an_equal_record_id_built_apart_gives_the_same_key(self) -> None:
        left = await _key(I756Item.objects().filter(note=RecordId("i756_x", "a")))
        right = await _key(I756Item.objects().filter(note=RecordId("i756_x", "a")))
        assert left == right


class TestI756PlainJsonValues:
    """``None``, ``bool``, ``int``, ``float`` and ``str`` keep the key they had."""

    @pytest.mark.parametrize("value", [None, True, False, 0, 1, -7, 1.5, "", "Ann", "i756_x:1"])
    async def test_a_plain_value_keeps_its_key(self, value: Any) -> None:
        qs = I756Item.objects().filter(note=value, name="Ann")
        assert await _key(qs) == _previous_key(qs)

    async def test_no_filter_keeps_its_key(self) -> None:
        qs = I756Item.objects()
        assert await _key(qs) == _previous_key(qs)

    async def test_true_and_one_stay_apart(self) -> None:
        assert await _key(I756Item.objects().filter(note=True)) != await _key(I756Item.objects().filter(note=1))


class TestI756MakeKeyUnchanged:
    """``QueryCache.make_key()`` itself still serialises with ``str()``."""

    def test_make_key_still_reads_unknown_values_through_str(self) -> None:
        left = QueryCache.make_key("q", {"_f0": "i756_x:1"}, "t")
        right = QueryCache.make_key("q", {"_f0": RecordId("i756_x", "1")}, "t")
        assert left == right
