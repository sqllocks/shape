# R1 platform gaps

Status: coming. This plan covers the public engine surfaces Studio needs to discover, read,
profile, and write R1 data and schemas. Implementation and account-backed verification are
follow-up work. The baseline is `main` at `ba6e44fce4e0cb8bdbab2b03f71c66b2f2f4cb6e`.

## How to read the inventory

Read schema includes table fields and, where the platform exposes them, dataset discovery and
declared relationships. Write schema includes an independent schema operation, such as a
connection-free DDL export, an empty typed table or file, or a model definition. DDL executed
during a row write is recorded separately from a portable schema artifact. CSV and Excel
headers describe names. Parquet and Delta can persist physical types. Profiles describe rows
actually read, with population counts and declared metadata recorded separately where available.

The source protocol provides per-table Arrow `schema` and `read`. The sink protocol provides
per-table `write`. Catalog and DDL support vary by implementation. Registration and URI routing
determine what a generic caller can reach. [Protocols](../../src/shape/plugins/api/v1.py) ·
[Target routing](../../src/shape/io/targets.py) · [Core registration](../../pyproject.toml) ·
[SQL source registration](../../plugins/shape-sqlserver/pyproject.toml) ·
[Fabric registration](../../plugins/shape-fabric/pyproject.toml) ·
[Database registration](../../plugins/shape-databases/pyproject.toml)

The shared DDL renderer supports `tsql`, `tsql-fabric-warehouse`, `postgres`, and `mysql`.
The design bridge and CLI expose that dialect set. Snowflake and Databricks have independent
sink-level table DDL. Delta writers create schema in the transaction log. Kusto management
commands can create tables. Semantic model definitions use TMDL or BIM.
[Shared renderer](../../src/shape/generation/_ddl.py) · [Design bridge](../../src/shape/bridge/handlers/design.py) ·
[Generation CLI](../../src/shape/cli/generation.py) · [Database sink DDL](../../plugins/shape-databases/src/shape_databases/_base.py) ·
[Delta sink](../../src/shape/builtins/sinks/delta.py) · [Kusto commands](../../plugins/shape-fabric/src/shape_fabric/kusto.py) ·
[TMDL writer](../../src/shape/design/tmdl.py)

## Platform inventory

