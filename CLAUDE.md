# SurrealDB-ORM - Development Context

> Context document for Claude AI - Last updated: December 2026 (0.39.15)

## Project Vision

**Initial goal:** Django-style ORM for SurrealDB using the official Python SDK.

**Current direction:** Complete SDK + ORM solution that connects directly via WebSocket or HTTP to SurrealDB, with zero dependency on the official `surrealdb` package.

---

## Current Version: 0.39.15 (Beta) — SurrealDB 3.2.x – 3.3.x (tested 3.3.5)

### Branch Strategy

| Branch | SurrealDB  | ORM Version | Status                                           |
| ------ | ---------- | ----------- | ------------------------------------------------ |
| `main` | **4.0.2**  | 0.40.x      | Active development (SurrealDB 4.x)               |
| `v3`   | **3.3.5**  | 0.39.x      | SurrealDB 3.x, bug and security fixes only       |
| `v2`   | **2.7.0**  | 0.21.x      | Ended at 0.21.62                                 |

SurrealDB 2.x users go to SurrealDB-ORM-lite. The permanent `v3` branch was
cut from `main` at 0.39.9 and releases every 0.39.x from 0.39.10; `main`
released 0.40.0 (SurrealDB 4.x) on 2026-12-16 and publishes 0.40.0 and later
only.

### What's New in 0.39.15

Two follow-ups: #757 via #759 (port of `main`'s #754 / #751, 0.40.3;
`surreal_orm/query_set.py`, `docs/orm.md`) and #753 via #760
(`surreal_orm/auth/mixins.py`, tests). Pin unchanged (3.3.5). `v2`: not
needed, the line ended at 0.21.62.

- **`Prefetch` querysets in the cache key.** `QuerySet._prefetch_filter()`
  (private, new) renders a `Prefetch` queryset's extra `WHERE` and its
  variables for both `_execute_prefetch()` and the key, so the key covers
  what the prefetch query sends. `_prefetch_queryset_fingerprint()` adds
  `_pfq` (condition, variables through `_cache_fingerprint()`, `_order_by`,
  `_limit`, `_offset`) only when an entry has a queryset: string prefetches
  and bare `Prefetch` keep their key. Same code and test files as `main`'s
  f3374f2; only the anchors differ (#750 placed the prefetch cache code
  differently on `v3`).
- **Refresh hint follows `main`:** `_REFRESH_LOST_HINT` is "The refresh
  token passed in is revoked; sign in again." `main`'s #743 integration
  tests are ported as `tests/test_issue_753_integration.py` (own `WITH
  REFRESH` access, `I753` models): the second refresh with the token passed
  in is refused on 3.3.5 and 3.2.6. The #736 integration test lost its
  `... or True` assertion.
- Release-doc corrections carried here: the `[0.39.14]` refresh-hint known
  limitation marked resolved; README 0.39.14 and the 0.39.14 section below
  point at the new wording.
