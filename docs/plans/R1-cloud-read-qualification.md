# R1 qualification for Snowflake and Databricks reads

Status: pending Owner accounts. Run these commands in an approved environment from the
repository root with uv 0.8.17. Each selected test uses three identities on the same
disposable target. The writer creates and removes two synthetic tables. The reader
queries them through the registered source and public profile API. The denied identity
must be able to connect and run `SELECT CURRENT_USER()` but cannot read the test tables.

## Prepare the disposable targets

- Snowflake requires a warehouse, database and empty schema. Give all three roles
  `USAGE` on the warehouse, database and schema. Give the writer role `CREATE TABLE`
  on the schema. Grant `SELECT ON FUTURE TABLES IN SCHEMA` to the reader role. Keep
  the denied user's effective roles free of table and schema read grants. The user
  and role are explicit in each URI.
- Databricks requires a SQL warehouse and an empty Unity Catalog schema. Give all
  three principals `CAN USE` on the warehouse and `USE CATALOG` and `USE SCHEMA`
  on the disposable scope. Give the writer `CREATE TABLE` and the reader `SELECT`
  on the schema, inherited by the test tables. Keep the denied identity free of
  inherited or direct `SELECT` grants. The writer runs `ANALYZE TABLE ... COMPUTE
  STATISTICS` on both fixtures before the readers run.
- Use separate identities for writer, reader and denied. Use the same warehouse and
  schema for all three within a platform. Set the Snowflake role in each URI. Do
  not add a table, password, key or token to a URI.

## Set the connection inputs

Set the following six variables to the provisioned schema URIs. The values shown are
placeholders. Put credentials in the corresponding environment variables through
your secret manager, without shell tracing.

```bash
export SHAPE_R1_SNOWFLAKE_WRITER_URI='snowflake://WRITER@ACCOUNT/DB/SCHEMA?warehouse=WH&role=WRITER_ROLE'
export SHAPE_R1_SNOWFLAKE_READER_URI='snowflake://READER@ACCOUNT/DB/SCHEMA?warehouse=WH&role=READER_ROLE'
export SHAPE_R1_SNOWFLAKE_DENIED_URI='snowflake://DENIED@ACCOUNT/DB/SCHEMA?warehouse=WH&role=DENIED_ROLE'

export SHAPE_R1_DATABRICKS_WRITER_URI='databricks://HOST/sql/1.0/warehouses/ID?catalog=CAT&schema=SCH'
export SHAPE_R1_DATABRICKS_READER_URI="$SHAPE_R1_DATABRICKS_WRITER_URI"
export SHAPE_R1_DATABRICKS_DENIED_URI="$SHAPE_R1_DATABRICKS_WRITER_URI"
export SHAPE_R1_RECEIPT_DIR="$(mktemp -d)"
```

For each selected route set the following inputs for **each** principal. Replace
`{PRINCIPAL}` with `WRITER`, `READER` and `DENIED`.

| Route | Required environment variables per principal |
|---|---|
| Snowflake password | `SHAPE_R1_SNOWFLAKE_{PRINCIPAL}_PASSWORD` |
| Snowflake key pair | `SHAPE_R1_SNOWFLAKE_{PRINCIPAL}_PRIVATE_KEY` as a `file://` or `env://` reference. Set `SHAPE_R1_SNOWFLAKE_{PRINCIPAL}_PRIVATE_KEY_PASSPHRASE` separately for encrypted keys. Use mode 0600 on POSIX key files. |
| Databricks token | `SHAPE_R1_DATABRICKS_{PRINCIPAL}_TOKEN` |
| Databricks OAuth machine to machine | `SHAPE_R1_DATABRICKS_{PRINCIPAL}_CLIENT_ID` and `SHAPE_R1_DATABRICKS_{PRINCIPAL}_CLIENT_SECRET` |

## Run individual routes and publish evidence

Run one command for each route the Owner is qualifying. A skip reports missing configuration and
does not qualify the route. The distinct locked environment keeps these drivers out of the
standard development environment. These are live tests and require Owner-provisioned accounts.

```bash
export UV_PROJECT_ENVIRONMENT="$(mktemp -d)/venv"
uv run --locked --all-packages --extra snowflake --extra databricks python -m pytest -q -rs -m live plugins/shape-databases/tests/test_r1_cloud_reads_live.py -k snowflake-password
uv run --locked --all-packages --extra snowflake --extra databricks python -m pytest -q -rs -m live plugins/shape-databases/tests/test_r1_cloud_reads_live.py -k snowflake-key_pair
uv run --locked --all-packages --extra snowflake --extra databricks python -m pytest -q -rs -m live plugins/shape-databases/tests/test_r1_cloud_reads_live.py -k databricks-token
uv run --locked --all-packages --extra snowflake --extra databricks python -m pytest -q -rs -m live plugins/shape-databases/tests/test_r1_cloud_reads_live.py -k databricks-oauth
```

Each passing route writes its own JSON receipt after validating cleanup. The receipt
contains the platform and auth mode, connector version, fixture field types and nullability,
rows read, catalog counts, bounded sample counts, declared key evidence, permission checks,
profile persistence and fixture removal. Review and publish only the passing route's JSON
as evidence for the tested commit. Keep connection settings, test logs and local profile
artifacts private. If cleanup fails, have the writer inspect the disposable schema for this
run's `shape_r1_*_items` and `shape_r1_*_parent` tables and drop the matching child first.
Update the qualification record only for verified routes.