| Platform | Read data | Write data | Read schema | Write schema | Profile | Auth | Gap and work package |
|---|---|---|---|---|---|---|---|
| SQL Server | Registered `mssql://` table source | Registered `sqlserver` sink takes `mssql://` or `sqlserver://` | Arrow table fields and SQL catalog tables, columns, and keys | Shared T-SQL export and offline sink DDL, plus live create | Table via source, catalog via `profile-db` or `profile_database` | ODBC SQL login or supplied connection. Source also accepts Entra CLI, MSI, SPN, notebook identity or token. Sink accepts Entra credential or token | Verify common discovery and schema-only access across the separate source and sink paths. WP1, WP4 |
| Azure SQL Database | Same `mssql://` table source | Same `sqlserver` sink | Same T-SQL catalog and table schema | Shared T-SQL export and sink create | Same table and catalog profile paths | SQL login when configured or Entra through the SQL paths | Verify explicit Azure SQL capability and real hosted auth, catalog and write behavior. WP1, WP4 |
| Fabric Warehouse | SQL plugin via `mssql://` | Registered `warehouse://` sink. Warehouse writer supports staged COPY | Shared SQL catalog and Arrow table fields | Warehouse-specific T-SQL and sink DDL, with informational key constraints | SQL table and catalog profiles | Entra for SQL. Staged COPY also needs storage access | Verify the engine pairing of the SQL reader and dedicated Warehouse sink, including separate staging permissions and declared key handling. WP1, WP4 |
| Fabric Lakehouse | Registered `onelake://` source delegates Tables to Delta and Files to ABFSS | Fabric Lakehouse writer lands Files. Registered Delta sink writes actual Tables over `delta+abfss://`. Fabric `LakehouseSink` has no entry point | Per-table Delta log or file Arrow schema. Lakehouse source requires a concrete table or file selection | Delta sink creates log schema during a write. Shared Delta schema export is absent | Selected table or Files via `shape profile` | OneLake storage credential or token via core, with notebook or Azure identity resolution. Fabric Files adapter takes a credential or injected filesystem | Expose Files writes without hijacking ABFSS. Add Tables discovery and schema creation/export with the Delta path. WP1, WP2, WP7 |
| Fabric SQL database | SQL plugin via `mssql://` | `SqlServerSink` can target it. Dedicated `SqlDatabaseSink` exists without an entry point | Shared T-SQL catalog and Arrow fields | Shared T-SQL and dedicated sink DDL, plus live create | SQL table and catalog profiles | Entra SQL audience through credential or token. Dedicated sink also takes a connection string or open connection | Discover dedicated `sql-database://` writes and pair with SQL reads. Verify endpoint-specific permissions and schema behavior. WP1, WP2, WP4 |
| Eventhouse | Registered `eventhouse://` table source with sampling or paging | Writer and sink class exist. Emitter is registered separately. Batch sink is absent from entry points | Table schema uses KQL management metadata. Profiling enumerates tables. No standalone database catalog read | Kusto writer builds table, mapping and policy commands. No standalone KQL schema export | `shape profile` uses table or database expansion with sample and catalog counts | Explicit token or credential, `SHAPE_EVENTHOUSE_TOKEN`, or Entra scoped to the Kusto target | Expose batch sink, add metadata-only catalog and KQL schema export. Verify management, query and ingestion permissions. WP1, WP2, WP3 |
| Semantic model | Registered `semantic-model://` table source uses sempy. Live harness configures sempy SPN outside a notebook | No generic row sink. Exported model partitions point to backing Lakehouse or SQL tables | sempy reads table fields and model metadata. Local `import-schema` already reads TMDL into a generation schema | Local TMDL and BIM exports. Generic workspace create/update and refresh are gaps | sempy table and whole-model profiles, including declared relationships and supported measures | Notebook identity by default. External SPN setup in the live harness. Local TMDL files use OS access | Expose original local model metadata, first-class workspace definitions and bounded reads, plus workspace deploy and refresh of data written to backing tables. WP1, WP5, WP8 |
| Databricks | Registered SQL warehouse source streams connector Arrow batches | Registered sink creates and loads Delta tables | Arrow fields plus Unity Catalog metadata and declared keys | Offline sink CREATE TABLE and live create. Shared Delta SQL export is absent | Source catalog profile with bounded sampling and catalog statistics | Token or OAuth client credentials, reused by source | Validate live reads, then add shared Delta export reusing verified mappings. WP1, WP6, WP7 |
| Snowflake | Registered source streams connector Arrow batches | Registered sink stages Parquet and uses COPY | Arrow fields plus Snowflake catalog types and declared keys | Offline sink CREATE TABLE and live create. Shared Snowflake export is absent | Source catalog profile with bounded sampling, explicit counts and warehouse provenance | Password or key pair, reused by source | Validate live reads, then add shared Snowflake DDL consistent with sink mappings. WP1, WP6, WP7 |
| Excel | Workbook loader reads sheets, tables and named ranges. No source entry point | Registered `excel` sink writes single-sheet or multi-sheet workbooks | Header and cell-derived Arrow fields. Reader loads cached formula results and omits lookup evidence | Sink can write a header-only workbook given an Arrow schema. Workbook has no native typed relational schema contract | Workbook and selection profiles, with generic profile inference | OS file permissions. Encrypted workbooks are refused | Register workbook source and collect bounded, inspectable lookup evidence. WP1, WP9 |
| CSV | Registered `csv` source reads Arrow batches | Registered `csv` sink writes CSV | Header and inferred types, with reader options for interpretation | Empty output can carry headers from an Arrow schema. CSV cannot persist types or keys | File profile with CSV options and type inference | OS file permissions for local files | Cover header, type override and empty-file behavior in shared acceptance. No CSV-specific connector required. WP1 |
| Parquet | Registered `parquet` source reads Arrow batches | Registered `parquet` sink writes Parquet | Typed file schema, including supported nested fields | Empty typed Parquet output with supplied schema. File schema has no relational key contract | File profile on typed data | OS file permissions for local files | Cover typed empty files and nested round trip in shared acceptance. No Parquet-specific connector required. WP1 |

### Implementation evidence

