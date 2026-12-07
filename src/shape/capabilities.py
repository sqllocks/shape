"""Account-free discovery of the engine's registered and direct workflows."""

from __future__ import annotations

from dataclasses import dataclass, replace
from importlib import metadata
from typing import Literal

from shape.plugins.host import PluginHost, default_host

_Operation = Literal[
    "ontology_claims",
    "claim_difficulty",
    "partition_claims",
    "check_claim_holdout",
    "omit_claim_fact",
    "structure_claims",
    "score_claims",
    "render_claims",
    "corrupt_claims",
    "read_table",
    "read_schema",
    "read_catalog",
    "profile",
    "write_rows",
    "schema_artifact",
    "apply_schema",
]
_Availability = Literal[
    "dependencies_present", "missing_dependencies", "conditional", "unverified", "blocked"
]


@dataclass(frozen=True, slots=True)
class DependencyOption:
    """A supported input route and its default Python package requirements."""

    name: str
    dependencies: tuple[str, ...]
    missing_dependencies: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class OperationCapability:
    """An operation's evidence, existing callable, auth inputs and required access."""

    name: _Operation
    evidence_kind: str
    entry_point: str
    auth_inputs: tuple[str, ...]
    permission: str
    notes: str = ""
    dependencies: tuple[str, ...] = ()
    missing_dependencies: tuple[str, ...] = ()
    dependency_options: tuple[DependencyOption, ...] = ()
    write_modes: tuple[str, ...] = ()
    partial_write: str = ""
    key_enforcement: Literal["enforced", "declared_not_enforced"] | None = None
    ddl_dialect: str | None = None
    live_validation: Literal["pending", "verified"] | None = None


@dataclass(frozen=True, slots=True)
class EngineCapability:
    """One platform and adapter pairing from the registry or a direct Python workflow.

    Schemes describe supported input for the named adapter. Availability describes local Python
    package metadata and known host blocks or load errors. Native drivers, credentials,
    permissions and services are checked by the owning adapter during execution.
    """

    platform: str | None
    name: str
    group: str | None
    target: str
    distribution: str
    registration: str
    schemes: tuple[str, ...]
    operations: tuple[OperationCapability, ...]
    dependencies: tuple[str, ...]
    missing_dependencies: tuple[str, ...]
    availability: _Availability
    dependency_options: tuple[DependencyOption, ...] = ()
    uri_schemes: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class _Adapter:
    platforms: tuple[str, ...]
    schemes: tuple[str, ...]
    operations: tuple[OperationCapability, ...]
    dependencies: tuple[str, ...] = ()
    dependency_options: tuple[tuple[str, tuple[str, ...]], ...] = ()
    uri_schemes: tuple[str, ...] | None = None


_FILE = ("file",)
_FILE_READ = "Read the local file."
_FILE_WRITE = "Create or replace the local output."
_ROWS = "Read rows in the selected table and access its metadata."
_SCHEMA = "Read schema metadata for the selected table."
_WRITE = "Write rows and grant DDL permissions if the selected write mode changes tables."
_STORAGE = ("credential", "token", "runtime identity")
_SQL = ("ODBC SQL login", "ODBC connection", "Entra credential or token")
_FABRIC_DDL_DEPENDENCIES = ("sqllocks-shape-sqlserver",)
_FABRIC_SQL_DEPENDENCIES = (*_FABRIC_DDL_DEPENDENCIES, "pyodbc")
_SQL_PLATFORMS = ("sql-server", "azure-sql-database")
_SQL_READ_PLATFORMS = (*_SQL_PLATFORMS, "fabric-sql-database", "fabric-warehouse")
_CSV = "Headers store names. Types are inferred or supplied through explicit column types."
_PARQUET = "The footer preserves supported physical types and nullability, including nested fields."
_ARROW_PROFILE = "Build an Arrow table from Source.read and Source.schema, then profile that table."
_ICEBERG_CATALOGS = (("iceberg", ()), ("iceberg+file", ("sqlalchemy",)))


