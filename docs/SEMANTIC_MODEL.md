# Semantic model profiles

## Browse semantic model definitions

Discover the two adapters with `shape.engine_capabilities(platform="semantic-model")`.
The `tmdl` adapter accepts a TMDL definition directory, a semantic model folder,
or a Power BI project directory or `.pbip` file. Select a semantic model folder
explicitly when the project contains several.

```python
from shape.plugins.host import default_host

host = default_host()
local = host.get("shape.sources", "tmdl")
catalog = local.read_catalog("SalesProject")
fields = local.schema("SalesProject", table="Sales")
```

The catalog preserves original table and column names, declared data types,
calculated-column expressions, measures, hierarchy levels, declared relationship
endpoints and cardinalities, cross filter direction, and role filters. Partition
expressions are metadata. Reading rows requires a deployed model or an authorized
backing source. The `omissions` list identifies unrepresented metadata and
unknown column types whose Arrow schema uses strings. The catalog captures role
permissions and filters. It omits member assignments. Generation imports continue
to use the existing `import-schema` workflow.

The catalog combines object declarations split across TMDL files and reports
conflicting declarations. Fenced expression bodies retain their whitespace, and
quoted text properties are decoded to their declared values.

The workspace adapter accepts a workspace name or ID and an optional semantic model
name or item ID. Percent-encode names containing URI delimiters. A workspace URI
returns visible models with IDs. A model URI returns the same catalog as a TMDL
folder, with the workspace and item IDs.

```python
remote = host.get("shape.sources", "semantic-model")
models = remote.read_catalog("semantic-model://Sales%20Workspace", auth="cli")
catalog = remote.read_catalog("semantic-model://Sales%20Workspace/Retail", auth="cli")
```

Workspace catalogs accept `credential=` or `auth="fabric"`, `"cli"`, `"msi"`,
`"spn"` or `"device-code"`. Listing requires visibility into the workspace.
Fabric Get Definition requires read and write permissions on the model even
though the catalog only reads metadata. A definition may require extra
permissions when an encrypted sensitivity label protects it.
[Get Semantic Model Definition](https://learn.microsoft.com/en-us/rest/api/fabric/semanticmodel/items/get-semantic-model-definition)

## Read and profile workspace rows

Outside a notebook, use `auth="spn"` with `tenant_id`, `client_id` and
`client_secret`. The secret may be a credential reference such as
`env://MODEL_CLIENT_SECRET`. This route needs semantic-link-sempy 0.12 or newer
and a service principal allowed by the tenant and workspace to access the model
and run DAX. A model profile also needs the permissions for measures and read-only
TOM role metadata described below. Named role filtering uses the notebook identity.
[Semantic link service principal support](https://learn.microsoft.com/en-us/fabric/data-science/semantic-link-service-principal-support)

```python
sign_in = {
    "auth": "spn",
    "tenant_id": tenant_id,
    "client_id": client_id,
    "client_secret": "env://MODEL_CLIENT_SECRET",
}
uri = "semantic-model://Sales%20Workspace/Retail/Sales"
schema = remote.schema(uri, **sign_in)
batches = remote.read(uri, max_rows=250, **sign_in)
profile = remote.profile_model(uri, max_rows=250, **sign_in)
```

Use a table URI to read rows. For `profile_model`, omit the table to profile the
whole model. Service principal reads and `profile_model` default to 1,000 rows per
table. They use DAX `TOPN` and reject responses that exceed the requested cap.
Hosted verification remains pending R1 qualification.

## Notebook profiles and roles

Install `sqllocks-shape-fabric[semantic-link]` in a Fabric notebook. `sempy` signs in as the
notebook user; credentials are never URI components or profile fields.

```bash
shape profile-model Workspace/Model -o model.shape
shape profile semantic-model://Workspace/Model/Sales -o sales.shape
shape export-model --from-profile model.shape -o model.bim
shape known-answer model.shape --measures from-profile -o answers
```

A model profile adds a `measures` list to each table. Every measure records `name`, `expression`,
`formatString`, `displayFolder`, and `hidden`. It also adds dataset-level `roles`: each has `name`,
`modelPermission` and `tablePermissions` entries with `name` and `filterExpression`. Existing
profiles without these additive keys remain readable. The existing `.shape` format and version
stay unchanged. Measures are metadata, never numeric data columns.

Roles are read through `sempy.fabric.connect_semantic_model(dataset=..., workspace=...,
readonly=True)` and `tom.model.Roles`. This API and `list_measures` require the model permission
sempy documents as ReadWrite, even for this read-only connection. Shape never writes roles back
to a live model. TOM failures stop profiling rather than silently dropping security metadata.

For role-filtered rows, use the source API in the notebook:

```python
from shape_fabric.semantic_source import SemanticModelSource
source = SemanticModelSource()
batches = list(source.read("semantic-model://Workspace/Model/Sales", as_role="Region North"))
```

`as_role` is a nonempty role name. Shape validates it against TOM and passes `role=...` to
`sempy.fabric.evaluate_dax`; the engine applies the role's filters and their relationships. Unknown
roles are refused with available role names. Connection delimiters in a role name are refused.
`columns`, `batch_rows`, and `max_rows` still apply; a zero cap returns no rows after validation.
`mode` cannot be combined with `as_role`. Hidden columns remain readable and carry `hidden: true`
in both plain profiles and model profiles; visible columns omit that key.

`export-model --from-profile` takes a saved profile and preserves the exact DAX expressions,
format strings, display folders, hidden measure flags (TOM `isHidden`), and roles in its `.bim`.
It fits the table schema from the profile. Do not also pass a domain or `--mode`. `--no-measures`
omits measures while keeping roles. An older profile without semantic metadata exports empty
roles and no model-owned measures.

`known-answer MODEL.shape --measures from-profile` generates synthetic rows using the profile's
row counts, then computes its own measures. Supported complete expressions are `COUNTROWS('table')`
and `SUM`, `AVERAGE`, `MIN`, or `MAX` over a numeric column of any profiled table. Simple unquoted table names are accepted too. Quoted names use
DAX escaping (doubled table quotes and column closing brackets). Arbitrary DAX, references to absent tables/columns
and nonnumeric aggregates are recorded under `skipped` with `reason: "unsupported
DAX expression"`; their original expressions remain in `model.bim`. No DAX is executed locally.
Leave `--scale` out: the profile's row counts determine the scale. The existing `shape-dax-answers`
format/version 1 continues to apply.

`shape diff` reports added, removed and changed measures as `measure_change` and roles as
`role_change`, with old and new definitions and the object name. These metadata records have
score zero and are excluded from numeric drift gates. Numeric columns use the existing gates
and thresholds. Ordering alone in the measures/roles lists does not count as a change.

Object-level security, calculation groups, perspectives, translations and DirectLake-specific
behavior are outside this workflow. Offline fake sempy tests verify the behavior on every PR.