- **SQL Server and Azure SQL Database.** `SqlServerSource.can_open` requires a table.
  `read_catalog` and `profile_database` are separate SQL plugin calls. `SqlServerSink`
  delegates row writes to the SQL database writer. [Source](../../plugins/shape-sqlserver/src/shape_sqlserver/source.py) ·
  [Catalog](../../plugins/shape-sqlserver/src/shape_sqlserver/catalog.py) ·
  [Profiler](../../plugins/shape-sqlserver/src/shape_sqlserver/profiler.py) ·
  [SQL auth](../../plugins/shape-sqlserver/src/shape_sqlserver/auth.py) · [Fabric sink adapters](../../plugins/shape-fabric/src/shape_fabric/sinks.py)
- **Fabric Warehouse and Fabric SQL database.** Dedicated sinks supply offline DDL and call
  distinct writers. The Warehouse writer supports staging and COPY. The SQL database writer
  uses parameterized inserts. The existing endpoint test reads a **Lakehouse SQL analytics
  endpoint** catalog. The live writer fixtures exercise actual Warehouse and SQL database
  destinations. [Sink adapters](../../plugins/shape-fabric/src/shape_fabric/sinks.py) ·
  [Warehouse writer](../../plugins/shape-fabric/src/shape_fabric/warehouse.py) · [SQL database writer](../../plugins/shape-fabric/src/shape_fabric/sqldb.py) ·
  [Endpoint test](../../plugins/shape-sqlserver/tests/test_live_fabric_endpoint.py) ·
  [Live writer tests](../../plugins/shape-fabric/tests/test_live_writers.py)
- **Fabric Lakehouse.** The OneLake source delegates `Tables` to Delta and `Files` to ABFSS.
  The dedicated Lakehouse writer writes Files. Delta sink path resolution handles Lakehouse
  Tables layouts. [Source](../../plugins/shape-fabric/src/shape_fabric/source.py) ·
  [Files writer](../../plugins/shape-fabric/src/shape_fabric/lakehouse.py) · [Delta source](../../src/shape/builtins/sources/delta.py) ·
  [Delta sink](../../src/shape/builtins/sinks/delta.py) · [Storage auth](../../src/shape/builtins/sources/_azure_auth.py)
- **Eventhouse.** `schema()` requires a table. `profile_tables()` uses `.show tables`,
  fetches declared column types, reads data, then looks up population counts. The writer
  manages ingestion setup and the CLI publish and scale routes can already call it.
  [Source](../../plugins/shape-fabric/src/shape_fabric/eventhouse_source.py) · [Writer](../../plugins/shape-fabric/src/shape_fabric/eventhouse_writer.py) ·
  [Kusto schema commands](../../plugins/shape-fabric/src/shape_fabric/kusto.py) ·
  [Token resolution](../../plugins/shape-fabric/src/shape_fabric/eventhouse.py) ·
  [Publish commands](../../plugins/shape-fabric/src/shape_fabric/commands.py) ·
  [Scale routes](../../src/shape/scale/sinks/fabric.py)
- **Semantic model.** The TMDL importer accepts a file or directory, including one with
  `definition/`, and translates supported structure into generation names, types and keys.
  The generation representation may synthesize keys or omit model elements. Workspace reads
  already work through sempy with notebook auth or an externally configured SPN as exercised
  by the live harness. [Source](../../plugins/shape-fabric/src/shape_fabric/semantic_source.py) ·
  [Model profiler](../../plugins/shape-fabric/src/shape_fabric/semantic_profile.py) ·
  [Measures and roles](../../plugins/shape-fabric/src/shape_fabric/semantic_metadata.py) ·
  [External SPN fixture](../../plugins/shape-fabric/tests/test_live_semantic_model.py) ·
  [Importer dispatch](../../src/shape/importers/__init__.py) · [TMDL importer](../../src/shape/importers/tmdl.py) ·
  [TMDL export](../../src/shape/design/tmdl.py) · [BIM export](../../plugins/shape-fabric/src/shape_fabric/semantic_model.py)