def _source(
    platforms: tuple[str, ...],
    schemes: tuple[str, ...] = _FILE,
    *,
    evidence: str = "physical_schema",
    auth: tuple[str, ...] = (),
    dependencies: tuple[str, ...] = (),
    dependency_options: tuple[tuple[str, tuple[str, ...]], ...] = (),
    profile: str = "shape.profile",
    profile_notes: str = "",
    catalog: str = "",
    catalog_notes: str = "",
    notes: str = "",
    local: bool = False,
) -> _Adapter:
    local = local or schemes == _FILE
    rows = _FILE_READ if local else _ROWS
    operations: tuple[OperationCapability, ...] = (
        OperationCapability("read_table", "rows", "Source.read", auth, rows),
        OperationCapability(
            "read_schema", evidence, "Source.schema", auth, _FILE_READ if local else _SCHEMA, notes
        ),
        OperationCapability("profile", "observed_rows", profile, auth, rows, profile_notes),
    )
    if catalog:
        operations += (
            OperationCapability(
                "read_catalog",
                "declared_metadata",
                catalog,
                auth,
                "Read catalog metadata and view the objects in scope.",
                catalog_notes,
            ),
        )
    return _Adapter(platforms, schemes, operations, dependencies, dependency_options)


def _sink(
    platforms: tuple[str, ...],
    schemes: tuple[str, ...] = _FILE,
    *,
    auth: tuple[str, ...] = (),
    dependencies: tuple[str, ...] = (),
    dependency_options: tuple[tuple[str, tuple[str, ...]], ...] = (),
    write_dependencies: tuple[str, ...] = (),
    artifact: str = "",
    notes: str = "",
    ddl: bool = False,
    ddl_dependencies: tuple[str, ...] = (),
    apply: bool = False,
    write_modes: tuple[str, ...] = (),
    partial_write: str = "",
    uri_schemes: tuple[str, ...] | None = None,
    permission: str = "",
    schema_permission: str = "Create or replace the target table as required by the write mode.",
) -> _Adapter:
    access = permission or (_FILE_WRITE if schemes == _FILE else _WRITE)
    operations: tuple[OperationCapability, ...] = (
        OperationCapability(
            "write_rows",
            "rows",
            "Sink.write",
            auth,
            access,
            write_modes=write_modes,
            partial_write=partial_write,
            dependencies=write_dependencies,
        ),
    )
    if artifact:
        operations += (
            OperationCapability(
                "schema_artifact",
                artifact,
                "Sink.write",
                auth,
                access,
                notes,
            ),
        )
    if ddl:
        operations += (
            OperationCapability(
                "schema_artifact",
                "ddl",
                "Sink.ddl",
                (),
                "None.",
                dependencies=ddl_dependencies,
            ),
        )
    if apply:
        operations += (
            OperationCapability(
                "apply_schema",
                "physical_schema",
                "Sink.write",
                auth,
                schema_permission,
                "Pass an empty batch iterable and an explicit schema with a creating write mode.",
            ),
        )
    return _Adapter(platforms, schemes, operations, dependencies, dependency_options, uri_schemes)


def _database(
    platform: str,
    schemes: tuple[str, ...],
    dependencies: tuple[str, ...],
    auth: tuple[str, ...],
    *,
    live_read_pending: bool = False,
) -> tuple[_Adapter, _Adapter]:
    source = _source(
        (platform,),
        schemes,
        dependencies=dependencies,
        auth=auth,
        profile="Source.profile_database",
        catalog="Source.profile_database",
        catalog_notes=(
            "Use sample_rows=0 and leave exact_counts disabled."
            if platform == "oracle"
            else "Use sample_rows=0."
        ),
    )
    if live_read_pending:
        source = replace(
            source,
            operations=tuple(replace(op, live_validation="pending") for op in source.operations),
        )
    return source, _sink(
        (platform,), schemes, dependencies=dependencies, auth=auth, ddl=True, apply=True
    )


_POSTGRES = _database(
    "postgresql", ("postgresql", "postgres"), ("psycopg",), ("URI login", "connection")
)
_MYSQL = _database("mysql", ("mysql",), ("pymysql",), ("URI login", "connection"))
_SNOWFLAKE = _database(
    "snowflake",
    ("snowflake",),
    ("snowflake-connector-python",),
    ("user and password", "key pair"),
    live_read_pending=True,
)
_DATABRICKS = _database(
    "databricks",
    ("databricks",),
    ("databricks-sql-connector",),
    ("token", "OAuth client credentials"),
    live_read_pending=True,
)
_ORACLE = _database(
    "oracle", ("oracle", "tcps"), ("oracledb",), ("URI login", "connection", "wallet")
)
_BIGQUERY = _database(
    "bigquery",
    ("bigquery",),
    ("google-cloud-bigquery", "google-cloud-bigquery-storage"),
    ("credentials reference", "application default credentials", "connection"),
)
_DATABASES = {
    "postgres": _POSTGRES,
    "mysql": _MYSQL,
    "snowflake": _SNOWFLAKE,
    "databricks": _DATABRICKS,
    "oracle": _ORACLE,
    "bigquery": _BIGQUERY,
}

