# Upgrading to SurrealDB 4

This guide is for applications that use SurrealDB-ORM on SurrealDB 3.x and move to SurrealDB 4.x. It lists what to
do in which order, what the ORM does differently on 4.x, and what the 4.x server refuses that 3.x accepted.

Every SurrealQL block below was run on SurrealDB 4.0.1, in an empty database: a `-- refused:` comment quotes the
server's error, a `-- returns:` comment the value it returned. Server-side claims that an in-memory server cannot
check (the datastore conversion, SurrealML) come from SurrealDB's own
[3.x to 4.x upgrade guide](https://surrealdb.com/docs/operate/upgrading/3x-to-4x), which is the reference for the
server side.

- [Which ORM line](#which-orm-line)
- [Upgrade order](#upgrade-order)
- [Behaviour changes](#behaviour-changes)
- [Compatibility level 4](#compatibility-level-4)
- [Known limitations](#known-limitations)

---

## Which ORM line

| SurrealDB | SurrealDB-ORM | Branch |
| --- | --- | --- |
| 4.x (floor 4.0) | 0.40 and later | `main` |
| 3.2.x – 3.3.x | 0.39.x (bug and security fixes only) | `v3` branch |

0.40 is tested against SurrealDB 4.x only; its floor is 4.0. The 0.39.x line stays on SurrealDB 3.x and keeps
receiving bug and security fixes from the `v3` branch until
[SurrealDB-ORM-lite](https://github.com/EulogySnowfall/SurrealDB-ORM-lite) covers 3.x. Stay on 0.39.x as long as
your server runs 3.x.

## Upgrade order

1. **Run SurrealDB-ORM 0.38.5 or later (any 0.39.x) against your 3.x server first.** Since 0.38.5 the SDK sends
   datetimes and durations in the CBOR forms both 3.x and 4.0 accept; older releases send forms SurrealDB 4.0 refuses.
2. **Export the data** (`surreal-orm dump`, or `surreal export`) and keep a copy of the data directory.
3. **Upgrade the server.** From SurrealDB's [upgrade guide](https://surrealdb.com/docs/operate/upgrading/3x-to-4x):
   - A 4.0 node does not start on a datastore a 3.x release wrote, unless started with
     `SURREAL_EXPERIMENTAL_UPGRADE_FROM_3X=true`. The in-place upgrade is experimental and **one-way**: a 3.x release
     cannot open the datastore afterwards.
   - RocksDB is removed: a RocksDB datastore is converted to SurrealKV the first time 4.0 opens it (it needs room for
     a second copy, and `/health` does not answer until the conversion finishes). `skv migrate` converts it into a new
     directory instead, leaving the original as 3.x wrote it.
   - SurrealML is removed (`DEFINE MODEL`, the `ml::` functions, `surreal ml`, the `/ml` routes). A datastore that
     still holds a model does not start on 4.0: remove every model with `REMOVE MODEL` while it still runs on 3.x.
4. **Start SurrealDB 4.x without `--allow-experimental=files`.** File storage is stable on 4.x, and the 4.x server
   refuses that flag and does not start. For example: `surreal start --user root --pass root memory`.
5. **Move to SurrealDB-ORM 0.40**, then read the rest of this guide: a few calls behave differently, and some schema
   changes the 3.x server accepted are refused on 4.x.

A database the 4.x server creates is at compatibility level 4; a database upgraded from 3.x stays at level 3 until
`ALTER DATABASE COMPATIBILITY 4` (see [Compatibility level 4](#compatibility-level-4)).

## Behaviour changes

### `first()` orders by `id`

SurrealDB 4.x returns rows in no particular order without `ORDER BY`, and a filter on an indexed field returns them in
index order (3.x did that too). Without `order_by()`, `QuerySet.first()` now adds `ORDER BY id`, as Django orders by
the primary key, so it returns the same record whatever the server's scan order:

```python
user = await User.objects().filter(age__gt=85).first()
# SELECT * FROM users WHERE age > $_f0 ORDER BY id LIMIT 1;

# Any other order: say it
oldest = await User.objects().filter(age__gt=85).order_by("-age").first()

# Pages: limit() and offset() without order_by() are not stable on 4.x
page = await User.objects().order_by("id").offset(40).limit(20).exec()
```

A `similar_to()` query keeps its distance order. `get()`, `exec()`, `all()` and `count()` are unchanged.
`RelationManager.first()` and `RelationQuerySet.first()` are **not** ordered: they return the first record in the
order the server returns them; sort `await ….all()` yourself when the order matters.

### `CreateIndex`: one index kind per operation

SurrealDB 4.x accepts one index kind per `DEFINE INDEX`: `UNIQUE`, `FULLTEXT` or `HNSW`. 3.3 accepted two kinds in one
statement and **silently kept only one** (a `unique=True, search_analyzer=...` index was stored as FULLTEXT, not
unique); 4.x refuses the whole request. A `CreateIndex` that sets more than one of `unique`, `search_analyzer` and
`hnsw` now raises `ValueError` from `forwards()`, and `migrate()` raises it before sending any statement of any pending
migration.

Such a migration, applied on 3.x, still imports, is listed by `get_migration_status()` and rolls back (`rollback()`
sends its `REMOVE INDEX`). `migrate()` and `show_sql()` raise only when the operation would be sent again (a fresh
database, CI). Split it in the migration file, one operation per kind:

```python
from surreal_orm.migrations.operations import CreateIndex

operations = [
    # Was: CreateIndex(table="post", name="title_idx", fields=["title"], unique=True, search_analyzer="english")
    CreateIndex(table="post", name="title_unique", fields=["title"], unique=True),
    CreateIndex(table="post", name="title_search", fields=["title"], search_analyzer="english", bm25=True),
]
```

### Buckets

SurrealDB 4.x requires a `BACKEND` on `DEFINE BUCKET`. `DefineBucket` / `AlterBucket` with `backend=None` (the
server's global bucket) now render `BACKEND 'global://'`, which the server accepts only when it was started with
`SURREAL_GLOBAL_BUCKET`:

```python
from surreal_orm.migrations.operations import DefineBucket

DefineBucket("avatars", backend="memory").forwards()  # "DEFINE BUCKET avatars BACKEND 'memory';"
DefineBucket("shared").forwards()                     # "DEFINE BUCKET shared BACKEND 'global://';"
```

```surql
DEFINE BUCKET avatars;  -- refused: DEFINE BUCKET needs a BACKEND
DEFINE BUCKET avatars BACKEND 'memory';
DEFINE BUCKET shared BACKEND 'global://';  -- refused: No global bucket has been configured
```

(The last statement is refused here because the test server has no `SURREAL_GLOBAL_BUCKET`.) `FileInfo` gains an
`etag`; `FilesNotEnabledError` is raised only by a 3.x server.

### What the 4.x server reads differently

- **`[$]` and `[i]` on a value that is not an array return NONE** (3.x returned the value itself for `[$]`). This
  reaches `FieldPath(...).last()` and `.at(i)` annotations:

  ```surql
  RETURN [1, 2][$];  -- returns: 2
  RETURN {a: 1}[$];  -- returns: NONE (3.x: { a: 1 })
  RETURN 'abc'[$];  -- returns: NONE (3.x: 'abc')
  RETURN {a: 1}[0];  -- returns: NONE (as on 3.x)
  ```

- **Element sub-fields follow their parent.** `ALTER FIELD` on an array column re-derives `tags.*` for the new type
  (3.x left it at the old one) and keeps its `PERMISSIONS`; nothing is derived under a union; and a parent retyped to
  a type that derives no element (`array<any>`) **removes** `tags.*`, a hand-defined one included:

  ```surql
  DEFINE TABLE item SCHEMAFULL;
  DEFINE FIELD tags ON item TYPE array<string>;  -- also defines tags.* TYPE string
  ALTER FIELD tags ON item TYPE array<int>;  -- tags.* becomes int (3.x left it at string)
  RETURN (INFO FOR TABLE item).fields['tags.*'];  -- returns: "DEFINE FIELD tags.* ON item TYPE int PERMISSIONS FULL"
  DEFINE FIELD mixed ON item TYPE array<int> | object;  -- no mixed.* (3.x derived one)
  DEFINE FIELD notes ON item TYPE array<any>;
  DEFINE FIELD notes.* ON item TYPE string ASSERT string::len($value) > 0;  -- defined by hand
  ALTER FIELD notes ON item TYPE array<string>;  -- the hand-defined notes.* stays
  ALTER FIELD notes ON item TYPE array<any>;  -- removes notes.*
  RETURN object::keys((INFO FOR TABLE item).fields);  -- returns: ["mixed", "notes", "tags", "tags.*"]
  ```

  The ORM's `AlterField` still aligns each element level it can (`ALTER FIELD IF EXISTS tags.* ...`), which is
  harmless on 4.x. Re-define a hand-made element sub-field in a `RawSQL` operation after such a change.

- **BM25 scores** use a new formula: `search()` matches the same records, but `SearchScore` values differ from 3.x.
  Compare scores with each other, not with stored 3.x values.
- **Bearer keys** issued before the server upgrade are refused: issue new ones with `grant_bearer_key()`.

## Compatibility level 4

A database the 4.x server creates is at **compatibility level 4**; one upgraded from 3.x is at level 3 until
`ALTER DATABASE COMPATIBILITY 4`. `INFO FOR DB` reports it, and `DatabaseIntrospector` reads it into
`SchemaState.compatibility` (`4`, `3`, or `None` when not read from a database):

```surql
RETURN (INFO FOR DB).compatibility;  -- returns: 4
ALTER DATABASE COMPATIBILITY 4;
```

### What level 4 refuses

On a **SCHEMAFULL table that has rows**, level 4 refuses a field change unless the statement says what the existing
rows hold:

- a new definition that does not accept every value the old one did (a narrower type: `array<string>` →
  `array<int>`, `number` → `int`, and the rollback of a widening);
- a field whose type does not accept NONE (a new required field), **even with a `DEFAULT`**.

The server decides from the two definitions alone and never reads the stored values: the change is refused even when
every row would fit. Widening, an `option<...>` field, a SCHEMALESS table and an empty table are accepted:

```surql
DEFINE TABLE book SCHEMAFULL;
DEFINE FIELD tags ON book TYPE array<string>;
CREATE book:1 SET tags = ['1', 'x'];
ALTER FIELD tags ON book TYPE array<int>;  -- refused: the new definition does not accept every value the old one did
DEFINE FIELD price ON book TYPE decimal DEFAULT 0dec;  -- refused: the field's TYPE does not accept NONE
ALTER FIELD tags ON book TYPE array<string | int>;
ALTER FIELD tags ON book TYPE array<string>;  -- refused: does not accept every value the old one did
DEFINE FIELD note ON book TYPE option<string>;
```

Migrations are not transactional: in a refused migration, the statements before the refused one stay applied, and the
migration is not recorded.

### `SchemaChangeRefusedError`

The executor (`migrate()`, `rollback()`, data migrations) and `Model.define_table()` raise
`SchemaChangeRefusedError` for this refusal. It is a `MigrationStatementError`, so existing handlers keep catching it,
and it carries what the server named:

```python
from pathlib import Path

from surreal_orm.migrations import MigrationExecutor, SchemaChangeRefusedError

try:
    await MigrationExecutor(Path("migrations")).migrate()
except SchemaChangeRefusedError as exc:
    print(exc.table, exc.field, exc.level, exc.reason)  # book tags 4 narrowing
    print(exc.server_message)                           # the server's text, unchanged
```

`reason` is `"narrowing"`, `"requires_value"` or `"other"`. `define_table()` cannot add `MIGRATE EXISTING ROWS` to
what it sends: apply such a change through a migration.

### Adding `MIGRATE EXISTING ROWS`

`MIGRATE EXISTING ROWS AS <name> USING <transform>` says what each existing row holds under the new definition. The
transform reads the old value as `$value`; call the builtin function (`array::map($value, ...)`), not the method form
(`$value.map(...)`). `FALLBACK <value>` is the value a row gets when the transform fails on it; the server requires it
unless the transform cannot fail. A fallback replaces the row's value: choose it knowing that.

```surql
DEFINE TABLE book SCHEMAFULL;
DEFINE FIELD tags ON book TYPE array<string>;
CREATE book:1 SET tags = ['1', 'x'];
CREATE book:2 SET tags = ['2'];
DEFINE FIELD price ON book TYPE decimal MIGRATE EXISTING ROWS AS add_price USING 0dec;
ALTER FIELD tags ON book TYPE array<int> MIGRATE EXISTING ROWS AS bad USING $value.map(|$v| <int> $v) FALLBACK [];  -- refused: call the builtin function instead
ALTER FIELD tags ON book TYPE array<int> MIGRATE EXISTING ROWS AS tags_to_int USING array::map($value, |$v| <int> $v) FALLBACK [];
SELECT VALUE tags FROM book ORDER BY id;  -- returns: [[], [2]] ('x' is not an int: book:1 got the fallback)
ALTER FIELD tags ON book TYPE array<string> MIGRATE EXISTING ROWS AS tags_back USING array::map($value, |$v| <string> $v);  -- refused: FALLBACK may be left out only when the transform cannot fail
```

Until the `MigrateExistingRows` operation ships (0.41.0), write it as a `RawSQL` operation in the migration, in place
of the generated `AlterField` / `AddField`:

```python
from surreal_orm.migrations.operations import RawSQL

RawSQL(
    sql=(
        "ALTER FIELD tags ON book TYPE array<int> MIGRATE EXISTING ROWS AS tags_to_int "
        "USING array::map($value, |$v| <int> $v) FALLBACK [];"
    ),
    reverse_sql=(
        "ALTER FIELD tags ON book TYPE array<string> MIGRATE EXISTING ROWS AS tags_to_string "
        "USING array::map($value, |$v| <string> $v) FALLBACK [];"
    ),
)
```

### A populated SCHEMALESS table becoming SCHEMAFULL

When a model switches a table that has rows from SCHEMALESS to SCHEMAFULL, `makemigrations` emits an `AlterTable`
followed by an `AddField` per field, and `define_table()` sends `DEFINE TABLE OVERWRITE ... SCHEMAFULL` before its
fields. At level 4 the switch is accepted, then every required field is refused (`reason="requires_value"`, whatever
the rows hold). The table is left **SCHEMAFULL without those fields**, and every write that sets one of them fails
with `Found field '<field>', but no such field exists`.

There are two ways through, both measured on 4.0.1:

**(a) Define the fields first, then switch** (a `RawSQL` operation in place of the generated `AlterTable` and
`AddField`s). Both statements are accepted; the server then checks the existing rows in the background:

```surql
DEFINE TABLE loose SCHEMALESS;
CREATE loose:1 SET a = 'x';
CREATE loose:2 SET a = 'y', extra = 1;
DEFINE FIELD a ON loose TYPE string;
DEFINE TABLE OVERWRITE loose SCHEMAFULL;
UPDATE loose:1 SET a = 'z';
UPDATE loose:2 SET a = 'w';  -- refused: Found field 'extra', but no such field exists
```

A row that lacks a required field or holds an undeclared one is reported afterwards in
`(INFO FOR TABLE loose).migrations` (`verification[*].failures`, `undeclared.failures`), and its next write fails, as
`loose:2` does above. Check that report after the switch.

```python
RawSQL(
    sql="DEFINE FIELD a ON loose TYPE string; DEFINE TABLE OVERWRITE loose SCHEMAFULL;",
    reverse_sql="DEFINE TABLE OVERWRITE loose SCHEMALESS; REMOVE FIELD a ON loose;",
)
```

**(b) After the switch, add the fields with `MIGRATE EXISTING ROWS ... FALLBACK`.** This is also the recovery from the
half-applied state: edit the migration that failed (it was not recorded, so `migrate()` replays it), keep its
`AlterTable` and replace each refused `AddField` by a `RawSQL` with the `MIGRATE` form:

```surql
DEFINE TABLE loose SCHEMALESS;
CREATE loose:1 SET a = 'x';
DEFINE TABLE OVERWRITE loose SCHEMAFULL;
DEFINE FIELD a ON loose TYPE string;  -- refused: the field's TYPE does not accept NONE
UPDATE loose:1 SET a = 'y';  -- refused: Found field 'a', but no such field exists
DEFINE FIELD a ON loose TYPE string MIGRATE EXISTING ROWS AS keep_a USING $value;  -- refused: FALLBACK may be left out only when the transform cannot fail
DEFINE FIELD a ON loose TYPE string MIGRATE EXISTING ROWS AS keep_a USING $value FALLBACK '?';
UPDATE loose:1 SET a = 'y';
```

### A populated table becoming `TYPE RELATION`

4.x refuses to make a table that holds records `TYPE RELATION` (3.x accepted it). `AlterTable` and `define_table()`
raise a plain `MigrationStatementError` carrying the server's text. Delete the records first, or keep the table
`TYPE ANY`:

```surql
DEFINE TABLE person;
DEFINE TABLE knows;
CREATE knows:1 SET since = 2020;
DEFINE TABLE OVERWRITE knows TYPE RELATION IN person OUT person;  -- refused: Cannot make `knows` TYPE RELATION
DELETE knows:1;
DEFINE TABLE OVERWRITE knows TYPE RELATION IN person OUT person;
```

## Known limitations

- `limit()` and `offset()` without `order_by()` do not give stable pages on 4.x: order explicitly.
- `RelationManager.first()` and `RelationQuerySet.first()` keep the server's order, which 4.x does not fix.
- A hand-defined element sub-field (`tags.*`) is removed by the server when its parent is retyped to a type that
  derives no element; re-define it in a `RawSQL` operation after the change.
- `INFO FOR TABLE` gains a `migrations` key (background verification failures, undeclared fields, running
  `MIGRATE EXISTING ROWS` migrations). The introspector does not read it: check it by hand after a schema change on a
  populated table.
- A nested field needs its parent defined first. The ORM only emits `<field>.*` after its array parent; check
  hand-written migrations:

  ```surql
  DEFINE TABLE profile SCHEMAFULL;
  DEFINE FIELD meta.k ON profile TYPE string;  -- refused: Define `meta` first
  DEFINE FIELD meta ON profile TYPE object;
  DEFINE FIELD meta.k ON profile TYPE string;
  ```

- `DEFINE BUCKET ... ON DATABASE` is not reported by `INFO FOR DB`, and namespace or root buckets are not
  introspected.
- A populated table switched to SCHEMAFULL, or retyped to `TYPE RELATION`, is refused or left half-applied as described
  above.
