# SurrealDB-ORM

![Python](https://img.shields.io/badge/python-3.12%2B-blue)
![CI](https://github.com/EulogySnowfall/SurrealDB-ORM/actions/workflows/ci.yml/badge.svg)
[![codecov](https://codecov.io/gh/EulogySnowfall/SurrealDB-ORM/graph/badge.svg?token=XUONTG2M6Z)](https://codecov.io/gh/EulogySnowfall/SurrealDB-ORM)
![GitHub License](https://img.shields.io/github/license/EulogySnowfall/SurrealDB-ORM)

> ## ⚠️ 0.40.0 — `main` now targets SurrealDB **4.x** (floor 4.0)
>
> **SurrealDB 3.x users: stay on 0.39.x**, released from the permanent `v3` branch (bug and security fixes only).
> Before moving a database to SurrealDB 4.x, read [Upgrading to SurrealDB 4](docs/upgrading-to-surrealdb-4.md).
> Install the version matching your server:
>
> | Your SurrealDB | Install |
> | -------------- | ------- |
> | **4.x** (floor 4.0) | `pip install surrealdb-orm` (0.40.x and later) |
> | 3.2.x – 3.3.x | `pip install "surrealdb-orm<0.40"` (0.39.x, `v3` branch) |
> | 3.0 – 3.1 | `pip install "surrealdb-orm<0.32"` |
> | 2.x | [SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite) — the `v2` branch (`0.21.x`) is no longer maintained from 0.39.0; its last release is 0.21.62 |
>
> 0.40.0 also changes a few behaviours: `first()` without `order_by()` orders by `id`, a `CreateIndex` combining
> index kinds is refused, and a compatibility-level-4 refusal raises `SchemaChangeRefusedError`. See
> [What's New in 0.40.0](#whats-new-in-0400) and [CHANGELOG.md](CHANGELOG.md).
>
> This is a Beta — core APIs are stabilizing. Feedback welcome!

**SurrealDB-ORM** is a Django-style ORM for [SurrealDB](https://surrealdb.com/) with async support, Pydantic validation, and JWT authentication.

**Includes a custom SDK (`surreal_sdk`)** - Zero dependency on the official `surrealdb` package!

## Branch Strategy

| Branch | SurrealDB  | ORM Version | Status                                                     |
| ------ | ---------- | ----------- | ---------------------------------------------------------- |
| `main` | **4.0.2**  | 0.40.x      | Active development (SurrealDB 4.x)                         |
| `v3`   | **3.3.5**  | 0.39.x      | SurrealDB 3.x — bug and security fixes only                |
| `v2`   | **2.7.0**  | 0.21.x      | Ended at 0.21.62 — use [SurrealDB-ORM-lite][lite]          |

[lite]: https://github.com/EulogySnowfall/SurrealDB-ORM-lite

**SurrealDB 3.x:** the 0.39.x series is released from the permanent `v3` branch (from 0.39.10), which receives bug and
security fixes only, until SurrealDB-ORM-lite covers 3.x. The `v2` line (SurrealDB 2.x) is no longer maintained from
0.39.0; 0.21.62 is its last release.

---

## What's New in 0.40.4

**Patch release — the main query's cache key** ([#756](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/756)).
No new public API, pin (4.0.2) and floor (4.0) unchanged:

- **Cache:** a `.cache()` read is keyed by the exact values bound in its main query, so two cached reads that differ
  only by values that print alike (`"t:1"`, `RecordId("t", "1")` and `RecordId("t", 1)`, or `Decimal("1")` and
  `"1"`) no longer share one entry and return each other's rows.
- **Behaviour change:** reads whose bindings hold anything other than a plain `None`, `bool`, `int`, `float` or `str`
  (a `RecordId`, `Decimal`, `datetime`, enum member, list, tuple or dict) get a new key once; the cache is in process
  memory, so the first such read after the upgrade is a cache miss.

See [CHANGELOG.md](CHANGELOG.md) for the known limitations.

## What's New in 0.40.3

**Patch release — the `Prefetch` cache key** ([#751](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/751)).
No new public API, pin (4.0.2) and floor (4.0) unchanged:

- **Cache:** a `.cache()` read with `prefetch_related()` is keyed by its `Prefetch` querysets too (filters,
  `.variables()` values, ordering, limit, offset), so two cached reads that differ only by a
  `Prefetch(..., queryset=...)` no longer share one entry and return each other's related records. A plain string
  prefetch or a `Prefetch` without a queryset keeps the key it had.

See [CHANGELOG.md](CHANGELOG.md) for the known limitations.

## What's New in 0.40.2

**Patch release — the 0.40.1 review follow-ups** ([#743](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/743)).
No new public API, pin (4.0.2) and floor (4.0) unchanged:

- **Live queries:** `WebSocketConnection.close()` forgets the live subscriptions even when it is cancelled or its
  cleanup raises, and `kill()` removes the callback before sending its request, so no notification reaches it while
  the request is in flight.
- **Cache:** a `.cache()` read with `prefetch_related()` is tied to every table it read (model, edge and target
  tables): a write to any of them drops the entry, so prefetched rows no longer stay stale until the TTL.
- **Auth:** both session-read failures after an accepted `refresh_access_token()` say to sign in again.

See [CHANGELOG.md](CHANGELOG.md) for the behaviour changes and the known limitations.

## What's New in 0.40.1

**Patch release — review follow-ups, two contributed fixes and the SurrealDB 4.0.2 pin.** No new public API, floor
unchanged (4.0); the same four fixes shipped on the 0.39.x line (`v3`) in 0.39.11 and 0.39.12:

- **`HTTPConnection.import_database()`** (and `restore_database()`, the CLI `restore`) reports the server's `403` /
  `401` for a large dump instead of a closed connection (`code=None`): it checks the import rights first with a
  `POST /import` whose body is only `OPTION IMPORT;`, and does not send the dump when refused
  ([#690](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/690), contributed by `txltedxgod` in #719).
- **Auth:** `validate_token_local()`, `validate_token()` and `authenticate_token()` recognise the model's own records
  when its table name needs escaping (`` `staff:1`:a ``)
  ([#680](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/680), contributed by `txltedxgod` in #718).
  `refresh_access_token()` says `Token refresh succeeded but the session record could not be read` when only the
  `$auth` read failed ([#664](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/664)).
- **Live queries:** a failed re-creation after a reconnect is logged as a `WARNING`, `kill()` drops the callback even
  when its request fails, and `close()` forgets the connection's live subscriptions: after `close()` then `connect()`,
  subscribe again ([#652](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/652)).
- **Cache:** a `.cache()` read whose reply arrives after a write of its table no longer stores that reply
  ([#664](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/664)).
- **SurrealDB pin 4.0.2** ([#725](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/725)); the setup notebooks
  name the v4.0.2 image.

See [CHANGELOG.md](CHANGELOG.md) for the behaviour changes and the known limitations.

## What's New in 0.40.0

**Minor release — SurrealDB 4.x on `main`** (roadmap v0.40.0,
[#581](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/581)). Pin 4.0.1, floor 4.0. A migration release with
little new API; SurrealDB 3.x users stay on 0.39.x. Read
[Upgrading to SurrealDB 4](docs/upgrading-to-surrealdb-4.md) before upgrading the server:

- **SurrealDB 4.x support**: CI, the compose file, the version monitor and the pre-release canary follow the 4.x line.
  Start SurrealDB 4.x **without** `--allow-experimental=files`: file storage is stable on 4.x, and the 4.x server
  refuses the flag ([#582](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/582),
  [#590](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/590)).
- **`first()` orders by `id`** when no `order_by()` is given, because SurrealDB 4.x does not fix the row order without
  `ORDER BY` ([#583](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/583)). Relation managers' `first()` is
  unchanged and unordered; `limit()` / `offset()` need `order_by()` for stable pages.
- **Compatibility level 4**: a field change SurrealDB 4.x refuses on a populated SCHEMAFULL table raises the new
  `SchemaChangeRefusedError` (`table`, `field`, `level`, `reason`), a `MigrationStatementError` subclass that points to
  `MIGRATE EXISTING ROWS`. `SchemaState.compatibility` reports the database's level. `rollback()` now raises the
  statement's own error instead of a wrapping `RuntimeError`, on every server
  ([#584](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/584)).
- **Migrations**: `CreateIndex` refuses an index combining UNIQUE, FULLTEXT and HNSW kinds, and `migrate()` /
  `upgrade()` check every pending operation before sending anything
  ([#585](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/585)). `DefineBucket` / `AlterBucket` with
  `backend=None` render `BACKEND 'global://'`, as 4.x requires; `FileInfo.etag` reports the backend's entity tag
  ([#586](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/586)).
- **`NamedTuple` values** are encoded as CBOR arrays and inlined as JSON arrays by `raw_query(inline_dicts=True)`,
  instead of raising `TypeError` (or silently changing the value when every field has a default)
  ([#661](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/661),
  [#693](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/693); contributed by `txltedxgod`).
- Server-side differences (BM25 scores, `[$]` on a non-array value, bearer keys to re-issue, element sub-fields,
  `TYPE RELATION` on a populated table) are listed in the upgrade guide and the CHANGELOG.

See [CHANGELOG.md](CHANGELOG.md) for the full notes, the upgrade steps and the known limitations.

## What's New in 0.39.10

**Patch release — the first from the `v3` branch** (SurrealDB 3.x, bug and security fixes only). One fix, no new public
API, SurrealDB pin unchanged (3.3.5):

- **`raw_query(..., inline_dicts=True)` inlines a `NamedTuple` as a JSON array**
  ([#693](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/693), contributed by `txltedxgod` in #696). It used
  to raise `TypeError` for a `NamedTuple` with required fields and to produce a different value when every field has a
  default. Plain tuples and lists are unchanged. Binding a `NamedTuple` through the CBOR encoder (query parameters,
  record content) still raises `TypeError` on 0.39.x ([#661](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/661),
  fixed in 0.40.0).
- **Dev-only:** the lock file resolves `tornado` 6.6.1 (GHSA-5cjw-f85j-cv6r); not a runtime dependency.
- **Release chain:** `v3`'s `tag-release.yml` accepts only a `0.39.Z` subject and fails when the tag already exists.

## What's New in 0.39.9

**Patch release — review follow-ups across the ORM and the SDK** (six fixes: #380, #402, #681, #421, #436, #409). No
new public API, SurrealDB pin unchanged (3.3.5):

- **`merge()` writes an aliased field under its alias** (`Field(alias="first-name")`), like `save()` and `update()`,
  with or without `tx=` and on the `SurrealFunc` path; `refresh()` reads it back from the alias column
  ([#681](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/681)). Giving a field under both its name and its alias
  in one call raises `ValueError`, and the update signals' `update_fields` carry the alias. Records merged before may
  hold a stray column named after the field: see the CHANGELOG for the repair `UPDATE`.
- **Concurrent transient `401`s on one `HTTPConnection` share one re-mint** instead of each sending its own `/signin`
  ([#409](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/409)).
- **`HTTPTransaction.commit()` and the change-feed reader** treat "not executed due to a cancelled transaction" as part
  of the cascade, so the failing statement is always the one reported
  ([#402](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/402)).
- **Migrations:** a server-reported block `DEFAULT` is written as `_surreal_func_from_server('...')` so the generated
  file imports, and the legacy-default `DeprecationWarning` names its field. **Auth:** `validate_token()` /
  `authenticate_token()` reject a token of another access, namespace or database without a server round trip
  ([#421](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/421)).
- **Graph:** a `⟨…⟩` key in an `edge_filter` on `in` / `out` raises `ValueError`, and a non-model
  `get_shortest_path()` target raises `TypeError`, before any query
  ([#436](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/436)). A hand-built `Q` child is reported by the field
  or lookup the caller wrote ([#380](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/380)).

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.39.8

**Patch release — `validate_token_local()` applies the model-table check**
([#375](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/375)). ORM only, no new public API, SurrealDB pin
unchanged (3.3.5):

- `validate_token_local()` now returns `None` when the token's `ID` claim is in another table (including a table whose
  name only starts with the model's), as `validate_token()` and `authenticate_token()` have done since 0.35.1. It still
  does not verify the signature or the `AC` / `NS` / `DB` claims (trusted backend only).
- **Behaviour change:** call it on the user model whose table issued the token. Called on another model it returns
  `None` where it used to return the id; called on the bare `AuthenticatedUserMixin` it returns `None` for every token.

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.39.7

**Patch release — one reading of a `table:id` reference on every SDK path**
([#324](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/324)). SDK only, no new public API, SurrealDB pin
unchanged (3.3.5):

- The `HTTPConnection` / `WebSocketConnection` record methods (`select`, `create`, `update`, `upsert`, `merge`, `patch`,
  `delete`, `relate`), and so `WebSocketTransaction`, now read a `table:id` reference as `HTTPTransaction` does: `t:1`
  and `t:-5` are integer IDs (signed 64-bit range), `t:05` is the integer 5 (leading zeros dropped, as SurrealQL does),
  and `t:⟨a b⟩` / ``t:`a b` `` are the string ID `"a b"`. A `RecordId` argument is now sent as is instead of raising
  `TypeError`. `HTTPTransaction` now reads `t:05` / `t:-05` as the integers 5 / -5 too, under both protocols.
- **Behaviour change (CBOR, the default):** `conn.select("t:1")` targets the integer ID 1, where it used to target the
  string ID `"1"`; a malformed reference raises `ValueError` before any request; `t:rand()` / `t:ulid()` / `t:uuid()`
  given to a connection method raises `ValueError` instead of storing the literal text as the ID. To address a
  digit-only string ID, write it delimited (``t:`123` ``) or pass a `RecordId`; the ORM already does.
- `docs/sdk.md` has a new "Record references" section.

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.39.6

**Patch release — relation writes drop the edge table's cached entries**
([#465](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/465)). ORM only, no new public API, no query text change,
SurrealDB pin unchanged (3.3.5):

- `relate()`, `remove_relation()`, `remove_all_relations()` and a relation manager's `add()`, `remove()`, `set()` and
  `clear()` now drop the `QuerySet.cache()` entries of the edge or through table they write, so a model mapped to that
  table is read again instead of serving the rows from before the write until the TTL. With `tx=` (`relate()`,
  `remove_relation()`, `remove_all_relations()`), the entries are dropped when the write is queued and again once the
  transaction commits.
- **Behaviour change:** a relation write that raises after a statement was sent still drops the tables it targets (more
  cache misses, never stale rows). A manual `QueryCache.invalidate(EdgeModel)` after relation writes is no longer
  needed.
- **Known limitation:** the server's own cascades (graph edges removed with a deleted record, `REFERENCE ... ON DELETE
  CASCADE`) are not tracked; call `QueryCache.invalidate(EdgeModel)` after such a delete.

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.39.5

**Patch release — change-feed unit count under the JSON protocol**
([#364](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/364)). SDK only, no new public API, no query text change,
SurrealDB pin unchanged (3.3.5). CBOR (the default) is not affected:

- With `protocol="json"`, change feeds no longer merge the changes of two escaped table names sharing a prefix before
  `:` (`` `a:b`:1 `` and `` `a:c`:1 ``) into one unit, so a window cut at the scan limit is never taken for the end of
  the feed. This resolves the 0.34.19 known limitation.
- **Behaviour change (JSON only):** a change on an escaped table name (one holding `:`, or a hyphenated name such as
  `my-table`) counts as its own unit, so such a window can be re-read one extra time. No entry is skipped.

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.39.4

**Patch release — the relation detection helpers see optional relations**
([#299](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/299)). ORM only, no new public API, no DDL or query
text change, SurrealDB pin unchanged (3.3.5):

- `is_relation_field()`, `is_foreign_key()`, `is_many_to_many()`, `is_graph_relation()` and `get_relation_info()` now
  find a relation marker inside a union (`ForeignKey("X") | None`, `Optional[ForeignKey("X")]`, same for `ManyToMany`
  and `Relation`), with the same lookup the record-link coercion and the migrations introspector use.
- Chaining through `RelationQuerySet` attributes (`user.following.<name>`) works when the relation on the target model
  is declared optional.
- **Behaviour change:** these helpers used to return `False` / `None` for a union-wrapped marker and now return `True` /
  the `RelationInfo`. Bare markers and unions with no marker (`str | None`) give the same answers as before.

See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.39.3

**Patch release — change feed start-up, `Prefetch` variables, token refresh lookup, cache drops at commit, sign-up set
warning, CBOR checks in record ids and dict keys.** Six fixes, no new public API, SurrealDB pin unchanged (3.3.5):

- **Change feeds** ([#312](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/312)): the default start
  (`since=None`, in `ChangeFeedStream`, `MultiTableChangeFeed` and `QuerySet.changes()`) is found with at most 130 small
  `LIMIT 1` probes instead of reading the whole retained database feed; a `MultiTableChangeFeed` poll reads the database
  feed once instead of once per table; a stream started from a datetime that misses a change written after it started
  watching emits one `RuntimeWarning` (on SurrealDB 3.3.5, in-memory storage and SurrealKV select nothing from a
  datetime start; RocksDB does). Prefer a versionstamp start (an `int` or `stream.cursor`) on those engines.
- **`Prefetch` variables** ([#344](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/344)):
  `Prefetch(queryset=...)` sends the variables its queryset declared with `.variables()`, which used to reach the server
  unbound. **Behaviour change:** `.variables()` now refuses names starting with `_` (reserved for the ORM's own
  bindings) with `ValueError`; rename such variables.
- **Auth** ([#357](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/357)): `refresh_access_token()` resolves its
  user from `$auth`, like `signin()`, `signup()` and `authenticate_token()`; `signup()` reports `Signup succeeded but
  the session record could not be read: ...` instead of `Signup failed: ...` when the account exists but its session
  record cannot be read.
- **Query cache** ([#360](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/360)): a write with `tx=` drops the
  table's cache entries again once the transaction commits, so a `.cache()` read taken before the commit is not served
  afterwards.
- **Sign-up set** ([#371](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/371)): building a USER model's access
  definition (`define_access()`, `makemigrations`, `schema_diff`) emits one `UserWarning` naming every required field a
  sign-up can never set. The `SIGNUP` clause and the DDL are unchanged; list a server-filled field in `server_fields`
  to silence it.
- **CBOR** ([#612](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/612)): an integer outside the 64-bit range
  inside a `RecordId`'s id or used as a dict key now raises `ValueError` before the request (it used to fail at the
  server, or time out over WebSocket), and a `date` inside a `RecordId`'s id is sent as the UTC-midnight `datetime`,
  like a plain `date`.

See [CHANGELOG.md](CHANGELOG.md) for the full notes and known limitations.

## What's New in 0.39.2

**Patch release — live queries across a WebSocket reconnect**
([#279](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/279)). SDK only. Callback-API live queries
(`conn.live(table, callback)`, `LiveQuery`, `LiveQueryManager`) are now re-created after a reconnect instead of going
silent; `LiveSelectManager.stop()` / `LiveQueryManager.unwatch()` accept the new live id as well as the first one, and
`active_streams` / `active_queries` list current ids; a subscription whose `LIVE SELECT` fails during the resubscribe is
retried on the next reconnect instead of being dropped; a notification arriving in the same read as its `LIVE SELECT`
reply is delivered. A naive `datetime` inside a record id now emits the same `RuntimeWarning` as anywhere else (bytes
unchanged), so code under a warnings-as-errors filter raises there too: attach a `tzinfo`. SurrealDB pin unchanged
(3.3.5). See [CHANGELOG.md](CHANGELOG.md) for the full notes and known limitations.

## What's New in 0.39.1

**Patch release — dependency floor.** The declared `aiohttp` floor is now `>= 3.14.4` (was `>= 3.12`) in both
`surrealdb-orm` and the bundled SDK ([#291](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/291)), so a
downstream install picks up the fixes for GHSA-494j-54xm-rwp3, GHSA-2g87-pp6c-29x5 and GHSA-5wr8-gcqf-gqf3 (all aiohttp
<= 3.14.3). The project's lock file has used 3.14.4 since 0.34.3, but it does not reach installed users. Behaviour
change: installing or upgrading `surrealdb-orm` now requires aiohttp >= 3.14.4 (pip moves an older one forward); a
downstream lock file pinning aiohttp below 3.14.4 must be updated. No library code change. SurrealDB pin unchanged
(3.3.5). See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.39.0

**Minor release — File Storage** ([#562](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/562)). Store files in
SurrealDB buckets from the SDK, the ORM and the migrations. **Experimental:** it follows SurrealDB's experimental
`files` capability, so the server must be started with `--allow-experimental=files` (3.2.x and 3.3.x); otherwise every
file call raises `FilesNotEnabledError`. Files are not transactional, and a bucket defined without `PERMISSIONS` is
readable and writable by every record user. SurrealDB pin unchanged (3.3.5). See [CHANGELOG.md](CHANGELOG.md) for the
full notes.

```python
from surreal_orm import BaseSurrealModel, FileField, FileRef, ImageField, SurrealConfigDict
from surreal_orm.migrations.operations import DefineBucket

# Migrations: DEFINE BUCKET docs BACKEND 'memory' PERMISSIONS WHERE $action INSIDE ['get', 'head'];
DefineBucket("docs", backend="memory", permissions="$action INSIDE ['get', 'head']")

class Doc(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="doc")
    id: str | None = None
    attachment: FileField["docs"]   # option<file<docs>>
    cover: ImageField["images"]     # PNG, JPEG, GIF or WebP uploads only

doc = Doc(id="report")
await doc.save()
ref = await doc.upload_file("attachment", b"Q1 revenue: 42")  # docs:/doc/report/attachment
data = await doc.download_file("attachment")
info = await doc.file_info("attachment")                       # FileInfo: file, size, updated
await doc.delete_file("attachment")

# SDK, on every connection (HTTP, WebSocket, pooled)
await client.file_put(FileRef("docs", "/notes/hello.txt"), b"Hello")
files = await client.file_list("docs", prefix="/notes/")
```

- **SDK:** `FileRef(bucket, key)` (CBOR tag 55) and `FileInfo`; `file_put()`, `file_get()`, `file_head()`,
  `file_exists()`, `file_delete()`, `file_copy()`, `file_rename()`, `file_list()`, `iter_files()`;
  `max_request_size=` (4 MiB over HTTP, 128 MiB over WebSocket, as on the server), checked by `file_put()` before
  sending; `PayloadTooLargeError` and `FilesNotEnabledError`.
- **ORM:** `FileField` / `ImageField` accept a `FileRef` or its `"bucket:/key"` text; `upload_file()` writes to
  `/<table>/<id>/<column>` with the id percent-encoded as one segment, and switches to the connection's WebSocket for
  uploads above the HTTP limit. Filters, `Q`, `live()`, `merge()`, `bulk_update()`, `upsert()` and `bulk_upsert()`
  turn `"bucket:/key"` text on a file column into a pointer.
- **Migrations:** `DefineBucket`, `AlterBucket`, `RemoveBucket` (needs `--drop-missing`), `parse_define_bucket()`;
  buckets are introspected and diffed, and `inspectdb` generates `FileField[...]`.
- **Behaviour changes:** a file pointer in a query result is a `FileRef` (was a `(bucket, key)` tuple); an HTTP 413
  raises `PayloadTooLargeError` (a `QueryError`, code 413).
- **Fix ([#635](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/635)):** `inspectdb` writes the text the server
  reports (computed `VALUE` expressions, `changefeed`, `on_delete`, event comments...) as Python string literals, so a
  quote, a backslash or a newline round-trips. Generated models now use `repr()` quoting (`Computed('a + b')`).
- **Notebook:** [`examples/18_file_storage.ipynb`](examples/18_file_storage.ipynb).

**`v2` is no longer maintained** from this release (0.21.62 is its last release): SurrealDB 2.x users should move to
[SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite). **Coming next:** `main` moves to
SurrealDB 4.x with 0.40.0, and SurrealDB 3.x support continues on a new permanent `v3` branch, cut from `main` right
after this release (bug and security fixes only).

## What's New in 0.38.7

**Fix release.** Concurrent first calls to `SurrealDBConnectionManager.get_ws_client()` for one connection (for
example several `QuerySet.live()` streams started with `asyncio.gather()`) now create a single WebSocket client and all
receive it ([#598](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/598)). Before, each caller opened its own
socket, the last registration overwrote the others, and the overwritten sockets were never closed. WebSocket client
builds now take a lock of their own, separate from the HTTP one and shared by every connection name. SurrealDB pin
unchanged (3.3.5). See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.38.6

**Fix release.** `ConnectionPool.acquire()` closes a new connection whose `connect()` or pool sign-in fails, or is
cancelled ([#614](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/614)). Before, it gave the slot back but left
the connection `connect()` had opened (HTTP client, or WebSocket session and reader task) open with no owner. The close
is shielded and its errors are ignored, so the caller still gets the original exception; it is raised once that close
ends (on WebSocket, up to the connection's `timeout` against a server that stopped answering). Connections reused from
the pool are not affected. SurrealDB pin unchanged (3.3.5). See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.38.5

**Fix release.** CBOR encoding ready for SurrealDB 4.0 ([#578](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/578)).
Bound `datetime` and `date` values are sent as tag 12 `[seconds, nanoseconds]` instead of tag 0 (an ISO string), text
`Duration` values as tag 14 instead of tag 13, and a `uuid.UUID` subclass as tag 37 instead of tag 9. SurrealDB 4.0
refuses tags 0, 9 and 13; every 3.x server reads the new forms and stores and compares the same values as before
(checked on 3.2.6 and 3.3.5). Behaviour change: an invalid duration text (`Duration("1h 30m")`, `"1.5h"`) and an integer
CBOR could only send as a bignum (below `-2**64` or above `2**64 - 1`) raise `ValueError` before the request instead of
failing on the server. SurrealDB pin unchanged (3.3.5). See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.38.4

**Fix release.** `ConnectionPool` keywords reach HTTP connections
([#566](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/566)). An HTTP pool (the default `connection_type`)
dropped its extra keywords, so `SurrealDB.pool(..., protocol="json")` still spoke CBOR. Behaviour change: an HTTP pool
given `protocol="json"` now uses JSON, and a keyword `HTTPConnection` does not take (a WebSocket-only option such as
`max_message_size`, or a typo) raises `TypeError` at the first `acquire()` instead of being ignored. WebSocket pools
are unchanged. SurrealDB pin unchanged (3.3.5). See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.38.3

**Fix release.** Two fixes. The migration DEFINE parser ([#273](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/273))
reads a `<` / `>` comparison in a field's `VALUE` or `ASSERT`, a regex literal holding a quote or a parenthesis, and a
double-quoted table permission condition without folding the clauses after them into one, so `makemigrations` /
`schemadiff` stop reporting those fields and tables as changed on every run (behaviour change, no DDL change). A
`QuerySet.changes()` stream without `connection=` keeps delivering across `SurrealDBConnectionManager.reconnect()`
([#270](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/270)): it resumes on the current client from its cursor
instead of ending with `ChangeFeedError` (behaviour change), and a cancelled `reconnect()` no longer leaves a half-built
client open. SurrealDB pin unchanged (3.3.5). See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.38.2

**Fix release.** WebSocket reconnect ([#510](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/510)).
After a reconnect, `WebSocketConnection` sends no request before the session is restored (`authenticate`, then `use`);
a request issued meanwhile could reach the server first and get a statement error such as `Specify a namespace to use`.
A failed restore step moves on to the next attempt instead of cancelling the reconnect, and live subscriptions survive
a socket that drops again during the restore. Behaviour change: a request issued during a reconnect now waits for the
restored session (at most `timeout` seconds) or fails with `ConnectionError`. SurrealDB pin unchanged (3.3.5). See
[CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.38.1

**Fix release.** Follow-ups from the 0.36.1 reviews ([#448](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/448)).
`ConnectionPool` records every authentication change it makes on a connection, like the connection's own `signin()` /
`authenticate()` do. `TransactionConflictError.is_conflict_error()` matches `This transaction can be retried` only at
the end of the message, so `@retry_on_conflict` no longer retries an `ASSERT` failure whose rejected value contains that
sentence (behaviour change: it is raised as `QueryError`). The change-feed reader reports a conflict on its `COMMIT` as
the `ChangeFeedError` cause. `SearchScore` / `SearchHighlight` `ref`, the `Sum` / `Avg` / `Min` / `Max` field and the
`GeoDistance` field and point are validated again when reassigned after construction. SurrealDB pin unchanged (3.3.5).
See [CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.38.0

**Minor release — Advanced Queries** ([#457](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/457)). Filter
records by the elements of an array field, and project nested values (filtered arrays, one element, destructured
objects) with `FieldPath`. Field names and indexes are checked at the call and every value is bound as a query
parameter. ORM layer only; SurrealDB pin unchanged (3.3.5). See [CHANGELOG.md](CHANGELOG.md) for the full
notes.

```python
from surreal_orm import FieldPath, Q

# Element filters: a Q evaluated per element of the array
await Order.objects().filter(items__any=Q(qty__gt=2)).exec()
await Order.objects().filter(orders__any=Q(status="open", lines__any=Q(qty__gt=2))).exec()
await Order.objects().filter(tags__none=Q(this__startswith="x")).count()

# FieldPath annotations: one column per path, attached to each instance
orders = await Order.objects().annotate(
    big=FieldPath("items").where(qty__gt=1).pick("sku", total="price"),  # items.?[WHERE qty > $_pa0].{sku, total: price}
    city=FieldPath("customer.address.city"),
    first_sku=FieldPath("items").field("sku").first(),                    # (items.sku)[0]
).order_by("city").exec()
```

- **`__any` / `__all` / `__none`** render `items[WHERE …]` behind a `type::is_array()` guard, so a non-array field
  never matches on 3.2.x or 3.3.x. They work in `count()`, aggregates, `bulk_update()`, `bulk_delete()`, `live()`,
  `Subquery` and the `reachable_from()` filters.
- **`FieldPath`** steps: `field()`, `where()` (optional chaining, `.?[WHERE …]`), `first()` / `last()` / `at(n)`,
  `pick()` (destructuring, follows record links). A missing value anywhere on the path gives `None`.
- **Fix:** on an `extra="allow"` model, values a query attaches to an instance (search and `FieldPath` annotations,
  `_knn_distance`, `Prefetch(to_attr=...)`) are no longer written as columns by `save()`, `update()` or
  `bulk_upsert()`.
- **Behaviour change:** `__any`, `__all`, `__none` are lookups now (a field named `any` is unaffected); a query using
  an element filter or a `FieldPath` annotation raises the statement error instead of returning `[]`.
- Docs: [Nested Paths & Destructuring](docs/orm.md#nested-paths--destructuring); notebook
  [`examples/09_advanced_queries.ipynb`](examples/09_advanced_queries.ipynb), section 4.

## What's New in 0.37.3

**Fix release.** `live(diff=True)` starts on SurrealDB 3.x: every live-query builder wrote `DIFF` after the table or
the `WHERE` clause, a parse error on 3.x, and now emits `LIVE SELECT DIFF FROM t [WHERE ...]`
([#441](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/441)). DIFF events carry the record id, and
`LiveModelStream` no longer ends with a `ValidationError` on the first DIFF notification (`event.instance` holds only
the id; the change is in `event.changed_fields`). Over WebSocket, a parameter the encoder refuses now raises the
encoder's `TypeError` / `ValueError` instead of `ConnectionError`. SurrealDB pin unchanged (3.3.5). See
[CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.37.2

**Fix release.** A `.cache()` read is no longer served stale after a write that fires no model signal
(`atomic_append()`, `atomic_remove()`, `atomic_set_add()`, `bulk_update()`, `bulk_delete()`, `upsert()`,
`bulk_upsert()`, `delete_table()`), and invalidation no longer depends on `QueryCache.configure()` having been called
([#267](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/267)). A successful ORM write now always drops the
written table's cached entries. `raw_query()`, `call_function()`, relation edges and writes from other processes are
still not tracked: call `QueryCache.invalidate(Model)` after them. SurrealDB pin unchanged (3.3.5). See
[CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.37.1

**Fix release.** `surreal-orm dump` (no `-o`) and `surreal-orm restore -` open the binary stdout/stdin with
`click.open_file("-")` instead of `click.get_binary_stream()`, which Click 8.5 deprecates and Click 9.0 removes
([#456](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/456)). No `DeprecationWarning` on Click 8.5, and both
commands keep working on Click 9; the bytes written and read are unchanged. SurrealDB pin unchanged (3.3.5). See
[CHANGELOG.md](CHANGELOG.md) for the full notes.

## What's New in 0.37.0

**Minor release — ML & Data** ([#440](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/440)). JSON Lines
import/export of a table and dump/restore of a whole database, in the SDK, the ORM and the CLI. Two SDK fixes: a string
`Duration` can now be bound, and WebSocket replies above 4 MiB arrive. SurrealML inference is not shipped (it cannot
be used on the official SurrealDB 3.x images; moved to the backlog,
[#450](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/450)). SurrealDB pin unchanged (3.3.5). See
[CHANGELOG.md](CHANGELOG.md) for the full notes.

```python
# One table as JSON Lines (filters, Q, .variables() and limit() apply)
written = await Post.objects().filter(published=True).export_jsonl("posts.jsonl")
report = await Post.objects().import_jsonl("posts.jsonl", on_conflict="ignore")
print(report.rows, report.batches)

# The whole database, in the server's own dump format (HTTP only)
await SurrealDBConnectionManager.dump_database("backup.surql", users=False, accesses=False)
await SurrealDBConnectionManager.restore_database("backup.surql")
```

```bash
surreal-orm export-jsonl posts -o posts.jsonl
surreal-orm import-jsonl posts posts.jsonl
surreal-orm dump --no-users --no-accesses -o app.surql
surreal-orm restore app.surql
```

- **JSON Lines** keeps SurrealDB types through one-key `$tag` objects (record ids, datetimes, decimals, UUIDs,
  durations, bytes, tables, NaN/Infinity); `typed=False` writes plain JSON. Export reads in keyset batches on `id`;
  import writes atomic `INSERT` batches (at most `batch_size` rows and 1 MiB per statement) and returns an
  `ImportReport`. SDK: `conn.iter_records()`, `conn.export_jsonl()`, `conn.import_jsonl()`. Needs CBOR (the default).
- **Dump/restore** goes through the server's `/export` and `/import` endpoints, streamed:
  `HTTPConnection.export_database()` / `import_database()` and `SurrealDBConnectionManager.dump_database()` /
  `restore_database()`. A dump holds user password hashes and access definitions unless you leave them out. New
  dump and JSON Lines files are created readable by their owner only.
- **Limits:** geometry, ranges, nanosecond digits and `NULL` do not survive JSON Lines (use a dump); each export batch
  scans the table from its start, so prefer a dump for a full copy of a large table
  ([#454](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/454)); neither import nor restore is transactional
  as a whole, and neither sends signals.
- **Behaviour change:** `TAG_STRING_DURATION` is 13 (was 14, `TAG_CUSTOM_DURATION = 14` added); `str()` of a compact
  `Duration` returns a literal such as `"5400s"` instead of raising; a WebSocket request pending when the socket drops
  raises `ConnectionError` at once instead of `TimeoutError` after the timeout.
- New: [`examples/17_data_import_export.ipynb`](examples/17_data_import_export.ipynb). The new features are tested on
  SurrealDB 3.3.5 and 3.2.6.

## What's New in 0.36.1

**Fix release.** Pooled connections are reset to the pool's identity on release
([#391](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/391)), `annotate()` aliases and the aggregation, geo and
search arguments are checked before any query ([#417](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/417)),
and only the server's retryable wording counts as a transaction conflict
([#263](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/263)). SurrealDB pin unchanged (3.3.5). See
[CHANGELOG.md](CHANGELOG.md) for the full notes.

- **`ConnectionPool` resets authentication on release.** A `signin()` / `signup()` / `authenticate()` /
  `invalidate()` made by one caller no longer carries over to the next caller of the same connection: it gets the
  pool's token back (or no authentication when the pool has no credentials). A connection whose reset fails is closed.
- **`annotate()` and its arguments are checked.** Aliases must be identifiers; `Sum` / `Avg` / `Min` / `Max` /
  `GeoDistance` fields must be field names or dotted paths (`Sum("address.city")` now works); the `GeoDistance` point
  must be a finite `(longitude, latitude)` pair; `SearchScore` / `SearchHighlight` take an `int` `ref` of at least 0.
  Valid input renders the same SurrealQL as before.
- **Transaction conflicts are matched on the server's wording.** Only `This transaction can be retried` makes an error
  a `TransactionConflictError`, so an `ASSERT` failure mentioning "conflict" is a `QueryError` and
  `@retry_on_conflict` no longer retries it. A conflict reported at `COMMIT` by `HTTPTransaction.commit()` is a
  `TransactionConflictError` now.
- **Behaviour change:** sign in again after each `acquire()` if a caller needs an identity other than the pool's; a
  pooled WebSocket connection sends one `authenticate` (or `invalidate`) RPC on release. Invalid annotation arguments
  raise `ValueError` / `TypeError` at `annotate()` or at construction. Code that caught `TransactionConflictError` for
  other "conflict" messages gets `QueryError` / `TransactionError`.

## What's New in 0.36.0

**Minor release — Graph Power** ([#430](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/430)). Recursive graph
traversal on SurrealDB's recursive idiom: reachable records, every path, and the shortest path, as `QuerySet` methods
and instance shortcuts. No change for existing calls. Also documents the 0.35.7 (SurrealDB pin 3.3.5) and 0.35.8
(`tornado` 6.6, dev-only) auto-releases. See [CHANGELOG.md](CHANGELOG.md) for the full notes.

```python
# Everyone Alice follows, up to 3 hops away, as a normal QuerySet
people = await Person.objects().reachable_from(alice, "follows", max_depth=3).filter(active=True).exec()
n = await Person.objects().reachable_from(alice, "follows", max_depth=3).count()

# Every maximal path (max_depth is required, capped at 32)
paths = await Person.objects().paths_from(alice, "follows", max_depth=4)

# Fewest hops between two records, or None
path = await Person.objects().shortest_path(alice, bob, "follows", max_depth=6)

# Instance shortcuts
friends = await alice.get_reachable("follows", max_depth=2)
```

- **`reachable_from()`** returns each reachable record once and chains with `filter()`, `Q`, `order_by()`, `limit()`,
  `select()`, `fetch()`, `get()`, `first()`, and with `count()` / `sum()` / `avg()` / `min()` / `max()` /
  `values().annotate()`, which aggregate over the reachable records only.
- **`paths_from()`** (`+path`) and **`shortest_path()`** (`+shortest`, unweighted BFS); `node_filter=` /
  `edge_filter=` prune the walk, `direction="out" | "in" | "both"` (not `"both"` for paths). Depths 1–256, 1–32 for
  `paths_from()`. Requires the CBOR protocol (the default).
- **A traversal is never silently dropped**: methods that cannot honour it (`live()`, `changes()`, bulk writes,
  `upsert()`, `Subquery(qs)`, `Prefetch(queryset=qs)`, `cache()`, combining with `similar_to()` / `search()` /
  `nearby()`, …) raise `ValueError` before any query.
- **New exports**: `GraphDirection`, `MAX_GRAPH_DEPTH` (256), `MAX_PATH_DEPTH` (32). Tested on SurrealDB 3.3.5 and
  3.2.6.

## What's New in 0.35.6

**Fix release.** String `DEFAULT` values (other than the deprecated no-argument call and bare `$identifier`
forms) and `SearchHighlight` tags are always written as string literals
([#401](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/401)), and `validate_token()` / `authenticate_token()`
accept only tokens of the model's own access definition
([#393](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/393)). See [CHANGELOG.md](CHANGELOG.md) for the full
notes.

- **A `str` default is a text.** A `DEFAULT` such as `'fr::CA'` is quoted and reads back unchanged, so rollbacks and
  `schema_diff()` round-trip. An unquoted default read from the database is a `SurrealFunc`, and `inspectdb` renders it
  as `SurrealFunc('...')`. `SearchHighlight` tags ending in a backslash reach `search::highlight()` as written.
- **Tokens are checked against the model's access.** The token's `AC` / `NS` / `DB` claims must match the model's
  `access_name`, namespace and database, and the token cache is keyed per access name, so two models on one table no
  longer accept each other's tokens.
- **Behaviour change / upgrading:** write a server-side expression default as `SurrealFunc("time::now()")`. A bare
  `str` is still read as an expression only for a no-argument call or a bare `$identifier`, with a
  `DeprecationWarning`; anything else (e.g. `"math::max([1, 2])"`) is now stored as text. Validate a token through the
  model whose `access_name` issued it.

## What's New in 0.35.5

**Fix release.** A transient `401` re-mint on a shared `HTTPConnection` no longer overrides a concurrent
authentication change ([#390](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/390)). See
[CHANGELOG.md](CHANGELOG.md) for the full notes.

- **Concurrent auth changes are kept.** When another task calls `authenticate()`, `signup()`, `invalidate()` or
  `close()` while a re-mint is in flight, the re-minted token is discarded instead of restoring the earlier `signin()`
  token and credentials.
- **Behaviour change:** a request that got a `401` after another task changed the connection's credentials now raises
  `QueryError` (code 401) instead of being retried under the new credentials. A lone transient `401` still re-mints and
  retries, as before.

## What's New in 0.35.4

**Fix release.** String literals in migration DDL
([#283](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/283)), a `UNIQUE` index on the identifier of USER tables
([#354](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/354)) and `HTTPTransaction.commit()` raising on a
rejected statement ([#251](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/251)). See [CHANGELOG.md](CHANGELOG.md)
for the full notes.

- **Apostrophes and backslashes in migration DDL.** A `COMMENT` or string `DEFAULT` renders as `'it\'s'` /
  `'C:\\temp'` instead of `'it''s'` (rejected by SurrealDB) or a bare backslash. Introspection reads back the
  double-quoted strings the server reports, so `schema_diff()` stops reporting a change on every run. New helpers
  `surreal_orm.utils.surql_string()` / `parse_surql_string()`.
- **USER tables get a `UNIQUE` index on the identifier field** (`<table>_<identifier>_unique`) from `makemigrations` /
  `schema_diff`, so a second `signup()` with the same identifier is rejected. An existing equivalent `UNIQUE` index
  under another name is kept.
- **Behaviour change:** an HTTP transaction whose batch has a rejected statement now raises `TransactionError` (or
  `TransactionConflictError` for a retryable conflict) from `commit()`; it used to return although nothing was written.
- **Upgrading:** resolve duplicate identifiers before applying the new index (query in the CHANGELOG), and regenerate
  any migration file containing a doubled apostrophe.

## What's New in 0.35.3

**Fix release.** Key checks for `HTTPTransaction` data
([#334](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/334)). See [CHANGELOG.md](CHANGELOG.md) for the full notes.

- **Transaction data keys must be identifiers.** `HTTPTransaction.create/insert/update/upsert/merge/relate` (SDK) raise
  `ValueError` naming the key when a key of `data` is not a plain identifier (`[A-Za-z_][A-Za-z0-9_]*`), at the call
  rather than at `commit()`. `insert()` checks every record before queueing any. Valid keys produce the same SurrealQL.
- **Behaviour change:** a dotted key such as `a.b` used to commit and write nothing for that field; it now raises. ORM
  `save(tx=)`/`merge(tx=)`/`relate(tx=)` over HTTP raise the same `ValueError` for a non-identifier field alias.
- **Upgrading:** pass a nested dict (`{"a": {"b": 5}}`) or use `query()` to set a nested field in a transaction.

## What's New in 0.35.2

**Fix release.** Field-name checks for filter keys and `values()`
([#328](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/328)). See [CHANGELOG.md](CHANGELOG.md) for the full notes.

- **Filter keys must name a field.** `QuerySet.filter()`, `Q` and relation filter keys whose field part is not a field
  name or a dotted path of field names (`"name x"`, `"a-b"`) now raise `ValueError` naming the key, before any query is
  sent. `QuerySet.values()` checks each grouping name the same way. Dotted paths (`"address.city"`) keep working.
- **Identifier checks require a full match.** A name ending in a newline no longer passes `validate_identifier()` or the
  other identifier checks; `needs_id_escaping()` now returns `True` for such an ID, so `format_thing()` escapes it.
- **Behaviour change:** an unknown lookup (`name__iexact`) raises `ValueError` instead of being treated as an exact
  match, and a relation filter accepts only the lookups it renders (`exact`, `gt`, `gte`, `lt`, `lte`, `in`,
  `contains`, `startswith`, `endswith`, `isnull`).
- **Upgrading:** use plain field names or dotted paths, `raw_query()` for SurrealQL expressions, and a supported lookup.

## What's New in 0.35.1

**Fix release.** `validate_token()` cache and auth connection routing
([#331](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/331)). See [CHANGELOG.md](CHANGELOG.md) for the full notes.

- **The validation cache is bounded by the token's `exp`.** A cached entry lasts until `min(ttl, exp)`; a token whose
  `exp` cannot be read is validated on every call and never cached.
- **The model's table is checked.** `validate_token()` and `authenticate_token()` return `None` for a token whose
  `$auth` record is not in the model's table, and the cache is keyed per connection (name, URL, namespace, database),
  model table and token. `invalidate_token_cache(token)` removes the token's entries everywhere.
- **Auth methods follow connection routing.** With `class User(AuthenticatedUserMixin, BaseSurrealModel)`, `signup`,
  `signin`, `authenticate_token`, `validate_token`, `refresh_access_token`, `define_access` and the bearer-key methods
  used to go to the `default` connection; they now honour `connection=` and `SurrealDBConnectionManager.using()`.
- **Upgrading:** validate a token through the model it belongs to. If the model is routed to another connection, make
  sure the access is defined on that database.
- **Known limitation (resolved in 0.39.8, #375):** `validate_token_local()` did not apply the table check.

## What's New in 0.35.0

**Minor release.** Two fixes, both with a behaviour change; the sign-up fix adds the `signup_fields` setting, hence
the minor bump. If your `TableType.USER` models take extra fields at sign-up, or you pass non-`int` values to
pagination or KNN methods, see the upgrade notes below and [CHANGELOG.md](CHANGELOG.md).

- **The generated `SIGNUP` clause assigns only an explicit sign-up set**
  ([#333](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/333)). `define_access()`, `makemigrations` and
  `schema_diff` assigned every model field from the sign-up request, so model defaults were lost at sign-up. The clause
  now assigns the identifier, the password, the fields listed in the new `SurrealConfigDict(signup_fields=[...])` and
  `created_at = time::now()` when the model has it; every other field keeps its default. `makemigrations` /
  `schema_diff` now also honour `encryption_algorithm` and `access_name`.
- **Pagination and KNN arguments must be integers**
  ([#329](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/329)). `limit()`, `offset()`, `similar_to()` and
  `hybrid_search()` check their arguments at the call; a numeric string, a float or a `bool` produced a malformed
  query. Valid integers produce the same SurrealQL as before.
- **Behaviour change:** `signup()` accepts only the identifier, the password and the `signup_fields` entries (any
  other keyword raises `SurrealDbError`), and a model without `signup_fields` signs up with the identifier and password
  only. A non-`int` pagination/KNN argument raises `TypeError`, a value below the minimum `ValueError`.
- **Upgrading:** list the fields your sign-up form sets in `signup_fields`, then re-apply the access definition
  (`makemigrations` + `migrate`, or `define_access()`). Convert request values with `int(...)` before passing them to
  `limit()` / `offset()` / `similar_to()` / `hybrid_search()`.

## What's New in 0.34.19

**Fix release.** SDK change feeds only. If you call `get_changes()` while other tables are written, see the behaviour
change below and [CHANGELOG.md](CHANGELOG.md).

- **Change-feed reads return while other tables are being written**
  ([#346](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/346)). Under a steady writer on another table,
  `ChangeFeedStream.get_changes()` never returned, the default start of `stream()` / `MultiTableChangeFeed.stream()`
  never resolved, and a caught-up stream polled without sleeping. `QuerySet.changes()` is fixed through the SDK. On
  SurrealDB 3.3, a window cut inside a multi-table transaction is never taken for the end of the feed.
- **Behaviour change:** `get_changes()` is a snapshot read. It stops at the end of the feed as it stood when read and
  does not chase writes made meanwhile; each entry is still delivered once.

## What's New in 0.34.18

**Fix release.** `QueryCache` automatic invalidation only. If you use `.cache()` with several named connections, see
the behaviour change below and [CHANGELOG.md](CHANGELOG.md).

- **A write no longer leaves stale `.cache()` results behind**
  ([#338](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/338)). `save()`, `merge()`, `update()` and
  `delete()` only invalidated the writing connection's URL/namespace/database, so one database reached through two URL
  spellings (e.g. a trailing `/`), or a `save(tx=...)` running on another connection's client, could serve stale rows
  until their TTL expired.
- **Behaviour change:** `.cache()` reads are still scoped per connection, but a write now invalidates the table's
  cached entries for all connections. With several connections this means more cache misses after a write.

## What's New in 0.34.17

**Fix release.** `AuthenticatedUserMixin` only. If your identifier values are not unique, or you handle errors from
`signin()`, `signup()` or `change_password()`, see the behaviour change below and [CHANGELOG.md](CHANGELOG.md).

- **`signin()` / `signup()` return the session's own record**
  ([#332](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/332)). The user is fetched by the `$auth` record ID
  of the issued token, not by a second lookup on `identifier_field`. When several records shared an identifier value,
  `AuthResult.user` could be a different record from the token's.
- **`change_password()` updates only the signed-in record**, not every record sharing the identifier value.
- **`authenticate_token()`** resolves record keys that look like numbers (e.g. `⟨000000⟩`) to the right record.
- **Behaviour change:** `signin()`/`signup()` raise `SurrealDbError` if the session record cannot be read and
  `DoesNotExist` if it no longer exists, and no longer require `identifier_field` among the credentials.
  `change_password()` raises `SurrealDbError` instead of returning `True` when the update does not affect exactly the
  signed-in record.

## What's New in 0.34.16

**Fix release.** SDK `HTTPConnection` only. If you call `authenticate()` or `signup()` on an HTTP connection that was
signed in with `signin()` first, see the behaviour change below and [CHANGELOG.md](CHANGELOG.md).

- **A rejected token is no longer answered with an earlier `signin()`**
  ([#330](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/330)). The transient-`401` recovery replayed the
  credentials of the last `signin()` even after `authenticate()` or `signup()` had installed a different token, so
  once that token expired the request went through under the earlier identity. The retained sign-in arguments are now
  dropped by `authenticate()`, `signup()`, a failed `signin()` and `close()`.
- **New `HTTPConnection.invalidate()`**: sends the `invalidate` RPC and clears the token and the retained sign-in
  arguments, even when the RPC fails.
- **Behaviour change:** on a connection whose token came from `authenticate()` or `signup()`, a `401` is now raised as
  `QueryError` (code 401). Call `signin()` again or supply a fresh token. Transient-`401` recovery after `signin()` is
  unchanged.

## What's New in 0.34.15

**Fix release.** `QuerySet` filters only. If you reference query variables from `filter()`, see the behaviour change
below and [CHANGELOG.md](CHANGELOG.md).

- **`$`-prefixed filter values are compared as data**
  ([#327](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/327)). A filter value starting with `$` (an email, a
  search term such as `"$x OR true"`) was written into the query as a variable reference and changed the condition.
  It is now a reference only when it is exactly `$name` and `name` was declared with `.variables()` on the same
  QuerySet (or on the inner QuerySet of a `Subquery`); every other value is bound as a parameter. Covers keyword
  filters, `Q` / `~Q`, subqueries, `annotate()` subqueries and `live()`.
- **Behaviour change:** an undeclared `$name` is now matched as text (on a `ForeignKey`, as a bare ID). Declare the
  variable — `filter(age__gte="$min_age").variables(min_age=18)` — and use `raw_query()` for built-in parameters
  such as `$auth`.
- **`Subquery` now sends its inner QuerySet's declared variables**; they used to reach the server unbound.

## What's New in 0.34.14

**Fix release.** SDK transactions only; nothing to change for ORM users. Direct SDK callers: see
[CHANGELOG.md](CHANGELOG.md) for the references that now raise `ValueError`.

- **`HTTPTransaction` works with record IDs that are not plain identifiers**
  ([#306](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/306)). An ID with a space, `-`, `;`, a backtick, a
  backslash or a leading digit produced a statement that failed to parse (or, for `users:a-b`, wrote nothing). Such
  IDs are now bound as parameters; the `format_thing()` backtick form keeps working.
- **`HTTPTransaction.merge()` applies its changes again.** It rendered `MERGE { k = $k }`, which the server rejects,
  so a merge queued in an HTTP transaction, including ORM `save()` / `merge()` with `tx=` over HTTP, silently did
  nothing.

## What's New in 0.34.13

**Fix release.** Nothing to change on upgrade for single-connection apps.

- **`QuerySet.cache()` no longer shares results between connections**
  ([#297](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/297)). The same query run under `using("a")` and
  `using("b")` against two databases returned the first database's cached rows. The cache key now includes the
  effective connection (name, URL, namespace and database, never credentials), and a write invalidates the cached
  entries of the database it went to (see the CHANGELOG for one transaction caveat). `QueryCache.make_key()` / `set()` accept an optional `connection`
  keyword.

## What's New in 0.34.12

**Fix release.** One small SDK helper added; change-feed errors now raise: see [CHANGELOG.md](CHANGELOG.md)
before upgrading if you consume change feeds.

- **Change feeds deliver changes again**
  ([#281](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/281)). `QuerySet.changes()`, `stream()` and
  `stream_batch()` waited forever: the `SINCE` clause was rendered as a quoted string, which SurrealDB rejects, and
  the error was swallowed. `since` now accepts a versionstamp, the stream `cursor`, a `datetime` or an ISO 8601
  string; each entry is delivered once, a stream no longer stalls behind other tables' entries, and errors raise
  `ChangeFeedError`.
- **Record IDs containing a backtick or a backslash round-trip**
  ([#296](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/296)) through `merge()` with a `SurrealFunc`, the
  atomic array helpers, `get_related()`, `remove_relation()`, `remove_all_relations()` and graph traversals.
  `escape_record_id()` writes SurrealDB's `` \` `` and `\\` sequences; new `surreal_sdk.utils.unescape_record_id()`.

## What's New in 0.34.11

**Fix release.** No new public API and nothing to change on upgrade.

- **The `surreal-orm` CLI works on Python 3.14 and 3.15**
  ([#280](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/280)). Every command that runs async code
  (`makemigrations`, `migrate`, `upgrade`, `rollback`, `status`, `sqlmigrate`, `inspectdb`, `schemadiff`, `shell`)
  failed with `RuntimeError: There is no current event loop`. Commands now run on a fresh event loop with
  `asyncio.run()`, and on Python 3.12 – 3.13 they no longer emit an event-loop `DeprecationWarning`.

## What's New in 0.34.10

**Fix release.** No new public API, but optional foreign keys change behaviour: see [CHANGELOG.md](CHANGELOG.md)
before upgrading.

- **An optional `ForeignKey` is now written and filtered as a record link**
  ([#268](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/268)). `ForeignKey("X") | None` and
  `Optional[ForeignKey("X")]` got none of the coercion added in 0.32.7: `save()` / `update()` / `merge()` and the bulk
  and upsert paths sent a string, which an `option<record<...>>` column rejects, and `filter()` (`exact` / `in` /
  `not_in`, including inside `Q`) silently returned no rows for records that exist. They now behave like a required
  `ForeignKey`: a model instance, a full `"table:id"` or a bare id is accepted.
- **Rows written before this release into a column that accepted a string** (a SCHEMALESS table, or a field typed
  `any`) hold `'table:id'` or the bare id, and a filter no longer matches them. Convert them once:
  `UPDATE <table> SET <field> = IF !type::is_string(<field>) THEN <field> ELSE IF string::contains(<field>, ':') THEN type::record(<field>) ELSE type::record('<target_table>', <field>) END WHERE type::is_string(<field>);`
  (keep the first `IF`: SurrealDB 3.2.6 needs it). A field declared `option<string>` now rejects the write: retype it
  `option<record<target_table>>`, then convert.

## What's New in 0.34.9

**Maintenance release.** Python 3.15 support; no library code changes and no new public API.

- **Python 3.15 is supported** ([#235](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/235)). CI runs the
  unit suite on 3.12, 3.13, 3.14 and 3.15, and the package and the SDK declare the 3.15 classifier.
  `requires-python` (`>=3.12`) and every dependency floor are unchanged.
- **On Python 3.15, use pydantic >= 2.14.0 and cbor2 >= 6.1.5**, the first stable releases with cp315 wheels. Older
  versions that the floors still allow are built from source there, and pydantic-core and cbor2 both need a Rust
  toolchain for that.
- The development lock moves to pydantic 2.14.1 and cbor2 6.1.5. The lock does not ship in the package.

## What's New in 0.34.8

**Fix release.** No new public API, but naive datetimes change behaviour: see [CHANGELOG.md](CHANGELOG.md) before
upgrading.

- **`QuerySet.live()` keeps receiving events after a WebSocket reconnect**
  ([#255](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/255)). With `auto_resubscribe=True` (the default)
  the live query was re-created on the server, but the stream was not attached to it and went silent. It now moves
  to the re-created query during the resubscribe, `live_id` reports the new id, `on_reconnect` still fires with
  `(old_id, new_id)`, and `stop()` ends the re-created query instead of leaving it running.
- **A naive `datetime` sent over CBOR is now read as UTC, with a `RuntimeWarning`.** It used to make the request
  fail before it was sent (`CBOREncodeError`, or `ConnectionError` over WebSocket): query variables, model fields on
  `save()` / `merge()` / `update()`, `filter()` and `live()` values. Aware datetimes are unchanged. On a host whose
  clock is not on UTC, `datetime.now()` is stored as local wall-clock time read as UTC: use `datetime.now(UTC)`.
- **`datetime` subclasses** (`pandas.Timestamp`, `pendulum.DateTime`, …) are now sent like a `datetime`; SurrealDB
  used to reject them.
- **Known limitation:** after a reconnect, `LiveSelectManager.stop()` still expects the id `watch()` returned, not
  the new one. The 0.34.5 notes below are corrected (who the #204 fix concerned, which connections use `certifi`).

## What's New in 0.34.7

**Fix release.** No new public API, but `reconnect()` changes behaviour: see [CHANGELOG.md](CHANGELOG.md) before
upgrading.

- **`reconnect()` no longer breaks requests already running**
  ([#232](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/232)). It closed the shared HTTP client before
  the new one existed, so a request overlapping the call failed with `ConnectionError: Request failed`, and an HTTP
  transaction opened before it lost every write at commit (`Not connected`). The new client is now connected and
  signed in first, then swapped in; the previous one is closed once its in-flight RPC requests and open transactions
  have finished, or after 30 s at most. If the new client cannot connect, `reconnect()` raises
  `SurrealDbConnectionError` and keeps the current clients.
- **A failed close no longer leaves a dead client registered.** `close_connection()` / `remove_connection()` let
  an HTTP close error (e.g. `RuntimeError: Event loop is closed`) escape before the registry was cleared, so
  `get_client()` kept returning the dead client. The error is now logged and the entry always removed.
- Token renewal does not need `reconnect()`: an expired token gets HTTP 401 and the HTTP client signs in again and
  retries. Call `get_client()` again rather than keeping a client across an `await`.

## What's New in 0.34.6

**Fix release.** No new public API, but both fixes change behaviour: see [CHANGELOG.md](CHANGELOG.md) before
upgrading.

- **Migrations keep field permissions set outside the ORM**
  ([#195](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/195)). `AlterField` (forwards and rollback) and
  `Model.define_table()` redefined fields with `DEFINE FIELD OVERWRITE`, so a field-level `PERMISSIONS` clause
  the ORM does not model fell back to `PERMISSIONS FULL` on the next alteration. Fields are now altered in place
  with `ALTER FIELD`, which sets or drops each modelled clause and leaves the others alone. `AlterField` on a field
  that does not exist now fails the migration instead of creating it: a migration chain replayed onto a fresh
  database needs an `AddField` for each field it alters.
- **`schema_diff()` / `makemigrations` no longer emit a spurious `AlterField` for a field whose permission condition names a field such as `type`, or whose `ASSERT` has a comparison.**
  `parse_define_field()` read a permission condition such as `WHERE type = 'public'` as a `TYPE` clause; it now
  stops at the `PERMISSIONS` clause.
- **`atomic_set_add()` is set-like** ([#233](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/233)). It
  used `+=`, which appends on an array, so two calls with the same value left two copies. It now uses
  `array::add()`, and a `set<T>` field stays a set.
- **The atomic array helpers raise on a rejected statement.** `atomic_append()`, `atomic_remove()` and
  `atomic_set_add()` returned `[]` when SurrealDB rejected the write (a conflict, a failed `ASSERT`), the same
  value as an update that matched nothing, so the write was lost silently and `@retry_on_conflict` never retried.
  They now raise `TransactionConflictError` (retried by `@retry_on_conflict`) or `QueryError`.
  `atomic_append()` on a record without the field now creates `[value]`.

## What's New in 0.34.5

**Fix and SurrealDB 3.3.4 release.** No public API change.

- **Every `QuerySet.live()` filter value is now bound as a query parameter**
  ([#205](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/205)), as `exec()` already does. Some filters
  never matched, for example on a dict or a `Decimal`: the values were written into the `LIVE SELECT` text, a
  dict as a Python repr and a `Decimal` as a quoted string. This holds on auto-resubscribe after a reconnect
  too. Code that asserts on the emitted `LIVE SELECT` text now sees `$_fN` references instead of literals.
- **`Decimal` and `datetime.date` values can be bound to any query.** Both made SurrealDB 3.x reject the whole
  request (cbor2 tags 4 and 1004). A `Decimal` is now sent as SurrealDB's decimal with every digit kept, and a
  `date` as the datetime at midnight UTC (`d'YYYY-MM-DD'`); a field typed `date` reads back the same date.
- **HTTP transactions no longer rename parameters a statement did not bind**
  ([#204](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/204)). `commit()` namespaced each bound key
  with a plain text replace, so a key that prefixed a longer `$name` renamed it too and the server read `NONE`:
  with a variable `a`, `$auth.id` became `$tx_0_auth.id`. A key that is a prefix of `tx_<i>_<an earlier key>`
  (`t`, `tx`, `tx_`, `tx_<i>`, `tx_<i>_`, …; `tx_1` also hits positions 10–19) dropped the fields bound before it:
  through a model field with such a name on `save(tx=)` of a new record and `bulk_create(atomic=True)`, and through
  an edge-data keyword such as `t` or `tx_<i>` on `relate(tx=)`.
  Only whole `$key` references to the statement's own keys are renamed now. WebSocket transactions were not
  affected.
- **Known limitation: `tx.merge()` over HTTP is still broken**
  ([#251](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/251)), for a reason this release does not
  touch. It emits `MERGE { k = $k, ... }`, which SurrealDB 3.x rejects per statement, and `commit()` returns
  without an error while the server cancels the whole transaction, its other statements included. This covers
  `update(tx=)`, `merge(tx=)` without a `SurrealFunc`, and `save(tx=)` of an already-saved record whose data
  holds no `SurrealFunc` and no nested object/array, on an HTTP connection. WebSocket transactions are not
  affected.
- **`certifi` 2026.10.23 in the lock file** (GHSA-6q48-6c7w-9gw2). `certifi` is a transitive dependency, so
  upgrading the ORM does not upgrade it: run `pip install -U certifi` to get `>= 2026.10.19`. The bundle is used by
  `https://` connections made through the HTTP transport, the ORM's default (httpx trusts `certifi.where()` unless
  `SSL_CERT_FILE` or `SSL_CERT_DIR` is set); the WebSocket transport does not use `certifi`.
- **Tested against SurrealDB 3.3.4; supported range unchanged (3.2.x – 3.3.x).** The integration suite
  passes against 3.3.4 and against 3.2.6 on the 3.2 floor line. The upstream defect behind
  [#147](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/147) still reproduces on 3.3.4, so
  `Subquery` keeps its `LET` prelude.
- **The SurrealDB version monitors now pick the newest stable release by version**
  ([#234](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/234)). They took the first release the
  API listed, which is ordered by creation date: the v3.2.6 backport, cut from a newer commit than v3.3.4,
  was listed first and hid it, and the pin stayed at 3.3.0 while every daily run ended green. An API
  failure now fails the run instead.

### Maintenance releases 0.34.3 – 0.34.4

| Version | Date       | Content                                                                                          |
| ------- | ---------- | ------------------------------------------------------------------------------------------------ |
| 0.34.4  | 2026-10-20 | `multidict` 6.9.1 in the lock file (one advisory; transitive, via `aiohttp`). No library changes. |
| 0.34.3  | 2026-10-20 | `aiohttp` 3.14.4 and `yarl` 1.25.1 in the lock file (three advisories). `aiohttp` is a runtime dependency whose floor is unchanged: upgrade it in your environment. No library changes. |

## What's New in 0.34.2

**CI maintenance release.** No library code changes vs 0.34.0.

- **0.34.2** — Dependabot security updates on `main`, grouped ones included, are now synced to the `v2` LTS
  branch automatically. A grouped update had been silently skipped, leaving `v2` on six advisories until a
  manual audit (fixed in 0.21.9). Packages `v2`'s constraints hold back (such as `cbor2 <6`) now raise a
  warning instead of passing as "up to date".
- **0.34.1** — `tornado` 6.5.9 and `urllib3` 2.8.0 in the lock file (six advisories). Both are
  development-only dependencies and are not part of the installed package.

## What's New in 0.34.0

**SurrealDB 3.3 compatibility release.** No library code changes vs 0.33.5.

- **Tested against SurrealDB 3.3.0; supported range 3.2.x – 3.3.x.** The full suite passes unchanged
  against a live 3.3.0 *and* a live 3.2.4 — 2,128 unit tests, 469 integration tests per server, no
  failures. The minimum stays 3.2, so this release does not force a server upgrade.
- **Upgrading the server is still worth it**: 3.3.0 carries upstream security fixes (computed-field
  and field-permission bypasses, tenant-boundary checks on `USE`, record-auth scope) absent from 3.2.4.
- **`Subquery` keeps its `LET` prelude.** The upstream sub-SELECT `ORDER BY` + `LIMIT` defect behind
  [#147](https://github.com/EulogySnowfall/SurrealDB-ORM/issues/147) still reproduces on 3.3.0, so the
  0.32.0 workaround stays in place.

### Maintenance releases 0.33.4 – 0.33.5

| Version | Date       | Content                                                                                          |
| ------- | ---------- | ------------------------------------------------------------------------------------------------ |
| 0.33.5  | 2026-09-28 | SurrealDB pin moved to 3.3.0 by the version monitor (#211). No library changes.                  |
| 0.33.4  | 2026-09-18 | `anyio` 4.14.2 in the lock file (transitive, via `httpx`). No library changes.                   |

---

## What's New in 0.33.3

**Bug fix release** — one defect at the boundary where a value is written into a query
string instead of being bound, with two call sites (#193).

- **Inlined JSON was parsed as a regex replacement pattern.** `inline_dict_variables()`
  handed the serialised JSON to `re.sub` as a replacement *string*, which `re.sub` reads as
  a mini-pattern: `\1` is a backreference, `\g<0>` a group reference, an unknown escape an
  error. `json.dumps` emits `\uXXXX` for every non-ASCII character, so
  `raw_query(inline_dicts=True)` raised on **any accented value** — for most real data,
  "always", not "in an edge case":

  ```python
  inline_dict_variables("UPDATE t SET a = $v;", {"v": {"meta": {"k": 1}, "p": "café"}})
  # re.error: bad escape \u at position 28
  ```

  The backslash half failed *silently*, which is the worse one: `json.dumps` doubles every
  literal backslash and the replacement parsing collapsed it back, so a Windows path reached
  the database altered. Values are inserted verbatim now, through a callable replacement.

- **Live-query filters shared the defect.** `LiveSelectStream._inline_params_static` passed a
  rendered value to `re.sub` the same way. `_format_value` doubles backslashes on purpose and
  the parsing undid it, so SurrealQL read `\t` as a tab and a `QuerySet.live()` filter
  containing a backslash silently matched nothing.

- **A later variable could rewrite text inside an earlier one.** Substituting key by key
  re-scanned the JSON just inserted, so a `$b` inside a *string value* of `$a` was replaced
  too, with the winner depending on dict insertion order. One pass over the original query now.

- **Astral characters were rejected by the server.** The `ensure_ascii=True` default emits a
  UTF-16 surrogate pair, which SurrealDB 3.x refuses at parse time. Invisible to a
  `json.loads` round-trip assertion — surrogate pairs are valid JSON — so the test asserts on
  the emitted text. `ensure_ascii=False` sends the character raw.

- **An unreferenced complex variable was silently dropped**, and a lone surrogate raised a
  `UnicodeEncodeError` from inside the CBOR encoder instead of the documented `ValueError`.
  Both fixed.

- **Datetime markers expand in one pass** — 5,000 datetimes in an 0.8 MB payload went from
  2.80 s to 0.023 s.

- **New public SDK API** — `substitute_params()` and `find_param_references()`, the shared
  primitive both call sites use. It lives in `surreal_sdk` because the dependency only runs
  one way.

- **Known follow-ups** — #204 (`HTTPTransaction.commit()` renames `$auth` and every other
  built-in whose name a bound key prefixes, on every `save(tx=)` over HTTP) and #205 (on
  `main`, `LIVE SELECT` binds parameters correctly on 3.2.4, so the inline renderers are a
  2.x workaround the branch no longer needs).

## What's New in 0.33.2

**Bug fix release** — three migration defects found reviewing what 0.33.1 shipped. Two are the
dangerous kind: they produce a *wrong answer* rather than an error.

- **Table permissions now reach the database.** The `PERMISSIONS` clause was emitted as a second
  `DEFINE TABLE`, which SurrealDB rejects once the table exists, so a model declaring
  `permissions={...}` either failed loudly (0.33.1) or silently stored `PERMISSIONS NONE`.

- **`FULL` is no longer written as a silent deny.** Re-emitting a table defined with
  `FOR select FULL` produced `FOR select WHERE FULL`, which SurrealDB accepts and then evaluates as
  a field reference — it resolves to `NONE`, and a world-readable table becomes unreadable with no
  error anywhere:

  ```
  DEFINE TABLE pw PERMISSIONS FOR select WHERE FULL;   -- status OK
  RETURN !!FULL;                                       -- false
  ```

- **Rolling back a table change no longer drops the table.** The diff reused `CreateTable`, whose
  rollback is `REMOVE TABLE`, so a migration that changed one permission had a rollback that
  destroyed every row — and reported itself reversible. Redefinition is now `AlterTable`, which
  carries the definition it replaced and restores it.

- **A rollback renders a field exactly as the statement it reverses does.** `backwards()` quoted
  every `DEFAULT`, so `time::now()` came back as the string `'time::now()'`, `True` as `True`
  rather than `true`, and an apostrophe produced a parse error. It also dropped the `VALUE` clause
  entirely, which stopped an `Encrypted` column hashing and stored plaintext from then on.

- **Materialized views, `TYPE USER` tables, `COMMENT`s and relation lists** survive a redefinition
  instead of being flattened, rejected as a parse error, silently dropped, or rendered as
  `OUT ['a', 'b']`.

### Behaviour change

`makemigrations` no longer writes irreversible removals by default. A database object with no model
is not necessarily obsolete — a `RELATE` edge table, an analyzer, the migration history, or a module
that simply was not imported all look identical to a deleted model. Those operations are now
reported and held back:

```
$ surreal-orm makemigrations
Skipped 2 irreversible operation(s) with no model to justify them:
  - Drop table has_player
  - Remove analyzer english
Pass --drop-missing to apply them (irreversible).
```

Use `--drop-missing` to opt in.

### Known limitation

Migration files generated between 0.32.6 and 0.33.1 carry no `previous_value`, so their rollback
still drops the `VALUE` clause and nothing warns. Regenerate them before relying on it.

---

## What's New in 0.33.1

**Bug fix release (#171).** `makemigrations` regenerated the whole schema on every run,
by two independent routes.

- **It diffed against an empty schema.** The current state was a bare `SchemaState()`, so
  every table was re-emitted every time. It now reads the current schema through
  `DatabaseIntrospector` — the same path `schemadiff` already used. This only became viable
  once 0.33.0 fixed the producer/parser symmetry.
- **A table's default permissions read as a configured value.** SurrealDB reports
  `{"select": "NONE", ...}` for a table defined with no `PERMISSIONS` clause; comparing that
  against a model configuring nothing made every table look changed, emitting a redundant
  `CreateTable`. Both sides are normalised now.

> **Behaviour change.** `makemigrations` contacts the database by default and fails with a
> clear error when it cannot read the schema, rather than silently falling back to an empty
> one — that fallback *is* the bug. Use `--no-from-db` for a genuine first migration or when
> working offline:
>
> ```bash
> surreal-orm makemigrations --name initial --no-from-db
> ```

Generating migrations offline from the replayed migration history is tracked in #186.

## What's New in 0.33.0

**Migration introspection release (#170).** Relation fields now survive the trip from a
model to a `DEFINE FIELD` statement, and `on_delete` becomes something SurrealDB
enforces rather than a decorative annotation.

- **`ForeignKey` and `ReferencesField` introspected as `any` (#170)** — `_introspect_field`
  never unwrapped `Annotated`, so the record link was lost entirely. `FieldState`, the
  operations and the DB-side parser all already carried `reference` / `on_delete`; this one
  producer was the only thing that never filled them.

  ```python
  class Post(BaseSurrealModel):
      author: ForeignKey("User")
      citations: ReferencesField["posts"]

  # Before: DEFINE FIELD author ON posts TYPE any;
  # After:  DEFINE FIELD author ON posts TYPE option<record<users>> REFERENCE ON DELETE CASCADE;
  #         DEFINE FIELD citations ON posts TYPE option<array<record<posts>>> REFERENCE;
  ```

- **`ManyToMany` / `Relation` emitted real columns** — they are virtual (graph edges live in
  their own tables) and now define no column at all.
- **Nullability stopped at the diff boundary** — `AddField` / `AlterField` had no `nullable`
  parameter, so only `define_table()` preserved optionality and generated migrations silently
  lost it. `AlterField` also gained `previous_nullable`, `previous_reference` and
  `previous_on_delete`, without which a rollback quietly dropped the `REFERENCE` clause.
- **`schema_diff()` never converged for non-`CASCADE` strategies** — the model stored Django's
  `SET_NULL` while the database reported SurrealDB's `UNSET`, and the states compare raw
  strings. `FieldState` now stores the keyword the database reports back.
- **`inspectdb` turned a scalar foreign key into an array** — every `reference=True` field was
  mapped to `ReferencesField` (`array<record<T>>`), so a generated model re-introspected into a
  destructive scalar→array `AlterField`. Arity now decides: scalar `record<T>` → `ForeignKey`.

**New:** `OnDelete`, a public type alias exported from `surreal_orm` — `ForeignKey` accepts
SurrealDB's vocabulary (`UNSET`, `REJECT`, `IGNORE`) alongside Django's. Plus
`AddField.from_field_state()` / `AlterField.from_field_states()`, the single place a
`FieldState` becomes operation arguments.

> **Behaviour change.** `on_delete` used to be decorative — the column landed as `any` with no
> `REFERENCE` clause, so nothing was applied. SurrealDB enforces it now, so a `ForeignKey` left
> at the default `on_delete="CASCADE"` means deleting the referenced record deletes the
> referencing one. Use `on_delete="IGNORE"` for a link that should stay decorative.
>
> **On upgrading**, the first `schema_diff` / `makemigrations` emits one-time `REMOVE FIELD`
> statements for the `ManyToMany` / `Relation` columns existing databases physically carry, plus
> `any -> option<record<...>>` alters. No data is lost — the ORM never read those columns — but
> review the generated migration rather than applying it blind.

## What's New in 0.32.7

**Bug fix release** — foreign key values never reached the database as record links, and
Django's `on_delete` vocabulary generated invalid DDL. Both were reported in #169.

- **`ForeignKey` values are coerced to `RecordId` (#169, #174).** A `ForeignKey` holds a
  `"table:id"` string in Python, but nothing converted it at the wire boundary — so a
  `record<>` column rejected the write, and a filter compared a string against a record
  value and quietly returned nothing:

  ```python
  # Before: rejected — a record<fk_authors> column will not take a string
  await Article(title="Hello", author="fk_authors:alice").save()
  # Before: the row exists, yet the filter matches nothing
  await Article.objects().filter(author="fk_authors:alice").exec()  # []
  ```

  Every write path (`save`, `merge`, `update`, `bulk_update`, `upsert`, `bulk_upsert`) and
  every whole-record lookup (`exact`, `in`, `not_in`, including inside `Q`) now converts the
  value. Four interchangeable forms are accepted, mixable within one collection:

  ```python
  Article(author=alice)                                   # model instance
  Article(author="fk_authors:alice")                      # full "table:id"
  Article(author="alice")                                 # bare ID, qualified via the field
  Article(author=RecordId(table="fk_authors", id="alice"))

  Article.objects().filter(author__in=[alice, "bob", RecordId(...)])
  ```

  String lookups (`contains`, `startswith`, `regex`, ...), `isnull`, and explicit `$var`
  references bound via `.variables()` are deliberately left uncoerced.

- **Aliased foreign keys are filtered correctly.** The worst of the three defects, because it
  returned a *wrong answer* rather than an error: an aliased `ForeignKey` was written as a
  record link but filtered as a plain string, so the query came back empty with nothing to
  signal why. `get_foreign_key_columns()` now resolves a foreign key under its database
  column name too.

- **`on_delete` maps to SurrealDB's vocabulary.** Django's literals passed through verbatim
  into DDL, which SurrealDB rejects — it takes `CASCADE | UNSET | REJECT | IGNORE | THEN`.
  `SET_NULL` → `UNSET`, `PROTECT` → `REJECT`, native keywords unchanged. The Django literals
  remain the API; both vocabularies are accepted.

- **Clearer error on an unsaved reference.** Assigning an unsaved instance reported
  `Input should be a valid string`; it now raises `cannot reference an unsaved Author; save
  it first`. The write and filter paths previously bound the model object straight into the
  query — they raise now too.

- **New:** `instance.record_id`, the reserved record-identity property (the `Model.pk`
  analog), returning a `RecordId` ready to bind against a `record<>` column in `raw_query()`.
  Plus the `to_record_id()`, `record_link_to_str()` and `get_foreign_key_columns()` helpers.

---

## What's New in 0.32.6

**Bug fix release** — a CBOR decoding bug in the SDK, a migration operation that never did
anything, and the CI monitor that pinned pre-release SurrealDB versions.

> **0.32.3, 0.32.4 and 0.32.5 are automation artifacts.** Each was published by the release
> pipeline off an auto-merged monitor PR that moved the SurrealDB pin to a **pre-release**
> (`3.3.0-beta.1` → `beta.2` → `beta.3`). The wheels behave identically to 0.32.2 —
> `.surrealdb-version` and `devops/docker-compose.yml` don't ship in the package — but the
> library was declaring support for, and running CI against, a beta database.

### SDK

- **Datetimes came back as a pair of ints outside typed model fields (#165)** — SurrealDB 3.x
  encodes CBOR tag 12 as a compact `[seconds, nanoseconds]` pair rather than an ISO 8601 string,
  and the decoder only handled the string form. Anywhere the ORM does not coerce a value from its
  model annotation — `raw_query()` results, datetimes nested inside an object field — the value
  surfaced as `(1739422800, 0)` instead of a `datetime`:

  ```python
  rows = await Event.raw_query("SELECT * FROM events;")
  rows[0]["occurred_at"]          # before: (1739422800, 0)   after: datetime(..., tzinfo=utc)
  rows[0]["payload"]["at"]        # before: (1739422800, 0)   after: datetime(..., tzinfo=utc)
  ```

  Fields declared `datetime` on a model were never affected — the ORM already rescued those.

  > **If you worked around this**, remove the workaround before upgrading: code that unpacked the
  > tuple (`seconds, _ = row["occurred_at"]`) now receives a `datetime` and will break.

  Sub-second precision is preserved to the microsecond, which is all a Python `datetime` can hold;
  the remaining nanoseconds are truncated. A datetime outside Python's year 1–9999 range is
  returned as the raw pair instead of raising, so one unrepresentable value can no longer abort the
  decoding of the whole response.

### Migrations

Addresses group 1 of #162.

- **`AlterField` never altered anything** — it emitted a plain `DEFINE FIELD`, which on
  SurrealDB 3.x does not update an existing field: the server answers `The field 'x' already
  exists` and leaves the definition untouched. `backwards()` had the same defect, so rollbacks
  were no-ops too. Both now emit `DEFINE FIELD OVERWRITE`. `AddField` deliberately keeps failing
  on an existing field — that is a real conflict, not something to overwrite.

- **The executor hid statement-level failures** — `client.query()` raises only on an RPC-level
  failure, and a rejected statement rides back inside a *successful* RPC as `status: ERR` per
  statement. That is why the broken `AlterField` reported success, and it hid failures inside
  `DataMigration` and `RawSQL` bodies just as effectively. Every statement is now checked and a
  failure raises `MigrationStatementError`:

  ```python
  from surreal_orm.migrations import MigrationExecutor, MigrationStatementError

  try:
      await MigrationExecutor(Path("migrations")).migrate()
  except MigrationStatementError as exc:
      print(f"Migration aborted: {exc}")
  ```

  > **Upgrade note:** migrations that used to report success while silently failing now raise.
  > Migrations are not wrapped in a transaction, so a mid-migration failure leaves the earlier
  > operations applied and the migration unrecorded — the next `migrate()` replays it in full.

### CI

- **The v3 monitor pinned pre-releases (#163)** — its release query deliberately included
  betas and RCs, left over from the 3.0 alpha migration. Once 3.3.0 entered beta it started
  pinning `3.3.0-beta.x` as the version the library declares support for and tests against,
  and because a pin bump auto-merges into a version bump, it burned three PyPI releases.
  The query now filters `prerelease`/`draft`, matching what the v2 monitor always did.

  `sort -V` made this worse rather than catching it: it ranks `3.3.0-beta.3` **above**
  `3.3.0`, so the beta pin would have refused every subsequent stable release as a
  "downgrade" and stayed stuck indefinitely. Both monitors now reject a pre-release
  candidate outright — which also covers the manual `workflow_dispatch` input, that bypasses
  the API query entirely — and treat any stable release as superseding a pre-release pin.

  The pin is restored to **3.2.4**. `tests/test_surrealdb_monitor.py` covers both directions.

  **The recurring lesson is the cascade, not the individual bug** (third occurrence after
  #155/#156): an auto-merged monitor PR reaches PyPI with no human in the loop, so what the
  monitors are *allowed to propose* matters more than the release gate does.

---

## What's New in 0.32.2

**CI fix + documentation release** — no library code changes vs 0.32.0.

> **0.32.1 was an automation artifact.** The monitor's downgrade PR (#155) was auto-merged, which made the release pipeline open, merge, tag and publish its own version bump (#156) before the problem was caught. The published wheel behaves identically to 0.32.0 — the only changes were `.surrealdb-version` and `devops/docker-compose.yml`, neither of which ships in the package. Upgrade to 0.32.2 for the actual fix.

- **The version monitors downgraded the SurrealDB pin (#155)** — both monitors decided "an update is available" with a plain string inequality, and *different* is not *newer*. SurrealDB published 3.2.1–3.2.3 as image tags without matching GitHub Release entries, so the newest v3.x **release** read `3.2.0` while the pin already read `3.2.3` — and the monitor opened, then auto-merged, a PR moving the pin **backwards**. A lexical compare was also wrong across digit widths (`2.10.0` sorts *below* `2.6.5` as a string, so the v2 monitor would have skipped a real upgrade). Both monitors now compare with `sort -V` and only act on a strictly newer version; the pin is restored to **3.2.3**. `tests/test_surrealdb_monitor.py` extracts the workflow's own shell block and runs it against a table of version pairs.
- **`v2` branch protection restored (#153)** — the `V2 LTS Protection` ruleset targeted `refs/heads/V2` while the branch is `v2`, so it matched nothing and `v2` ran unprotected. That also broke `gh pr merge --auto` for every v2 version-bump PR, stalling the LTS release chain for a week.
- **Documentation** — `0.31.14` was released but never documented (backfilled here), the `0.32.0` date is corrected to its actual release date, the compatibility table is refreshed to 3.2.x, and `docs/roadmap.md` no longer claims 0.32.0 is the "Graph Power" milestone (that work moves to 0.33.0).

## What's New in 0.32.0

> ### ⚠️ Two breaking changes
>
> 1. **SurrealDB 3.2+ is required.** 3.1.x and earlier are no longer supported or tested. The pin moves
>    from `3.1.5` to `3.2.3` (`.surrealdb-version`, `devops/docker-compose.yml`). **Upgrade your database
>    first**, or pin `surrealdb-orm<0.32`.
> 2. **`Subquery` emits different SQL** — a `LET` prelude instead of an inline sub-SELECT. The Python API
>    and results are unchanged; only code asserting on the generated SQL string needs updating.

See [CHANGELOG.md](CHANGELOG.md) for the full detail.

- **`Subquery` returned wrong results on SurrealDB 3.2.x (#147)** — 3.2.x evaluates an inline uncorrelated sub-SELECT once per outer row while sharing its `LIMIT` budget across those evaluations, so a subquery combining `ORDER BY` **and** `LIMIT` produced a value for only some rows and `[]` for the rest, making `filter(field=Subquery(...))` match nothing. The corruption was non-deterministic (~75% of executions). **This is an upstream SurrealDB bug, still unfixed in 3.2.3** — the ORM now works around it.
- **Subqueries are hoisted into a `LET` binding (breaking: generated SQL changed)** — evaluated exactly once, which is correct on every version:

  ```sql
  -- before
  SELECT * FROM orders WHERE user_id IN (SELECT VALUE id FROM users WHERE is_active = $_f0);

  -- now
  LET $_sq0 = (SELECT VALUE id FROM users WHERE is_active = $_f0);
  SELECT * FROM orders WHERE user_id IN $_sq0;
  ```

  The Python API is unchanged and results are identical — only code asserting on the generated SQL string is affected. `QuerySet.live()` keeps the inline form, since a `LIVE SELECT` WHERE clause cannot carry a prelude.
- **SurrealDB pin moves to 3.2.3** — `.surrealdb-version` and `devops/docker-compose.yml`. SurrealDB 2.x remains served by the `v2` branch.
- **The version monitors never filed their failure issue (#146)** — `create-failure-issue` runs only when `test-new-version` fails, but its `if:` had no status-check function, and GitHub implicitly ANDs `success()` into such conditions, so the job was skipped precisely when it was meant to run. Both monitors had failed daily since ~2026-07-15 without ever opening an issue. New workflow lint tests (`tests/test_workflow_conditions.py`) prevent the bug class from returning.
- **Dependency refresh** — notably `aiohttp` 3.14.3, `cbor2` 6.1.3, `mypy` 2.3.0, `pytest` 9.1.1, `ruff` 0.16.0.

## What's New in 0.31.14

**Automated security patch** — no library code changes.

- **`aiohttp` 3.14.1 → 3.14.3** (#149, Dependabot auto-merge), followed by the automated version bump (#150). `aiohttp` is the WebSocket transport for `surreal_sdk`. The same bump was synced to the `v2` branch (#151); its version-bump PR then stalled for a week on the auto-merge bug fixed in 0.32.0 (#153).

## What's New in 0.31.13

**Bug-fix release** — two correctness fixes (thanks [@rmortes](https://github.com/rmortes)).
See [CHANGELOG.md](CHANGELOG.md) for the full detail.

- **Denied / missing `UPDATE` and `merge()` now raise instead of silently no-opping (#135)** — on a table with row-level `PERMISSIONS`, a write the current user isn't allowed to make (or one targeting a row that no longer exists) makes SurrealDB return an *empty* result, not an error. `save()` on a persisted instance and `merge()` previously discarded that and returned `self`, so a denied update looked identical to success. All non-deferred write paths now raise `SurrealDbError`; a new `BaseTransaction.defers_results` keeps HTTP-transaction behaviour unchanged.
- **`istartswith` / `iendswith` are now actually case-insensitive (#134)** — they previously compiled to the same SurrealQL as `startswith` / `endswith`, so `name__istartswith="ali"` did not match `"Alice"`. Both sides are now lowercased (mirroring `icontains`).

## What's New in 0.31.7 → 0.31.12

**Maintenance / dependency releases** — no library code changes; runtime behaviour
is identical across this range. See [CHANGELOG.md](CHANGELOG.md) for the full detail.

| Version | Change |
| ------- | ------ |
| **0.31.7** | Validated against **SurrealDB 3.1.4** (test/CI target + Docker image) (#121). |
| **0.31.8** | Dependency: `aiohttp` 3.14.0 → 3.14.1 (WebSocket transport runtime dep) (#123). |
| **0.31.9** | Validated against **SurrealDB 3.1.5** (test/CI target + Docker image) (#128). |
| **0.31.10** | Dependency: `tornado` 6.5.6 → 6.5.7 (transitive dev-group dep) (#127). |
| **0.31.11** | CI: `actions/checkout` 6 → 7 (#132). |
| **0.31.12** | CI: `actions/setup-python` 6 → 7 (#136). |

## What's New in 0.31.6

**CI / maintenance release** — no library code changes vs 0.31.5. Integrates the
open Dependabot updates and fixes the release-automation deadlock that kept them
from auto-merging. See [CHANGELOG.md](CHANGELOG.md) for the full detail.

- **Fixed the Dependabot auto-merge deadlock** — the `Auto-merge & Tag` job waited on `gh pr checks --watch`, which includes the job's _own_ check, so it waited on itself until the 6h job timeout and never merged. Tests were green the whole time; this was never a test or version-bump failure. Gating now relies on `gh pr merge --auto`.
- **Dependency bumps** — `dependabot/fetch-metadata` 2 → 3 (#115), `codecov/codecov-action` 5 → 7 (#116).
- **Dependabot now ignores `cbor2` major bumps on `v2`** — that LTS branch is pinned `<6` on purpose (6.x breaks SurrealDB 2.x CBOR).

---

## What's New in 0.31.5

**Documentation & maintenance release** — no library code changes vs 0.31.4. It
brings the changelog and this README up to date across the whole 0.31.x line and
corrects stale dates. See [CHANGELOG.md](CHANGELOG.md) for the full detail.

### 0.31.x at a glance (0.31.0 → 0.31.4)

| Version    | Highlights                                                                                                                                                                                                                             |
| ---------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **0.31.0** | First PyPI release for SurrealDB 3.0 — `RebuildIndex`, GraphQL config (`DefineGraphQLConfig` / `RemoveGraphQLConfig`), bearer access (`DefineBearerAccess`), and `QuerySet.upsert()` / `bulk_upsert()` with `ON DUPLICATE KEY UPDATE`. |
| **0.31.1** | Security: `cbor2` 5.8.0 → 5.9.0; CI / release-automation fixes.                                                                                                                                                                        |
| **0.31.2** | **Critical** — fixed a cbor2 6.x incompatibility that broke every CBOR RPC (surfaced as `401 Unauthorized`); raised security dependency floors (`aiohttp>=3.12`, `pydantic>=2.11`, `httpx>=0.28`, `cbor2>=6.1.2`).                     |
| **0.31.3** | Validated against **SurrealDB 3.1.3** (test/CI target + Docker image).                                                                                                                                                                 |
| **0.31.4** | Fixed intermittent integration-suite **401s caused by JWT `nbf` clock skew** (issue #101); dependency refresh that also cleared the Pygments ReDoS advisory.                                                                           |

> **Upgrading from 0.31.0 / 0.31.1?** 0.31.2 is an important fix: under `cbor2>=6`, earlier versions fail **all** authenticated CBOR operations with `401 Unauthorized`. Move to ≥ 0.31.2 (ideally the latest 0.31.x).

---

## What's New in 0.31.0

### REBUILD INDEX Migration Operation

```python
from surreal_orm import RebuildIndex

# Rebuild after bulk import or index change
RebuildIndex(table="documents", name="idx_embedding")
RebuildIndex(table="articles", name="idx_fts", if_exists=True)
# Generates: REBUILD INDEX idx_embedding ON documents;
```

### GraphQL Configuration (SurrealDB 3.0)

```python
from surreal_orm import DefineGraphQLConfig, RemoveGraphQLConfig

# Enable GraphQL for all tables and functions
DefineGraphQLConfig(tables_mode="AUTO", functions_mode="AUTO")

# Include specific tables only
DefineGraphQLConfig(tables_mode="INCLUDE", tables_list=["users", "orders"])

# Exclude certain tables
DefineGraphQLConfig(tables_mode="EXCLUDE", tables_list=["audit_log"])
```

### Bearer Access (SurrealDB 3.0)

Machine-to-machine authentication with API keys via `DEFINE ACCESS ... TYPE BEARER`:

```python
from surreal_orm import DefineBearerAccess, AccessType

# Migration: define bearer access
DefineBearerAccess(name="api_key", duration_grant="30d", duration_session="1h")

# Issue and revoke bearer keys
key_info = await ServiceAccount.grant_bearer_key(user_id="service_accounts:worker1")
await ServiceAccount.revoke_bearer_key("key:abc123")
```

### UPSERT ON DUPLICATE KEY UPDATE

```python
from surreal_orm import SurrealFunc

# Insert or update on conflict
user = await User.objects().upsert(
    defaults={"name": "Alice", "login_count": 1},
    id="user:alice",
    on_conflict={"login_count": SurrealFunc("login_count + 1")},
)

# Bulk upsert with conflict handling
results = await User.objects().bulk_upsert(
    users,
    on_conflict={"login_count": SurrealFunc("login_count + 1")},
    atomic=True,
)
```

---

## What's New in 0.30.0b1

### Refresh Token Flow (SurrealDB 3.0)

`signup()` and `signin()` now return `AuthResult` — a backward-compatible result type that carries the refresh token alongside the access token.

Refresh tokens require the `WITH REFRESH` clause on your `DEFINE ACCESS` statement (placed after `SIGNIN(...)`, before `DURATION`):

```sql
DEFINE ACCESS user_auth ON DATABASE TYPE RECORD
    SIGNUP (CREATE users SET email = $email, password = crypto::argon2::generate($password))
    SIGNIN (SELECT * FROM users WHERE email = $email AND crypto::argon2::compare(password, $password))
    WITH REFRESH
    DURATION FOR TOKEN 15m, FOR SESSION 12h, FOR GRANT 30d;
```

```python
# New (recommended)
result = await User.signup(email="alice@b.com", password="secret", name="Alice")
result.token          # JWT access token
result.refresh_token  # Refresh token (prefixed "surreal-refresh-...")

# Backward-compatible (still works)
user, token = await User.signup(email="alice@b.com", password="secret", name="Alice")

# Exchange refresh token for new access token (token rotation)
result = await User.refresh_access_token(stored_refresh_token)
result.token          # New JWT access token
result.refresh_token  # New refresh token (old one is revoked)
```

### DEFINE API Migration Support (SurrealDB 3.0)

New `DefineApi` and `RemoveApi` migration operations for SurrealDB 3.0's REST API endpoints:

```python
from surreal_orm import DefineApi

DefineApi(
    name="/users/list",
    method="GET",
    handler="SELECT * FROM users",
)
# Generates: DEFINE API /users/list METHOD GET THEN (SELECT * FROM users);
```

### Record References Field (SurrealDB 3.0)

New `ReferencesField` for SurrealDB 3.0's `REFERENCE` clause on `DEFINE FIELD`, with `ON DELETE` strategies:

```python
from surreal_orm import ReferencesField

class Author(BaseSurrealModel):
    name: str
    books: ReferencesField["books"]
    # → DEFINE FIELD books ON author TYPE option<array<record<books>>> REFERENCE;

class License(BaseSurrealModel):
    owner: ReferencesField["person", "CASCADE"]
    # → DEFINE FIELD owner ON license TYPE option<record<person>> REFERENCE ON DELETE CASCADE;
```

### Branch Guard Protection

CI now blocks PRs from v2-related branches (`v2`, `0.20.*`, `chore/surrealdb-2x-*`) into `main`.

---

## What's New in 0.30.0a2

### Dual-Branch Security Monitoring

`main` now manages SurrealDB security monitoring for **both** branches:

- **`surrealdb-security.yml`** — Monitors SurrealDB 3.X releases, creates PRs targeting `main`
- **`surrealdb-v2-security.yml`** — Monitored SurrealDB 2.X releases, checked out `v2` code and created PRs targeting `v2` (removed in #707: the `v2` line ended at 0.21.62)

GitHub Actions only executes scheduled (cron) workflows from the default branch. Since `main` is the default branch, the V2 monitor must live here. The two workflows run 30 minutes apart to avoid resource contention.

---

## What's New in 0.30.0-alpha

### SurrealDB 3.0 Compatibility

This release upgrades the ORM and SDK to target **SurrealDB >= 3.0**. A `v2` branch is maintained for SurrealDB 2.x compatibility.

**Breaking changes from SurrealDB 3.0:**

- **Auth token format** — `signin()`/`signup()` now return `{access, refresh}` dict (with `WITH REFRESH`) or `{token}` dict (without). New `AuthResponse.refresh_token` field added.
- **KNN vector search** — `similar_to()` now always includes the EF parameter: `<|K,EF|>` (default ef=100). The `<|K|>` syntax no longer works.
- **`SEARCH ANALYZER` → `FULLTEXT ANALYZER`** — Migration SQL generation and parsers updated.
- **`MTREE` index removed** — Only `HNSW` vector indexes supported.
- **Time function renames** — `time::from::*` → `time::from_*`, `time::is::leap_year` → `time::is_leap_year`
- **`type::thing()` → `type::record()`** — Auth module updated.
- **Non-existent tables return errors** — Namespace/database are now auto-created via `DEFINE ... IF NOT EXISTS` after signin.
- **Nullable type format** — Schema introspection handles `none | T` (SurrealDB 3.0) alongside `option<T>` (v2.x).

```python
# No code changes needed for most users — the ORM handles the differences.
# Just upgrade SurrealDB to v3.0+ and update to surrealdb-orm 0.30.0.

# Auth now returns refresh token (optional)
from surreal_sdk.types import AuthResponse
# response.token, response.refresh_token

# KNN search — ef parameter now always included (default 100)
docs = await Document.objects().similar_to("embedding", vec, limit=10).exec()
# Generates: WHERE embedding <|10,100|> $_knn_vec
```

## What's New in 0.14.4

### Fix: Datetime Serialization Round-Trip

Python `datetime` objects now survive `save()` / `merge()` round-trips as native SurrealDB datetime values. Previously, datetimes were serialized as plain ISO strings, causing silent type mismatches with `TYPE datetime` schema fields.

```python
from datetime import UTC, datetime

class Event(BaseSurrealModel):
    model_config = SurrealConfigDict(table_name="events")
    occurred_at: datetime | None = None

event = Event(occurred_at=datetime.now(UTC))
await event.save()  # datetime now correctly encoded via CBOR datetime tag

loaded = await Event.objects().get(event.id)
assert isinstance(loaded.occurred_at, datetime)  # True — no more plain strings
```

### Generic `QuerySet[T]` — Full Type Inference

`QuerySet` is now generic. All terminal methods return properly typed model instances:

```python
# Before (v0.14.3): user is Any — no type inference
user = await User.objects().get("user:alice")

# After (v0.14.4): user is User — full IDE autocomplete and mypy checking
user = await User.objects().get("user:alice")
user.name  # IDE knows this is a str
```

### Typed `get_related()` via `@overload`

Return type is now inferred from the `model_class` parameter:

```python
# Returns list[Book] — fully typed
books = await author.get_related("wrote", direction="out", model_class=Book)

# Returns list[dict[str, Any]] — raw dicts when no model_class
raw = await author.get_related("wrote", direction="out")
```

---

## What's New in 0.14.3

### Fix: Large Nested Dict Parameter Binding (Issue #55)

SurrealDB v2.6's CBOR parameter binding silently drops complex nested structures — dicts with nested dicts/lists arrive as `{}` on the server. Two fixes:

- **`save()` auto-routing** — Complex nested data is now automatically routed through a SET-clause query path where each field is bound as a separate variable, avoiding the problematic single-object CBOR binding.

  ```python
  class GameSession(BaseSurrealModel):
      model_config = SurrealConfigDict(table_name="game_sessions")
      game_state: dict | None = None  # Large nested dict (~20KB+)

  session = GameSession(game_state={"players": [...], "deck": [...], "nested": {...}})
  await session.save()  # Automatically uses SET-clause path
  ```

- **`raw_query(inline_dicts=True)`** — New parameter that inlines complex dict/list variables as JSON in the query string, bypassing CBOR parameter binding entirely.

  ```python
  large_state = {"players": [...], "deck": [...], "melds": {...}}
  results = await GameSession.raw_query(
      "UPSERT game_sessions:test SET game_state = $state",
      variables={"state": large_state},
      inline_dicts=True,  # Inlines $state as JSON in the query
  )
  ```

---

## What's New in 0.14.2

### Production Fixes

Five improvements from real production usage (FastAPI + SurrealDB, multi-pod K8s):

- **CBOR None → NONE Encoding** — Python `None` is now correctly encoded as SurrealDB `NONE` (absent field) instead of `NULL`. Fixes `option<T>` rejection on SCHEMAFULL tables and large nested dict parameter binding failures.

- **Token Validation Cache** — `validate_token()` now uses an in-memory TTL cache (default 300s) to avoid ephemeral HTTP connections on every call. New `validate_token_local()` decodes JWT locally without any network call.

  ```python
  # Cached validation — no network call on cache hit
  record_id = await User.validate_token(token)

  # Local JWT decode — zero network calls (trusted backend only)
  record_id = User.validate_token_local(token)

  # Cache management
  User.configure_token_cache(ttl=600)
  User.invalidate_token_cache()
  ```

- **`validate_assignment=True`** — Pydantic now auto-validates field assignments, so `event.started_at = "2026-02-13T10:00:00Z"` is auto-coerced to `datetime`.

- **`flexible_fields` Config** — Discoverable way to mark fields as `FLEXIBLE TYPE` in migrations:

  ```python
  class GameSession(BaseSurrealModel):
      model_config = SurrealConfigDict(
          table_name="game_sessions",
          schema_mode="SCHEMAFULL",
          flexible_fields=["game_state", "metadata"],
      )
      game_state: dict | None = None   # → DEFINE FIELD FLEXIBLE TYPE option<object>
  ```

---

## What's New in 0.14.1

### Typed Functions API Documentation

- **Typed Functions API in Notebook 08** — Added comprehensive `db.fn.*` examples covering math, string, time, crypto, and array functions, plus dynamic namespace resolution and SQL inspection. Notebook reordered from simple to complex.

  ```python
  db = await SurrealDBConnectionManager.get_client()

  sqrt = await db.fn.math.sqrt(144)             # 12.0
  upper = await db.fn.string.uppercase("hello")  # "HELLO"
  now = await db.fn.time.now()                    # server timestamp
  sha = await db.fn.crypto.sha256("data")         # hash string
  arr = await db.fn.array.distinct([1, 2, 2, 3])  # [1, 2, 3]
  ```

---

## What's New in 0.14.0

### Testing & Developer Experience (Alpha → Beta)

This release transitions the ORM from **Alpha to Beta** and adds first-class testing and debugging utilities.

- **Test Fixtures** — Declarative test data with automatic cleanup

  ```python
  from surreal_orm.testing import SurrealFixture, fixture

  @fixture
  class UserFixtures(SurrealFixture):
      alice = User(name="Alice", role="admin")
      bob = User(name="Bob", role="player")

  async with UserFixtures.load() as fixtures:
      assert fixtures.alice.get_id() is not None
  # Automatic cleanup on exit
  ```

- **Model Factories** — Factory Boy-style data generation (zero dependencies)

  ```python
  from surreal_orm.testing import ModelFactory, Faker

  class UserFactory(ModelFactory):
      class Meta:
          model = User

      name = Faker("name")
      email = Faker("email")
      age = Faker("random_int", min=18, max=80)
      role = "player"

  user = UserFactory.build()            # In-memory (unit tests)
  user = await UserFactory.create()     # Saved to DB (integration tests)
  users = await UserFactory.create_batch(50)
  ```

- **QueryLogger** — Profile and debug ORM queries

  ```python
  from surreal_orm.debug import QueryLogger

  async with QueryLogger() as logger:
      users = await User.objects().filter(role="admin").exec()
      await user.save()

  for q in logger.queries:
      print(f"{q.sql} — {q.duration_ms:.1f}ms")
  print(f"Total: {logger.total_queries} queries, {logger.total_ms:.1f}ms")
  ```

- **15 Jupyter Notebooks** — Comprehensive examples covering all ORM features, from setup to testing

---

## What's New in 0.13.0

### Events, Geospatial, Materialized Views & TYPE RELATION

- **DEFINE EVENT** — Server-side triggers in migrations

  ```python
  from surreal_orm import DefineEvent

  DefineEvent(
      name="email_audit", table="users",
      when="$before.email != $after.email",
      then="CREATE audit_log SET table = 'user', record = $value.id, action = $event",
  )
  ```

- **Geospatial Fields** — Typed geometry fields and proximity queries

  ```python
  from surreal_orm.fields import PointField, PolygonField
  from surreal_orm.geo import GeoDistance

  class Store(BaseSurrealModel):
      name: str
      location: PointField          # geometry<point>
      delivery_area: PolygonField   # geometry<polygon>

  # Proximity search: stores within 5km
  nearby = await Store.objects().nearby(
      "location", (-73.98, 40.74), max_distance=5000
  ).exec()

  # Distance annotation
  stores = await Store.objects().annotate(
      dist=GeoDistance("location", (-73.98, 40.74)),
  ).order_by("dist").limit(10).exec()
  ```

- **Materialized Views** — Read-only models backed by `DEFINE TABLE ... AS SELECT`

  ```python
  class OrderStats(BaseSurrealModel):
      model_config = SurrealConfigDict(
          table_name="order_stats",
          view_query="SELECT status, count() AS total, math::sum(amount) AS revenue FROM orders GROUP BY status",
      )
      status: str
      total: int
      revenue: float

  # Auto-maintained by SurrealDB — read-only queries only
  stats = await OrderStats.objects().all()
  await stats[0].save()  # TypeError: Cannot modify materialized view
  ```

- **TYPE RELATION** — Enforce graph edge constraints in migrations

  ```python
  class Likes(BaseSurrealModel):
      model_config = SurrealConfigDict(
          table_type=TableType.RELATION,
          relation_in="person",
          relation_out=["blog_post", "book"],
          enforced=True,
      )
  ```

---

## What's New in 0.12.0

### Vector Search & Full-Text Search

- **Vector Similarity Search** — KNN search with HNSW indexes for AI/RAG pipelines

  ```python
  from surreal_orm.fields import VectorField

  class Document(BaseSurrealModel):
      title: str
      embedding: VectorField[1536]

  # KNN similarity search (top 10 nearest neighbours)
  docs = await Document.objects().similar_to(
      "embedding", query_vector, limit=10
  ).exec()

  # Combined with filters
  docs = await Document.objects().filter(
      category="science"
  ).similar_to("embedding", query_vector, limit=5).exec()
  ```

- **Full-Text Search** — BM25 scoring, highlighting, and multi-field search

  ```python
  from surreal_orm import SearchScore, SearchHighlight

  results = await Post.objects().search(title="quantum").annotate(
      relevance=SearchScore(0),
      snippet=SearchHighlight("<b>", "</b>", 0),
  ).exec()
  ```

- **Hybrid Search** — Reciprocal Rank Fusion combining vector + FTS

  ```python
  results = await Document.objects().hybrid_search(
      vector_field="embedding", vector=query_vec, vector_limit=20,
      text_field="content", text_query="machine learning", text_limit=20,
  )
  ```

- **Analyzer & Index Operations** — `DefineAnalyzer`, HNSW and BM25 index support in migrations

---

## What's New in 0.11.0

### Advanced Queries & Caching

- **Subqueries** — Embed a QuerySet as a filter value in another QuerySet
- **Query Cache** — TTL-based caching with automatic invalidation on writes
- **Prefetch Objects** — Fine-grained control over related data prefetching

---

## What's New in 0.10.0

### Schema Introspection & Multi-Database Support

- **Schema Introspection** - Generate Python model code from an existing SurrealDB database

  ```python
  from surreal_orm import generate_models_from_db, schema_diff

  # Generate Python model code from existing database
  code = await generate_models_from_db(output_path="models.py")

  # Compare Python models against live database schema
  operations = await schema_diff(models=[User, Order, Product])
  for op in operations:
      print(op)  # Migration operations needed to sync
  ```

  - `DatabaseIntrospector` parses `INFO FOR DB` / `INFO FOR TABLE` into `SchemaState`
  - `ModelCodeGenerator` converts `SchemaState` to fully-typed Python model source code
  - Handles generic types (`array<string>`, `option<int>`, `record<users>`), VALUE/ASSERT expressions, encrypted fields, FLEXIBLE, READONLY
  - CLI: `surreal-orm inspectdb` and `surreal-orm schemadiff`

- **Multi-Database Support** - Named connection registry for routing models to different databases

  ```python
  from surreal_orm import SurrealDBConnectionManager

  # Register named connections
  SurrealDBConnectionManager.add_connection("default", url=..., ns=..., db=...)
  SurrealDBConnectionManager.add_connection("analytics", url=..., ns=..., db=...)

  # Model-level routing
  class AnalyticsEvent(BaseSurrealModel):
      model_config = SurrealConfigDict(connection="analytics")

  # Context manager override (async-safe)
  async with SurrealDBConnectionManager.using("analytics"):
      events = await AnalyticsEvent.objects().all()
  ```

  - `ConnectionConfig` frozen dataclass for immutable connection settings
  - `using()` async context manager with `contextvars` for async safety
  - Full backward compatibility: `set_connection()` delegates to `add_connection("default", ...)`
  - `list_connections()`, `get_config()`, `remove_connection()` registry management

---

## What's New in 0.9.0

### ORM Real-time Features: Live Models + Change Feed

- **Live Models** - Real-time subscriptions at the ORM level yielding typed Pydantic model instances

  ```python
  from surreal_orm import LiveAction

  async with User.objects().filter(role="admin").live() as stream:
      async for event in stream:
          match event.action:
              case LiveAction.CREATE:
                  print(f"New admin: {event.instance.name}")
              case LiveAction.UPDATE:
                  print(f"Updated: {event.instance.email}")
              case LiveAction.DELETE:
                  print(f"Removed: {event.record_id}")
  ```

  - `ModelChangeEvent[T]` with typed `instance`, `action`, `record_id`, `changed_fields`
  - Full QuerySet filter integration (WHERE clause + parameterized variables)
  - `auto_resubscribe=True` for seamless WebSocket reconnect recovery
  - `diff=True` for receiving only changed fields

- **Change Feed Integration** - HTTP-based CDC for event-driven microservices

  ```python
  async for event in User.objects().changes(since="2026-01-01"):
      await publish_to_queue({
          "type": f"user.{event.action.value.lower()}",
          "data": event.raw,
      })
  ```

  - Stateless, resumable with cursor tracking
  - Configurable `poll_interval` and `batch_size`
  - No WebSocket required (works over HTTP)

- **`post_live_change` signal** - Fires for external database changes (separate from local CRUD signals)

  ```python
  from surreal_orm import post_live_change, LiveAction

  @post_live_change.connect(Player)
  async def on_player_change(sender, instance, action, **kwargs):
      if action == LiveAction.CREATE:
          await ws_manager.broadcast({"type": "player_joined", "name": instance.name})
  ```

- **WebSocket Connection Manager** - `get_ws_client()` creates a lazy WebSocket connection alongside HTTP

---

## What's New in 0.8.0

### Auth Module Fixes + Computed Fields

- **Ephemeral Auth Connections** (Critical) - `signup()`, `signin()`, and `authenticate_token()` no longer corrupt the singleton connection. They use isolated ephemeral connections.

- **Configurable Access Name** - Access name is configurable via `access_name` in `SurrealConfigDict` (was hardcoded to `{table}_auth`)

- **`signup()` Returns Token** - Now returns `tuple[Self, str]` (user + JWT token), matching `signin()`

  ```python
  user, token = await User.signup(email="alice@example.com", password="secret", name="Alice")
  ```

- **`authenticate_token()` Fixed + `validate_token()`** - Fixed token validation with new `validate_token()` lightweight method

  ```python
  result = await User.authenticate_token(token)  # Full: (user, record_id)
  record_id = await User.validate_token(token)    # Lightweight: just record_id
  ```

- **Computed Fields** - Server-side computed fields using SurrealDB's `DEFINE FIELD ... VALUE <expression>`

  ```python
  from surreal_orm import Computed

  class User(BaseSurrealModel):
      first_name: str
      last_name: str
      full_name: Computed[str] = Computed("string::concat(first_name, ' ', last_name)")

  class Order(BaseSurrealModel):
      items: list[dict]
      discount: float = 0.0
      subtotal: Computed[float] = Computed("math::sum(items.*.price * items.*.qty)")
      total: Computed[float] = Computed("subtotal * (1 - discount)")
  ```

  - `Computed[T]` defaults to `None` (server computes the value)
  - Auto-excluded from `save()`/`merge()` via `get_server_fields()`
  - Migration introspector auto-generates `DEFINE FIELD ... VALUE <expression>`

---

## What's New in 0.7.0

### Performance & Developer Experience

- **`merge(refresh=False)`** - Skip the extra SELECT round-trip for fire-and-forget updates

  ```python
  await user.merge(last_seen=SurrealFunc("time::now()"), refresh=False)
  ```

- **`call_function()`** - Invoke custom SurrealDB stored functions from the ORM

  ```python
  result = await SurrealDBConnectionManager.call_function(
      "acquire_game_lock", params={"table_id": tid, "pod_id": pid},
  )
  result = await GameTable.call_function("release_game_lock", params={...})
  ```

- **`extra_vars` on `save()`** - Bind additional query variables for SurrealFunc expressions

  ```python
  await user.save(
      server_values={"password_hash": SurrealFunc("crypto::argon2::generate($password)")},
      extra_vars={"password": raw_password},
  )
  ```

- **`fetch()` / FETCH clause** - Resolve record links inline to prevent N+1 queries

  ```python
  posts = await Post.objects().fetch("author", "tags").exec()
  # Generates: SELECT * FROM posts FETCH author, tags;
  ```

- **`remove_all_relations()` list support** - Remove multiple relation types in one call

  ```python
  await table.remove_all_relations(["has_player", "has_action"], direction="out")
  ```

---

## What's New in 0.6.0

### Query Power, Security & Server-Side Functions

- **Q Objects for Complex Queries** - Django-style composable query expressions with OR/AND/NOT

  ```python
  from surreal_orm import Q

  # OR query
  users = await User.objects().filter(
      Q(name__contains="alice") | Q(email__contains="alice"),
  ).exec()

  # NOT + mixed with regular kwargs
  users = await User.objects().filter(
      ~Q(status="banned"), role="admin",
  ).order_by("-created_at").exec()
  ```

- **Parameterized Filters (Security)** - All filter values are now query variables (`$_fN`)
  - Prevents SQL injection by never embedding values in query strings
  - Existing `$variable` references via `.variables()` still work

- **SurrealFunc for Server-Side Functions** - Embed SurrealQL expressions in save/update

  ```python
  from surreal_orm import SurrealFunc

  await player.save(server_values={"joined_at": SurrealFunc("time::now()")})
  await player.merge(last_ping=SurrealFunc("time::now()"))
  ```

- **`remove_all_relations()`** - Bulk relation deletion with direction support

  ```python
  await table.remove_all_relations("has_player", direction="out")
  await user.remove_all_relations("follows", direction="both")
  ```

- **Django-style `-field` Ordering** - Shorthand for descending order

  ```python
  users = await User.objects().order_by("-created_at").exec()
  ```

- **Bug Fix: `isnull` Lookup** - `filter(field__isnull=True)` now generates `IS NULL` instead of `IS True`

---

## What's New in 0.5.x

### v0.5.9 - Concurrent Safety, Relation Direction & Array Filtering

- **Atomic Array Operations** - Server-side array mutations avoiding read-modify-write conflicts
  - `atomic_append()`, `atomic_remove()`, `atomic_set_add()` class methods
  - Ideal for multi-pod K8s deployments with concurrent workers

  ```python
  # No more transaction conflicts on concurrent array updates:
  await Event.atomic_set_add(event_id, "processed_by", pod_id)
  ```

- **Transaction Conflict Retry** - `retry_on_conflict()` decorator with exponential backoff + jitter
  - `TransactionConflictError` exception for conflict detection

  ```python
  from surreal_orm import retry_on_conflict

  @retry_on_conflict(max_retries=5)
  async def process_event(event_id, pod_id):
      await Event.atomic_set_add(event_id, "processed_by", pod_id)
  ```

- **Relation Direction Control** - `reverse` parameter on `relate()` and `remove_relation()`

  ```python
  # Reverse: users:xyz -> created -> game_tables:abc
  await table.relate("created", creator, reverse=True)
  ```

- **New Query Lookup Operators** - Server-side array filtering
  - `not_contains` (`CONTAINSNOT`), `containsall` (`CONTAINSALL`), `containsany` (`CONTAINSANY`), `not_in` (`NOT IN`)

  ```python
  events = await Event.objects().filter(processed_by__not_contains=pod_id).exec()
  ```

### v0.5.8 - Around Signals (Generator-based middleware)

- **Around Signals** - Generator-based middleware pattern for wrapping DB operations
  - `around_save`, `around_delete`, `around_update`
  - Shared state between before/after phases (local variables)
  - Guaranteed cleanup with `try/finally`

  ```python
  from surreal_orm import around_save

  @around_save.connect(Player)
  async def time_save(sender, instance, created, **kwargs):
      start = time.time()
      yield  # save happens here
      print(f"Saved {instance.id} in {time.time() - start:.3f}s")

  @around_delete.connect(Player)
  async def delete_with_lock(sender, instance, **kwargs):
      lock = await acquire_lock(instance.id)
      try:
          yield  # delete happens while lock is held
      finally:
          await release_lock(lock)  # Always runs
  ```

  **Execution order:** `pre_* → around(before) → DB → around(after) → post_*`

### v0.5.7 - Model Signals

- **Django-style Model Signals** - Event hooks for model lifecycle operations
  - `pre_save`, `post_save` - Before/after save operations
  - `pre_delete`, `post_delete` - Before/after delete operations
  - `pre_update`, `post_update` - Before/after update/merge operations

  ```python
  from surreal_orm import post_save, Player

  @post_save.connect(Player)
  async def on_player_saved(sender, instance, created, **kwargs):
      if instance.is_ready:
          await ws_manager.broadcast({"type": "player_ready", "id": instance.id})
  ```

### v0.5.6 - Relation Query ID Escaping Fix

- **Fixed ID escaping in relation queries** - When using `get_related()`, `RelationQuerySet`, or graph traversal with IDs starting with digits, queries now properly escape the IDs with backticks, preventing parse errors.

### v0.5.5.3 - RecordId Conversion Fix

- **Fixed RecordId objects in foreign key fields** - When using CBOR protocol, fields like `user_id`, `table_id` are now properly converted to `"table:id"` strings instead of raw RecordId objects, preventing Pydantic validation errors.

### v0.5.5.2 - Datetime Regression Fix

- **Fixed datetime_type Pydantic validation error** - v0.5.5.1 introduced a regression where records with datetime fields failed validation, causing `from_db()` to return dicts instead of model instances
- **New `_preprocess_db_record()` method** - Properly handles datetime parsing and RecordId conversion before Pydantic validation

### v0.5.5.1 - Critical Bug Fixes

- **Record ID escaping** - IDs starting with digits (e.g., `7abc123`) now properly escaped with backticks
- **CBOR for HTTP connections** - HTTP connections now default to CBOR protocol, fixing `data:` prefix issues
- **`get()` full ID format** - `QuerySet.get("table:id")` now correctly parses and queries
- **`get_related()` direction="in"** - Fixed to return actual related records instead of empty results
- **`update()` table name** - Fixed bug where custom `table_name` was ignored

### v0.5.5 - CBOR Protocol & Field Aliases

- **CBOR Protocol (Default)** - Binary protocol for WebSocket connections
  - `cbor2` is now a **required dependency**
  - CBOR is the **default protocol** for WebSocket (fixes `data:` prefix string issues)
  - Aligns with official SurrealDB SDK behavior
- **`unset_connection_sync()`** - Synchronous version for non-async cleanup contexts
- **Field Alias Support** - Map Python field names to different DB column names
  - Use `Field(alias="db_column")` to store under a different name in DB

### v0.5.4 - API Improvements

- **Record ID format handling** - `QuerySet.get()` accepts both `"abc123"` and `"table:abc123"`
- **`remove_relation()` accepts string IDs** - Pass string IDs instead of model instances
- **`raw_query()` class method** - Execute arbitrary SurrealQL from model class

### v0.5.3.3 - Bug Fix

- **`from_db()` fields_set fix** - Fixed bug where DB-loaded fields were incorrectly included in updates via `exclude_unset=True`

### v0.5.3.2 - Critical Bug Fix

- **QuerySet table name fix** - Fixed critical bug where QuerySet used class name instead of `table_name` from config
- **`QuerySet.get()` signature** - Now accepts `id=` keyword argument in addition to positional `id_item`

### v0.5.3.1 - Bug Fixes

- **Partial updates for persisted records** - `save()` now uses `merge()` for already-persisted records, only sending modified fields
- **datetime parsing** - `_update_from_db()` now parses ISO 8601 strings to `datetime` objects automatically
- **`_db_persisted` flag** - Internal tracking to distinguish new vs persisted records

### v0.5.3 - ORM Improvements

- **Upsert save behavior** - `save()` now uses `upsert` for new records with ID (idempotent, Django-like)
- **`server_fields` config** - Exclude server-generated fields (created_at, updated_at) from saves
- **`merge()` returns self** - Now returns the updated model instance instead of None
- **`save()` updates self** - Updates original instance attributes instead of returning new object
- **NULL values fix** - `exclude_unset=True` now works correctly after loading from DB

### v0.5.2 - Bug Fixes & FieldType Improvements

- **FieldType enum** - Enhanced migration type system with `generic()` and `from_python_type()` methods
- **datetime serialization** - Proper JSON encoding for datetime, date, time, Decimal, UUID
- **Fluent API** - `connect()` now returns `self` for method chaining
- **Session cleanup** - WebSocket callback tasks properly tracked and cancelled
- **Optional fields** - `exclude_unset=True` prevents None from overriding DB defaults
- **Parameter alias** - `username` parameter alias for `user` in ConnectionManager

### v0.5.1 - Security Workflows

- **Dependabot integration** - Automatic dependency security updates
- **Auto-merge** - Dependabot PRs merged after CI passes
- **SurrealDB monitoring** - Integration tests on new SurrealDB releases

### v0.5.0 - Real-time SDK Enhancements

- **Live Select Stream** - Async iterator pattern for real-time changes
  - `async with db.live_select("table") as stream: async for change in stream:`
  - `LiveChange` dataclass with `record_id`, `action`, `result`, `changed_fields`
  - WHERE clause support with parameterized queries
- **Auto-Resubscribe** - Automatic reconnection after WebSocket disconnect
  - `auto_resubscribe=True` parameter for seamless K8s pod restart recovery
  - `on_reconnect(old_id, new_id)` callback for tracking ID changes
- **Typed Function Calls** - Pydantic/dataclass return type support
  - `await db.call("fn::my_func", params={...}, return_type=MyModel)`

### v0.4.0 - Relations & Graph

- **Relations & Graph Traversal** - Django-style relation definitions with SurrealDB graph support
  - `ForeignKey`, `ManyToMany`, `Relation` field types
  - Relation operations: `add()`, `remove()`, `set()`, `clear()`, `all()`, `filter()`, `count()`
  - Model methods: `relate()`, `remove_relation()`, `get_related()`
  - QuerySet extensions: `select_related()`, `prefetch_related()`, `traverse()`, `graph_query()`

---

## Table of Contents

- [Installation](#installation)
- [Quick Start](#quick-start)
  - [Using the SDK (Recommended)](#using-the-sdk-recommended)
  - [Using the ORM](#using-the-orm)
- [SDK Features](#sdk-features)
  - [Connections](#connections)
  - [Transactions](#transactions)
  - [Typed Functions](#typed-functions)
  - [Live Queries](#live-queries)
- [ORM Features](#orm-features)
- [CLI Commands](#cli-commands)
- [Documentation](#documentation)
- [Contributing](#contributing)

---

## Installation

```bash
# Basic installation (includes CBOR support)
pip install surrealdb-orm

# With CLI support
pip install surrealdb-orm[cli]
```

**Requirements:** Python 3.12+ (tested on 3.12 – 3.15) | SurrealDB 4.x (floor 4.0), tested against 4.0.2 (see [SurrealDB Compatibility](#surrealdb-compatibility) for older servers; SurrealDB 3.x: 0.39.x from the `v3` branch; SurrealDB 2.x: the `v2` line is unmaintained, use [SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite))

**Included:** `pydantic`, `httpx`, `aiohttp`, `cbor2` (CBOR is the default protocol for WebSocket)

### SurrealDB Compatibility

| ORM Version           | SurrealDB     | Branch | Status              |
| --------------------- | ------------- | ------ | ------------------- |
| **0.40.x**            | 4.x (>= 4.0)  | `main` | Active development  |
| **0.39.x**            | 3.2.x – 3.3.x | `v3`   | Bug and security fixes only |
| **0.35.x – 0.38.x**   | 3.2.x – 3.3.x | —      | Superseded          |
| **0.34.x**            | 3.2.x – 3.3.x | —      | Superseded          |
| **0.32.x – 0.33.x**   | >= 3.2        | —      | Superseded          |
| **0.30.x – 0.31.x**   | 3.0 – 3.1     | —      | Superseded          |
| **0.21.x**            | 2.6.x – 2.7.x | `v2`   | Unmaintained        |

- **SurrealDB 4.x** — Use `surrealdb-orm >= 0.40.0` (this branch). Tested against SurrealDB **4.0.2**, and against 4.0.0 on the floor. Moving from 3.x: read [Upgrading to SurrealDB 4](docs/upgrading-to-surrealdb-4.md).
- **SurrealDB 3.2.x – 3.3.x** — Pin `surrealdb-orm<0.40` (0.39.x, released from the [`v3` branch](https://github.com/EulogySnowfall/SurrealDB-ORM/tree/v3), bug and security fixes only). Tested against SurrealDB **3.3.5**, and against 3.2.6 on the 3.2 floor line.
- **SurrealDB 3.0 – 3.1** — Pin `surrealdb-orm<0.32`. 0.32.0 requires 3.2+ and is not tested against 3.1.x.
- **SurrealDB 2.6.x – 2.7.x** — Use [SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite). The [`v2` branch](https://github.com/EulogySnowfall/SurrealDB-ORM/tree/v2) (`surrealdb-orm 0.21.x`, tested against **2.7.0**) is no longer maintained from 0.39.0: 0.21.62 is its last release, and it receives no further fixes.

---

## Quick Start

### Using the SDK (Recommended)

```python
from surreal_sdk import SurrealDB

async def main():
    # HTTP connection (stateless, ideal for microservices)
    async with SurrealDB.http("http://localhost:8000", "namespace", "database") as db:
        await db.signin("root", "root")

        # CRUD operations
        user = await db.create("users", {"name": "Alice", "age": 30})
        users = await db.query("SELECT * FROM users WHERE age > $min", {"min": 18})

        # Atomic transactions
        async with db.transaction() as tx:
            await tx.create("accounts:alice", {"balance": 1000})
            await tx.create("accounts:bob", {"balance": 500})
            # Auto-commit on success, auto-rollback on exception

        # Built-in functions with typed API
        result = await db.fn.math.sqrt(16)  # Returns 4.0
        now = await db.fn.time.now()        # Current timestamp
```

### Using the ORM

```python
from surreal_orm import BaseSurrealModel, SurrealDBConnectionManager

# 1. Define your model
class User(BaseSurrealModel):
    id: str | None = None
    name: str
    email: str
    age: int = 0

# 2. Configure connection
SurrealDBConnectionManager.set_connection(
    url="http://localhost:8000",
    user="root",
    password="root",
    namespace="myapp",
    database="main",
)

# 3. CRUD operations
user = User(name="Alice", email="alice@example.com", age=30)
await user.save()

users = await User.objects().filter(age__gte=18).order_by("name").limit(10).exec()
```

---

## SDK Features

### Connections

| Type          | Use Case                 | Features                 |
| ------------- | ------------------------ | ------------------------ |
| **HTTP**      | Microservices, REST APIs | Stateless, simple        |
| **WebSocket** | Real-time apps           | Live queries, persistent |
| **Pool**      | High-throughput          | Connection reuse         |

```python
from surreal_sdk import SurrealDB, HTTPConnection, WebSocketConnection

# HTTP (stateless)
async with SurrealDB.http("http://localhost:8000", "ns", "db") as db:
    await db.signin("root", "root")

# WebSocket (stateful, real-time)
async with SurrealDB.ws("ws://localhost:8000", "ns", "db") as db:
    await db.signin("root", "root")
    await db.live("orders", callback=on_order_change)

# Connection Pool
async with SurrealDB.pool("http://localhost:8000", "ns", "db", size=10) as pool:
    await pool.set_credentials("root", "root")
    async with pool.acquire() as conn:
        await conn.query("SELECT * FROM users")
```

### Transactions

Atomic transactions with automatic commit/rollback:

```python
# WebSocket: Immediate execution with server-side transaction
async with db.transaction() as tx:
    await tx.update("players:abc", {"is_ready": True})
    await tx.update("game_tables:xyz", {"ready_count": "+=1"})
    # Statements execute immediately
    # COMMIT on success, CANCEL on exception

# HTTP: Batched execution (all-or-nothing)
async with db.transaction() as tx:
    await tx.create("orders:1", {"total": 100})
    await tx.create("payments:1", {"amount": 100})
    # Statements queued, executed atomically at commit
```

**Transaction Methods:**

- `tx.query(sql, vars)` - Execute raw SurrealQL
- `tx.create(thing, data)` - Create record
- `tx.update(thing, data)` - Replace record
- `tx.delete(thing)` - Delete record
- `tx.relate(from, edge, to)` - Create graph edge
- `tx.commit()` - Explicit commit
- `tx.rollback()` - Explicit rollback

### Typed Functions

Fluent API for SurrealDB functions:

```python
# Built-in functions (namespace::function)
sqrt = await db.fn.math.sqrt(16)           # 4.0
now = await db.fn.time.now()               # datetime
length = await db.fn.string.len("hello")   # 5
sha = await db.fn.crypto.sha256("data")    # hash string

# Custom user-defined functions (fn::function)
result = await db.fn.my_custom_function(arg1, arg2)
# Executes: RETURN fn::my_custom_function($arg0, $arg1)
```

**Available Namespaces:**
`array`, `crypto`, `duration`, `geo`, `http`, `math`, `meta`, `object`, `parse`, `rand`, `session`, `string`, `time`, `type`, `vector`

### Live Queries

Real-time updates via WebSocket:

```python
from surreal_sdk import LiveAction

# Async iterator pattern (recommended)
async with db.live_select(
    "orders",
    where="status = $status",
    params={"status": "pending"},
    auto_resubscribe=True,  # Auto-reconnect on WebSocket drop
) as stream:
    async for change in stream:
        match change.action:
            case LiveAction.CREATE:
                print(f"New order: {change.result}")
            case LiveAction.UPDATE:
                print(f"Updated: {change.record_id}")
            case LiveAction.DELETE:
                print(f"Deleted: {change.record_id}")

# Callback-based pattern
from surreal_sdk import LiveQuery, LiveNotification

async def on_change(notification: LiveNotification):
    print(f"{notification.action}: {notification.result}")

live = LiveQuery(ws_conn, "orders")
await live.subscribe(on_change)
# ... record changes trigger callbacks ...
await live.unsubscribe()
```

**Typed Function Calls:**

```python
from pydantic import BaseModel

class VoteResult(BaseModel):
    success: bool
    count: int

# Call SurrealDB function with typed return
result = await db.call(
    "cast_vote",
    params={"user": "alice", "vote": "yes"},
    return_type=VoteResult
)
print(result.success, result.count)  # Typed access
```

---

## ORM Features

### Live Models (Real-time at ORM Level)

```python
from surreal_orm import LiveAction

# Subscribe to model changes with full Pydantic instances
async with User.objects().filter(role="admin").live() as stream:
    async for event in stream:
        print(event.action, event.instance.name, event.record_id)

# Change Feed (HTTP, no WebSocket needed)
async for event in Order.objects().changes(since="2026-01-01"):
    print(event.action, event.instance.total)
```

### QuerySet with Django-style Lookups

```python
# Filter with lookups
users = await User.objects().filter(age__gte=18, name__startswith="A").exec()

# Supported lookups
# exact, gt, gte, lt, lte, in, not_in, like, ilike,
# contains, icontains, not_contains, containsall, containsany,
# startswith, istartswith, endswith, iendswith, match, regex, isnull

# Q objects for complex OR/AND/NOT queries
from surreal_orm import Q
users = await User.objects().filter(
    Q(name__contains="alice") | Q(email__contains="alice"),
    role="admin",
).order_by("-created_at").limit(10).exec()
```

### ORM Transactions

```python
from surreal_orm import SurrealDBConnectionManager

# Via ConnectionManager
async with SurrealDBConnectionManager.transaction() as tx:
    user = User(name="Alice", balance=1000)
    await user.save(tx=tx)

    order = Order(user_id=user.id, total=100)
    await order.save(tx=tx)
    # Auto-commit on success, auto-rollback on exception

# Via Model class method
async with User.transaction() as tx:
    await user1.save(tx=tx)
    await user2.delete(tx=tx)
```

### Aggregations

```python
# Simple aggregations
total = await User.objects().count()
total = await User.objects().filter(active=True).count()

# Field aggregations
avg_age = await User.objects().avg("age")
total = await Order.objects().filter(status="paid").sum("amount")
min_val = await Product.objects().min("price")
max_val = await Product.objects().max("price")
```

### GROUP BY with Aggregations

```python
from surreal_orm import Count, Sum, Avg

# Group by single field
stats = await Order.objects().values("status").annotate(
    count=Count(),
    total=Sum("amount"),
).exec()
# Result: [{"status": "paid", "count": 42, "total": 5000}, ...]

# Group by multiple fields
monthly = await Order.objects().values("status", "month").annotate(
    count=Count(),
).exec()
```

### Bulk Operations

```python
# Bulk create
users = [User(name=f"User{i}") for i in range(100)]
created = await User.objects().bulk_create(users)

# Atomic bulk create (all-or-nothing)
created = await User.objects().bulk_create(users, atomic=True)

# Bulk update
updated = await User.objects().filter(status="pending").bulk_update(
    {"status": "active"}
)

# Bulk delete
deleted = await User.objects().filter(status="deleted").bulk_delete()
```

### Table Types

| Type     | Description                 |
| -------- | --------------------------- |
| `NORMAL` | Standard table (default)    |
| `USER`   | Auth table with JWT support |
| `STREAM` | Real-time with CHANGEFEED   |
| `HASH`   | Lookup/cache (SCHEMALESS)   |

```python
from surreal_orm import BaseSurrealModel, SurrealConfigDict
from surreal_orm.types import TableType

class User(BaseSurrealModel):
    model_config = SurrealConfigDict(
        table_type=TableType.USER,
        permissions={"select": "$auth.id = id"},
    )
```

### JWT Authentication

```python
from surreal_orm.auth import AuthenticatedUserMixin
from surreal_orm.fields import Encrypted

class User(AuthenticatedUserMixin, BaseSurrealModel):
    model_config = SurrealConfigDict(
        table_type=TableType.USER,
        signup_fields=["name"],  # settable at sign-up, besides email and password
    )
    email: str
    password: Encrypted  # Auto-hashed with argon2
    name: str
    role: str = "user"  # not a sign-up field: keeps its default

# Signup (any keyword outside email, password and signup_fields raises)
user, token = await User.signup(email="alice@example.com", password="secret", name="Alice")

# Signin
user, token = await User.signin(email="alice@example.com", password="secret")

# Validate token
user = await User.authenticate_token(token)
```

---

## CLI Commands

Requires `pip install surrealdb-orm[cli]`

| Command             | Description                            |
| ------------------- | -------------------------------------- |
| `makemigrations`    | Generate migration files               |
| `migrate`           | Apply schema migrations                |
| `rollback <target>` | Rollback to migration                  |
| `status`            | Show migration status                  |
| `shell`             | Interactive SurrealQL shell            |
| `inspectdb`         | Generate models from existing database |
| `schemadiff`        | Compare models against live schema     |

```bash
# Generate and apply migrations
surreal-orm makemigrations --name initial
surreal-orm migrate -u http://localhost:8000 -n myns -d mydb

# Environment variables supported
export SURREAL_URL=http://localhost:8000
export SURREAL_NAMESPACE=myns
export SURREAL_DATABASE=mydb
surreal-orm migrate
```

---

## Documentation

| Document                               | Description              |
| -------------------------------------- | ------------------------ |
| [SDK Guide](docs/sdk.md)               | Full SDK documentation   |
| [Migration System](docs/migrations.md) | Django-style migrations  |
| [Authentication](docs/auth.md)         | JWT authentication guide |
| [Upgrading to SurrealDB 4](docs/upgrading-to-surrealdb-4.md) | Moving from SurrealDB 3.x to 4.x |
| [Roadmap](docs/roadmap.md)             | Future features planning |
| [CHANGELOG](CHANGELOG.md)              | Version history          |

---

## Contributing

```bash
# Clone and install
git clone https://github.com/EulogySnowfall/SurrealDB-ORM.git
cd SurrealDB-ORM
uv sync

# Run tests (SurrealDB container managed automatically)
make test              # Unit tests only
make test-integration  # With integration tests

# Start SurrealDB manually
make db-up             # Test instance (port 8001)
make db-dev            # Dev instance (port 8000)

# Lint
make ci-lint           # Run all linters
```

---

## Related Projects

### [SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite)

A lightweight Django-style ORM built on the **official SurrealDB Python SDK**.

The two projects target the same feature set; they differ in **how** (custom SDK vs official
SDK) and in **which servers they support**. Lite is further along than this table used to
suggest — the comparison below reflects lite **v0.13.0**:

| Feature                               | SurrealDB-ORM          | SurrealDB-ORM-lite                                  |
| ------------------------------------- | ---------------------- | --------------------------------------------------- |
| SDK                                   | Custom (`surreal_sdk`) | Official `surrealdb`                                |
| Supported SurrealDB                   | 3.x only               | **2.6.x and 3.1**                                   |
| CBOR protocol                         | Default (own codec)    | Handled internally by the official SDK              |
| CRUD, QuerySet, aggregations, signals | Yes                    | Yes                                                 |
| Relations & graph traversal           | Yes                    | Yes                                                 |
| Transactions                          | Full support           | Full — interactive on 3.x, buffered on 2.6.x (v0.9) |
| `upsert` / `patch` / atomic field ops | Yes                    | Yes (v0.10 – v0.11)                                 |
| Retry on conflict                     | Yes                    | Yes (v0.12)                                         |
| Server-side values (`SurrealFunc`)    | Yes                    | Yes (v0.13)                                         |
| Computed fields                       | Yes                    | Planned (v0.14)                                     |
| Typed functions API / `call_function` | Yes                    | Planned (v0.15)                                     |
| JWT / scope authentication            | Yes                    | Planned (v0.16 – v0.17)                             |
| Live queries / CDC                    | Full support           | Not yet — planned (v0.19 – v0.21)                   |
| Full-text & vector search             | Yes                    | Planned (v0.34 – v0.36)                             |
| Migrations & CLI                      | Yes                    | Planned (v0.37 – v0.38)                             |

Everything on lite's roadmap is implementable with the official SDK (native methods, or any
SurrealQL — DDL included — through `query()`); only the custom SDK and its CBOR internals stay
exclusive to this project. See [lite's roadmap](https://github.com/EulogySnowfall/SurrealDB-ORM-lite/blob/main/docs/ROADMAP.md)
for the full schedule.

Choose **SurrealDB-ORM-lite** if you want the official SDK, minimal dependencies, or support for
SurrealDB **2.6.x as well as 3.1**. Choose **SurrealDB-ORM** if you need the features above that
lite has not shipped yet (live queries, auth, search, migrations) or the custom-SDK internals.

```bash
pip install surreal-orm-lite
```

---

## License

MIT License - See [LICENSE](LICENSE) file.

---

**Author:** Yannick Croteau | **GitHub:** [EulogySnowfall](https://github.com/EulogySnowfall)