# Keyed by the distribution owning the installed entry point or core fallback. Discovery uses
# the host's active registration. Other distributions can be listed without executing their code.
_SOURCES = {
    "sqllocks-shape": {
        "csv": _source(("csv",), evidence="inferred_schema", notes=_CSV),
        "parquet": _source(("parquet",), notes=_PARQUET),
        "ipc": _source(("arrow-ipc",), profile_notes=_ARROW_PROFILE),
        "jsonl": _source(("jsonl",), evidence="inferred_schema"),
        **{
            n: _source((n,), evidence="inferred_schema", profile_notes=_ARROW_PROFILE)
            for n in ("json", "xml")
        },
        "delta": _source(
            ("delta", "fabric-lakehouse"),
            ("delta+abfss", "delta+abfs", "file"),
            auth=_STORAGE,
            dependencies=("deltalake",),
        ),
        "abfss": _source(
            ("adls-gen2", "fabric-lakehouse"),
            ("abfss", "abfs"),
            auth=_STORAGE,
            dependencies=("adlfs",),
            evidence="format_dependent_schema",
        ),
        "iceberg": _source(
            ("iceberg",),
            ("iceberg", "iceberg+file"),
            auth=("catalog credential references",),
            dependencies=("pyiceberg",),
            dependency_options=_ICEBERG_CATALOGS,
            profile="Source.profile_source",
        ),
    },
    "sqllocks-shape-sqlserver": {
        "mssql": _source(
            _SQL_READ_PLATFORMS,
            ("mssql",),
            evidence="declared_metadata",
            auth=_SQL,
            dependencies=("pyodbc",),
            profile="Source.profile_source",
            profile_notes="Pass a schema or table URI and a sample_rows limit per table.",
            catalog="Source.read_catalog",
            catalog_notes="Pass the selected platform ID in the source options for key evidence.",
        ),
    },
    "sqllocks-shape-fabric": {
        "onelake": _source(
            ("fabric-lakehouse",),
            ("onelake",),
            auth=_STORAGE,
            evidence="format_dependent_schema",
            dependency_options=(("Tables", ("deltalake",)), ("Files", ("adlfs",))),
            notes="Select a Tables table or a Files input.",
        ),
        "eventhouse": _source(
            ("eventhouse",),
            ("eventhouse",),
            evidence="declared_metadata",
            auth=("token", "credential", "SHAPE_EVENTHOUSE_TOKEN", "Entra identity"),
            dependency_options=(
                ("supplied token or credential", ()),
                ("default Entra credential", ("azure-identity",)),
            ),
            profile_notes="Pass an Eventhouse URI naming a database or table.",
            catalog="Source.read_catalog",
            catalog_notes="Read table definitions and row counts through KQL management commands.",
        ),
        "semantic-model": _Adapter(
            ("semantic-model",),
            ("semantic-model",),
            (
                OperationCapability(
                    "read_catalog",
                    "declared_metadata",
                    "Source.read_catalog",
                    ("Fabric Entra credential", "Fabric sign-in"),
                    "List visible workspace models. Get Definition requires read and write access.",
                ),
                OperationCapability(
                    "read_schema",
                    "declared_metadata",
                    "Source.schema",
                    ("semantic-link notebook identity", "semantic-link service principal"),
                    _SCHEMA,
                    dependencies=("semantic-link-sempy",),
                ),
                OperationCapability(
                    "read_table",
                    "rows",
                    "Source.read",
                    ("semantic-link notebook identity", "semantic-link service principal"),
                    "Access the model and run DAX. Service principal reads use a row cap.",
                    "Named roles use the notebook identity.",
                    dependencies=("semantic-link-sempy",),
                ),
                OperationCapability(
                    "profile",
                    "observed_rows",
                    "Source.profile_model",
                    ("semantic-link notebook identity", "semantic-link service principal"),
                    "Access the model, query data and read TOM metadata.",
                    "Pass a model or table URI and a max_rows cap per table.",
                    dependencies=("semantic-link-sempy",),
                ),
            ),
        ),
        "tmdl": _Adapter(
            ("semantic-model",),
            ("tmdl",),
            (
                OperationCapability(
                    "read_catalog",
                    "declared_metadata",
                    "Source.read_catalog",
                    (),
                    _FILE_READ,
                    "Open a TMDL definition directory or a Power BI project folder.",
                ),
                OperationCapability(
                    "read_schema",
                    "declared_metadata",
                    "Source.schema",
                    (),
                    _FILE_READ,
                    "Pass a declared table name. Partition expressions are metadata.",
                ),
            ),
        ),
    },
    "sqllocks-shape-databases": {
        **{name: pair[0] for name, pair in _DATABASES.items()},
        "postgresql": _POSTGRES[0],
    },
    "sqllocks-shape-integrations": {
        "duckdb": _source(("duckdb",), ("duckdb",), dependencies=("duckdb",), local=True),
    },
    "sqllocks-shape-healthcare-standards": {
        n: _source(
            (n,), (n, "file"), evidence="inferred_schema", local=True, profile_notes=_ARROW_PROFILE
        )
        for n in ("x12", "hl7v2")
    },
}

