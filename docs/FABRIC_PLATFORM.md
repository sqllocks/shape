# Fabric platform inventory

Status: experimental.

Every Fabric and OneLake surface that Shape calls or targets, with its release stage. A test
(`tests/docs/test_fabric_platform.py`) reads the table below and fails when the code builds a
Fabric REST path or names an item type that is not listed, or is listed `preview` or `retired`,
and when a doc or plugin README names a Fabric Spark runtime that is not listed or whose end of
support is before its `Checked` date. Preview APIs can change or be withdrawn without notice, so
none is allowed in the code.

**Adding a Fabric call:** add its row first, with the Microsoft Learn page you read the status from
and today's date. If the page says preview, the call does not go in; open an issue instead.
`python scripts/fabric_platform.py` runs the same check by hand.

## The table

- `Kind`: `rest` (a Fabric REST or Kusto path), `item-type` (a Fabric item type string),
  `runtime` (a Fabric Spark runtime version) or `storage` (the OneLake endpoint).
- `Surface`: for `rest`, `METHOD /v1/path/{param}` as the code builds it; the guard compares paths
  with every `{param}` reduced to `{}`, so parameter names are free.
- `Status`: `GA`, `preview` or `retired`. For `rest`, `item-type` and `storage` rows a Learn
  reference page may omit an explicit stage. Existing `GA` cells without an explicit GA
  statement retain the guard's historical acceptance token; their release stage is **unverified**,
  not established by absence of a preview notice. See the source dispositions below.
  This refresh does not admit any new API or feature.
- `End of support`: runtimes only; `n/a` elsewhere.

| Kind | Surface | Status | End of support | Source | Checked | Used by |
|---|---|---|---|---|---|---|
| rest | GET /v1/workspaces | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/workspaces/list-workspaces | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/fabric_api.py |
| rest | GET /v1/workspaces/{workspace_id}/items | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/items/list-items | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/fabric_api.py, plugins/shape-fabric/tests/test_live_git_sync.py |
| rest | POST /v1/workspaces/{workspace_id}/items | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/items/create-item | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/fabric_api.py, src/shape/scale/spark.py, plugins/shape-fabric/tests/test_live_git_sync.py |
| rest | DELETE /v1/workspaces/{workspace_id}/items/{item_id} | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/items/delete-item | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/fabric_api.py, plugins/shape-fabric/tests/test_live_git_sync.py |
| rest | POST /v1/workspaces/{workspace_id}/items/{item_id}/updateDefinition | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/items/update-item-definition | 2026-11-14 | plugins/shape-fabric/tests/test_live_git_sync.py |
| rest | GET /v1/workspaces/{workspace_id}/lakehouses/{lakehouse_id} | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/lakehouse/items/get-lakehouse | 2026-11-14 | src/shape/integrations/fabric/lakehouse_kind.py, src/shape/scale/spark.py |
| rest | GET /v1/workspaces/{workspace_id}/notebooks | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/notebook/items/list-notebooks | 2026-11-14 | src/shape/scale/spark.py |
| rest | POST /v1/workspaces/{workspace_id}/items/{item_id}/jobs/instances | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/job-scheduler/run-on-demand-item-job | 2026-11-14 | src/shape/scale/spark.py |
| rest | GET /v1/workspaces/{workspace_id}/items/{item_id}/jobs/instances/{run_id} | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/job-scheduler/get-item-job-instance | 2026-11-14 | src/shape/scale/jobs.py |
| rest | POST /v1/workspaces/{workspace_id}/items/{item_id}/jobs/instances/{run_id}/cancel | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/job-scheduler/cancel-item-job-instance | 2026-11-14 | src/shape/scale/jobs.py |
| rest | GET /v1/operations/{operation_id} | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/long-running-operations/get-operation-state | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/fabric_api.py, src/shape/scale/spark.py, plugins/shape-fabric/tests/test_live_git_sync.py |
| rest | GET /v1/operations/{operation_id}/result | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/long-running-operations/get-operation-result | 2026-12-03 | plugins/shape-fabric/src/shape_fabric/fabric_api.py, plugins/shape-fabric/tests/test_live_git_sync.py |
| rest | POST /v1/workspaces/{workspace_id}/semanticModels/{semantic_model_id}/getDefinition | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/semanticmodel/items/get-semantic-model-definition | 2026-12-03 | plugins/shape-fabric/src/shape_fabric/fabric_api.py |
| rest | GET /v1/workspaces/{workspace_id}/git/connection | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/git/get-connection | 2026-11-14 | plugins/shape-fabric/tests/test_live_git_sync.py |
| rest | GET /v1/workspaces/{workspace_id}/git/status | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/git/get-status | 2026-11-14 | plugins/shape-fabric/tests/test_live_git_sync.py |
| rest | POST /v1/workspaces/{workspace_id}/git/updateFromGit | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/git/update-from-git | 2026-11-14 | plugins/shape-fabric/tests/test_live_git_sync.py |
| rest | POST /v1/workspaces/{workspace_id}/git/commitToGit | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/core/git/commit-to-git | 2026-11-14 | plugins/shape-fabric/tests/test_live_git_sync.py |
| rest | POST /v1/rest/mgmt | GA | n/a | https://learn.microsoft.com/en-us/kusto/api/rest/request | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/kusto.py |
| rest | POST /v1/rest/query | GA | n/a | https://learn.microsoft.com/en-us/kusto/api/rest/request | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/kusto.py, plugins/shape-fabric/tests/test_live.py |
| rest | POST /v1/rest/ingest/{database}/{table} | GA | n/a | https://learn.microsoft.com/en-us/kusto/api/rest/streaming-ingest | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/kusto.py |
| storage | https://onelake.dfs.fabric.microsoft.com | GA | n/a | https://learn.microsoft.com/en-us/fabric/onelake/onelake-access-api | 2026-11-14 | src/shape/scale/spark.py, src/shape/scale/http.py, plugins/shape-fabric/src/shape_fabric/onelake.py |
| item-type | Notebook | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/item-management-overview | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/notebook.py, plugins/shape-fabric/src/shape_fabric/scenarios.py, src/shape/scale/spark.py, plugins/shape-fabric/tests/test_live_git_sync.py |
| item-type | Environment | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/item-management-overview | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/scenarios.py |
| item-type | Lakehouse | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/articles/item-management/item-management-overview | 2026-11-14 | plugins/shape-fabric/src/shape_fabric/scenarios.py |
| item-type | SemanticModel | GA | n/a | https://learn.microsoft.com/en-us/rest/api/fabric/semanticmodel/items/get-semantic-model-definition | 2026-12-03 | plugins/shape-fabric/src/shape_fabric/semantic_catalog.py |
| runtime | 2.0 | GA | 2028-08-31 | https://learn.microsoft.com/en-us/fabric/data-engineering/lifecycle | 2026-11-14 | integrations/fabric |
| runtime | 1.3 | retired | 2026-09-30 | https://learn.microsoft.com/en-us/fabric/data-engineering/lifecycle | 2026-11-14 | integrations/fabric |