- **Databricks and Snowflake.** Cloud readers reuse sink auth and extend the catalog profiler.
  Tests exercise fixture-backed reads including type conversion and key metadata.
  The source guide records pending live read validation for both. Existing write receipts
  cover writes. [Cloud readers](../../plugins/shape-databases/src/shape_databases/cloud_readers.py) ·
  [Catalog profiler](../../plugins/shape-databases/src/shape_databases/sources.py) ·
  [Databricks sink](../../plugins/shape-databases/src/shape_databases/databricks.py) ·
  [Snowflake sink](../../plugins/shape-databases/src/shape_databases/snowflake.py) ·
  [Offline tests](../../plugins/shape-databases/tests/test_cloud_sources.py) · [Validation status](../NEW_SOURCES.md)
- **Excel.** The loader opens workbooks with `data_only=True`. The separate workbook profiler
  uses its typed sheets and findings. The sink writes supplied column names even with zero
  batches. [Workbook loader](../../src/shape/io/excel.py) · [Workbook profiler](../../src/shape/profile/reference/workbook.py) ·
  [Excel sink](../../src/shape/builtins/sinks/excel.py) · [Built-in fallback registrations](../../src/shape/builtins/catalog.py)
- **CSV and Parquet.** The same file source base supplies `schema` and batch reads for both.
  Their sinks support empty output with a supplied schema, and the profiler loads their local
  file inputs. [File sources](../../src/shape/builtins/sources/files.py) ·
  [File sinks](../../src/shape/builtins/sinks/files.py) · [Profile inputs](../../src/shape/profile/reference/sources.py)
- **README.** The sink summary names three file formats and five databases. The registered
  inventory also includes Excel, Delta and additional cloud/database targets such as BigQuery,
  Oracle, SQL Server and Warehouse. [README](../../README.md) · [Core registration](../../pyproject.toml) ·
  [Database registration](../../plugins/shape-databases/pyproject.toml) · [Fabric registration](../../plugins/shape-fabric/pyproject.toml)

## Ranked work packages

Order favors the shared discovery contract, then existing implementations that can be exposed
with small changes. Begin arranging account fixtures for WP3 through WP8 during WP1. WP3 and
WP4 can proceed in parallel after WP2. WP5, WP6 and WP9 can proceed independently after WP1.
WP7 uses the Lakehouse routing from WP2 and the vendor findings from WP6 before finalizing
cloud type mappings. WP8 depends on WP5 and the backing-store path from WP4 or WP7.

### WP1. Define engine capabilities and baseline file workflows

Lane: [E1](lane_status/E1.md) (`lane/E1`).

- **Scope.** Inventory named and URI-routed adapters from installed entry points and core
  fallbacks. Specify how a caller discovers table reads, dataset catalogs, profiles, row writes,
  schema artifacts and live schema application. Include evidence kind, optional dependency
  availability, auth input and read/write permission boundaries. Reconcile the README with the
  registered sink inventory and link to the detailed sink guide. Keep adapter-specific behavior
  in the existing plugins.
- **Tests.** Exercise discovery through installed metadata and source-tree fallbacks. Use
  synthetic CSV and Parquet fixtures for typed empty output, profile, write/read, and the
  supported schema fidelity of each. Include CSV quoted values and explicit type overrides,
  and Parquet nested fields and nullability.
- **Acceptance.** A caller can select an explicit platform, operation and adapter without
  initiating sign-in or fetching rows. Capability claims match installed code. CSV explains
  inferred types and headers. Parquet recovers its typed schema from a zero-row artifact.
- **Live needs.** None for discovery and local files. Check live claims in the owning package.

### WP2. Register Fabric batch sinks and verify routing

Lane: [E2](lane_status/E2.md) (`lane/E2`).

- **Scope.** Register `SqlDatabaseSink`, `LakehouseSink` and `EventhouseSink` in
  `shape.sinks`. Use `sql-database://` and `eventhouse://` for their batch targets. Route a
  concrete OneLake Files destination explicitly and keep existing generic `abfss://` file
  writes and `delta+abfss://` table writes reachable. Preserve direct, publish, scale and
  emitter paths. Expose per-adapter auth, write modes and partial-write behavior.
- **Tests.** Assert installed discovery, URI precedence, Files/Tables routing, remote write
  confirmation and option validation, empty batches with supported schema, sanitized errors
  and existing CLI paths. Reuse Fabric sink and writer fixtures.
- **Acceptance.** The normal sink resolver writes to the intended Fabric target. A OneLake
  Files request lands a file. A Tables request uses Delta or gets a corrective error. Eventhouse
  batch writes and event emission resolve in their respective plugin groups.
