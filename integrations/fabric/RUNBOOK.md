# Shape in Microsoft Fabric: runbook

Owner-operated. Notebook/UDF deployment steps below are **built and tested locally, and
unverified live** unless a section says otherwise. The R2-07 Git-sync check below was
verified live in Shape Test on 2026-11-14. Steps that
depend on live Fabric behaviour are tagged **[VERIFY]**; the full list is in
[section 10](#10-verify-in-the-workspace-on-first-run) and the owner's checklist is in
[section 11](#11-owner-live-dry-run-checklist).

What you are building:

| Item | Type | Source in this repo |
|---|---|---|
| `shape_demo` | Lakehouse | you create it |
| `shape_setup` | Python notebook | `integrations/fabric/notebooks/shape_setup.ipynb` |
| `shape_profile` | Python notebook (kernel 3.11/3.12) | `notebooks/shape_profile.ipynb` |
| `shape-env` | Environment (Runtime 2.0) | `environment/` |
| `shape_profile_spark` | PySpark notebook (driver-side exact profile) | `notebooks/shape_profile_spark.ipynb` |
| `shape_profile_distributed` | PySpark notebook (per-partition profile on the executors; or driver-only exact) | `notebooks/shape_profile_distributed.ipynb` |
| `shape_udf` | User Data Functions item | `udf/function_app.py` |
| `shape_gate_notebook`, `shape_gate_spark`, `shape_gate_udf` | Data pipelines | `pipelines/` |
| `shape_generate` | Python notebook: a domain to lakehouse Delta tables, with its contract (PF-06) | `notebooks/shape_generate.ipynb` |
| `shape_profile_domain` | Python notebook: profile the generated tables, check the domain's contract (PF-06) | `notebooks/shape_profile_domain.ipynb` |
| `shape_generate_gate` | Data pipeline: generate, then profile, then check (PF-06) | `pipelines/shape_generate_gate.DataPipeline` |
| `generateSample` | a function of `shape_udf`: rows of one table of a domain (PF-06) | `udf/function_app.py` |
| `shape_profile_dbt` | Python notebook: profile the dbt models' tables, check the contract and drift, one report with the dbt run results (ISS2-dbt) | `notebooks/shape_profile_dbt.ipynb` |
| `shape_dbt_gate` | Data pipeline: dbt job, then `shape_profile_dbt`, then the gate (ISS2-dbt) | `pipelines/shape_dbt_gate.DataPipeline` |

## Fabric-native defaults (R7-09, R7-08, R7-07, R2-07)

### Install with an Environment (R7-09)

The default gate is **`shape_gate_spark` → `shape_profile_spark`**, with the published
`shape-env` Environment attached. Import [`environment/environment.yml`](environment/environment.yml)
for pinned `sqllocks-shape==0.9.4` and `sqllocks-shape-fabric==0.9.4`, publish in Full mode,
and attach it before starting a session. The distributed Spark notebook also uses this
Environment. Neither Spark notebook installs packages inline. Follow
[the Environment steps](environment/README.md) to verify both installed versions.

The Python notebooks and their pipelines in sections 4 and 7 are the **inline `%pip`
fallback** for workspaces using the Python experience, which cannot attach Environments.
Use matching 0.9.4 release wheels by path in Resources > builtin; their committed install
cells are authoritative. The older 0.9.3 wheel examples below describe the earlier demo.
Do not mix release versions. Custom Environment libraries are also supported when the
pinned release is unavailable from the configured public index.

Regression: `plugins/shape-fabric/tests/test_native_integration.py` checks both version
sources, Environment-only Spark notebooks and the Spark pipeline's install settings.

### Gate settings from a Variable Library (R7-08)

Create a same-workspace Variable Library named `shape_gate` with these **String** variables:

| Variable | Default | Meaning |
|---|---|---|
| `gateMode` | `enforce` | `enforce` fails the gate; `report` retains findings but lets the pipeline continue |
| `thresholds` | `{}` | JSON object of Shape drift thresholds, e.g. `{"mean_shift_std": 0.25}` |
| `baselinePath` | empty string | Earlier artifact path, relative to lakehouse Files or absolute |

Create dev, test and prod alternative value sets in the Fabric UI. Set the active value set
in each workspace (or use deployment pipelines to activate it). For example, dev can use
`report`, while test/prod use `enforce` and their own baseline paths. There is no notebook
API call to choose a value set. Set the `variableLibrary` notebook/pipeline parameter to
`shape_gate` on `shape_profile_spark` / `shape_gate_spark` (also supported by the Python
`shape_profile` / `shape_gate_notebook` fallback). The notebook reads all three values once
with `notebookutils.variableLibrary.getLibrary(name).getVariable(variable)` and the
pipeline consumes its `passed` exit value. `failOnDrift` still controls whether detected
drift fails the gate; set it true for a drift gate. Contract failures always fail in enforce
mode. Report mode keeps violations in the output and artifacts.

With `variableLibrary = ""` (the shipped default), no library is requested: enforce mode,
Shape's default drift thresholds and the explicit `baselinePath` parameter apply.
With a library requested, its baseline replaces the parameter, including an empty baseline.
Missing libraries/variables, unsupported identities, malformed JSON, unknown thresholds,
nonfinite/negative numbers and invalid modes fail clearly instead of silently using defaults.

For direct pipeline binding, use Fabric's **Library variables** picker and **Add dynamic
content** to bind the three String variables to activity settings. Do not handwrite an
undocumented pipeline expression. Number variables are not supported by pipelines, hence
JSON thresholds use String. The shipped pipelines instead pass the library name to the
notebook, avoiding generated workspace-specific references.

Microsoft sources: [NotebookUtils Variable Library API](https://learn.microsoft.com/fabric/data-engineering/notebookutils/notebookutils-variable-library),
[Variable Library pipeline integration](https://learn.microsoft.com/fabric/data-factory/variable-library-integration-with-data-pipelines).
The API is same-workspace only and does not currently support service principals; use a
supported notebook user identity for this path. Tests use the documented fake library
surface in `test_gate_settings.py` and execute the notebook gate in `test_native_integration.py`.

### Semantic models through sempy (R7-07: already shipped)

No implementation change is needed. W9-12 is recorded in CHANGELOG's 0.9.4 section and
[`docs/SEMANTIC_MODEL.md`](../../docs/SEMANTIC_MODEL.md). Attach the Environment with the
semantic-link dependency, then run in a Fabric notebook:

```python
from shape_fabric.semantic_profile import profile_model
import shape

profile = profile_model("Workspace", "Model")
shape.save(profile, "/lakehouse/default/Files/shape/model.shape")
```

For one table the CLI also accepts `shape profile semantic-model://Workspace/Model/Sales`.
`semantic_source.py` imports `sempy.fabric` lazily and `semantic_profile.py` profiles all
selected model tables. Existing fake-sempy tests:
`test_profile_model.py::test_every_table_is_profiled_and_the_relationship_is_declared`,
`test_profile_model.py::test_the_statistics_equal_profiling_the_same_rows_from_parquet`,
`test_semantic_source.py`, and `test_w9_12.py`. Model reads use the notebook user's identity;
see the semantic-model documentation for permissions and read-only metadata limitations.

### Profiles beside Fabric Git items (R2-07)

Store artifacts in an ordinary sibling folder, never inside an item definition:

```text
repo/
  p3-check.Notebook/
    .platform
    notebook-content.py
  shape/
    orders.shape
    customers.shape
```

Run the offline layout preflight before sync:

```python
from pathlib import Path
from shape_fabric.git_layout import check_profile_folder

artifacts = check_profile_folder(Path("/path/to/repo"))
```

It rejects Fabric metadata under `shape/`, artifacts nested inside an item, paths outside
the repository and symlinks. `test_native_integration.py` writes a real artifact next to
an item, verifies separation and unchanged bytes after an item-only edit, and checks
conflicting layouts. This proves the repository layout only, not Fabric service behavior.

The existing `plugins/shape-fabric/tests/test_live_git_sync.py` implements the full
roundtrip: commit an item, push two real `.shape` files with an item-definition edit,
update from Git, assert no conflicts, change the workspace item, commit to Git and compare
artifact bytes. It requires an already connected and initialized Git workspace and a
write-capable repository token. For this lane use only Shape Test
(`e90940bd-3f32-42ce-998e-ef2ddc74355b`), `p3-` item names, an isolated test repository and
cleanup in `finally`. Never point the test at unrelated existing item changes.

**Live verified on 2026-11-14** in Shape Test. Both `orders.shape` and `customers.shape`
remained byte-identical after Git → Fabric → Git, with no item-definition conflicts.
[The recorded evidence](git-sync/verification-2026-11-14.json) includes the artifact hashes,
item name, roundtrip steps and cleanup results.

The workspace initially reported `NotConnected`. The owner-operated check used the
[documented Git automation APIs](https://learn.microsoft.com/fabric/cicd/git-integration/git-automation)
to create a temporary GitHub credential connection scoped to the dedicated test repository,
connect an isolated branch/directory with no existing item definitions, and initialize with
`PreferWorkspace`. Only the `p3-c30a4c3cc3` Notebook was created and committed, using the
[Selective commit mode](https://learn.microsoft.com/rest/api/fabric/core/git/commit-to-git)
with its `objectId`; existing workspace items were not committed or edited. Two real profiles
were pushed beside that Notebook's folder together with a definition edit. Update from Git
reported no conflicts, then a workspace-only Notebook edit was committed back to Git and
both artifact byte streams were compared.

This scoped variant of the existing live-test flow avoids that test's `mode: All` commits
in a shared workspace. After verification, the Notebook, temporary credential connection
and temporary branch were deleted and the workspace was disconnected, restoring its initial
`NotConnected` state. The earlier partially created p3- Notebook was also removed. Credentials
were read from environment variables, never written to evidence, files or logs. No tags,
releases or publishing were involved.

## 1. Prerequisites

- A Fabric workspace on a capacity you can use (trial or F2 or larger), in a **region where
  User Data Functions are available**. Check the User Data Functions item exists under
  *New item*; if it does not, the region or tenant setting is the blocker.
- Workspace role Contributor or higher; a tenant setting allowing User Data Functions and
  Python notebooks.
- The Shape wheel `sqllocks_shape-0.9.3-py3-none-any.whl` from DM-03 (the GitHub release,
  or `python scripts/build_pure_wheel.py` on the merged branch). The wheel must be under
  28.6 MB and `py3-none-any` for the UDF.
- **Install the uploaded wheel by its file path, never by name.** PyPI has an older
  `sqllocks-shape` 0.9.1 (without `shape.integrations`), and a requirement by name and version,
  even `%pip install --find-links builtin "sqllocks-shape==0.9.3"`, can install that one instead
  (seen in the live dry run: `ModuleNotFoundError: shape.integrations`). Every notebook install
  cell and this runbook install `builtin/sqllocks_shape-0.9.3-py3-none-any.whl` (and the plugin
  wheels) by path; the UDF gets the wheel as a private library uploaded from a file (section 6).
- The demo data from `demo/make_data.py` (lane L3): Parquet files for day 1 and day 2, and
  `demo/contracts/*.json`. This runbook assumes the layout

  ```
  Files/demo/day1/orders.parquet   Files/demo/day2/orders.parquet   (and the other tables)
  Files/contracts/orders.json
  ```

  If L3 names things differently, change the paths below; nothing in the code depends on
  them except the setup notebook's table naming (`<table>_<day>`, for example `orders_day1`).

### 1.1 Platform limits this runbook relies on

Fabric's own limits, as Microsoft's public documentation states them (read 2026-10-05). They
are not Shape measurements; `demo/TALK.md` cites this table for them. Re-read the pages if a
limit seems to have changed.

| Limit | Value | Public documentation | Used in |
|---|---|---|---|
| Python notebook default size | 2 vCores (16 GB) by default; `%%configure {"vCores": N}`, recommended 4, 8, 16, 32 or 64 | [Use Python experience on Notebook](https://learn.microsoft.com/fabric/data-engineering/using-python-experience-on-notebook) ("Cost effective"; "Session configuration magic command") | section 4, step 4 (the demo sets 8) |
| Environment publish, Quick mode | "Publish completes in about 5 seconds"; notebooks only | [Manage libraries in Fabric environments](https://learn.microsoft.com/fabric/data-engineering/environment-manage-library) ("Choose the right mode for your needs") | section 5, step 1 |
| Environment publish, Full mode | "typically takes 3 to 6 minutes; session startup adds 1 to 3 minutes" | the same page and section | section 5, step 1 |
| User Data Functions request execution timeout | 240 seconds (100 seconds through a public function endpoint) | [Service details and limitations (User data functions)](https://learn.microsoft.com/fabric/data-engineering/user-data-functions/user-data-functions-service-limits) ("Service limits") | section 6 |
| User Data Functions request payload and response size | 4 MB and 30 MB | the same page | section 6 |
| User Data Functions private library | 28.6 MB per `.whl` | the same page | sections 1 and 6 |

The UDF size cap of 50 MB is **not** a platform limit: it is Shape's own default,
`max_megabytes=50` of `profile_lakehouse_file` in `src/shape/integrations/fabric/udf.py`
(`maxMegabytes` of `profileLakehouseFile`, section 6), there to keep a call inside the 240 s
timeout.

### 1.2 Eventstream deployment and Eventhouse ingestion

Use this sequence when deploying an Eventstream fed by Shape. These are setup and
verification instructions, not a record of a live run. Microsoft Learn sources
(retrieved 2026-11-14):

- [Custom endpoint source and connection details](https://learn.microsoft.com/en-us/fabric/real-time-intelligence/event-streams/add-source-custom-app).
- [Eventstream CI/CD: Git integration, component support and deployment limitations](https://learn.microsoft.com/en-us/fabric/real-time-intelligence/event-streams/eventstream-cicd).
- [Eventhouse destination: ingestion modes and startup routing warning](https://learn.microsoft.com/en-us/fabric/real-time-intelligence/event-streams/add-destination-kql-database).
- [Custom application tutorial: preview, metrics and KQL verification](https://learn.microsoft.com/en-us/fabric/real-time-intelligence/event-streams/stream-real-time-events-from-custom-app-to-kusto).

1. Select **Use custom endpoint**, or **Add source > Custom endpoint** in edit
   mode, name the source and add it. Select that source's **Details** pane and
   the **Event Hub** protocol's **SAS Key Authentication** page. Use its connection
   string, including `EntityPath`, for Shape's existing Eventstream emitter.
   Keep the string in `SHAPE_EVENTSTREAM_CONNECTION_STRING` or pass it as the
   `connection_string` option; do not commit it to Git.
2. Configure the destination before starting the producer. For an Eventhouse
   destination using **Event processing before ingestion** (or a Lakehouse
   destination), follow Learn's startup-race mitigation: clear the automatic
   **Activate ingestion** option, publish the Eventstream, then manually activate
   ingestion after publishing. Complete activation before sending events. If
   earlier events are already present, use **Custom time** with an earlier
   timestamp as Learn describes. For Eventhouse **Direct Ingestion** deployed
   to a new workspace, manually reconfigure the connection after importing or
   deploying it. Check destination configuration in the target workspace before
   starting the producer; a successful Git sync alone does not verify ingestion.
3. Send events only after the activation and destination checks above. The existing
   `shape_fabric.eventstream.EventstreamEmitter` accepts `eventstream://<label>`
   and Arrow record batches through `emit(uri, batches, connection_string=...)`.
   It uses the Event Hubs emitter from `shape-eventhubs`; the label is for your
   use, while the connection string's `EntityPath` identifies the endpoint entity
   (or the URI path supplies the entity when absent from the string).
4. Verify both receipt and destination delivery. Select the Eventstream node's
   **Data preview** tab to inspect incoming events and **Data insights** for
   metrics. Then open the destination KQL database and use **Query table > Show
   any 100 records** on the configured table, as in the tutorial. Check for the
   expected events there; producer completion and an Eventstream preview alone
   do not demonstrate that the destination received them.

**Early-event loss warning:** events sent before activation or before destination
routing is ready can be missing from the destination. Learn describes ingestion
starting faster than routing at publish time, leaving some ingested events unrouted.
This is a destination-delivery risk, not evidence that the endpoint permanently
discarded the events. Use the delayed activation and **Custom time** recovery
procedure above, then verify the destination again before relying on the data.

**Git deployment and Spark destinations.** The CI/CD component matrix lists
**Spark Notebook** destinations as not supported by Git integration or deployment pipelines.
After syncing or deploying the Eventstream, manually add and configure any required
Spark Notebook destination in the target workspace, then verify its configuration
and delivery separately. Do not assume the Eventstream definition carries that
destination. Learn also states that target Eventstream resources become active
after CI/CD unless connection or configuration problems prevent it; pause/resume
state is not carried. Recheck activation and connections after each deployment.

**Python path into Eventhouse.** If the application needs to write directly to a
KQL database, the existing
[`EventhouseEmitter`](../../plugins/shape-fabric/src/shape_fabric/eventhouse.py)
accepts `eventhouse://<query-uri host>/<database>[/<table>]` with Arrow batches and
adds the event columns `_shape_table` and `_shape_seq`. This path uses Kusto
streaming ingestion directly. For a table's own columns without the event envelope,
use the existing
[`EventhouseWriter`](../../plugins/shape-fabric/src/shape_fabric/eventhouse_writer.py)
from a Python application or notebook:

```python
from shape_fabric.eventhouse_writer import EventhouseWriter

# Supply your credential and Arrow record batches from the application.
writer = EventhouseWriter("eventhouse://<query-uri host>/<database>", credential=cred)
writer.write_table("customer", batches, write_mode="create")
visible_rows = writer.row_count("customer")
```

`create` rejects an existing table; `append` creates a missing table and merges
new columns. `row_count` queries the rows currently visible, so allow for streaming
ingestion visibility rather than treating an immediate count as final. The writer
does not deduplicate and streaming ingestion has no transactions: accepted requests
remain if a later request fails. These interfaces are described by their source
code; this guide and its offline tests do not prove tenant execution.

## 2. Dry-run every local step first (no Fabric needed)

From the repo root, with uv 0.8.17, Python 3.11 and the system packages the
tests need (the same steps as CI's `fabric-demo` job, `.github/workflows/ci.yml`):

```bash
sudo apt-get install -y unixodbc        # libodbc.so.2: fabric-user-data-functions imports pyodbc
# Java 17 for the PySpark tests (CI: actions/setup-java, temurin 17); Rust stable for the editable
# install of Shape (COMPLETION_PLAN section 1.1)
export UV_PYTHON=3.11
export UV_PROJECT_ENVIRONMENT=.venv-fabric
uv sync --locked --group fabric-demo
uv run --locked --no-sync python -m pytest -q tests/demo/fabric tests/demo/content
```

The locked `fabric-demo` environment includes every dependency in
`tests/demo/fabric/requirements.txt`, including `fsspec` for the ADF gate script and
the editable domains plugin. The default development group also installs the dbt plugin
needed by `test_dbt.py`. Keep this environment separate from the incompatible docs and
benchmark groups, which require a newer PyArrow than the Fabric SDK supports.

Expected: all tests pass. The header line `fabric lane: shape API under test = real|stub`
tells you whether the real Shape API was used. Before the merge of lane L1 it says `stub`
and the tests prove the notebooks, functions and pipeline definitions are wired
correctly, not that Shape's profiler is right (that is DM-01 and DM-02).

Regenerate the notebooks or pipelines after editing their builders:

```bash
python integrations/fabric/notebooks/build_notebooks.py && ruff format integrations
python integrations/fabric/pipelines/build_pipelines.py
```

## 3. Lakehouse and data

> **The saved profiles contain data values.** A `.shape` file keeps up to the 500 most
> frequent values per column, and each column's minimum and maximum (see the README). The
> notebooks write them under the lakehouse `Files/shape/` folder, so anyone who can read
> that folder can read those values. Grant access as you would to the source tables.

1. **New item > Lakehouse**, name it `shape_demo`.
2. In the lakehouse **Files** area: create `demo/day1`, `demo/day2` and `contracts`, and
   upload the Parquet files and contract JSONs (Upload > Upload files/folder).
3. Import `shape_setup.ipynb` (**Import > Notebook > Upload**), attach `shape_demo` as the
   default lakehouse, and **Run all**.
   - The notebook writes the Delta tables to the default lakehouse's **OneLake URI**,
     `abfss://<workspaceId>@onelake.dfs.fabric.microsoft.com/<lakehouseId>/Tables/<table>`, with
     `storage_options={"bearer_token": notebookutils.credentials.getToken("storage"),
     "use_fabric_endpoint": "true"}`, not through `/lakehouse/default/Tables`: a Delta write
     through that mount fails with `OSError: Generic LocalFileSystem error: Unable to rename
     file: No such file or directory` (delta-rs commits by renaming a file, which the mount
     refuses). The workspace and lakehouse IDs come from `notebookutils.runtime.context`; the
     notebook prints `Writing Delta tables to abfss://...`. If that line shows a local path, or
     the IDs are wrong, set `TABLES_URI` in the first code cell to the lakehouse's Tables URI
     (lakehouse **Tables** > **...** > **Properties** > ABFS path). **[VERIFY LIVE]**
   - Timestamps are written as microsecond UTC timestamps, as Shape's Delta sink writes them
     (the readers of every Fabric engine take them).
   - Expected: one printed line per table, for example `orders_day1  ...  rows`. Delta
     tables `orders_day1`, `orders_day2`, ... appear under **Tables** (refresh).
   - Error `No .parquet files under /lakehouse/default/Files/demo` means the default
     lakehouse is not attached or the upload path is wrong.

## 4. Python notebook: `shape_profile`

1. Import `shape_profile.ipynb`, attach `shape_demo` as the default lakehouse.
2. Kernel: **Python 3.11** or **3.12** (bottom-left kernel picker, *not* PySpark).
3. Open **Resources > builtin** in the notebook's left pane and upload the pure-Python wheel
   `sqllocks_shape-0.9.3-py3-none-any.whl`. The install cell installs it **by file path**:

   ```
   %pip install "numpy>=2,<3" "pandas>=2.2.2,<3" builtin/sqllocks_shape-0.9.3-py3-none-any.whl
   ```

   so PyPI's older package of the same name and version can never be installed instead (section
   1). The printed line `Shape 0.9.3, kernel: python` (and the `kernel` key of the exit value)
   confirms it; `ModuleNotFoundError: shape.integrations` means the index copy was installed.
   To run on the Rust kernel, also upload the Linux x86_64 platform wheel
   `sqllocks_shape-0.9.3-cp311-abi3-manylinux_2_28_x86_64.whl` (from the release) and put its
   path in place of the pure wheel's in the cell; the line then says `kernel: rust`.
   **numpy and pandas.** The Python 3.11 runtime ships numpy 1.26.4 with pandas 2.1.4 and
   matplotlib 3.8.2, all built for numpy 1. Shape needs numpy 2, so pip upgrades numpy. pandas
   2.1.4 cannot load with numpy 2 (`ValueError: numpy.dtype size changed, may indicate binary
   incompatibility`), and pyarrow then fails too, because it imports pandas when it builds an
   array: so the cell also upgrades pandas to a 2.x built for numpy 2 (`pandas>=2.2.2,<3`;
   verified locally with numpy 2.4.6, pandas 2.3.3 and pyarrow 17 to 21: profiling, the HTML
   report, generation, the Delta write and the UDF helpers all work, and all fail with pandas
   2.1.4). pip then prints a dependency conflict for matplotlib 3.8.2 (`requires numpy<2`):
   expected; Shape does not use matplotlib, so do not plot in that session. **[VERIFY LIVE]**
   **In a pipeline run this cell does nothing unless the activity enables it:** Microsoft
   documents that inline `%pip` is disabled by default in notebook pipeline runs, and that a
   Python notebook cannot attach an Environment (so section 5 does not help here). The shipped
   pipelines `shape_gate_notebook` and `shape_generate_gate` therefore pass the Boolean
   notebook-activity parameter `_inlineInstallationEnabled = true` on every notebook that has
   a `%pip` cell (`pytest tests/demo/fabric/test_inline_install.py` enforces it). Limits from
   the same page: not supported in High Concurrency mode (do not set a session tag on the
   activity), not supported in a reference run (`notebookutils.notebook.run`), and libraries
   are installed again on every run, so keep the pinned `==` versions and the `builtin`
   wheels. **[VERIFY]** (section 10, item 13). For a pipeline that must not install at run
   time, use the PySpark notebook with the Environment (pipeline (a2), section 5).
4. The first cell, `%%configure {"vCores": 8}`, is a cell magic that must run before the
   session starts. The default is 2 vCores; Shape's parallel speed-ups need more. **[VERIFY]**
   If the session does not start with 8 vCores, run **Stop session**, then run the cell again
   from a fresh session (it must be the first thing executed).
5. Run **day 1**: in the parameters cell set `tableName = "orders_day1"` and `contractPath =
   "contracts/orders.json"`, and leave `baselinePath` empty. (The cell's own defaults are
   `tableName = "orders"` and `contractPath = ""`, a generic starting point; the pipeline
   `shape_gate_notebook` passes `orders_day1` and `contracts/orders.json` as its parameter
   defaults, section 7.2.)
   - Expected: the HTML report renders inline; the exit value (shown in the run output or
     the pipeline) has `"passed": true`, `"violations": []`, `"drifted": false`.
   - Artifacts appear in `Files/shape/orders_day1/<timestamp>/`: `.shape`, `.html`,
     `.summary.json`.
   - **Copy the `artifactPath` from the printed result**. It is your day-1 baseline, for
     example `shape/orders_day1/20260930T120000Z/orders_day1.shape`.
6. Run again for **day 2**: set `tableName = "orders_day2"` and `baselinePath` to the
   artifact path from step 5 (keep `contractPath`).
   - Expected: `"passed": false` with the violations of the documented drift rules
     (`status` `allowed_values` and `order_total` `max`, see `demo/DRIFT.md`): the contract is
     checked against the day-2 profile in memory, which has every value.
   - Expected: `"drifted": true`, with `changes` holding **only** `status`'s
     `new_categorical_values` (the new value `lost`). The day-1 baseline is the saved artifact,
     written with the default **safe** capture, which leaves out the values that `order_total`'s
     comparisons (`range_change`, `category_shift`) need, so the diff skips them; they are not
     evaluable, not drift. This is by design, not a fault. `order_total`'s +40% shows in the
     contract violation (`max` 7189.882), and in a diff of two full-capture profiles: the
     command-line diff in `demo/DRIFT.md` ("On the command line"), which also needs
     `--mean-shift-std 0.25` for the `mean_shift`.

Exit rule: `notebookutils.notebook.exit(...)` is the **last statement, at top level,
never inside `try`/`except`** (Fabric ignores it or the pipeline gets no value otherwise).
Do not wrap the last cell.

- An interactive **Run all** marks that last cell as failed although `ExitValue: {...}` prints
  under it: expected (the exit ends the session's run); a pipeline reads the exit value.
- The notebooks load `baselinePath` without the `ArtifactNotVerifiedWarning` ("... is not signed:
  its origin is not verified"): the baseline is the notebook's own earlier artifact, saved
  unsigned, so only that warning is silenced, for that one load. Signing the artifacts
  (`shape sign`, and `--verify PUBKEY` on the commands that read them; needs the `[sign]` extra)
  is optional hardening, not needed for the demo.

## 5. Environment and PySpark notebook

1. Create the Environment as described in [`environment/README.md`](environment/README.md):
   Runtime **2.0**, upload the wheel as a custom library, **Publish** in **Quick** mode for
   the live demo (about 5 s; notebooks only) or **Full** mode (3 to 6 min publish plus 1 to
   3 min at session start) for pipeline runs. **[VERIFY]**
2. Run the version check in step 7 of that README (numpy 2.x, pyarrow 14+).
3. Import `shape_profile_spark.ipynb`, attach `shape_demo` (default lakehouse) and `shape-env`.
4. Run day 1 then day 2 exactly as in section 4.
   - Expected: the **same** exit JSON as the Python notebook on the same table (the
     `artifactPath` timestamps differ). This is asserted locally by the tests and must be
     re-checked here.
   - On Runtime 2.0 the notebook uses `DataFrame.toArrow()`; on Runtime 1.3 it uses
     `toPandas()`. It prints the Spark version. **[VERIFY]**
   - Driver-side profiling is capped at `DRIVER_ROW_LIMIT = 5_000_000` rows. Above the cap
     the notebook samples and reports `"sampled": true`. Lower the constant for wide tables.

## 6. User Data Functions: `shape_udf`

1. **New item > User Data Functions**, name it `shape_udf`.
2. **Manage connections > Add data connection**: choose the `shape_demo` lakehouse and set
   the alias to **`shapeLakehouse`** (the string literal in the four `@udf.connection`
   decorators of `function_app.py`; the portal reads it from the file, so it is not imported).
3. **Library management** and the private-wheel steps: follow
   [`udf/requirements.md`](udf/requirements.md). The runtime is Python 3.11. Public libraries,
   pinned: `numpy` 2.4.6, `pyarrow` 19.0.1 (`fabric-user-data-functions` 1.0.142 requires
   `>=19.0.1,<20`), `pandas` 3.0.6. Shape is a **private library uploaded as a file**
   (*Add from local*: `sqllocks_shape-0.9.3-py3-none-any.whl`, under 28.6 MB and `py3-none-any`),
   never a public library resolved by name: PyPI's `sqllocks-shape` 0.9.0 is an older package
   without `shape.integrations` (section 1).
4. Open the code editor, replace its content with `udf/function_app.py`, and **Publish**.
   Wait for publishing to finish (library installation can take minutes).
5. Test each function from the portal (**Test** mode) or through the pipeline:

   | Function | Inputs | Expected on day 1 |
   |---|---|---|
   | `profileLakehouseFile` | `filePath = demo/day1/orders.parquet`, `outputPath = shape/orders/udf_day1.shape` | rows, columns, summary; `sampled: false`; the `.shape` is written |
   | `checkProfile` | `profilePath = shape/orders/udf_day1.shape`, `contract = <contents of contracts/orders.json>` | `passed: true` |
   | `profileLakehouseFile` on day 2, then `checkProfile` with `failOnViolation = true` | as above with the day-2 file | **error** whose message lists the violations |
   | `diffProfiles` | `baselinePath` day 1, `currentPath` day 2, `failOnDrift = true` | error `Drift detected: N change(s): <column: kind; ...>` (the first five); its payload has the changes, each value list cut to 20 (below) |
   | `profileLakehouseTable` | `tableName = orders_day1` (or `dbo.orders_day1`), `maxRows = 1000000` | result with `sampled` true only if the table has more rows; the query is `SELECT TOP (1000001) * FROM [dbo].[orders_day1]` |
   | `profileDataFrame` | a small DataFrame | summary |
   | `generateSample` | `domain = retail`, `table = customer`, `rows = 100`, `seed = 7` (needs the domains wheel, section 12.1) | a 100-row DataFrame, the same on every call |

   **Table names and the SQL endpoint.** `profileLakehouseTable` reads through the lakehouse's
   SQL analytics endpoint, which does not resolve an unqualified name (`FROM [orders_day1]` fails
   with `42S02 Invalid object name`): a name without a schema is read as `dbo.<name>`, and
   `schema.table` is used as given. Each part is bracket-quoted, and only letters, digits and
   underscores are accepted.

   **Results and errors are bounded.** At most 100 violations or changes are returned (with
   `truncated`), and each change's or violation's own value list keeps its first 20 values, with
   `currentCount` (or `baselineCount`, `observedCount`) giving the full length and
   `valuesTruncated: true`: on the demo day 2, `order_total`'s `new_categorical_values` change
   names every day-2 value as new, thousands of them, and would otherwise fill the response. The
   `failOnDrift` and `failOnViolation` errors carry the same bounded entries as the result (and
   drop them, with `changesOmitted: true`, past the 900 KB result bound).

   **`checkProfile` and `diffProfiles` need a full-capture `.shape`**, as `profileLakehouseFile`
   and `profileLakehouseTable` write to `outputPath`. A notebook artifact (`Files/shape/<table>/
   <timestamp>/<table>.shape`) is saved with the default **safe** capture, which leaves out the
   values that `min`, `max` and `allowed_values` rules need: `checkProfile` on it returns
   `passed: false` with `violationCount: 0` and lists those rules under `notEvaluable` (count in
   `notEvaluableCount`; each entry names the column and the rule, never a value), and with
   `failOnViolation = true` the error says `Contract check failed with 0 violation(s); N rule(s)
   not evaluable: order_total: min; order_total: max. The profile was saved with the default safe
   capture ...`. That is not a data problem: check the `.shape` that `profileLakehouseFile`
   wrote instead.

   **Raw values are withheld by default** (as the bridge's `profile`, `check` and `diff` do).
   A column the safe-profile gate classifies (a personal-data pattern such as an email or an
   SSN, or nearly every value distinct, such as an id) has `"min": null, "max": null,
   "redacted": true` in the profile summary; a `checkProfile` violation or a `diffProfiles`
   change about it has `observed` (or `baseline` and `current`) set to `null` and
   `"redacted": true`, in the result and in the error `failOnViolation` / `failOnDrift` raises.
   Every other column is reported as before. Pass `includeRawValues = true` to any of the five
   functions to get the raw values. On the demo data this withholds only `orders.order_id`:
   the day-2 gate fails with the same message (`status: allowed_values; order_total: max`) and
   the same violations, `order_total` observed 7189.882 included. The `.shape` file written to
   `outputPath` is always the full profile and holds real values: keep that folder private.

   **[VERIFY]** for each: that the connection object works as the tests assume
   (`connectToFiles().get_file_client(path)` with `get_file_properties().size`,
   `download_file().readall()`, `upload_data(..., overwrite=True)`; `connectToSql()` with
   `TOP (n)` queries), and that a `UserThrownError` message reaches the caller.

Limits to remember: 240 s per call (100 s via the public endpoint), 4 MB request, 30 MB
response. `profileLakehouseFile` refuses files above `maxMegabytes` (default 50) with a
message pointing to the notebook; that message is intentional and is the demo's honest
answer for large inputs.

## 7. Pipelines

Three definitions live in `pipelines/<name>.DataPipeline/` (`pipeline-content.json` and
`.platform`). They hold placeholders (`<<WORKSPACE_ID>>`, `<<NOTEBOOK_ID:shape_profile>>`,
`<<NOTEBOOK_ID:shape_profile_spark>>`, `<<FUNCTION_SET_ID>>`) for the item IDs, which you
only know after creating the items above.

### 7.1 Import route (if your workspace supports importing/Git-syncing item definitions)

Get the GUIDs (workspace ID and each item's ID appear in the item's URL in the portal:
`.../groups/<workspaceId>/<type>/<itemId>`), then:

```bash
python integrations/fabric/pipelines/build_pipelines.py bind ./bound \
    --workspace-id <workspaceId> \
    --notebook shape_profile=<notebookId> \
    --notebook shape_profile_spark=<sparkNotebookId> \
    --function-set <userDataFunctionsItemId>
```

Then create each pipeline from `./bound/<name>.DataPipeline/` through Git integration or
the Fabric Items API (create item with definition). **[VERIFY]** The Functions-activity
property names (`functionSetId`, `functionName`, `parameters`) and the `Fail` activity
`errorCode` field were written from the documented shape and are the most likely to need a
correction. If an import is rejected, use the manual route below.

### 7.2 Manual route (always works; about 10 minutes per pipeline)

**Pipeline (a) `shape_gate_notebook`** (repeat with `shape_profile_spark` for (a2)
`shape_gate_spark`; the spark notebook must have the Environment attached, and the
Environment must be published in **Full** mode)

1. **New item > Data pipeline**, name `shape_gate_notebook`.
2. Add **Parameters** (pipeline canvas > Parameters tab):
   `tableName` string `orders_day1`; `contractPath` string `contracts/orders.json`;
   `baselinePath` string (empty); `outputDir` string `shape`; `failOnDrift` bool `false`.
3. Add a **Notebook** activity. Name: **`ProfileTable`** (the name is used in expressions).
   Settings: **leave Connection empty** (it is optional; the dialog's *Workspace identity*
   default makes the activity fail), then workspace, notebook `shape_profile`. **Base parameters**, one per notebook
   parameter, with dynamic content:
   `tableName` (String) `@pipeline().parameters.tableName`, likewise `contractPath`,
   `baselinePath`, `outputDir`, and `failOnDrift` (Bool) `@pipeline().parameters.failOnDrift`.
   For `shape_profile` (not for `shape_profile_spark`) add one more base parameter,
   `_inlineInstallationEnabled` (**Bool**) `true`: without it the notebook's `%pip install` cell
   is skipped in a pipeline run and `import shape` fails. **[VERIFY]**
4. Add an **If Condition** activity named `CheckGate`, connected from `ProfileTable` **On
   success**. Expression (dynamic content), **[VERIFY]**:

   ```
   @json(activity('ProfileTable').output.result.exitValue).passed
   ```

   Fallback if the If Condition rejects a non-boolean or a string: wrap it,
   `@equals(json(activity('ProfileTable').output.result.exitValue).passed, true)`.
   To see what the activity really returns, run once and open the *Output* of `ProfileTable`
   in the run details; the exit value is under `output.result.exitValue` (a JSON string).
5. In the **False** branch add a **Fail** activity named `FailGate`. Error code
   `ShapeGateFailed`. Message (dynamic content), **[VERIFY]**:

   ```
   @concat('Shape gate failed for ', pipeline().parameters.tableName, ': ', string(json(activity('ProfileTable').output.result.exitValue).violations))
   ```
6. Leave the **True** branch empty (or add your next step there). **Validate**, **Save**.

**Pipeline (b) `shape_gate_udf`**

1. New data pipeline `shape_gate_udf`. Parameters: `filePath` string `demo/day1/orders.parquet`;
   `profilePath` string `shape/orders/latest.shape`; `contract` **object** (paste the
   contents of `contracts/orders.json`).
2. Add a **Functions** activity named `ProfileFile`: Type *Fabric user data functions*.
   **Connection** is required, and on a fresh workspace its list shows *No results found*:
   create one first. In the Connection field choose **Browse all**, pick the *Fabric user data
   functions* connection type, and sign in with your **organizational account** (OAuth 2.0);
   save the connection, then select it. **[VERIFY LIVE]** (the exact labels of the connection
   dialog). Only then choose workspace, the `shape_udf` item and function
   `profileLakehouseFile`. Parameters:
   `filePath = @pipeline().parameters.filePath`,
   `outputPath = @pipeline().parameters.profilePath`, `maxMegabytes = 50`. **[VERIFY]**
3. Add a second Functions activity `CheckContract`, connected **On success** from
   `ProfileFile`, with the same Connection, function `checkProfile`. Parameters:
   `profilePath = @pipeline().parameters.profilePath`,
   `contract = @pipeline().parameters.contract`, `failOnViolation = true`.
4. There is no If Condition: with `failOnViolation = true` the function raises
   `UserThrownError`, so the activity, and therefore the pipeline, fails, with the
   violations in the message. Validate and save.

### 7.3 Expected pipeline results

| Pipeline | Parameters | Expected |
|---|---|---|
| `shape_gate_notebook` | defaults (`orders_day1`) | Succeeded; `CheckGate` takes the True branch |
| `shape_gate_notebook` | `tableName = orders_day2` | **Failed** at `FailGate`; the error message lists the violations |
| `shape_gate_spark` | as above | same results as the Python notebook pipeline |
| `shape_gate_udf` | `filePath = demo/day1/orders.parquet` | Succeeded |
| `shape_gate_udf` | `filePath = demo/day2/orders.parquet` | **Failed** at `CheckContract`; the message lists the violations |

### 5.1 Distributed PySpark notebook: `shape_profile_distributed`

For tables too large for the driver. Import `shape_profile_distributed.ipynb`, attach
`shape_demo` and `shape-env` (Shape must be installed on the executors, which the Environment
does; for the best speed upload the Linux x86_64 platform wheel to the Environment as well as
the pure wheel, so executors run the Rust kernel).

- `mode = "distributed"` (default): every partition is profiled on the executors in bounded mode
  through `mapInArrow`; the driver receives the small partial profiles one partition at a time
  and merges them. No rows reach the driver. The result is a **bounded** profile: counts, min,
  max, mean, variance and null counts are exact; distinct counts (HyperLogLog, about 0.8%),
  quantiles (KLL, rank error about 1%) and top values (SpaceSaving, 64 slots, with error terms)
  are within the bounds recorded in the profile's `error_models`. `partitions` repartitions first.
- `mode = "exact"`: the driver-only exact profile (the same as `shape_profile_spark`), for tables
  that fit in driver memory, and the only mode that checks a contract or diffs a baseline.
- The distributed mode **does not check contracts**: it raises if `contractPath` or `baselinePath`
  is set, and its exit value carries `"checked": false`. Do not use it as a pipeline gate; use
  `shape_profile_spark` or `mode = "exact"` for gates.
- Artifacts (distributed): `<table>.profile.json` (the full bounded profile, strict JSON) and
  `<table>.summary.json` (one line per column). The exit value has the keys of section 8 plus
  `kernel`, `mode` (`bounded` or `exact`) and `checked`.
- Each partition's partial profile is about 20 KB per column; merging is sequential on the driver.
- Merge order is Spark's partition order, so a given partitioning always gives the same profile.

Expected, on the day-1 table: `rows` equals the table's row count, `mode: "bounded"`,
`checked: false`, and the column statistics agree with `shape_profile_spark`'s summary (null
counts exactly, distinct counts within about 1%). **[VERIFY]** `df.rdd.getNumPartitions()`,
`mapInArrow` and `toLocalIterator` on your Runtime, and that the executors can `import shape`.

## 8. Parameters reference

| Parameter | Used by | Meaning |
|---|---|---|
| `tableName` | notebooks | Delta table in the default lakehouse; `schema.table` accepted |
| `contractPath` | notebooks | contract JSON, relative to `Files/` (or absolute); empty means no contract |
| `baselinePath` | notebooks | earlier `.shape`, relative to `Files/`; empty means no diff |
| `outputDir` | notebooks | artifacts go to `Files/<outputDir>/<table>/<timestamp>/` |
| `failOnDrift` | notebooks | `true`/`True`/`1` make drift against the baseline fail the gate (strings from a pipeline are accepted) |
| `mode`, `partitions` | `shape_profile_distributed` | `distributed` (default) or `exact`; repartition count for the distributed mode (0 keeps the table's own) |
| `filePath`, `outputPath`, `maxMegabytes` | UDF | file relative to `Files/`; where to write the `.shape`; size cap in MB (default 50) |
| `tableName`, `maxRows`, `outputPath` | UDF | table via the SQL endpoint (`table` is read as `dbo.table`; `schema.table` as given); row cap (default 1,000,000, max 5,000,000) |
| `profilePath`, `contract`, `failOnViolation` | UDF | saved full-capture `.shape` (as `profileLakehouseFile` writes; a notebook's safe-capture artifact leaves rules `notEvaluable`); contract dict; raise on violations or rules not evaluable |
| `baselinePath`, `currentPath`, `failOnDrift` | UDF | two saved `.shape` files; raise on drift |
| `includeRawValues` | UDF (all five profile, check and diff functions) | `false` (default) withholds the raw values of classified columns (`null`, `"redacted": true`); `true` returns them |

Notebook exit value (compact, well under 1 MB):
`{table, rows, passed, violations, drifted, changes, artifactPath, sampled, truncated, kernel}`
(`shape_profile_distributed` adds `mode` and `checked`).
`violations` and `changes` are capped at 100 entries each (`truncated: true` if cut).

## 9. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Exit value says `"kernel": "python"` but you wanted Rust | the install cell names the pure wheel by default: upload the platform wheel (`sqllocks_shape-0.9.3-cp311-abi3-manylinux_2_28_x86_64.whl`, Linux x86_64, Python 3.11+) to *Resources > builtin*, put its path in place of the pure wheel's in the install cell, and rerun it |
| `ModuleNotFoundError: shape` in a Spark executor (distributed notebook) | Shape is not installed on the executors: attach the Environment and publish it; in Quick mode check the session started after the publish |
| `ModuleNotFoundError: shape` in the Python notebook | the `%pip install` cell did not run or the wheel is not in *Resources > builtin*; kernel must be Python, not PySpark. In a **pipeline run** inline `%pip` is off unless the notebook activity passes the Boolean parameter `_inlineInstallationEnabled = true` (section 4) |
| `pip` complains about `pyarrow`/`numpy` versions | Shape needs `numpy>=2,<3` and `pyarrow>=14`. A conflict naming only `matplotlib 3.8.2 requires numpy<2` is expected (section 4, step 3). Otherwise, in the Python notebook `%pip install "pyarrow>=16"` (pyarrow before 16 cannot load with numpy 2) and restart the kernel; in the Environment see `environment.yml` |
| Session has 2 vCores | the `%%configure` cell must run first in a fresh session; stop the session and rerun |
| Pipeline gets no exit value / the If Condition fails to evaluate | the `exit` call is inside `try`/`except`, is not the last statement, or the notebook failed earlier; open the Notebook activity output. Do not add code after `exit` |
| Environment changes not picked up | Quick mode applies to notebooks only; use Full mode and wait for the publish to finish before a pipeline run; the first session start after a publish takes 1 to 3 minutes |
| PyPI blocked (outbound access protection) | upload every dependency as a custom wheel to the Environment |
| Spark 1.3 runtime | works: the notebook falls back to `toPandas()`; `toArrow()` needs Spark 4 |
| `Table or view not found` in the Spark notebook | attach the default lakehouse; for schema-enabled lakehouses use `dbo.orders_day1` |
| UDF: `... is N MB, above the 50 MB limit` | by design (240 s limit). Raise `maxMegabytes` only if a call stays well inside the limit, or use the notebook path |
| UDF: publish fails on the library | the wheel must be `py3-none-any` and under 28.6 MB; public libraries come from PyPI |
| UDF: timeout after 100 s | you are calling through the public endpoint (100 s); use the pipeline/portal path (240 s) or a smaller input |
| UDF: parameter rejected | names must be camelCase; `contract` must be a JSON object |
| Notebook says `No .parquet files under ...` | default lakehouse not attached, or data not under `Files/demo/` |
| `OSError: Generic LocalFileSystem error: Unable to rename file` writing a Delta table | the write went through the `/lakehouse/default/Tables` mount, which refuses delta-rs's rename. `shape_setup` and `shape_generate` write to the OneLake `abfss://` URI instead (section 3, step 3); if the printed location is a local path, attach the default lakehouse, or set `TABLES_URI` in `shape_setup` |
| `ModuleNotFoundError: No module named 'shape.integrations'` | PyPI's older `sqllocks-shape` 0.9.0 was installed instead of the uploaded wheel: install the wheel by file path, `builtin/sqllocks_shape-0.9.3-py3-none-any.whl` (section 4, step 3), and restart the session |
| `ValueError: numpy.dtype size changed` on `import pandas` or `pyarrow` | numpy 2 with the runtime's pandas 2.1.4: the install cell must also upgrade pandas (`"pandas>=2.2.2,<3"`, section 4, step 3) |

## 10. Verify in the workspace on first run

Not checked live by the builder; each is a risk until you confirm it.

1. `%%configure {"vCores": 8}` is accepted as the first cell of a Python notebook.
2. `%pip install "numpy>=2,<3" "pandas>=2.2.2,<3" builtin/sqllocks_shape-<version>-py3-none-any.whl`
   installs the uploaded wheel (`Shape <version>, kernel: python`; with the platform wheel's path,
   `kernel: rust`), and `import shape.integrations` works. **[VERIFY LIVE]**
3. **The exit-value expression** `@json(activity('ProfileTable').output.result.exitValue).passed`
   evaluates in the If Condition (and the fallback with `@equals(...)`).
4. The Fail activity's message expression and `errorCode` field.
5. The Functions-activity JSON property names in the imported pipeline, and that its
   parameters accept the `contract` object.
6. Notebook base parameters: `failOnDrift` arriving as Bool or string (the notebook accepts both).
7. Runtime 2.0's bundled numpy, pyarrow and pandas satisfy `numpy>=2,<3` and `pyarrow>=14`.
8. Quick mode installs the wheel for interactive runs; Full mode for pipeline runs.
9. `DataFrame.toArrow()` on Runtime 2.0; for `shape_profile_distributed`: `mapInArrow` and
   `toLocalIterator` with Shape installed on the executors; `df.count()` and the driver memory at your table size.
10. The UDF file/SQL client calls listed in section 6 and that `UserThrownError` messages
    and properties are shown to the pipeline.
11. The real Shape API (lane L1) behaves like the stub the tests used: `shape.profile(table,
    name=...)`, `shape.check(p, contractPath)`, `shape.diff(base, cur)`, `shape.save/load`.
    If `pytest tests/demo/fabric` fails after the merge, that is the first thing to read.
12. The generation items (PF-06): section 12.6.
13. **`_inlineInstallationEnabled` (issue #7).** Run `shape_gate_notebook` from the pipeline (not
    interactively): the `%pip install ... builtin/sqllocks_shape-...whl` cell must install Shape (the
    run output shows `Shape <version>, kernel: ...`) with the Boolean base parameter
    `_inlineInstallationEnabled = true`; without it the run must fail at `import shape`
    (that is the documented default, which confirms the parameter is what turns it on). Also
    check that the builtin wheels install in a pipeline run, that the parameter is accepted as
    a Boolean in the imported definition, and that no High Concurrency session tag is set.
    If a pipeline run still cannot install, run the gate with the PySpark notebook and the
    Environment (pipeline (a2)) instead.

## 11. Owner live dry-run checklist

Record timings as measured in `demo/LIVE_TIMINGS.md` (machine, vCores, row counts,
seconds); do not extrapolate.

- [ ] Prerequisites met (section 1); `pytest tests/demo/fabric -q` passes locally and says `real`
- [ ] Lakehouse `shape_demo` created; demo Parquet and contracts uploaded
- [ ] `shape_setup` ran; Delta tables `*_day1` and `*_day2` exist
- [ ] `shape_profile` on `orders_day1`: session shows 8 vCores; `passed: true`; report renders; artifacts written
- [ ] `shape_profile` on `orders_day2` with the day-1 baseline: `passed: false`, expected violations, `drifted: true`
- [ ] Environment `shape-env` published on Runtime 2.0 (Quick); version check ok
- [ ] `shape_profile_spark` day 1 and day 2 give the same exit JSON as the Python notebook
- [ ] Pipeline run of `shape_profile` installs Shape with `_inlineInstallationEnabled = true` (section 10, item 13); without the parameter it fails at `import shape`
- [ ] `shape_profile` exit value reports `"kernel": "python"` with the pure wheel's path in the install cell (and `rust` with the platform wheel's path instead)
- [ ] `shape_profile_distributed` (`distributed`) on a large table: finishes, `rows` equals the table's count, `checked: false`, `<table>.profile.json` written; with a contract set it fails with the explanatory error
- [ ] `shape_profile_distributed` (`exact`) equals `shape_profile_spark` on day 1 and day 2
- [ ] Environment re-published in **Full** mode before pipeline (a2)
- [ ] `shape_udf` published; every function in the section 6 table returns as expected
- [ ] Pipeline `shape_gate_notebook`: day 1 succeeds; day 2 fails with violations visible (exit-value expression **verified**)
- [ ] Pipeline `shape_gate_spark`: same
- [ ] Pipeline `shape_gate_udf`: day 1 succeeds; day 2 fails at `CheckContract` with violations
- [ ] Timings for each step recorded in `demo/LIVE_TIMINGS.md`
- [ ] The generation checklist (section 12.7)
- [ ] Anything in section 10 that needed a correction is written down (open an issue or tell the lead)


## 12. Generating data in pipelines (PF-06)

Everything here runs on the generation engine, so what a notebook or function generates is what
`shape generate` writes for the same domain, scale and seed. **Built and tested locally
(`pytest tests/demo/fabric/test_generate.py`), not run in a Fabric workspace.**

### 12.1 Install the domains

A domain is a plugin (`sqllocks-shape-domains`): next to the Shape wheel, upload the wheel `sqllocks_shape_domains-0.9.3-py3-none-any.whl`
(`pip wheel --no-deps plugins/shape-domains`, or the release) to *Resources > builtin* of each
notebook (a Python notebook cannot attach an Environment). The install cell of both notebooks
installs both wheels by file path (section 4, step 3):

```
%pip install "numpy>=2,<3" "pandas>=2.2.2,<3" builtin/sqllocks_shape-0.9.3-py3-none-any.whl builtin/sqllocks_shape_domains-0.9.3-py3-none-any.whl
```

The domains wheel requires `sqllocks-shape==0.9.3`; pip takes the Shape wheel given by path for it,
never the index copy. Both notebooks run from the pipeline `shape_generate_gate`, which passes
`_inlineInstallationEnabled = true` to each of them (inline `%pip` is off in pipeline runs
otherwise; see section 4). For `generateSample`, upload the same wheel as a **private library**
of `shape_udf`, next to the Shape wheel (it is `py3-none-any` and about 2 MB, far under the
28.6 MB limit; [`udf/requirements.md`](udf/requirements.md)). Never list `sqllocks-shape==0.9.3`
as a public library: that is PyPI's older package. **[VERIFY LIVE]** that the UDF library
resolver satisfies the domains wheel's requirement `sqllocks-shape==0.9.3` with the uploaded
private Shape wheel (check in the publish log that no `sqllocks-shape` is downloaded from PyPI).

### 12.2 `shape_generate`: a domain into Delta tables

1. Import `shape_generate.ipynb`, attach the default lakehouse (`shape_demo`).
2. Run it with the defaults (`domain = "retail"`, `scale = "small"`, `seed = 42`).
   - Expected: nine Delta tables (`customer`, `address`, `product_category`, `product`, `store`,
     `promotion`, `order`, `order_line`, `return`) under *Tables*, 21,750 rows in all; the exit
     value lists each table with its row count and `contractPath = "shape/retail/contract.json"`.
   - `Files/shape/retail/contract.json` is the contract that the domain's own schema implies for
     these tables (exact row counts, required columns, no extra columns, types, `nullable: false`,
     null-rate limits, primary-key uniqueness, enumerated values); `generation.json` records the run.
3. Parameters: `domain`; `scale` (a preset of the domain: `small`, `medium`, ...; `shape presets`);
   `seed` (the same seed always gives the same rows); `mode` (`3nf` or `star`; empty is the domain's
   default); `tablePrefix` (tables are `<tablePrefix><table>`); `writeMode` (`overwrite` is repeatable,
   `append` adds the rows again); `outputDir`. Names are checked: letters, digits and underscores only.
4. The data is generated in the notebook's memory: a Python notebook with 8 vCores (64 GB) takes
   `small` and `medium` comfortably; use a smaller scale, or `shape generate` on a Batch node
   (ADF runbook), for more.
5. Timestamps are stored as microseconds (Delta has no nanosecond type), so a table read back has
   `timestamp[us]` where the engine's own output has `timestamp[ns]`; the values are equal.

### 12.3 `shape_profile_domain`: profile, then check the contract

1. Import `shape_profile_domain.ipynb`, attach `shape_demo`, run it after `shape_generate` with the
   same `tablePrefix`.
   - Expected: `"passed": true`, `"violations": []`, `rows` 21,750, a `tables` object with each
     table's row count; the HTML report renders (all nine tables, with the relationships the
     profiler detected); artifacts in `Files/shape/retail/<timestamp>/`.
2. To see it fail: overwrite a table (for example delete rows from `customer`), run again. Expected:
   `"passed": false` and a violation such as `customer:row_count.min`; a missing table makes the
   notebook fail with an error naming it; it never passes without reading every table in the contract.
3. `baselinePath` (an earlier `.shape` artifact) and `failOnDrift` work as in section 4.

### 12.4 Pipeline `shape_generate_gate`

`GenerateDomain` (notebook `shape_generate`) -> `ProfileAndCheck` (notebook `shape_profile_domain`,
which is given the contract path the first notebook returned) -> `CheckGate` (If Condition on
`passed`; **False** runs `FailGate`, error code `ShapeContractFailed`).

- Import it as in section 7.1: add `--notebook shape_generate=<id> --notebook shape_profile_domain=<id>`
  to the `bind` command. Or build it by hand as in 7.2 with the activities above.
- Parameters: `domain`, `scale`, `seed`, `mode`, `tablePrefix`, `writeMode`, `outputDir`,
  `baselinePath`, `failOnDrift`. The contract path is not a parameter: the second notebook reads it
  from the first one's exit value, **[VERIFY]**:

  ```
  @json(activity('GenerateDomain').output.result.exitValue).contractPath
  ```
- The gate expression is `@json(activity('ProfileAndCheck').output.result.exitValue).passed`
  (**[VERIFY]**, the same expression family as section 7.2).
- Expected: with the defaults it succeeds and the If Condition takes the True branch. After
  damaging a table between the two notebooks (or running only `shape_profile_domain` on a damaged
  table) it fails at `FailGate`, with the violations in the message.

### 12.5 `generateSample` (User Data Function)

`generateSample(domain: str, table: str, rows: int = 10000, seed: int = 42) -> pd.DataFrame`.
Test it from the portal, for example `domain = retail`, `table = customer`, `rows = 100`, `seed = 7`:

- Expected: a 100-row DataFrame with the customer columns, identical on every call with the same
  arguments; `rows = 0`, an unknown domain or table, or a name with characters other than letters,
  digits and underscores gives an error that names the problem.
- It generates the whole domain at its default scale (the computed columns and business rules need the
  related tables), with the requested table at `rows` rows, and returns that one table. With `rows` equal to
  the table's count at that scale (`customer` 1,000, `order` 5,000, `order_line` 12,500, ... for `retail`) it
  is exactly that table of a full run with the same seed: the tests assert this for all nine retail tables.
  With another `rows` the foreign keys are valid and the context tables are unchanged.
- `rows` is capped at 500,000, and the response is cut to the leading rows that fit in 25 MB of JSON
  (the response limit is 30 MB). Nothing says the cut happened except the row count: compare it with
  `rows`.
- The domain and table are looked up among the installed domains and the schema's tables; nothing the
  caller writes is used to build a path or a statement.
- **[VERIFY]** that a `pd.DataFrame` return of this size is serialized and returned within the limits
  (30 MB response, 240 s), and the time of the first call (it imports the domain's reference data).

### 12.6 Verify in the workspace on first run (PF-06)

1. The two-wheel install line resolves in a notebook (section 12.1), and the exit value reports the kernel.
   In the pipeline run both notebooks install with `_inlineInstallationEnabled = true` (section 10, item 13).
2. The notebook writes the Delta tables to the default lakehouse's OneLake URI
   (`abfss://<workspaceId>@onelake.dfs.fabric.microsoft.com/<lakehouseId>/Tables/<table>`, printed
   as `Delta tables go to ...`) with the notebook's storage token, not through
   `/lakehouse/default/Tables` (a Delta write through the mount fails: section 3, step 3). Check that
   the printed URI is the lakehouse's Tables ABFS path and that the tables appear in the lakehouse
   explorer and the SQL endpoint. **[VERIFY LIVE]**
3. `/lakehouse/default/Files/...` is writable from the Python notebook for `contract.json`.
4. Both exit-value expressions of section 12.4.
5. `generateSample` returns a DataFrame this size through the portal and the Functions activity
   (which needs the user-data-functions Connection of section 7.2 (b), step 2).

### 12.7 Owner live dry-run checklist (PF-06)

- [ ] The domains wheel is installed (notebooks and `shape_udf`)
- [ ] `shape_generate` (defaults): nine tables, 21,750 rows, `contract.json` written; a second run with the same seed leaves the same tables
- [ ] `shape_profile_domain`: `passed: true`; after damaging a table, `passed: false` with the named violation
- [ ] Pipeline `shape_generate_gate`: succeeds with the defaults (both exit-value expressions **verified**); fails at `FailGate` on a damaged table
- [ ] `generateSample` called from the portal and from a Functions activity: row count, determinism, and the errors above
- [ ] Timings (generate, profile, `generateSample`) recorded in `demo/LIVE_TIMINGS.md`


## 13. dbt in pipelines (ISS2-dbt)

The pattern, the commands and the report are in [docs/DBT.md](../../docs/DBT.md). **Built and
tested locally, and against DuckDB (`pytest -m dbt plugins/shape-dbt/tests`,
`pytest tests/demo/fabric/test_dbt.py`); not run in a Fabric workspace.** The dbt job is a Fabric
preview (tenant setting "dbt jobs (preview)").

`RunDbt` (the dbt job) -> `ProfileDbtOutputs` (notebook `shape_profile_dbt`, run when the dbt job
has *completed*, so a failed dbt test still gives the report) -> `CheckGate` (If Condition on
`passed`; **False** runs `FailGate`, error code `ShapeDbtGateFailed`).

1. Upload `sqllocks_shape_dbt-0.9.3-py3-none-any.whl` (`pip wheel --no-deps plugins/shape-dbt`) to
   *Resources > builtin* next to the Shape wheel; the notebook installs both with `%pip` and the
   pipeline passes `_inlineInstallationEnabled = true` (section 4).
2. Import `shape_profile_dbt.ipynb`, attach the lakehouse that holds the dbt models' tables.
3. Create the pipeline with `bind` as in section 7.1, adding `--notebook shape_profile_dbt=<id>
   --dbt-job <id>`, or build it by hand as in 7.2 with the activities above.
4. Parameters: `dbtCommand` (`build`), `models` (comma-separated model names; each is a Delta table
   `<tableRoot>/<model>`), `tableRoot`, `contractPath` (a multi-table contract; `shape to-dbt-tests`
   compiles the same contract to dbt tests), `baselinePath` (an earlier `.shape` of the models),
   `runResultsPath` and `manifestPath` (the dbt job's `run_results.json` and `manifest.json`, under
   `Files/` or absolute), `outputDir`, `failOnDrift`.
5. Expected exit value: `{models, rows, passed, dbtFailed, dbtTotal, violations, drifted, changes,
   byColumn, artifactPath, reportPath, truncated, kernel}`; `Files/shape/dbt/<timestamp>/` has
   `report.md`, `report.json`, `dbt.shape` and `dbt.html`.

### 13.1 Verify in the workspace on first run (ISS2-dbt)

1. **The dbt job activity.** `RunDbt` has the type `DbtJob` with `dbtJobId`, `workspaceId` and
   `command`. These are the builder's reading of the preview's item model and are **not** taken
   from a real export: replace the activity with one exported from a workspace where the dbt job
   preview is enabled (and keep its name, `RunDbt`, and the `Completed` dependency of the next
   activity). If the preview has no pipeline activity, run the dbt job on its own schedule and start
   `shape_profile_dbt` after it.
2. Where the dbt job writes `run_results.json` and `manifest.json` in OneLake. Microsoft Learn names
   `manifest.json` and `catalog.json` for `docs generate`; whether a `build` or `test` run leaves
   `run_results.json` next to them is not confirmed. The notebook takes both paths as parameters.
3. How a notebook reads the model tables: Lakehouse tables (`dbt-fabricspark`) are Delta tables of
   the default lakehouse; Warehouse tables (`dbt-fabric`) need an absolute OneLake path in
   `tableRoot`, which was not tried.
4. The exit-value expressions of `CheckGate` and `FailGate` (as in section 10, item 3 and 4), and
   `_inlineInstallationEnabled` for this notebook (item 13).
5. The dbt runtime's version of dbt Core (documented as 1.11) reads the `arguments:` form of test
   arguments that `shape to-dbt-tests` writes (dbt 1.10 and later), and that `dbt_utils` and
   `dbt_expectations` install from the package hub in the job. If not, use `--args-style inline`.
6. Seed load time of a Shape seed on `dbt-fabric` and `dbt-fabricspark` (docs/DBT.md, size guidance).

### 13.2 Owner live dry-run checklist (ISS2-dbt)

- [ ] The dbt preview is enabled; a dbt job with the sample project (`examples/dbt_jaffle_shop`, seeds from `shape dbt-seeds`) runs `build` and passes
- [ ] The location of `run_results.json` and `manifest.json` is written down (13.1 item 2)
- [ ] `shape_profile_dbt` run by hand after the job: `passed: true`, `dbtFailed: 0`, `report.md` renders
- [ ] A failing dbt test (for example a tampered model): `passed: false`, `dbtFailed >= 1`, the column appears in `report.md`
- [ ] Pipeline `shape_dbt_gate`: succeeds on the clean run; fails with `ShapeDbtGateFailed` on the failing one, and the report path is in the message
- [ ] Anything in 13.1 that needed a correction is written down (open an issue or tell the lead)
## 14. Profile a semantic model (W2-06)

In a Fabric notebook (a Python notebook with `semantic-link-sempy`, which Fabric runtimes ship, or
`%pip install 'sqllocks-shape-fabric[semantic-link]'`), one cell reads a table of a semantic model
and one profiles the whole model with its relationships:

```python
import shape

# one table: semantic-model://<workspace>/<model>/<table>
prof = shape.profile("semantic-model://Sales/Retail/Customer")
shape.save(prof, "/lakehouse/default/Files/shape/customer.shape")

# the whole model, with its declared relationships (same as `shape profile-model Sales/Retail`)
from shape_fabric.semantic_profile import profile_model

model = profile_model("Sales", "Retail", max_rows=100_000)
shape.save(model, "/lakehouse/default/Files/shape/retail.shape")
```

Workspace and model are names or GUIDs. See [cloud-sources.md](../../docs/plugins/cloud-sources.md#semantic-models-semantic-model)
and [fabric-commands.md](../../docs/plugins/fabric-commands.md#profile-model). **[VERIFY]** the
first run in a real tenant (section 11): the column and relationship tables `sempy` returns are
read by the names the fake in the tests uses.

Shape reads mixed `sempy` Date, DateTime, and Time values, preserves nulls, and normalizes timezone-aware DateTime values to UTC.