_COPY = "Grant write and applicable DDL permissions, plus separate access to COPY staging."
_SINKS = {
    "sqllocks-shape": {
        "csv": _sink(("csv",), artifact="headers", notes=_CSV),
        "tsv": _sink(("tsv",), artifact="headers", notes=_CSV),
        "jsonl": _sink(("jsonl",)),
        "parquet": _sink(("parquet",), artifact="physical_schema", notes=_PARQUET),
        "ipc": _sink(("arrow-ipc",), artifact="physical_schema"),
        "excel": _sink(("excel",), artifact="headers", dependencies=("openpyxl",)),
        "sql": _sink(("sql-script",), artifact="ddl", notes="Supply a schema and empty batches."),
        "delta": _sink(
            ("delta", "fabric-lakehouse"),
            ("file", "delta+abfss", "delta+abfs"),
            auth=_STORAGE,
            dependencies=("deltalake",),
            apply=True,
            permission="Write data files and publish a transaction in the Delta log.",
            schema_permission="Create the table path and publish the schema in the Delta log.",
        ),
        "abfss": _sink(
            ("adls-gen2", "fabric-lakehouse"),
            ("abfss", "abfs"),
            auth=_STORAGE,
            dependencies=("adlfs",),
            permission="Write and publish files in the storage folder.",
        ),
        "fabric-mirror": _sink(
            ("fabric-open-mirroring",),
            ("file", "abfss", "abfs"),
            auth=_STORAGE,
            permission="Write the mirror landing files.",
            dependency_options=(("local", ()), ("abfss", ("adlfs",))),
        ),
        "iceberg": _sink(
            ("iceberg",),
            ("iceberg", "iceberg+file"),
            auth=("catalog credential references",),
            dependencies=("pyiceberg",),
            dependency_options=_ICEBERG_CATALOGS,
            apply=True,
            schema_permission="Create the table in its catalog and write its storage metadata.",
        ),
    },
    "sqllocks-shape-fabric": {
        "sql-database": _sink(
            ("fabric-sql-database",),
            ("sql-database",),
            auth=("connection_string", "connection", "credential", "token"),
            dependencies=_FABRIC_SQL_DEPENDENCIES,
            ddl=True,
            ddl_dependencies=_FABRIC_DDL_DEPENDENCIES,
            apply=True,
            write_modes=("create", "append", "truncate", "replace", "upsert"),
            partial_write="The default table transaction rolls back on failure. With commit_rows, "
            "committed chunks remain.",
        ),
        "lakehouse": _sink(
            ("fabric-lakehouse",),
            ("abfss", "onelake", "file"),
            uri_schemes=("onelake",),
            auth=("credential", "filesystem", "runtime identity"),
            dependency_options=(("local", ()), ("OneLake or ABFSS", ("adlfs",))),
            permission="Create or replace files in the selected OneLake Files folder.",
            artifact="format_dependent_schema",
            notes="An explicit schema produces an empty Parquet file with physical types or a "
            "CSV file with headers.",
            write_modes=("overwrite",),
            partial_write="Local files are replaced atomically. Remote writes remove a failed "
            "file when cleanup succeeds, including a failed overwrite. Other files remain.",
        ),
        "eventhouse": _sink(
            ("eventhouse",),
            ("eventhouse",),
            auth=("token", "credential", "SHAPE_EVENTHOUSE_TOKEN", "Entra identity"),
            dependency_options=(
                ("supplied token or credential", ()),
                ("default Entra credential", ("azure-identity",)),
            ),
            permission="Manage table schema and ingestion policy, then ingest into the table.",
            ddl=True,
            apply=True,
            schema_permission="Create or change the table schema, mapping and ingestion policy.",
            write_modes=("create", "append", "truncate", "replace"),
            partial_write="KQL changes and accepted ingestion requests remain after a later "
            "failure. The writer reports accepted requests and does not deduplicate.",
        ),
        "sqlserver": _sink(
            _SQL_PLATFORMS,
            ("mssql", "sqlserver"),
            auth=_SQL,
            dependencies=_FABRIC_SQL_DEPENDENCIES,
            ddl=True,
            ddl_dependencies=_FABRIC_DDL_DEPENDENCIES,
            apply=True,
        ),
        "warehouse": _sink(
            ("fabric-warehouse",),
            ("warehouse",),
            auth=(*_SQL, "staging storage credential"),
            dependencies=_FABRIC_SQL_DEPENDENCIES,
            ddl=True,
            ddl_dependencies=_FABRIC_DDL_DEPENDENCIES,
            apply=True,
            permission=_COPY,
            write_dependencies=("adlfs",),
        ),
        "synapse": _sink(
            ("azure-synapse",),
            ("synapse",),
            auth=(*_SQL, "staging storage credential"),
            dependencies=_FABRIC_SQL_DEPENDENCIES,
            ddl=True,
            ddl_dependencies=_FABRIC_DDL_DEPENDENCIES,
            permission=_COPY,
            write_dependencies=("adlfs",),
        ),
    },
    "sqllocks-shape-databases": {
        **{name: pair[1] for name, pair in _DATABASES.items()},
        "duckdb": _sink(
            ("duckdb",),
            ("duckdb",),
            dependencies=("duckdb",),
            permission=_FILE_WRITE,
            apply=True,
            schema_permission="Write the database file and create its table.",
        ),
    },
    "sqllocks-shape-dbt": {"dbt-seeds": _sink(("dbt",), ("dbt",), permission=_FILE_WRITE)},
    "sqllocks-shape-healthcare-standards": {
        **{f"x12-{n}": _sink(("x12",)) for n in ("837p", "837i", "835", "834", "277ca")},
        "fhir-ndjson": _sink(("fhir",)),
        "fhir-bundle": _sink(("fhir",)),
        "omop": _sink(("omop",)),
        "ncpdp": _sink(("ncpdp",)),
    },
}