- **Live needs.** Disposable Fabric SQL database, Lakehouse Files folder and KQL database.
  Write and read back a small fixture through the registered sink and clean up the test objects.

### WP3. Add Eventhouse catalog reads and KQL schema output

Lane: [E3](lane_status/E3.md) (`lane/E3`).

- **Scope.** Extract a metadata-only catalog from the existing table enumeration and schema
  requests. Share KQL type and identifier handling with the writer. Export deterministic
  table-create KQL with explicit diagnostics for unsupported relational constraints. Treat
  ingestion mappings and policies as separate, optional deployment steps.
- **Tests.** Cover empty and multiple tables, odd identifiers, malformed responses, restricted
  catalog access, KQL type conversion and paging or truncation errors in the data path. Assert
  catalog capture issues zero data queries and metadata sample counts stay separate.
- **Acceptance.** A caller can browse a database and plan KQL without reading rows. Applying
  the supported create artifact and reading the result returns equivalent table schemas.
- **Live needs.** Disposable Eventhouse. Exercise a reader and an authorized writer, apply
  KQL, ingest and read known rows, verify schema and query completeness, and clean up.

### WP4. Unify T-SQL discovery and verify endpoint behavior

Lane: [E4](lane_status/E4.md) (`lane/E4`).

- **Scope.** Expose the shared SQL catalog as a schema-only operation through the selected
  engine path for SQL Server, Azure SQL Database, Warehouse and Fabric SQL database. Pair
  their common reader with the correct sink and DDL dialect. Preserve enforced SQL keys
  and Warehouse informational keys as distinct evidence.
- **Tests.** Use SQL Server container and Fabric recorded fixtures for credentials, composite
  keys, nullability, escaped names, empty schema creation and partial failure. Assert catalog
  access performs no row sampling and that the intended writer is selected for each endpoint.
- **Acceptance.** Each endpoint can list schema objects, read a selected table, profile bounded
  rows, emit the matching DDL, create a table and write/read back data. Auth failures are
  actionable and redact secrets. Warehouse staging uses the storage audience independently
  of database sign-in.
- **Live needs.** SQL Server instance or container with real ODBC, Azure SQL Database and
  discrete Fabric Warehouse and SQL database fixtures. Test SQL login where supported and
  the supported Entra paths on cloud endpoints. Warehouse COPY needs writable staging and
  verification of staging cleanup.

### WP5. Expose semantic model folder and workspace reads

Lane: [E5](lane_status/E5.md) (`lane/E5`).

- **Scope.** Add schema-only access for a TMDL definition directory and a Power BI project
  with an unambiguous semantic model folder. Reuse the parser and preserve original identifiers,
  declared relationships, measures and roles with explicit omissions. Keep existing generation
  import behavior. Add workspace/item discovery and a documented external auth path. Use the
  supported Fabric semantic-model Get Definition surface for definitions if permissions and
  fidelity meet the contract. Reuse sempy for bounded reads with explicit identity and
  permission checks. A local model definition can describe its partitions. Actual rows require
  an authorized backing source or a deployed model. Keep partition expressions as metadata.
- **Tests.** Cover local project layout, multiple model folders, malformed files, quoted names,
  unsupported elements, workspace ID resolution, definition response failures and bounded DAX
  reads with mocked auth. Check denied reads and retained notebook behavior.
- **Acceptance.** A caller can open a model definition entirely offline. From outside a
  notebook, the caller can select a workspace model, read its schema, read bounded rows and
  profile a table or model under supported identities, with omissions and role constraints
  reported.
- **Live needs.** Disposable workspace model with relationships, measures and an access role.
  Exercise the supported external identity and a denied identity. Verify the definition, data
  access and row cap against known fixtures.

### WP6. Validate Snowflake and Databricks live reads

Lane: [E6](lane_status/E6.md) (`lane/E6`). Owner-run execution is pending.
See the [qualification runbook](R1-cloud-read-qualification.md).

- **Scope.** Exercise existing sources using the same public source and profile entry points
  a host uses. Capture what each connector and catalog actually return. Record evidence
  and fix any read, metadata or auth issues the runs reveal.
