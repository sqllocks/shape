# SQL Server, Azure SQL and Fabric SQL (`shape-sqlserver`)

Status: experimental.

## Run the local examples

The examples below use disposable local files from this checkout. The [example test environment](../contributing/EXAMPLES.md) sets `SHAPE_DOCS_REPO`, installs core and plugins from source, and prepares local services. Run each page in its own empty directory, in the order shown. Complete output appears beneath each command. Elapsed times, temporary paths, job IDs and generated signing keys vary; the harness validates those runtime fields and compares the remaining output exactly.

<!-- example: 999 -->

```bash {.runnable-reference}
python "$SHAPE_DOCS_REPO/scripts/docs_example_setup.py" sqlserver
```

??? info "Output (exit 0)"

    ```text {.expected}
    Prepared local fixtures for sqlserver
    ```


`sqllocks-shape-sqlserver` profiles a relational database and reads its tables. It talks to
SQL Server 2016 and later, Azure SQL Database, Azure SQL Managed Instance, Fabric Warehouse and
Fabric SQL database through `pyodbc`.

## Install

Use [the tested starters](../TUTORIAL.md) for local commands and complete output.

[Run this example](#local-example-0).


`pyodbc` needs the **Microsoft ODBC Driver 18 for SQL Server** (and unixODBC on Linux).
Nothing is imported until a connection is opened, so `shape plugins doctor` is clean without
them. `shape plugins list` shows `shape.sources:mssql` and `shape.commands:profile-db`.

## Profile a database

Use [the tested starters](../TUTORIAL.md) for local commands and complete output.

<!-- example: 1 -->

**Needs a Fabric account. Not run in CI.**

Recorded by a manual `workflow_dispatch` run against the Fabric test workspace; the angle-bracket values stand for that tenant's identifiers.

```bash
shape profile-db --server myserver.database.windows.net --database shop \
    --schema dbo --sample-rows 1000 -o shop.shape --json shop-summary.json
```

??? info "Output (exit 0)"

    ```text {.expected}
    {"written": "shop.shape", "shape_content_id": "5226585e9359764bb7571869ddf5b34e3e2fcd3b7ef620505f513fe7487262fa", "tables": 7, "relationships": 5}
    ```

Evidence: [run 38337418136, ubuntu-latest, `de4c1fb12885`](../evidence/transcripts/docs-transcripts-38337418136-de4c1fb12885-ubuntu-latest-profile-db-warehouse.json).


| Option | Meaning |
|---|---|
| `--connection-string ODBC` | A full ODBC connection string, or set `SHAPE_SQLSERVER_CONNECTION_STRING` (keeps secrets out of shell history). |
| `--server`, `--database` | Build the connection string for you (encrypted, certificate validated). |
| `--auth` | `cli` (default): the Azure CLI's signed-in account. `msi`: managed identity or the default Azure credential chain. `spn`: service principal (`--tenant-id`, `--client-id`, secret in `SHAPE_SQLSERVER_CLIENT_SECRET` or `--client-secret`). `fabric`: the token of the running Fabric notebook. `sql`: the login in the connection string. |
| `--schema` | Schema to profile (default `dbo`). |
| `--tables A,B` | Only these tables. A name the schema does not have, or a schema with no tables, is an error (exit 2) that lists the schema's tables, never an empty profile. |
| `--sample-rows N` | Rows sampled per table (default 1000). `0` profiles the catalog only. |
| `-o OUT.shape`, `--json SUMMARY.json` | Where to write the profile and its summary. |

Exit codes: `0` done; `2` bad input or a failed connection (the message never contains the
password or token).

From Python:

```python
import shape
from shape_sqlserver import Credentials, profile_database

prof = profile_database(
    "Driver={ODBC Driver 18 for SQL Server};Server=...;Database=shop",
    credentials=Credentials("cli"),
    schema="dbo",
    sample_rows=1000,
)
shape.save(prof, "shop.shape")
```

`profile_database(connection=conn)` reuses an open connection and leaves it open (for example
the one a Fabric user data function hands you).

### What is exact and what is sampled

- **Exact, from the catalog:** the tables, columns and SQL types, declared primary keys
  (including composite ones), declared foreign keys, and the row count of every table.
- **Sampled:** per column, `null_count`, `cardinality`, the enumeration of low-cardinality text
  and boolean columns (with observed frequencies), and for numeric columns `min_value`,
  `max_value`, `mean` and `std`.

#### Which rows are sampled

`--sample-rows n` (default 1000) reads **n rows spread over the whole table**, not the first n.
A table stored in an order (by date, say, or by an identity key) is therefore not sampled from
its start. The choice is deterministic: the same data gives the same rows on every run.

- A table with no more than n rows is read whole (`SELECT TOP n *`).
- A larger table is read with
  `SELECT TOP n * FROM t ORDER BY (CAST(CHECKSUM(<key>) AS bigint) * 1327217885) % 2147483647, <key>`.
  `<key>` is the declared primary key. A table with no declared key (a heap, a Fabric
  warehouse) hashes every column the server can hash (not `text`, `ntext`, `image`, `xml`,
  spatial, `hierarchyid` or `sql_variant`), so duplicate key values do not cluster the sample.
  `CHECKSUM` alone would not do: for an integer it returns the integer, so the order would still
  be the key order and the sample the lowest keys. The multiplication scrambles it, so
  consecutive keys land far apart in the order and the n smallest are spread evenly over the
  table. Hash collisions are settled by the key; on a heap two different rows with the same
  hash at the cut-off could in principle be picked differently from run to run, which is
  vanishingly rare.
- **Cost.** The sampling query scans the table and uses a top-n sort. The reader constructs
  the query with `CHECKSUM`, `CAST`, `ORDER BY` and `TOP`. If the server rejects it, the reader
  falls back to the first n rows, logs a warning and records the sampling method.
  The container measurement creates a disposable 100,000-row table and records the adapter's first-row and checksum-spread queries for 1,000 rows, including the exact SQL and returned row counts. Three raw timings for each query apply only to the labelled runner and data.

<!-- owner-example: sql-sampling-measurement -->

```bash {.runnable-owner}
python "$SHAPE_DOCS_REPO/scripts/docs_owner_measurements.py" sqlserver
```

Evidence: [run 38273696299, ubuntu-latest, `7e0aa725e228`](../evidence/transcripts/docs-transcripts-38273696299-7e0aa725e228-ubuntu-latest-sql-sampling-measurement.json).
- Other ways were rejected: `TABLESAMPLE` samples whole pages, so a table of few pages is
  sampled coarsely and the rows depend on page layout rather than on the data alone;
  `ORDER BY NEWID()` is not repeatable. There is no seed: the rows follow from the data alone.

The profile says how it was sampled: every table has `sampled_rows` (the rows read, the smaller
of n and the table; `0` for `--sample-rows 0` or a table that could not be read) and
`sample_method` (`all rows`, `checksum spread`, `first rows (fallback)` or `none`), and the
dataset has a `sampling` entry (`method`, `requested_rows` and a note naming the fields that
describe the sample). `row_count` stays the catalog's count of the whole table. A table that
cannot be read (no `SELECT` permission) still gets its catalog profile.

#### Ratios describe the sample, and may be unknown

- `null_rate = sampled nulls / sampled rows`, `cardinality_ratio = sampled distinct values /
  sampled rows`.
- **An enumeration** (`is_enum`, with `enum_values`) is a column with at most 50 distinct values,
  or distinct values under 5% of the sampled rows, whose values also repeat: distinct values are
  at most half of the sampled non-null values, and a unique column never is one. A tiny table of
  distinct text, a key and free text are therefore not enumerations; the same rule as the core
  profiler.
- **No sampled rows means unknown, not zero.** For a column with no sampled row
  (`--sample-rows 0`, an empty table, a table that could not be read) `null_rate`,
  `cardinality_ratio` and `is_unique` are `null`, not `0.0`/`false`. Saving, loading, the HTML
  report, `summary()`, `shape.check` (a `unique` or `max_null_rate` rule it cannot judge is not
  a violation) and `shape.diff` (a rate it cannot compare is skipped) all accept `null`.
- **`is_unique` is null-aware:** the column is unique among its **non-null** sampled values
  (distinct values / non-null values above 0.99). One value proves nothing, so with fewer than 2
  non-null sampled values it is `null` (unknown): a 1-row sample no longer calls every column
  unique. It still says nothing about rows that were not read; raise `--sample-rows` to the
  table size to cover the whole table.
- Distribution fitting, patterns and quantiles are not computed here (those fields are null).

### Keys without declarations

A Fabric warehouse enforces no primary or foreign keys.

**Primary keys.** A table that declares none gets a guessed key, only when the guess is
plausible: a column that is not a foreign key (declared, shown by the data or suggested by its
name) and whose sampled rows show no null and no repeated value (with no sampled rows nothing
rules it out). Of those, the identity column wins, then a column named `id` or like the table:
`<table>_id`, `<table>_key`, and the same with the table's singular (`orders` gives `order_id`).
(`<table>` is the table's name without a leading `dim` or `fact`, so `dimcustomer` gives
`customer`; `dim` or `fact` elsewhere in a name is part of the name, and the whole name counts
too, so `factory` keeps `factory_id`.) **Otherwise the table has
no primary key** (`primary_key` is empty): an arbitrary column ending in `id` would only look
authoritative.

**Foreign keys.** Every link carries its evidence, `declared`, `data` or `name`: in each
relationship's `evidence` and in the child column's `fk_evidence` (null on a column that is no
foreign key). The evidence is applied in this order:

1. **Declared** in the schema. These stay authoritative for the columns they cover and are
   never replaced or changed by inference.
2. **The sampled data.** Profiling the sampled tables together reports a `*_id` column whose
   values (nearly) all exist in the key of the table it is named after
   (`orders.customer_id` into `customer`).
3. **Column names**, for every column the first two left unlinked: a column whose name ends in a
   whole `id` or `key` word is linked to the table of the stem, or its `dim` form
   (`orders.customer_id` to `customer` or `dimcustomer`), even when the sample is empty or shows
   no match.

Inference runs beside declared keys: undeclared `*_id` columns in a schema that declares some
foreign keys are still linked, and say so (`evidence`). A column the data links keeps the data's
link; a name never replaces it. Every link is listed in `relationships` (declared ones first,
then data, then names), in the table's `detected_fks`, and marks its column with
`is_foreign_key` and `fk_ref_table`, exactly as a declared key does.

**What counts as a name.** `id` and `key` match only as a whole word of the column name,
split at `_` and at CamelCase boundaries: `customer_id`, `CustomerId`, `customerID`,
`customer_key` and `CustomerKey` give the stem `customer`; `paid`, `valid`, `monkey` and
`identity` do not match. A name written entirely in one case with no separator (`customerid`)
has no word boundary to split at, so it is not matched: declare the key, or use `_` or
CamelCase.

### Time ranges and zoned text

Database profiling uses SQL's declared column types. A time bucket such as `18:00-18:59`
stays text. If sampled text contains a zoned timestamp that the relationship inference cannot
model, that column receives a `profiling_note`; its SQL type and sampled statistics are kept,
and other columns and tables are still profiled. Unrelated catalog, permission and profiling
errors remain failures. Ordinary file/DataFrame profiling still requires zoned text to be
converted to a timestamp explicitly.

See [Time zones and dateless text](../PROFILING_NOTES.md#time-zones-and-dateless-text).

## Read a table

`mssql://` is a `shape.sources` plugin: one table as Arrow record batches.

```python
from shape_sqlserver import SqlServerSource

src = SqlServerSource()
uri = "mssql://myserver.database.windows.net/shop?schema=dbo&table=orders"
schema = src.schema(uri, auth="cli")
for batch in src.read(uri, auth="cli", batch_size=65536):
    ...
```

The URI never carries a secret. Options: `connection` (an open connection, left open),
`connection_string`, `auth` or `credentials`, `token`, `user` and `password` (a SQL login),
`trust_server_certificate`, `batch_size`. A table with a primary key is read in key order, so
reading twice gives the same data. `datetimeoffset` arrives as UTC timestamps, `money` and
`decimal` as `decimal128`, `uniqueidentifier` as text. A column of a user-defined alias type
(`CREATE TYPE Amount FROM decimal(10, 2)`) is read and profiled as its base system type.

### Fabric Lakehouse SQL analytics endpoint

Copy the endpoint hostname from Fabric and use the Lakehouse name as the database in
`mssql://<endpoint>.datawarehouse.fabric.microsoft.com/<lakehouse>?schema=dbo&table=T`.
This source reads the table and its catalog metadata. The Lakehouse SQL analytics endpoint
is read-only for table data.

```python
from shape_sqlserver import SqlServerSource

uri = "mssql://<endpoint>.datawarehouse.fabric.microsoft.com/<lakehouse>?schema=dbo&table=T"
source_options = {"auth": "token", "token": "env://SHAPE_SQL_ACCESS_TOKEN"}
schema = SqlServerSource().schema(uri, **source_options)
```

Use a Microsoft Entra token issued for Azure SQL (`https://database.windows.net/`). A modeler
can also set `source_options["token"]` to a bearer it already holds in memory. Keep the value
in source options. The ODBC driver receives it as a connection attribute. If the token is
invalid or expired, supply a fresh one. Alternatively, use `auth="cli"` after `az login`,
or `auth="spn"` with the `tenant_id`, `client_id`, and `client_secret` source options.

**Needs a Fabric account. Not run in CI.** To run the live catalog read, set
`SHAPE_LIVE_FABRIC_SQL_ENDPOINT_URI` to your table URI and `SHAPE_LIVE_FABRIC_SQL_TOKEN` to
an Azure SQL access token in the environment, then run
`uv run --locked pytest -m live plugins/shape-sqlserver/tests/test_live_fabric_endpoint.py`.

## Time limits

`shape profile-db` connects with a 30-second login timeout (`timeout=30`) and sets no limit on a
statement's run time. `SHAPE_SQL_QUERY_TIMEOUT` (default 900 seconds) and
`SHAPE_WAREHOUSE_INSERT_SECONDS` (default 600 seconds) belong to the Fabric writers and do **not**
apply to `profile-db`; see [fabric-writers.md](fabric-writers.md#time-limits).

A Fabric portal connection string (`Data Source=...;Initial Catalog=...`) is accepted: the plugin
turns it into an ODBC string with `Driver={ODBC Driver 18 for SQL Server}`. An ODBC string, with
or without `Driver=`, or a DSN passes through unchanged.

## For plugin authors

`shape_sqlserver.sql` and `shape_sqlserver.auth` are meant to be shared (the Fabric plugin
uses them): `quote_ident` and `qualified_name` (always quote identifiers; `]` is doubled),
`build_connection_string`, `redact_connection_string` (use it on anything shown to a user),
the catalog queries, `sql_type_to_dtype` and `sql_type_to_arrow`, `Credentials`, `connect` and
`access_token`. `shape_sqlserver.testing` has an in-memory `FakeConnection` that answers the
catalog queries and the sample reads, with deterministic databases (`scenario("retail")`),
so contract tests need no server.

## Testing

- Contract tests (`pytest -m "not emulator and not live"`) run everything against the
  in-memory server.
- `pytest -m emulator plugins/shape-sqlserver/tests` runs against a real SQL Server 2022
  (`docker compose -f ci/emulators/docker-compose.yml up -d --wait mssql`, with
  `msodbcsql18` installed). CI runs it nightly.


## Complete local run

Run these commands in order after preparing the fixtures above.

<a id="local-example-0"></a>

### Example 1

<!-- example: 0 -->

```bash {.runnable-reference}
pip install --quiet --no-deps --no-build-isolation -e "$SHAPE_DOCS_REPO/plugins/shape-sqlserver"
```

??? info "Output (exit 0)"

    ```text {.expected}
    (no output)
    ```
