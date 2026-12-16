# Migrations Documentation

Django-style migration system for SurrealDB schema versioning.

## Table of Contents

- [Installation](#installation)
- [Quick Start](#quick-start)
- [CLI Commands](#cli-commands)
- [Table Types](#table-types)
- [Schema Modes](#schema-modes)
- [Migration Operations](#migration-operations)
- [Writing Custom Migrations](#writing-custom-migrations)
- [Programmatic API](#programmatic-api)
- [Upgrading to SurrealDB 4](upgrading-to-surrealdb-4.md)

---

## Installation

The CLI requires the `cli` extra:

```bash
pip install surrealdb-orm[cli]
```

---

## Quick Start

### 1. Define Your Models

```python
from surreal_orm import BaseSurrealModel, SurrealConfigDict
from surreal_orm.types import TableType, SchemaMode

class User(BaseSurrealModel):
    model_config = SurrealConfigDict(
        table_name="users",
        schema_mode=SchemaMode.SCHEMAFULL,
    )

    id: str | None = None
    name: str
    email: str
    age: int = 0
```

### 2. Generate Migrations

```bash
surreal-orm makemigrations --name initial
```

This creates a migration file in `migrations/0001_initial.py`:

```python
from surreal_orm.migrations import Migration
from surreal_orm.migrations.operations import CreateTable, AddField

migration = Migration(
    name="0001_initial",
    dependencies=[],
    operations=[
        CreateTable(name="users", schema_mode="SCHEMAFULL"),
        AddField(table="users", name="name", field_type="string"),
        AddField(table="users", name="email", field_type="string"),
        AddField(table="users", name="age", field_type="int", default=0),
    ],
)
```

### 3. Apply Migrations

```bash
surreal-orm migrate --url http://localhost:8000 --namespace myns --database mydb
```

---

## CLI Commands

### makemigrations

Generate migration files from model changes.

```bash
# Generate migration with name
surreal-orm makemigrations --name add_users

# Create empty migration for manual editing
surreal-orm makemigrations --name custom_changes --empty

# Specify models module
surreal-orm makemigrations --name initial --models myapp.models
```

### migrate

Apply pending schema migrations (DDL: DEFINE TABLE, DEFINE FIELD, etc.).

```bash
# Apply all pending migrations
surreal-orm migrate --url http://localhost:8000 -n myns -d mydb

# Apply up to specific migration
surreal-orm migrate --target 0002_add_email

# Mark as applied without executing (fake)
surreal-orm migrate --fake
```

### upgrade

Apply data migrations (DML: UPDATE, record transformations).

```bash
surreal-orm upgrade --url http://localhost:8000 -n myns -d mydb
```

### rollback

Rollback migrations to a specific point.

```bash
# Rollback to specific migration (keeps that migration applied)
surreal-orm rollback 0001_initial

# Rollback all migrations
surreal-orm rollback ""
```

### status

Show migration status.

```bash
surreal-orm status --url http://localhost:8000 -n myns -d mydb
```

Output:

```text
Migration status:
------------------------------------------------------------
[X] 0001_initial (3 ops) [R-]
[ ] 0002_add_email (1 ops) [R-]
------------------------------------------------------------
Legend: [X]=applied, R=reversible, D=has data migrations
```

### sqlmigrate

Show SQL for a migration without executing.

```bash
surreal-orm sqlmigrate 0001_initial
```

Output:

```sql
DEFINE TABLE users SCHEMAFULL;
DEFINE FIELD name ON users TYPE string;
DEFINE FIELD email ON users TYPE string;
DEFINE FIELD age ON users TYPE int DEFAULT 0;
```

### shell

Interactive SurrealQL shell.

```bash
surreal-orm shell --url http://localhost:8000 -n myns -d mydb
```

---

## Table Types

Configure table behavior using `TableType`:

```python
from surreal_orm.types import TableType

class User(BaseSurrealModel):
    model_config = SurrealConfigDict(table_type=TableType.USER)
    # ...

class Order(BaseSurrealModel):
    model_config = SurrealConfigDict(table_type=TableType.STREAM)
    # ...
```

| Type     | Description              | Schema Mode         | Use Case                         |
| -------- | ------------------------ | ------------------- | -------------------------------- |
| `NORMAL` | Standard table (default) | Configurable        | General data                     |
| `USER`   | Authentication table     | Enforced SCHEMAFULL | User accounts with signup/signin |
| `STREAM` | Real-time table          | Configurable        | Live feeds, notifications        |
| `HASH`   | Lookup/cache table       | Defaults SCHEMALESS | Session data, caching            |

### USER Tables

USER tables automatically:

- Enforce SCHEMAFULL schema mode
- Generate `DEFINE ACCESS ... TYPE RECORD` for JWT authentication
- Generate a `UNIQUE` index on the identifier field (`<table>_<identifier>_unique`),
  so one identifier names one account; an existing single-field `UNIQUE` index on
  that field is kept under its own name
- Support `signup()` and `signin()` methods via `AuthenticatedUserMixin`

### STREAM Tables

STREAM tables support CHANGEFEED for real-time updates:

```python
class Notification(BaseSurrealModel):
    model_config = SurrealConfigDict(
        table_type=TableType.STREAM,
        changefeed="7d",  # Keep changes for 7 days
    )
    # ...
```

Generated SQL:

```sql
DEFINE TABLE Notification SCHEMAFULL CHANGEFEED 7d;
```

---

## Schema Modes

```python
from surreal_orm.types import SchemaMode

class StrictModel(BaseSurrealModel):
    model_config = SurrealConfigDict(schema_mode=SchemaMode.SCHEMAFULL)
    # Only defined fields allowed

class FlexibleModel(BaseSurrealModel):
    model_config = SurrealConfigDict(schema_mode=SchemaMode.SCHEMALESS)
    # Any fields allowed
```

---

## Migration Operations

### CreateTable

```python
CreateTable(
    name="users",
    schema_mode="SCHEMAFULL",  # or "SCHEMALESS"
    table_type="normal",       # normal, user, stream, hash
    changefeed="7d",           # optional
)
```

### DropTable

```python
DropTable(name="old_table")
```

### AddField

```python
AddField(
    table="users",
    name="email",
    field_type="string",
    default="user@example.com",  # optional
    assertion="is::email($value)",  # optional validation
    encrypted=False,  # True for password fields
)
```

### DropField

```python
DropField(table="users", name="old_field")
```

### AlterField

```python
AlterField(
    table="users",
    name="email",
    field_type="string",
    assertion="is::email($value)",
    # Store previous values for rollback
    previous_type="string",
    previous_assertion=None,
)
```

Generates `ALTER FIELD email ON users TYPE string ... ASSERT is::email($value) ...;`,
and the rollback the same statement over the `previous_*` values. Every clause the
ORM models (`TYPE`, `FLEXIBLE`, `VALUE`, `DEFAULT`, `ASSERT`, `READONLY`,
`REFERENCE`/`ON DELETE`, `COMMENT`) is stated each time: set when the operation
carries it, `DROP`-ped when it does not, so removing a clause from a model removes it
from the database. Anything else on the field — a field-level `PERMISSIONS` clause
set by hand, for instance — is left as the database has it (#195).

For an array or set column, SurrealDB also keeps a field per element level
(`tags.*` for `array<string>`, `n.*.*` for `array<array<int>>`). On SurrealDB 4.x,
`ALTER FIELD` on the column re-derives those levels for the new type and keeps their
`PERMISSIONS` (SurrealDB 3.x left them at the old type); nothing is derived under a
union (`array<int> | object` has no `.*`); and a new type that derives no element
(`array<any>`, an untyped `array` or `any`) **removes** the element level, a `tags.*`
defined there by hand included. The alteration is still followed by one
`ALTER FIELD IF EXISTS tags.* ON users TYPE int DROP FLEXIBLE;` per level the new type
implies, outermost first: where the server already derived the same type it changes
nothing, and `IF EXISTS` skips a level the server did not derive. `FLEXIBLE` is set on
the levels that hold an object when the column is `FLEXIBLE`.

A level whose type holds no object always gets `DROP FLEXIBLE`. `FLEXIBLE` does
nothing on such a type, but the server can leave it there — a `FLEXIBLE`
`array<object>` retyped to `array<string>` keeps `items.*` `FLEXIBLE` — and then
refuses any `TYPE` on that level that does not also drop it (`FLEXIBLE can only be
used with types containing object`). An object level keeps whatever `FLEXIBLE` it has
unless the column is `FLEXIBLE`, which sets it.

Known limitations: removing `FLEXIBLE` from an array column leaves its object element
levels `FLEXIBLE` (`items.*` still accepts undeclared keys); a `RawSQL` operation with
`ALTER FIELD items.* ON users DROP FLEXIBLE;` removes it. A `tags.*` defined by hand
(an `ASSERT` on each element, say) is removed by the server when the column is retyped
to a type that derives no element; re-define it in a `RawSQL` operation after the
change.

On a populated SCHEMAFULL table, a database at compatibility level 4 refuses an
alteration that narrows the type, whatever the rows hold: see
[Compatibility level 4](#compatibility-level-4-schemachangerefusederror).

The field must exist: altering a missing one fails the migration with
`MigrationStatementError: ... The field 'email' does not exist`. Use `AddField` to
create a field.

This holds for every pending `AlterField`, generated ones included. `makemigrations`
diffs against the live database, so a database whose fields came from
`define_table()` or from hand-written DDL, rather than from a migration, yields
`AlterField` operations for fields that no earlier migration creates. Replaying that
chain onto a fresh database (CI, a new deployment) stops at the first such
`AlterField`, and the statements applied before it stay applied: migrations are not
transactional. `DEFINE FIELD OVERWRITE` used to create the field silently at that
step. Give the chain an `AddField` that creates the field before it is altered,
preceded by a `CreateTable` if the table should be defined explicitly (for example
`SCHEMAFULL`). A `CreateTable` alone defines no field.

Neither form of `DEFINE FIELD` works here. A plain `DEFINE FIELD` over an existing
field is rejected (`The field 'email' already exists`) and leaves the definition
untouched (#162); `DEFINE FIELD OVERWRITE` replaces the whole definition, which
resets every clause the ORM does not model to its default — field permissions
included (#195).

`AddField` deliberately keeps the plain `DEFINE FIELD` — adding a field that already
exists is a genuine conflict, and the migration author should see it fail.
`Model.define_table()` applies a model's whole schema and must be callable twice, so
it emits `DEFINE FIELD IF NOT EXISTS` followed by the same `ALTER FIELD` for each
field.

### CreateIndex

```python
CreateIndex(
    table="users",
    name="email_unique",
    fields=["email"],
    unique=True,
)
```

One index kind per `CreateIndex`: `unique=True`, `search_analyzer=...` (FULLTEXT) or
`hnsw=True`. SurrealDB 4.x refuses a `DEFINE INDEX` that combines two of them (3.3
accepted it and silently kept one kind, so a `unique=True, search_analyzer=...` index
was not unique). Such an operation can be built, imported and rolled back (its
`backwards()` is `REMOVE INDEX`), but `forwards()` and `show_sql()` raise `ValueError`,
and `migrate()` raises it before sending any statement of any pending migration.
Define one index per kind:

```python
CreateIndex(table="post", name="title_unique", fields=["title"], unique=True)
CreateIndex(table="post", name="title_search", fields=["title"], search_analyzer="english", bm25=True)
```

### DropIndex

```python
DropIndex(table="users", name="old_index")
```

### DefineBucket / AlterBucket / RemoveBucket

```python
DefineBucket("avatars", backend="memory", permissions="$action INSIDE ['get', 'head']")
# DEFINE BUCKET avatars BACKEND 'memory' PERMISSIONS WHERE $action INSIDE ['get', 'head'];
DefineBucket("shared")
# DEFINE BUCKET shared BACKEND 'global://';
```

File storage is stable on SurrealDB 4.x and needs no server flag. SurrealDB 4.x
requires a `BACKEND`: `backend=None` is the server's global bucket, rendered
`BACKEND 'global://'`, which the server refuses (`No global bucket has been
configured`) unless it was started with `SURREAL_GLOBAL_BUCKET`. A bucket defined
without `permissions` is readable and writable by every record user (`PERMISSIONS
FULL`). `RemoveBucket` is irreversible, so `makemigrations` holds it back without
`--drop-missing`.

### DefineAccess

```python
DefineAccess(
    name="user_auth",
    table="User",
    signup_fields={
        "email": "$email",
        "password": "crypto::argon2::generate($password)",
        "name": "$name",
    },
    signin_where="email = $email AND crypto::argon2::compare(password, $password)",
    duration_token="15m",
    duration_session="12h",
)
```

### RemoveAccess

```python
RemoveAccess(name="user_auth")
```

### DataMigration

For record transformations:

```python
DataMigration(
    forwards="""
        UPDATE User SET full_name = string::concat(first_name, ' ', last_name);
    """,
    backwards="""
        UPDATE User SET first_name = string::split(full_name, ' ')[0];
    """,
)
```

### RawSQL

For custom SQL:

```python
RawSQL(
    sql="DEFINE EVENT user_created ON User WHEN $event = 'CREATE' THEN ...;",
    reverse_sql="REMOVE EVENT user_created ON User;",
)
```

---

## Writing Custom Migrations

Create an empty migration:

```bash
surreal-orm makemigrations --name custom_changes --empty
```

Edit the generated file:

```python
from surreal_orm.migrations import Migration
from surreal_orm.migrations.operations import RawSQL, DataMigration

migration = Migration(
    name="0003_custom_changes",
    dependencies=["0002_add_email"],
    operations=[
        # Add custom index
        RawSQL(
            sql="DEFINE INDEX user_email_idx ON User FIELDS email UNIQUE;",
            reverse_sql="REMOVE INDEX user_email_idx ON User;",
        ),

        # Migrate data
        DataMigration(
            forwards="UPDATE User SET verified = false WHERE verified IS NONE;",
            backwards=None,  # Irreversible
        ),
    ],
)
```

---

## Programmatic API

### Generate Migrations Programmatically

```python
from pathlib import Path
from surreal_orm.migrations.generator import MigrationGenerator
from surreal_orm.migrations.operations import CreateTable, AddField

generator = MigrationGenerator(Path("migrations"))

filepath = generator.generate(
    name="add_products",
    operations=[
        CreateTable(name="products", schema_mode="SCHEMAFULL"),
        AddField(table="products", name="name", field_type="string"),
        AddField(table="products", name="price", field_type="float"),
    ],
    dependencies=["0001_initial"],
)

print(f"Generated: {filepath}")
```

### Execute Migrations Programmatically

```python
from pathlib import Path
from surreal_orm import SurrealDBConnectionManager
from surreal_orm.migrations.executor import MigrationExecutor

# Setup connection
SurrealDBConnectionManager.set_connection(
    url="http://localhost:8000",
    user="root",
    password="root",
    namespace="myns",
    database="mydb",
)

async def run_migrations():
    executor = MigrationExecutor(Path("migrations"))

    # Apply all pending
    applied = await executor.migrate()
    print(f"Applied: {applied}")

    # Check status
    status = await executor.get_migration_status()
    for name, info in status.items():
        print(f"{name}: {'applied' if info['applied'] else 'pending'}")

import asyncio
asyncio.run(run_migrations())
```

### Handling Failed Statements

`client.query()` only raises on an RPC-level failure. A statement SurrealDB
*rejects* comes back inside a perfectly successful RPC, carrying `status: ERR`
per statement. The executor inspects every statement and raises
`MigrationStatementError` when one failed, so a migration can no longer report
success while having changed nothing (#162):

```python
from surreal_orm.migrations import MigrationExecutor, MigrationStatementError

try:
    await MigrationExecutor(Path("migrations")).migrate()
except MigrationStatementError as exc:
    # The rejected statement and its SQL are in the message.
    print(f"Migration aborted: {exc}")
```

This covers `migrate()`, `rollback()` and `upgrade()`, including the SQL inside
`DataMigration` and `RawSQL` bodies.

> **Migrations are not wrapped in a transaction.** When a statement fails
> mid-migration, the operations already executed stay applied and the migration
> is *not* recorded, so the next `migrate()` replays it from the start. Write
> operations that tolerate a replay, or repair the schema by hand before
> re-running.

### Compatibility level 4: `SchemaChangeRefusedError`

A database created by SurrealDB 4.x is at **compatibility level 4** (one upgraded
from 3.x stays at level 3 until `ALTER DATABASE COMPATIBILITY 4`). On a SCHEMAFULL
table that has rows, level 4 refuses a field change whose new definition does not
accept every value the old one did (a narrower type, the rollback of a widening), or
whose type does not accept NONE (a new required field, even with a `DEFAULT`). The
server compares the two definitions and never reads the stored values, so the change
is refused even when every row would fit. An empty table, a SCHEMALESS table, a
widening and an `option<...>` field are accepted.

The executor (`migrate()`, `rollback()`, data migrations) and `Model.define_table()`
raise `SchemaChangeRefusedError` for that refusal, a `MigrationStatementError`
subclass:

```python
from surreal_orm.migrations import MigrationExecutor, SchemaChangeRefusedError

try:
    await MigrationExecutor(Path("migrations")).migrate()
except SchemaChangeRefusedError as exc:
    print(exc.table, exc.field, exc.level, exc.reason)  # book tags 4 narrowing
```

| Attribute | Value |
| --- | --- |
| `table` | the table the server named (its raw name) |
| `field` | the field, read back from SurrealQL (`"a-b"`, `"meta.k"`, `"tags.*"`) |
| `level` | the database's compatibility level |
| `reason` | `"narrowing"`, `"requires_value"` or `"other"` |
| `server_message` | the server's text, unchanged |

The message ends with the remedy: add `MIGRATE EXISTING ROWS` to the field definition
in a `RawSQL` operation (until the `MigrateExistingRows` operation ships in 0.41.0),
or apply the change to an empty table. `define_table()` cannot add it, so its message
says to apply the change through a migration. The error pickles and copies with its
attributes.

`DatabaseIntrospector().introspect()` reads the level into
`SchemaState.compatibility` (`4`, `3`, or `None` when the state was not read from a
database); it takes no part in equality or `diff()`.

Two table changes behave differently on a populated table at level 4:

- **SCHEMALESS → SCHEMAFULL.** The diff emits the `AlterTable` before the
  `AddField`s, and `define_table()` sends the table first. The switch is accepted,
  then each required field is refused (`reason="requires_value"`), which leaves the
  table SCHEMAFULL **without** those fields: writes that set them fail with `Found
  field '<field>', but no such field exists`. Define the fields before the switch, or
  add them with `MIGRATE EXISTING ROWS ... FALLBACK`, in a `RawSQL` operation.
- **To `TYPE RELATION`.** A table holding records cannot become `TYPE RELATION`
  (`Cannot make <table> TYPE RELATION: it holds ...`); this is a plain
  `MigrationStatementError`. Delete the records first, or keep the table `TYPE ANY`.

The [upgrade guide](upgrading-to-surrealdb-4.md) has the SurrealQL of both ways
through, measured on SurrealDB 4.0.1.

### Introspect Models

```python
from surreal_orm.migrations.introspector import introspect_models, ModelIntrospector

# Introspect all registered models
state = introspect_models()

for table_name, table in state.tables.items():
    print(f"Table: {table_name}")
    print(f"  Schema: {table.schema_mode}")
    print(f"  Type: {table.table_type}")
    for field_name, field in table.fields.items():
        print(f"  Field: {field_name} ({field.field_type})")
```

---

## Environment Variables

The CLI supports environment variables:

| Variable            | Description   |
| ------------------- | ------------- |
| `SURREAL_URL`       | SurrealDB URL |
| `SURREAL_NAMESPACE` | Namespace     |
| `SURREAL_DATABASE`  | Database      |
| `SURREAL_USER`      | Username      |
| `SURREAL_PASSWORD`  | Password      |

Example:

```bash
export SURREAL_URL=http://localhost:8000
export SURREAL_NAMESPACE=myns
export SURREAL_DATABASE=mydb
export SURREAL_USER=root
export SURREAL_PASSWORD=root

surreal-orm migrate  # Uses env vars
```

---

## Best Practices

1. **Always review generated migrations** before applying
2. **Test migrations** on a staging database first
3. **Use `--fake`** for manual schema changes already applied
4. **Keep migrations small** - one logical change per migration
5. **Use `DataMigration`** for record transformations, not schema changes
6. **Back up your database** before running migrations in production
