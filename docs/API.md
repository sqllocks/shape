# Python API guide

Status: available (profiles, contracts and drift); experimental (other APIs).

[Generated public reference](https://docs.shapedata.ai/reference/api/) documents the exported module surfaces in addition to this guide. The site generates reference/api.md at build time.

Everything `import shape` exports (`shape.__all__`). Each signature below is the code's own
(without annotations); `tests/api/test_public_api.py` fails when one of them and the code
differ. Names are loaded on first use, so `import shape` stays cheap.

Stability: `profile`, `save`, `load`, `check` and `diff` are the early-access surface and keep
the forms below (`README.md`); the modules that are stable are listed in
`docs/specs/SHAPE_2.md` ("Stability levels") and `docs/API_STABILITY.md`. The generation,
model and query functions are documented as they behave today and may change.

## Engine capabilities

The experimental claims plugin adds command discovery for platform `synthetic-claims` and
operation `corrupt_claims`. Its command has no URI schemes; the operation names the plugin
callable. See [claim fixtures](plugins/claims.md).

```python
shape.engine_capabilities(*, platform=None, operation=None, adapter=None, host=None)
```

Returns a tuple of `EngineCapability` records from installed source and sink entry points,
core fallbacks, and direct Python workflows. Discovery uses only local registry and package
metadata. Use the exact platform, operation
and adapter IDs returned by the inventory. For example, Fabric Warehouse uses the
`mssql` reader and the `warehouse` writer even when both connect to the same Warehouse.

```python
import shape

writers = shape.engine_capabilities(
    platform="fabric-warehouse", operation="write_rows", adapter="warehouse"
)
```

Each record exposes `platform`, `name`, plugin `group`, owning `distribution`,
Python `target`, `registration`, and accepted URI `schemes`. When present,
`uri_schemes` lists the subset owned by the normal URI router. A direct workflow has no
plugin group. A `file` scheme can accept a local path or file URI and still require a format
or table selection. A shared scheme such as `mssql` can serve several explicitly selected
platforms. Use the platform ID to distinguish them. Resolve the selected adapter by name
with `PluginHost.get(group, name)` when executing the operation.

The T-SQL platforms share the `mssql` source. Select the platform explicitly and
pass its ID as `platform=` to `Source.read_catalog(uri, **options)`. Omit the
`table` query parameter to browse the selected schema. Each table in the result
has declared columns, an `arrow_schema`, a primary key and a catalog row count.
The catalog also includes declared foreign keys. The reader uses catalog views
and does not sample rows. Use `Source.profile_source` with `sample_rows=` for
bounded row evidence.

| Platform ID | Registered writer | DDL dialect | Key evidence |
|---|---|---|---|
| `sql-server` | `sqlserver` | `tsql` | `enforced` |
| `azure-sql-database` | `sqlserver` | `tsql` | `enforced` |
| `fabric-warehouse` | `warehouse` | `tsql-fabric-warehouse` | `declared_not_enforced` |
| `fabric-sql-database` | `sql-database` | `tsql` | `enforced` |

The applicable operations expose `key_enforcement`, and schema artifacts expose
`ddl_dialect`. Use the registered writer's `Sink.ddl` for the target's table
artifact. The capability describes the endpoint's constraint model. A declared key
does not certify sampled uniqueness or the state of a disabled constraint.

Eventhouse reports two planning operations under `platform="eventhouse"`.
`read_catalog` resolves to `Source.read_catalog(uri, **options)` and returns an ordered
catalog of tables with declared Arrow schemas and service row counts where available.
`schema_artifact` resolves to `Sink.ddl(uri, table, schema, **options)` and returns
offline KQL. See [Eventhouse catalog and export](plugins/fabric-writers.md#browse-and-export-eventhouse-schemas).

For `platform="semantic-model"`, the `tmdl` adapter opens a local definition
directory or Power BI project folder without signing in. The `semantic-model`
adapter lists visible workspace models or reads a selected model's definition
through `Source.read_catalog`. Its row and profile operations use semantic link.
[Semantic model source examples](SEMANTIC_MODEL.md#browse-semantic-model-definitions)

| Operation | What it exposes |
|---|---|
| `read_table` | Rows from a selected table or file |
| `read_schema` | Fields for a selected table or file |
| `read_catalog` | Dataset metadata, with keys and relationships where provided by the owning call |
| `profile` | Evidence derived from observed rows, with counts or metadata where the provider supplies them |
| `write_rows` | Output through the owning sink |
| `schema_artifact` | A schema-bearing artifact such as a header, typed file, model definition or offline DDL |
| `apply_schema` | Target table creation via an existing creating write mode and explicit schema |

The operation filter selects records and preserves their full `operations` tuple.
Each operation identifies its `evidence_kind`, existing `entry_point`, auth inputs,
required access, local dependency metadata and applicable notes. `live_validation`
reports per-operation qualification when tracked. Snowflake and Databricks read and
profile operations report `pending` until Owner-run R1 qualification. Local driver
availability is independent of that status. Fabric batch writes
also report `write_modes` and `partial_write` behavior. Connection-free
`Sink.ddl` can be usable even when the adapter's database driver is missing. Fabric SQL
DDL still requires the SQL Server plugin.
Adapter availability is `dependencies_present`, `missing_dependencies`, `conditional`,
`blocked` or `unverified`. For adapters with multiple input routes, `dependency_options`
lists each route and its default package requirements. For example, OneLake Tables use
`deltalake` and OneLake Files use `adlfs` by default. Local `iceberg+file` catalogs also
require SQLAlchemy. A `conditional` adapter has at least
one route whose packages are present and another with missing packages. Use the selected
operation's requirements for execution. Native drivers, credentials and live permissions
are checked by the owning execution path. Unrecognized third-party registrations appear
with identity and unverified availability.

### Profiling from an adapter

For CSV, Parquet and other supported local inputs, pass the local path to `shape.profile`.
Convert a file URI to its local path first. For JSON, XML, Arrow IPC streams, X12 and HL7 v2,
read the selected
table through the adapter, construct the Arrow table with
`pa.Table.from_batches(source.read(uri, **options), source.schema(uri, **options))`,
and pass that table to `shape.profile`. Use the same selection options for schema and rows.

### CSV and Parquet

For an empty file, call the CSV or Parquet sink with an empty batch iterable and
`schema=arrow_schema`. CSV writes the column names as headers. At read time it
infers types from the data or uses `csv={"column_types": {"column": "string"}}`
on the source. Use `types={"column": "string"}` when profiling the file. CSV schema
inspection may read sample values for inference and cannot recover persisted types,
nullability or relational keys.

Parquet writes supported Arrow physical fields into the file schema even with zero rows.
The source reads that schema from metadata, including nested fields and nullability.
Parquet file schema carries no relational key contract. Profiles for both formats describe
the rows the caller reads. See the [sources guide](SOURCES.md) and [sink guide](SINKS.md).

## Profiles

<!-- example: 0 -->

Call signature:

```python
shape.profile(source, *, name=None, version=None, as_of=None, delimiter=None, encoding=None, quotechar=None, header=True, string_columns=(), types=None, infer_types='auto', reference_pairs=None, joint=None, sheet=None, include_hidden=False, sketches=False, univariate=False, multivariate=False, sample=None, sample_method='random', sample_seed=None, decisions=None, validators=None, time_column=None, sample_rows=None, tables=None)
```

Profiles `source` and returns a `Profile`. `source` is a path (CSV, Parquet, JSONL, `.xlsx`, a
Delta table directory, a glob or a directory of files), a `pyarrow.Table`, a
`pandas.DataFrame`, a list of row dicts, or a `dict` of such sources for several tables (with
foreign-key detection). Installed database sources also accept PostgreSQL/MySQL URIs;
`sample_rows` bounds each database table sample (default 1000; 0 is catalog only), and
`tables` selects schema table names. Database connection settings use the plugin credential
and TLS rules (`plugins/shape-databases/README.md`). Every argument after `source` is keyword-only. `version` and `as_of`
select a Delta table version (`README.md`); `delimiter`, `encoding`, `quotechar` and `header`
are CSV options (`docs/PROFILING_NOTES.md`); `reference_pairs` and `joint` control the joint
analysis (`docs/JOINT.md`); `sheet` and `include_hidden` select workbook sheets
(`docs/EXCEL.md`); `string_columns`, `types` and `infer_types` keep identifier columns as text
(`docs/PROFILING_NOTES.md`); `sketches` keeps the mergeable sketch state
(`docs/PROFILE_MERGE.md`); `univariate=True` adds the univariate depth fields to numeric columns
(`docs/PROFILING_NOTES.md`; off by default). `sample`, `sample_method` and `sample_seed` profile
a sample of each table and `decisions` applies the accepted `type` decisions of a decision file
(`docs/PROFILING_NOTES.md`, "Sampling" and "Type inference"); `sketches` cannot be combined with
`sample`. `multivariate=True` adds the multivariate entries of the joint analysis (`docs/JOINT.md`;
off by default). `validators` (`{column: kind}`) records how many values of a column are valid codes
(`docs/REFERENCE_PACKS.md`). `time_column` names the column the seasonality of numeric columns is
measured along, with `univariate=True` (`docs/PROFILING_NOTES.md`).

A `Profile` has `to_dict()` (the full profile), `summary()` (a small JSON-safe dict),
`to_html()` (a self-contained report), `name`, `tables`, `is_dataset` and `provenance`.

Raises `FileNotFoundError` for a missing path and `SourceError` (a `ValueError`) for an
unsupported or empty source.

<!-- example: 1 -->

Call signature:

```python
shape.save(p, path, capture='safe', *, k=5, column_k=None, classifications=None, vault=None, vault_policy=None, kek=None)
```

Writes the profile `p` to the `.shape` artifact `path` and returns its content id (sha256).
`capture='safe'` (the default) keeps statistics and formats only for a sensitive column and
category values only where each category has at least `k` rows (`column_k`, `classifications`);
`capture='full'` keeps real values and the sketch state, and must not be shared
(`docs/PRIVACY_MODEL.md`). With `vault`, `vault_policy` and `kek` (a key reference, never the
key) a safe capture also writes the value vault of the values it withheld (`docs/VAULT.md`).
Raises `TypeError` when `p` is not a `Profile`.

<!-- example: 2 -->

Call signature:

```python
shape.load(path)
```

Reads a `.shape` profile artifact written by `save` and returns the `Profile`. Every defect of
the file raises `ArtifactError` (a `ShapeError`); a missing file raises `FileNotFoundError`.

## Contracts and drift

<!-- example: 3 -->

Call signature:

```python
shape.check(profile, contract, data=None, *, strict=False, enforce_learned=False)
```

Checks a profile against a v1 contract, a `dict` or the path to a JSON file, and returns a
`CheckResult` with `passed` (bool), `violations` (a list of
`{column, rule, expected, observed}`) and `to_dict()`. Every rule is optional; a profile of
several tables needs a contract with a `tables` object. `data` (tables read with
`shape.quality.load_tables`) is what the contract's `timeseries` and `reconcile` rules check
(`docs/VERIFY.md`). A rule that needs a value a safe capture left out is listed in
`not_evaluable` (and `passed` is false). When the contract declares a rule `strength`, a broken
rule that does not fail the check is in `warnings`; `strict=True` puts every broken rule in
`violations`, and `enforce_learned=True` makes `learned` rules fail the check (`docs/CONTRACTS.md`).
A malformed contract raises `ContractError` (a `ValueError`).

<!-- example: 4 -->

Call signature:

```python
shape.diff(baseline, current, *, thresholds=None, ignore_columns=None, column_thresholds=None, only_columns=None, policy=None, planned=None, on=None, source=None, fail_on=None)
```

Compares two profiles (a stream window profile or a profile document works too) with the
defaults in `docs/DRIFT.md` and returns a `DiffResult` with `drifted` (bool), `changes` (a list
of `{column, kind, baseline, current, severity, score}`) and `to_dict()`. Every argument after
`current` is keyword-only. `planned`, `on` and `source` apply planned changes
(`docs/PLANNED_CHANGES.md`); `fail_on` and the change classes are in `docs/DRIFT.md`
("Change classes"). `not_evaluable` lists the comparisons a safe capture made impossible
(never drift), and `notes` says when the two profiles were sampled differently. `shape.diff` is
also the `shape.diff` package; calling it runs this function.

<!-- example: 5 -->

Call signature:

```python
shape.types_report(profile, contract=None, min_confidence=0.99)
```

The columns of `profile` whose declared, inferred or contract types disagree, as a list of dicts
(`table`, `column`, `kind`, `declared`, `inferred`, `confidence`, `option`, `message`); what
`shape types` prints (`docs/PROFILING_NOTES.md`, "Type inference").

## Generation

<!-- example: 6 -->

Call signature:

```python
shape.generate(shape, n=None, seed=None, relationships=None, *, scale=None, mode=None, mixed_copula=False, identifiers=None)
```

What `shape` is decides the form:

| `shape` | Result | Arguments used |
|---|---|---|
| a domain name, a `GenSchema` or a generation schema `dict` (with `"tables"`) | `GenerationResult` (`result.tables`, `result["table"]`) | `seed` (default: the schema's), `scale` (a preset name), `mode` (`3nf` or `star`, domains only), `identifiers` |
| a profile or its `to_dict()` | `GenerationResult` | `n` (row count of a one-table profile), `seed`, `scale`, `identifiers` |
| any other mapping: an evidence document `{"rows": ..., "columns": {...}}` | `(columns, GenerationReport)` | `n`, `seed` (default 0), `relationships` |

Arguments a form does not use are ignored (issue #251). The `shape.Shape` model is not
generation input.

`identifiers` is the run switch of the identifier values (`docs/GENERATION_STRATEGIES.md`,
"Values that cannot belong to a real person"): `"reserved"` or `"realistic"`. Left out, the
schema's top-level `"identifiers"` applies, else `reserved`; a column's own `domains` or `range`
key wins over both. `realistic` prints one line on standard error. Any other value raises
`ValueError`, for every form (an evidence document has no identifier columns, so the switch
changes nothing there). An unknown domain raises `DomainNotFoundError` (a `ShapeError`).

<!-- example: 7 -->

Call signature:

```python
shape.plan(shape)
```

Returns a `ReconstructionPlan`: what data generated from `shape` (a profile, its `to_dict()` or
an evidence document) keeps and what it does not, as `PlanItem(evidence, status, reason)`.

<!-- example: 8 -->

Call signature:

```python
shape.certify(target, observed, **kwargs)
```

Scores how well the evidence document `observed` matches `target` and returns a
`FidelityCertificate` (`score`, `dimensions`, `degraded`, `unavailable`). `kwargs` are
`degraded` and `unavailable` (tuples of evidence names). Both inputs are evidence documents,
not profiles.

<!-- example: 9 -->

Call signature:

```python
shape.timeline(versions)
```

Returns a `ShapeTimeline` over `versions` (objects with `version`, `at` and `shape`, such as
`shape.generation.timeline.VersionedShape`): `shape_at(t)`, `generate_at`, `generate_range`
and `changes()`. Raises `ValueError` for no versions or two at the same time.

## Shape models and queries

<!-- example: 10 -->

Call signature:

```python
shape.query(shape, expression)
```

Evaluates a Shape Query over a Shape model document (v2, or a v1 capture migrated on read):
`rows`, `rows("table")`, `column("name")`, `classification("name")` or
`relationship("a", "b")`, each with an optional `.field.field` path. An unsupported expression
raises `ShapeQueryError` (SH2-028); a document that is not a model, such as a profile, raises
`ModelError`. No code is evaluated (SH2-029). `shape.query` is also the `shape.query` package.

<!-- example: 11 -->

Call signature:

```python
shape.view(shape)
```

Returns a `ShapeView` with `query`, `column`, `relationship` and `classification` methods over
the same documents. The document is read on the first call.

<!-- example: 12 -->

Call signature:

```python
shape.ShapeBuilder()
```

Builds an immutable `Shape`: `add_field(FieldType)`, `add_evidence(key, Evidence)` and
`join_sensitivity(Sensitivity)` return the builder; `finalize()` returns the `Shape`.

<!-- example: 13 -->

Call signature:

```python
shape.Shape(shape_id, fields, sensitivity=<factory>, evidence=<factory>)
```

An immutable Shape model: a UUID, a tuple of `FieldType`, a `Sensitivity` and a read-only
mapping of `Evidence`.

<!-- example: 14 -->

Call signature:

```python
shape.Evidence(provenance, value, method=None)
```

One piece of evidence with its `Provenance` and the method that produced it.

`shape.Provenance` is a string enum: `OBSERVED`, `INFERRED`, `DECLARED`, `DERIVED`,
`INTERPOLATED` and `EXTRAPOLATED`.

<!-- example: 15 -->

Call signature:

```python
shape.Sensitivity(classifications=<factory>, categories=<factory>, compartments=<factory>, restrictions=<factory>)
```

Sensitivity labels, four frozensets of strings (empty by default). `join(*others)` is their
union and `dominates(other)` is true when every set is a superset.

## Types

<!-- example: 16 -->

Call signature:

```python
shape.LogicalType(kind, bit_width=None, precision=None, scale=None, unit=None, timezone=None, value_type=None, key_type=None, fields=())
```

An immutable logical type. `decimal` needs `precision` and `scale`, `list` and `large_list`
need `value_type`, `map` needs `key_type` and `value_type`; otherwise `ValueError`. Other kinds
are not validated (issue #260).

<!-- example: 17 -->

Call signature:

```python
shape.FieldType(name, logical_type, nullable=True)
```

A named, typed field.

<!-- example: 18 -->

Call signature:

```python
shape.from_arrow_type(data_type)
```

Converts a `pyarrow.DataType` to a `LogicalType` without silent narrowing; an unsupported type
(`null`, `float16`, dictionary, union, ...) raises `ShapeTypeError`.

<!-- example: 19 -->

Call signature:

```python
shape.schema_from_arrow(schema)
```

Converts a `pyarrow.Schema` to a tuple of `FieldType`, one per field, in order.

## Errors

`shape.errors` defines `ShapeError`, the base of the expected failures, and its subclasses
`ShapeTypeError`, `ShapeSchemaError`, `ShapeSecurityError` and `ShapeCapabilityError`.
`ArtifactError`, `DomainNotFoundError` and the registry errors derive from it; `ContractError`,
`SourceError`, `ShapeQueryError` and `ModelError` derive from `ValueError` only (issue #249).
Wrong argument types can raise `AttributeError` (issue #249).

## Typing

The package ships `py.typed` and a stub for its native kernel, so type checkers use the
annotations; `shape/__init__.py` declares every name above for them.
