# SurrealDB-ORM - Development Context

> Context document for Claude AI - Last updated: November 2026 (0.21.62)

<!-- -->

> [!WARNING]
> **This is the deprecated `v2` LTS branch** (0.21.x, SurrealDB 2.x), superseded since 0.21.0 by
> [SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite), which targets
> SurrealDB 2.x on the official SurrealDB Python SDK v2. The `v2` line is **no longer maintained**:
> it ended with 0.21.62 when SurrealDB-ORM 0.39.0 shipped. No more security or bug fixes, and
> 0.21.x is unsupported. SurrealDB 2.x users should move to SurrealDB-ORM-lite. SurrealDB 3.x
> lives on the `v3` branch (0.39.x) and `main` targets SurrealDB 4.x from 0.40.0. Do not work here.

## Project Vision

**Initial goal:** Django-style ORM for SurrealDB using the official Python SDK.

**Current direction:** Complete SDK + ORM solution that connects directly via WebSocket or HTTP to SurrealDB, with zero dependency on the official `surrealdb` package.

---

## Current Version: 0.21.62 (Beta — V2 LTS, deprecated) — SurrealDB 2.6.x – 2.7.x

| Branch | SurrealDB tested | Supported range | ORM line | Status                                       |
| ------ | ---------------- | --------------- | -------- | -------------------------------------------- |
| `v2`   | **2.7.0**        | 2.6.x – 2.7.x   | 0.21.x   | Unmaintained (ended with 0.21.62)            |
| `v3`   | 3.3.x            | 3.2.x – 3.3.x   | 0.39.x   | Bug and security fixes                       |
| `main` | 4.x              | 4.0+            | 0.40.x   | Active development                           |

### What's New in 0.21.62

One fix PR, #637 via #642 (`surreal_orm/migrations/model_generator.py`, backport of #639), plus #640 via #641
(tests and a comment in `surreal_orm/connection_manager.py`), the 0.21.61 review follow-up. Pin unchanged (2.7.0).

- **Server text in generated source goes through two private helpers.** `_py_str()` writes one Python string literal
  with `repr()` (`Computed(...)`, changefeed, unknown table type, HNSW vector type), so `ast.literal_eval()` gives
  back the server text exactly; `_py_comment()` keeps event names and `WHEN` clauses on one comment line (control
  characters and U+2028 / U+2029 as Python escapes). The other config values except `table_name` (`permissions`,
  `view_query`, `relation_in` / `relation_out`) and `DEFAULT` already used `repr()`; table and field names are
  written as before.
  `main`'s `on_delete` sites have no counterpart here (no `REFERENCE` on 2.x).
- **`_GEOMETRY_TYPE_RE.fullmatch()`** replaces the greedy `geometry<(.+)>` match: only 2.x geometry kinds, alone or
  as a `|` union, plus the trailing `| null` that `parse_define_field()` leaves in a nullable column's type; anything
  else maps to `Any`.
- **The shielded close in `_build_ws_client()` is covered now** (`TestI634CancelledWsBuild`, 7 tests): a second
  cancellation during the close and the error-level report of a close that then raises. This closes the second
  0.21.61 open item.
- **Open:** the lock-free unregistering paths (`close_connection()`, `remove_connection()`, `reconnect()`,
  `add_connection()`) from 0.21.60.

### What's New in 0.21.61

One fix PR, #634 via #636 (`surreal_orm/connection_manager.py`), the 0.21.60 review follow-up. Pin unchanged
(2.7.0).

- **`_build_ws_client()` has an `except asyncio.CancelledError` branch** that closes the half-built client under
  `asyncio.shield()`, logs a failing `close()` at debug level and re-raises, like `_build_client()` (HTTP).
  `CancelledError` is a `BaseException`, so the `SurrealDBError` / `Exception` handlers never saw it. Registration is
  the last step of the build, so a registered client is never closed by this path. This closes the first 0.21.60
  open item.