_REGISTRATIONS = {
    "shape.sources": _SOURCES,
    "shape.sinks": _SINKS,
    "shape.commands": {
        "sqllocks-shape-claims": {
            "claims": _Adapter(
                ("synthetic-claims",),
                (),
                (
                    OperationCapability(
                        "ontology_claims",
                        "synthetic_ground_truth",
                        "shape_claims.ontology.prepare",
                        (),
                        "Read explicitly downloaded local occupation tables.",
                        "Experimental; attributed labels with invented numeric facts.",
                    ),
                    OperationCapability(
                        "claim_difficulty",
                        "synthetic_ground_truth",
                        "shape_claims.difficulty.with_difficulty",
                        (),
                        "No external access.",
                        "Experimental magnitude dial; units depend on corruption kind.",
                    ),
                    OperationCapability(
                        "check_claim_holdout",
                        "synthetic_ground_truth",
                        "shape_claims.splits.check_holdout",
                        (),
                        "Read local synthetic claim items.",
                        "Experimental check for sealed canaries, copied text and shared keys.",
                    ),
                    OperationCapability(
                        "partition_claims",
                        "synthetic_ground_truth",
                        "shape_claims.splits.partition",
                        (),
                        "Read synthetic claim keys and write split metadata.",
                        "Experimental stable key splits with sealed markers.",
                    ),
                    OperationCapability(
                        "omit_claim_fact",
                        "synthetic_ground_truth",
                        "shape_claims.structure.omitted_facts",
                        (),
                        "Read validated synthetic controls.",
                        "Experimental unsupported evidence variants.",
                    ),
                    OperationCapability(
                        "structure_claims",
                        "synthetic_ground_truth",
                        "shape_claims.structure.structure",
                        (),
                        "Read synthetic related fact tables.",
                        "Experimental joined, partial and distracting evidence.",
                    ),
                    OperationCapability(
                        "score_claims",
                        "synthetic_ground_truth",
                        "shape_claims.score.score",
                        (),
                        "Read generated claim and verdict files.",
                        "Experimental construction-label scoring with bounded Wilson intervals. "
                        "Unvalidated text is excluded.",
                    ),
                    OperationCapability(
                        "render_claims",
                        "synthetic_ground_truth",
                        "shape_claims.render.render",
                        (),
                        "Read synthetic facts and write local fixtures.",
                        "CLI supports ISO 8601 date and timestamp columns. "
                        "Changed model text is unvalidated.",
                    ),
                    OperationCapability(
                        "corrupt_claims",
                        "synthetic_ground_truth",
                        "shape_claims.corruptions.ClaimPlan",
                        (),
                        "Read synthetic facts and write local fixtures.",
                        "Experimental; synthetic stress tests do not establish public accuracy.",
                    ),
                ),
            )
        }
    },
}
_WORKFLOWS = (
    (
        "workbook",
        "shape.io.excel:read_selection",
        _Adapter(
            ("excel",),
            _FILE,
            (
                OperationCapability(
                    "read_table", "rows", "shape.io.excel.read_selection", (), _FILE_READ
                ),
                OperationCapability(
                    "read_schema",
                    "inferred_schema",
                    "shape.io.excel.read_selection",
                    (),
                    _FILE_READ,
                    "Fields come from headers and cells.",
                ),
                OperationCapability(
                    "read_catalog",
                    "declared_metadata",
                    "shape.io.excel.workbook_sheet_names",
                    (),
                    _FILE_READ,
                ),
                OperationCapability("profile", "observed_rows", "shape.profile", (), _FILE_READ),
            ),
            ("openpyxl", "defusedxml"),
        ),
    ),
    (
        "tmdl",
        "shape.design.tmdl:write_tmdl",
        _Adapter(
            ("semantic-model",),
            _FILE,
            (
                OperationCapability(
                    "read_schema",
                    "generation_schema",
                    "shape.importers.import_schema",
                    (),
                    _FILE_READ,
                    "Projects supported model elements into a generation schema.",
                ),
                OperationCapability(
                    "schema_artifact",
                    "model_definition",
                    "shape.design.tmdl.write_tmdl",
                    (),
                    _FILE_WRITE,
                ),
            ),
        ),
    ),
    (
        "design-ddl",
        "shape.design.ddl:emit_ddl",
        _Adapter(
            (*_SQL_READ_PLATFORMS, "postgresql", "mysql"),
            (),
            (
                OperationCapability(
                    "schema_artifact",
                    "ddl",
                    "shape.design.ddl.emit_ddl",
                    (),
                    "None.",
                    "Select tsql, tsql-fabric-warehouse, postgres or mysql explicitly.",
                ),
            ),
        ),
    ),
)

