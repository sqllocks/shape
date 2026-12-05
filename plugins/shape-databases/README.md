# sqllocks-shape-databases

Shape plugin: write generated tables straight into a running database, or a local DuckDB file
(`shape.sinks`), and stream PostgreSQL/MySQL tables (`shape.sources`). Five sinks live here.
`postgres` and `mysql` match the built-in `sql` script sink for scalar columns (same quoting
and scalar type map); native nested columns use the database types below. `snowflake` and `databricks`
have their own type maps (see [Snowflake](#snowflake) and [Databricks](#databricks)); `duckdb`
writes Arrow batches into a DuckDB file:

| sink | URI | how rows are sent |
|---|---|---|
| `postgres` | `postgresql://user@host:5432/db?sslmode=require` (also `postgres://`) | `COPY ... FROM STDIN` (psycopg 3) |
| `mysql` | `mysql://user@host:3306/db?ssl_ca=/path/ca.pem` | batched multi-row `INSERT` through bound parameters (PyMySQL) |
| `snowflake` | `snowflake://user@account/database/schema?warehouse=WH&role=ROLE` | Parquet files `PUT` to the table stage, then one `COPY INTO` |
| `databricks` | `databricks://host/http_path?catalog=CAT&schema=SCH` | batched multi-row `INSERT` with bound parameters into Delta tables |
| `duckdb` | `duckdb:///PATH.duckdb[?schema=main]` | Arrow batches scanned by DuckDB directly, `INSERT ... SELECT` (DuckDB) |

```
pip install 'sqllocks-shape[postgres]'                      # psycopg 3
pip install 'sqllocks-shape[mysql]'                         # PyMySQL
pip install 'sqllocks-shape[databases]'                     # both
pip install 'sqllocks-shape[duckdb]'                        # DuckDB
pip install 'sqllocks-shape-databases[snowflake]'           # snowflake-connector-python
pip install 'sqllocks-shape-databases[databricks]'          # databricks-sql-connector
```

The client libraries are extras of this distribution and are imported only when a connection
is opened, so core and the rest of Shape never carry them (the Snowflake and Databricks drivers
are extras of this plugin only, not of core). A sink without its driver fails with the
`pip install` line above, exit 2 on the command line.

## Generated constraints and reruns

`shape generate` defaults to `--sql-constraints keys`; `all` adds supported structured
CHECK and literal DEFAULT clauses, and `none` (also `keep`) omits derived declarations.
Use `--contract FILE` for JSON/YAML contract declarations. The core generation path
prepares all tables before loading parents and then children. DuckDB is the dialect
exception: it creates foreign keys inline, with parent tables created first.

PostgreSQL, MySQL and DuckDB enforce foreign keys, UNIQUE and CHECK constraints and
support literal defaults. Snowflake foreign/unique keys are informational, with DEFAULT
but no CHECK support. Databricks Unity Catalog keys are informational; CHECK uses
`ALTER TABLE`, while UNIQUE and DEFAULT are unsupported. Unsupported declarations are
reported as warnings and SQL-script notes rather than silently omitted.

Python sink options accept `foreign_keys` entries with `name`, `columns`, `ref_table`
and `ref_columns`; `unique` is a list of column lists; `checks` contains named structured
`expression` objects; `defaults` maps columns to literal values. CHECK expressions use
the allowlisted comparison, conjunction, membership and null-test operations, never raw
SQL. Identifiers are quoted and inserted values remain parameters.

Existing-table writes verify requested catalog declarations before mutation. PostgreSQL
and MySQL CHECK/DEFAULT verification requires temporary-table creation permission.
All-owned datasets can rerun with coordinated transactional `truncate` on PostgreSQL
and MySQL; PostgreSQL also supports coordinated `replace`. A late failure restores the
old dataset. MySQL replacement DDL cannot provide that rollback guarantee and is
refused with the foreign-key name. DuckDB referenced-table reruns, external incoming
references and incompatible chunk commits are likewise refused when enforcement cannot
be preserved. Unrelated writes keep their existing transaction and committed-row rules.
See [the destination guide](../../docs/SINKS.md#generated-sql-constraints).

## Cloud sources

The `shape.sources` entries `snowflake` and `databricks` read tables and profile schema
catalogs. Use the sink URI with `table=T` for one table; omit `table` for a schema profile:

- `snowflake://USER@ACCOUNT/DATABASE/SCHEMA?table=T&warehouse=WH&role=R`
- `databricks://HOST/sql/1.0/warehouses/ID?catalog=C&schema=S&table=T`

`schema(uri)` returns the declared Arrow schema. `read(uri, batch_size=65536)` uses the
connector's `fetch_arrow_batches` (Snowflake) or `fetchmany_arrow` (Databricks). Output
batches respect the requested row bound, and Databricks fetches at most that many rows
per call. Snowflake connections request exact Arrow decimals.
`profile_database(uri, sample_rows=1000, tables=[...])`
reads catalog keys/counts and bounded distributions; `sample_rows=0` reads only catalogs.
`shape profile --sample-rows N --tables A,B` and the bridge `profile` command use this path.
Snowflake profiles record the warehouse the session actually used in provenance.

| Catalog type | Arrow type |
|---|---|
| Snowflake `NUMBER(p,0)` | `int8` for p≤2, `int16` for p≤4, `int32` for p≤9, `int64` for p≤18, else `decimal128(p,0)` |
| Snowflake scaled `NUMBER(p,s)`; Databricks `DECIMAL(p,s)` | `decimal128(p,s)` |
| Snowflake `FLOAT` | `float64` |
| Databricks `TINYINT` / `SMALLINT` / `INT` / `BIGINT` | `int8` / `int16` / `int32` / `int64` |
| Snowflake `TIMESTAMP_NTZ`; Databricks `TIMESTAMP_NTZ` | zone-less `timestamp(us)` |
| Snowflake `TIMESTAMP_TZ` / `TIMESTAMP_LTZ`; Databricks `TIMESTAMP` | `timestamp(us, tz=UTC)` |
| `DATE` / `TIME` / `BOOLEAN` / `BINARY` | `date32` / `time64(us)` / `bool` / `binary` |
| Snowflake `VARIANT` / `ARRAY` / `OBJECT` | JSON text (`string`) |
| Databricks `ARRAY` / `STRUCT` / `MAP` | recursive native Arrow types from `full_data_type` |

Catalog nullability and declared primary/foreign keys are retained. Relationships carry
`evidence: "declared"`, including Snowflake's informational keys. Catalog population row
counts, `sampled_rows`, `sample_method` and `sampling` identify which statistics describe the
bounded `TABLESAMPLE` distribution. Databricks population counts require table statistics
from `DESCRIBE TABLE EXTENDED`; missing statistics fail with an instruction to ask the table
owner to collect them. Shape does not collect or modify them.

Reads use the same password/key-pair or token/OAuth rules as the corresponding sink.
Credentials in a URI, unknown options, invalid identifiers and invalid sample/batch bounds
are refused before connection. Profiles and errors exclude sign-in material. Drivers are
optional and load only when connecting. Databricks sources support SQL warehouses.
Offline catalogs and Arrow fixtures test reads; live read validation remains pending Owner
account settings. Existing write receipts do not validate source reads.

## TLS by default

Like the SQL Server sink (`Encrypt=yes`), these sinks verify TLS for a host that is not loopback:

- PostgreSQL uses `sslmode=verify-full`. Point `sslrootcert` at your CA file when the system store
  does not hold it.
- MySQL uses TLS with certificate and host name verification: the system CA store, or `ssl_ca`.

`localhost`, `127.0.0.0/8`, `::1` and Unix sockets keep the driver's defaults, so local and emulator
use is unchanged. Opt out only in the URI: `sslmode=disable` (or `prefer`) for PostgreSQL;
`ssl=false` or `ssl-mode=DISABLED` for MySQL. Setting `sslmode` yourself, or MySQL's
`ssl_verify_cert` / `ssl_verify_identity`, is taken as given. A TLS failure raises an error that
names the host and the opt-out.

## Writing

```python
from shape_databases import PostgresSink

PostgresSink().write(
    "postgresql://shape@db.example:5432/shape?sslmode=verify-full",
    "customer",
    batches,  # an iterable of pyarrow RecordBatches
    write_mode="create",
    commit_rows=50_000,
)
```

Batches are consumed one at a time and rows go straight to the server, so memory does not grow
with the length of the stream.

| option | meaning |
|---|---|
| `write_mode` | `create` (default: create the table, an existing table is an error and is never touched), `append` (add rows, create if missing), `truncate` (empty then add, create if missing), `replace` (drop and create again) |
| `schema_name` | PostgreSQL schema / MySQL database to write into (created when missing) |
| `table_prefix` | text put in front of the table name |
| `batch_size` | rows converted per step (default 5000); for MySQL, rows per `INSERT` |
| `commit_rows` | commit every N rows so readers see rows while a stream runs (see below) |
| `columns`, `primary_key`, `schema` | as for the `sql` sink: per-column `{type, nullable, max_length, precision, scale}`, key columns, and the Arrow schema for creating an empty table from no batches |
| `password`, `credential`, `token_scope` | see Credentials |

**Historical behavior before W9-03.** The following paragraph records the former
writer; use [SQL type fidelity on write](#sql-type-fidelity-on-write) for current types.

A missing table is created from the Arrow schema with the `sql` sink's types (`BIGINT`,
`VARCHAR(n)`, `NUMERIC`/`DECIMAL`, `TIMESTAMP`/`DATETIME(6)`, `BOOLEAN`/`TINYINT(1)`, `BYTEA`/`LONGBLOB`,
...). String columns are sized to the first batch (at least 255); more than 4000 characters, and
nested values with explicit `nested=json`, become `TEXT` / `LONGTEXT`. A later, longer
value fails the write instead of being truncated. Timestamps with a zone are stored as UTC.

All names (table, schema, columns) are checked and quoted: a hostile name stays one identifier,
a name the database would truncate (more than 63 bytes in PostgreSQL, 64 characters in MySQL) or
misread is refused before any connection is made. Values are never part of a statement.

### Transactions

* PostgreSQL: by default the table, a `replace`'s drop and all rows are **one transaction**: a
  failure leaves the database as it was. With `commit_rows=N` each N rows are one `COPY` and one
  commit, and the table is committed before the first rows.
* MySQL commits implicitly at DDL, so creation cannot be rolled back with the rows: by default
  the rows are one transaction and a table this call created is dropped again on failure
  (`replace` has already dropped the old table, `truncate` has already emptied it). `commit_rows`
  commits every N rows.
* With `commit_rows`, a failure rolls back only the uncommitted rows. The committed rows stay, and
  `WriteError.rows_committed` says how many.
* MySQL cannot store NaN or infinity: they are written as NULL (as the script dialect does).
* `LOAD DATA LOCAL INFILE` is deliberately not used: servers often disable it and enabling it on
  the client allows server-driven file reads.

## Snowflake

```
shape generate retail --to 'snowflake://loader@myorg-myaccount/SHAPE_DB/PUBLIC?warehouse=WH&role=LOADER' \
  --sink-config snowflake.private_key=file:///home/me/.snowflake/rsa_key.p8
```

URI: `snowflake://<user>@<account>/<database>/<schema>?warehouse=WH&role=ROLE`. The account is
the account identifier (`org-account`, or `locator.region`); `schema` may be left out, `warehouse`
and `role` are optional. `schema_name` (an option) writes to another schema of the database.

**How rows go in.** Each table is cut into Parquet files of at most `chunk_rows` rows (default
1,000,000) in a private temporary folder; every file is uploaded with `PUT` to the table's own
internal stage (`@%"TABLE"`), and then one statement loads them all:

```
COPY INTO "TABLE" FROM @%"TABLE" FILE_FORMAT = (TYPE = PARQUET)
    MATCH_BY_COLUMN_NAME = CASE_SENSITIVE PURGE = TRUE
```

The number of rows `COPY INTO` reports as loaded must equal the number staged, or the write fails
(and a table this call created is dropped, a load into an existing table rolled back). The staged
files are removed with `REMOVE` after the load, also when a step fails (a `REMOVE` that fails is a
`RuntimeWarning`, never a second error), and the local files are removed in every case. The stage is
the table's: files left by another process in it would be loaded too, and the row count check
fails the write rather than let them in silently.

**Names.** Tables, schemas and columns are created exactly as named, quoted, so case is kept: a
table `customer` is `"customer"` (not `CUSTOMER`) and is queried quoted. A name longer than 255
characters, with a control character or a leading or trailing space, is refused with the name in the
message before any connection; so are two columns of one name.

**Historical map before W9-03.** See [the current map](#sql-type-fidelity-on-write).

**Type map from Arrow** (a type not listed, such as `time` or `duration`, is refused before any
connection, with the column's name):

| Arrow | Snowflake |
|---|---|
| any integer (including `uint64`) | `NUMBER(38,0)` |
| `float32`, `float64` | `FLOAT` |
| `decimal128(p,s)` (p up to 38) | `NUMBER(p,s)` |
| `string`, `large_string` (dictionaries decoded) | `VARCHAR`, or `VARCHAR(n)` from `columns={"c": {"max_length": n}}` |
| `bool` | `BOOLEAN` |
| `date32`, `date64` | `DATE` |
| `timestamp` without a zone | `TIMESTAMP_NTZ` (zone-less, kept as written) |
| `timestamp` with a zone | `TIMESTAMP_TZ`, stored as UTC |
| `binary`, `large_binary`, `fixed_size_binary` | `BINARY` |
| `list`, `struct`, `map` | `VARIANT`; `nested=typed` selects `ARRAY` for lists and `OBJECT` for structs/maps |

Scalar timestamps are staged in microseconds (nanoseconds are rounded to them).
Native/typed nested COPY uses `USE_VECTORIZED_SCANNER=TRUE` and logical types to preserve null
array positions. Parquet object maps require string keys and no duplicate entries; empty
structs are refused before connecting. Errors name the column and suggest adding fields or
preencoding a JSON string where the Parquet shape cannot be stored.
Nested binary requires manually base64-encoding into Arrow strings before writing; its
Parquet-to-VARIANT binary representation has no verified lossless read-back mapping.
Top-level binary columns keep their scalar mapping. Other unsupported leaves, including
durations that Parquet could physically encode as integers, are refused before connecting.

**Transactions and what a failure leaves behind.** Snowflake commits DDL at once. The connection
runs with `autocommit` off, so the `COPY INTO` is one transaction: a failure rolls the rows back, and
a table this call created is dropped again. `replace` has already dropped the old table and
`truncate` has already emptied it. With `commit_rows=N` the staged rows are loaded and committed
once at least N of them are waiting at the end of an input batch (N is rounded up to whole batches,
since a `COPY INTO` is a heavy statement); the committed rows and the table stay on a failure, and
`WriteError.rows_committed` says how many.

**Credentials.** A password is never accepted in the URI. Either a key pair or a password:

1. `private_key`: a reference, `file://PATH` (readable only by its owner) or `env://NAME`, to an
   unencrypted or encrypted PEM private key (PKCS#8), with an optional `private_key_passphrase`
   (a reference or the value). On the command line `--sink-config snowflake.private_key=file://...`
   resolves the reference first, so the sink then receives the PEM text itself, which it accepts too;
   any other text is refused. Needs the `cryptography` package, which the connector installs.
2. `password`: a reference or the value (in Python), or the environment variable
   `SNOWFLAKE_PASSWORD`.

Giving both a key and a password is an error. Nothing of a key, passphrase or password appears in an
error message, a log record or a `repr`.

## Databricks

```
shape generate retail --to 'databricks://adb-123.4.azuredatabricks.net/sql/1.0/warehouses/abc123?catalog=main&schema=demo'
# DATABRICKS_TOKEN in the environment
```

URI: `databricks://<host>/<http_path>?catalog=CAT&schema=SCH`, the workspace host and the SQL
warehouse's HTTP path (its connection details show both) with `catalog` and `schema` for where
tables go (`schema_name` overrides the schema). Only SQL warehouses are supported.

**How rows go in.** Delta tables in Unity Catalog are created with `CREATE TABLE ... USING DELTA`
and filled with multi-row `INSERT` statements of `batch_size` rows (default 1,000), every value a
bound parameter (`?` markers, the connector's native parameters). Dates, timestamps and binary
values are bound as text and converted in the statement (`CAST(? AS DATE)`,
`CAST(? AS TIMESTAMP_NTZ)`, `CAST(? AS TIMESTAMP)` from UTC, `UNHEX(?)`), so they reach the table
exactly whatever the session time zone. A warehouse limits how many parameters one statement can
carry: with very wide tables lower `batch_size`.

**Names.** Unity Catalog stores table and schema names in lower case, so a name with capitals, a
space, `.`, `/` or a backtick is refused with the name in the message (use the lower-case name);
a column name with a space or one of `,;{}()=`, a tab or a newline (which Delta cannot hold) is
refused; any name over 255 characters is refused; two columns that differ only in case are
refused. All before any connection.

**Historical map before W9-03.** See [the current map](#sql-type-fidelity-on-write).

**Type map from Arrow** (a type not listed, such as `time` or `duration`, is refused before any
connection, with the column's name):

| Arrow | Databricks |
|---|---|
| `int8`, `int16`, `int32`, `uint8`, `uint16` | `INT` |
| `int64`, `uint32` | `BIGINT` |
| `uint64` | `DECIMAL(20,0)` |
| `float32`, `float64` | `DOUBLE` |
| `decimal128(p,s)` (p up to 38) | `DECIMAL(p,s)` |
| `string`, `large_string` (dictionaries decoded) | `STRING` |
| `bool` | `BOOLEAN` |
| `date32`, `date64` | `DATE` |
| `timestamp` without a zone | `TIMESTAMP_NTZ` |
| `timestamp` with a zone | `TIMESTAMP`, stored as UTC |
| `binary`, `large_binary`, `fixed_size_binary` | `BINARY` |
| `list`, `struct`, `map` | recursive `ARRAY<T>`, `STRUCT<field: T, ...>`, `MAP<STRING, V>`; `nested=json` keeps `STRING` JSON text |

Native nested values are bound JSON converted with `from_json` and `FAILFAST`, using the
resolved recursive schema. ISO timestamp text contains `T`; decimals retain exact scale.
The JSON transport requires string map keys. Non-string keys, empty structs, unsupported
leaves and invalid decimal precision/scale fail before connecting, naming `nested=json` as
the alternative. Duplicate map entries are refused instead of collapsed into an object.
An invalid first batch fails before connecting; an invalid later batch reports committed rows.

**Transactions and what a failure leaves behind.** A SQL warehouse commits every statement and has
no rollback, so there is no transaction around a write. `commit_rows` is accepted and is the batch
boundary: it does not shrink statements (`batch_size` sets how many rows each carries); it makes a
statement carry no rows of the next input batch, so rows become visible batch by batch while a
stream runs. A failure drops a table this call created, unless `commit_rows` was given; an `append`
into a table that already existed keeps the rows of the statements that had run (the error says how
many, `WriteError.rows_committed`). `replace` has already dropped the old table and `truncate` has
already emptied it.

**Credentials.** A token is never accepted in the URI, and the URI has no user part. Either:

1. a personal access token: the `token` option (a reference `env://` / `file://`, or the value in
   Python) or `DATABRICKS_TOKEN`;
2. OAuth machine-to-machine for a service principal: `client_id` (an option, or in the URI query) and
   `client_secret` (a reference or the value). The sink exchanges them at the workspace's
   `/oidc/v1/token` endpoint for an access token that lasts about an hour.

On the command line, `--sink-config databricks.token=env://NAME` resolves the reference first. A
token and a client secret together, or one half of the OAuth pair, are errors.

## DuckDB (`duckdb://`)

```python
from shape_databases import DuckDbSink

DuckDbSink().write(
    "duckdb:///out/retail.duckdb?schema=raw",
    "customer",
    batches,
    write_mode="upsert",
    primary_key=["customer_id"],
    commit_rows=50_000,
)
```

`duckdb:///PATH.duckdb` is relative to the working directory, `duckdb:////abs/path.duckdb`
absolute (Windows: `duckdb:///C:/data/x.duckdb`); a host, a password, no path and `:memory:` are
refused. `?schema=` (or `schema_name=`) is the DuckDB schema, created when missing in a step of its
own. In the default native mode, each Arrow batch is scanned by DuckDB as an Arrow table:
no value is converted in Python.

| Arrow type | DuckDB column |
|---|---|
| bool | `BOOLEAN` |
| int8 / 16 / 32 / 64 | `TINYINT` / `SMALLINT` / `INTEGER` / `BIGINT` |
| uint8 / 16 / 32 / 64 | `UTINYINT` / `USMALLINT` / `UINTEGER` / `UBIGINT` |
| float32 / float64 (float16 as float32) | `FLOAT` / `DOUBLE` |
| decimal128(p, s), p at most 38 | `DECIMAL(p,s)` |
| string, large_string, dictionary | `VARCHAR`; `UUID` when the `columns` entry says `"type": "uuid"` |
| binary, large_binary, fixed binary | `BLOB` |
| date32 / date64 | `DATE` |
| time32 / time64 | `TIME` (nanoseconds cut to microseconds) |
| timestamp, no zone: s / ms / us / ns | `TIMESTAMP_S` / `TIMESTAMP_MS` / `TIMESTAMP` / `TIMESTAMP_NS` |
| timestamp with a zone | `TIMESTAMPTZ` |
| list, large list, fixed-size list | `T[]`, recursively |
| struct | `STRUCT("field" T, ...)`, recursively |
| map | `MAP(K, V)`, recursively |

`nested="native"` is the default. `nested="json"` (also `?nested=json`) stores every nested
column as JSON text in `VARCHAR`. This explicit fallback converts values in Python; decimal
and temporal values retain their exact text, including decimal scale and timezone offsets.
Maps use ordered key/value pairs, including non-string keys. SQL NULL containers stay NULL.
Map order and JSON object key order do not affect equality. Native lists read back as variable
lists; nested time and zoned timestamp values follow the scalar microsecond normalization,
and zoned timestamp comparisons use UTC.

Empty structs, struct field names that collide under ASCII case folding and unsupported nested
leaves are refused before connecting, naming the column and `nested=json` alternative. Exact
duplicate struct field names must instead be renamed to distinct names in every mode. Durations
outside a nested JSON column are refused with the column named. `primary_key` becomes a `PRIMARY KEY`;
a key column, or one whose `columns` entry says `"nullable": false`, is `NOT NULL`.

| option | meaning |
|---|---|
| `write_mode` (or `?write_mode=`; the option wins) | `create` (default: an existing table is an error), `append` (create if missing), `truncate` (`DELETE`, then add; create if missing), `replace` (drop and create), `upsert` (`INSERT OR REPLACE` on the primary key; none: `upsert needs a primary key on <table>`) |
| `commit_rows` | commit every N rows (rounded up to a batch) so another connection sees them |
| `nested` | `native` (default), or `json` to store nested values as JSON text |
| `schema_name`, `columns`, `primary_key`, `schema` | as above, as for the other sinks |

One table is one transaction: a failure rolls back the rows, the table this call created and a
`replace`'s drop; with `commit_rows` only the open chunk is lost (`WriteError.rows_committed` counts
what stays). Tables of a run are written at the same time, each on its own connection. A file that
another process holds locked is a `ShapeError` (exit 2) with DuckDB's message. Reading the tables
back gives the same `shape.repro.dataset_id` as the generated tables. DuckDB is imported when a write
starts, never at import time, and is never a core dependency.

## Nested values in PostgreSQL and MySQL

All database writers default to `nested=native`; the option also accepts `json` in Python or
the URI. PostgreSQL scalar lists use matching arrays (`TEXT[]`, `INTEGER[]`,
`NUMERIC(p,s)[]`, etc.) with text-format COPY values. Structs, maps and lists of structs use
`JSONB`. MySQL uses `JSON` for every nested shape. PostgreSQL lists of lists fail before any
connection, naming the column and the `nested=json` alternative. Explicit JSON mode preserves
the earlier PostgreSQL `TEXT` and MySQL `LONGTEXT` encodings.

Native JSON-backed values preserve NULL versus empty containers. Decimals are exact strings,
dates/timestamps are ISO strings, binary values are base64 and maps use key/value pairs,
preserving duplicate entries where the target can represent them. Non-finite numbers are
refused. These JSON-backed columns may read back as JSON text; restore Arrow types only with
the original caller-supplied schema, rejecting corrupt or schema-mismatched JSON. There is no
automatic child-schema inference. PostgreSQL scalar arrays and DuckDB's native containers
retain their declared read-back types. Map and JSON object key order are normalized for
comparisons; temporal comparisons use the documented microsecond and UTC normalization.

For JSON-backed source output, use
`shape_databases.nested_readback.restore_json_column(raw_values, original_field)` with the
original Arrow field. It parses exactly once, refuses duplicate object fields, quoted JSON
in place of containers, corrupt values and schema mismatches, and leaves JSON-looking child
strings unchanged. Exact decimal and temporal precision is retained or explicitly refused.
PostgreSQL/MySQL native nested nanosecond time fields are refused before connection: the
Python conversion would discard digits. Preencode exact times as Arrow strings first;
`nested=json` also uses Python time values and cannot recover those digits.
Native Databricks timestamps have microsecond precision; a nested value with nonzero finer
digits is refused before binding, with `nested=json` as the text-storage alternative.
PostgreSQL native timestamp array schemas with nanosecond precision are likewise refused;
JSONB timestamp text and explicit JSON text can retain those extra digits.
PostgreSQL source array element types come from catalog declarations, including decimal
scale and timestamp zones, and read as native Arrow lists. Source URIs reject writer-only
options such as `nested`, `write_mode` and `commit_rows` before connecting.

The existing local DuckDB `shape.sources` reader is
`shape_integrations.duckdb_source.DuckDbSource` (`sqllocks-shape-integrations`). Use
`duckdb:///abs/path.duckdb?table=main.NAME`, then `schema(uri)` or
`read(uri, batch_size=65536)` for native Arrow data, with UTC timestamp instants. It opens
read-only, refuses writer URI options and never creates missing files. No catalog profiling
capability is claimed for this local reader.

## Credentials

A password is never accepted in the URI (it would reach logs and shell history): a URI
with one is refused. Where it comes from, first match wins:

1. the `password` option: the secret, or a reference `env://NAME` or `file://PATH`
   (the file must be readable only by its owner, `chmod 600`);
2. the `credential` option: an object with `get_token(scope)` returning something with `.token`
   (every `azure-identity` credential, for Microsoft Entra database logins), a function
   `scope -> token`, or an `env://` / `file://` reference; the token is the password
   (`token_scope` overrides the default `https://ossrdbms-aad.database.windows.net/.default`, the
   Azure Database for PostgreSQL and MySQL scope in the public cloud);
3. the environment: `SHAPE_POSTGRES_PASSWORD`, then `PGPASSWORD`; `SHAPE_MYSQL_PASSWORD`, then
   `MYSQL_PWD`;
4. none: the driver's default (PostgreSQL reads `~/.pgpass`).

A password or token never appears in an exception message, a log record or a `repr`: errors from
the driver are scrubbed before they are reported, and are raised without the driver's own
exception attached.

## Testing

Contract tests run on every pull request against an in-memory server
(`shape_databases.testing.FakeServer`) that records every statement, every `COPY` row and every
`INSERT` parameter list; `FakeSnowflake` and `FakeDatabricks` do the same for the cloud sinks
(staged Parquet files, `COPY INTO` results, a warehouse that refuses rollbacks). Round trips against
real accounts are marked `live` and skip, with the missing setting named, unless it is set:
`SHAPE_TEST_SNOWFLAKE_URI` with `SNOWFLAKE_PASSWORD` (or `SHAPE_TEST_SNOWFLAKE_PRIVATE_KEY`), and
`SHAPE_TEST_DATABRICKS_URI` with `DATABRICKS_TOKEN`
(`pytest -m live plugins/shape-databases/tests/test_live.py`). `pytest -m emulator plugins/shape-databases/tests` runs the end-to-end
tests against real PostgreSQL 16 and MySQL 8.4 (`docker compose -f ci/emulators/docker-compose.yml
up -d --wait postgres mysql`, with `SHAPE_POSTGRES_PASSWORD` / `SHAPE_MYSQL_PASSWORD` set to
`shape_emulator`), nightly in CI. The DuckDB sink needs no server: its tests write real DuckDB files.

Its version always equals core's (`sqllocks-shape`), and it is released together with core.
How plugins are written: `docs/plugins/authoring.md` in the repository.

## PostgreSQL and MySQL sources

The plugin registers `shape.sources` entries `postgresql`, `postgres` and `mysql`.
`postgresql://user@host:5432/db?schema=public&table=orders` and
`mysql://user@host:3306/db?table=orders` select one table. `schema()` returns the catalog
Arrow schema; `read()` yields record batches, default `batch_size=65536`, with server-side
cursors. Missing `table`, passwords in URIs, unknown options and invalid batch sizes fail
before connecting. Sources use the sinks' TLS defaults and credential precedence: `password`,
`credential`, then `SHAPE_POSTGRES_PASSWORD` / `PGPASSWORD` or `SHAPE_MYSQL_PASSWORD` /
`MYSQL_PWD`. Passwords belong in options or the environment, never the URI.

The catalog maps `smallint` to `int16`, `integer` to `int32`, `bigint` to `int64`,
`numeric(p,s)` / `decimal(p,s)` to `decimal128(p,s)` (precision 1–38), `timestamptz` to
`timestamp(us, tz=UTC)`, `timestamp` / MySQL `datetime(6)` to zone-less `timestamp(us)`,
`date` to `date32`, `time` to `time64(us)`, `boolean` / MySQL `tinyint(1)` to boolean,
`uuid` to string with field metadata `shape.type=uuid`, and `bytea` / `blob` to binary.
`jsonb`, `json` and arrays are JSON text strings. An unmapped type becomes text and emits
one warning naming the column. Field metadata `shape.sql_type` retains the declaration;
nullability comes from the catalog. Decimal declarations outside Arrow's range fail explicitly.

`shape.profile(uri)` uses catalog-plus-sample profiling for both a table URI and a URI without
`table` (the whole schema). `shape.profile(uri, sample_rows=1000, tables=["orders"])`
selects tables and bounds the sample; `sample_rows=0` reads only catalog information.
PostgreSQL uses `TABLESAMPLE SYSTEM` with a row limit; it can return fewer rows than requested.
MySQL orders by a CRC32 hash of the declared primary key, or columns when no key is declared,
then limits rows. MySQL's spread query can scan/sort the table on the server, but does not
transfer the entire table to the client. Catalog row counts are estimates (`reltuples` / `table_rows`),
and stale counts may affect the sampling strategy. Primary keys and foreign keys are exact
catalog declarations; relationships carry `evidence: "declared"`.
`sampled_rows`, `sample_method` and dataset `sampling` distinguish sample statistics from
catalog counts. Each table's sampling record keeps both the catalog population and the
actual sampled rows; safe capture evaluates observed statistics using those sampled rows.
Null rates and uniqueness are unknown when no rows are sampled.
Saved profiles use the existing versioned `.shape` format and safe capture by default.

Service checks: `pytest -m emulator plugins/shape-databases/tests/test_sources_services.py`
uses PostgreSQL 16 and MySQL 8.4 from the emulator compose file. Opt-in live checks use
`SHAPE_TEST_POSTGRES_URI` / `SHAPE_POSTGRES_PASSWORD` or
`SHAPE_TEST_MYSQL_URI` / `SHAPE_MYSQL_PASSWORD`; each check names any missing required setting.
Offline fake-server source acceptance runs on every PR.

## BigQuery (`bigquery://`)

Status: experimental. Offline acceptance uses `FakeBigQuery`; account round trips need
`SHAPE_TEST_BIGQUERY_URI` and Google credentials and have not been verified here.
Install `sqllocks-shape-databases[bigquery]`: `google-cloud-bigquery` and
`google-cloud-bigquery-storage` are optional Apache-2.0 clients. Core installs neither.

The URI is `bigquery://PROJECT/DATASET?location=US`; a source may add `&table=T`.
Names use letters, digits and underscores (projects also allow hyphens). Sign in with
Application Default Credentials, `GOOGLE_APPLICATION_CREDENTIALS`, or the `credentials`
option containing a `file://PATH` or `env://NAME` reference to service-account JSON.
Credential files must be private. Inline keys, passwords and tokens in URIs are refused;
resolved secrets are scrubbed from errors. Never put key JSON in `--sink-config`.
The SDK is loaded only when opening a connection.

`BigQuerySink.write(uri, table, batches, **options)` uses private temporary Parquet files,
removed on success and failure. Each load job stages at most `chunk_rows` rows (default
1,000,000), checks `output_rows`, and fails on a mismatch. Parquet load jobs explicitly
allow `NUMERIC` and `BIGNUMERIC` decimal targets, preserving wide decimal columns. `write_mode=append` uses
`WRITE_APPEND`; `truncate` uses `WRITE_TRUNCATE` for the first load; `replace` drops and
recreates; `fail` (also `create`, the default) refuses an existing table. A failed write
drops a table it created unless `commit_rows` requested visible commits and at least one
load was confirmed. A first-load failure or mismatch drops an unconfirmed created table. Successful load
jobs on pre-existing tables cannot be rolled back. `WriteError.rows_committed` reports
retained confirmed rows. With `commit_rows=N`, loads contain at most N rows, also bounded
by `chunk_rows`, and become visible during the stream. Options `schema_name` (dataset),
`table_prefix`, `columns`, `primary_key` and `schema` follow the other database sinks.
Primary keys are declared `PRIMARY KEY (...) NOT ENFORCED`.

| Arrow type | BigQuery column |
|---|---|
| `int8` through `int64`, `uint8` through `uint32` | `INT64` |
| `uint64` | `NUMERIC(20,0)` |
| `float32`, `float64` | `FLOAT64` |
| decimal `(p,s)` with `0 <= s <= p`, `p-s <= 29`, `s <= 9` | `NUMERIC(p,s)` |
| otherwise decimal with `0 <= s <= p`, `p-s <= 38`, `s <= 38` | `BIGNUMERIC(p,s)` |
| string | `STRING`, or `STRING(n)` from `columns.max_length` |
| binary, bool, `date32`, `time64` | `BYTES`, `BOOL`, `DATE`, `TIME` |
| timestamp with zone / without zone | `TIMESTAMP` / `DATETIME` |
| UUID metadata or Arrow UUID | `STRING` |
| struct, list, map | JSON text in `STRING` |

Other decimals and unsupported types fail before a connection, naming the column.
Nanosecond timestamps/times also fail unless `truncate_ns=True`; explicit truncation stores
microseconds. The catalog reverse map uses `INT64` → `int64`, `FLOAT64` → `float64`,
`BOOL` → bool, `STRING` → string, `BYTES` → binary, `DATE` → date32, `TIME` → time64(us),
`DATETIME` → timestamp(us), `TIMESTAMP` → timestamp(us, UTC). Parameterized `NUMERIC(p,s)`
uses decimal128; `BIGNUMERIC(p,s)` uses decimal256. BigQuery's unparameterized `NUMERIC`
and `BIGNUMERIC` declare precision/scale 38/9 and 76/38 respectively.
The COLUMNS view remains authoritative for column order and nullability. Explicit
`Client.get_table(...).schema` precision, scale and maximum length constraints are preserved
and checked against any parameterized COLUMNS type. Table metadata is cached per read/profile.
The [TableFieldSchema API](https://cloud.google.com/bigquery/docs/reference/rest/v2/tables#TableFieldSchema)
defines omitted scale as zero when precision is supplied; the source retains that rule.
Conflicting or invalid explicit constraints fail naming the column. Without explicit
constraints, the documented unparameterized physical mapping above remains in use. This
behavior does not assume whether COLUMNS includes type parameters in a particular result.

`BigQuerySource` inherits the W9-01 database source model. `read()` obtains Arrow batches
from `RowIterator.to_arrow_iterable` with a `BigQueryReadClient`. A dataset URI profiles
one multi-table artifact, using `INFORMATION_SCHEMA.COLUMNS`, declared constraints and
`KEY_COLUMN_USAGE`, with `Client.get_table(...).num_rows` as population counts.
`sample_rows` (default 1000; 0 for catalog only) chooses `TABLESAMPLE SYSTEM (p PERCENT)`
from each population count, then limits returned rows. Block sampling may yield fewer rows
than requested. `tables` selects table names. `sampled_rows`, `sample_method` and `sampling`
retain the shared model's sample/population distinction; keys use `evidence: declared`
because BigQuery does not enforce them.

Every query, including catalog and DDL, first runs dry with `maximum_bytes_billed` set.
Estimates over `max_bytes_billed` (default 1 GiB) fail before execution, naming the table,
estimate and option. Actual jobs retain the same limit. Profile provenance records
`bytes_processed`. Load jobs use the load API rather than queries. The guard bounds query
bytes billed; it does not promise a total account charge or Storage Read cost.

## Oracle

Install `sqllocks-shape-databases[oracle]` for python-oracledb >=3.0. Oracle 19c and later
use thin mode. Both the `oracle` sink and source accept
`oracle://user@host:1521/service?schema=CaseSchema`; `tcps://` or `ssl=true` enables TLS.
Remote hosts default to verified TLS; `ssl=false` explicitly opts out. Names retain case,
are quoted, and must fit Oracle's 128-byte UTF-8 identifier limit before connecting.

Supply `password` as a credential reference, or set `ORACLE_PASSWORD`. Passwords in URIs
are refused. `wallet_location` and a referenced `wallet_password` configure a thin-mode TLS
wallet; the wallet decryption password does not replace database user authentication.
Credentials are resolved for the connection and are never profile or job metadata.

The sink uses bound array DML (`executemany` and `setinputsizes`) with `batch_rows=50000`.
It reads the server version and `MAX_STRING_SIZE` once per write. The account needs access
to `v$parameter` for the latter. Create, append, truncate and replace modes follow the other
database sinks. Oracle DDL commits implicitly: replacement/truncation cannot be undone;
a failed new-table write attempts to drop that new table. `commit_rows` retains completed
chunks and reports committed rows on failure.

| Arrow type | Oracle declaration |
|---|---|
| int8 / int16 / int32 / int64 | NUMBER(3) / NUMBER(5) / NUMBER(10) / NUMBER(19) |
| uint8 / uint16 / uint32 / uint64 | NUMBER(5) / NUMBER(10) / NUMBER(19) / NUMBER(20) |
| float32 / float64 | BINARY_FLOAT / BINARY_DOUBLE |
| decimal(p,s), p <= 38 | NUMBER(p,s); floating decimal overrides require explicit precision and scale |
| bool | BOOLEAN on 23+, otherwise NUMBER(1) with a zero-or-one check |
| string | declared `max_length` gives VARCHAR2(n CHAR) up to MAX_STRING_SIZE, otherwise CLOB |
| binary | declared length <= 2000 gives RAW(n), otherwise BLOB |
| date / time / timestamp | DATE / INTERVAL DAY(0) TO SECOND(p) / TIMESTAMP(p), WITH TIME ZONE for zoned values |
| UUID metadata / nested values | VARCHAR2(36 CHAR) / JSON text in CLOB |

Oracle treats empty strings as NULL. The default refuses them with the table and column.
`empty_string=null` converts only nullable, non-key fields and reports the conversion count;
NOT NULL and primary-key fields always refuse empty strings.

The source streams bounded Arrow batches (`batch_size=65536`). If any selected column is
RAW, BLOB, CLOB, NCLOB or INTERVAL, the whole read uses bounded cursor `fetchmany` with
non-locator LOB values; provenance records `read_path=cursor`. Both paths preserve decimal
text and fractional timestamps. Unconstrained NUMBER warns once per column and maps to
`decimal128(38,10)`; values that cannot fit fail rather than round. DATE is a zone-less
microsecond timestamp; zoned timestamps normalize to UTC before Arrow annotation.

`shape profile oracle://user@host/service --sample-rows 1000 --tables Orders -o catalog.shape`
profiles the selected schema's declared primary, unique and foreign keys and LAST_ANALYZED.
Population counts come from catalog statistics; `exact_counts=true` explicitly requests
COUNT(*), and missing statistics otherwise give a named refusal. Bounded SAMPLE reads describe
the sample's distributions, not the population; small populations use a whole-table bounded
read. `sample_rows=0` reads catalogs only. The public API, CLI and bridge accept these source
URIs; saved CLI and bridge profiles use safe capture by default.

Local emulator: `docker compose -f ci/emulators/docker-compose.yml up -d --wait oracle`, then
set `ORACLE_PASSWORD=shape_emulator` and run
`pytest -m emulator plugins/shape-databases/tests/test_oracle_emulator.py` with the oracle
extra installed. The tests fail if the service or driver is unavailable; they do not skip.

## SQL type fidelity on write

Arrow types resolve directly to SQL DDL; integer widths and decimal precision are not
inferred from values. The script and live PostgreSQL/MySQL maps are shared.

| Arrow | PostgreSQL | MySQL | T-SQL | Fabric Warehouse | Snowflake | Databricks |
|---|---|---|---|---|---|---|
| int8 / int16 / int32 / int64 | SMALLINT / SMALLINT / INTEGER / BIGINT | TINYINT / SMALLINT / INT / BIGINT | SMALLINT / SMALLINT / INT / BIGINT | SMALLINT / SMALLINT / INT / BIGINT | NUMBER(3,0) / NUMBER(5,0) / NUMBER(10,0) / NUMBER(19,0) | TINYINT / SMALLINT / INT / BIGINT |
| uint8 / uint16 / uint32 | next signed width | next signed width | TINYINT / INT / BIGINT | SMALLINT / INT / BIGINT | NUMBER(5,0) / NUMBER(10,0) / NUMBER(19,0) | SMALLINT / INT / BIGINT |
| uint64 | NUMERIC(20,0) | DECIMAL(20,0) | DECIMAL(20,0) | DECIMAL(20,0) | DECIMAL(20,0) | DECIMAL(20,0) |
| float32 | REAL | FLOAT | REAL | REAL | FLOAT(24) | FLOAT |
| zoned timestamp | TIMESTAMPTZ(p) | TIMESTAMP(p) | DATETIMEOFFSET(p) | DATETIME2(6) | TIMESTAMP_TZ(p) | TIMESTAMP |
| zone-less timestamp | TIMESTAMP(p) | DATETIME(p) | DATETIME2(p) | DATETIME2(p) | TIMESTAMP_NTZ(p) | TIMESTAMP_NTZ |
| time32 / time64 | TIME(p) | TIME(p) | TIME(p) | TIME(p) | TIME(p) | TIME(6) |
| uuid metadata | UUID | CHAR(36) | UNIQUEIDENTIFIER | VARCHAR(36) | VARCHAR(36) | VARCHAR(36) |

Unsigned values use the next signed width; uint64 needs 20 decimal digits. T-SQL int8
uses SMALLINT because TINYINT is unsigned. Timestamp/time units s, ms, us and ns mean
0, 3, 6 and 9 fractional digits, capped at the dialect's limit (7 for T-SQL, 6 for
PostgreSQL, MySQL and Fabric Warehouse). Snowflake supports 9; Databricks timestamps
store microseconds. A zoned timestamp keeps its instant to the microsecond. Writes
normalize to UTC, with +00:00 in offset-capable types; MySQL sets its write session to
UTC, and Warehouse stores UTC in DATETIME2(6). Read-back comparisons normalize to
UTC-aware values. The original zone name is not preserved. Zone-less values stay zone-less.

Decimals always use the Arrow precision and scale, otherwise `columns.precision` and
`columns.scale`; incomplete or invalid dimensions are refused with the column name.
UUID is selected by `columns.type="uuid"` or Arrow field metadata `type=uuid`.
String lengths come from `columns.max_length` (generation-schema declared widths are
forwarded there). Unspecified strings are unbounded: TEXT for PostgreSQL/MySQL,
NVARCHAR(MAX) for T-SQL, VARCHAR(MAX) in script Warehouse DDL, VARCHAR for Snowflake,
and STRING for Databricks. The live Warehouse writer also uses VARCHAR(MAX) (the service stores up to 16 MB);
T-SQL and Warehouse string key columns require explicit `max_length`; missing widths
are refused before any connection, naming the column. No key width is guessed. Synapse retains its separate columnstore-compatible
8000-character limit. The previous VARCHAR(255) default
and first-batch string sizing are removed; a short first batch cannot truncate a later one.

T-SQL declared strings beyond 4000 characters and Warehouse declared strings beyond
8000 characters use their unbounded `MAX` types. Such widths on key columns are
refused before connecting because `MAX` columns cannot be indexed. Declared widths
are preserved without clamping; backend limits on actual index values still apply.

`shape generate schema.json --to postgresql://user@host/db --dry-run` prints the
resolved CREATE TABLE statements without generating rows, signing in, connecting or
writing. `--json` adds a `ddl` list to the generation plan, each with `target`, `table`
and `sql`. SQL database sink adapters expose the optional offline
`ddl(uri, table, arrow_schema, **options)` hook; values and credentials never enter DDL.

UUID fields read from a source use Arrow field metadata `shape.type=uuid`; writers also accept the earlier `type=uuid` metadata key.