- **Open:** the lock-free unregistering paths (`close_connection()`, `remove_connection()`, `reconnect()`,
  `add_connection()`) from 0.21.60; and no test cancels the builder a second time during the shielded close
  (review suggestion on #636): if that orphaned close raises, the error goes to asyncio's exception handler at error
  level (on Python 3.12 and 3.13: "Task exception was never retrieved") rather than the debug log.

### What's New in 0.21.60

Two backports: #622 via #630 (`surreal_sdk/connection/pool.py`, of #621) and #626 via #631
(`surreal_orm/connection_manager.py`, of #625). Pin unchanged (2.7.0).

- **`acquire()` remembers the connection it built in this call (`created`).** If `connect()` or the pool sign-in
  raises or is cancelled before it reaches `_in_use`, it goes through `_discard()` + `_close_quietly()` (shielded,
  `Exception` swallowed) and the original error or `CancelledError` is re-raised; the semaphore release sits in a
  `finally`. On `v2`, `WebSocketConnection.connect()` cleans up on an `Exception` but not on a cancellation, so a
  cancelled `use()` during `connect()` is released only by this close.
- **`get_ws_client()` re-checks the registry under `_get_ws_connection_lock()`** (lazily created, class-level,
  separate from the HTTP lock) and `_build_ws_client()` closes a stale client, builds, connects, signs in and
  registers inside it. Same as `main`'s #625 minus the 3.x-only namespace/database `DEFINE` step. Test fixtures that
  reset `_connection_lock` reset `_ws_connection_lock` too.
- **Open (review suggestion on #631, same as `main` 0.38.7):** `_build_ws_client()` does not close its half-built
  client on `CancelledError` (`_build_client()` does); `close_connection()`, `remove_connection()`, `reconnect()` and
  `add_connection()` do not take the WebSocket lock, so a build in progress can register after them.

### What's New in 0.21.59

Two PRs: #619 via #624 (`surreal_orm/live.py`), the 0.21.58 review follow-up, and #616 via #620
(`surreal_sdk/connection/pool.py`, docstring only). Pin unchanged (2.7.0).

- **`_replacement_feed()` wraps its `get_client()` in `try` / `except Exception`**, like the first build in
  `_stream_events()`: on a stopped stream it returns `None` and the generator ends (no new poll, no new feed,
  `_connection` unchanged); on a running one the error is re-raised. `CancelledError` and other non-`Exception`
  `BaseException`s are never caught. This closes the 0.21.58 open item, and the parity comment in `_stream_events()`
  is accurate now.
- **`ConnectionPool` `**kwargs` docstring** names both errors raised at the first `acquire()`: `TypeError` for a
  keyword the connection class does not take, `ValueError` for an invalid value of one it does (unknown `protocol`).

### What's New in 0.21.58

One fix PR, #610 via #617 (`surreal_orm/live.py`): the 0.21.56 review follow-up. Pin unchanged (2.7.0).

- **`_stream_events()` wraps the first `_ensure_feed()` in `try` / `except Exception`.** On a stopped stream the
  exception ends the generator (no change-feed query); on a running one it is re-raised. `CancelledError` and other
  non-`Exception` `BaseException`s are never caught. This closes the 0.21.56 open item.
- **Open (review suggestion on #617):** `_replacement_feed()` does not guard its own `get_client()`: a stream stopped
  while a resume's build is pending still raises if that build fails. The comment in `_stream_events()` claims parity
  with `_replacement_feed()`, which holds only when `get_client()` returns.

### What's New in 0.21.57

One fix PR, #604 via #613 (`surreal_sdk/connection/pool.py`), backport of #566 / #603. Pin unchanged (2.7.0).

- **The HTTP branch of `_create_connection()` passes `**self.kwargs`**, like the WebSocket branch. `HTTPConnection` on
  `v2` takes only `timeout` and `protocol` besides the positional arguments, so anything else raises `TypeError` at
  construction; `acquire()` builds inside the `try` that releases the semaphore and before `_in_use.add()`, so no slot
  is lost. The pool's `timeout` is a named parameter and can never also sit in `self.kwargs`.
- **Behaviour change:** unknown keywords on an HTTP pool raise at the first `acquire()`; an invalid `protocol` value
  raises `ValueError` there (review suggestion on #613).

### What's New in 0.21.56

One fix PR, #601 via #608 (`surreal_orm/live.py`): the 0.21.55 review follow-ups. Pin unchanged (2.7.0).

- **`_stream_events()` reads `_stopped` again after `_ensure_feed()`.** 0.21.55 read it only before. A `stop()` that
  landed while the first `get_client()` was pending found `self._feed` still `None`, so `_ensure_feed()` built a feed
  and `feed.stream()` polled once. No `await` sits between the second check and the poll.
- The #577 parser test for `references<a | comment>` now says it mirrors the #568 case and passed before that fix; the
  parametrised cases are the regression guard.
- **Open (review suggestion on #608):** a first `get_client()` that raises after `stop()` still propagates its error;
  only a successful build ends quietly.

### What's New in 0.21.55

One fix PR, #577 via #599 (`surreal_orm/live.py`, `surreal_orm/migrations/define_parser.py`): the two 0.21.54 review
follow-ups. Pin unchanged (2.7.0).

- **`_stream_events()` checks `_stopped` before `_ensure_feed()`.** `stop()` only set the flag, and the generator read it
  after a failed poll, never before the first one; a stream stopped before iteration resolved a client and polled.
  Behaviour change: `stop()` is final in every state.
- **`references` is in `_GENERIC_TYPES`.** The `<` after it was read as an operator, so `references<a | comment | b>`
  was cut at the clause keyword inside the brackets. Adding the name also lets a cast start with it,
  which is harmless.
- The #569 integration test closes its suspended `_stream_events()` generator in its `finally`, so a failure there is
  reported against that test, not at garbage collection during a later one.

### What's New in 0.21.54

Two backports from `main`: #569 via #573 (`surreal_orm/live.py`, backport of #567) and #568 via #574
(`surreal_orm/migrations/define_parser.py`, backport of #564). Pin unchanged (2.7.0). Also the #572 wording fix in the
0.21.51 notes.

- **A `changes()` stream re-resolves its client.** `ChangeModelStream` used to keep the client from `_ensure_feed()`
  for its whole life, so the first poll after `reconnect()` / `close_connection()` failed with `Not connected`. A stream
  without `connection=` records the connection name it resolved; when a poll fails on a client that is no longer
  connected it calls `get_client()` for that name (not `get_connection_name()`, which reads the iterating task's
  `using()` context) and resumes from the feed's cursor, which on 2.x only sits between entries. `stop()` is checked
  before and after the `get_client()` await. An explicit `connection=`, a rejected statement, or a failure on a client
  still connected raise `ChangeFeedError` as before, so no retry loop.
- **One scanner, `_top_level()`,** behind `_consume_until_keyword()` (and so the clause splitter) and
  `_split_permission_groups()`: single, double and backtick quotes with backslash escapes, regex literals with the 2.x
  rule (only `\/` escapes), `()[]{}` depth, and `<...>` as brackets only after a parameterised type name
  (`_GENERIC_TYPES`) or as a `<type>` cast where an operand is expected. `_split_field_permissions()` keeps its own scan.
- **Open (review suggestions):** `stop()` before the first iteration still polls (#573, also on `main`);
  `references` is missing from `_GENERIC_TYPES`, so `references<a | comment>` is cut at `comment` (#574). Both fixed in
  0.21.55 (#577).

### What's New in 0.21.53

One fix, `v2` only: #558 via #565 (`surreal_orm/migrations/define_parser.py`), the 0.21.51 review follow-up. Pin
unchanged (2.7.0).

- **A word operator expects an operand.** `_operand_expected_at()`, consulted only by `_split_field_permissions()`'s
  fallback for an unclosed pattern before a `PERMISSIONS` candidate, also accepts a whole-word operator (`CONTAINS`
  family, `INSIDE` family, `OUTSIDE`, `INTERSECTS`, `IN`, `NOT IN`, `IS`, `IS NOT`, `AND`, `OR`) or `THEN`/`ELSE`/
  `RETURN`, preceded by whitespace and followed by whitespace before the `/` (`_WORD_OPERATOR_END`). The first scan and
  `_scan_field_body()` are unchanged, so server-reported DDL, emitted DDL and introspection are not affected.
- **Whole words only:** `$value.in /2` and `x_in /2` stay divisions. SurrealDB 2.7.0 accepts a pattern after each word.
- **Open:** a pattern opening with a space (strict `xfail`) and a bare field named like an operator before an unspaced
  `/` (`in /2`, read as the operator). Hand-written statements only.

### What's New in 0.21.52

One fix, `v2` only: #550 via #561 (`surreal_sdk/connection/websocket.py`), the 0.21.49 review follow-up. Pin unchanged
(2.7.0). Also docs-only #559 (#540) and #557 (#547), and a test-only fix (#560, #551).

- **`connect()` drops a finished reconnect task first.** `_wait_for_session()` keys "reconnect gave up after N
  attempts" on `_reconnect_task is not None`, and only `_cleanup()` cleared it, which `connect()` ran on
  `aiohttp.ClientError` only. A running reconnect task is kept: `_reconnect()` itself calls `connect()`.
- **`connect()` runs `_cleanup()` on any exception** (a `ClientError` still becomes `ConnectionError`, anything else is
  re-raised unchanged), so a `use()` failing inside `connect()` no longer leaves `_connected` true. `_cleanup()` skips
  cancelling and awaiting the reconnect task when that task is the caller (`asyncio.current_task()`).
- **`_surreal_func_from_server()` is a stable import despite its name** (#559): generated migration and `inspectdb`
  files import it from `surreal_orm.surreal_function`, so its path, name and signature must not change.
- **`TestBusyFeed`'s writer** retries "This transaction can be retried" replies (2.7.0 returns them now and then for
  concurrent writes to different `CHANGEFEED` tables) and is stopped between requests, never cancelled mid-request:
  cancelling an in-flight httpx request under load hung the suite (#560).

### What's New in 0.21.51

One fix, `v2` only: #517 via #554 (`surreal_orm/migrations/define_parser.py`), the 0.21.42 review follow-up. Pin
unchanged (2.7.0). Also the #555 documentation correction.

- **A slash can open a pattern or divide.** `_scan_field_body()` also returns the index of a `/` that opens a pattern
  which never closes, but only when no earlier `/` was seen (as a division, a stray closer or part of a consumed
  pattern). `_split_field_permissions()` skips a `PERMISSIONS` start that falls inside such a pattern when its opener is
  followed by a non-space character and sits where an operand is expected (after an operator or an opening bracket, at
  the start of the body, or after `ASSERT`/`VALUE`/`DEFAULT`); with an operand on its left (`$value/2`) the candidate is
  tried as before.
- **Open:** a pattern starting with a space (`/ x PERMISSIONS FULL / y/`, strict `xfail`) and a pattern after a word
  operator (`CONTAINS`, `IN`, `INSIDE`; review suggestion on #554) were still split in this release (fixed in 0.21.53,
  #558).
  Hand-written statements only.

### What's New in 0.21.50

One fix, `v2` only: #534 via #552 (`surreal_orm/auth/mixins.py`), the 0.21.44 review follow-ups. Pin unchanged
(2.7.0). Also the #537 and #550 documentation corrections.

- **Keep the server's text.** `_read_session_record()` raises a private `_SessionRecordError` (a `SurrealDbError`)
  carrying the statement's error when `RETURN $auth` is `ERR`, and returns `None` only for an empty `$auth`.
  `signin()` / `signup()` re-raise it as "… succeeded but the session record could not be read: <server text>";
  `change_password()` lets it through instead of turning it into "Invalid current password".
- **Fixture cleanup goes in a nested `finally`** (#349 fixture), and the #308 busy-writer helper calls
  `task.result()` before asserting the writer still runs, so a writer failure shows its own exception.

### What's New in 0.21.49

One fix, `v2` only: #528 via #548 (`surreal_sdk/connection/websocket.py`), the 0.21.43 review follow-up. Pin unchanged
(2.7.0). Also test follow-up #500 (#546) and the #251 wording in README, `CLAUDE.md` and `CHANGELOG`.

- **A failure message should name its cause.** `_wait_for_session()` raised `Not connected. Call connect() first.`
  for every way the wait could end. It now says "closed while waiting for the session to be restored" after
  `close()`, and "reconnect gave up after N attempts" when the reconnect task ended without a session; before
  `connect()` and after `close()` the old text stays. Type and control flow unchanged.
- **Open (review suggestion on #548):** a gave-up reconnect leaves its finished task in `_reconnect_task` until
  `_cleanup()`; a later `connect()` failing with a non-`aiohttp.ClientError` (`asyncio.TimeoutError`, `OSError`) skips
  `_cleanup()`, so requests then report "reconnect gave up" for a failed `connect()`, tracked in #550 (fixed in 0.21.52).

### What's New in 0.21.48

The end-of-maintenance notice, #473 via #507 (`README.md`, `SECURITY.md`, `CLAUDE.md`, the import-time warning in
`surreal_orm/__init__.py`). No functional change; pin unchanged (2.7.0).

- **The `v2` line is no longer maintained once SurrealDB-ORM 0.39.0 is released.** The old rule ("retired when
  SurrealDB-ORM-lite reaches v0.40.0") named another project's version and did not say when fixes stop. Every notice
  now says 0.39.0 and points SurrealDB 2.x users to SurrealDB-ORM-lite.
- **Only the `DeprecationWarning` text changes** (category, `stacklevel` and timing unchanged). The test imports the
  package in a fresh interpreter, so reloading the module does not re-create its classes under the other tests.

### What's New in 0.21.47

One fix, `v2` only: #494 via #538 (`surreal_orm/query_set.py`). Pin unchanged (2.7.0).

- **A validation alias is not always a string.** `QuerySet._model_names()` decides which result keys are model
  fields (kept) and which are annotations (stripped and set as attributes). It read only `str` validation aliases, so
  a field reading `AliasChoices(...)` or `AliasPath(...)` lost a matching KNN/search key to an extra attribute. It now
  collects every `str` choice of an `AliasChoices` and the `str` first element of an `AliasPath`, nested included.
- **The #453 "fails at once" unit bounds are 5 s** (were 1 s), the integration test's bound.
- **Open:** `main`'s `query_set.py` has the same `_model_names()`; a forward-port is the maintainer's call.

### What's New in 0.21.46

One fix, `v2` only: #412 via #530 (`surreal_orm/surreal_function.py`, `migrations/define_parser.py`,
`migrations/generator.py`, `migrations/model_generator.py`, `utils.py`). Pin unchanged (2.7.0). Also docs follow-up
#520 (#275) and the CHANGELOG corrections #480 / #483.

- **A `repr()` that is written into a file must survive the import.** `_default_expression()` built a refused block
  `DEFAULT` through `SurrealFunc.__new__`, but its `repr()` was still `SurrealFunc('...')`, so the generated migration
  re-ran the constructor's check on import. The private `_surreal_func_from_server()` marks the value and is its own
  `repr()`; both generators pick the import through `_is_from_server()`. Both forms compare and hash on the
  expression, so the schema diff still converges.
- **`escape_single_quotes()`** is deprecated in its docstring only; it has no caller under `src/` since #395.

### What's New in 0.21.45

One fix, `v2` only: #438 via #533 (`surreal_sdk/transaction.py`). Pin unchanged (2.7.0). Also test follow-up #532
(#404).

- **Walking the records twice needs a list.** `HTTPTransaction.insert()` checks every record's keys before queuing
  anything (#382), so it loops over `data` twice; a generator was empty for the second loop and the transaction
  queued nothing, silently. The records are materialised once (`[data]` for a dict, `list(data)` otherwise).
- **Auth routing is now tested below the helper.** The #372 tests patched `_create_auth_client()` itself; #532 patches
  `surreal_sdk.HTTPConnection` and checks the client is built from the model's `connection=` / `using()` config.
- **Open (review suggestion on #533):** `main`'s `HTTPTransaction.insert()` still loops over `data` twice,
  tracked in #535.

### What's New in 0.21.44

Two fixes, `v2` only: #392 via #529 (`surreal_orm/auth/mixins.py`, `surreal_orm/query_set.py`). Pin unchanged
(2.7.0). Also test follow-ups #525 (#340) and #527 (#348).

- **A per-statement `ERR` is not a value.** `_read_session_record()` returns `None` when `RETURN $auth` comes back as
  `ERR` (its result is then the server's error text), so `signin()` / `signup()` raise `SurrealDbError` and
  `change_password()` stops before its `UPDATE`. Same trap as the 0.32.6-era migration executor on `main`.
- **`.variables()` and the ORM's own bindings share one dict**, and the ORM writes after the declared ones, so a
  declared `_f0` was overwritten. `_RESERVED_VARIABLE_RE` (`fullmatch`) rejects every name the ORM binds on `v2`;
  a new bound name must be added there.
- **Open (review suggestions on #529):** the callers' message still says `($auth is empty)` for the `ERR` case and
  drops the server text; `change_password()` turns it into "Invalid current password"; the #349 fixture skips its
  database cleanup if `close()` raises (all fixed in 0.21.50, #534).

### What's New in 0.21.43

One fix, `v2` only: #518 via #524 (`surreal_sdk/connection/websocket.py`), backport of #510/#513. Pin unchanged
(2.7.0). Also docs/test/CI follow-ups #515, #516, #521, #523.

- **"Socket open" is not "session usable".** A private readiness event is cleared at the start of each reconnect
  attempt and when the read loop sees the socket end, and set only after `use()` succeeds on a socket whose reader is
  still running. Public requests wait for it (at most the request timeout, no longer than the reconnect task lives) or
  fail with `ConnectionError`; the restore requests (`authenticate`, `use`) take an internal path that does not wait.
- **A failed restore step drops only its own socket.** Before, it called `_cleanup()` from inside the reconnect task,
  which cancelled that task. The reconnect task never waits on itself while re-creating live queries.
- **Open (review suggestion on #524):** a request woken by `close()` during a reconnect gets
  `Not connected. Call connect() first.`, which reads as a usage error (fixed in 0.21.49, #528).

### What's New in 0.21.42

Two fixes, `v2` only: #492 via #511 (`surreal_sdk/protocol/cbor.py`) and #509 via #512
(`migrations/define_parser.py`, plus a `cache.py` docstring). Pin unchanged (2.7.0).

- **`Duration.__post_init__` stores any non-string `value` as a new `list`**, so the dataclass `__eq__` no longer
  depends on the container type (a decoded server value holds a list). Encoding and `str()` are unchanged.
- **A pattern's closing `/` needs its start.** `_scan_field_body()` reads a `/` as a division only in the form the
  server writes one (` / ` with an operand after it); any other `/` closes a pattern matched against an earlier
  ` / `, or the text is unbalanced. A `PERMISSIONS` candidate inside a regex literal is then skipped by the fallback.
- **Open (review suggestion on #512):** a candidate inside a pattern that itself contains a spaced slash
  (`/x PERMISSIONS FULL / y/`) still passes the fallback; hand-written statements only, same as 0.21.41.

### What's New in 0.21.41

Two fixes, `v2` only: #503 via #505 (`query_set.py`) and #287 via #506 (`migrations/define_parser.py`). Pin
unchanged (2.7.0).

- **Plain `bulk_update()` / `bulk_delete()` call `_raise_on_statement_error()`** right after the query, before
  invalidating the cache, like the `atomic_*` helpers: a rejected statement raises `QueryError` (or
  `TransactionConflictError`) instead of returning `0`. The `is_ok` guard from #499 is gone, the call raises first.
- **The `PERMISSIONS` fallback checks its candidates.** When `_split_field_permissions()` finds no top-level clause,
  candidate starts are tried from the last backwards and one is kept only when its remainder ends balanced; the
  quote/regex/bracket tracking lives in `_scan_field_body()`, shared by both passes.

### What's New in 0.21.40

One fix: #415 via #502 (`auth/mixins.py`, `docs/auth.md`), backport of `main`'s #393 (#408). Pin unchanged (2.7.0).

- **Token claims are compared after the server accepts the token.** `_is_own_token()` checks `AC` against
  `get_access_name()` and `NS` / `DB` against the model's connection, in `validate_token()` and
  `authenticate_token()`, after the table check; unreadable or missing claims return `None`.
- **Cache key is `(connection, table, access name, token)`**; `invalidate_token_cache()` reads the token as
  `key[-1]`. A rejected token is never cached. `validate_token_local()` still does no claim check.

### What's New in 0.21.39

One fix: #463 via #499 (`cache.py`, `model_base.py`, `query_set.py`), backport of `main`'s #460. Pin unchanged (2.7.0).

- **Every ORM write invalidates.** The `atomic_*` helpers call `QueryCache.invalidate(cls)` after
  `_raise_on_statement_error()`; `bulk_update()` / `bulk_delete()` / `delete_table()` go through the private
  `QuerySet._invalidate_cache()` once the write is accepted (after the commit for `atomic=True`, only on `is_ok` on
  the plain paths, where a rejected statement rides back inside a successful RPC).
- **`set()` and `QuerySet.cache()` call `_connect_signals()`** (idempotent through `_signals_connected`); before,
  only `configure()` connected the handlers, so a process that skipped it had no invalidation at all.
- **Open (review suggestion on #499):** the plain bulk paths still return `0` on a rejected statement without raising (fixed in 0.21.41, #505).

### What's New in 0.21.38

One fix: #486 via #497 (`search.py`, `aggregations.py`, `geo.py`, `surreal_sdk/exceptions.py`,
`streaming/change_feed.py`), backport of `main`'s #482. Pin unchanged (2.7.0).

- **Annotation arguments are properties.** Their setters run the constructor's checks (`require_int`,
  `validate_field_path`, `_plain_coordinate`); the four aggregations share a private `_FieldAggregation` base.
- **`is_conflict_error()` is anchored at the end of the message** (case-insensitive, trailing period and whitespace
  tolerated); 2.7.0 ends every retryable message with the sentence and the SDK/ORM wrappers put the server text last.
- **The change-feed reader uses `transaction._is_cancellation()`** instead of its own "not executed" / "Cannot COMMIT"
  list, which dropped a 2.7 commit-time conflict as part of the cascade.

### What's New in 0.21.37

One fix: #466 via #495 (`streaming/live_select.py`, `live.py`, `query_set.py` docstring), backport of `main`'s #461.
Pin unchanged (2.7.0).

- **DIFF notifications carry patches, not the record.** `LiveChange.from_dict()` falls back to the notification's
  `record` field when the result has no `id` (2.7.0 sends it); `LiveModelStream._to_event()` builds an id-only
  instance for every DIFF event (same path as an empty `DELETE`) instead of validating `{}`. `diff=False` unchanged.

### What's New in 0.21.36

Two fixes: #470 via #489 (`model_base.py`, `query_set.py`, backport of `main`'s #469) and #453 via #490
(`connection/websocket.py`, port of `main`'s #451 fix). Pin unchanged (2.7.0).

- **Attached query values live in a module registry keyed by the instance** (`weakref.finalize` cleanup), never in
  model data: `_attach_value()` records only non-field `str` names, `save()` / `update()` exclude them plus the
  reserved `_sorm_attached` key. `__copy__` / `__deepcopy__` give a copy its own set, `__getstate__` /
  `__setstate__` carry it through pickling. `v2` has no `QuerySet.upsert()` / `bulk_upsert()`. Open: a field whose
  `validation_alias` is `AliasChoices` / `AliasPath` is not protected from a same-named annotation (same on `main`).
- **`max_message_size=0` goes to aiohttp as `max_msg_size`** in `connect()` and `_reconnect()`; checked locally
  (no SDK `require_int` on `v2`). When the read loop ends other than by `close()`, pending futures fail with
  `_ConnectionLost` (an SDK `ConnectionError`, "WebSocket connection lost: <reason>") before `_reconnect()` is
  scheduled; `close()` keeps its `Connection closed` path.

### What's New in 0.21.35

Two SDK fixes: #452 via #484 (`protocol/cbor.py`, `v2` port of `main`'s #452 fix) and #446 via #485
(`exceptions.py`, `transaction.py`, port of `main`'s #443). Pin unchanged (2.7.0).

- **SurrealDB reads two duration tags**: 13 carries a string, 14 the compact `[seconds, nanoseconds]` array (the only
  form the server sends). `v2` sent every `Duration` under 14, which 2.x cannot parse for a string. A string goes
  out as 13 and a list/tuple as 14; both decode to `Duration` (cbor2 5.x `tag_hook(decoder, tag)`, list value).
  `TAG_STRING_DURATION` is 13 now, `TAG_CUSTOM_DURATION = 14` is new. `__str__` renders the list form as
  `<s>s<ns>ns` (`0ns` for zero). `Duration` is a plain dataclass: a tuple and a list value compare unequal.
- **`is_conflict_error()` matches only "this transaction can be retried"** (case-insensitive). 2.7.0 ends every
  retryable error with that sentence, plain statement or `BEGIN`/`COMMIT`; an `ASSERT` failure echoes the value and
  field name, so the old "conflict" / "failed transaction" / "document changed" substrings misfired.
- **`HTTPTransaction.commit()`**: on 2.7 a commit-time conflict appears on every statement after the cancellation
  sentence; `_is_cancellation()` no longer files a message carrying the retryable wording under the cascade, so it
  becomes the cause (`TransactionConflictError`). The "Cannot COMMIT" marker is narrowed to the aborted form, as on
  `main`.

### What's New in 0.21.34

One SDK fix, #445 via #477: the `v2` port of `main`'s #391 (#418, 0.36.1). Pin unchanged (2.7.0).

- **`ConnectionPool` resets a connection's auth on release.** It keeps, per connection, the token minted for its
  credentials with the `set_credentials()` generation it was minted for, and reuses it only while that generation is
  current. HTTP restores it locally (`_install_auth()`, with the signin arguments the 401 re-mint replays); WebSocket
  sends `invalidate` then `authenticate` (`signin` if refused): on 2.x a record session's `$auth`/`$session` survive a
  later `authenticate`/`signin` on the socket, only `invalidate` clears them. No credentials: HTTP drops the token,
  WebSocket sends `invalidate`. A failed or cancelled reset closes the connection.
- **Every auth write of the pool calls `conn._auth_changed()`**, so the #390 counters (0.21.32) move and a re-mint of
  the previous holder that finishes after the release is discarded; its request raises the 401.
- **Release bookkeeping is synchronous** and the semaphore permit is released in its own `finally`: a cancelled
  release used to lose a slot.

### What's New in 0.21.33

One ORM fix, #444 via #478: the `v2` port of `main`'s #422. Pin unchanged (2.7.0). Closes point 1 of #438.

- **`annotate()` runs `validate_identifier()` on every alias** before assigning `_annotations`, and
  `to_surql(alias)` on `Count`/`Sum`/`Avg`/`Min`/`Max`/`SearchScore`/`SearchHighlight`/`GeoDistance` checks it too,
  so both the GROUP BY path and the search/geo SELECT path only see checked aliases.
- **Fields go through `validate_field_path()`** (`fullmatch`, `\Z`): `Sum`/`Avg`/`Min`/`Max` and `GeoDistance`.
  The aggregations used `validate_identifier()` before, so a dotted path is now accepted.
- **`GeoDistance` point**: length-2 tuple/list of `int`/`float` (not `bool`), converted to plain numbers, finite
  (an `int` too large for a float is refused), stored as a tuple, rendered from those numbers.
- **`require_int` moved to `surreal_orm.utils`** (was `query_set._require_int`) and checks `SearchScore` /
  `SearchHighlight` `ref` (minimum 0) at construction.

### What's New in 0.21.32

One SDK fix, #405 via #475: the `v2` port of `main`'s 0.35.5 fix (#390, #398). Pin unchanged (2.7.0).

- **The 401 re-mint installed its result unconditionally.** On an `HTTPConnection` shared between tasks, an
  `authenticate()`/`signup()`/`invalidate()`/`close()`/`signin()` completed during the backoff or the `/signin`
  round trip was overwritten by the earlier `signin()` token and arguments.
- **Two private counters on `BaseSurrealConnection`.** An auth *generation* (every token install/drop, `close()`)
  gates installing the re-minted token; an *identity* counter (every auth change except the re-mint itself)
  decides the retry: same identity → retry with the current token, no new `/signin`; changed identity → raise the
  original 401 as `QueryError`, never resend under the new state.
- **`signin()` fetches (`_fetch_signin()`) and installs in two steps** so the re-mint can discard its result. Same
  code as `main`'s #398.
- **Tests order the steps with gated fake responses** (`TestReauthDoesNotOverrideConcurrentAuthChange`, 8 tests;
  6 fail on 0.21.31).

### What's New in 0.21.31

One SDK fix, #258 via #442: the four follow-ups of the 0.21.14 reviews. Pin unchanged (2.7.0). `main`: same DIFF
placement and WebSocket wrapping, tracked in #441.

- **One `LIVE SELECT` builder.** `live_select_query()` in `protocol/rpc.py` writes `LIVE SELECT DIFF FROM <table>
  [WHERE ...]`; `LiveSelectStream.start`, `WebSocketConnection.live` / `_resubscribe_one`, `LiveQuery.subscribe`
  and `RPCRequest.live` all use it. 2.7.0 rejects `DIFF` after the table/`WHERE`, with or without a `WHERE`.
- **`_record_literal()` refuses `int` ids outside i64** (`TypeError`): 2.7.0 reads `t:9223372036854775808` as a
  string id. Both edges still render.
- **cbor2 encodes `datetime` natively**, so the `default` hook's tzinfo branch was dead and a naive value raised
  inside cbor2. `encode()` passes `timezone=UTC`; `_preprocess_for_cbor()` and `live()` warn with the same
  `RuntimeWarning`; the dead branch is gone.
- **`WebSocketConnection._send_rpc()` encodes before registering the future and outside the `try`**, so an encoder
  `ValueError`/`TypeError` reaches the caller as itself, nothing is sent, no pending entry is left. A send failure
  is still `ConnectionError`.

### What's New in 0.21.30

One fix, the `v2` port of #260 (#266, #435). Pin unchanged (2.7.0).

- **Build, swap, then retire.** `reconnect()` connects and signs in the new client first, swaps it under the
  connection lock, and closes the previous one once no RPC request or `HTTPTransaction` uses it (30 s,
  `_reconnect_drain_timeout`). `HTTPConnection` counts in-flight RPC requests; a transaction holds its connection
  from begin to commit/rollback. Transactions of the draining task are not waited for (matched on
  `asyncio.current_task()`, so a child task stalls 30 s).
- **Cancellation never closes under users.** Before the swap the partly built client is closed; after it, the last
  request or transaction on the old client closes it (errors only logged).
- **Failed closes unregister.** `_close_single()` logs, the three close/remove paths unregister in a `finally`, and
  `HTTPConnection.close()` resets its state first. `sql()`/`health()`/`status()`/`rest_*()` are not counted by the
  drain; `QuerySet.changes()` still keeps its first client (ends with `ChangeFeedError` after `reconnect()`).

### What's New in 0.21.29

Three fixes, the `v2` ports of #386 (#397, #420), #407 (#413, #431) and #362 (#366, #432). Pin unchanged (2.7.0).

- **USER identifier index:** `ModelIntrospector` adds `<table>_<identifier>_unique` (`get_identifier_field()`, as
  the access definition reads it) through `CreateIndex` / `IndexState`. `SchemaState.diff` matches a target `UNIQUE`
  index by definition, not only by name, so an equivalent index under another name is kept. Migration path only.
- **`SearchHighlight`:** both tags through `surql_string_literal()`, `ref` through `int()`. `SearchScore` still
  writes `ref` as given.
- **Sign-up set:** `build_signup_fields()` is shared by `AccessGenerator.from_model()` and the introspector
  (identifier, password, `signup_fields`, `created_at` only when the model has it). The introspector's own copy
  hard-coded `argon2` and `<table>_auth`. `signup()` checks its keywords against the same set before any request.
  `signup_fields` is the only new public name; on `v2` it is part of the fix, so the release is a Z.

### What's New in 0.21.28

Auto-release of the `tornado` 6.6 lock sync (#428, #429), which also carried three ports merged after 0.21.27;
documented in 0.21.29's release PR.

- **#399 via #411:** `HTTPTransaction.commit()` checks each statement's status; the first non-cancellation error is
  the cause (`TransactionConflictError` for a conflict), `raise … from e` on a failed request.
- **#382 via #414:** `_validate_keys()` runs before anything is queued in the six data-taking `HTTPTransaction`
  methods; `insert()` checks all records first (so a generator is consumed by the check).
- **#377 via #416:** `parse_filter_key()` / `validate_field_path()` for `filter()`, `Q`, relation filters and
  `values()`; every identifier pattern is tested with `fullmatch()`; unknown lookups raise.

### What's New in 0.21.27

Fix, the `v2` port of #283 (#284, #395). No new public API on the model side.

- **DDL string literals:** `surreal_orm.utils.surql_string_literal()` escapes `\` then `'` with a backslash; every
  renderer that writes a text into DDL (`_render_default`, `_render_define_field`, `_render_define_table`,
  `CreateIndex`, `DefineAccess`, `DefineEvent`) uses it. `escape_single_quotes()` delegates to it.
- **Reading back:** `define_parser._unquote_surql_string()` decodes single- and double-quoted strings for comments
  and string defaults; the clause scanner honours both quote characters and backslash escapes. An unquoted `DEFAULT`
  parses to `SurrealFunc`; `MigrationGenerator` and `inspectdb` import it when they emit one.
- **Legacy `str` expressions:** `_LEGACY_EXPRESSION_DEFAULT` (whole no-argument call or bare `$identifier`) keeps
  such a `str` unquoted with a `DeprecationWarning`, in the renderer and in `ModelIntrospector`, so old migration
  files roll back and legacy models converge. Tests: `tests/test_issue_284_v2_unit.py`,
  `tests/test_issue_284_v2_integration.py`.

### What's New in 0.21.26

Fixes, the `v2` ports of #356 (#358, #384), #365 (#368, #385) and #370 (#372, #389). No new public API.

- **Cache invalidation:** the three post-write signal handlers in `surreal_orm/cache.py` call
  `QueryCache.invalidate(sender)` (every location bucket of the table); `_invalidate_for_connection()` is gone. A
  connection's location is not a reliable database identity, so reads stay keyed per connection while writes drop
  the table everywhere. Tests: `tests/test_issue_358_v2_unit.py`, `tests/test_issue_358_v2_integration.py`; the
  #335 tests (`tests/test_issue_315_v2_*`) were inverted on the write side only.
- **Integer arguments:** a private `_require_int()` in `query_set.py` checks `limit()`, `offset()`,
  `similar_to(limit, ef)` and `hybrid_search(vector_limit, text_limit, rrf_k)` before anything is stored (bool
  rejected, `int` subclasses normalised to a plain `int`). `hybrid_search()` has no `ef` on this branch. Tests:
  `tests/test_issue_368_unit.py`, `tests/test_issue_368_integration.py`.
- **Auth cache:** `AuthenticatedUserMixin._token_cache` is keyed `(QueryCache._connection_identity(cls), table,
  token)` → `(record_id, monotonic_deadline, exp)`; only a token with a readable `exp` is cached, for
  `min(ttl, exp - now)`. The table check covers decoded `RecordId` and `"table:id"` strings. The runtime
  `get_connection_name()` stub exists only under `TYPE_CHECKING`, so `BaseSurrealModel`'s routing applies.
  `validate_token_local()` does not check the table (known limitation, same as `main`). Tests:
  `tests/test_auth_unit.py`, `tests/test_auth_integration.py`, `tests/test_fixes_0_14_2.py`.

### What's New in 0.21.25

Fixes, the `v2` ports of #347 (#349, #376), #341 (#342, #379) and #351 (#353, #381). One SDK method added.

- **SDK re-sign-in:** `_signin_args` (kept for the #101 transient-`401` re-mint) was only ever written by
  `signin()`, so it outlived the identity it described. `BaseSurrealConnection._forget_signin_credentials()` (no-op
  on the base and WebSocket) is called by `authenticate()` (after the RPC) and `signup()`; `HTTPConnection`
  overrides it, and a failed `signin()`, `close()` and the new `invalidate()` clear it too. Tests:
  `tests/sdk/test_http_connection.py`, `tests/sdk/test_issue_349_integration.py`.
- **`$` filter values:** `surreal_orm.utils.is_declared_variable_reference(value, declared)` (anchored full match
  of `$identifier`, name in `QuerySet._declared_variables`, kept apart from `_variables` which also holds the ORM's
  own `$_fN` bindings) is the one rule for keyword filters, `Q`, `count()`/bulk WHERE, `Subquery`, `annotate()`,
  `live()` and `ForeignKey` coercion. `Subquery` and `Prefetch` forward inner declared variables. Tests:
  `tests/test_issue_342_unit.py`, `tests/test_issue_342_integration.py`.
- **Auth:** `_signin_session()` reads `RETURN $auth` on the ephemeral connection, then fetches by
  `type::thing($record_id)` with the decoded `RecordId` (`str()` loses key escaping: `t:000000` read as `0`).
  `change_password()` updates `type::thing($record_id)` only. Tests: `tests/test_auth_unit.py`,
  `tests/test_auth_integration.py`.

### What's New in 0.21.24

SDK fixes, the `v2` ports of #318 (#322, #337) and #302 (#308, #339). No new public API.

- **Transactions:** `surreal_sdk/transaction.py` parses `table:id` strictly; a non-identifier ID is bound and
  rendered `type::thing('table', $_ref)` (the 2.x spelling), `format_thing()` output is read back once,
  `relate()`'s relation and `insert()`'s table must be identifiers, `WebSocketTransaction` validates before each
  RPC call. `HTTPTransaction.merge()` renders `MERGE { k: $k }` (`k = $k` inside braces is a comparison and was
  rejected; `commit()` does not inspect per-statement status, so it failed silently). Tests:
  `tests/test_issue_322_unit.py`, `tests/test_issue_322_integration.py`.
- **Change feeds on 2.x:** `SINCE` takes `d'<UTC>'` or the unquoted commit version (`versionstamp >> 16`,
  inclusive). The server applies `LIMIT` to the whole database feed before `FOR TABLE`, so each poll reads the
  table and database feeds over the same window in one transaction; a window shorter than the `LIMIT` is the end
  of the feed. Errors raise `ChangeFeedError`. Tests: `tests/test_issue_308_v2_unit.py`,
  `tests/test_issue_308_v2_integration.py`.

### What's New in 0.21.23

ORM fix, the `v2` port of #309 (#315, #335). No new public API.

- **The defect:** `QueryCache.make_key()` hashed the query, its variables and the table only. Two named
  connections pointing at different databases therefore shared one entry for the same `.cache()` query, and
  the second returned the first one's rows. Invalidation on write was per table, across all databases.
- **The fix:** `QuerySet` passes `QueryCache._connection_identity(model)` — `(name, url, namespace, database)`
  of the effective connection (`using()` override, then model `connection`, then `"default"`), never
  credentials — to `make_key()` and `set()`. Entries are bucketed by (location, table); a write drops the
  bucket of the database it went to under every connection name pointing at it, plus connection-less entries.
- **Tests:** `tests/test_issue_315_v2_unit.py` (keys, buckets, invalidation scope) and
  `tests/test_issue_315_v2_integration.py` (same table in two databases, invalidation per database).

### What's New in 0.21.22

ORM fix, the `v2` port of #301 (#310, #320). One small SDK helper added.

- **The defect:** `escape_record_id()` (`surreal_sdk/protocol/cbor.py`, re-exported by `surreal_orm.utils`,
  used by `format_thing()` and `RecordId.to_surql()`) doubled a backtick inside the backtick-delimited form and
  left backslashes as written. SurrealDB 2.x has no doubled-backtick sequence: a backslash is the escape
  character there (checked on 2.7.0), so an ID with a backtick did not parse and one with a backslash named a
  different record. The helper dates from the digit-leading ID fix, whose tests only used plain characters.
- **The fix:** `\` → `\\` first, then `` ` `` → `` \` `` (backslash first, so the one added before a backtick
  is not doubled again). New `unescape_record_id()` is the inverse; `parse_record_id()` and both connections'
  `_to_thing()` use it instead of three copies of `replace("``", "`")`, and still accept a doubled backtick.
  `RelationQuerySet` builds its start node with `format_thing()`.
- **Tests:** `tests/test_issue_310_v2_integration.py` drives every query-text path for IDs with backticks,
  backslashes, a trailing backslash, `;`, quotes and `--`, and checks that only the target record changes (table
  list and every other row identical). SurrealDB 2.x removes one array occurrence per `-=`, so the test removes
  each append.

### What's New in 0.21.21

CLI fix, the `v2` port of #298 (#303, #317). No new public API.

- **The defect:** `run_async()` in `cli/commands.py` called
  `asyncio.get_event_loop().run_until_complete()`. A click command has no current loop, so Python 3.14
  raised `RuntimeError` and 3.12 – 3.13 warned; every CLI command that reaches the database failed on 3.14.
  CI stayed green because every CLI test patched `run_async`, so the real helper never ran.
- **The fix:** `run_async()` uses `asyncio.run()` (new loop per call, closed on return). `shell` keeps one
  `asyncio.Runner` for the session and runs the blocking prompt outside it, so Ctrl+C at the prompt is no longer turned into the
  cancellation of a running coroutine.
  `HTTPConnection` keeps no pooled connection, so the client the connection manager keeps after a command
  is not tied to the closed loop.
- **Tests:** the real `run_async` runs from a thread with no current loop, `DeprecationWarning` as an
  error; `status`, `makemigrations` and `shell` go through `CliRunner` with only the database layer mocked.
  `TestFR5RemoveAllRelationsList` no longer swallows the 3.14 `RuntimeError` as a connection error.

### What's New in 0.21.20

Bug fix, the `v2` port of #286 (#294, #307). No new public API; optional foreign keys change behaviour.

- **The defect:** `get_foreign_key_targets()` read the `ForeignKey` marker from `FieldInfo.metadata`
  only. Pydantic lifts a bare `Annotated` marker there but leaves a union member's marker on
  `FieldInfo.annotation`, so `ForeignKey("X") | None` and `Optional[ForeignKey("X")]` were missing from
  the map every record-link coercion reads: writes (`save()`, `update()`, `merge()`, `bulk_update()`)
  sent a string and `exact` / `in` / `not_in` filters bound a string that matched nothing.
- **The fix:** a private `_find_marker()` in `fields/relation.py` searches the `Annotated` members of a
  union annotation, then the metadata; `get_foreign_key_targets()` (and so `get_foreign_key_columns()`)
  uses it. Alias handling is unchanged.
- **Behaviour change:** string rows written earlier through an optional FK no longer match a filter;
  the CHANGELOG has the 2.x conversion statement (`type::thing()`, checked on 2.7.0).
- **Still open:** the exported `is_foreign_key()` / `is_relation_field()` / `get_relation_info()`
  helpers and the migrations introspector only look at a top-level `Annotated`, so they miss the union
  form. Tests: `tests/test_issue_294_v2_unit.py`, `tests/test_issue_294_v2_integration.py`.

### What's New in 0.21.19

Security, dependency metadata only (#245, #293). No library code change.

- **The defect:** the `v2` lock has resolved `aiohttp` 3.14.5 since 0.21.10, but downstream installs
  never read `uv.lock`; they honour the declared requirement, which still read `aiohttp>=3.14.0`. An
  only-if-needed `pip install -U surrealdb-orm` or an existing downstream lockfile kept 3.14.0 – 3.14.3,
  which eight advisories first patched in 3.14.4 affect (19 on 3.14.0), so 0.21.10's notes had to ask
  users to upgrade `aiohttp` by hand.
- **The fix:** `aiohttp>=3.14.4` in both `pyproject.toml` and the bundled SDK's
  `src/surreal_sdk/pyproject.toml`, so the two declarations cannot disagree. The lock only records the
  new specifier; no package moves and `cbor2` stays `<6`.
- **Guard:** `tests/test_issue_245_v2_unit.py` fails on the old floor (both files admit 3.14.3) and checks
  that the two declarations agree and that `cbor2` stays below 6 on this line.
- **Behaviour change:** a downstream pin of `aiohttp < 3.14.4` now fails at resolution time.

### What's New in 0.21.18

Bug fix, the `v2` port of the live-stream half of #276 (#277, #285). No new public API; `live_id`
changes after a reconnect.

- **The defect:** after a WebSocket reconnect, `_resubscribe_all()` re-created each live query and
  stored its params under the new id, but a `LiveSelectStream` subscription carries `callback=None`
  (the stream's handler feeds its queue), so nothing was registered under the new id and the stream
  kept the old one. Every `QuerySet.live()` went silent after its first reconnect, and `stop()`
  killed the dead old id, leaving the re-created query running and re-created on every later
  reconnect. The existing reconnect test passed its own callback, the one path that worked.
- **The fix:** `LiveSubscriptionParams._on_resubscribed` (a private dataclass field with
  `init=False, repr=False, compare=False`, so the exported constructor, `repr()` and `==` are
  unchanged) points at the stream's `_update_live_id()`. `_resubscribe_one()` calls it right after
  parsing the new id, with no await in between, so the handler is in place before the read loop can
  dispatch a notification. `stop()` sets `_closed` before its first await; a hook called on a
  stopped stream refuses the id, and the connection kills the re-created query and raises, so
  `_resubscribe_all()` neither stores it nor fires `on_reconnect` for it.
- **Why it was ported by hand:** `v2` still writes the filter values into the re-created
  `LIVE SELECT` through `LiveSelectStream._inline_params_static`, since SurrealDB 2.x does not
  evaluate bound parameters there; `main` binds them.
- **Still open, same as `main` (#279):** `LiveSelectManager` keys streams by the id `watch()`
  returned; the callback API (`WebSocketConnection.live()`, `LiveQuery.subscribe()`) is never
  re-created after a reconnect; a failed resubscribe is dropped for good. The naive-`datetime` half
  of #276 is tracked for `v2` in #258.

### What's New in 0.21.17

Bug fix, the `v2` port of #248 (#259, #274). Two new optional `AlterField` arguments and one
`FieldState` attribute; behaviour change in generated migrations.

- **The defect:** `AlterField.forwards()` / `backwards()` redefine a field with
  `DEFINE FIELD OVERWRITE`, which replaces the whole definition, and re-emitted only the clauses
  `FieldState` models. Field-level `PERMISSIONS` was not one of them, so every generated alter of
  a field (and its rollback) reset a permission set outside the ORM to `PERMISSIONS FULL`.
- **Why `main`'s fix could not be cherry-picked:** `main` (0.34.6) alters fields with
  `ALTER FIELD`, which leaves unmodelled clauses alone, but SurrealDB 2.7.0 does not parse
  `ALTER FIELD`. `v2` models the clause instead: `FieldState.permissions` (action → rule, `FULL`
  entries dropped since `FULL` is a field's default; `FOR delete` dropped since the server accepts
  but never reports it), and `AlterField(permissions=, previous_permissions=)`, rendered last by
  `_render_define_field()`. `FieldState.__eq__` ignores it: models cannot declare field
  permissions on this line, so the diff never tries to undo one.
- **The parser had to change first.** `parse_define_field()` treated `PERMISSIONS` as one more
  clause keyword, and SurrealDB reports a condition's field names unescaped (only `` `value` `` is
  backticked), so `WHERE type = 'public'` became the field type and `schema_diff()` raised
  `ValueError`. `_split_field_permissions()` now cuts the body at the first top-level
  `PERMISSIONS FULL|NONE|FOR` (quotes, brackets and `/regex/` literals respected, angle brackets
  not), falling back to the last occurrence, where `INFO FOR TABLE` always reports it.
- **Snapshot semantics:** both arguments are the clause the database had when the migration was
  generated. Files generated before 0.21.17 carry neither and still reset the permission.
- **Still open:** #273, a `<` / `>` comparison still hides the other clauses after it (same on
  `main`).

### What's New in 0.21.16

Bug fix, the `v2` port of #257 (#261, #271). No new public API; behaviour change.

- **The defect:** the three atomic array helpers in `model_base.py` read only the records of
  the response. `client.query()` raises only on an RPC-level failure; a statement the server
  rejects comes back inside a successful RPC as `status: ERR` with no records, so a conflict,
  a failed `ASSERT` or a wrong-type argument read as `[]`, like an `UPDATE` that matched
  nothing, and `@retry_on_conflict` never saw the conflict. Separately, `atomic_set_add()`
  ran `+=`, which appends on an array, and `atomic_append()` ran `array::append(field, …)`,
  which 2.x rejects on `NONE`/`NULL` (that rejection was swallowed too).
- **The fix:** `_raise_on_statement_error()` checks every statement and raises
  `TransactionConflictError` (matched by the existing
  `TransactionConflictError.is_conflict_error()`) or `QueryError` with the query.
  `atomic_set_add()` runs `array::add(field ?? [], $value)`, `atomic_append()`
  `array::append(field ?? [], $value)`; `atomic_remove()` keeps `-=`.
- **Ported by hand, not cherry-picked:** `main`'s `type::is_set` branch (keeping a 3.x
  `set<T>` a set) does not exist on SurrealDB 2.x and would make every call a parse error.
  On 2.x a `set<T>` field holds an array, so one query covers it.
- **Old behaviour on 2.7.0 differs from 3.x:** `+=` on a string field left it unchanged
  (3.x concatenates), on a number it added, and on a `NULL` field it left `NULL`. The
  release notes describe the 2.7.0 behaviour; probe on the `v2` pin before copying a
  `main` release note.

### What's New in 0.21.15

Bug fix, the `v2` port of #166 (#231, #254). No public API change.

- **The defect:** over CBOR, SurrealDB 2.x sends every datetime as tag 12 holding a
  compact `[seconds, nanoseconds]` pair (HTTP and WebSocket alike), and
  `_cbor_tag_decoder` only handled the ISO 8601 string form — the form the SDK's own
  encoder emits. `_parse_datetime()` in `model_base.py` already converted the pair for
  a `datetime`-annotated field, which is what hid it; everything else (`raw_query()`,
  values nested in object/`dict` fields, live payloads, `date` fields) saw two ints.
- **The fix:** tag 12 with a pair of ints decodes to an aware UTC `datetime` via
  `datetime.fromtimestamp(seconds, tz=UTC)`, truncated to the microsecond; the server
  floors the seconds (`[-1, 500000000]` is `1969-12-31T23:59:59.5Z`), which
  `fromtimestamp()` matches. Ported by hand, not cherry-picked: `v2` pins
  `cbor2 >=5.9.0,<6`, whose hook is `(decoder, tag)` and hands the pair over as a list.
- **Fallback, never raise:** a pair outside years 1-9999 (2.7.0 accepts year -1) or an
  ISO string `fromisoformat()` rejects is returned raw. On cbor2 5.x an exception in the
  tag hook propagates out of `cbor2.loads()` unwrapped (not as `CBORDecodeError`, which
  is 6.x): over HTTP the request raised it, and over WebSocket `_handle_message_cbor`
  swallowed it and dropped the message, so the pending request timed out.

### What's New in 0.21.14

Bug fix, the `v2` port of #239 (#246, #253). No ORM API change.

- **Why `v2` renders instead of binding:** SurrealDB 2.x does not evaluate bound
  parameters in a `LIVE SELECT` `WHERE` clause (3.x does, which is why `main`'s
  #239 binds them), so `LiveSelectStream._format_value` still writes each value into
  the query text. The rule now: write the literal of exactly what the value binds to,
  or raise `TypeError`. Never fall back to a quoted `str(value)` — that fallback is
  what turned a `dict` into a Python repr and a `Decimal` into a string, so those
  filters never matched.
- **Record links:** `_record_literal()` puts the table and a string id between
  backticks, so the link designates the same record as the bound `RecordId` (each id
  form checked with `RETURN <literal> = $r` on 2.7.0). An `int` id stays bare:
  `t:123` and ``t:`123` `` are different records. The old `str(value)` gave `t:123`
  for the string id `"123"`.
- **Substitution:** `_inline_params_static` is one `re.sub` pass with a callable
  replacement, so inserted text is never rescanned or parsed as a replacement
  pattern, and an unknown `$name` stays as written. `_resubscribe_one` goes through
  it too.
- **CBOR:** cbor2 encodes `Decimal` (tag 4) and `date` (tag 1004) natively, before
  `_cbor_default_encoder` is ever called, and SurrealDB 2.x rejects both tags.
  `_preprocess_for_cbor` now sends a finite `Decimal` as tag 10 through
  `format_decimal()` (positional digits; 2.7.0 refuses `"1E+2"`) and a `date` as the
  datetime at midnight UTC. `format_decimal()` checks the range from the exponent
  before writing any digit: above 79228162514264337593543950335 in magnitude it
  raises `ValueError`, and places beyond the 28th are rounded half away from zero,
  as 2.7.0 stores them.
- **Known limitations, not fixed here (all four fixed in 0.21.31, #258):** `live(diff=True)` appends `DIFF` after the
  `WHERE` (`LIVE SELECT * FROM t WHERE ... DIFF`), a parse error on 2.7.0 with or
  without a `WHERE` (`main` builds it the same way); a naive `datetime` bound as a
  parameter still fails in cbor2 (no default timezone), only `live()` reads it as UTC;
  an out-of-range `Decimal` sent over WebSocket surfaces as `ConnectionError`, because
  `WebSocketConnection._send_rpc` wraps every exception; an `int` record id outside
  the signed 64-bit range is read back by 2.7.0 as a string id.

### What's New in 0.21.13

Bug fix, backported from `main` (#243): `HTTPTransaction.commit()` namespaced only
whole bound keys (#247, #249). No public API change.

- **The defect:** `commit()` renamed each binding with `str.replace("$k", "$tx_<i>_k")`,
  one key at a time, no identifier boundary. A key prefixing a built-in (`$auth`,
  `$session`, `$this`, `$before`, `$after`, `$value`, `$input`) or an unbound
  parameter renamed it out of reach, and a field whose name prefixes
  `tx_<i>_<an earlier key>` (`t`, `tx`, `tx_`, `tx_<i>`, ...) rewrote the
  `$tx_<i>_…` references already emitted for earlier keys — reachable through
  `tx.create/update/upsert/relate`, i.e. `save(tx=)` of a new record,
  `relate(tx=)` and `bulk_create(atomic=True)`. SurrealDB 2.7.0 evaluates the
  unbound result as `NONE` inside `BEGIN … COMMIT`, with no error.
- **The fix:** private `_namespace_params()` in `surreal_sdk/transaction.py` — one
  regex pass (`re.ASCII`, like SurrealDB's identifier lexer) with a callable
  replacement, renaming only names the statement binds. `v2` has no
  `surreal_sdk.utils.substitute_params()`, hence the hand port. A bound `$k`
  inside a quoted string literal is still renamed.
- **Not affected:** WebSocket transactions (no renaming), `delete(tx=)` (binds
  nothing), `tx.insert()` (`r<i>_<field>` keys), and the ORM's generated names
  (`_sv_*`, `_f*`, `_bu*`).
- **Known limitation, not fixed here (#251):** `HTTPTransaction.merge()` emits
  `MERGE { k = $k, ... }`, which SurrealDB 2.x does not read as an object — a
  parse error with two or more fields; with one, `commit()` returns cleanly while
  the server rolls the whole transaction back (statement `ERR` is unchecked). So
  `update(tx=)`, `merge(tx=)` without a `SurrealFunc` and `save(tx=)` of a saved
  record whose data holds no `SurrealFunc`, no object containing an object or
  array, and no array of objects fail over HTTP, before and after this release. `main` has the same builder.

### What's New in 0.21.12

Security maintenance — `certifi` 2026.10.23 in `uv.lock` (GHSA-6q48-6c7w-9gw2 /
PYSEC-2026-4320: `emSign ECC Root CA - G3`, eight intermediate CA keys compromised),
no library code changes. 0.21.10 and 0.21.11 backfilled.

- **Why it lagged:** `certifi` is transitive (`httpx`, `httpcore`, `requests`), so
  nothing in `pyproject.toml` moves it, and `v2`'s lock only gets security updates
  through the sync of `main`'s Dependabot security updates. No `certifi` update had
  gone through `main`, so the sync had nothing to carry; a manual
  `uv lock --upgrade-package certifi` (#237) fixed it. Transitive advisories that
  `main` has not seen yet are invisible to the sync — audit `v2` with `pip-audit`.
- **The wheel does not pin `certifi`**, so users must upgrade it themselves; the
  release notes say so.
- **0.21.10** (2026-10-20) — `aiohttp` 3.14.5 + `yarl` 1.25.1 lock sync (#225,
  from `main`'s #223), three aiohttp advisories. **0.21.11** (2026-10-20) —
  `multidict` 7.1.0 lock sync (#229, from `main`'s #227); `v2` resolved to the 7.x
  line where `main` took 6.9.1, and the suites pass on it. Both were auto-released
  with version files only.

### What's New in 0.21.9

Security maintenance — `tornado` 6.5.9 and `urllib3` 2.8.0 in `uv.lock` (6 advisories),
both dev-only, no library code changes.

- **Why it lagged:** `main` got both via Dependabot #217 (a *grouped* PR), and the
  automerge workflow's "Sync to V2" job checks the PR's dependency name against
  `v2`'s `uv.lock`. For a group that name is `tornado, urllib3`, which matches no
  package, so the job logs "not found in v2 — skipping sync" and reports success.
  Every grouped Dependabot PR is silently dropped for `v2` this way; audit `v2`
  locally (`uv export` + `pip-audit`) after any grouped bump on `main`.

### What's New in 0.21.8

Compatibility maintenance release — no library code changes vs 0.21.7.

- **SurrealDB pin moved 2.6.5 → 2.7.0 (#213)**, opened by the 2.X version monitor
  (which runs from `main`). The full unit + integration suite passes unchanged on
  2.7.0. Upstream, 2.7.0 is only three commits over 2.6.5: background reclamation
  of removed namespace/database data, a release-pipeline migration, and the
  version bump itself — nothing on the query, CBOR or RPC surface.
- **Supported range widened to 2.6.x – 2.7.x**, floor unchanged. Do not raise the
  floor on a monitor bump: nothing here requires 2.7, and forcing a server upgrade
  on a deprecated line is all cost.
- **Docs backfilled.** 0.21.3, 0.21.4 and 0.21.7 had shipped with version files
  only (automated bump PRs), so CHANGELOG/README/CLAUDE.md silently stopped at
  0.21.6 — the same rot `SECURITY.md` showed on `main`. `SECURITY.md` here also
  still listed `main` as `0.30.x / >= 3.0`; now `0.33.x / >= 3.2`.
- **0.21.7** (2026-09-18) — `anyio` 4.14.2 lock sync (#209). **0.21.4** — `tornado`
  6.5.8, dev-only (#182). **0.21.3** — `aiohttp` 3.14.3 lock sync (#151) and the
  `tag-release` first-match fix (#141).

### What's New in 0.21.6

Three migration fixes ported from `main` (#199, #200, #201) plus the gaps left by
0.21.5's own ForeignKey backport (#198). Every point was **reproduced against a
live SurrealDB 2.6.5 on this branch** before porting — the divergence between the
lines is large enough that "it mattered on main" is not evidence it matters here.

- **Permissions never reached the database**, and **`FULL` was a silent deny** —
  re-emitted as `FOR select WHERE FULL`, which 2.6.5 accepts and evaluates as a
  field reference resolving to `NONE`. A world-readable table became unreadable.
- **Redefinition is `AlterTable`, not a flag on `CreateTable`.** The old path
  rolled back with `REMOVE TABLE`, so a permission change had a rollback that
  destroyed every row while reporting `reversible = True`.
- **One renderer per statement kind.** The three hand-written `DEFINE FIELD`
  copies share `_render_define_field` now; `DEFAULT` was rendered three
  different ways and `VALUE` was dropped on the rollback path.
- **`makemigrations` holds back irreversible removals** unless `--drop-missing`
  is passed; `split_destructive()` partitions on `Operation.reversible`.
- **The JSON protocol lost a record id's type** — `str(RecordId)` gives `t:123`,
  the numeric record, where CBOR wrote the string one. Escaping moved into the
  SDK.
- **Not ported:** `REFERENCE` / `ON DELETE` (a SurrealDB 3.0 clause;
  `ReferencesField` does not exist here).

### What's New in 0.21.5

Four correctness fixes backported from the 3.x `main` line. Each was **reproduced against a
live SurrealDB 2.6.5 on this branch** before porting — the divergence between the lines is
large enough that "it mattered on main" is not evidence it matters here.

- **`AlterField` was a silent no-op** — it emitted a plain `DEFINE FIELD`, which 2.6.x
  rejects for an existing field (`The field 'a' already exists`) while leaving the definition
  untouched. `backwards()` had the same defect, so rollbacks did nothing either. Both emit
  `DEFINE FIELD OVERWRITE` now; `AddField` deliberately keeps the plain form.
- **The executor swallowed statement errors** — `client.query()` raises only on an RPC-level
  failure, and the whole probe above returns HTTP 200 while carrying `status: ERR` per
  statement. `migrate()` / `rollback()` / `upgrade()` raise `MigrationStatementError` now,
  which also stops `DataMigration` and `RawSQL` bodies failing silently.
- **`ManyToMany` / `Relation` produced `any` columns; optionality was lost** — graph
  relations are virtual and now define no column, and `nullable` travels into
  `AddField` / `AlterField` (plus `previous_nullable`, so rollbacks restore what the column
  actually had). `AddField.from_field_state()` / `AlterField.from_field_states()` are now the
  single wiring point; the hand-copied kwarg lists they replace had already dropped
  `FLEXIBLE` and `READONLY` from every generated rollback.
- **`ForeignKey` values never became record links** — writes to a `record<>` column were
  rejected outright, and whole-record filters returned `[]` for rows that demonstrably
  existed. The filter case is the dangerous one: a wrong answer, not an error.
- **`makemigrations` diffed against an empty schema** — re-emitting every table every run.
  It reads the database now. A second route gave the same symptom: 2.6.x reports
  `PERMISSIONS NONE` for a table with no clause, which the parser expands into a per-action
  dict, so a database-read state compared unequal to a model configuring nothing.
- **BEHAVIOUR CHANGE** — `makemigrations` contacts the database by default and fails clearly
  when it cannot; `--no-from-db` restores the old path.
- **Not backported:** the 3.0 `REFERENCE` / `ON DELETE` half of #170 (`ReferencesField` does
  not exist here). The permission-denial fix (#135) was already present — verified, not
  assumed.


> Maintenance line `0.2y.x` for SurrealDB 2.6.x – 2.7.x. Tested against SurrealDB **v2.7.0**
> (v2.6.5 up to 0.21.7).
> See the deprecation notice above and the [CHANGELOG](CHANGELOG) for details.
> The detailed "What's New" history below predates the LTS split and is retained for reference.
>
> **0.21.1** (security maintenance) — reaffirmed the `cbor2 <6` pin: rejected the Dependabot
> proposal to widen it to `<7` (#117), which would re-allow cbor2 6.x (breaks SurrealDB 2.x
> custom-tag CBOR; the 6.x fix only landed on `main`). Dependabot now ignores cbor2 major
> bumps on `v2`. Also tagged the post-0.21.0 CI/docs fixes (#113 v2 releases not GitHub
> "Latest", #114 retirement threshold = SurrealDB-ORM-lite v0.40.0 beta).
>
> **0.21.0** — deprecation, security dependency upgrades, 401 clock-skew fix.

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

- `pydantic >= 2.10.5` - Model validation
- `httpx >= 0.27.0` - HTTP client
- `aiohttp >= 3.14.4` - WebSocket client (floor raised in 0.21.19 for security advisories)
- `cbor2 >= 5.9.0, < 6` - CBOR protocol (required, default for WebSocket; capped below 6 on this line)
- `click >= 8.1.0` - CLI (optional, with `[cli]`)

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

### Completed (0.14.4) - Datetime Fix, Typed QuerySet & get_related

- [x] Datetime serialization fix: `_restore_datetime_fields()` in `model_base.py`
- [x] Datetime inline dict fix: `_extract_datetime_values()` in `utils.py`
- [x] Generic `QuerySet[T]` with TypeVar bound to `BaseSurrealModel`
- [x] Terminal methods typed: `exec() → list[T]`, `get() → T`, `first() → T`, `all() → list[T]`
- [x] `objects()` returns `QuerySet[Self]`
- [x] `get_related()` `@overload` stubs: `model_class: type[_M] → list[_M]`, `None → list[dict]`
- [x] mypy strict mode (`strict = true` in `pyproject.toml`) — 64 files, 0 errors
- [x] Docker Compose pinned to SurrealDB v2.6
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