### Notes on the rows

- **Stage evidence (retrieved 2026-11-14).** The `updateFromGit` source explicitly says
  "All other functionality of this API is generally available" outside deployment-plan Beta.
  Runtime 2.0 has explicit GA evidence. For every other REST, storage and item-type row,
  the cited page documents the surface but does not explicitly establish GA: release stage
  **unverified (no explicit GA statement)**. No preview notice was found for the listed use.
  This is an inference inherited from the earlier inventory, not evidence of GA. The existing
  guard acceptance and its preview/retired rejection remain unchanged.
- **Git deployment plans.** `updateFromGit` deployment-plan support is Beta and requires
  `beta=true`; the shipped live test does not send it. The base API's GA statement does not
  cover that option.
- **Run notebook.** The code starts a run with `.../jobs/instances?jobType=RunNotebook`. The
  reference page documents `.../jobs/{jobType}/instances` and explicitly preserves the
  query-parameter form "for backward compatibility". The row retains the shipped path.
- **Operations.** The code follows the `Location` header of an accepted request, which is a
  `/v1/operations/{operation_id}` URL; these header-derived paths are kept by hand.
- **OneLake.** The cited page says OneLake supports the same APIs as ADLS and Azure Blob Storage.
  Shape uses file creation, append and flush; the page does not individually enumerate these
  calls. Their individual coverage is **unverified from this source**.
- **Streaming ingestion.** The Kusto source applies to Fabric and Azure Data Explorer and
  documents the ingest path; it does not explicitly establish its release stage.

### Spark runtime lifecycle and components

All sources in this subsection were retrieved **2026-11-14**. The inventory's lifecycle source
supplies the support dates; the runtime detail pages supply the components:

| Runtime | Source stage | Spark | Python | Delta Lake | Java / Scala / R | Component source |
|---|---|---|---|---|---|---|
| 2.0 | Explicit GA; default for new workspaces and environment items | 4.1 | 3.13 | 4.2 | 21 / 2.13 / 4.5.2 | [Runtime 2.0](https://learn.microsoft.com/en-us/fabric/data-engineering/runtime-2-0) |
| 1.3 | Lifecycle table: EOSA; detail page: EOSA | 3.5 | 3.11 | 3.2 | 11 / 2.12.17 / 4.4.1 | [Runtime 1.3](https://learn.microsoft.com/en-us/fabric/data-engineering/runtime-1-3) |

- **Runtime 2.0:** the lifecycle table explicitly lists GA and end of support **2028-08-31**.
  The detail page now says it is the default, replacing the earlier future rollout wording.
  Delta Lake 4.x-specific features remain experimental and Spark-only; custom live pools
  are preview. The runtime's GA stage does not confer GA on these sub-features.
- **Runtime 1.3:** the lifecycle table lists end of support **2026-09-30**, with a footnote
  granting six months of LTS from **2026-10-01 through March 2027**. Its detail page still
  calls the runtime EOSA. These statements do not establish a precise final LTS day.
  The `retired` token in the main table is the existing conservative guard exclusion after
  the tabulated support date, **not a claim that Microsoft has removed the runtime**.
  The LTS footnote is not used to weaken the guard. Integration assets still refer to 1.3;
  reconciling their migration guidance requires a separate change.
- **Bundled library versions:** exact numpy, pandas and PyArrow versions are **unverified**:
  these Learn runtime pages do not enumerate them and direct readers to runtime release
  updates. Component versions above do not prove that Shape's pinned libraries resolve or
  that a workload executed successfully. Validate the installed environment separately.

### Other integration features

These source reviews cover integration assets without adding API paths or accepted item types
to the guard. Sources were retrieved **2026-11-14**; none establishes a successful tenant run.

| Feature | Source disposition | Shipped use | Source |
|---|---|---|---|
| User data functions | Release stage **unverified**: overview has no explicit GA statement or overall preview notice. It specifies Python **3.11.9**, public PyPI libraries and Fabric data connections; exact bundled library versions are not given. | `integrations/fabric/udf/` and Functions pipeline activities; local pins do not prove the hosted runtime. | [Overview](https://learn.microsoft.com/en-us/fabric/data-engineering/user-data-functions/user-data-functions-overview) |
| Variable Library | Release stage **unverified**: overview does not explicitly say GA. It lists notebooks through NotebookUtils and `%%configure`, pipelines, User data functions and Eventstream among consumers. | Integration notebook configuration reads variables; no Variable Library REST endpoint is added here. | [Overview](https://learn.microsoft.com/en-us/fabric/cicd/variable-library/variable-library-overview) |
| Eventstream | Overall release stage **unverified**: overview does not explicitly say GA for Eventstream. Schema-aware streams, SQL operator and Spark Notebook destination are explicitly preview. | `shape_fabric.eventstream` sends to a custom endpoint through the Event Hubs client; these preview transformations are not used. | [Overview](https://learn.microsoft.com/en-us/fabric/real-time-intelligence/event-streams/overview) |
| Environment | Release stage **unverified**: overview has no explicit GA statement. It documents runtime selection, public/custom libraries and publishing Spark compute/library changes. | Setup creates the item; integration assets supply environment configuration. | [Create and use environments](https://learn.microsoft.com/en-us/fabric/data-engineering/create-and-use-environment) |

## Fabric errors, long-running operations and semantic models

A Fabric REST error is shown with its service code and message, `errorCode: message` (for example
`InvalidInput: The request has invalid input. DisplayName: ...`), with credentials redacted, after
the HTTP status and the URL. The long error body Fabric sends (it can carry a long `requestId`) is
read in full, so the code and the explanation are not cut off.

A create that Fabric accepts with HTTP 202 is a long-running operation. Its `Location` may name a
regional `*.analysis.windows.net` host instead of the Fabric API. Shape takes the operation id from
`/v1/operations/<id>` on such a host and polls the Fabric API itself, so the bearer token is never
sent there; another host or path is refused with a message naming the host.

`semantic-model://` finds a model with `sempy`'s default listing and then its REST listing, which
Microsoft documents for service principals; see
[cloud sources](plugins/cloud-sources.md#semantic-models-semantic-model).

## Git sync

Teams keep `.shape` profiles in the same Git repository as their Fabric items (`shape git-setup`
sets up the text diff). `plugins/shape-fabric/tests/test_live_git_sync.py` (marked `live`) checks
that a `shape/` folder next to the item folders survives Fabric Git integration in both
directions. It needs a workspace that is connected to a Git repository and initialised. It:

1. creates a Notebook item and commits it to Git, so the repository holds an item folder;
2. pushes one commit with `shape/` (two `.shape` files written by `shape profile` from a generated
   table), the `.gitattributes` line from `shape git-setup` and one changed item definition;
3. calls "update from Git", waits, and asserts that it succeeded, that the workspace moved to the
   pushed commit, that the item change arrived (the workspace has no remaining change) and that
   the Git status reports no conflict;
4. changes the item in the workspace and calls "commit to Git";
5. fetches the branch and asserts that the `.shape` files and `.gitattributes` are byte-identical
   to what was pushed and that no file was added under `shape/`;
6. cleans up: removes `shape/` and the item folder from the branch it used, and deletes the item,
   also when a step failed.

The test works on the branch the workspace is connected to (it reads it from the Git connection);
it does not create a branch, because moving a workspace to another branch is a separate set of
calls. It commits only a `shape/` folder and one item folder, and removes them again.

Variables (a missing one fails the test naming it, in this order): `FABRIC_TENANT_ID`,
`FABRIC_CLIENT_ID`, `FABRIC_CLIENT_SECRET` (a service principal that is an admin or contributor of
the workspace), `FABRIC_GIT_WORKSPACE_ID` (the Git-connected workspace; it is not the workspace the
other live tests use), `FABRIC_GIT_REMOTE` (an HTTPS remote of the repository the workspace is
connected to) and `FABRIC_GIT_TOKEN` (write access to it). `FABRIC_GIT_USER` is the user name sent
with the token (default `x-access-token`).

The earlier GitHub test setup required the calling principal's **own** configured Git credentials.
In that setup, a service principal without them received `GitCredentialsNotConfigured` from
`git/status`, even though the portal shows the workspace connected, and `NotConnected` from
`git/connection`. Set them once with `PATCH /v1/workspaces/{id}/git/myGitCredentials` and
`{"source": "ConfiguredConnection", "connectionId": "<id>"}` for a GitHub connection the principal
can use
([Automate Git integration with a service principal](https://learn.microsoft.com/fabric/cicd/git-integration/automate-git-integration-with-service-principal),
retrieved 2026-11-14). That source now focuses on Azure DevOps and distinguishes automatic
and configured credentials. The GitHub-specific credential behavior above is **unverified
by this source**; it is retained as historical setup guidance, not a provider-independent rule.
The `fabric-live` workflow does this, idempotently, when it is dispatched with
`set_git_credentials=true` (see [the live workflow](plugins/fabric-writers.md#the-fabric-live-workflow)).
The test reads `git/status` with a 180-second read timeout (Fabric asks the Git provider before it
answers) and takes any incoming commits with "update from Git" before it commits, because Fabric
refuses a commit while the repository is ahead (`CommitFailedDueToIncomingChanges`).

This test runs in the `fabric-live` workflow against the shape-git-test workspace, nightly and on
demand.

Run by hand:

<!-- example: 0 -->

**Needs a Fabric account. Not run in CI.**

Recorded by a manual `workflow_dispatch` run against the Fabric test workspace; the angle-bracket values stand for that tenant's identifiers.

```
pip install -e '.[dev]' -e 'plugins/shape-fabric[entra]'
FABRIC_TENANT_ID=... FABRIC_CLIENT_ID=... FABRIC_CLIENT_SECRET=... FABRIC_GIT_WORKSPACE_ID=... \
FABRIC_GIT_REMOTE=https://github.com/<owner>/<repo>.git FABRIC_GIT_TOKEN=... \
SHAPE_LIVE_RESULT=git-sync-result.json \
pytest -m live plugins/shape-fabric/tests/test_live_git_sync.py
```

??? info "Output (exit 0)"

    ```text {.expected}
    ======================================= test session starts =================================
    platform linux -- Python 3.12.15, pytest-9.1.1, pluggy-1.6.0
    rootdir: <checkout>
    configfile: pyproject.toml
    plugins: Faker-40.43.0, hypothesis-6.169.0, platformdirs-4.13.0, sqllocks-shape-0.9.1, cov-7.1.0
    collected 1 item
    
    plugins/shape-fabric/tests/test_live_git_sync.py .                                           [100%]
    
    ================================== 1 passed in 143.59s (0:02:23) ============================
    ```

Evidence: [run 38320894194, ubuntu-latest, `6eb065e8f734`](evidence/transcripts/docs-transcripts-38320894194-6eb065e8f734-ubuntu-latest-git-sync-live.json).

A second run of the same test against the same Git workspace (run 38327274076) failed with `CommitFailedDueToIncomingChanges`: the test leaves the workspace with changes to update from Git, so it passes on a clean workspace and fails when repeated until Git is updated.


The nightly job `fabric-git-sync-live` runs it only where the secrets are set and uploads the
result file. The result is a `shape-live-check` document (`format`, integer `version`,
`shape_version`, `min_shape_version`, `check`, `passed`, `started`, `finished` and `steps`, each
step with a name, whether it passed and, when it failed, a short error). It holds no secret, tenant
id or workspace id. It follows the [state and compatibility policy](specs/STATE_AND_COMPATIBILITY.md):
`shape_fabric.livecheck.load` reads every version 1 file (also one written before
`min_shape_version` was declared) and refuses a newer `version` with an `UnsupportedVersionError`
that names the first Shape release that reads it.

Last recorded run: not run yet

Source review does not verify Git sync. No current successful live run is claimed.
The historical transcript and repeat-run failure above are retained as historical evidence;
they do not qualify this current result or establish that a repeat run now passes.

### Eventhouse source read limits

`eventhouse://<query host>/<database>?table=T` reads through the KQL query
endpoint. Each request is subject to Kusto's result-size limit (normally 64 MB)
and 500,000-row cap. The source caps each page at 500,000 rows and defaults to
65,536. Sampling defaults to 1,000 rows and samples above 500,000 are refused;
use `sample_rows=0` to page a larger table. Full reads sort by ingestion time and
then a serialized array of the row values in declared column order, so equal
or null ingestion timestamps have a secondary ordering. They use `serialize`
and `row_number()` to select each numbered range. Ordering remains approximate
while ingestion continues; this is a batch profile, not a transactional snapshot.
Pause ingestion for
repeatable captures. Size-limited or failed queries must be retried with a
smaller batch; the source does not use Kusto export or streaming reads.
The source reserves `__shape_read_row` and `__shape_read_order` as paging helper
names and refuses a table containing either name before requesting its rows.

## Semantic model metadata and role reads

Workspace discovery uses List Workspaces and List Items. Get Definition uses the
`TMDL` format and needs read and write access to the semantic model. The Microsoft
Learn reference documents both immediate definitions and long-running operations.
Hosted verification remains pending R1 qualification.
[Get Semantic Model Definition](https://learn.microsoft.com/en-us/rest/api/fabric/semanticmodel/items/get-semantic-model-definition)

See [Semantic model profiles](SEMANTIC_MODEL.md) for measures and read-only TOM roles.
`semantic-model://` supports `as_role` for native role-filtered DAX reads and retains hidden-column
metadata. `export-model --from-profile MODEL.shape` preserves model-owned measures and roles;
`known-answer MODEL.shape --measures from-profile` computes supported aggregates and lists other
expressions under `skipped`. Model-profile diffs report `measure_change` and `role_change`,
excluded from numeric drift gates. The TOM connection is read-only and sempy requires its
specified model permissions; Shape does not deploy roles to a live model.

### Opt-in Delta table features

Shape's default Delta output remains reader 1 / writer 2, zone-less timestamps
rewritten to UTC, suitable for the existing Fabric readers. `column_mapping="name"`
raises the protocol to reader 2 / writer 5 and adds physical-name/id schema
metadata. `deletion_vectors=true` enables reader 3 / writer 7 and
`delta.enableDeletionVectors=true`; Shape itself writes no deletion-vector actions.
`timestamp_ntz=true` preserves zone-less timestamps with reader 3 / writer 7 and
`timestampNtz`. `constraints` require writer 3 (`checkConstraints`) and
`generated_columns` writer 4 (`generatedColumns`); a generated date can be used by
`partition_by`. Ordinary `table_properties` do not change the protocol.

These features are opt-in and compose at the highest protocol version. Spark
runtimes that support the declared protocol/features can read them and maintain
those tables. SQL analytics endpoint support depends on the Fabric endpoint's
current supported Delta features; do not assume a reader that accepts the default
protocol can accept mapped, DV-enabled or timestampNtz tables. Inspect the actual
protocol with `shape doctor --delta-table PATH --json`; plan the minimum feature
union with `shape generate ... --format delta --dry-run --json --sink-config ...`.
Use the default write when a SQL endpoint or older Spark reader's support has not
been confirmed. Shape does not alter the endpoint or disable its protocol checks.

The writer's opt-in features require verified deltalake 1.6.6 or newer and their
public APIs. Unsupported versions or APIs are refused naming the installed and
required versions; the optional extra's
existing dependency floor is unchanged. Native DataFusion `QueryBuilder` reads
mapped and advertised-DV tables correctly on that version; its PyArrow scanner
requires Shape's existing DuckDB fallback for those features. See `docs/SINKS.md`
for options, partitioned generated-column examples and pre-write validation costs.
