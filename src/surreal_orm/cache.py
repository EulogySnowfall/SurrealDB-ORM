"""
Query cache for the ORM with TTL-based expiration and auto-invalidation.

``QueryCache`` is a class-level singleton that caches query results keyed by
a SHA-256 hash of the query string, variables, table name, and the identity of
the connection the query runs on (name, URL, namespace and database of its
``ConnectionConfig`` — never the credentials).  Two named connections pointing
at different databases therefore never share entries.

Writes made through the ORM drop the written table's entries:

- ``save()``, ``update()``, ``merge()`` and ``delete()`` on an instance, through
  the ``post_save``, ``post_update`` and ``post_delete`` signals (connected the
  first time ``configure()``, ``QuerySet.cache()`` or ``set()`` runs, so no
  ``configure()`` call is needed);
- ``atomic_append()``, ``atomic_remove()`` and ``atomic_set_add()``;
- ``QuerySet.bulk_update()``, ``bulk_delete()``, ``upsert()``,
  ``bulk_upsert()``, ``delete_table()`` and ``import_jsonl()``
  (``bulk_create()`` goes through ``save()``);
- the relation writes, which drop the edge or through table they write:
  ``relate()``, ``remove_relation()`` and ``remove_all_relations()`` on an
  instance, and ``add()``, ``remove()``, ``set()`` and ``clear()`` on a
  relation manager.

A write made with ``tx=`` (the instance writes, the relation writes and
``bulk_create(atomic=True)``) drops them when it is issued and again once the
transaction commits, so a read cached by another task before the commit is not
served afterwards; a rollback drops nothing more.

A ``.cache()`` read whose reply arrives after a drop of its table is not
stored: every drop moves the table's generation, the read captures it before
sending its query, and ``set()`` refuses an entry whose generation moved in
between.  The read still returns the reply it got; the next read queries the
database.

A read with ``prefetch_related()`` stores the prefetched rows with its own, so
its entry is also indexed under each prefetched table: the edge table and the
tables of the related records it read.  A drop of any of them removes the
entry, and one made while the read is in flight stops it from being stored.
A related record the edge points to but that did not exist when it was read
names no table, so creating it later is only seen through the TTL.

A write the server rejects (the method raises) may leave the entries in place;
a write that succeeds always drops them.  Anything else that writes behind the
ORM's back — ``raw_query()``, ``call_function()``, a ``DEFINE EVENT``, another
process — is not seen: call ``QueryCache.invalidate(Model)`` after it.

Reads are scoped by connection, but invalidation fails safe: a write drops the
written table's entries cached from *every* connection.  The location of a
cached entry is the raw URL/namespace/database of its connection, so one
database reached through two URL spellings (``http://host:8000`` and
``http://host:8000/``) is two buckets, and a ``save(tx=...)`` may not run on the
connection the model routes to.  Over-invalidating only costs a cache miss;
under-invalidating would serve stale rows.

Example::

    from surreal_orm import QueryCache

    # Configure the cache (call once at startup)
    QueryCache.configure(default_ttl=120, max_size=500)

    # Use .cache() on any QuerySet
    users = await User.objects().filter(role="admin").cache(ttl=60).exec()

    # Manual invalidation
    QueryCache.invalidate(User)

    # Disable cache globally
    QueryCache.configure(enabled=False)
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import time
from dataclasses import dataclass
from typing import Any

from surreal_sdk.transaction import BaseTransaction

logger = logging.getLogger(__name__)

ConnectionIdentity = tuple[str, str | None, str | None, str | None]
"""``(name, url, namespace, database)`` of the connection a query runs on."""

_Location = tuple[str | None, str | None, str | None]
"""``(url, namespace, database)``: where the data lives, whatever the name."""

_NO_LOCATION: _Location = (None, None, None)


@dataclass(slots=True)
class _CacheEntry:
    """A single cached query result with expiration timestamp."""

    data: Any
    table: str
    expires_at: float
    location: _Location = _NO_LOCATION
    # Other tables the entry is indexed under (a prefetching read's edge and
    # target tables): a drop of any of them removes it.
    other_tables: tuple[str, ...] = ()


class QueryCache:
    """
    Global query cache with TTL, FIFO eviction, and signal-based invalidation.

    This is a class-level singleton — all configuration and state is stored as
    class attributes.  Call ``configure()`` once at startup to set defaults.
    """

    # ── Configuration ────────────────────────────────────────────────────

    _default_ttl: int = 60  # seconds
    _max_size: int = 1000
    _enabled: bool = True

    # ── State ────────────────────────────────────────────────────────────

    _cache: dict[str, _CacheEntry] = {}
    _table_keys: dict[tuple[_Location, str], set[str]] = {}  # (location, table) → cache keys
    _signals_connected: bool = False
    # Generations: a clock bumped by every drop.  A table's generation is the
    # clock value of its last drop (``_invalidate_table()``), or of the last
    # ``clear()`` when that is later.  Never reset, so a capture taken before a
    # drop never compares equal after it.
    _generation_clock: int = 0
    _table_generations: dict[str, int] = {}
    _cleared_at: int = 0
    _COMMIT_KEY = "surreal_orm.cache.invalidate"  # namespaces the per-transaction commit callbacks

    # ── Public API ───────────────────────────────────────────────────────

    @classmethod
    def configure(
        cls,
        *,
        default_ttl: int = 60,
        max_size: int = 1000,
        enabled: bool = True,
    ) -> None:
        """
        Configure global cache settings.

        Also connects the invalidation handlers to the model signals, as
        ``set()`` and ``QuerySet.cache()`` do; calling ``configure()`` is not
        required for invalidation.  Calling
        ``configure()`` again updates settings without clearing the cache.

        Args:
            default_ttl: Default time-to-live in seconds for cache entries.
            max_size: Maximum number of cached entries (FIFO eviction).
            enabled: Whether the cache is active.
        """
        cls._default_ttl = default_ttl
        cls._max_size = max_size
        cls._enabled = enabled
        cls._connect_signals()

    @classmethod
    def make_key(
        cls,
        query: str,
        variables: dict[str, Any],
        table: str,
        *,
        connection: ConnectionIdentity | None = None,
    ) -> str:
        """
        Build a deterministic cache key from the query, variables, and table.

        Args:
            query: The compiled SurrealQL query string.
            variables: The parameterized variable bindings.
            table: The table name.
            connection: Identity of the connection the query runs on, as
                returned by ``_connection_identity()``.  ``QuerySet.cache()``
                always passes it, so the same query on two databases gets two
                keys.  Omitted, the key depends on the query alone.

        Returns:
            A hex SHA-256 digest.
        """
        body: dict[str, Any] = {"q": query, "v": variables, "t": table}
        if connection is not None:
            body["c"] = list(connection)
        payload = json.dumps(body, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode()).hexdigest()

    @classmethod
    def get(cls, key: str) -> Any | None:
        """
        Retrieve a cached result by key.

        Returns ``None`` if the cache is disabled, the key is missing, or
        the entry has expired (expired entries are removed on access).

        A deep copy of the stored data is returned so that callers cannot
        accidentally mutate the cached value.
        """
        if not cls._enabled:
            return None
        entry = cls._cache.get(key)
        if entry is None:
            return None
        if time.monotonic() > entry.expires_at:
            cls._remove_key(key)
            return None
        return copy.deepcopy(entry.data)

    @classmethod
    def set(
        cls,
        key: str,
        data: Any,
        table: str,
        ttl: int | None = None,
        *,
        connection: ConnectionIdentity | None = None,
        generations: dict[str, int] | None = None,
    ) -> None:
        """
        Store a query result in the cache.

        Args:
            key: The cache key (from ``make_key``).
            data: The query result to cache.
            table: The table name (used for targeted invalidation).
            ttl: Time-to-live in seconds.  Defaults to ``_default_ttl``.
            connection: Identity of the connection the result came from.  It
                only scopes reads (the entry is served to queries on that
                connection); a write through *any* connection drops every entry
                of the table, whatever identity it was stored with.  Should be
                the identity passed to ``make_key``.
            generations: The table generations captured with
                ``_capture_generations()`` (or ``_capture_generations_since()``)
                before the query was sent.  When any of them has moved since (a
                write or ``invalidate()`` dropped that table while the query was
                in flight), nothing is stored: the result may predate the
                write.  The entry is indexed under each of these tables as well
                as *table*, so a later drop of any of them removes it.
                Omitted, the result is stored unconditionally.
        """
        # The invalidation handlers must be in place before anything is cached,
        # whether or not configure() was ever called.
        cls._connect_signals()
        if not cls._enabled:
            return
        if generations is not None and generations != cls._capture_generations(*generations):
            return

        # Re-setting an existing key must not leave it indexed under a stale bucket.
        cls._remove_key(key)

        # Evict oldest entries if at capacity
        while len(cls._cache) >= cls._max_size:
            cls._evict_oldest()

        location = _location_of(connection)
        expires_at = time.monotonic() + (ttl if ttl is not None else cls._default_ttl)
        other_tables = tuple(t for t in (generations or {}) if t != table)
        cls._cache[key] = _CacheEntry(
            data=copy.deepcopy(data),
            table=table,
            expires_at=expires_at,
            location=location,
            other_tables=other_tables,
        )
        for indexed in (table, *other_tables):
            cls._table_keys.setdefault((location, indexed), set()).add(key)

    @classmethod
    def invalidate(cls, model: Any) -> int:
        """
        Remove all cached entries for a model's table, on every connection.

        Args:
            model: The model class whose table entries should be cleared.

        Returns:
            The number of entries removed.
        """
        return cls._invalidate_table(model.get_table_name())

    @classmethod
    def clear(cls) -> None:
        """Remove all entries from the cache."""
        cls._cache.clear()
        cls._table_keys.clear()
        cls._cleared_at = cls._next_generation()

    @classmethod
    def stats(cls) -> dict[str, Any]:
        """
        Return cache statistics.

        Returns:
            Dict with ``entries``, ``tables``, ``max_size``, ``default_ttl``,
            and ``enabled``.
        """
        return {
            "entries": len(cls._cache),
            "tables": len({table for _, table in cls._table_keys}),
            "max_size": cls._max_size,
            "default_ttl": cls._default_ttl,
            "enabled": cls._enabled,
        }

    # ── Internal ─────────────────────────────────────────────────────────

    @staticmethod
    def _connection_identity(model: Any) -> ConnectionIdentity:
        """
        Resolve the identity of the connection *model* queries run on now.

        Follows ``model.get_connection_name()`` (``using()`` override, then the
        model's ``connection`` config, then ``"default"``) and reads the URL,
        namespace and database of that name's ``ConnectionConfig``.  The
        credentials are deliberately left out of the identity.  A name with no
        registered config resolves to ``(name, None, None, None)``.
        """
        from .connection_manager import SurrealDBConnectionManager

        name: str = model.get_connection_name()
        config = SurrealDBConnectionManager.get_config(name)
        if config is None:
            return (name, None, None, None)
        return (name, config.url, config.namespace, config.database)

    @classmethod
    def _next_generation(cls) -> int:
        cls._generation_clock += 1
        return cls._generation_clock

    @classmethod
    def _capture_generations(cls, *tables: str) -> dict[str, int]:
        """Return the current generation of each of *tables*.

        A read that caches its result calls this before sending its query and
        passes the result to ``set()``, which stores nothing if a table was
        dropped (``_invalidate_table()`` or ``clear()``) in between.
        """
        return {table: max(cls._table_generations.get(table, 0), cls._cleared_at) for table in tables}

    @classmethod
    def _current_generation(cls) -> int:
        """Return the generation clock now, for ``_capture_generations_since()``.

        A read that learns which tables it depends on only from its replies
        (the related records of a prefetch) calls this before sending its first
        query.
        """
        return cls._generation_clock

    @classmethod
    def _capture_generations_since(cls, clock: int, *tables: str) -> dict[str, int]:
        """Return generations for *tables* that ``set()`` refuses if one was dropped after *clock*.

        *clock* comes from ``_current_generation()``.  A generation is the clock
        value of the table's last drop, so a table not dropped since then has a
        generation at or below *clock* and is returned as it is now; one
        dropped since then is returned as *clock*, which no longer matches.
        Equivalent to having called ``_capture_generations(*tables)`` when
        *clock* was read.
        """
        return {table: min(generation, clock) for table, generation in cls._capture_generations(*tables).items()}

    @classmethod
    def _invalidate_table(cls, table: str) -> int:
        """Remove every cached entry of *table*, on every connection.

        Keyed by table name rather than model, for writes to a table that may
        have no model (a relation's edge table, a many-to-many through table).
        Also moves the table's generation, so a read of *table* already in
        flight does not store its reply (see ``set()``).

        Returns:
            The number of entries removed.
        """
        cls._table_generations[table] = cls._next_generation()
        removed = 0
        for bucket in [b for b in cls._table_keys if b[1] == table]:
            removed += cls._drop_bucket(bucket)
        return removed

    @classmethod
    def _invalidate_table_for_write(cls, table: str, tx: Any = None) -> None:
        """Drop *table*'s entries now and, for a ``tx=`` write, again at commit.

        Called once a write to *table* is sent, or queued on *tx*: by the model
        signal handlers (through ``_invalidate_for_write()``) and by the
        relation writes (``relate()``, ``remove_relation()``,
        ``remove_all_relations()``), which fire no signal and write an edge
        table that often has no model.

        A ``tx=`` write is issued before the transaction commits, while other
        sessions still read the previous rows: a ``.cache()`` read from another
        task in that window stores them, so the table is dropped a second time
        once the transaction has committed. Nothing more happens on a rollback
        or a failed commit (nothing was written). One callback per table and
        transaction, keyed ``(_COMMIT_KEY, table)``; it holds the table name
        only, never the transaction, the model or the instance.
        """
        cls._invalidate_table(table)
        if isinstance(tx, BaseTransaction):
            tx._call_on_commit((cls._COMMIT_KEY, table), lambda: cls._invalidate_table(table))

    @classmethod
    def _drop_bucket(cls, bucket: tuple[_Location, str]) -> int:
        keys = cls._table_keys.pop(bucket, set())
        for key in keys:
            # Through _remove_key(): an entry indexed under several tables
            # leaves their buckets too.
            cls._remove_key(key)
        return len(keys)

    @classmethod
    def _remove_key(cls, key: str) -> None:
        entry = cls._cache.pop(key, None)
        if entry is not None:
            for table in (entry.table, *entry.other_tables):
                bucket = (entry.location, table)
                table_keys = cls._table_keys.get(bucket)
                if table_keys is not None:
                    table_keys.discard(key)
                    if not table_keys:
                        cls._table_keys.pop(bucket, None)

    @classmethod
    def _evict_oldest(cls) -> None:
        """Evict the oldest cache entry based on insertion order (FIFO)."""
        if not cls._cache:
            return
        # dict preserves insertion order in Python 3.7+
        oldest_key = next(iter(cls._cache))
        cls._remove_key(oldest_key)

    @classmethod
    def _invalidate_for_write(cls, model: Any, tx: Any) -> None:
        """Drop *model*'s table now and, for a ``tx=`` write, again at commit.

        A ``tx=`` write fires its signal before the transaction commits; see
        ``_invalidate_table_for_write()``, which this delegates to.
        """
        cls._invalidate_table_for_write(model.get_table_name(), tx)

    @classmethod
    def _connect_signals(cls) -> None:
        """Connect the auto-invalidation handlers to the ORM signals, once.

        Idempotent through ``_signals_connected``: called by ``configure()``,
        ``set()`` and ``QuerySet.cache()``.
        """
        if cls._signals_connected:
            return

        from .signals import SignalHandler, post_delete, post_save, post_update

        # A write drops the table in every bucket, never only the writer's:
        # the writer's location cannot be trusted to name the database (URL
        # spellings differ, and a ``tx=`` write runs on the transaction's client
        # whatever ``using()`` or the model's ``connection`` says).

        async def _invalidate_on_save(sender: type, **kwargs: Any) -> None:
            cls._invalidate_for_write(sender, kwargs.get("tx"))

        async def _invalidate_on_delete(sender: type, **kwargs: Any) -> None:
            cls._invalidate_for_write(sender, kwargs.get("tx"))

        async def _invalidate_on_update(sender: type, **kwargs: Any) -> None:
            cls._invalidate_for_write(sender, kwargs.get("tx"))

        _on_save: SignalHandler = _invalidate_on_save
        _on_delete: SignalHandler = _invalidate_on_delete
        _on_update: SignalHandler = _invalidate_on_update

        post_save.connect()(_on_save)
        post_delete.connect()(_on_delete)
        post_update.connect()(_on_update)

        cls._signals_connected = True


def _location_of(connection: ConnectionIdentity | None) -> _Location:
    """Drop the name: every name pointing at one database shares a bucket."""
    if connection is None:
        return _NO_LOCATION
    _, url, namespace, database = connection
    return (url, namespace, database)


__all__ = ["QueryCache"]