_BIM_TARGET = "shape_fabric.semantic_model:SemanticModelExporter"
_BIM = _Adapter(
    ("semantic-model",),
    _FILE,
    (
        OperationCapability(
            "schema_artifact",
            "model_definition",
            "shape_fabric.semantic_model.SemanticModelExporter.export_bim",
            (),
            _FILE_WRITE,
        ),
    ),
)


def engine_capabilities(
    *,
    platform: str | None = None,
    operation: _Operation | None = None,
    adapter: str | None = None,
    host: PluginHost | None = None,
) -> tuple[EngineCapability, ...]:
    """List engine capabilities without importing adapters, signing in or reading data.

    Filters match platform ID, operation name and adapter name exactly. A matching adapter
    retains its full operation list. The default host uses installed metadata and core fallbacks.
    A supplied host uses its own registrations and trust decisions. Unrecognized registrations
    have no platform or operation claims.
    """
    registry = default_host() if host is None else host
    results: list[EngineCapability] = []
    packages: dict[str, bool] = {}

    def installed(distribution: str) -> bool:
        if distribution not in packages:
            try:
                metadata.distribution(distribution)
            except metadata.PackageNotFoundError:
                packages[distribution] = False
            else:
                packages[distribution] = True
        return packages[distribution]

    def append(
        name: str,
        group: str | None,
        target: str,
        distribution: str,
        registration: str,
        status: str,
        spec: _Adapter | None,
    ) -> None:
        if adapter is not None and name != adapter:
            return
        platforms: tuple[str | None, ...] = (None,) if spec is None else spec.platforms
        operations = () if spec is None else spec.operations
        if operation is not None and all(op.name != operation for op in operations):
            return
        if platform is not None:
            if platform not in platforms:
                return
            platforms = (platform,)
        dependencies = () if spec is None else spec.dependencies
        missing = tuple(dep for dep in dependencies if not installed(dep))
        options = (
            ()
            if spec is None
            else tuple(
                DependencyOption(
                    name, required, tuple(dep for dep in required if not installed(dep))
                )
                for name, required in spec.dependency_options
            )
        )
        resolved_operations = []
        for op in operations:
            offline_ddl = op.entry_point == "Sink.ddl"
            required = op.dependencies if offline_ddl else (*dependencies, *op.dependencies)
            resolved_operations.append(
                replace(
                    op,
                    dependencies=required,
                    missing_dependencies=tuple(dep for dep in required if not installed(dep)),
                    dependency_options=() if offline_ddl else options,
                )
            )
        operations = tuple(resolved_operations)
        availability: _Availability
        if status == "blocked":
            availability = "blocked"
        elif spec is None or status == "error":
            availability = "unverified"
        elif missing or (options and all(opt.missing_dependencies for opt in options)):
            availability = "missing_dependencies"
        elif any(opt.missing_dependencies for opt in options):
            availability = "conditional"
        else:
            availability = "dependencies_present"
        for selected in platforms:
            selected_operations = operations
            if selected in {"fabric-warehouse", "fabric-sql-database"}:
                selected_operations = tuple(
                    replace(
                        op,
                        auth_inputs=tuple(
                            mechanism
                            for mechanism in op.auth_inputs
                            if mechanism != "ODBC SQL login"
                        ),
                    )
                    if "ODBC SQL login" in op.auth_inputs
                    else op
                    for op in operations
                )
            if selected in _SQL_READ_PLATFORMS:
                warehouse = selected == "fabric-warehouse"
                selected_operations = tuple(
                    replace(
                        op,
                        key_enforcement="declared_not_enforced" if warehouse else "enforced",
                        ddl_dialect=(
                            ("tsql-fabric-warehouse" if warehouse else "tsql")
                            if op.name == "schema_artifact"
                            else None
                        ),
                    )
                    if op.name in {"read_catalog", "schema_artifact", "apply_schema", "write_rows"}
                    else op
                    for op in selected_operations
                )
            results.append(
                EngineCapability(
                    selected,
                    name,
                    group,
                    target,
                    distribution,
                    registration,
                    () if spec is None else spec.schemes,
                    selected_operations,
                    dependencies,
                    missing,
                    availability,
                    options,
                    None if spec is None else spec.uri_schemes,
                )
            )

    for group, declarations in _REGISTRATIONS.items():
        for name in registry.names(group):
            record = registry.record(group, name)
            if record is None:
                continue
            append(
                name,
                group,
                record.target,
                record.source,
                record.registration,
                record.status,
                (
                    declarations.get(record.source.lower(), {}).get(name)
                    if record.registration != "registered"
                    else None
                ),
            )
    for name, target, spec in _WORKFLOWS:
        append(name, None, target, "sqllocks-shape", "direct", "unloaded", spec)
    semantic = registry.record("shape.sources", "semantic-model")
    if (
        semantic is not None
        and semantic.registration == "entry_point"
        and semantic.source.lower() == "sqllocks-shape-fabric"
    ):
        append("bim", None, _BIM_TARGET, semantic.source, "direct", semantic.status, _BIM)
    return tuple(results)


__all__ = ["DependencyOption", "EngineCapability", "OperationCapability", "engine_capabilities"]