- **Open:** the main query's bindings are keyed through `str()` (`main`
  fixed it in 0.40.4, #758; `v3` port tracked in #762); a dict in a
  `Prefetch` queryset's variables is keyed in insertion order (#762 item 1);
  `order_by()` / `limit()` / `offset()` on a `Prefetch` queryset are keyed
  but not applied (#759 suggestion); `_record_table()` escaped tables under
  JSON; a record id holding a `NamedTuple` is always copied (#722).

### What's New in 0.39.14

The 0.39.11 review follow-ups: #736 via #750 (`surreal_sdk/connection/websocket.py`,
`surreal_orm/cache.py`, `query_set.py`, `auth/mixins.py`, `docs/orm.md`), the
3.x counterpart of `main`'s #746 (0.40.2). Pin unchanged (3.3.5). `v2`: not
needed, the line ended at 0.21.62.

- **`close()` clears the live state in a `finally`** after `await
  self._cleanup()`: a cancelled or raising cleanup no longer keeps
  `_live_subscriptions`, `_live_callbacks`, `_live_id_aliases` and
  `_held_notifications`; still after the cleanup, so a `live()` resuming
  during it is dropped too. `kill()` pops the callback right after
  `_unregister_live_subscription()`, before the RPC.
- **Prefetched tables in a cached read.** `_execute_prefetch()` returns the
  tables it read (edge tables, and the table of each related record: a
  `RecordId` under CBOR, a `table:id` string under JSON), or `None` when one
  row names no table (dangling edge, unreadable id): then `exec()` returns
  the rows without storing them. `exec()` reads the generation clock before
  the main query; `QueryCache._capture_generations_since(clock, *tables)`
  gives generations that `set()` refuses if a table moved since. `set()`
  indexes the entry under every table in `generations=`; `_remove_key()`
  leaves every bucket and `_drop_bucket()` goes through it.
- **Refresh hint:** `_REFRESH_LOST_HINT` ("may already be revoked; sign in
  again") ends both session-read failures. `main` says "is revoked", backed
  by a 4.0.2 integration test; no 3.x test checks it yet (review suggestion
  on #750; resolved in 0.39.15, #760: "is revoked", checked on 3.3.5 and
  3.2.6).
- Release-doc corrections carried here (#747): the 0.39.3 `NamedTuple`
  "Filed" sentence and the 0.39.13 "identical to `main`'s" wording in this
  file; the `[0.39.11]` `close()` / `kill()` known limitations and their
  pointers in `[0.39.12]` / `[0.39.13]` marked resolved.
- **Open:** `_record_table()` escaped tables under JSON (#738 suggestion);
  a record id holding a `NamedTuple` is always copied (#722).

### What's New in 0.39.13

One port of a `main` fix contributed by `txltedxgod`: #742 via #744 (port of
#689 / #661; `surreal_sdk/protocol/cbor.py` only). Pin unchanged (3.3.5).
`v2`: not needed, the line ended at 0.21.62.

- **`NamedTuple` at the CBOR boundary.** `_preprocess_for_cbor()` and
  `_RecordIdWalk._visit_container()` return `tuple(converted)` for a tuple
  whose type has `_fields` (the test #705 uses in `_extract_datetime_values()`)
  instead of `type(value)(converted)`, which passed the whole list as the
  first field: `TypeError` with required fields, a different value when the
  later fields have defaults. Same bytes as the equivalent plain tuple;
  plain tuples and other `tuple` subclasses are unchanged. The port makes
  the three files identical to `main`'s (#689's code and tests).
- `v3` now matches `main` at every wire boundary for a `NamedTuple`
  (#705 in 0.39.10 covered the inlined-dict path).
- Release-doc corrections carried here: the `NamedTuple` known limitations of
  `[0.39.3]`, `[0.39.10]`, `[0.39.11]` and `[0.39.12]` marked resolved
  (CHANGELOG, README, this file).
- **Open:** the `NamedTuple` branch in `_visit_container()` sits before the
  `all(new is old ...)` check, so a record id holding a `NamedTuple` is
  always copied (same bytes; review suggestion on #689, tracked for `main`
  in #722); `_record_table()` escaped tables (#738 suggestion); the
  `close()` / `kill()` items of 0.39.11 (#736; resolved in 0.39.14, #750).

### What's New in 0.39.12

Two ports of `main` fixes contributed by `txltedxgod`: #734 via #737 (port
of #719; `surreal_sdk/connection/http.py`, `docs/sdk.md`) and #733 via #738
(port of #718; `surreal_sdk/utils.py`, `surreal_orm/auth/mixins.py`). Pin
unchanged (3.3.5). `v2`: not needed, the line ended at 0.21.62.

- **`import_database()` checks the rights before the upload.** The server
  refuses a `POST /import` on its headers alone and drops the connection
  without reading the body; `httpx` writes the whole body first, so a large
  dump surfaced as `DataImportError(code=None)`. A first `POST /import` with
  only `OPTION IMPORT;\n` (always read in full, runs nothing, no side effect
  on 3.2.6 / 3.3.5, no database created) raises the server's `403` / `401`
  and the dump is not sent. Both requests count as in flight; the check runs
  under the connection's timeout, the dump with none. Still `code=None`:
  rights lost between the two requests, or a body refused after its start.
- **One split for a `table:id` string.** `_split_record_reference()` ends a
  backtick or angle-bracket table at its closing delimiter;
  `_record_reference_table()` returns only the table, so `_is_own_record()`
  accepts any ID after it (array and object IDs included) and reads an
  escaped table name the way SurrealQL does. `_parse_record_reference()`
  shares the split: `` `a\`:x `` is now malformed, a bare delimited table
  holding `:` is a bare table (`_to_thing()` refuses it with a new message).
- The ports apply unchanged on 3.3.5; no 4.x wording was carried over.
- Release-doc corrections carried here: `[0.39.11]` intro and README name
  the `generations=` keyword (#736 item 5); `[0.39.8]` and `[0.39.11]`
  known limitations marked resolved for #733 / #734.
- **Open:** `_record_table()` in the change-feed reader could read escaped
  tables through `_record_reference_table()` (review suggestion on #738);
  the `close()` / `kill()` items of 0.39.11 (#736; resolved in 0.39.14,
  #750); #689 (`NamedTuple` in
  the CBOR encoder) is still `main` only (ported in 0.39.13, #742).

### What's New in 0.39.11

Two ports of `main` review follow-ups: #728 via #731 (port of #724;
`surreal_sdk/connection/websocket.py`, `docs/sdk.md`) and #727 via #732
(port of #723; `cache.py`, `query_set.py`, `auth/mixins.py`,
`auth/access.py`, docstrings, `docs/orm.md`, `docs/sdk.md`). Pin unchanged
(3.3.5). `v2`: not needed, the line ended at 0.21.62.

- **Live-query state on `WebSocketConnection`.** `_resubscribe_all()` logs a
  `WARNING` (module logger) per failed re-creation of a subscription still
  registered, `DEBUG` for one stopped mid-flight (the registry decides, not
  the exception type); no timed retry. `kill()` pops the callback in a
  `finally`. `close()` clears `_live_subscriptions`, `_live_callbacks`,
  `_live_id_aliases` and `_held_notifications` after `_cleanup()`; a failed
  `connect()` and an exhausted reconnect keep them (not cleared in
  `_cleanup()` on purpose). Behaviour change: `close()` then `connect()`
  starts with no live subscription.
- **Per-table cache generations.** `QueryCache` moves a table's generation
  on every drop (`_invalidate_table()`, so `invalidate()`, the write
  handlers, the commit callback) and on `clear()`; `QuerySet.exec()`
  captures it before sending and `set(generations=...)` stores nothing when
  it moved. `exec()` is the only `set()` caller; `set()` without
  `generations=` is unchanged.
- **`refresh_access_token()`** reads `$auth` in its own `try`, as `signup()`
  does: `Token refresh succeeded but the session record could not be read`.
  The sign-up warning names read-only fields apart (hint: a default or
  `server_fields`).
- The ports apply unchanged on 3.3.5; no 4.x adaptation was needed.
- Release-doc corrections carried here: `[0.39.10]` release-chain checks
  and the `txltedxgod` credit (#710); `[0.39.2]` and `[0.39.3]` known
  limitations marked resolved; README / `SECURITY.md` list `main` on 4.x.
- **Open:** a cancelled or failing `_cleanup()` in `close()` keeps the live
  state, and `kill()` keeps the callback while its request is in flight
  (review suggestions on #724; resolved in 0.39.14, #750). Not on 0.39.x yet: #718 (port #733), #719
  (port #734), #689 (`NamedTuple` in the CBOR encoder). #733 and #734
  shipped in 0.39.12, #689 in 0.39.13 (#742).

### What's New in 0.39.10

The first release from `v3`. One fix, #693 via #705 (port of #696;
`surreal_orm/utils.py` only); a dev-only lock update, `tornado` 6.6.1
(#700 via #701); and `v3`'s own release workflows (#695, part of #579). Pin
unchanged (3.3.5). `v2`: not needed, the line ended at 0.21.62.

- **`_extract_datetime_values()` turns a `NamedTuple` into a plain
  `tuple`** (items converted) instead of `type(value)(converted)`, which
  passed the whole list as the first field: `TypeError` with required
  fields, a different value when every field has a default. Detection is
  `isinstance(value, tuple) and hasattr(type(value), "_fields")`, the same
  test #689 uses in the CBOR encoder on `main`.
- **`v3` release chain:** a `chore(release): bump version to 0.39.Z` push
  to `v3` runs `v3`'s `tag-release.yml`; `publish.yml` accepts only a
  `v0.39.Z` tag on a `v3` commit; releases set `make_latest: false`.
  `tag-release.yml` accepts only a `0.39.Z` subject and fails (no longer
  skips green) when the tag already exists; the monitor copies validate their
  version output and run `check-release` from `main` only (#710).
  `main`'s `publish.yml` refuses any `v0.39` tag (#702).
- **Open (resolved in 0.39.13, #742):** the CBOR encoder half (#661 via
  #689) is on `main` only, so a `NamedTuple` bound as a parameter still
  raises `TypeError` on 0.39.x.

### What's New in 0.39.9

Six fixes from earlier review follow-ups: #380 via #675 (`query_set.py`,
`utils.py`), #402 via #682 (`surreal_sdk/transaction.py`), #681 via #684
(`model_base.py`), #421 via #685 (`auth/mixins.py`, `surreal_function.py`,
`migrations/`), #436 via #686 (`graph.py`, `model_base.py`, `docs/orm.md`),
#409 via #687 (`surreal_sdk/connection/http.py`); tests only: #387 via #679,
#352 via #683, #462 via #688. Pin unchanged (3.3.5). `v2`: not backported
(the line ended at 0.21.62).

- **`merge()` keys its data by column first** (`_columns_by_alias()`): a
  model field with an alias becomes the alias, an alias key or a non-field
  keyword stays as given. `_build_set_clause(escaped_columns=...)` writes a
  non-identifier alias backtick-escaped and binds it as `$_svq_<n>`;
  `_update_from_db()` reads the alias column (it wins over a stray
  field-name column). With `tx=`, a declared non-identifier alias goes
  through `UPDATE <thing> MERGE $_mq;` (one bound object), because
  `HTTPTransaction.merge()` writes keys into the text and rejects them; the
  round-1 version broke on a real `HTTPTransaction` while the mocks passed.
  Drive a real transaction object in tests of a `tx=` path.
- **One re-mint per `401` burst.** `_post_rpc()` takes a per-connection
  `_remint_lock` after the backoff and reads the auth state again under it:
  generation or token moved with the same identity → retry, no signin;
  identity changed → raise the `401` as `QueryError`; otherwise re-mint.
  The #390 install guard is unchanged.
- **`"not executed due to a cancelled transaction"` joins
  `_CANCELLED_STATEMENT_ERRORS`** (exact phrase; same wording on 3.2.6 and
  3.3.5), shared by `HTTPTransaction.commit()` and the change-feed reader.
- **`validate_filter_condition(field, lookup)`** (`utils.py`, not exported)
  checks a hand-built `Q` child's two parts apart instead of re-joining them
  into a key; `parse_filter_key()` is unchanged.
- **Server-reported refused `DEFAULT`s** are built by
  `_surreal_func_from_server()`, whose `repr()` is a call to it, so generated
  migrations and `inspectdb` modules import; plain `SurrealFunc` `repr` /
  equality / hashing unchanged. The legacy-default warning is prefixed with
  `<Model>.<field>: ` / `<table>.<field>: `. `_is_foreign_token()` is a
  reject-only claim pre-check before the ephemeral connection; the
  post-check after `RETURN $auth` stays.
- **Graph:** `_refuse_angle_bracket_key()` (`graph.py`) is shared by
  `to_graph_record()` and the `edge_filter` endpoint coercion;
  `get_shortest_path()` refuses a non-model target with `TypeError`.
- Release-doc corrections: README 0.39.6 `tx=` sentence (#673), README
  0.39.7 `HTTPTransaction` `t:05` clause (#677), the 0.37.2 "Open" bullet
  below (#673); the "Open" bullets of 0.35.2, 0.35.3, 0.35.4, 0.36.1 and
  0.37.1 marked resolved.
- **Open (review suggestions on #675 / #684):** `merge()` reads only
  `alias`, not `serialization_alias`; a hand-built `Q` child with an
  unhashable field and `exact` / `in` / `not_in` raises `TypeError`, and
  `filter(a___gt=1)` is still split at the first `__`.

### What's New in 0.39.8

One fix, #375 via #676 (`surreal_orm/auth/mixins.py` only). Pin unchanged
(3.3.5). `v2`: not backported (the line ended at 0.21.62; its
`validate_token_local()` has the same gap).

- **`validate_token_local()` calls `_is_own_record()` on the `ID` claim**
  after the `exp` check, the helper `validate_token()` /
  `authenticate_token()` have used since 0.35.1. It reads a quoted table
  (`` `t`:x ``, angle brackets) and rejects a table that only starts with
  the model's (`staffer:a` vs `staff`). Signature and `AC` / `NS` / `DB`
  are still not checked.
- **Behaviour change:** on another model, or on the bare mixin (whose
  `_auth_table_name()` is `AuthenticatedUserMixin`), it returns `None`. The
  0.14.2 tests now call it on a model whose table is `users`.
- The expiry integration test uses `DURATION FOR TOKEN 5s` (was 2 s): with
  a 1 s `exp` resolution the 2 s token could have about 1 s left at the
  first assertion.
- Release-doc corrections: 0.35.1 known limitation marked resolved;
  `refresh_access_token()` added to 0.35.1's routed auth methods.
- **Open (review suggestion on #676; resolved in 0.39.12, #733):** for a
  string ID, `_is_own_record()` strips a quoted table's delimiters without
  unescaping inside them, so a table name that needs escaping never
  matches; reading it through
  `surreal_sdk.utils._parse_record_reference(..., any_table=True)` is the
  suggested fix.

### What's New in 0.39.7

One fix, #324 via #649 (`surreal_sdk/utils.py`, `connection/http.py`,
`connection/websocket.py`, `transaction.py`; `docs/sdk.md`). Pin unchanged
(3.3.5). `v2`: not backported (the line ended at 0.21.62; its
`_to_thing()` has the same split-at-the-first-`:` reading).

- **One private parser for a `table:id` reference**,
  `surreal_sdk.utils._parse_record_reference()`, serves `HTTPTransaction`
  (whose `_record_target()` keeps only the rendering) and both connections'
  `_to_thing()`. The connections used to split at the first `:` and strip
  backticks, so `t:1` was the string ID `"1"` over RPC and the integer 1 in
  an HTTP transaction. Under CBOR a `table:id` string becomes the
  `RecordId` of that reading; a bare table, any reference under
  `protocol="json"` and a non-string pass through.
- **The RPC path accepts any table the server accepts** (`any_table=True`):
  the ORM sends `format_thing()` output, which does not escape the table
  (`user-profiles:abc`). The two transactions keep the identifier rule,
  since `HTTPTransaction` writes the table into its statement.
- **Integer IDs follow the server, not a regex.** `_integer_record_id()`:
  optional `-`, ASCII digits, leading zeros dropped, at most 19 significant
  digits, then the i64 range; linear in the ID length with no length cap
  (`t:` + 100 zeros + `1` is the integer 1 on 3.3.5). Beyond i64 the digits
  stay a string ID as written. Checked edge by edge against 3.3.5.
- **Generators are refused on the RPC path** (`rand()` / `ulid()` /
  `uuid()` were stored as literal text); `HTTPTransaction` still evaluates
  them.
- Resolves the 0.34.14 known gap (integer IDs through
  `WebSocketTransaction`); the strict `xfail` is gone.
- **Open (review suggestion on #649):** `RecordId.parse()` in
  `protocol/cbor.py` keeps its own `split(":", 1)` reading.

### What's New in 0.39.6

One fix, #465 via #669 (`surreal_orm/cache.py`, `model_base.py`,
`relations.py`). Pin unchanged (3.3.5). `v2`: not backported (the line ended
at 0.21.62; the same relation methods there do not invalidate either).

- **Relation writes had no cache entry point.** They send `RELATE` /
  `DELETE` straight to the client or the transaction and fire no signal, and
  `QueryCache.invalidate()` takes a model, which an edge table often lacks.
  The private `QueryCache._invalidate_table(table)` (now behind
  `invalidate(model)`) and `_invalidate_table_for_write(table, tx)` are keyed
  by table. `relate()`, `remove_relation()` and `remove_all_relations()` go
  through `_write_relation_tables()`; `RelationManager` drops the table it
  actually wrote, default many-to-many names included.
- **Drop in a `finally`, after the ORM's own checks.** A write that raises
  after a statement was sent still drops its tables (over-invalidating only
  costs a re-query); a call refused before reaching the client or the
  transaction drops nothing. With `tx=`, the table is dropped when queued and
  again at commit through #656's `_call_on_commit()`, keyed
  `(QueryCache._COMMIT_KEY, table)`, so it shares one callback with a
  `save(tx=)` on a model mapped to the same table.
- **Open (review suggestion on #669):** the server's own cascades (edges
  removed with a deleted record, `REFERENCE ... ON DELETE CASCADE`, both
  checked on 3.3.5) are not tracked; `delete()` drops only its own table.

### What's New in 0.39.5

One fix, #364 via #667 (`surreal_sdk/streaming/change_feed.py` only). Pin
unchanged (3.3.5). `v2`: not backported (the line ended at 0.21.62; `v2`
counts entries and has no `_record_table()`).

- **Under JSON, an escaped table name is left unread.** `_record_table()`
  split a string id at the first `:`, so `` `a:b`:1 `` and `` `a:c`:1 ``
  both read as `` `a `` and merged into one unit: the only way
  `_window_units()` could count low. A string id whose table starts with a
  backtick or `⟨` now returns `None` and counts as its own unit, so the
  count only errs upwards. CBOR `RecordId`s and unescaped strings are read
  as before. Resolves the 0.34.19 known limitation.
- **Broader than the `:` case:** the server also escapes a hyphenated table
  (`` `my-table`:1 ``), so under JSON each such change is its own unit (one
  extra read at worst). Reading the escaped name up to its closing delimiter
  would tighten it (review suggestion on #667).

### What's New in 0.39.4

One fix, #299 via #663 (`surreal_orm/fields/relation.py` only). Pin
unchanged (3.3.5). `v2`: not backported (the line ended at 0.21.62; the
defect is there too). Also #292 via #662 (tests and tooling only).

- **One marker lookup for every reader.** `is_relation_field()`,
  `is_foreign_key()`, `is_many_to_many()`, `is_graph_relation()` and
  `get_relation_info()` go through `_find_marker()` (union members first,
  then the metadata), like the record-link coercion and the introspector
  since 0.34.10. That release left them on their own top-level `Annotated`
  loops on purpose, to keep a change to what a public API returns out of a
  fix; this is that change. Each type-specific helper passes only its own
  marker class, so they stay exclusive.
- **`RelationQuerySet.__getattr__` was the only internal caller**: chaining
  through an optional relation on the target model works now.
- **The Python-support guard reads the README Requirements line** (#662),
  and `tox.ini` is gone, so the tested Python range is checked in every
  place it is stated.

### What's New in 0.39.3

Six fixes: #312 via #650 (`surreal_sdk/streaming/change_feed.py`,
`docs/sdk.md`), #344 via #653 (`query_set.py`, `prefetch.py`), #357 via #655
(`auth/mixins.py`), #360 via #656 (`cache.py`, `surreal_sdk/transaction.py`),
#371 via #658 (`auth/access.py`, `migrations/introspector.py`, `docs/auth.md`)
and #612 via #659 (`surreal_sdk/protocol/cbor.py`). Pin unchanged (3.3.5).
`v2`: not needed, the line ended at 0.39.0.

- **"Now" is found with probes.** `_resolve_now()` delegates to `_find_now()`:
  `SHOW CHANGES FOR DATABASE SINCE <n> LIMIT 1`, jumping past the
  versionstamp each probe returns, exponential until a probe is empty, then
  bisection. At most 130 requests (`_PROBE_BOUND`); retention gaps and an
  empty feed need nothing special. The old scan read 1000 full entries per
  request from versionstamp 0.
- **One database read per multi-table round.** One transaction: one
  `FOR TABLE` read per table and a single `FOR DATABASE` read from the
  smallest cursor. Each table keeps entries at or after its own cursor and
  before `_window_end()` (shared with the single-table read, so the 3.3 unit
  counting is unchanged); a cursor never moves back.
- **A versionstamp is the commit time in milliseconds shifted by 16 bits**
  (3.3.5). RocksDB compares a `d'...'` start with it; in-memory storage and
  SurrealKV select nothing for any instant after the epoch. An empty window
  proves nothing (on RocksDB a start after the last entry is empty until a
  write), so `_DatetimeStartCheck` finds "now" once the start is 5 s in the
  past and a window is empty, then probes from there before each empty poll
  and warns once when a probe finds a change the window missed.
- **`Prefetch` sends its queryset's declared variables** (only declared names,
  `setdefault`, so the compiled `$_fN` win; same rule as `Subquery`).
  `.variables()` refuses every name starting with `_`: all of the ORM's own
  bindings (`_fN`, `_sqN`, `_knn_vec`, `_g_*`, ...) start with `_`, so one rule
  closes the collision for future names too.
- **`refresh_access_token()` reads `$auth` on the temporary connection** and
  fetches through `_fetch_record_by_id()`, like the other three auth entry
  points; no local JWT decode. `signup()` reads `$auth` in its own `try`, so a
  failure after the account exists is `Signup succeeded but the session
  record could not be read: ...`, never `Signup failed`.
- **The cache drops a table twice for a transactional write**: when the write
  is issued (signal) and after the commit, through the private
  `BaseTransaction._call_on_commit(key, callback)` hook (HTTP and WebSocket;
  runs only once `is_committed` is set, once per key; a raising callback is
  logged, never fails the commit). The callback holds the model class only.
- **`build_signup_fields()` warns** (`_warn_unset_required_fields()`, one
  `UserWarning` per build) about required fields outside the sign-up set:
  not `id`, the identifier, the password, `signup_fields`, `created_at`, a
  computed field, a `server_fields` entry or a `ManyToMany` / `Relation`
  attribute. A warning, not an error: the server may fill the field through a
  `VALUE` clause or an event the model does not declare.
- **CBOR record ids get a converting walk** (`_convert_record_id()`, replacing
  the read-only naive-datetime scan): integers range-checked, `date` →
  UTC-midnight `datetime`, naive `datetime` warned once; nothing else in an id
  is converted, the caller's `RecordId` is never modified (copy only on
  changed paths), the cycle guard stays. Dict keys are range-checked
  (`_check_key()`), never converted. The signed 64-bit question is #657.
- **Open (review suggestions; resolved in 0.39.11, #727: the `$auth` read
  message, the in-flight `.cache()` read, the `iter_jsonl()` and `encode()`
  docstrings, the read-only sign-up hint; the small-feed probe cost is
  documented):** changes between the `since` instant and the
  datetime check's marker are not covered by the warning (on in-memory or
  SurrealKV storage they are never delivered), and a small feed
  costs more probes than the old one-request scan (#650); a `$auth` read
  failure after a rotated refresh still says `Token refresh failed` (#655);
  a `.cache()` read in flight across a drop stores stale rows (a per-table
  generation counter would close it), and an HTTP commit cancelled after the
  server applied it skips the second drop (#656); the `iter_jsonl()`
  docstring still lists the `_x_` variable case `.variables()` now refuses
  first (#653); the sign-up warning's `signup_fields` hint is a dead end for
  a read-only field (#658); the `encode()` docstring does not say a `date`
  dict key keeps tag 1004 (#659). Filed: notebook 15's USER model now warns
  (#660), a `NamedTuple` value fails with `TypeError` (#661; ported in
  0.39.13, #742).
- Release-docs correction carried here: `[0.34.17]` "unique identifier"
  sentence (#357 item 4).

### What's New in 0.39.2

One fix, #279 via #648 (`surreal_sdk/connection/websocket.py`,
`streaming/live_query.py`, `streaming/live_select.py`, `protocol/cbor.py`,
`docs/sdk.md`). Pin unchanged (3.3.5). `v2`: not needed, the line ended at
0.39.0 (the same `_resubscribe_all()` / `live()` defects are on 0.21.62).
Resolves the three live-query items of the 0.34.8 *Known limitations*.

- **Every live query is a `LiveSubscriptionParams`.** `conn.live()` and
  `LiveQuery.subscribe()` used to fill only `_live_callbacks`, which a
  reconnect clears, so the callback API went silent. They register params
  now (`LiveQuery` with the same private `_on_resubscribed` hook as
  `LiveSelectStream`); `kill()` / `unsubscribe()` unregister before their
  first await, and `kill()` resolves the first id through
  `_live_id_aliases` (one entry per subscription).
- **A subscription moves to its new id only after its `LIVE SELECT`
  succeeds.** `_resubscribe_all()` iterates over a snapshot and leaves a
  failed one under its previous id for the next reconnect; one unregistered
  while its `LIVE SELECT` is in flight is not adopted and the new query is
  killed. The managers match the first id or the current `live_id`.
- **aiohttp hands the reader a buffered message without yielding**, so a
  notification in the same read as its `LIVE SELECT` reply ran before the id
  was registered. While a `LIVE SELECT` is in flight, unknown-id
  notifications go to a bounded `deque` (128) and are replayed in order.
- **`_preprocess_for_cbor()` walks a `RecordId` read-only** to warn on a
  naive `datetime` (cycle-safe, bytes unchanged).
- **Open (review suggestions on #648; resolved in 0.39.11, #728, the first
  one partly: logged, not retried before the next drop):** a resubscribe that fails on a live
  session is silent until the next drop (no log); `kill()` pops the callback
  only after the RPC returns; `close()` keeps `_live_subscriptions`,
  `_live_callbacks` and `_live_id_aliases`.

### What's New in 0.39.1

One dependency fix, #291 via #646 (both `pyproject.toml` files, `uv.lock`
`requires-dist` only, plus `tests/test_issue_291_unit.py`). No library code
change. Pin unchanged (3.3.5). `v2`: not needed, it already declares
`aiohttp>=3.14.4` (and the line ended at 0.39.0).

- **The lock is not the floor.** `uv.lock` had resolved aiohttp 3.14.4
  since 0.34.3, but downstream installs follow the declared `aiohttp>=3.12`,
  so `pip install -U surrealdb-orm` and existing downstream lock files could
  keep 3.12 – 3.14.3 (GHSA-494j-54xm-rwp3, GHSA-2g87-pp6c-29x5,
  GHSA-5wr8-gcqf-gqf3). The floor is `>= 3.14.4` in the package and the
  bundled SDK; a Dependabot lock bump on a runtime dependency needs the same
  floor check.
- **`tests/test_issue_291_unit.py` keeps the floors honest:** the package
  and the SDK declare the same specifier for every shared runtime
  dependency, the aiohttp floor rejects 3.14.3, and the locked aiohttp
  satisfies it.
- Release docs carried here: the 0.39.0 `v2` wording and the roadmap's
  "original plan" reference (#645 item 4).

### What's New in 0.39.0

File Storage, roadmap v0.39.0 (#562 via #632): `surreal_sdk/files.py` and
`surreal_orm/fields/file.py` (new), SDK `connection/base.py`, `http.py`,
`websocket.py`, `protocol/cbor.py`, `protocol/rpc.py`, `exceptions.py`,
`jsonl.py`; ORM `model_base.py`, `query_set.py`, `types.py`, `migrations/`.
Plus one fix, #635 via #639 (`migrations/model_generator.py` only). Pin
unchanged (3.3.5). `v2` is unmaintained from this release (0.21.62 is its
last release; #474); `main` moves to SurrealDB 4.x with 0.40.0 (#581) and 3.x
continues on a permanent `v3` branch cut right after this release (#579).

- **Experimental, behind a server flag.** Every file call needs
  `--allow-experimental=files` (3.2.x and 3.3.x); without it the server's
  error becomes `FilesNotEnabledError`. CI, the 3.x monitor and the
  pre-release canary start SurrealDB with the flag and set
  `SORM_REQUIRE_FILES=1`, so the file tests fail instead of skipping on a
  server without it. A local container started before 0.39.0 must be
  recreated.
- **`FileRef` is CBOR tag 55 `[bucket, key]`.** Keys get a leading `/` and
  one spelling only: no `/` alone, NUL, empty (`//`, trailing `/`), `.` or
  `..` segment (a memory bucket stores `/a//b` and `/a/b` as two files).
  Decoding stays tolerant (`FileRef._from_wire()`), so a pointer written by
  other means still reads. Under `protocol="json"` the encoder refuses a
  `FileRef`: file operations need CBOR.
- **SDK first, ORM on top.** The `file_*` methods live on
  `BaseSurrealConnection`, bind every value and check each statement result.
  `max_request_size` mirrors the server's RPC body / WebSocket message caps
  (4 MiB / 128 MiB) and `file_put()` checks its estimated size before
  sending; `upload_file()` switches to the named connection's WebSocket
  client above the HTTP limit.
- **The default upload key is `/<table>/<id>/<column>` with the id
  percent-encoded as one segment** (`a/b` → `a%2Fb`, `..` → `%2E%2E`), so
  no two (table, id, column) share a key. The column is set through the
  `merge()` path (signals, cache, `QueryLogger` shows `<N bytes>`).
- **Buckets are diffed only when the target state lists them**
  (`SchemaState.buckets` defaults to `None`): a state built from models never
  proposes a bucket operation, and `RemoveBucket` is irreversible (held back
  without `--drop-missing`).
- **`inspectdb` writes server text through two helpers** in
  `model_generator.py`: `_py_str()` (`repr()`, so `ast.literal_eval()` gives
  the server text back) and `_py_comment()` (event name and `WHEN` on one
  comment line). Geometry types must fullmatch known kinds (optional trailing
  `| null`), anything else maps to `Any`. Any new site that writes server
  text into generated source goes through one of them.
- **Open (review suggestions):** `upload_file(key="")` falls back to the
  default key instead of raising (#632); `_py_comment()` could test
  `isprintable()` like `_py_str()`, and the `FileField` fallback comment
  could go through the helper (#639).

### What's New in 0.38.7

One fix, #598 via #625 (`surreal_orm/connection_manager.py` only). Pin
unchanged (3.3.5). `v2`: same defect, backport tracked in #626.

- **`get_ws_client()` gets the double-check `get_client()` already had.**
  Fast path unchanged; otherwise the registry is re-checked under
  `_get_ws_connection_lock()` and `_build_ws_client()` closes a stale client,
  builds, connects, signs in and registers inside it. Without the lock,
  concurrent first calls each built a client (`connect()` yields), the last
  registration won, and the others leaked.
- **A separate lock, not the HTTP one:** `get_client()` holds
  `_connection_lock` while it builds, and a WebSocket build must not wait on
  an HTTP build. Neither path takes one lock while holding the other. The
  lock is class-wide, so first builds are serialised across connection names
  (review suggestion on #625: a per-name lock if it ever matters).
- **Open (review suggestions on #625, pre-existing):** `close_connection()` /
  `remove_connection()` / `reconnect()` / `add_connection()` do not take the
  WebSocket lock, so a build in progress still registers afterwards (for
  `add_connection()` with a changed configuration, a client built with the
  previous configuration); and
  `_build_ws_client()` has no `CancelledError` handler, unlike
  `_build_client()` (0.38.3), so a cancelled build leaks its half-built
  client.
- Tests that reset the manager's registries must reset `_ws_connection_lock`
  too (`tests/test_issue_232_unit.py`, `tests/test_issue_270_unit.py`).

### What's New in 0.38.6

One fix, #614 via #621 (`surreal_sdk/connection/pool.py` only). Pin unchanged
(3.3.5). `v2`: same defect, backport tracked in #622.

- **`acquire()` remembers the connection it built (`created`).** If
  `_init_connection()` (`connect()` then `_sign_in_as_pool()`) raises or is
  cancelled before the connection reaches `_in_use`, the handler calls
  `_discard()` and `_close_quietly()` (shielded, `Exception` ignored), then
  re-raises the original error; the semaphore release sits in a `finally`, so
  a cancelled close still frees the slot. The old handler only released the
  slot: `WebSocketConnection.connect()` cleans up on `aiohttp.ClientError`
  alone, so a failed `use()` or sign-in left the session and reader task
  running.
- **The error now waits for the close.** A WebSocket `_cleanup()` awaits
  `ws.close()` (`ws_close=self.timeout`), so against a silent server the
  caller can see the error up to `timeout` later (review suggestion on #621,
  written into the release notes).
- A connection reused from `_pool` never goes through this path.

### What's New in 0.38.5

One fix, #578 via #607 (`surreal_sdk/protocol/cbor.py` only). Pin unchanged
(3.3.5). `v2`: not needed, same encoder but its forms only fail on 4.0.

- **Send the compact forms every server reads.** `encode()` passes cbor2
  `encoders={datetime: _encode_datetime}` (tag 12 `[seconds, nanoseconds]`,
  seconds floored, naive read as UTC) instead of `timezone=UTC` (native
  tag 0). A text `Duration` is parsed by `_parse_duration_text()` (the
  server's literal grammar, u64 seconds) and sent as tag 14; tag 13 is
  decode-only. SurrealDB 4.0 refuses tags 0, 9 and 13; 3.2.6 and 3.3.5 store
  and compare the same values.
- **cbor2 looks encoders up by exact type**: a plain `datetime` or `UUID`
  never reaches the `default` hook, a subclass does. The hook rebuilds a
  `datetime` subclass as a plain `datetime` and a `UUID` subclass as a plain
  `UUID` (tag 37), so the old tag-9 branch, reached only by subclasses, is
  gone.
- **Behaviour change:** an invalid duration text (`_parse_duration_text()`,
  from the `default` hook) and an integer outside `[-2**64, 2**64 - 1]` (a
  bignum, HTTP 400 / no WebSocket reply; `_preprocess_for_cbor()`) raise
  `ValueError` during `encode()`, before any request.
- **Open:** the walk does not enter `RecordId` keys or dict keys, so a
  `date` there still goes out as cbor2's native date tag and a bignum there
  is not caught; integers between the signed and unsigned 64-bit bounds
  still wrap on 3.3 (review suggestions on #607).

### What's New in 0.38.4

One fix, #566 via #603 (`surreal_sdk/connection/pool.py` only). Pin unchanged
(3.3.5). `v2`: same defect, backport tracked in #604.

- **`ConnectionPool._create_connection()` forwards `**self.kwargs` on both
  branches.** The HTTP branch (the default `connection_type`) had built each
  connection from url, namespace, database and timeout alone since the pool
  was written, so `protocol="json"` was ignored and an unknown keyword was
  dropped with no error.
- **Behaviour change:** a keyword `HTTPConnection` does not take
  (`max_message_size`, a typo) raises `TypeError` when the first connection
  is created, inside `acquire()`; the failed acquire gives its semaphore slot
  back.
- **Open (review suggestion on #603):** the pool's auth paths
  (`_sign_in_as_pool()`, `_reset_auth()`, the release-time restore) are
  tested over CBOR only; no JSON pool goes through acquire, sign-in and
  release on a real server yet.
- Release-docs corrections carried here: 0.38.3 `changes()` docstring
  (#575), 0.35.6 legacy defaults (#421), 0.35.5 same-argument `signin()`
  (#409), 0.34.13 README cache wording (#319).

### What's New in 0.38.3

Two fixes: #273 via #564 (`migrations/define_parser.py` only) and #270 via
#567 (`live.py`, `connection_manager.py`, `query_set.py`, `docs/orm.md`).
Pin unchanged (3.3.5). `v2`: backports tracked in #568 (#564) and #569 (the
`changes()` part of #567; `v2`'s `_build_client()` already closes on
`CancelledError`).

- **One SurrealQL scanner in the DEFINE parser.** `_top_level()` replaces
  three hand-written scanners: quotes and backticks with backslash escapes,
  regex literals, `()[]{}` depth, and `<...>` as brackets only after a
  parameterised type name (`array<string>`) or as a `<type>` cast. Counting
  every `<` / `>` folded the clauses after a comparison into `ASSERT` /
  `VALUE`, and an unskipped regex or a double-quoted permission condition
  swallowed the rest, so the diff never converged.
- **A `/` starts a regex where an operand is expected or when no whitespace
  follows** (SurrealDB prints a division as ` / `). On 3.x a backslash
  escapes any character (`/a\\/` closes at the final slash); `v2` keeps the
  2.x rule (only `\/`), which the backport must not copy from `main`.
- **`ChangeModelStream` re-resolves a closed client.** Only a stream that
  resolved its own client (no `connection=`), only when that client reports
  `is_connected == False`, and under the connection name retained at the
  first resolution, not the consumer's `using()` context. It resumes from the
  feed's cursor, which only sits between entries, so nothing repeats or is
  skipped. `stop()` is honoured before, during and after the switch.
- **`_build_client()` closes a half-built client on `CancelledError`**
  (shielded) and re-raises the cancellation; `CancelledError` is not an
  `Exception`, so the old handlers never saw it.
- **Open (review suggestion on #567):** a resume whose `get_client()` fails
  raises `SurrealDbConnectionError` / `ValueError`, not `ChangeFeedError`.
- Release-docs corrections carried here: 0.34.7 wording (#270 item 6),
  0.34.11 `sqlmigrate` (#305), 0.38.0 README query-text guarantee (#472), 0.38.1
  pool auth note (#488).

### What's New in 0.38.2

One fix PR, #510 via #513 (`surreal_sdk/connection/websocket.py` only). Pin
unchanged (3.3.5). `v2`: same defect in `_reconnect()`, backport tracked in
#518.

- **"Socket open" is not "session ready".** `_reconnect()` set
  `_connected = True` and started the reader before `authenticate` / `use`,
  so a request from another task went out on a session with no namespace
  (statement error, not `ConnectionError`). A private `_session_ready` event
  is cleared at the start of each attempt and when the reader sees the
  socket end, set only after `use()` succeeds on a socket whose reader still
  runs; public requests wait on it (`_wait_for_session()`, bounded by the
  request timeout and the reconnect task's life). The restore itself goes
  through `_restore_rpc()`, which does not wait.
- **A failed attempt drops only its socket** (`_abandon_socket()`). It used
  to call `_cleanup()`, which cancelled the reconnect task it ran in (no real
  retry, and the reader's `finally` could start a second reconnect). After
  the last attempt the connection is closed and waiters get
  `ConnectionError`; `close()` wakes them too.
- **The reconnect task never waits on itself** in `_resubscribe_all()`: if
  the socket drops there, the wait raises at once and the subscriptions not
  yet re-created keep their previous id for the next attempt.
- **Behaviour change:** a request during a reconnect (backoff included)
  waits up to `timeout` instead of failing at once with `Cannot write to
  closing transport`. `is_connected` still reads `True` meanwhile.

### What's New in 0.38.1

One fix PR, #448 via #482 (`connection/base.py`, `http.py`, `pool.py`,
`exceptions.py`, `streaming/change_feed.py`, `transaction.py`; ORM
`search.py`, `aggregations.py`, `geo.py`): the four follow-ups from the
0.36.1 reviews. Pin unchanged (3.3.5). `v2`: the pool half was already
there; the rest is tracked in #486.

- **The connection owns its auth-state writes.** `_install_auth(token,
  signin_args)` and `_clear_auth()` call `_auth_changed()`;
  `ConnectionPool._sign_in_as_pool()` and every auth change `_reset_auth()`
  makes go through them (or through `authenticate()`) instead of assigning `_token` / `_authenticated` /
  `_signin_args` directly, so the generation and identity counters (#390)
  see every pool auth change.
- **The retry matcher is end-anchored**
  (`this transaction can be retried\.?\s*\Z`, case-insensitive). Every
  producer in `src/` puts the server text last; an `ASSERT` failure ends
  with `must conform to: <expr>`. Behaviour change: such a failure carrying
  the sentence in its value is `QueryError`, not retried.
- **One cascade definition.** `_is_cancelled_statement_error()` in
  `transaction.py` is shared by `HTTPTransaction` and the change-feed
  reader, which used to drop every `Cannot COMMIT` error and so lost a
  commit-time conflict.
- **Annotation attributes are properties** whose setters run the
  constructor's checks (`SearchScore` / `SearchHighlight.ref`,
  `GeoDistance.field` / `point`; `Sum` / `Avg` / `Min` / `Max` share a
  private `_FieldAggregation` base). Equality, hashing and `repr` unchanged.
- **Docs:** the `[0.36.1]` behaviour-change bullet now says only a
  WebSocket connection re-signs on an expired pool token; HTTP restores
  locally and relies on the `401` re-mint.

### What's New in 0.38.0

Advanced Queries, roadmap v0.38.0 (#457 via #469): `surreal_orm/paths.py`
(new), `query_set.py`, `q.py`, `model_base.py`, `subquery.py`,
`constants.py`. ORM only, no SDK or DDL change. Pin unchanged (3.3.5).
`v2`: the attached-values fix is tracked in #470; the feature is not
backported.

- **Element filters `__any` / `__all` / `__none`** take a `Q` evaluated per
  element and go through `_render_condition()`, so every renderer (filter, `Q`,
  count, bulk writes, `live()`, `Subquery`, graph step filters) gets them. The
  `type::is_array(F)` guard is load-bearing: 3.2.x wraps a non-array value in a
  one-element array and filters it, 3.3.x does not. Truthiness of `F[WHERE C]`,
  never `count()`: `count()` skips `NONE`, `0` and `false` elements.
- **`FieldPath` holds data and validation only**; the QuerySet renders it
  (it owns the bindings and their counter, and importing `query_set` from
  `paths.py` would be a cycle). A path ending in a field access is wrapped in
  parentheses before an index or a `where()`: `items.sku[0]` indexes each
  element, `(items.sku)[0]` is the first sku.
- **`where()` after `field()` after an earlier `where()` is refused at the
  call**: on that shape the server tests each per-element array as a whole and
  returns it unfiltered (measured on 3.2.6 and 3.3.5). `pick(lines=FieldPath(
  "lines").where(...))` filters inside each element.
- **Attached query values live outside model data.** A module registry keyed
  by `id(instance)` (`weakref.finalize`, `atexit=False`) holds only names that
  are not model fields; nothing validation accepts reaches it. `__copy__`/
  `__deepcopy__` give the copy its own entry; `__getstate__`/`__setstate__`
  carry it through pickle. `save()`/`update()`/`bulk_upsert()` exclude those
  names; `_sorm_attached` is reserved.
- **Statement errors raise** for queries using the new API (element filter
  anywhere, `FieldPath` annotation) instead of the historical `[]`; other
  querysets are unchanged.
- **Open:** on 3.2.x a `where()` reached on a non-array value returns a
  one-element array; a dotted field part crossing an array in an element
  filter does not filter per element (nest `__any` instead).

### What's New in 0.37.3

One fix, #441 via #461 (`protocol/rpc.py`, `connection/websocket.py`,
`streaming/live_select.py`, `streaming/live_query.py`, `surreal_orm/live.py`).
Pin unchanged (3.3.5). `v2`: `DIFF` placement and encoding already fixed by
#442; record id and DIFF validation tracked in #466.

- **One renderer for `LIVE SELECT`.** The private `_live_select_sql()` in
  `protocol/rpc.py` writes `LIVE SELECT [DIFF | *] FROM <table> [WHERE ...]`
  for `LiveSelectStream.start()`, `_resubscribe_one()`,
  `WebSocketConnection.live()`, `LiveQuery.subscribe()` and
  `RPCRequest.live()`. Five builders had each appended `DIFF` at the end,
  which 3.x does not parse, so DIFF mode had never started on `main`.
- **Fixing the text exposed two more defects.** A DIFF result is a list of
  patches with no id: `LiveChange.from_dict()` falls back to the
  notification's `record`. `LiveModelStream` built the instance with
  `from_db({})` and raised on any required field; it uses the id alone now.
- **`WebSocketConnection._send_rpc()` encodes before registering the reply
  future and outside the catch-all** that turned everything into
  `ConnectionError`. Behaviour change: encoder `TypeError` / `ValueError`
  reach the caller, as over HTTP.
- **Open (review suggestion on #461):** DIFF events keep field names but not
  patch values (`result` / `raw` are `{}`, `before` is `None`).

### What's New in 0.37.2

One fix, #267 via #460 (`cache.py`, `model_base.py`, `query_set.py`). Pin
unchanged (3.3.5). `v2`: same defect, backport tracked in #463.

- **Two independent gaps.** Invalidation rode only on `post_save` /
  `post_update` / `post_delete`, which the atomic array helpers and the
  `QuerySet` bulk/upsert paths and `delete_table()` never fire; and the
  handlers were connected only by `configure()`, which is optional, so a
  process that never called it had no invalidation at all.
- **`set()` and `QuerySet.cache()` connect the handlers** (idempotent via
  `_signals_connected`). Each signal-less write calls
  `QueryCache.invalidate()` once its statement is accepted (after
  `_raise_on_statement_error()`, after the commit for `atomic=True`); a write
  that raises leaves the cache as it was.
- **Open (review suggestions on #460; resolved: the `tx=` half in 0.39.3,
  #360; the relation half in 0.39.6, #465):** relation writes (`relate()`,
  `remove_relation()`, `remove_all_relations()`, relation managers) never
  invalidate the edge table; `save(tx=)` / `bulk_create(atomic=True)`
  invalidate when queued, not at the HTTP commit.

### What's New in 0.37.1

One fix, #456 via #458 (`cli/commands.py` only). Pin unchanged (3.3.5).
`v2`: not needed, `dump` / `restore` exist only on `main`.

- **`click.get_binary_stream()` is deprecated in Click 8.5, gone in 9.0.**
  `dump` (no `-o`) and `restore -` use `click.open_file("-", "wb"/"rb")`,
  which returns the binary standard stream in a `KeepOpenFile` (never
  closed) and follows the streams `CliRunner` swaps in.
- **The lock hid it.** `uv.lock` pins Click 8.4.1, where nothing warns, so
  CI was green while a fresh install (Click 8.5) failed the two CLI tests
  that turn `DeprecationWarning` into an error. `TestI456BinaryStdStreams`
  makes `get_binary_stream` warn whatever Click is installed.
- **Open (review suggestion on #458; resolved in 0.39.9, #462):** every CLI test mocks
  `dump_database` / `restore_database`, so no test hands the `KeepOpenFile`
  wrapper to the real SDK `import_database` / `export_database`.
- README "What's New in 0.37.0" wording: a string `Duration` can *now* be
  bound (it never could before).

### What's New in 0.37.0

ML & Data, roadmap v0.37.0 (#440 via #451): `surreal_sdk/jsonl.py` (new),
`connection/base.py`, `connection/http.py`, `connection/websocket.py`,
`protocol/cbor.py`, `exceptions.py`, `utils.py`; ORM `query_set.py`,
`connection_manager.py`, `cli/commands.py`. Pin unchanged (3.3.5); the new
integration tests pass on 3.3.5 and 3.2.6. `v2`: the two SDK fixes are tracked in #452 and #453; the
feature is not backported. SurrealML moved to the backlog (#450): not usable
on the official 3.x images.

- **SDK first, ORM on top.** `conn.iter_records()` / `export_jsonl()` /
  `import_jsonl()` live on `BaseSurrealConnection`; `QuerySet` adds its
  compiled `WHERE` (wrapped in parentheses, so `… AND id > $cursor` cannot
  escape an `OR`) and `limit()`. Dump/restore is `HTTPConnection`
  `/export` and `/import`, streamed; `SurrealDBConnectionManager.dump_database()`
  / `restore_database()` resolve the named connection.
- **Keyset paging is not a range scan.** `WHERE id > $after ORDER BY id
  LIMIT n` is a forward `TableScan` with a predicate on 3.3.5, so each batch
  scans from the start (about 6 ms per 1000 rows at the start, about 200 ms
  at row 300,000). Docs say "use a dump for a large table"; a record-id
  range read is #454. Measure with `EXPLAIN` before claiming a read is fast.
- **Every writer of database content to disk uses one opener**,
  `surreal_sdk.utils._open_owner_only()` (`0o600` for a new file, truncate
  without widening an existing one): dump, SDK and ORM `export_jsonl()`, both
  CLI commands. A test checks that the modules share the same object.
- **CBOR durations:** tag 13 is the string form, tag 14 the compact
  `[seconds, nanoseconds]` pair. The SDK sent strings as 14, so binding
  `Duration("1h30m")` failed. Same family as the 0.34.5 `Decimal`/`date`
  tags: check what the server accepts per tag, not what the spec names.
- **WebSocket:** aiohttp caps a message at 4 MiB by default, so a larger
  reply closed the socket and the request timed out. `max_msg_size=0` now
  (`max_message_size=` sets a cap); when the reader ends on its own, every
  pending request fails at once with `ConnectionError`.
- **Open:** the keyset scan cost (#454); SurrealML (#450).

### What's New in 0.36.1

Three fixes: #391 via #418 (`surreal_sdk/connection/pool.py`), #417 via #422
(`query_set.py`, `aggregations.py`, `geo.py`, `search.py`, `utils.py`) and
#263 via #443 (`surreal_sdk/exceptions.py`, `transaction.py`). Pin unchanged
(3.3.5). `v2`: backports tracked in #445 (#418), #444 (#422) and #446 (#443).

- **`ConnectionPool` resets authentication on release.** It keeps, per
  connection, the token it minted with its own credentials (plus the HTTP
  `signin()` arguments) and a credentials generation; `set_credentials()`
  bumps the generation, so a token from older credentials is never put back.
  HTTP restores locally; WebSocket sends `authenticate` (or `invalidate`
  without pool credentials). A failed or interrupted reset closes the
  connection (shielded close) instead of pooling it.
- **`annotate()` aliases go through `validate_identifier()`** for every
  annotation class, and each `to_surql(alias)` re-checks. Aggregation and
  `GeoDistance` fields use `validate_field_path()` (dotted paths now allowed
  for `Sum`/`Avg`/`Min`/`Max`). The `GeoDistance` point is copied at
  construction into a tuple of plain finite numbers, and that copy is what
  renders. `SearchScore`/`SearchHighlight` `ref` is an `int` ≥ 0, checked at
  construction. The int check is shared as `surreal_orm.utils.require_int`
  (was `query_set._require_int`; #433's depth checks use it too).
- **Conflict detection is the server's sentence.** `_CONFLICT_PATTERNS` is
  only `"this transaction can be retried"` (3.3.5 and 3.2.6 wording). The
  commit cascade marker is `"Cannot COMMIT: the transaction was"`, so a
  `Cannot COMMIT: Transaction conflict: …` is the cause and raises
  `TransactionConflictError`. This resolves the first 0.35.4 open item: the
  cancellation-only fallback no longer matches `retry_on_conflict`.
- **Open (review suggestions; resolved: the cancelled-transaction marker in
  0.39.9, #402; the other items in 0.38.1, #448):** `"not executed due to a cancelled
  transaction"` is still not in `_CANCELLED_STATEMENT_ERRORS` (ordering covers
  it), `streaming/change_feed.py` still treats any `"Cannot COMMIT"` as
  cascade, and the match is not anchored to the end of the message (#443);
  the pool rewrites `_token`/`_authenticated`/`_signin_args` without
  `_auth_changed()` (#418); `ref`/`field`/`point` can be reassigned after
  construction and skip the checks (#422).

### What's New in 0.36.0

Graph Power, roadmap v0.36.0 (#430 via #433): `surreal_orm/graph.py` (new),
`query_set.py`, `model_base.py`, `subquery.py`, `__init__.py`. ORM only, the
SDK is unchanged. Pin 3.3.5 (0.35.7, monitor auto-release); 0.35.8 was the
Dependabot `tornado` 6.6 auto-release (dev-only, notebook tooling). Both
backfilled in this release. `v2`: n/a (feature).

- **Three traversals on SurrealDB's recursive idiom.** `reachable_from()`
  (`{min..max+collect}`) returns a `QuerySet` that chains with filters,
  ordering, pagination and the aggregates, which count the reachable records
  only. `paths_from()` (`+path`, `max_depth` required, capped at 32) and
  `shortest_path()` (`+shortest`, unweighted BFS) are terminal. Instance
  shortcuts `get_reachable()` / `get_paths()` / `get_shortest_path()`.
- **A `QuerySet` carrying `_graph` must never render a bare `FROM <table>`.**
  Every path that cannot honour the traversal (`_reject_graph()` and its
  siblings) raises `ValueError` before any query: bulk writes, `upsert()`, `live()`,
  `changes()`, `query()`, `hybrid_search()`, `graph_query()`, `cache()`,
  `Subquery(qs)`, `Prefetch(queryset=qs)`, and combining with
  `similar_to()` / `search()` / `nearby()`. Adding a new read or write path
  means deciding which side of that rule it is on.
- **Bindings**: source `$_g_src`, target `$_g_dst`, step filters `$_gN` (the
  filter renderers take a prefix now, so they sit beside the outer `$_fN`).
  Requires CBOR: under `protocol="json"` record values are strings and the
  traversals return nothing.
- **#147 XPASSes on 3.3.5** (checked three times during this release). The
  `LET` prelude stays while the 3.2 line is supported; re-check on 3.2.x
  before removing it.

### What's New in 0.35.6

Two fixes: #401 via #407 (`migrations/operations.py`, `define_parser.py`,
`introspector.py`, `generator.py`, `model_generator.py`, `search.py`) and
#393 via #408 (`auth/mixins.py`). Pin unchanged (3.3.4). `v2`: the defaults
half of #401 was already there (#395); `SearchHighlight` is tracked in #413,
#393 in #415.

- **A `str` default is a text, an expression is a `SurrealFunc`.** The old
  `"::" in default or default.startswith("$")` heuristic is gone from both the
  renderer and the parser. The legacy form (a full-match no-argument call or a
  bare `$identifier`, `re.ASCII`) still renders unquoted with a
  `DeprecationWarning`, and the model introspector reads it as `SurrealFunc`
  so a model and the database compare equal. Same rule as `v2` #395.
- **`SearchHighlight` uses `surql_string()`** for both tags (backslash before
  apostrophe) and `int()` for `ref`. `SearchScore` still interpolates `ref`
  as is.
- **Token claims are compared after the server accepts the token.**
  `_is_own_token()` checks `AC` against `get_access_name()` and `NS` / `DB`
  against the model's connection; the cache key is
  `(connection, table, access name, token)` and `invalidate_token_cache()`
  reads the token as `key[-1]`. `validate_token_local()` still does no claim
  check.

### What's New in 0.35.5

One fix, #390 via #398 (`src/surreal_sdk/connection/http.py`,
`src/surreal_sdk/connection/base.py`). Pin unchanged (3.3.4). `v2`: backport
required, tracked in #405.

- **The 401 re-mint (0.31.4) installed its result unconditionally.** On a
  connection shared between tasks, an `authenticate()`/`signup()`/
  `invalidate()`/`close()` that completed during the backoff or the `/signin`
  round trip was overwritten, and the connection went back to the earlier
  `signin()` identity.
- **Two private counters.** An auth *generation*, bumped on every token
  install/drop and on `close()`, gates installing the re-minted token. An
  *identity* counter, bumped by every auth change except the re-mint itself,
  decides the retry: same identity (another task only renewed the token) →
  retry with the current token, no new signin; changed identity → raise the
  original `401` as `QueryError`, never resend under the new credentials.
- **`signin()` fetches and installs in two steps** so the re-mint can discard
  its result. The v2 port differs: `v2` posts through `self._client` and its
  `close()` has no drain step.
- **Tests order the steps with gated fake responses**
  (`TestReauthDoesNotOverrideConcurrentAuthChange`, 8 tests; 6 fail on the
  pre-fix `src`).

### What's New in 0.35.4

Three fixes, pin unchanged (3.3.4). `v2` backports: #284 (PR #395), #397, #399.

- **#283 via #394 — one renderer, one reader for SurrealQL strings.**
  `surql_string()` escapes `\` first, then `'` (order matters); every
  migration `COMMENT`/string `DEFAULT` site uses it, no `replace("'", "''")`
  left. `parse_surql_string()` reads both quote styles: the server reports a
  string containing `'` in double quotes, which used to keep its quotes and
  diff on every run. The clause scanner tracks quote char and escape state.
- **#354 via #386 — `UNIQUE` index on the USER identifier**, built from
  `get_identifier_field()` like `AccessGenerator.from_model`, so index and
  `SIGNUP`/`SIGNIN` cover the same column. Migration path only.
  `SchemaState.diff` matches a target `UNIQUE` index by definition, not just
  name (`satisfied_by`), so an equivalent index under another name is kept.
- **#251 via #396 — `HTTPTransaction.commit()` checks each statement.** A
  rejected statement rides back as `status: ERR` in a successful RPC (same
  trap as the 0.32.6 migration executor). The first non-cancellation error
  is the cause; "failed transaction" / "cancelled transaction" / "Cannot
  COMMIT" are the cascade.
- **Open (review suggestions on #396; resolved in 0.36.1 and 0.39.9, #402):** the cancellation-only fallback
  message still matches `retry_on_conflict`'s text check, and the "cancelled
  transaction" wording is not in the marker tuple (ordering covers it today).

### What's New in 0.35.3

One fix, #334 via #374 (`src/surreal_sdk/transaction.py` only). Pin unchanged
(3.3.4). `v2`: backport required, tracked in #382 (same six methods there).

- **`_validate_keys()` runs before anything is queued** in the six
  data-taking `HTTPTransaction` methods, on the existing `_IDENTIFIER_RE`
  with `fullmatch`; `insert()` checks all records first. Values stay bound.
- **A dotted key was the silent case**: `SET a.b = $a.b` reads field `b` of
  an unbound `$a`, so the commit succeeded and stored nothing for it. Other
  bad keys failed at `commit()` with `TransactionError`.
- **Open (resolved in 0.39.9, #387):** no test drove an ORM `save(tx=)` with
  a non-identifier alias through `HTTPTransaction` (review suggestion on #374).

### What's New in 0.35.2

One fix, #328 via #367 (`utils.py`, `query_set.py`, `q.py`, `relations.py`,
`model_base.py`, SDK stream table-name checks). Pin unchanged (3.3.4).
`v2`: backport required, tracked in #377 (same code on the branch).

- **`parse_filter_key()` is the single split point** for `filter()`, `Q` and
  relation filters; `_render_condition()` re-checks hand-built `Q` children,
  so `live()`, subqueries and the bulk WHERE clauses go through it too.
  `values()` uses `validate_field_path()` (dotted paths allowed).
- **Every identifier pattern ends in `\Z` and is tested with `fullmatch()`**
  — `^…$` with `.match` accepted a trailing newline. That also changes
  `needs_id_escaping()` / `format_thing()` / `to_record_id()` for such IDs.
- **Unknown lookups raise** instead of falling back to `=`, in `QuerySet` and
  in relation filters (which render only ten lookups).
- **Open (resolved in 0.39.9, #380):** a hand-built `Q` child such as `("a__b", "exact")` is rejected
  with a message naming `b__exact` rather than the caller's field (review
  suggestion on #367).

### What's New in 0.35.1

One fix, #331 via #370 (`auth/mixins.py` only). Pin unchanged (3.3.4).
`v2`: backport required, tracked in #372 (same code on the branch).

- **Cache lifetime is `min(ttl, exp)`.** A hit checks a monotonic deadline
  and the wall-clock `exp`; a token whose `exp` cannot be read is never
  cached, only validated by the server.
- **Cache key is `(connection identity, table, token)`**, reusing
  `QueryCache._connection_identity`. The table check runs with and without a
  cache hit, for both a CBOR `RecordId` and a string record id.
- **The mixin's `get_connection_name()` stub exists only under
  `TYPE_CHECKING` now.** At runtime it returned `"default"` and, with the
  documented mixin-first MRO, shadowed `BaseSurrealModel.get_connection_name()`,
  so every auth call ignored `using()` / `connection=`.
- **Open (resolved in 0.39.8, #375):** `validate_token_local()` skipped
  the table check (review suggestion on #370).

### What's New in 0.35.0

Two fixes, #333 via #362 (`auth/access.py`, `auth/mixins.py`,
`migrations/introspector.py`, `model_base.py`) and #329 via #365
(`query_set.py`). Minor because #362 adds the public
`SurrealConfigDict(signup_fields=[...])`; it is a fix, not a roadmap slot,
so the roadmap shifts one slot (Graph Power → 0.36.0). Pin unchanged
(3.3.4). `v2`: backport required for both (same code on the branch).

- **The sign-up set is declared, never inferred.** One builder serves
  `AccessGenerator.from_model()` and the introspector: identifier, password,
  `signup_fields`, and `created_at = time::now()` only when the model has
  it. Deriving the set from "fields without a default" was rejected: every
  required field would silently become client-settable. Fields outside the
  set are omitted from the clause (schema `DEFAULT` / model default apply),
  never rendered as literals in DDL. `signup()` checks its keywords against
  the same set before any request.
- **The introspector had its own copy** with a hard-coded `argon2` and
  `<table>_auth`, so it ignored `encryption_algorithm` and `access_name`.
  Sharing the builder fixed that too; existing databases see one access
  update (`REMOVE ACCESS` + `DEFINE ACCESS`) on the next diff.
- **`_require_int()` guards values written into the query text.**
  `limit()`, `offset()`, `similar_to()`, `hybrid_search()` take an `int`
  that is not a `bool` (`TypeError` otherwise) at or above a minimum
  (`ValueError`), checked at the call, stored as a plain `int` so an `int`
  subclass with its own `__format__` renders as its number. The `int`
  annotations had never been enforced at runtime.

### What's New in 0.34.19

One fix (#346 via #361), `surreal_sdk/streaming/change_feed.py` only. Pin
unchanged (3.3.4). `v2`: already fixed by #339, where counting entries is
correct (on 2.7.0 each (versionstamp, table) pair is its own entry).

- **A window that was not cut by the server's `LIMIT` ends the read.** The
  cursor moves past its last versionstamp, `_resolve_now()` returns,
  `get_changes()` stops, and a poll with nothing for the table sleeps
  `poll_interval`, in `ChangeFeedStream` and `MultiTableChangeFeed`. Before,
  only an empty database window stopped a read, so any writer elsewhere in
  the database kept it running.
- **On 3.3, `LIMIT` counts (versionstamp, table) units, not entries.** The
  database view merges one versionstamp's units into one entry, so
  `_window_units()` bounds the count from above (distinct tables per entry,
  at least one, one per change whose table cannot be told). Only a window
  below the scan limit by that bound is caught up; a full window still
  re-reads its last versionstamp.
- **Known limitation (resolved in 0.39.5, #364):** a JSON-protocol string id
  with an escaped table name containing `:` was split at the first `:` and
  could be under-counted.

### What's New in 0.34.18

One fix (#338 via #356), `surreal_orm/cache.py` only. Pin unchanged (3.3.4).
`v2`: same per-location invalidation since #335, backport tracked in #358.

- **Reads are scoped per connection, writes invalidate everywhere.** The
  `post_save`/`post_update`/`post_delete` handlers call
  `QueryCache.invalidate(sender)`; the private `_invalidate_for_connection()`
  is gone. A connection's `(url, namespace, database)` is not a reliable
  identity for a database — URL spellings differ (`/`, `http`/`ws`,
  `localhost`/`127.0.0.1`) and `save(tx=)` writes on the transaction's
  client, not on the model's routed connection — so matching on it left
  stale entries. Over-invalidating only costs a re-query.
- **This retires the 0.34.13 known limitation** about `save(tx=)` on a model
  with its own `connection` config.

### What's New in 0.34.17

One fix (#332 via #351), `surreal_orm/auth/mixins.py` only. Pin unchanged
(3.3.4). `v2`: same identifier lookup in `signup()`/`signin()`/
`change_password()`, backport tracked in #353.

- **The user is resolved from `$auth`, not re-queried by identifier.**
  `signin()`/`signup()` run `RETURN $auth` on the ephemeral connection before
  closing it, then fetch `WHERE id = type::record($record_id)` — the shape
  `authenticate_token()` already used. There is no fallback to the
  identifier lookup; a missing session record is an error.
- **`change_password()`** signs in through the same helper and runs
  `UPDATE type::record($record_id) ... RETURN id`, raising unless exactly the
  signed-in record was updated.
- **Bind the decoded `RecordId`, never `str(RecordId)`.** The string form
  drops the key's escaping, and `type::record("t:000000")` reads the key as
  the number `0`. `authenticate_token()` shares the fetch helper and gains
  this fix.

### What's New in 0.34.16

One fix (#330 via #347), SDK `HTTPConnection` only. Pin unchanged (3.3.4).
`v2`: same retained sign-in arguments in `http.py`/`base.py`, backport tracked
in #349.

- **`_signin_args` outlived the identity it described.** Only `signin()` wrote
  it and nothing cleared it, so after `authenticate(token)` or `signup()` the
  #101 transient-`401` re-mint signed in again with the earlier credentials
  once the new token was rejected (e.g. expired).
- **`BaseSurrealConnection._forget_signin_credentials()`** is the hook: a
  no-op on the base class (WebSocket), overridden by `HTTPConnection`.
  `authenticate()` calls it in a `finally` *after* the RPC, so the request
  carrying the token can still recover from a transient `401`; `signup()`
  after a successful RPC. A failed `signin()` (including a failed re-mint
  inside `_post_rpc`) and `close()` clear it too.
- **New `HTTPConnection.invalidate()`** — clears local state before and after
  the `invalidate` RPC, and raises the RPC's error if it fails.
- **Behaviour change:** a `401` on a token from `authenticate()`/`signup()` is
  raised as `QueryError` (code 401). If the re-mint fails, the retry with the
  existing token is the last attempt.

### What's New in 0.34.15

One fix (#327 via #341), ORM filters only. Pin unchanged (3.3.4). `v2`: same
branch in `query_set.py`, backport tracked in #342.

- **A filter value was a variable reference if it started with `$`.** Only
  the first character was checked, so any `$`-prefixed string — an email, a
  search term — was written into the WHERE clause as-is. A value is a
  reference now only when it `fullmatch`es `$` + identifier (no trailing
  newline) **and** the name was declared with `.variables()`;
  `is_declared_variable_reference()` in `utils.py` is the single rule.
- **Declared names live in `_declared_variables`, apart from `_variables`.**
  Compiling writes the ORM's own bindings (`$_fN`, `$_knn_vec`) into
  `_variables`, so checking against that dict would have turned a value equal
  to `$_f0` into a reference on the second compile (`count()` then `exec()`).
- **Every renderer shares the rule**: keyword filters, `Q`/`~Q`,
  `_compile_where_clause()` (count, bulk ops), filter and `annotate()`
  subqueries, `live()`. `_to_record_link()` no longer exempts `$` strings, so
  an undeclared one on a `ForeignKey` coerces like any bare ID.
- **`Subquery` used to drop its inner QuerySet's variables** — a reference to
  one reached the server unbound. They are sent now; the outer one wins on a
  name clash.
- **Behaviour change:** built-in server parameters (`$auth`) can no longer be
  referenced from `filter()`; `raw_query()` is the way.

### What's New in 0.34.14

One fix (#306 via #318), SDK transactions only. Pin unchanged (3.3.4). `v2`:
same defects, backport tracked in #322.

- **`HTTPTransaction` references are parsed strictly.** Table (and
  `relate()`'s relation, `insert()`'s table) must be an identifier, matched
  with `fullmatch` (a trailing newline otherwise passes `$`). Identifier IDs,
  signed 64-bit integers and `rand()`/`ulid()`/`uuid()` stay inline; anything
  else is bound and rendered `type::record('t', $_ref)`, so `commit()`'s
  `$name` namespacing never reaches inside an ID. The `format_thing()` /
  angle-bracket forms are read back once. Integers beyond i64 bind as string
  IDs, which is how the server reads them inline; the first review round
  caught the version that rebound `t:-5` as a string.
- **`HTTPTransaction.merge()` rendered `MERGE { k = $k }`**, rejected by the
  server inside a successful batch, so ORM `save(tx=)`/`merge(tx=)` over HTTP
  wrote nothing. Object form `{ k: $k }` now.
- **`WebSocketTransaction` validates the same way** before each RPC.
  **Known gap, pre-existing:** `WebSocketConnection._to_thing()` turns every
  `table:id` into a string `RecordId` under CBOR, so integer IDs over
  WebSocket hit `` t:`1` ``; recorded as a strict `xfail`.

### What's New in 0.34.13

One fix (#297 via #309). Pin unchanged (3.3.4). `v2`: same cache key,
backport tracked in #315.

- **`QueryCache` keys ignored the connection.** `make_key()` hashed query,
  variables and table, so `using("a")` and `using("b")` on two databases
  shared one entry. The key carries `(name, url, namespace, database)` from
  the effective `ConnectionConfig` now, resolved through
  `model.get_connection_name()` like every read; credentials stay out.
- **Invalidation is indexed by `(url, namespace, database)` + table**, so a
  write clears that database's entries under every connection name pointing
  at it. Entries stored by `set()` without `connection=` sit in a
  connection-less bucket that every write to the table clears; the first
  review round caught the version that left them stale.
- **Known gap, pre-existing:** `transaction()` binds to the `using()`
  connection or `"default"`, not the model's `connection` config, so a
  `save(tx=)` on a model routed elsewhere invalidates the wrong bucket.
  Resolving the identity from the transaction's connection is the fix.

### What's New in 0.34.12

Two fixes (#281 via #302, #296 via #301). Pin unchanged (3.3.4). `v2`: both
defects present, backports tracked in #308 and #310.

- **Change feeds never delivered anything.** `SINCE '<text>'` is a parse
  error (it takes a bare versionstamp or `d'...'`), and every polling loop
  caught the error and polled again. Same shape as the 0.32.6 migration
  executor: an error swallowed in a loop looks like "no data", never a
  failure. Errors raise `ChangeFeedError` now.
- **`SINCE` is inclusive and `LIMIT` applies before `FOR TABLE`.** The cursor
  is last versionstamp + 1, and each poll reads the table and the whole
  database over the same window, so other tables' entries cannot stall it.
  A create shows up as an `UPDATE` in the feed (server behaviour).
- **`escape_record_id()` doubled backticks and left `\` alone**, which
  SurrealQL does not read back. It writes `\\` then `` \` `` (backslash
  first, so the one added before a backtick is not doubled);
  `surreal_sdk.utils.unescape_record_id()` replaces three hand-copied
  `replace("``", "`")` in `parse_record_id()` and both connections'
  `_to_thing()`.

### What's New in 0.34.11

One CLI fix (#280, #298). Pin unchanged (3.3.4). `v2`: same defect, backport
tracked in #303. Unit 2,527 on 3.12/3.13/3.14/3.15; integration on 3.3.4 572
passed, 1 skipped, 1 xfailed (#147 still XFAIL).

- **`run_async()` used the thread's current event loop.** A click command
  starts with none: 3.12–3.13 created one with a `DeprecationWarning`, 3.14+
  raises `RuntimeError`, so every command running async code failed on 3.14 and 3.15.
  It is `asyncio.run()` now. The cached HTTP client survives the closed loop
  because `HTTPConnection` keeps no pooled connection alive.
- **`shell` keeps one `asyncio.Runner`**, entered only to connect and to run
  each query. With the blocking prompt inside a coroutine, asyncio would turn
  Ctrl+C into a cancellation the prompt only sees at its next await.
- **CI never ran the real helper**: every CLI test patched `run_async`. Two
  `remove_all_relations` unit tests also caught every non-`ValueError` as
  "connection error expected", so on 3.14+ they passed without calling the
  method. Mock the database layer, not the event-loop glue.

### What's New in 0.34.10

One ORM fix with a behaviour change (#268, #286). Pin unchanged (3.3.4).
`v2`: same defect, backport tracked in #294. Integration at 0.34.10: 3.3.4
572 passed, 1 skipped, 1 xfailed (#147 still XFAIL); the new FK tests also pass
on 3.2.6; unit 2,521 on 3.12/3.13/3.14/3.15.

- **An optional `ForeignKey` skipped every 0.32.7 coercion.** Pydantic does
  not lift an `Annotated` marker out of a union member into
  `FieldInfo.metadata`; it stays on `FieldInfo.annotation`.
  `get_foreign_key_targets()` read only the metadata, so
  `ForeignKey("X") | None` / `Optional[ForeignKey("X")]` was written as a
  string (rejected by `option<record<...>>`) and filtered as a string (no
  rows). 0.33.0 had fixed the same blind spot in the migrations introspector
  with its own lookup: two readers of one marker had drifted apart. Both now
  go through `_find_marker()` in `fields/relation.py` (union members first,
  then the metadata).
- **The public detection helpers were left alone on purpose.**
  `is_foreign_key()`, `is_relation_field()`, `is_many_to_many()`,
  `is_graph_relation()` and `get_relation_info()` still look only at a
  top-level `Annotated` and report an optional FK as not a relation. Changing
  them changes what a public API returns, so it was left to a follow-up:
  0.39.4 moved them onto `_find_marker()` too (#299).
- **The upgrade repair needs a guard on 3.2.6.** Strings written before the
  fix (`'table:id'` or a bare id, in SCHEMALESS or `any` columns) no longer
  match a filter. The repair `UPDATE` keeps an outer
  `IF !type::is_string(<field>) THEN <field> ELSE … END` even with
  `WHERE type::is_string(<field>)`: on 3.2.6, `string::contains()` fails on a
  `NONE` or a record link in a row the `WHERE` excludes, and the whole
  statement converts nothing. The note merged with #286 had been checked on
  3.3.4 only; the release notes carry the guarded form, checked on both. An
  `option<string>` column must be retyped before the conversion, or the
  `UPDATE` itself is rejected.

### What's New in 0.34.9

Python 3.15 support (#235, #288); no library code changes, floors and
`requires-python` unchanged. Pin unchanged (3.3.4). `v2`: not backported (LTS,
no new platform support). Integration at 0.34.9: 3.3.4 and 3.2.6 both 553
passed, 1 skipped, 1 xfailed (#147 still XFAIL); unit 2,454 on
3.12/3.13/3.14/3.15.

- **The tested Python range is stated in six places** — the `ci.yml` unit
  matrix (the source of truth), the classifiers of both `pyproject.toml`
  files, the Makefile `test-all-python` helper, the ruff/mypy floor and the
  README Requirements line ("tested on 3.12 – 3.15").
  `tests/test_python_support.py` ties them together: classifiers equal to the
  matrix, the matrix starting at the `requires-python` floor with no gap,
  ruff/mypy on the floor, the helper running every Python, and (since 0.39.4,
  #662) the README "tested on" range equal to the matrix.
- **A new CPython minor breaks the lock before the code.** A package locked
  before its maintainers shipped wheels for that Python is built from source
  by `uv sync --frozen` (Rust for pydantic-core and cbor2, a C compiler for
  librt), so the CI job fails or tests a local build no user installs. The
  guard walks `uv.lock` as `uv sync --frozen` does (project dependencies plus
  the dev group, markers for Linux x86_64) and requires a wheel for every
  package on every tested Python; only pyyaml is exempt
  (`SOURCE_BUILD_ALLOWED`, pure-Python sdist fallback). Its manylinux check
  is capped at glibc 2.35, older than the ubuntu-24.04 runners. The fix is a
  targeted `uv lock --upgrade-package <name>`, never a blanket upgrade.
- **Adding the next Python** = add it to the `ci.yml` unit matrix and let the
  guard name the classifiers, the Makefile helper, the README Requirements
  line and every package to refresh.

### What's New in 0.34.8

Two SDK fixes from the 0.34.5 reviews (#255, #276), one with a behaviour
change; the 0.34.5 notes are corrected (items 3–4 of #255). Pin unchanged
(3.3.4). `v2`: live-stream backport #277, naive datetime in #258.
Integration at 0.34.8: 3.3.4 and 3.2.6 both 553 passed, 1 skipped, 1 xfailed
(#147 still XFAIL); unit 2,436 on 3.12/3.13/3.14.

- **A `LiveSelectStream` was never resubscribed, only its query.** It
  registers `callback=None` and receives through its own `_live_callbacks`
  entry, which `_resubscribe_all()` clears; `_resubscribe_one()` re-registered
  only `params.callback`, and `_update_live_id()` had no caller. The stream now
  gives its subscription a private `_on_resubscribed` hook (a dataclass field
  with `init=False, repr=False, compare=False`, so the exported
  `LiveSubscriptionParams` is unchanged), and `_resubscribe_one()` calls it
  with no await between the `LIVE SELECT` reply and the bookkeeping write: no
  notification and no `stop()` can see the stale id. `stop()` marks the stream
  closed before its first await; the hook then refuses a new id and the
  connection kills the re-created query.
- **cbor2 encodes `datetime` natively, so the `default=` branch never ran for
  a plain one** — a naive value raised inside cbor2 first. `encode()` passes
  `timezone=UTC` (naive read as UTC at any depth, record ids included; aware
  bytes unchanged) and `_preprocess_for_cbor()` warns. The `default=` branch is
  now reached only by subclasses, which it rebuilds as a plain `datetime`
  (tag 0); they used to go out as tag 12 with an ISO string, which SurrealDB
  rejects. The warning text is constant so the default filter shows it once
  per call site (CBOR path, inline path).
- **Open follow-ups, not regressions:** `LiveSelectManager` keys streams by
  the first live id, so `stop(new_id)` is a no-op after a reconnect (before,
  the stream was dead anyway). The callback API (`WebSocketConnection.live()`,
  `LiveQuery.subscribe()`) registers no `LiveSubscriptionParams`, so it is
  never resubscribed; and `_resubscribe_all()` drops for good a subscription
  whose `LIVE SELECT` fails mid-resubscribe.

### What's New in 0.34.7

One fix with a behaviour change: `reconnect()` stops cutting off requests and
transactions still running on the shared HTTP client (#232, #260). Pin
unchanged (3.3.4). `v2` has the same defects: backport #266.
Integration at 0.34.7: 3.3.4 and 3.2.6 both 540 passed, 1 skipped, 1 xfailed
(#147 still XFAIL); unit 2,401 on 3.12/3.13/3.14.

- **Close-then-reopen is the bug shape.** The old `reconnect()` was
  `close_connection()` followed by `get_client()`: every coroutine holding the
  shared client between the two got `Request failed`, and an
  `HTTPTransaction` — which buffers its statements and sends them at commit —
  committed on a closed client (`Not connected`, every write lost). Now
  `_build_client()` connects and signs in first, the swap happens under the
  connection lock, and the previous client is retired outside it.
- **Drain, then close.** `HTTPConnection._send_rpc` counts in-flight RPC
  requests and an `HTTPTransaction` holds its connection from begin to
  commit/rollback. `_drain_and_close(timeout)` waits for both (30 s,
  `_reconnect_drain_timeout`). Transactions opened by the draining task are
  not waited for — they cannot end while it waits — so the last of them closes
  the connection. `sql()`, `health()`, `status()` and `rest_*()` bypass
  `_send_rpc` and are not counted.
- **Cancellation must not close under users.** A cancelled drain (e.g.
  `wait_for(reconnect(), 5)`) calls `_close_when_idle()` instead of closing:
  the last `_send_rpc` or `_transaction_ended` to finish closes the
  connection, with no background task and no time limit. A close error in
  that path goes through `_close_quietly()` and is only logged, so it can
  neither fail the last request nor replace the cancellation. The PR's
  intermediate commits got both wrong; neither shipped.
- **A failed close used to keep the client registered.** `_close_single()`
  caught only `NotImplementedError`, and `close_connection()` /
  `remove_connection()` unregistered after it; `HTTPConnection.close()` reset
  `_connected` only after `aclose()`, so a client whose close raised still
  read as connected and `get_client()` handed it back. Unregistering is in a
  `finally` now, and `close()` resets its state first.
- **Open follow-ups, not regressions:** `QuerySet.changes()` keeps its client
  across polls (`ChangeModelStream._ensure_feed()`), and
  `ChangeFeedStream.stream()` swallows the `Not connected` it then gets, so the
  stream goes silent after any `reconnect()` — same as before, since the old
  `reconnect()` closed the client at once. `reconnect()` from a child task of a
  task holding a transaction waits the full 30 s for it, keyed as it is on
  `asyncio.current_task()`.

### What's New in 0.34.6

Two fixes, both with a behaviour change: field permissions survive migrations
(#195, #248), and the atomic array helpers stop losing writes (#233, #257).
Pin unchanged (3.3.4). `v2` has both defects: backports #259 and #261.
Integration at 0.34.6: 3.3.4 and 3.2.6 both 537 passed, 1 skipped, 1 xfailed
(#147 still XFAIL); unit 2,377 on 3.12/3.13/3.14.

- **`DEFINE FIELD OVERWRITE` replaces the whole definition**, and the ORM only
  re-emits the clauses it models, so every `AlterField` (and its rollback) and
  every `define_table()` call reset a field's `PERMISSIONS` to `FULL`.
  `FieldState` has no permissions attribute and gaining one was not needed:
  `ALTER FIELD` states each modelled clause (set, or `DROP …`) and leaves the
  rest as the database has it. One renderer, `_render_alter_field()`, takes the
  same parameters as `_render_define_field()`. `define_table()` is now
  `DEFINE FIELD IF NOT EXISTS` + `ALTER FIELD` per field.
- **`ALTER FIELD` on a column does not re-derive its element sub-fields**
  (`tags.*`, `n.*.*`), which `OVERWRITE` did. Each alteration is followed by
  `ALTER FIELD IF EXISTS <name>.* … TYPE <element>` per level, outermost first
  (`_render_element_types()`). `FLEXIBLE` goes down only to levels whose type
  holds an object (`_contains_object()` mirrors the server's rule, checked on
  3.2.6 and 3.3.4); every other level gets `DROP FLEXIBLE`, because the server
  can leave `FLEXIBLE` there and then refuses any `TYPE` that keeps it. The
  PR's intermediate commits broke element typing, then `FLEXIBLE` rollbacks,
  both of which `OVERWRITE` had handled; neither shipped. When replacing a
  statement with a "narrower" one, list what the old one did implicitly before
  calling it equivalent.
- **`AlterField` on a missing field now fails** (`MigrationStatementError`)
  where `OVERWRITE` created it. Since 0.33.1 `makemigrations` diffs against the
  live database, so a schema built by `define_table()` or by hand yields
  `AlterField`s for fields no migration creates; a replay onto a fresh database
  stops there. The fix is an `AddField` in the chain — `CreateTable` alone
  defines no field.
- **`parse_define_field()` cuts at the first top-level `PERMISSIONS` followed by
  `FULL`/`NONE`/`FOR`.** `INFO FOR TABLE` writes field names in a permission's
  `WHERE` unescaped, so `WHERE type = 'public'` parsed as the field type and the
  diff never converged. SurrealDB reports `PERMISSIONS` last (after `COMMENT`,
  `REFERENCE`, `DEFAULT ALWAYS`, whatever order it was written in).
- **`+=` is not a set add.** On an array it appends, so `atomic_set_add()` was
  `atomic_append()` with a different name. It is `array::add()` now, with an
  `IF type::is_set(field)` branch through `<array>`/`<set>`: `array::add()`
  rejects a set, and 3.2 does not coerce an array back into `set<T>`.
  `?? []` covers a missing field (`array::append()` rejects `NONE`).
- **Same blind spot as 0.32.6's migration executor:** `client.query()` raises
  only on an RPC failure, and a rejected statement is `status: ERR` inside a
  successful RPC. The three helpers read only the records, so a conflict came
  back as `[]` and `@retry_on_conflict` had nothing to retry.
  `_raise_on_statement_error()` raises `TransactionConflictError` or
  `QueryError`. Its conflict test is the SDK's substring matcher, which also
  matches an `ASSERT` message that merely contains "conflict" — a known
  limitation, left to a follow-up.

### What's New in 0.34.5

Live-filter binding and two CBOR encoding fixes (#205, #239), whole-identifier
parameter namespacing in HTTP transactions (#204, #243), `certifi` 2026.10.23
(#240, #242), SurrealDB pin 3.3.0 → 3.3.4 and a monitor fix (#234, #238). No
public API change. **0.34.3** / **0.34.4** were the Dependabot
auto-releases of #223 (`aiohttp` 3.14.4 + `yarl` 1.25.1, three advisories) and
#227 (`multidict` 6.9.1, one advisory), backfilled here.

- **`live()` filters are bound, not rendered.** `LiveSelectStream` wrote each
  value into the `LIVE SELECT` text through a hand-written renderer from the
  2.x era (2.x did not evaluate bound parameters there). A dict came out as a
  Python repr and a `Decimal` as a quoted string, so those filters never
  matched. `main` has required 3.2+ since 0.32.0 and 3.x evaluates bound
  parameters in a `LIVE SELECT` (measured on 3.2 and 3.3), so the renderers
  (`_format_value`, `_inline_params_static`) are gone and `start()` and
  `_resubscribe_one()` send `query(sql, params)`. `substitute_params()` stays —
  `inline_dict_variables()` and `HTTPTransaction.commit()` use it. The emitted
  text now holds only `$_fN` references.
- **Binding is what exposed the CBOR defects.** cbor2 has *native* encoders for
  `Decimal` (tag 4) and `date` (tag 1004), so `_cbor_default_encoder` was never
  called for them (its `Decimal` branch was dead code), and SurrealDB rejects
  both tags: a 400 over HTTP, a full timeout over WebSocket. They are handled in
  `_preprocess_for_cbor()` now, *before* cbor2 sees them: a finite `Decimal` →
  tag 10 with its exact digits, a `date` → the UTC-midnight `datetime`
  (`d'YYYY-MM-DD'`, tag 0). Any type cbor2 encodes natively bypasses the
  `default` hook — check there first when a new type misbehaves.
- **`HTTPTransaction.commit()` renamed what it did not bind (#204, #243)** —
  the follow-up filed in 0.33.3. It namespaced each statement's keys
  (`$k` → `$tx_<i>_k`) with a boundary-less `str.replace`, one key at a time
  over its own output, so a key renamed every longer `$name` it prefixed:
  built-ins (`$auth.id` → `$tx_0_auth.id` for key `a`) and, for any key that
  prefixes `tx_<i>_<an earlier key>` (`t`, `tx`, `tx_`, `tx_<i>`, `tx_<i>_`, …;
  `tx_1` also at positions 10–19, 100–199), the references already renamed for
  earlier keys (`$tx_0_amount` → `$tx_0_tx_0_amount`). Unbound, they read
  `NONE` — no error. The builders bind each field under its own name, so a
  *model field* named `t` or `tx` was enough to make `save(tx=)` of a new
  record or `bulk_create(atomic=True)` drop the fields bound before it;
  `relate(tx=)` binds its `**edge_data` keywords, not model fields, so there it
  took an edge-data keyword such as `t` or `tx_<i>` (never `tx`, which is the
  transaction parameter).
  `commit()` now goes through `substitute_params()`, single pass, only the
  statement's own keys. Still textual: a bound `$k` inside a quoted string
  literal is renamed (unchanged). WebSocket transactions never renamed. v2 has
  the same loop and no `substitute_params()`: backport tracked in #247.
- **Known limitation, untouched here: `tx.merge()` over HTTP (#251).** It
  emits `UPDATE <thing> MERGE { k = $k, ... }`, which 3.x rejects per
  statement (`Cannot use false in a MERGE clause` with one field; with two, a
  `Found {NONE,} for the id field` error). `commit()` does not check
  per-statement status, so it returns cleanly while the server cancels the
  whole transaction, the other statements included. It reaches `update(tx=)`,
  `merge(tx=)` without a `SurrealFunc`, and `save(tx=)` of an already-saved
  record whose data holds no `SurrealFunc` and no nested object/array — over
  HTTP, the ORM's default. WebSocket transactions use the RPC `merge` and are
  not affected. So #243's `t`/`tx` field case only ever reached the working
  builders (`create`, `upsert`, `relate`).
- **`certifi` is transitive** (via `httpx`), so `uv.lock` kept the 2026.5.20
  bundle (still trusting `emSign ECC Root CA - G3`, GHSA-6q48-6c7w-9gw2) until it
  was named in `uv lock --upgrade-package`. The lock only moves dev/CI; users
  need `pip install -U certifi`. Only the HTTP transport uses that bundle
  (httpx 0.28 → `certifi.where()` unless `SSL_CERT_FILE`/`SSL_CERT_DIR` is
  set) for `https://`; aiohttp, the WebSocket transport, does not.
- **The 3.x monitor sat on 3.3.0 for a week, green.** It took the first
  matching release in API order, and the releases API orders by *creation
  date*, not version. The v3.2.6 backport was cut from a newer commit than
  v3.3.4 (2026-10-18 vs 2026-10-13), so the API listed it first, the monitor
  picked 3.2.6, the no-downgrade guard (#155) refused it — correctly — and the
  run ended "nothing to do". Selection now paginates, keeps plain `X.Y.Z`
  tags of its own major (`sed`, because `sort -V` ranks a mislabelled
  `3.4.0-rc.1` above every 3.3.x) and takes the highest. The 2.x monitor and the
  pre-release canary had the same `[0]` and are fixed too.
- **No `releases/latest` fallback in the 3.x monitor**: it is the newest release
  of *any* line, so it could have proposed a 4.x release once no stable 3.x was
  left on the first page — a new major is the user's decision, not the
  monitor's.
- **An API failure used to read as "nothing to do"** — masked by the pipe into
  `sed`. It fails the job now. Release notes/title are read by tag
  (`releases/tags/vX.Y.Z`); a first-page scan would have pinned a security
  release beyond page one without the version bump that ships it.
- **The pin moved in the fix PR itself**, so no auto-merged pin PR released
  before the support statement was written (the 0.33.5 / 0.34.0 rot).
  Integration at 0.34.5: 3.3.4 and 3.2.6 both 489 passed, 1 skipped,
  1 xfailed. #147 is still XFAIL on 3.3.4 — the `LET` prelude stays.
- **A lock-file bump does not reach installed users.** `aiohttp` is a runtime
  dependency, but the declared floor is still `aiohttp>=3.12`; 0.34.3 changed
  only `uv.lock`, so the advisory fixes reach an existing environment only when
  the user upgrades `aiohttp` themselves.

### What's New in 0.34.2

CI only (#220), no library code changes. **0.34.1** was the auto-release of
Dependabot #217 (`tornado` 6.5.9, `urllib3` 2.8.0, dev-only), backfilled here.

- **Sync to V2 dropped every grouped Dependabot update, green.** It looked the
  group's name list (`tornado, urllib3`) up as one package. `v2` kept six
  advisories until a manual `pip-audit` (0.21.9). The `v2` line has no alerts
  API coverage, so the sync job is the only thing carrying security fixes there.
- **The sync is gated on `package-ecosystem == uv`**, which on `main` means
  "security update": `dependabot.yml` configures only `pip` version updates
  (they never produce PRs for this uv project) and the `uv` security updates
  arrive as `dependabot/uv/…`. Adding a `uv` version-update entry would make the
  gate sync routine bumps to v2 and race v2's own Dependabot —
  `tests/test_sync_v2_grouped.py::TestUvMeansSecurity` fails if it happens.
- **Every path is explicit**: synced, skipped with a notice, warned (v2
  constraint holds a package below main, e.g. `cbor2 <6`; lock moved but no
  named package did), or failed (unreadable names, no ecosystem). Dedupe is on
  an open PR, not on the branch.
- **The sync PR carries `<!-- security-sync-packages: … -->`** in its body; the
  automerge job reads that, not the title. The old greedy `bump (.*) from`
  parse had mislabelled every single-package sync (#210).

### What's New in 0.34.0

SurrealDB 3.3 compatibility — no library code changes vs 0.33.5, floor unchanged.

- **Tested against 3.3.0 and 3.2.4, both green**: 2,128 unit, 469 integration per
  server, 0 failures, the same 2 expected skips (refresh token not returned by the
  test instance; the #147 upstream `xfail`). Supported range is 3.2.x – 3.3.x. The
  floor stays 3.2 because nothing needs 3.3 — raising it would be a 0.32.0-style
  breaking release with no code reason behind it.
- **#147 is still live upstream on 3.3.0.** The non-strict `xfail`
  `test_inline_subquery_order_by_and_limit_is_row_stable_upstream` still fails, so
  `Subquery` keeps the `LET` prelude. Re-check on each new server line: an XPASS is
  the signal the workaround can go.
- **0.33.4 / 0.33.5 shipped undocumented** — an anyio lock sync and the monitor's
  3.2.4 → 3.3.0 pin (#211), each auto-released with version files only. Same rot
  as v2's 0.21.3/0.21.4/0.21.7, backfilled here. An auto-merged pin bump publishes
  a release before anyone writes the support statement, so the release PR that
  follows a server-line change is where the docs actually move.
- **Unit tests need the server up on WSL2.** Some unit tests touch port 8000; with
  nothing listening, connections hang on a stale forwarder instead of failing, and
  `pytest -m "not integration"` stalls indefinitely. Start the container before the
  unit suite, not just before integration.
- **Roadmap shifted one slot**: Graph Power → 0.35.0, ML & Data → 0.36.0, Advanced
  Queries → 0.37.0, File Storage → 0.38.0.

### What's New in 0.33.3

One defect (#193), at the boundary where a value is *written into* a query string
instead of bound — and it had two call sites.

- **`re.sub` parsed the inlined JSON as a replacement pattern.** A replacement
  *string* is a mini-pattern: `\1` is a backreference, `\g<0>` a group
  reference, an unknown escape an error. `json.dumps` emits `\uXXXX` for every
  non-ASCII character, so `raw_query(inline_dicts=True)` **raised on any accented
  value** — for most real data that is "always", not "an edge case". The
  backslash half was the dangerous one: `json.dumps` doubles every literal
  backslash and the parsing collapsed it back, so a Windows path reached the
  database altered, with no error. A *callable* replacement is exempt from that
  parsing.
- **The same line was live in the SDK.** `LiveSelectStream._inline_params_static`
  fed `_format_value` output — which doubles backslashes on purpose — through the
  same `re.sub`, so a `QuerySet.live()` filter containing a backslash silently
  matched nothing. Both sites share **`surreal_sdk.utils.substitute_params()`**;
  it lives in the SDK because the dependency only runs one way.
- **One pass, not one per key.** Substituting key by key re-scanned the text just
  inserted, so a `$b` inside a *string value* of `$a` was rewritten and the winner
  depended on dict order. The single pass also removed the `B023` / "cannot infer
  type of lambda" workarounds the per-key shape had needed.
- **`ensure_ascii=False`.** The default emits astral characters as UTF-16
  surrogate pairs, which SurrealDB 3.x rejects at parse time. **A `json.loads`
  round-trip cannot see this** — surrogate pairs are valid JSON — so the test
  asserts on the emitted text. BMP text like `café` did decode, which is why the
  first diagnosis ("any non-ASCII") was too broad.
- **An unreferenced complex variable was serialized, matched nothing, and then
  dropped from the bindings** — silently. `find_param_references()` collects the
  names the query uses first, so it stays a binding and is never serialized. The
  reference pattern is `re.ASCII`, matching SurrealDB's identifier lexer: `$my-var`
  is `$my` followed by `-var` to the server, and is now left alone rather than
  dangling.
- **A lone surrogate** passed `json.dumps` under `ensure_ascii=False` and failed
  later as `UnicodeEncodeError` inside the CBOR encoder; encoding inside the same
  `try` restores the documented `ValueError`.
- **The datetime-marker loop was quadratic** — one full `str.replace` over the
  payload per `d"..."` literal. Same callable-regex technique, applied once:
  5,000 datetimes in an 0.8 MB payload, 2.80 s → 0.023 s.
- **Two follow-ups filed, deliberately out of scope.** **#204** —
  `HTTPTransaction.commit()` namespaces parameters with a boundary-less
  `str.replace`, so a bound key that *prefixes* `auth`/`session`/`this`/`before`/
  `after`/`value`/`input` renames the built-in: `$auth.id` → `$tx_0_auth.id`,
  unbound, and the `WHERE` compares against `NONE`. That is every `save(tx=)` /
  `merge(tx=)` over HTTP, and `substitute_params` is a drop-in fix. **#205** —
  measured on both servers, 3.2.4 evaluates bound parameters in a `LIVE SELECT`
  WHERE and 2.6.5 does not, so on `main` the inline renderers are a 2.x workaround
  the branch no longer needs (and they render a dict filter value as a Python
  repr, which never fires).
- **Not backported yet** — the `v2` line already carries the
  `inline_dict_variables` half via #198; the `live_select` site and the
  single-pass/`find_param_references` work are still open there.

### What's New in 0.33.2

Three migration defects found reviewing 0.33.1 (#194, #196, #197). Two produce a
*wrong answer* rather than an error, which is what makes them the dangerous kind.

- **Permissions never reached the database** — the clause was a second
  `DEFINE TABLE`, rejected once the table exists. **`FULL` was a silent deny**:
  re-emitted as `FOR select WHERE FULL`, which the server accepts and evaluates
  as a field reference resolving to `NONE`. A world-readable table became
  unreadable. Both fixed; `FULL`/`NONE` render as keywords.
- **Redefinition is `AlterTable`, not a flag on `CreateTable`.** The old path
  rolled back with `REMOVE TABLE` — a permission change had a rollback that
  destroyed every row, and reported `reversible = True`. An `AlterTable` built
  without a previous definition is deliberately irreversible: a bare
  `DEFINE TABLE OVERWRITE t;` resets the table to
  `TYPE ANY SCHEMALESS PERMISSIONS NONE`.
- **One renderer per statement kind.** `AddField.forwards`,
  `AlterField.forwards` and `AlterField.backwards` were three hand-written
  copies, and every clause added to one was eventually forgotten in another —
  `REFERENCE` (#170), `VALUE` (#195) and `DEFAULT` (#196) are the same omission.
  They share `_render_define_field` now, driven off `FIELD_DEFINITION_FIELDS`;
  `CreateTable`/`AlterTable` likewise share `_render_define_table` off
  `TABLE_DEFINITION_FIELDS`.
- **`makemigrations` holds back irreversible removals** unless `--drop-missing`
  is passed. `split_destructive()` partitions on `Operation.reversible` rather
  than enumerating classes, so the next irreversible operation does not have to
  be remembered there. `schemadiff` shares the partition — the two commands used
  to disagree about the same database.
- **Known limitation:** migrations generated between 0.32.6 and 0.33.1 carry no
  `previous_value`, so their rollback still drops `VALUE`.

### What's New in 0.33.1

`makemigrations` regenerated the whole schema on every run (#171), by two independent routes.

- **It diffed against an empty schema.** `current_state` was a bare `SchemaState()` — the
  code said so outright ("For now, assume current state is empty") — so every table was
  re-emitted every time. It reads the current schema through `DatabaseIntrospector` now, the
  same path `schemadiff` already used, so no new machinery. Worth noting *why it works now*:
  only 0.33.0's producer/parser fix made it viable — while foreign keys introspected as `any`
  and virtual fields produced columns, diffing against the database would have generated
  spurious operations on every run, a worse bug than the one reported.
- **A table's default permissions read as a configured value.** SurrealDB reports
  `{"select": "NONE", "create": "NONE", "update": "NONE", "delete": "NONE"}` for a table
  defined with no `PERMISSIONS` clause. Those are its defaults, so a database-read state
  compared unequal to a model state configuring nothing and the diff emitted a redundant
  `CreateTable` for every table — the same symptom by a second route, found only by running
  the fix end to end against a real server. Fixing the state source alone would have left the
  issue half fixed. Both sides are normalised before comparison, which also makes an explicit
  `NONE` equal to omitting the clause.
- **BEHAVIOUR CHANGE — `makemigrations` contacts the database by default** and fails with a
  clear error naming `--no-from-db` when it cannot read the schema. Falling back to an empty
  schema is precisely the bug being fixed, so it is not a fallback. `--no-from-db` restores
  the old behaviour for a genuine first migration or offline use — Django does not need a
  database to generate migrations, and that gap is tracked in #186 (nothing currently folds an
  operation back into a `SchemaState`, so offline replay is a subsystem, not a fix).
- `test_makemigrations_with_model` relied on the old default of never touching a database; it
  passes `--no-from-db` now, which is what its intent means with no server present.

### What's New in 0.33.0

Migration introspection (#170). Relation fields survive the trip from a model to a
`DEFINE FIELD`, and `on_delete` becomes something SurrealDB enforces.

- **Relation markers never reached the schema state** — `_introspect_field` did not unwrap
  `Annotated`, so every `ForeignKey`/`ReferencesField` fell through `_map_type` to `any`.
  `FieldState`, the operations and the DB-side `define_parser` all already carried
  `reference`/`on_delete`; this one producer was the only thing that never filled them. They
  now introspect as `option<record<target>>` and `option<array<record<target>>>`, the target
  resolved to the model's configured `table_name` (unresolvable → untyped `record`, never an
  invented table).
- **`ManyToMany`/`Relation` were emitted as `any` columns** — virtual by their own core
  schema (`surreal_type: "virtual"`), excluded from DDL entirely now.
- **Nullability was dropped at the diff boundary** — `AddField`/`AlterField` had no `nullable`
  parameter, so only `define_table()` wrapped `option<>` and generated migrations silently lost
  optionality. `AlterField` also gained `previous_nullable`/`previous_reference`/
  `previous_on_delete`; without them a rollback dropped the `REFERENCE` clause and with it
  referential integrity, and the diff never forwarded `previous_flexible`/`previous_readonly`.
- **`schema_diff()` never converged for non-`CASCADE`** — the model stored `SET_NULL` while the
  database reported `UNSET`, and `FieldState.__eq__` compares raw strings. `FieldState` stores
  the SurrealDB keyword now. `CASCADE` — identical in both vocabularies — was the only case the
  tests had covered, which is why this survived #169.
- **`inspectdb` round-tripped a scalar FK into an array** — `ModelCodeGenerator` mapped every
  `reference=True` field to `ReferencesField` (`array<record<T>>`), so a generated model
  re-introspected into a destructive scalar→array `AlterField` on an unedited schema. Arity
  decides now. A repo test asserted the defective mapping and was corrected.
- **`option<>` wrapping misread unions** — any `|` counted as already-optional, so
  `int | string` + `nullable=True` gave a non-nullable column; detection mirrors
  `parse_define_field` (`option<`, `| null`, `none |`).
- **A union-wrapped marker was invisible** — `ForeignKey("User") | None` regressed to `any`:
  the origin is a union, not `Annotated`, and Pydantic does not lift metadata out of a union
  member into `FieldInfo.metadata`.
- **New public API** — `OnDelete` (accepts SurrealDB's `UNSET`/`REJECT`/`IGNORE` alongside
  Django's), plus `AddField.from_field_state()` / `AlterField.from_field_states()`, the single
  place a `FieldState` becomes operation kwargs. Four hand-copied kwarg lists are what produced
  defect 4 of #170; that shape is gone.
- **BEHAVIOUR CHANGE — `on_delete` is enforced now.** It was decorative (the column was `any`
  with no `REFERENCE`). A `ForeignKey` at the default `CASCADE` means deleting the target
  deletes the referencing record; `on_delete="IGNORE"` opts out. **On upgrade**, the first
  `schema_diff`/`makemigrations` also emits one-time `REMOVE FIELD` for the `ManyToMany`/
  `Relation` columns existing databases physically carry — no data loss, but review rather than
  apply blind.
- **Not backported to `v2`** — the `REFERENCE` clause is a SurrealDB 3.0 feature and
  `ReferencesField` does not exist on that branch. The virtual-field and nullability halves are
  real defects on `v2` (0.21.4) and remain open there as separate work.

### What's New in 0.32.7

Two ORM fixes, both from #169 (#174).

- **`ForeignKey` values were never coerced to `RecordId`** — a `ForeignKey` holds a
  `"table:id"` string in Python, and nothing converted it at the wire boundary, so a
  `record<>` column rejected the write and a filter compared a string against a record
  value, returning `[]` for a row that demonstrably existed. Every write path
  (`save`, `merge`, `update`, `bulk_update`, `upsert`, `bulk_upsert`) and every
  whole-record lookup (`exact`, `in`, `not_in`, incl. inside `Q`) now converts. Four
  interchangeable forms: model instance, `"table:id"`, bare ID, `RecordId`. String
  lookups, `isnull` and explicit `$var` references stay uncoerced by design.
  **The aliased case was the dangerous one:** the write path resolved aliases but the
  read path keyed off the Python field name, so an aliased FK was *written* as a record
  link and *filtered* as a string — a wrong answer, not an error. `get_foreign_key_columns()`
  now maps each FK under both its field name and its alias.
  Still open, pre-existing: filtering by the *Python* field name on an aliased model emits
  `author = ...` rather than the real column `author_id`.
- **`on_delete` generated invalid DDL** — Django's vocabulary passed through verbatim, but
  SurrealDB takes `CASCADE | UNSET | REJECT | IGNORE | THEN`. `AddField` / `AlterField` map
  through `on_delete_to_surql()` (`SET_NULL` → `UNSET`, `PROTECT` → `REJECT`). Django
  literals remain the API; both vocabularies accepted.
- **New public API** — `instance.record_id` (the `Model.pk` analog, returning a `RecordId`
  for binding against `record<>` columns in `raw_query()`), plus `to_record_id()`,
  `record_link_to_str()` and `get_foreign_key_columns()`. The unsaved-instance guard lives in
  `record_link_to_str()`, which is therefore no longer total — it can raise.

### What's New in 0.32.6

Three independent fixes; `0.32.3`-`0.32.5` were automation artifacts (see below).

- **Compact CBOR datetimes decoded as a tuple of ints (#165, #166)** — SurrealDB 3.x sends
  CBOR tag 12 as a `[seconds, nanoseconds]` pair, not an ISO 8601 string, and
  `_cbor_tag_decoder()` only handled the string form. Every datetime the ORM does not coerce
  from a model annotation — `raw_query()` results, datetimes nested in an object field — came
  back as `(1739422800, 0)`. Both forms decode now, wherever they appear in a payload; an
  out-of-range value falls back to the raw pair rather than raising, since an exception inside
  the tag hook surfaces as a `CBORDecodeError` that kills the whole response.
- **`AlterField` never altered anything (#162, #168)** — it emitted a plain `DEFINE FIELD`,
  which on SurrealDB 3.x does not update an existing field (`The field 'x' already exists`,
  definition untouched). `backwards()` had the same defect. Both emit `DEFINE FIELD OVERWRITE`
  now; `AddField` deliberately does not.
  **And the executor hid it:** `client.query()` raises only on an RPC-level failure, while a
  rejected statement rides back inside a *successful* RPC as `status: ERR` per statement. That
  hid failures in `DataMigration`/`RawSQL` bodies just as effectively. `migrate()`,
  `rollback()` and `upgrade()` now check every statement and raise `MigrationStatementError`.
  Migrations are not transactional, so a mid-migration failure leaves a partial state.
- **The v3 monitor pinned pre-releases (#163, #167)** — its release query deliberately
  included betas, left from the 3.0 alpha migration, so it pinned `3.3.0-beta.x` and burned
  three PyPI releases (0.32.3-0.32.5). `sort -V` did not catch it — it ranks `3.3.0-beta.3`
  *above* `3.3.0`, so a beta pin would refuse every later stable as a "downgrade" and stay
  stuck. Both monitors now filter pre-releases at the API, reject a pre-release candidate
  outright (covering the manual `workflow_dispatch` input) and treat any stable release as
  superseding a pre-release pin. Pin restored to **3.2.4**.
  **Third occurrence of the same cascade** (#155/#156, then #163): an auto-merged monitor PR
  reaches PyPI with no human in the loop. What the monitors may *propose* matters more than
  the release gate.

### What's New in 0.32.2

- **Version monitors downgraded the SurrealDB pin (#155)** — the update decision used a string
  inequality (`"$CURRENT" != "$LATEST"`), and *different* is not *newer*. SurrealDB shipped
  3.2.1–3.2.3 as image tags with **no matching GitHub Release entries**, so the newest v3.x
  *release* read `3.2.0` while `.surrealdb-version` read `3.2.3` — the monitor opened and
  auto-merged a PR moving the pin backwards. Lexical compare also breaks across digit widths
  (`2.10.0` < `2.6.5` as strings). Both monitors now use `sort -V` and act only on a strictly
  newer version; the pin is restored to 3.2.3. Guarded by `tests/test_surrealdb_monitor.py`,
  which extracts the workflow's shell block and executes it.
  Note the ordering: this path had been unreachable for weeks because the monitors failed daily
  on #147, so the bug only surfaced once #148 made their tests pass.
- **`v2` branch protection restored (#153)** — the `V2 LTS Protection` ruleset targeted
  `refs/heads/V2` while the branch is `v2`; ref matching is case-sensitive, so it applied to
  nothing. That also made `gh pr merge --auto` fail on every v2 version-bump PR, stalling the
  LTS release chain (PR #152 / `0.21.3` sat open for a week). Repo setting corrected; the
  workflow now falls back to an explicit `CI Success` gate (#154,
  `tests/test_dependabot_automerge.py`).
- **Docs** — `0.31.14` backfilled (released 2026-08-05, undocumented), `0.32.0` date corrected,
  compatibility tables refreshed to 3.2.x / 0.21.x, roadmap's 0.32.0 slot corrected (Graph Power
  moves to 0.33.0).
- **`0.32.1` is an automation artifact, not a real release.** #155 (the downgrade) was auto-merged,
  which made the auto-merge workflow open, merge, tag and publish its own bump PR (#156) before the
  problem was caught. The wheel behaves identically to 0.32.0 — `.surrealdb-version` and
  `devops/docker-compose.yml` don't ship in the package. **The cascade is the lesson:** an
  auto-merged bad PR triggers a full release with no human in the loop, so the guards on what the
  monitors are allowed to propose matter more than the release gate does.

### What's New in 0.32.0 (BREAKING)

- **SurrealDB 3.2+ required** — `.surrealdb-version` and `devops/docker-compose.yml` pinned to
  `3.2.3`. The 3.1.x line is no longer supported on `main`; 2.x stays on the `v2` branch.
- **`Subquery` now hoists into a `LET` prelude instead of an inline sub-SELECT** — required because
  SurrealDB 3.2.x evaluates an inline uncorrelated sub-SELECT once per outer row while sharing its
  `LIMIT` budget, so `ORDER BY` + `LIMIT` subqueries returned values for only some rows (#147,
  upstream, still unfixed in 3.2.3). Generated SQL changed:
  `LET $_sq0 = (...); SELECT ... WHERE x IN $_sq0;`. Python API unchanged. `live()` keeps the inline
  form (a `LIVE SELECT` WHERE cannot carry a prelude). `Subquery.to_surql()` takes an optional
  `prelude` list; `QuerySet._compile_annotate_query()` was extracted so the `annotate()` path hoists too.
- **CI: monitors never filed their failure issue (#146)** — `if:` without a status-check function gets
  an implicit `success() &&`, so `create-failure-issue` was unreachable. Guarded now by
  `tests/test_workflow_conditions.py`.

### What's New in 0.31.6

- **CI / maintenance release** — no library code changes vs 0.31.5. Integrated the open Dependabot
  PRs (`dependabot/fetch-metadata` 2→3 #115, `codecov/codecov-action` 5→7 #116) and fixed the
  Dependabot auto-merge **self-watch deadlock** (#118): the `Auto-merge & Tag` job ran
  `gh pr checks --watch`, which includes its own check, so it waited on itself until the 6h job
  timeout — no Dependabot PR ever merged (tests were green throughout). Gating now relies on
  `gh pr merge --auto`. Also told Dependabot to ignore `cbor2` major bumps on `v2` (pinned `<6`
  because 6.x breaks SurrealDB 2.x CBOR).

### What's New in 0.31.5

- **Documentation & maintenance release** — no library code changes vs 0.31.4. Brought `CHANGELOG.md`
  and the README "What's New" history up to date through the whole 0.31.x line (0.31.1–0.31.4 were
  released but undocumented), added a consolidated 0.31.0 → 0.31.4 summary, renamed `CHANGELOG` →
  `CHANGELOG.md` (so the README link resolves), and corrected stale "last updated" dates.

  **0.31.x recap:** 0.31.0 (SurrealDB 3.0 migration ops) → 0.31.1 (cbor2 5.9.0 security bump) →
  0.31.2 (critical cbor2 6.x 401 fix + floor bumps) → 0.31.3 (SurrealDB 3.1.3 support) →
  0.31.4 (JWT `nbf` clock-skew 401 fix + dependency refresh / Pygments ReDoS).

### What's New in 0.31.4

- **Transient `401` recovery for JWT `nbf` clock skew (fixes intermittent integration-test 401s — issue #101)** —
  A freshly-minted SurrealDB JWT carries `iat == nbf == now`. On hosts with an unstable clock —
  most notably WSL2, whose VM clock can jump *backwards* — the server clock can read an earlier
  time when verifying a token than when it was minted, making the token's `nbf` claim momentarily
  "in the future". SurrealDB then rejects the request with a transient **`401 Unauthorized`**
  ("Token verification failed due to the 'nbf' claim containing a future time"). Under load (e.g.
  the full integration suite) this surfaced as **non-deterministic 401 failures with a different,
  disjoint set of tests failing on each run** — the symptom reported in issue #101. The earlier
  hypothesis (shared `SurrealDBConnectionManager` singleton auth-leak) was disproven: every
  rejected token was a *valid, unexpired root token*, never a leaked record token.

  `HTTPConnection` now retains its last successful signin arguments (`_signin_args`) and
  `HTTPConnection._send_rpc()` recovers from a transient `401` by **re-minting** the token (a fresh
  signin produces an `nbf` aligned with the *current* clock, valid regardless of the jump
  magnitude) and retrying with a short bounded backoff (`_AUTH_RETRY_BACKOFFS_S`). Re-minting only
  occurs when signin credentials are retained, so genuine credential failures still fail fast.
  `make test-integration` now passes deterministically (was 1-2 failures every run). File touched:
  `src/surreal_sdk/connection/http.py`; regression tests in `tests/sdk/test_http_connection.py`.

### What's New in 0.31.3

- **SurrealDB 3.1.3 support** — Bumped the test/CI target and Docker Compose image to
  `surrealdb/surrealdb:v3.1.3` (#104). No source changes — the SDK and ORM are compatible as-is.

### What's New in 0.31.2

- **cbor2 6+ compatibility fix (CRITICAL — fixes 401 auth failures)** — Under cbor2 6.x the
  decoder's `tag_hook` callback signature changed from `(decoder, tag)` to `(tag, immutable)`.
  The old code, when run with cbor2 6.x, raised `CBORDecodeError: error decoding semantic tag 6`
  on **every** SurrealDB response containing a `NONE` value (i.e. virtually all of them) — which
  broke **all** CBOR RPC operations, including authentication, surfacing as **401 Unauthorized**
  errors in applications. The workaround was pinning `cbor2<6`. This release fixes the callback
  (`_cbor_tag_decoder(tag, immutable)` in `src/surreal_sdk/protocol/cbor.py`) so cbor2 6.x works.
  cbor2 6.x also exposes a `CBORTag`'s array value as a `tuple` (was `list`), so the RecordId tag
  branch now accepts `list | tuple` (e.g. `RETURN $auth` record IDs decode correctly again). The
  encoder `default` callback is unchanged. Floor pinned to `>=6.1.2` to avoid the data-corruption
  bugs in 6.0.x/6.1.0 (fixed in 6.1.1/6.1.2).
- **Security dependency-floor bumps** — `aiohttp>=3.12` (CVE-affected 3.9.x dropped),
  `pydantic>=2.11`, `httpx>=0.28`, `click>=8.1.8`.

### What's New in 0.31.1

- **Automated security patch** — `cbor2` 5.8.0 → 5.9.0 (Dependabot auto-merge). CI / release-automation
  fixes: `tag-release` uses `PAT_TOKEN` so tag pushes trigger publishing; Dependabot v2 sync + version-bump
  PR flow; version tests made dynamic instead of hardcoded.

### What's New in 0.31.0

- **`RebuildIndex` migration operation** — `REBUILD INDEX name ON table;` for reindexing after bulk imports. Supports `IF EXISTS`. Irreversible.
- **`DefineGraphQLConfig` / `RemoveGraphQLConfig`** — Configure SurrealDB 3.0's GraphQL endpoint via migrations. `TABLES AUTO|NONE|INCLUDE|EXCLUDE`, `FUNCTIONS AUTO|NONE|INCLUDE|EXCLUDE`. `GraphQLConfigState` for schema diffing. `parse_define_config_graphql()` parser. `DatabaseIntrospector` parses `configs` from `INFO FOR DB`.
- **Bearer access (SurrealDB 3.0)** — `DefineBearerAccess` migration operation for `DEFINE ACCESS ... TYPE BEARER`. `AccessType` enum (`RECORD`, `BEARER`). `AccessState` extended with `access_type` and `duration_grant`. `parse_define_access()` parses both types. Auth mixin: `grant_bearer_key()` and `revoke_bearer_key()`.
- **`QuerySet.upsert()` with `ON DUPLICATE KEY UPDATE`** — Insert or update on conflict. `defaults` + `on_conflict` dict with `SurrealFunc` support. Parameterized variables (`$_up_*`, `$_oc_*`).
- **`QuerySet.bulk_upsert()`** — Batch upsert with shared `on_conflict`, `atomic=True` for transactions.

### What's New in 0.30.0b1

- **Refresh token flow** — `signup()` and `signin()` return `AuthResult` with `user`, `token`, and `refresh_token`. Requires `WITH REFRESH` on `DEFINE ACCESS` (after `SIGNIN(...)`, before `DURATION`). `refresh_access_token()` exchanges a refresh token for new tokens with rotation.
- **DEFINE API migration support** — `DefineApi` and `RemoveApi` migration operations for SurrealDB 3.0 REST endpoints. `PERMISSIONS` must come before `THEN` in SurrealDB 3.0.
- **Record references field** — `ReferencesField["table"]` maps to `REFERENCE` clause on `DEFINE FIELD`. Supports `ON DELETE CASCADE/REJECT/UNSET/IGNORE`. Not a type — it's a modifier on `record<T>` fields.
- **SDK auth response fixes** — SurrealDB 3.0 WITH REFRESH returns `{"access": "JWT...", "refresh": "..."}` via RPC and `{"token": {"access": "...", "refresh": "..."}}` via HTTP. Both formats now handled correctly.

### What's New in 0.30.0-alpha

- **SurrealDB 3.0 compatibility** — Docker Compose upgraded to v3, auth token format `{access, refresh}` or `{token}`, KNN EF parameter required, `SEARCH ANALYZER` → `FULLTEXT ANALYZER`, `MTREE` removed, time function renames, `type::thing()` → `type::record()`, `none | T` nullable format, NS/DB auto-creation.
- **Branch guard CI** — Blocks PRs from v2-related branches into main.
- **Dual-branch security monitoring** — Both SurrealDB 3.X and 2.X monitors run from main.

### What's New in 0.14.4

- **Datetime Serialization Fix** (HIGH) — Python `datetime` objects now survive `save()` / `merge()` round-trips as native SurrealDB datetime values. Previously, `model_dump()` converted datetimes to ISO strings that were sent as plain text via CBOR parameter binding.

  ```python
  from datetime import UTC, datetime

  class Event(BaseSurrealModel):
      model_config = SurrealConfigDict(table_name="events")
      occurred_at: datetime | None = None

  event = Event(occurred_at=datetime.now(UTC))
  await event.save()  # datetime correctly encoded via CBOR datetime tag

  loaded = await Event.objects().get(event.id)
  assert isinstance(loaded.occurred_at, datetime)  # True
  ```

  - `_restore_datetime_fields()` re-injects datetime objects after `model_dump()` in `save()` and `update()`
  - `_extract_datetime_values()` handles datetime in inline dict variables (replaces with `d"..."` SurrealQL literals)

- **Generic `QuerySet[T]`** — `QuerySet` is now a generic class. All terminal methods return properly typed instances:

  ```python
  # Full type inference: user is User, not Any
  user = await User.objects().get("user:alice")
  user.name  # IDE autocomplete works

  # exec() returns list[User]
  users = await User.objects().filter(role="admin").exec()
  ```

  - `exec()` → `list[T]`, `get()` → `T`, `first()` → `T`, `all()` → `list[T]`
  - `bulk_create()` → `list[T]`, `live()` → `LiveModelStream[T]`, `changes()` → `ChangeModelStream[T]`
  - `objects()` returns `QuerySet[Self]`

- **Typed `get_related()` via `@overload`** — Return type inferred from `model_class` parameter:

  ```python
  # Returns list[Book] — fully typed
  books = await author.get_related("wrote", direction="out", model_class=Book)

  # Returns list[dict[str, Any]] — raw dicts when no model_class
  raw = await author.get_related("wrote", direction="out")
  ```

- **mypy strict mode** — `strict = true` in `pyproject.toml`. All 64 source files pass with zero errors.

- **Docker Compose pinned to SurrealDB v2.6** — Prevents accidental use of incompatible SurrealDB versions.

### What's New in 0.14.3

- **Large Nested Dict Parameter Binding Fix (Issue #55)** — Complex nested dicts are no longer silently saved as `{}` when using CBOR parameter binding

  ```python
  # Before (v0.14.2): large nested dicts saved as {} via CBOR parameter binding
  table.game_state = {"players": [...], "deck": [...], "settings": {...}}
  await table.save()  # game_state saved as {} in SurrealDB

  # After (v0.14.3): automatic SET-clause routing for complex nested data
  await table.save()  # game_state saved correctly
  ```

  - `_execute_save()` auto-detects complex nested data and routes through explicit `SET field = $_sv_field` queries instead of monolithic RPC `upsert`/`merge` calls
  - `_has_complex_nested_data()` heuristic detects dicts containing nested dicts/lists, and lists containing dicts
  - `_execute_save_with_set_clause()` reuses `_build_set_clause()` for reliable per-field variable binding

- **`raw_query(inline_dicts=True)`** — Inline large nested dict variables directly in the query string

  ```python
  # Bypass CBOR variable binding for complex parameters
  await GameTable.raw_query(
      "UPDATE game_tables:abc SET game_state = $state;",
      variables={"state": large_nested_dict},
      inline_dicts=True,  # NEW — converts $state to inline JSON
  )
  ```

  - `inline_dict_variables()` utility replaces `$var` references with JSON literals for complex variables
  - Simple (non-dict) variables remain as parameterized bindings
  - Word-boundary matching prevents `$state` from matching `$state_backup`

### What's New in 0.14.2

- **CBOR None → NONE Encoding Fix** — Python `None` is now correctly encoded as SurrealDB `NONE` (absent field) instead of `NULL`

  ```python
  # Before (v0.14.1): None → CBOR null → SurrealDB NULL → rejected by option<T>
  # After (v0.14.2): None → CBORTag(TAG_NONE) → SurrealDB NONE → accepted

  class Player(BaseSurrealModel):
      model_config = SurrealConfigDict(table_name="players", schema_mode="SCHEMAFULL")
      nickname: str | None = None  # option<string> in SurrealDB

  player = Player(nickname=None)
  await player.save()  # Now works on SCHEMAFULL tables
  ```

  - `_preprocess_for_cbor()` recursively converts `None` to `CBORTag(TAG_NONE, None)` before `cbor2.dumps()`
  - JSON protocol: `_strip_none_values()` strips None keys from dicts (JSON has no NONE concept)
  - Fixes Issue #2 and likely Issue #4 (large nested dict parameter binding)

- **Token Validation Cache** — In-memory TTL cache for `validate_token()` to avoid ephemeral HTTP connections

  ```python
  # Configure cache TTL (default: 300 seconds)
  User.configure_token_cache(ttl=600)

  # Cached validation — no network call on cache hit
  record_id = await User.validate_token(token)  # First call: HTTP roundtrip
  record_id = await User.validate_token(token)  # Cache hit: instant

  # Local JWT decode — zero network calls (trusted backend only)
  record_id = User.validate_token_local(token)

  # Cache management
  User.invalidate_token_cache(token)  # Invalidate specific token
  User.invalidate_token_cache()       # Clear entire cache
  ```

  - `_token_cache: ClassVar[dict]` with `(record_id, expires_at)` entries
  - `validate_token_local()` decodes JWT payload locally, checks `exp` claim
  - `configure_token_cache(ttl=)` and `invalidate_token_cache(token=)` classmethods

- **`validate_assignment=True`** — Pydantic now validates field assignments on `BaseSurrealModel`

  ```python
  event = Event(started_at=datetime.now())
  event.started_at = "2026-02-13T10:00:00Z"  # Auto-coerced to datetime
  assert isinstance(event.started_at, datetime)  # True
  ```

- **`flexible_fields` Config** — Discoverable alternative to `json_schema_extra` for FLEXIBLE TYPE

  ```python
  class GameSession(BaseSurrealModel):
      model_config = SurrealConfigDict(
          table_name="game_sessions",
          schema_mode="SCHEMAFULL",
          flexible_fields=["game_state", "metadata"],  # NEW
      )
      game_state: dict | None = None   # → DEFINE FIELD FLEXIBLE TYPE option<object>
      metadata: dict | None = None     # → DEFINE FIELD FLEXIBLE TYPE option<object>
  ```

  - `SurrealConfigDict(flexible_fields=["field1", "field2"])` in model config
  - Migration introspector checks both `json_schema_extra` and `flexible_fields`

### What's New in 0.14.0

- **Test Fixtures** — Declarative test data with automatic cleanup via `SurrealFixture` + `@fixture`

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

  - `@fixture` decorator scans class attributes for `BaseSurrealModel` instances
  - `load()` async context manager: saves on enter, deletes on exit
  - Fixture instances accessible by attribute name (e.g., `fixtures.alice`)
  - New files: `src/surreal_orm/testing/fixtures.py`

- **Model Factories** — Factory Boy-style data generation with zero external dependencies

  ```python
  from surreal_orm.testing import ModelFactory, Faker

  class UserFactory(ModelFactory):
      class Meta:
          model = User

      name = Faker("name")
      email = Faker("email")
      age = Faker("random_int", min=18, max=80)
      role = "player"

  user = UserFactory.build()              # In-memory (unit tests)
  user = await UserFactory.create()       # Saved to DB (integration tests)
  users = await UserFactory.create_batch(50)
  admin = await UserFactory.create(role="admin")  # Override fields
  ```

  - Built-in `Faker` with 14 providers: name, email, random_int, random_float, text, sentence, word, uuid, boolean, date, datetime, choice, first_name, last_name
  - `build()` / `build_batch()` for unit tests (no DB)
  - `create()` / `create_batch()` for integration tests (saves to DB)
  - New files: `src/surreal_orm/testing/factories.py`

- **QueryLogger** — Profile and debug all ORM queries with timing

  ```python
  from surreal_orm.debug import QueryLogger

  async with QueryLogger() as logger:
      users = await User.objects().filter(role="admin").exec()
      await user.save()

  for q in logger.queries:
      print(f"{q.sql} — {q.duration_ms:.1f}ms")
  print(f"Total: {logger.total_queries} queries, {logger.total_ms:.1f}ms")
  ```

  - `QueryLog` dataclass: `sql`, `variables`, `duration_ms`, `timestamp`
  - `QueryLogger` async context manager with `total_queries` and `total_ms` properties
  - Async-safe via `contextvars.ContextVar`
  - All query paths instrumented: `QuerySet`, `save()`, `update()`, `merge()`, `delete()`, `raw_query()`, `atomic_*()`
  - New file: `src/surreal_orm/debug.py`

- **15 Jupyter Notebooks** — Comprehensive themed examples in `examples/`:
  - `00_setup` through `14_testing_debug`, ordered from simple to complex
  - Each notebook covers a theme (CRUD, Queries, Relations, Signals, Auth, Search, Geo, Realtime, etc.)
  - Practical use cases: e-commerce, social network, admin dashboard, AI/RAG pipeline

### What's New in 0.13.0

- **DEFINE EVENT (Server-Side Triggers)** — Migration operations for SurrealDB's DEFINE EVENT

  ```python
  from surreal_orm import DefineEvent, RemoveEvent

  # In migrations
  DefineEvent(
      name="email_audit", table="users",
      when="$before.email != $after.email",
      then="CREATE audit_log SET table = 'user', record = $value.id, action = $event",
  )
  ```

  - `DefineEvent` / `RemoveEvent` migration operations
  - `EventState` dataclass for schema tracking + diff detection
  - `parse_define_event()` parser for DEFINE EVENT statements
  - `DatabaseIntrospector` parses events from INFO FOR TABLE
  - `ModelCodeGenerator` generates informational event comments

- **Geospatial Fields & Queries** — Typed geometry fields with distance-based queries

  ```python
  from surreal_orm.fields import PointField, PolygonField
  from surreal_orm.geo import GeoDistance

  class Store(BaseSurrealModel):
      name: str
      location: PointField          # geometry<point>
      delivery_area: PolygonField   # geometry<polygon>

  # Proximity search
  nearby = await Store.objects().nearby("location", (-73.98, 40.74), max_distance=5000).exec()

  # Distance annotation (compatible with annotate() interface)
  stores = await Store.objects().annotate(
      dist=GeoDistance("location", (-73.98, 40.74)),
  ).order_by("dist").limit(10).exec()
  ```

  - `GeoField["point"]`, `PointField`, `PolygonField`, `LineStringField`, `MultiPointField`
  - `is_geo_field()`, `get_geo_info()` detection helpers
  - `GeoDistance` annotation helper (same `to_surql()` interface as `SearchScore`)
  - `QuerySet.nearby(field, point, max_distance)` fluent method
  - New files: `src/surreal_orm/fields/geometry.py`, `src/surreal_orm/geo.py`

- **Materialized Views** — Read-only models backed by `DEFINE TABLE ... AS SELECT`

  ```python
  class OrderStats(BaseSurrealModel):
      model_config = SurrealConfigDict(
          table_name="order_stats",
          view_query="SELECT status, count() AS total FROM orders GROUP BY status",
      )
      status: str
      total: int
  ```

  - `SurrealConfigDict(view_query=...)` configuration
  - Read-only guard on `save()`, `update()`, `merge()`, `delete()` (raises `TypeError`)
  - `CreateTable(view_query=...)` generates `DEFINE TABLE ... AS (...);`
  - Schema diff detects view_query changes

- **TYPE RELATION Enforcement** — Graph edge constraints in migrations

  ```python
  class Likes(BaseSurrealModel):
      model_config = SurrealConfigDict(
          table_type=TableType.RELATION,
          relation_in="person",
          relation_out=["blog_post", "book"],
          enforced=True,
      )
  ```

  - `TableType.RELATION` and `TableType.ANY` enum values
  - `SurrealConfigDict(relation_in=..., relation_out=..., enforced=True)`
  - `CreateTable` generates `TYPE RELATION IN ... OUT ... ENFORCED`
  - `parse_define_table()` extracts RELATION IN/OUT/ENFORCED clauses

### What's New in 0.12.0

- **Vector Similarity Search** — KNN search with HNSW indexes for AI/RAG pipelines

  ```python
  from surreal_orm.fields import VectorField

  class Document(BaseSurrealModel):
      title: str
      embedding: VectorField[1536]

  # KNN similarity search (top 10 nearest neighbours)
  docs = await Document.objects().similar_to("embedding", query_vector, limit=10).exec()

  # With search effort tuning
  docs = await Document.objects().similar_to("embedding", query_vector, limit=10, ef=40).exec()
  # SELECT *, vector::distance::knn() AS _knn_distance FROM documents
  # WHERE embedding <|10, 40|> $_knn_vec ORDER BY _knn_distance;

  # Combined with filters
  docs = await Document.objects().filter(category="science").similar_to(
      "embedding", query_vector, limit=5
  ).exec()
  ```

  - **`VectorField[dim]`** and **`VectorField[dim, "F64"]`** — Type annotation with dimension and optional vector type
  - **`is_vector_field()`**, **`get_vector_info()`** — Detection and metadata extraction helpers
  - **`similar_to(field, vector, limit, *, ef)`** — KNN search using `<|N|>` operator
  - Auto-adds `vector::distance::knn() AS _knn_distance` to SELECT and ORDER BY
  - `_knn_distance` attached to result model instances

- **Full-Text Search** — BM25 scoring, highlighting, and multi-field search

  ```python
  from surreal_orm import SearchScore, SearchHighlight

  # Single-field search
  posts = await Post.objects().search(title="quantum").exec()

  # Multi-field with scoring and highlights
  results = await Post.objects().search(title="quantum", body="physics").annotate(
      relevance=SearchScore(0),
      snippet=SearchHighlight("<b>", "</b>", 0),
  ).exec()
  ```

  - **`QuerySet.search(**field_queries)`** — FTS using `@N@` match operator
  - **`SearchScore(ref)`** — Annotation for `search::score(N)` BM25 relevance
  - **`SearchHighlight(open_tag, close_tag, ref)`** — Annotation for `search::highlight()`
  - Multi-field search with auto-incrementing match references

- **Hybrid Search** — Reciprocal Rank Fusion combining vector + FTS

  ```python
  results = await Document.objects().hybrid_search(
      vector_field="embedding", vector=query_vec, vector_limit=20,
      text_field="content", text_query="machine learning", text_limit=20,
      rrf_k=60,
  )
  ```

  - **`hybrid_search()`** — Uses `search::rrf()` for ranking fusion
  - Configurable `vector_limit`, `text_limit`, `rrf_k` parameters

- **HNSW & FTS Index Operations** — Full migration support for vector and full-text indexes

  ```python
  from surreal_orm.migrations.operations import CreateIndex, DefineAnalyzer

  # HNSW vector index
  CreateIndex(table="documents", name="vec_idx", fields=["embedding"],
              hnsw=True, dimension=1536, dist="COSINE", vector_type="F32")

  # FTS index with BM25 and highlights
  CreateIndex(table="posts", name="ft_title", fields=["title"],
              search_analyzer="my_az", bm25=(1.2, 0.75), highlights=True)

  # Custom text analyzer
  DefineAnalyzer(name="english", tokenizers=["blank", "class"],
                 filters=["lowercase", "snowball(english)"])
  ```

  - `CreateIndex` expanded: `hnsw`, `dimension`, `dist`, `vector_type`, `efc`, `m`, `concurrently`, `bm25`, `highlights`
  - `DefineAnalyzer` / `RemoveAnalyzer` migration operations
  - `AnalyzerState` and expanded `IndexState` for schema diffing
  - `parse_define_index()` and `parse_define_analyzer()` parsers
  - `DatabaseIntrospector` parses analyzers from `INFO FOR DB`
  - `ModelCodeGenerator` generates `VectorField` annotations for HNSW-indexed fields

### What's New in 0.11.0

- **Subqueries** — Embed a `QuerySet` as a filter value in another `QuerySet`

  ```python
  from surreal_orm import Subquery

  # Users who placed orders above $100
  top_ids = Order.objects().filter(total__gte=100).select("user_id")
  users = await User.objects().filter(id__in=Subquery(top_ids)).exec()
  # SELECT * FROM users WHERE id IN (SELECT VALUE user_id FROM orders WHERE total >= $_f0);

  # Scalar subquery in annotate
  users = await User.objects().annotate(
      order_count=Subquery(Order.objects().select("count()")),
  ).exec()
  ```

  - **`Subquery(queryset)`** — Wraps a `QuerySet` for inline sub-SELECT
  - Parameterized variables remapped via shared counter — no collisions
  - Works with all filter operators (`__in`, `=`, etc.) and Q objects
  - Nested subqueries supported (subquery within a subquery)
  - Usable in `annotate()` for scalar sub-SELECT expressions

- **Query Cache** — TTL-based query result caching with signal-based auto-invalidation

  ```python
  from surreal_orm import QueryCache

  # Configure cache at startup
  QueryCache.configure(default_ttl=120, max_size=500)

  # Cache a query result for 30 seconds
  users = await User.objects().filter(role="admin").cache(ttl=30).exec()

  # Automatic invalidation on save/update/delete
  await user.save()  # clears all cached entries for this table

  # Manual invalidation
  QueryCache.invalidate(User)
  QueryCache.clear()
  ```

  - **`QueryCache.configure()`** — Global settings: `default_ttl`, `max_size`, `enabled`
  - **`QuerySet.cache(ttl=N)`** — Opt-in caching per query
  - SHA-256 cache keys from query + variables + table
  - FIFO eviction at `max_size`
  - Auto-invalidation via `post_save`, `post_delete`, `post_update` signals

- **Prefetch Objects** — Fine-grained control over `prefetch_related()` batching

  ```python
  from surreal_orm import Prefetch

  # Simple string prefetch (existing behavior, now executes)
  users = await User.objects().prefetch_related("wrote").exec()

  # Prefetch with custom queryset and custom attribute
  users = await User.objects().prefetch_related(
      Prefetch("wrote", queryset=Post.objects().filter(published=True), to_attr="published_posts"),
  ).exec()
  for user in users:
      print(user.published_posts)  # Already loaded
  ```

  - **`Prefetch(relation_name, queryset=None, to_attr=None)`** — Descriptor class
  - `prefetch_related()` now accepts both strings and `Prefetch` objects
  - `_execute_prefetch()` batch-fetches related records after main query
  - Results attached to parent instances via `object.__setattr__`

### What's New in 0.10.0

- **Schema Introspection** — Generate Python model code from an existing SurrealDB database. Parses `INFO FOR DB` / `INFO FOR TABLE` results and produces fully-typed Pydantic model source code.

  ```python
  from surreal_orm import generate_models_from_db, schema_diff

  # Generate Python model code from existing database
  code = await generate_models_from_db(output_path="models.py")

  # Compare Python models against live database schema
  operations = await schema_diff(models=[User, Order, Product])
  ```

  - **`DatabaseIntrospector`** — Parses `INFO FOR DB` / `INFO FOR TABLE` into `SchemaState`
  - **`ModelCodeGenerator`** — Converts `SchemaState` to Python model source code
  - **`define_parser`** module — Parses DEFINE TABLE, FIELD, INDEX, ACCESS statements
  - Handles generic types (`array<string>`, `option<int>`, `record<users>`), VALUE/ASSERT expressions, encrypted fields, FLEXIBLE, READONLY
  - **CLI:** `surreal-orm inspectdb` and `surreal-orm schemadiff` commands

- **Multi-Database Support** — Named connection registry for routing models to different databases.

  ```python
  # Register named connections
  SurrealDBConnectionManager.add_connection("default", url=..., ns=..., db=...)
  SurrealDBConnectionManager.add_connection("analytics", url=..., ns=..., db=...)

  # Model-level routing
  class AnalyticsEvent(BaseSurrealModel):
      model_config = SurrealConfigDict(connection="analytics")

  # Context manager override (async-safe via contextvars)
  async with SurrealDBConnectionManager.using("analytics"):
      events = await AnalyticsEvent.objects().all()
  ```

  - **`ConnectionConfig`** — Frozen dataclass for immutable connection settings
  - **`add_connection("name", ...)`** — Register named connections
  - **`using("name")`** — Async context manager override (async-safe via `contextvars`)
  - **`SurrealConfigDict(connection="name")`** — Model-level connection routing
  - **`get_connection_name()`** — Priority: context var > model config > `"default"`
  - Full backward compatibility: `set_connection()` delegates to `add_connection("default", ...)`
  - `list_connections()`, `get_config()`, `remove_connection()` registry management

### What's New in 0.9.0

- **Live Models** — ORM-level real-time subscriptions via WebSocket Live Queries. `QuerySet.live()` returns a typed async iterator that yields `ModelChangeEvent` instances with full Pydantic model objects.

  ```python
  from surreal_orm import LiveAction

  async with User.objects().filter(role="admin").live() as stream:
      async for event in stream:
          match event.action:
              case LiveAction.CREATE:
                  print(f"New admin: {event.instance.name}")
              case LiveAction.UPDATE:
                  print(f"Admin updated: {event.instance}")
              case LiveAction.DELETE:
                  print(f"Admin removed: {event.record_id}")
  ```

  - **`ModelChangeEvent[T]`** — Typed dataclass with `action`, `instance: T`, `record_id`, `changed_fields`, `raw`
  - **`LiveModelStream[T]`** — Async context manager + iterator wrapping SDK `LiveSelectStream`
  - **Filter integration** — QuerySet filters translate to live query WHERE clauses with parameterized variables
  - **`auto_resubscribe=True`** — Seamless recovery from WebSocket disconnects
  - **`diff=True`** — Receive only changed fields (DIFF mode)

- **Change Feed Integration** — HTTP-based change data capture at the ORM level. `QuerySet.changes()` returns a typed async iterator for event streaming.

  ```python
  async for event in User.objects().changes(since="2026-01-01"):
      await publish_to_queue({
          "type": f"user.{event.action.value.lower()}",
          "data": event.raw,
      })
  ```

  - **`ChangeModelStream[T]`** — Async iterator wrapping SDK `ChangeFeedStream`
  - **Cursor tracking** — `.cursor` property for resumable streaming
  - **Configurable polling** — `poll_interval` and `batch_size` parameters
  - **HTTP-only** — No WebSocket required, works with existing HTTP connection

- **`post_live_change` Signal** — New signal fired when live query events are received, separate from local CRUD signals (`post_save`, etc.)

  ```python
  from surreal_orm import post_live_change, LiveAction

  @post_live_change.connect(Player)
  async def on_player_change(sender, instance, action, record_id, **kwargs):
      if action == LiveAction.CREATE:
          await ws_manager.broadcast({"type": "player_joined", "name": instance.name})
  ```

- **WebSocket Connection Manager** — `SurrealDBConnectionManager` now manages an optional WebSocket connection alongside HTTP, created lazily on first `.live()` call.

  ```python
  # Automatic — WebSocket created lazily
  async with User.objects().filter(active=True).live() as stream:
      ...

  # Manual access
  ws_conn = await SurrealDBConnectionManager.get_ws_client()
  ```

### What's New in 0.8.0

- **Auth Module: Ephemeral Connections** (Bug 1 - Critical) — `signup()`, `signin()`, and `authenticate_token()` no longer mutate the root singleton connection. They create isolated ephemeral `HTTPConnection` instances that are closed after each call, preventing concurrent ORM operation failures.

- **Auth Module: Configurable Access Name** (Bug 2 - High) — Access name is no longer hardcoded to `{table}_auth`. Configure it via `access_name` in `SurrealConfigDict`:

  ```python
  class User(AuthenticatedUserMixin, BaseSurrealModel):
      model_config = SurrealConfigDict(
          table_type=TableType.USER,
          access_name="account",  # Custom DEFINE ACCESS name
      )
  ```

- **Auth Module: `signup()` Returns Token** (Bug 3 - High) — `signup()` now returns `tuple[Self, str]` (user + JWT token), matching `signin()`:

  ```python
  # Before (v0.7.0)
  user = await User.signup(email="alice@example.com", password="secret", name="Alice")

  # After (v0.8.0)
  user, token = await User.signup(email="alice@example.com", password="secret", name="Alice")
  ```

- **Auth Module: `authenticate_token()` Fixed + `validate_token()`** (Bug 4 - Medium)

  - Added `authenticate()` RPC method to `BaseSurrealConnection` in the SDK
  - Fixed `authenticate_token()` — now returns `tuple[Self, str] | None` (user + record_id)
  - Added `validate_token()` — lightweight method returning `str | None` (just the record ID)

  ```python
  # Full validation (fetches user from DB)
  result = await User.authenticate_token(token)
  if result:
      user, record_id = result

  # Lightweight validation (just checks token + gets record ID)
  record_id = await User.validate_token(token)
  ```

- **Computed Fields** — Server-side computed fields using SurrealDB's `DEFINE FIELD ... VALUE <expression>` syntax. Computed fields default to `None` in Python and are auto-computed by SurrealDB on write.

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
      item_count: Computed[int] = Computed("array::len(items)")
  ```

  - **Auto-excluded from writes** — `get_server_fields()` auto-includes computed fields
  - **Migration support** — Introspector generates `DEFINE FIELD ... VALUE <expression>`
  - **Dual-use API** — `Computed[T]` for type annotation, `Computed("expr")` for default value

### What's New in 0.7.0

- **`merge(refresh=False)`** — Skip the extra SELECT after UPDATE for fire-and-forget operations

  ```python
  # Only generates UPDATE, skips the SELECT round-trip
  await user.merge(last_seen=SurrealFunc("time::now()"), refresh=False)
  ```

- **`call_function()`** — Invoke custom SurrealDB stored functions from the ORM

  ```python
  # On connection manager
  result = await SurrealDBConnectionManager.call_function(
      "acquire_game_lock",
      params={"table_id": tid, "pod_id": pid, "ttl": 30},
  )

  # On any model class
  result = await GameTable.call_function("release_game_lock", params={...})
  ```

- **`extra_vars` on `save()` and `merge()`** — Bind additional query variables for SurrealFunc expressions that reference parameters

  ```python
  await user.save(
      server_values={"password_hash": SurrealFunc("crypto::argon2::generate($password)")},
      extra_vars={"password": raw_password},
  )
  ```

- **`fetch()` + FETCH clause** — Resolve record links inline to avoid N+1 queries

  ```python
  posts = await Post.objects().fetch("author", "tags").exec()
  # Generates: SELECT * FROM posts FETCH author, tags;

  # select_related() also maps to FETCH
  stats = await PlayerStats.objects().select_related("user").exec()
  ```

- **`remove_all_relations()` with list support** — Remove multiple relation types in one call

  ```python
  await table.remove_all_relations(
      ["has_player", "has_action", "has_state"], direction="out",
  )
  ```

### What's New in 0.6.0

- **Q Objects for Complex Queries** - Django-style composable query expressions

  - **`Q` class** - Combine conditions with `|` (OR), `&` (AND), and `~` (NOT) operators
  - **Use case**: Complex WHERE clauses that require OR logic or negation

    ```python
    from surreal_orm import Q

    # OR query
    users = await User.objects().filter(
        Q(name__contains="alice") | Q(email__contains="alice"),
    ).exec()

    # AND with OR
    users = await User.objects().filter(
        Q(role="admin") & (Q(age__gte=18) | Q(is_verified=True)),
    ).exec()

    # NOT
    users = await User.objects().filter(~Q(status="banned")).exec()

    # Q objects + regular kwargs (mixed)
    users = await User.objects().filter(
        Q(id__contains=search) | Q(email__contains=search),
        role="admin",
    ).order_by("-created_at").limit(10).exec()
    ```

- **Parameterized Filters (Security)** - All filter values are now bound as query variables

  - **Automatic parameterization** - Filter values use `$_fN` variables instead of string interpolation
  - **Prevents injection** - Values are never directly embedded in query strings
  - **Backwards compatible** - Existing `$variable` references still work via `.variables()`

    ```python
    # Before (v0.5.x): values were string-interpolated with repr()
    # SELECT * FROM users WHERE age > 18;

    # After (v0.6.0): values are parameterized
    # SELECT * FROM users WHERE age > $_f0;  with {"_f0": 18}

    # Explicit variable references still work
    users = await User.objects().filter(age__gte="$min_age").variables(min_age=18).exec()
    ```

- **SurrealFunc for Server-Side Functions** - Embed raw SurrealQL expressions in save/update

  - **`SurrealFunc(expression)`** - Marker for server-side function calls
  - **Use case**: Using `time::now()`, `crypto::argon2::generate()`, or other SurrealQL functions

    ```python
    from surreal_orm import SurrealFunc

    # In save() with server_values parameter
    player = Player(seat_position=1)
    await player.save(server_values={
        "joined_at": SurrealFunc("time::now()"),
    })
    # Generates: UPSERT players:... SET seat_position = $_sv_seat_position, joined_at = time::now()

    # In merge() - SurrealFunc values detected automatically
    await player.merge(last_ping=SurrealFunc("time::now()"))
    # Generates: UPDATE players:... SET last_ping = time::now()
    ```

- **`remove_all_relations()`** - Bulk relation deletion on model instances

  - **Direction support**: `"out"`, `"in"`, or `"both"`
  - **Transaction support** via `tx` parameter
  - **Use case**: Cleaning up all edges of a type before deletion or reset

    ```python
    # Remove all outgoing "has_player" edges from this table
    await table.remove_all_relations("has_player", direction="out")

    # Remove all incoming "follows" edges (who follows this user)
    await user.remove_all_relations("follows", direction="in")

    # Remove both directions
    await user.remove_all_relations("follows", direction="both")

    # Within a transaction
    async with SurrealDBConnectionManager.transaction() as tx:
        await table.remove_all_relations("has_player", direction="out", tx=tx)
    ```

- **Django-style `-field` Ordering** - Shorthand for descending order

  ```python
  # New shorthand (v0.6.0)
  users = await User.objects().order_by("-created_at").exec()

  # Equivalent to (still works)
  users = await User.objects().order_by("created_at", OrderBy.DESC).exec()
  ```

- **Bug Fix: `isnull` Lookup** - Fixed `filter(field__isnull=True)` generating `field IS True` instead of `field IS NULL`

  ```python
  # Before (broken): WHERE deleted_at IS True
  # After (fixed):   WHERE deleted_at IS NULL
  users = await User.objects().filter(deleted_at__isnull=True).exec()
  ```

### What's New in 0.5.9

- **Atomic Array Operations** - Server-side array mutations that avoid read-modify-write conflicts

  - **`atomic_append(record_id, field, value)`** - Append a value to an array using `array::append()` (allows duplicates)
  - **`atomic_remove(record_id, field, value)`** - Remove a value from an array using `-=` operator
  - **`atomic_set_add(record_id, field, value)`** - Add a value to an array only if not already present using `+=` operator
  - **Use case**: Multi-pod deployments where concurrent workers update the same array field

    ```python
    # Instead of read-modify-write (causes transaction conflicts):
    #   event = await Event.objects().get(event_id)
    #   event.processed_by.append(pod_id)
    #   await event.save()

    # Use atomic operations (no conflicts):
    await Event.atomic_append(event_id, "processed_by", pod_id)
    await Event.atomic_set_add(event_id, "processed_by", pod_id)  # no duplicates
    await Event.atomic_remove(event_id, "tags", "deprecated")
    ```

- **Transaction Conflict Retry** - Automatic retry decorator for conflict errors

  - **`retry_on_conflict(max_retries=3)`** - Decorator with exponential backoff + jitter
  - **`TransactionConflictError`** - New exception subclass for conflict detection

    ```python
    from surreal_orm import retry_on_conflict

    @retry_on_conflict(max_retries=5, base_delay=0.05)
    async def process_event(event_id: str, pod_id: str):
        await Event.atomic_set_add(event_id, "processed_by", pod_id)
    ```

- **Relation Direction Control** - `reverse` parameter for `relate()` and `remove_relation()`

  - **`reverse=True`** swaps the direction: `to -> relation -> self` instead of `self -> relation -> to`
  - **Use case**: When schema defines edges in opposite direction from the calling context

    ```python
    # Normal: game_tables:abc -> created -> users:xyz
    await table.relate("created", creator)

    # Reverse: users:xyz -> created -> game_tables:abc
    await table.relate("created", creator, reverse=True)

    # Also works with remove_relation
    await table.remove_relation("created", creator, reverse=True)
    ```

- **New Query Lookup Operators** - Server-side array filtering

  - **`not_contains`** - Generates `CONTAINSNOT` for excluding array values
  - **`containsall`** - Generates `CONTAINSALL` for matching all values
  - **`containsany`** - Generates `CONTAINSANY` for matching any value
  - **`not_in`** - Generates `NOT IN` for exclusion sets

    ```python
    # Server-side filter: events NOT containing this pod_id
    events = await Event.objects().filter(
        processed_by__not_contains=pod_id,
        status="pending",
    ).exec()

    # Events containing ALL required tags
    events = await Event.objects().filter(
        tags__containsall=["urgent", "production"],
    ).exec()
    ```

### What's New in 0.5.8

- **Around Signals** - Generator-based middleware pattern for wrapping DB operations

  - **Around signal types**: `around_save`, `around_delete`, `around_update`
  - **Use case**: Shared state between before/after logic, timing, guaranteed cleanup

  ```python
  from surreal_orm import around_save, around_delete

  @around_save.connect(Player)
  async def time_player_save(sender, instance, created, **kwargs):
      """Wrap save with timing measurement."""
      import time
      start = time.time()

      yield  # <-- The save() operation happens here

      duration = time.time() - start
      await log_audit(f"Saved {instance.id} in {duration:.3f}s")

  @around_delete.connect(Player)
  async def delete_with_lock(sender, instance, **kwargs):
      """Hold a lock during delete with guaranteed cleanup."""
      lock = await acquire_lock(f"player:{instance.id}")
      try:
          yield  # <-- delete happens while lock is held
      finally:
          await release_lock(lock)  # Always runs, even on error
  ```

  - **Key advantages over pre/post signals**:
    - Shared local variables between before/after code
    - Guaranteed cleanup with `try/finally`
    - Single handler for both phases
    - Cleaner timing and metrics collection

  - **Execution order**: `pre_* → around(before) → DB operation → around(after) → post_*`

### What's New in 0.5.7

- **Model Signals** - Django-style event hooks for model lifecycle operations

  - **Signal types**: `pre_save`, `post_save`, `pre_delete`, `post_delete`, `pre_update`, `post_update`
  - **Use case**: Push real-time updates to WebSocket clients immediately after database operations

  ```python
  from surreal_orm import post_save, post_delete

  @post_save.connect(Player)
  async def on_player_saved(sender, instance, created, **kwargs):
      """Called after any Player is saved."""
      if instance.is_ready:
          await ws_manager.broadcast_to_table(
              instance.table_id,
              {"type": "player_ready", "player_id": str(instance.id)}
          )

  @post_delete.connect(Player)
  async def on_player_deleted(sender, instance, **kwargs):
      """Called after any Player is deleted."""
      await ws_manager.broadcast({"type": "player_left", "id": instance.id})
  ```

  - **Signal arguments**:
    - `sender`: The model class
    - `instance`: The model instance
    - `created` (save only): True if new record, False if update
    - `update_fields` (update only): Dict of fields being updated
    - `tx`: Transaction context if within a transaction

### What's New in 0.5.6

- **Bug Fix: Issue #8 bis (Numeric ID escaping in relation queries)**

  - **Fixed missing ID escaping in graph traversal queries** - When using `get_related()`, `RelationQuerySet`, or `RelationInfo.get_traversal_query()` with IDs starting with digits, the queries would fail with parse errors.

    ```python
    # Before (v0.5.5.3) - Parse error for numeric IDs in relations
    table = GameTable(id="7qvdzsc14e5clo8sg064", ...)
    await table.save()
    players = await table.get_related("has_player", direction="out", model_class=Player)
    # Parse error: Failed to parse query - expected identifier, found '7qvdzsc'

    # After (v0.5.6) - Properly escaped
    players = await table.get_related("has_player", direction="out", model_class=Player)
    # Generates: SELECT VALUE out.* FROM has_player WHERE in = game_tables:`7qvdzsc14e5clo8sg064`;
    ```

  - **Files Fixed**:
    - `fields/relation.py` - `RelationInfo.get_traversal_query()` now uses `escape_record_id()`
    - `relations.py` - `RelationQuerySet._build_traversal_query()` now uses `escape_record_id()`

### What's New in 0.5.5.3

- **Bug Fix: Issue #10 (RecordId objects in non-id fields)**

  - **Fixed RecordId objects not converted to strings in foreign key fields** - When using CBOR protocol, fields like `user_id`, `table_id` returned `RecordId` objects instead of strings, causing Pydantic validation errors.

    ```python
    # Before (v0.5.5.2) - RecordId objects caused validation errors
    record = await Model.objects().get("id")
    print(record.user_id)  # RecordId(table='users', id='abc123')

    # After (v0.5.5.3) - Converted to proper strings
    print(record.user_id)  # "users:abc123"
    ```

  - **Fix**: `_preprocess_db_record()` now converts RecordId objects in ALL fields:
    - For `id` field: extracts just the id part (e.g., `"abc123"`)
    - For other fields: converts to "table:id" format (e.g., `"users:abc123"`)

### What's New in 0.5.5.2

- **Critical Bug Fix: Issue #9 (datetime_type regression)**

  - **Fixed Pydantic validation error for datetime fields** - In v0.5.5.1, records containing datetime fields failed Pydantic validation when loaded from the database, causing `from_db()` to silently return dict values instead of model instances.

  - **Fix**: Added `_preprocess_db_record()` method to handle datetime parsing and RecordId conversion before Pydantic validation.

### What's New in 0.5.5.1

- **Critical Bug Fixes** - Fixes for issues reported in production usage

  - **Issue #8 (CRITICAL): IDs starting with digits** - Fixed parse error when record IDs start with a digit (e.g., `7qvdzsc14e5clo8sg064`). IDs are now properly escaped with backticks when needed.

    ```python
    # Now works correctly
    table = await GameTable.objects().get("7qvdzsc14e5clo8sg064")

    # IDs starting with digits are automatically escaped
    # Generates: SELECT * FROM game_tables:`7qvdzsc14e5clo8sg064`
    ```

  - **Issue #3 (HIGH): data: prefix strings** - Fixed issue where strings starting with `data:` (like data URLs) were interpreted as record links. CBOR protocol is now the default for HTTP connections.

    ```python
    # Now works correctly
    player.avatar = "data:image/png;base64,iVBORw0KGgo..."
    await player.save()  # Saves as string, not record link
    ```

  - **Issue #1 (HIGH): Full record ID format in .get()** - `.get()` now properly handles both ID formats using the new `parse_record_id()` utility.

  - **Issue #2 (MEDIUM): remove_relation() string IDs** - Fixed to properly use parameterized queries when removing relations with string IDs.

  - **Issue #7 (MEDIUM): get_related() with direction=in** - Improved query syntax using `SELECT VALUE field.*` for more reliable record extraction.

  - **Bug fix: update() table name** - Fixed bug where `update()` used `self.__class__.__name__` instead of `self.get_table_name()`, causing failures with custom table names.

- **SDK Enhancements**

  - **HTTP CBOR Protocol** - HTTP connections now support CBOR protocol (default) in addition to JSON. This fixes the data URL interpretation issue.

    ```python
    # CBOR is now the default for both HTTP and WebSocket
    SurrealDBConnectionManager.set_connection(
        url="http://localhost:8000",
        user="root",
        password="root",
        namespace="test",
        database="test",
        protocol="cbor",  # Default, can use "json" for debugging
    )
    ```

- **New Utility Functions** - Added to `surreal_orm.utils`:

  - `needs_id_escaping(record_id)` - Check if an ID needs escaping
  - `escape_record_id(record_id)` - Escape an ID with backticks if needed
  - `format_thing(table, record_id)` - Format a full thing reference with proper escaping
  - `parse_record_id(full_id)` - Parse a record ID into (table, id) tuple

### What's New in 0.5.5

- **CBOR Protocol (Default)** - Binary protocol for WebSocket connections

  - **CBOR is now required** - `cbor2>=5.6.0` is a required dependency (no longer optional)
  - **CBOR is the default protocol** - WebSocket connections use `protocol="cbor"` by default
  - **Aligns with official SurrealDB SDK** - Uses the same protocol as the official Python SDK

    ```python
    # CBOR is the default protocol (no need to specify)
    async with SurrealDB.ws("ws://localhost:8000", "ns", "db") as db:
        # data:xxx strings are handled correctly
        await db.create("files", {"content": "data:image/png;base64,..."})

    # Use JSON only for debugging/compatibility
    async with SurrealDB.ws("ws://localhost:8000", "ns", "db", protocol="json") as db:
        ...
    ```

  - **Fixes data: prefix issue** - JSON protocol incorrectly interprets `data:xxx` strings as record links. CBOR properly encodes them as strings.
  - **Custom CBOR tags** - Full support for SurrealDB's custom CBOR tags (RecordId, Table, Duration, DateTime, UUID, Decimal)

- **Field Alias Support** - Map Python field names to different database column names

  - **Pydantic Field aliases** - Use `Field(alias="db_column_name")` to map Python fields to DB columns:

    ```python
    class User(BaseSurrealModel):
        # Python 'password' maps to 'password_hash' in database
        password: str = Field(alias="password_hash")

    user = User(password="secret")  # Use Python name
    await user.save()  # Saves as password_hash in DB
    ```

  - **Automatic bidirectional mapping** - Saves use alias names, loads accept both names

- **Sync `unset_connection()`** - Synchronous version for non-async contexts

  - **`unset_connection_sync()`** - New method for use in atexit handlers or `__del__` methods:

    ```python
    # In non-async cleanup code
    SurrealDBConnectionManager.unset_connection_sync()
    ```

### What's New in 0.5.4

- **API Improvements** - Enhanced usability for common operations

  - **Record ID format handling** - `QuerySet.get()` now automatically handles both formats:
    - Just the ID: `get("abc123")`
    - Full SurrealDB format: `get("players:abc123")`
    This eliminates the need to manually strip table prefixes from IDs.

  - **`remove_relation()` accepts string IDs** - The method now accepts both model instances and string IDs:
    - Model instance: `await table.remove_relation("has_player", player_instance)`
    - String ID (full format): `await table.remove_relation("has_player", "players:abc123")`
    - String ID (just ID): `await table.remove_relation("has_player", "abc123")`

  - **`raw_query()` class method** - New method for executing arbitrary SurrealQL queries:

    ```python
    # Simple query
    results = await User.raw_query("SELECT * FROM users WHERE age > 21")

    # With variables (safe from injection)
    results = await User.raw_query(
        "SELECT * FROM users WHERE status = $status",
        variables={"status": "active"}
    )

    # Complex graph query
    results = await User.raw_query(
        "DELETE has_player WHERE in = $table_id AND out = $player_id",
        variables={"table_id": "tables:xyz", "player_id": "players:abc"}
    )
    ```

### What's New in 0.5.3.3

- **Bug Fix**
  - **`from_db()` fields_set** - Fixed bug where `from_db()` marked all fields as "user-set", causing `exclude_unset=True` to include DB-loaded fields (like `created_at`) in subsequent saves. Now `from_db()` clears `__pydantic_fields_set__` so only user-modified fields are sent during updates.

### What's New in 0.5.3.2

- **Critical Bug Fix**
  - **QuerySet table name** - Fixed critical bug where QuerySet used class name (`MyModel`) instead of configured `table_name` from `model_config`. This caused queries to fail silently when using custom table names.

- **API Improvements**
  - **`QuerySet.get()` signature** - Now accepts both `id=` keyword and positional `id_item` parameter for better usability. All these work: `get("id")`, `get(id="id")`, `get(id_item="id")`.

### What's New in 0.5.3.1

- **Bug Fixes** - Critical fixes for partial updates and datetime handling
  - **Partial updates for persisted records** - `save()` now uses `merge()` for already-persisted records, only sending explicitly modified fields. This prevents server-set fields (like `created_at`) from being overwritten with NONE.
  - **datetime parsing from DB** - `_update_from_db()` now automatically parses ISO 8601 datetime strings from SurrealDB into Python `datetime` objects. No more manual conversion needed.
  - **`_db_persisted` flag** - New internal tracking to distinguish between new records (use upsert) and already-persisted records (use merge for partial update).

### What's New in 0.5.3

- **ORM Improvements** - Better save/update behavior
  - **Upsert behavior** - `save()` now uses `upsert` for new records with ID (idempotent, Django-like)
  - **`server_fields` config** - Exclude server-generated fields (created_at, updated_at) from save/update
  - **`merge()` returns self** - Now returns the updated model instance instead of None
  - **`save()` updates self** - No longer returns new instance, updates original in place

- **Bug Fixes** - Critical fixes for ORM
  - **NULL values fix** - `_update_from_db()` preserves `__pydantic_fields_set__` so `exclude_unset=True` works after DB load
  - **datetime for UPDATE** - Server fields excluded via `server_fields` config option

- **SDK Enhancements**
  - **`upsert()` method** - Added to `BaseSurrealConnection` and transactions for create-or-update operations

### What's New in 0.5.2

- **FieldType Enum Improvements** - Enhanced type system for migrations
  - Added `NUMBER`, `SET`, `REGEX` types to `FieldType` enum
  - `generic(inner_type)` method for parameterized types (`array<string>`, `record<users>`)
  - `from_python_type(type)` class method for automatic Python → SurrealDB type mapping
  - Comprehensive docstrings with SurrealDB type documentation
  - `AddField` and `AlterField` now accept `FieldType | str` with validation

- **Bug Fixes** - Critical fixes for SDK and ORM
  - **datetime serialization** - Custom JSON encoder for datetime, date, time, Decimal, UUID in RPC requests
  - **Fluent API** - `connect()` now returns `Self` for method chaining (`await conn.connect().signin(...)`)
  - **Session cleanup** - WebSocket callback tasks properly tracked and cancelled on close
  - **Optional fields** - `exclude_unset=True` in `model_dump()` prevents None from overriding DB defaults
  - **Parameter alias** - `username` parameter alias for `user` in `SurrealDBConnectionManager.set_connection()`
  - **Patch version increment** - Fixed version calculation to use semantic base (x.y.z) instead of full version

### What's New in 0.5.1

- **Dependabot Security Workflows** - Automated security update management
  - Auto-merge for Dependabot PRs after tests pass
  - Patch version tagging (x.x.x.1, x.x.x.2, etc.) for security updates
  - Automatic GitHub releases for security patches

- **SurrealDB Security Monitoring** - Database vulnerability tracking
  - Daily checks for new SurrealDB releases
  - Automatic integration tests with new DB versions
  - Auto-update of DB requirements on security patches
  - Issue creation for compatibility failures

### What's New in 0.5.0

- **Live Select Stream** - Async iterator pattern for real-time change notifications
  - `LiveSelectStream` with `async with` context manager and `async for` iteration
  - `LiveChange` dataclass: `record_id`, `action`, `result`, `changed_fields`
  - `LiveAction` enum: `CREATE`, `UPDATE`, `DELETE`
  - WHERE clause support with parameterized queries
  - DIFF mode for receiving only changed fields

- **Auto-Resubscribe** - Automatic reconnection after WebSocket disconnect
  - `auto_resubscribe=True` parameter on `live_select()`
  - `on_reconnect(old_id, new_id)` callback for tracking ID changes
  - Seamless recovery from K8s pod restarts and network interruptions

- **Typed Function Calls** - Pydantic/dataclass return type support
  - `call(function, params, return_type)` for typed results
  - Automatic conversion to Pydantic models and dataclasses

### What's New in 0.4.0

- **Relations & Graph Traversal** - Declarative relation definitions
  - `ForeignKey`, `ManyToMany`, `Relation` field types
  - `RelationManager` for lazy loading and operations (add, remove, set, clear)
  - Graph traversal with `traverse()` and `graph_query()`
  - `select_related()` and `prefetch_related()` for N+1 prevention
  - Model methods: `relate()`, `remove_relation()`, `get_related()`

### What's New in 0.3.x

- **ORM Transactions** (v0.3.0) - `tx` parameter on save/update/delete, `Model.transaction()` shortcut
- **Aggregations** (v0.3.0) - `Count`, `Sum`, `Avg`, `Min`, `Max` + GROUP BY with `values()`/`annotate()`
- **Bulk Operations** (v0.3.1) - `bulk_create()`, `bulk_update()`, `bulk_delete()` with atomic support

### What's New in 0.2.x

- **Atomic Transactions** - Context manager for atomic operations with auto-commit/rollback
- **Typed Functions API** - Fluent API for SurrealDB built-in and custom functions
- **Django-style Migrations** - Full migration system with CLI
- **JWT Authentication** - SurrealDB native authentication support
- **Test Infrastructure** - Automatic container lifecycle management

---

## Architecture

```text
src/
├── surreal_orm/                 # Django-style ORM
│   ├── __init__.py              # Public API exports
│   ├── connection_config.py     # ConnectionConfig frozen dataclass
│   ├── connection_manager.py    # Named connection registry (uses surreal_sdk)
│   ├── model_base.py            # BaseSurrealModel with CRUD + relation methods
│   ├── query_set.py             # Fluent query builder + graph traversal
│   ├── q.py                     # Q objects for complex OR/AND/NOT queries
│   ├── relations.py             # RelationManager, RelationQuerySet, RelationDescriptor
│   ├── aggregations.py          # Count, Sum, Avg, Min, Max
│   ├── auth.py                  # JWT authentication mixin
│   ├── fields/                  # Field types
│   │   ├── computed.py          # Computed field type (VALUE expressions)
│   │   ├── encrypted.py         # Encrypted field type
│   │   └── relation.py          # ForeignKey, ManyToMany, Relation
│   ├── subquery.py              # Subquery class for inline sub-SELECT
│   ├── cache.py                 # QueryCache with TTL + auto-invalidation
│   ├── prefetch.py              # Prefetch class for prefetch_related()
│   ├── types.py                 # TableType enum, SurrealConfigDict
│   ├── introspection.py         # Public API: generate_models_from_db, schema_diff
│   ├── debug.py                 # QueryLogger + QueryLog for query profiling
│   ├── testing/                 # Testing utilities
│   │   ├── __init__.py          # Exports: SurrealFixture, fixture, ModelFactory, Faker
│   │   ├── fixtures.py          # SurrealFixture + @fixture decorator
│   │   └── factories.py         # ModelFactory + Faker (zero external deps)
│   └── migrations/              # Migration system
│       ├── operations.py        # CreateTable, AddField, etc.
│       ├── state.py             # SchemaState with diff algorithm
│       ├── generator.py         # Migration file generator
│       ├── executor.py          # Migration executor
│       ├── define_parser.py     # Parse DEFINE TABLE/FIELD/INDEX/ACCESS
│       ├── db_introspector.py   # Reverse introspection (DB → SchemaState)
│       └── model_generator.py   # SchemaState → Python model source code
│
└── surreal_sdk/                 # Custom SDK (zero external dependencies)
    ├── __init__.py              # SurrealDB.http() / .ws() / .pool()
    ├── exceptions.py            # SurrealDBError, TransactionError, etc.
    ├── types.py                 # QueryResponse, RecordResponse, etc.
    ├── transaction.py           # HTTPTransaction, WebSocketTransaction
    ├── functions.py             # Typed functions API (db.fn.math.sqrt)
    ├── connection/
    │   ├── base.py              # BaseSurrealConnection ABC
    │   ├── http.py              # HTTPConnection (stateless, httpx)
    │   ├── websocket.py         # WebSocketConnection (stateful, aiohttp)
    │   └── pool.py              # ConnectionPool
    └── streaming/
        ├── change_feed.py       # ChangeFeedStream (CDC, HTTP)
        ├── live_query.py        # LiveQuery callback-based (WebSocket)
        └── live_select.py       # LiveSelectStream async iterator (WebSocket)
```

---

## Key Components

### 1. Custom SDK (`surreal_sdk`)

The SDK provides direct connection to SurrealDB without the official package.

**Connection Types:**

```python
from surreal_sdk import SurrealDB

# HTTP (stateless, microservices)
async with SurrealDB.http("http://localhost:8000", "ns", "db") as db:
    await db.signin("root", "root")
    result = await db.query("SELECT * FROM users")

# WebSocket (stateful, real-time)
async with SurrealDB.ws("ws://localhost:8000", "ns", "db") as db:
    await db.signin("root", "root")
    await db.live("orders", callback=on_change)

# Connection Pool
async with SurrealDB.pool("http://localhost:8000", "ns", "db", size=10) as pool:
    await pool.set_credentials("root", "root")
    async with pool.acquire() as conn:
        await conn.query("SELECT * FROM users")
```

**Transactions:**

```python
# Atomic operations with auto-commit/rollback
async with db.transaction() as tx:
    await tx.create("orders:1", {"total": 100})
    await tx.create("payments:1", {"amount": 100})
    # Auto-commit on success, auto-rollback on exception
```

**Typed Functions:**

```python
# Built-in functions
sqrt = await db.fn.math.sqrt(16)           # 4.0
now = await db.fn.time.now()               # datetime
sha = await db.fn.crypto.sha256("data")    # hash

# Custom user-defined functions
result = await db.fn.my_custom_function(arg1, arg2)
```

**Typed Function Calls (v0.5.0):**

```python
from pydantic import BaseModel

class VoteResult(BaseModel):
    success: bool
    new_count: int
    total_votes: int

# Call with typed return
result = await db.call(
    "cast_vote",
    params={"user_id": "alice", "table_id": "game:123"},
    return_type=VoteResult
)
# result is VoteResult instance, not dict
print(result.success, result.new_count)
```

**Live Select Stream (v0.5.0):**

```python
from surreal_sdk import LiveAction

# Async iterator pattern with WHERE clause and parameters
async with db.live_select(
    "players",
    where="table_id = $id",
    params={"id": "game_tables:xyz"},
    auto_resubscribe=True  # Auto-reconnect on WebSocket drop
) as stream:
    async for change in stream:
        match change.action:
            case LiveAction.CREATE:
                print(f"Player joined: {change.result['name']}")
            case LiveAction.UPDATE:
                if change.result.get("is_ready"):
                    print(f"Player ready: {change.record_id}")
            case LiveAction.DELETE:
                print(f"Player left: {change.record_id}")

# Callback-based multi-stream manager
from surreal_sdk import LiveSelectManager

manager = LiveSelectManager(db)
await manager.watch("players", on_player_change, where="table_id = $id", params={"id": table_id})
await manager.watch("game_tables", on_table_change, where="id = $id", params={"id": table_id})

# Later: cleanup
await manager.stop_all()
```

### 2. ORM (`surreal_orm`)

Django-style ORM built on top of the SDK.

**Model Definition:**

```python
from surreal_orm import BaseSurrealModel, SurrealConfigDict
from surreal_orm.types import TableType
from surreal_orm.fields import Encrypted

class User(BaseSurrealModel):
    model_config = SurrealConfigDict(
        table_type=TableType.USER,
        permissions={"select": "$auth.id = id"},
    )

    id: str | None = None
    email: str
    password: Encrypted  # Auto-hashed with argon2
    name: str
    age: int = 0
```

**QuerySet:**

```python
# Filter with Django-style lookups
users = await User.objects().filter(age__gte=18, name__startswith="A").exec()

# Supported lookups (all generate valid SurrealQL for v2.6+):
# exact, gt, gte, lt, lte, in, not_in, contains, not_contains,
# containsall, containsany, like, ilike, icontains, startswith,
# istartswith, endswith, iendswith, regex, iregex, match, isnull
```

**JWT Authentication:**

```python
from surreal_orm.auth import AuthenticatedUserMixin

class User(AuthenticatedUserMixin, BaseSurrealModel):
    # ...

# Signup (returns user + token)
user, token = await User.signup(email="alice@example.com", password="secret", name="Alice")

# Signin (returns user + token)
user, token = await User.signin(email="alice@example.com", password="secret")

# Validate token (lightweight)
record_id = await User.validate_token(token)
```

### 3. Migration System

Django-style migrations with CLI support.

```bash
# Generate migration from model changes
surreal-orm makemigrations --name initial

# Apply migrations
surreal-orm migrate

# Check status
surreal-orm status

# Rollback
surreal-orm rollback 0001_initial
```

---

## Dependencies

**Runtime:**

- `pydantic >= 2.11` - Model validation
- `httpx >= 0.28` - HTTP client
- `aiohttp >= 3.14.4` - WebSocket client (floor raised in 0.39.1 for three advisories)
- `cbor2 >= 6.1.2` - CBOR protocol (required, default for WebSocket)
- `click >= 8.1.8` - CLI (optional, with `[cli]`)

**No dependency on the official `surrealdb` package!**

**Dev:**

- pytest, pytest-asyncio, pytest-cov
- mypy, ruff
- docker (for integration tests)

---

## Test Structure

```text
tests/
├── conftest.py              # Container lifecycle management
├── test_unit.py             # ORM unit tests
├── test_manager.py          # ConnectionManager tests
├── test_e2e.py              # ORM integration tests
└── sdk/
    ├── test_connection.py   # HTTP/WS connection tests
    ├── test_transactions.py # Transaction tests
    ├── test_functions.py    # Typed functions tests
    └── test_streaming.py    # Live query/change feed tests
```

**Running tests:**

```bash
make test              # Unit tests only (no SurrealDB needed)
make test-sdk          # SDK tests only
make test-integration  # Integration tests (auto-starts container)
make test-all          # All tests
make ci-lint           # Run all linters (mypy, ruff)
```

---

## Release Checklist

A release is triggered by a **commit subject**, not by a tag: `tag-release.yml`
fires on a push to `main` or `v2` whose head commit starts with
`chore(release): bump version to X.Y.Z`. It then creates `vX.Y.Z` using
`PAT_TOKEN` — required, because a tag pushed with `GITHUB_TOKEN` does not
trigger other workflows — and that tag triggers `publish.yml`, which verifies
the tag is on `main` before publishing to PyPI.

**Consequence:** squash-merging a release PR with any other subject bumps the
version on `main` but fires nothing, and the tag then has to be pushed by hand.
Keep the PR title exactly `chore(release): bump version to X.Y.Z`.

### Files to update on every bump

| File | What |
| --- | --- |
| `pyproject.toml` | `version` |
| `src/surreal_sdk/pyproject.toml` | `version` |
| `src/surreal_orm/__init__.py` | `__version__` |
| `src/surreal_sdk/__init__.py` | `__version__` |
| `CHANGELOG.md` | new `[X.Y.Z]` entry |
| `README.md` | "What's New in X.Y.Z" section |
| `CLAUDE.md` | header line 3 date/version, `## Current Version`, new "What's New" section |
| `SECURITY.md` | **supported-versions table** — only when the `X.Y` line or the SurrealDB floor moves |

`SECURITY.md` is the one that silently rots: it changes on a minor bump, not on
every patch, so it gets skipped and then misstates which versions are supported.
It sat at `0.30.x` / SurrealDB `>= 3.0` well past 0.32.0 — which had already
dropped 3.1.x — telling readers an unsupported combination was supported.

### Order

1. Merge the feature/fix PRs first. Their `fix(...)` / `feat(...)` subjects do
   not match the gate, so nothing is released.
2. Then open a single release PR titled `chore(release): bump version to X.Y.Z`
   carrying the version strings and all the docs above.
3. Squash-merge it. The tag, the GitHub Release and the PyPI publish follow
   automatically.

Verify before opening the release PR: `make test` (unit), `make test-integration`,
`uv run python -m mypy src/` — run it as CI does, via `uv sync --group lint`, since
syncing extras makes `cli/commands.py` report spurious `unused-ignore` errors —
and `uv run ruff check src/ tests/`.

---

## Useful Commands

```bash
# Installation
uv sync

# Tests
make test              # Unit tests (no SurrealDB)
make test-sdk          # SDK tests only
make test-integration  # Integration tests (auto-manages container)
make test-all          # All tests

# Docker/SurrealDB
make db-up             # Start test SurrealDB (port 8001)
make db-dev            # Start dev SurrealDB (port 8000, persistent)
make db-shell          # Interactive SQL shell

# Lint
make ci-lint           # Run all linters
uv run ruff check src/
uv run mypy src/

# Build
uv build
```

---

## TODO / Roadmap

See full roadmap: [docs/roadmap.md](docs/roadmap.md)

### Completed (0.2.x)

- [x] Custom SDK (HTTP + WebSocket)
- [x] Connection pooling
- [x] Atomic transactions (SDK level)
- [x] Typed functions API
- [x] Migration system
- [x] JWT Authentication
- [x] CLI commands
- [x] Live Queries
- [x] Change Feeds

### Completed (0.3.0) - ORM Transactions & Aggregations

- [x] Model-level transactions (`user.save(tx=tx)`)
- [x] QuerySet aggregations (`count()`, `sum()`, `avg()`, `min()`, `max()`)
- [x] GROUP BY with `values()` and `annotate()`

### Completed (0.3.1) - Bulk Operations

- [x] `bulk_create()` with atomic option
- [x] `bulk_update()` for filtered querysets
- [x] `bulk_delete()` with transaction support

### Completed (0.4.0) - Relations & Graph

- [x] `ForeignKey`, `ManyToMany` fields
- [x] `Relation` for graph edges (SurrealDB's `->edge->`)
- [x] Graph traversal queries (`traverse()`, `graph_query()`)
- [x] `select_related()` and `prefetch_related()` for eager loading
- [x] Model methods: `relate()`, `remove_relation()`, `get_related()`

### Completed (0.5.0) - Real-time SDK Enhancements

- [x] `LiveSelectStream` - Async iterator for Live Queries
- [x] `LiveSelectManager` - Multi-stream callback management
- [x] Auto-resubscribe on WebSocket reconnect
- [x] `LiveChange` dataclass with `record_id`, `action`, `changed_fields`
- [x] Typed function calls with Pydantic/dataclass support

### Completed (0.6.0) - Query Power & Security

- [x] Q objects for OR/AND/NOT query composition
- [x] Parameterized filters (security: `$_fN` variable binding)
- [x] `SurrealFunc` for server-side function expressions in save/update
- [x] `remove_all_relations()` for bulk edge deletion
- [x] Django-style `-field` descending ordering
- [x] Bug fix: `isnull` lookup now generates correct `IS NULL`

### Completed (0.7.0) - Performance & Developer Experience

- [x] `merge(refresh=False)` — skip extra SELECT for fire-and-forget ops
- [x] `call_function()` — invoke custom stored functions from ORM
- [x] `extra_vars` on `save()` / `merge()` — bound params in SurrealFunc
- [x] `fetch()` + FETCH clause — resolve record links inline (N+1 fix)
- [x] `remove_all_relations()` list support — multiple relation types at once

### Completed (0.8.0) - Auth Fixes + Computed Fields

- [x] Ephemeral connections for auth methods (no singleton corruption)
- [x] Configurable `access_name` in `SurrealConfigDict`
- [x] `signup()` returns `tuple[Self, str]` (user + JWT token)
- [x] SDK `authenticate()` method on `BaseSurrealConnection`
- [x] `authenticate_token()` fixed — returns `tuple[Self, str] | None`
- [x] `validate_token()` — lightweight token validation returning record ID
- [x] `Computed[T] = Computed("expression")` — server-side computed fields
- [x] Auto-excluded from writes via `get_server_fields()`
- [x] Migration introspector generates VALUE clauses

### Completed (0.9.0) - ORM Real-time Integration

- [x] `QuerySet.live()` — Live model subscriptions via WebSocket
- [x] `LiveModelStream` — Async context manager + iterator with typed `ModelChangeEvent`
- [x] `QuerySet.changes()` — Change feed streaming via HTTP
- [x] `ChangeModelStream` — Async iterator for CDC/event streaming
- [x] `post_live_change` signal for external database change events
- [x] `SurrealDBConnectionManager.get_ws_client()` — Lazy WebSocket connection management

### Completed (0.10.0) - Schema Introspection & Multi-DB

- [x] `generate_models_from_db()` — Generate Python model code from existing DB
- [x] `schema_diff()` — Compare Python models against live database schema
- [x] `DatabaseIntrospector` — Parses `INFO FOR DB` / `INFO FOR TABLE` into `SchemaState`
- [x] `ModelCodeGenerator` — Converts `SchemaState` to Python model source code
- [x] `define_parser` module — Parses DEFINE TABLE, FIELD, INDEX, ACCESS statements
- [x] CLI: `surreal-orm inspectdb` and `surreal-orm schemadiff`
- [x] `ConnectionConfig` frozen dataclass for named connections
- [x] `add_connection()`, `using()`, `list_connections()`, `get_config()`, `remove_connection()`
- [x] `SurrealConfigDict(connection="name")` model-level routing
- [x] `get_connection_name()` with priority: context var > model config > "default"
- [x] All query paths route through named connection (model, queryset, live, auth, relations)

### Completed (0.11.0) - Advanced Queries & Caching

- [x] `Subquery` class for inline sub-SELECT in filters and annotations
- [x] `QueryCache` with TTL, FIFO eviction, and signal-based auto-invalidation
- [x] `Prefetch` objects for fine-grained `prefetch_related()` control
- [x] `QuerySet.cache(ttl=N)` opt-in caching method
- [x] `_execute_prefetch()` batch-fetching after main query

### Completed (0.12.0) - Vector Search & Full-Text Search

- [x] `VectorField[dim]` type annotation with dimension and optional vector type
- [x] `is_vector_field()`, `get_vector_info()` detection helpers
- [x] `similar_to(field, vector, limit, *, ef)` KNN search on QuerySet
- [x] `search(**field_queries)` full-text search on QuerySet
- [x] `SearchScore(ref)` and `SearchHighlight(open, close, ref)` annotation helpers
- [x] `hybrid_search()` combining vector + FTS via `search::rrf()`
- [x] `CreateIndex` expanded with HNSW + BM25 parameters
- [x] `DefineAnalyzer` / `RemoveAnalyzer` migration operations
- [x] `AnalyzerState` and expanded `IndexState` for schema diffing
- [x] `parse_define_index()` and `parse_define_analyzer()` parsers
- [x] `DatabaseIntrospector` parses analyzers, `ModelCodeGenerator` generates `VectorField`

### Completed (0.13.0) - Events, Geospatial & Materialized Views

- [x] `DefineEvent` / `RemoveEvent` migration operations for server-side triggers
- [x] `EventState` dataclass + schema diff for event add/change/remove
- [x] `parse_define_event()` parser for DEFINE EVENT statements
- [x] `GeoField["point"]`, `PointField`, `PolygonField`, `LineStringField`, `MultiPointField`
- [x] `GeoDistance` annotation helper + `nearby()` QuerySet method
- [x] `is_geo_field()`, `get_geo_info()` detection helpers
- [x] Materialized views: `view_query` config + read-only guard
- [x] `CreateTable` supports `view_query`, `relation_in`, `relation_out`, `enforced`
- [x] `TableType.RELATION` and `TableType.ANY` enum values
- [x] `parse_define_table()` extracts AS, RELATION IN/OUT/ENFORCED clauses
- [x] `DatabaseIntrospector` parses events, relations; `ModelCodeGenerator` generates GeoField

### Completed (0.31.0) - SurrealDB 3.0 Phase 2b

- [x] `RebuildIndex` migration operation (irreversible, supports `IF EXISTS`)
- [x] `DefineGraphQLConfig` / `RemoveGraphQLConfig` migration operations
- [x] `GraphQLConfigState` dataclass + `parse_define_config_graphql()` parser
- [x] `SchemaState.diff()` supports GraphQL config add/update/remove
- [x] `DatabaseIntrospector` parses GraphQL config from `INFO FOR DB`
- [x] `DefineBearerAccess` migration operation for `DEFINE ACCESS ... TYPE BEARER`
- [x] `AccessType` enum (`RECORD`, `BEARER`) in `types.py`
- [x] `AccessState` extended with `access_type` and `duration_grant`
- [x] `parse_define_access()` updated to handle both RECORD and BEARER types
- [x] `grant_bearer_key()` and `revoke_bearer_key()` on `AuthenticatedUserMixin`
- [x] `QuerySet.upsert()` with `ON DUPLICATE KEY UPDATE` + `SurrealFunc` support
- [x] `QuerySet.bulk_upsert()` with shared `on_conflict` and `atomic` mode

### Completed (0.30.0b1) - SurrealDB 3.0 Phase 2

- [x] Refresh token flow: `AuthResult` with `token` + `refresh_token`, `refresh_access_token()` classmethod
- [x] `WITH REFRESH` clause support (after `SIGNIN(...)`, before `DURATION`)
- [x] `DefineApi` / `RemoveApi` migration operations for SurrealDB 3.0 REST endpoints
- [x] `ReferencesField["table"]` with `ON DELETE` strategies (CASCADE, REJECT, UNSET, IGNORE)
- [x] SDK: `AuthResponse.from_rpc_result()` handles `"access"` key (SurrealDB 3.0 WITH REFRESH)
- [x] SDK: HTTP `signin()` handles nested `{"token": {"access": ..., "refresh": ...}}` response
- [x] `DefineApi.forwards()` PERMISSIONS before THEN ordering fix
- [x] Branch guard CI check blocks v2 → main PRs

### Completed (0.30.0-alpha) - SurrealDB 3.0 Phase 1

- [x] Docker Compose upgraded to SurrealDB v3.0.2
- [x] Auth token format: `{access, refresh}` dict with `AuthResponse` dataclass
- [x] KNN EF parameter required: `similar_to()` generates `<|K,EF|>` (default ef=100)
- [x] `SEARCH ANALYZER` → `FULLTEXT ANALYZER` (backward-compatible parsing)
- [x] `MTREE` vector index removed — only `HNSW` supported
- [x] Time function renames: `time::from::*` → `time::from_*`
- [x] `type::thing()` → `type::record()` in auth module
- [x] NS/DB auto-creation via `DEFINE ... IF NOT EXISTS`
- [x] Schema introspection handles `none | T` nullable format (SurrealDB 3.0)

### Completed (0.14.4) - Datetime Fix, Typed QuerySet & get_related

- [x] Datetime serialization fix: `_restore_datetime_fields()` in `model_base.py`
- [x] Datetime inline dict fix: `_extract_datetime_values()` in `utils.py`
- [x] Generic `QuerySet[T]` with TypeVar bound to `BaseSurrealModel`
- [x] Terminal methods typed: `exec() → list[T]`, `get() → T`, `first() → T`, `all() → list[T]`
- [x] `objects()` returns `QuerySet[Self]`
- [x] `get_related()` `@overload` stubs: `model_class: type[_M] → list[_M]`, `None → list[dict]`
- [x] mypy strict mode (`strict = true` in `pyproject.toml`) — 64 files, 0 errors
- [x] 24 new unit tests + 10 new integration tests

### Completed (0.14.2) - Production Fixes

- [x] CBOR None → NONE encoding (`_preprocess_for_cbor()` in `cbor.py`)
- [x] JSON None stripping (`_strip_none_values()` in `rpc.py`)
- [x] Token validation cache with TTL (`_token_cache` in `auth/mixins.py`)
- [x] `validate_token_local()` for local JWT decode
- [x] `configure_token_cache()` and `invalidate_token_cache()` classmethods
- [x] `validate_assignment=True` on `BaseSurrealModel`
- [x] `flexible_fields` in `SurrealConfigDict` + introspector support
- [x] 38 new unit tests for all fixes

### Completed (0.14.0) - Testing & Developer Experience

- [x] `QueryLogger` async context manager with `QueryLog` dataclass for query profiling
- [x] `_log_query()` + `_start_timer()` + `_elapsed_ms()` instrumentation helpers
- [x] All query paths instrumented (QuerySet, save, update, merge, delete, raw_query, atomic_*)
- [x] `SurrealFixture` base class + `@fixture` decorator for declarative test data
- [x] `ModelFactory` with `_FactoryMeta` metaclass for Factory Boy-style factories
- [x] Built-in `Faker` with 14 providers (no external dependencies)
- [x] `build()` / `build_batch()` for unit tests, `create()` / `create_batch()` for integration tests
- [x] `surreal_orm.testing` subpackage with public exports
- [x] 15 themed Jupyter notebooks in `examples/` (00_setup through 14_testing_debug)
- [x] Alpha → Beta transition (pyproject.toml classifier updated)

---

## Real-World Use Case: Multiplayer Game Backend

The SDK's real-time features are designed for use cases like multiplayer game backends with 2-4 players per table.

### Scenario

A card/board game where players:

- Join tables and mark themselves "ready"
- Cast votes during gameplay
- Disconnect/reconnect during the game
- Need real-time synchronization

### Implementation Pattern

```python
from surreal_sdk import SurrealDB, LiveAction
from pydantic import BaseModel

# === Models ===
class VoteResult(BaseModel):
    success: bool
    new_count: int
    total_votes: int

# === Real-time Event Handling ===
async def on_player_change(change):
    """Handle player status changes."""
    match change.action:
        case LiveAction.CREATE:
            await notify_table(f"Player joined: {change.result['name']}")
        case LiveAction.UPDATE:
            if change.result.get("is_ready"):
                await check_all_ready(change.result["table_id"])
        case LiveAction.DELETE:
            await handle_player_disconnect(change.record_id)

async def on_table_change(change):
    """Handle game table status changes."""
    if change.action == LiveAction.UPDATE:
        status = change.result.get("status")
        if status == "voting":
            await start_vote_timer()
        elif status == "completed":
            await show_results()

# === Main Game Loop ===
async def run_game(table_id: str):
    async with SurrealDB.ws("ws://localhost:8000", "game", "prod") as db:
        await db.signin("root", "root")

        # Subscribe to players at this table (auto-reconnect enabled)
        async with db.live_select(
            "players",
            where="table_id = $table_id",
            params={"table_id": table_id},
            auto_resubscribe=True,
            on_reconnect=lambda old, new: print(f"Reconnected: {old} -> {new}")
        ) as player_stream:

            # Also watch the table itself
            async with db.live_select(
                "game_tables",
                where="id = $id",
                params={"id": table_id},
                auto_resubscribe=True
            ) as table_stream:

                # Process events from both streams
                async for change in player_stream:
                    await on_player_change(change)

# === Typed Function Calls ===
async def cast_vote(db, user_id: str, table_id: str) -> VoteResult:
    """Cast a vote with typed return."""
    return await db.call(
        "cast_vote",  # SurrealDB user-defined function
        params={"user_id": user_id, "table_id": table_id},
        return_type=VoteResult
    )
```

### Key Features for Game Backends

| Feature                     | Benefit                                     |
| --------------------------- | ------------------------------------------- |
| `live_select()` with WHERE  | Subscribe only to relevant players/tables   |
| `auto_resubscribe=True`     | Seamless recovery from K8s pod restarts     |
| `on_reconnect` callback     | Track subscription ID changes for debugging |
| `LiveChange.action`         | Distinguish CREATE/UPDATE/DELETE events     |
| `LiveChange.record_id`      | Quick access to affected record ID          |
| `LiveChange.changed_fields` | (DIFF mode) Know exactly what changed       |
| Typed `call()`              | Get Pydantic models instead of raw dicts    |

### SurrealDB Function Example

Define in SurrealDB for typed function calls:

```sql
DEFINE FUNCTION fn::cast_vote($user_id: string, $table_id: string) {
    LET $player = SELECT * FROM players WHERE user_id = $user_id AND table_id = $table_id;
    IF $player.has_voted {
        RETURN { success: false, new_count: 0, total_votes: 0 };
    };
    UPDATE players SET has_voted = true WHERE id = $player.id;
    LET $count = (SELECT count() FROM players WHERE table_id = $table_id AND has_voted = true GROUP ALL).count;
    LET $total = (SELECT count() FROM players WHERE table_id = $table_id GROUP ALL).count;
    RETURN { success: true, new_count: $count, total_votes: $total };
};
```

---

## Known Issues

_All previously documented issues have been fixed in v0.3.1:_

- ~~`refresh()` in model_base.py doesn't reassign data to instance~~ (Fixed)
- ~~ORDER BY positioned after LIMIT/START in generated SQL~~ (Fixed in v0.3.1)
- ~~Typo "primirary_key" in error message~~ (Fixed in v0.3.1)

---

## Code Conventions

- **Language:** English (code, comments, docs)
- **Style:** ruff format + ruff lint
- **Types:** mypy strict
- **Async:** All I/O must be async
- **Tests:** pytest-asyncio for async tests

---

## Contact

**Author:** Yannick Croteau
**GitHub:** EulogySnowfall