- **Tests.** Run table schema and Arrow reads with decimals, temporal and nested values,
  nulls and quoted identifiers. Verify bounded sampling, zero-row catalog profiles, declared
  key evidence, counts, auth failures and persisted profile output. Reproduce discrepancies
  in offline fixtures.
- **Acceptance.** Publish sanitized receipts for each platform covering schema, rows,
  bounded profile counts, permissions, connector version and cleanup. Update the pending-read
  status only for routes the live run verifies.
- **Live needs.** Owner-provisioned Snowflake warehouse and schema with read roles, and
  Databricks SQL warehouse and Unity Catalog schema with collected statistics. Use a writer
  to seed disposable fixtures and read them with separate least-privilege credentials. Exercise
  password/key-pair and token/OAuth modes as supported and record which modes ran.

### WP7. Export Snowflake and Delta schemas

- **Scope.** Add connection-free Snowflake and Databricks Delta schema output to the
  shared design path, reusing tested dialect mappings and constraint semantics from the
  database plugin. For Fabric Lakehouse, add metadata-only table discovery and produce
  schema output usable for an empty Delta transaction at the intended Tables path. Offer
  Spark SQL only where it can be applied in a supported Lakehouse runtime. Keep the SQL
  analytics endpoint a read surface. Update CLI and bridge dialect discovery together where
  applicable. Surface unsupported constraints and type conversions.
- **Tests.** Golden outputs for identifiers, decimal precision, timestamps, nested types,
  nullability, ordering and informational or unsupported constraints. Assert offline rendering
  does not resolve credentials. Round-trip an empty local Delta table and cover legacy and
  schema-enabled OneLake layouts using fixtures.
- **Acceptance.** An exported schema can create an empty Snowflake or Databricks Delta table,
  or initialize an empty Fabric Lakehouse Delta table. Reading the created schema preserves
  supported fields and reports any fidelity limit. Subsequent row loading succeeds without
  implicit schema changes.
- **Live needs.** Snowflake schema with create access, Databricks SQL warehouse with disposable
  Unity Catalog schema, and OneLake legacy and schema-enabled Lakehouse fixtures as supported.
  Create test objects, compare schema, write/read rows and clean up.

### WP8. Deploy semantic definitions and refresh backing data

- **Scope.** Reuse TMDL/BIM exports as local schema outputs. Add explicit workspace deployment
  of supported model definitions and a refresh flow for supported imported partitions. Send
  rows through the backing Lakehouse or SQL writer, then use the model's configured storage
  mode and refresh mechanism to expose them. Validate connection bindings, permissions and
  handling of failed or partial refreshes. Select supported workspace APIs and add the
  platform inventory entries required by the repository.
- **Tests.** Use recorded responses for create/update, conflicts, long-running operation polling,
  refresh success and failure, and reruns. Cover unsupported storage modes and failures before
  any mutation. Verify local export remains deterministic.
- **Acceptance.** A caller can export locally, create or update a disposable workspace model,
  write the fixture through its backing target and read the expected data from the model.
  Report model deployment, backing-table writes and refresh as separate outcomes.
- **Live needs.** Workspace capacity and model owner permissions, a backing Lakehouse or
  SQL database, configured bindings and refresh permissions. Verify query results, relationships
  and cleanup in the resulting workspace item.

### WP9. Register Excel and capture lookup evidence

- **Scope.** Register an Excel source for readable workbook selections and expose workbook
  metadata using the existing loader. Read a bounded set of static lookup formula patterns,
  starting with exact-match `XLOOKUP` and `VLOOKUP` against local ranges or table references.
  Preserve cached values and workbook limits. Describe candidate relationships with provenance
  and report unsupported, dynamic or external references. Do not evaluate formulas or
  follow external workbook links.
- **Tests.** Cover paths and file URIs, sheet/table/range selection, hidden sheets, malformed and
  oversized workbooks, duplicate headers, missing formula caches, exact and approximate
  lookups, ambiguous references and header-only schema output. Check that repeated evidence
  is deterministic and that duplicate target values cannot produce a declared foreign key.
- **Acceptance.** A caller can discover and read Excel through the source protocol, profile
  a sheet or workbook, and see lookup-derived candidates with source and target columns.
  Existing Excel output produces an independently readable workbook with the expected headers.
- **Live needs.** None. Use synthetic workbook fixtures with known formulas and cached values.
