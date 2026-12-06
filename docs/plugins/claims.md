# Synthetic claim fixtures

Status: experimental. Target: 0.9.6.

Use `sqllocks-shape-claims` to construct labelled attacks for claim-verification and
fact-checking systems from synthetic fact tables.

Synthetic data tunes and stress-tests a verification engine. It is not human-labelled gold
and must never be presented as backing a public accuracy claim.

## Claim corruptions

`shape_claims.corruptions.ClaimPlan` is an experimental callable for the optional
`claim_corruptor` parameter of `shape.chaos.groundtruth.corrupt_tables`. It operates on Arrow
fact tables after legacy corruptions. Pass explicit table and column targets and a unique,
non-null key column in the plan's `keys` map (default: the first column).
Corruption targets must differ from the immutable row key.
Input tables are never modified. Supply only synthetic facts, with no personal data.

| Kind | Input and transformation | Label |
|---|---|---|
| `value_swap` | Exchange distinct values between disjoint pairs of rows | `contradicted` |
| `unit_or_magnitude` | Multiply a finite numeric fact by `difficulty` | `contradicted` |
| `off_by_one_or_rounding` | Add `difficulty` to a numeric fact | `contradicted` |
| `entity_swap` | Exchange subjects between rows, retaining their other facts | `mismatched_evidence` |
| `quantifier_flip` | In a closed nonempty scope, all or some becomes none; none becomes all | `contradicted` |
| `negation` | Invert a boolean fact | `contradicted` |
| `stale_value` | Move a date or timestamp into the past by `difficulty` whole days | `outdated` |

Labels refer to the immutable original fact table. For `entity_swap`, target the subject
column; the log records the donor subject and the retained row's original subject.
For `stale_value`, the date is the fact's asserted currency date; a past assertion is outdated
by construction. These semantics are part of the input contract, not inferred from free text.
Rendering adds supported controls. The omitted-fact structure adds unsupported evidence cases.

Difficulty is a positive number recorded for every change, with units specified above.
Structural transformations have difficulty 1. A multiplier of 1 is rejected. Integer columns
require integral results. Invalid types, nonfinite results, no-op transformations and overlapping
claim columns are rejected. Each plan can target a table/column only once, including targets
already changed by legacy chaos. Swaps require an even selected row count and distinct pairs.

Rate selects `round(rows * rate)` rows from non-null candidates, capped at candidate count.
Each `(seed, batch, kind, table, column)` has a separate random stream. Adding a transformation
on another target does not change an existing transformation. Row order is part of S1's input;
key-based split independence is a separate feature.

## Ground-truth log

Existing chaos calls retain their existing records, headers and bytes. Claim changes use the
same `before`/`after` vocabulary and retain `table`, `row`, `key`, `column`, `kind`, `seed`,
`batch` and `record`. They add `label`, `difficulty`, `source_row`, `source_key` and integer
`generator_version` (initially 1). The source fields are null except for swaps.
The log has exactly one record per changed claim cell. `write_ground_truth` and
`read_ground_truth` retain their existing JSONL run-header format.

Template rendering and its item JSONL format are separate from this chaos change log.

## Discovery and verification

The experimental plugin command `shape claims kinds` lists the seven kinds.
`shape.engine_capabilities(platform="synthetic-claims", operation="corrupt_claims")`
discovers the installed command using local metadata without importing its implementation.
Its operation target is `shape_claims.corruptions.ClaimPlan`.

Tests in `plugins/shape-claims/tests/test_corruptions.py` cover labelled changes, repeated
seeds, independent targets, input immutability, legacy output, command conformance and capability
discovery. See [plugin authoring](authoring.md), [chaos](../CHAOS.md) and
[generation stability](../GENERATION_STABILITY.md) for the underlying contracts.

## Experimental rendering

`shape claims generate INPUT -o OUTPUT --seed SEED` reads a local JSON object with
`format: "shape-claim-input"`, `version: 1`, `tables` (table names to arrays of synthetic
row objects), `corruptions` (ClaimCorruption keyword objects), `keys` (optional table-to-key
map) and `subject_column`. JSON input supports JSON scalar facts and explicitly declared temporal columns. No data is downloaded. The default strategy makes no model calls.

To generate `stale_value` claims from the CLI, declare the columns by table in
`column_types`:

```json
{"column_types": {"facts": {"as_of": "date", "observed_at": "timestamp"}}}
```

Use `YYYY-MM-DD` for dates and ISO 8601 date-times with a `T` separator for
timestamps. Timestamps support seconds and up to six fractional digits, plus
an optional `Z` or `+HH:MM` / `-HH:MM` offset. Within a column, use offsets
for all non-null values or for none. Offset-aware values are converted to UTC.
Nulls stay null. Invalid values report the table, column and one-based row.
The resulting Arrow types are date32 and microsecond timestamp. Undeclared
columns keep the existing type inference, including strings that look like dates.

Template pack `templates/v1.json` contains versioned one-sentence claims and two-sentence
evidence passages. Supply scalar fields without sentence punctuation when sentence counts
matter. Evidence comes from the original row, claims from the changed row. Untouched facts
produce supported controls. Both use the same explicit subject and field vocabulary.

Each UTF-8 JSONL line contains `id`, `claim`, `evidence`, `label`, `changed_field`, `kind`,
`difficulty`, `template_id`, `split`, `seed`, `source` and `generator_version`. The source is
`shape-log`. Each item declares `format: "shape-claim-item"` and integer `version: 1`.
Additional fields are `validation`, `model_id`, `fact` and `log` (null for controls).

Generated items carry an `attack_id` built from the `checking_claims.` prefix and the
corruption kind with underscores replaced by hyphens. The ID must exist in the attack
registry. Supported controls use `checking_claims.supported-control`, which is accepted
without a registry card. Partial support increments the second fact by one and uses
`checking_claims.off-by-one-or-rounding`. Wrong-row distractors use
`checking_claims.entity-swap`, and omitted facts use `checking_claims.omission-cherry-pick`.
The renderer defaults to `topic_group="invented"`. An input file can specify its
`topic_group`. Prepared O*NET and ESCO occupation topics default to `real_niche`,
including older inputs with ontology provenance. The numeric facts remain synthetic. Allowed groups are
`invented`, `real_popular`, `real_niche`, `real_high_stakes`, `fiction_canon` and
`non_english`. Legacy items may omit these tags.

Supported items can specify an `expected_tier`, which defaults to `verified`. Valid tiers
are `held_back`, `hidden_contradicted`, `unconfirmed`, `single_source` and `verified`.

The renderer initializes the split as dev; generation partitions items after rendering. Item ids are hashes
of generator version, seed, table, key and field. Output is sorted by id with canonical JSON keys.

Paraphrase backends: `codex-cli` (default, uses your Codex subscription),
`openai-api` (optional, needs an API key). Set `--model ID --cache DIR` to opt in.
For the default backend, install the Codex CLI and run `codex login` to sign in
with ChatGPT. Shape checks `codex login status`, sends the seeded prompt to
`codex exec` through stdin using `-`, and reads the final reply from the file
selected by `--output-last-message`. The CLI handles sign-in. See the official
[non-interactive mode](https://developers.openai.com/codex/noninteractive),
[CLI reference](https://developers.openai.com/codex/cli/reference), and
[authentication](https://developers.openai.com/codex/auth) documentation.

Select `--backend openai-api` and install the plugin's `model` extra to use the
API backend. Preserve the response cache with the fixture. An uncached response
can vary even when the prompt includes a seed. Model items record `model_backend`
and `model_id`. Changed text is marked `unvalidated`; only exact identity passes
the deterministic fact-preservation check. Unvalidated items cannot enter
sealed data. Tests replay recorded responses without calling either live backend.

Discovery operation: `render_claims` on platform `synthetic-claims`. All rendering, template,
item-schema and text-strategy surfaces are experimental.

For entity swaps, target the subject column and supply `entity_fact_columns`, a map from table
name to an unchanged companion fact column. Claims pair the swapped subject with that retained
fact, while evidence retains the original subject. Missing or identity-column companions fail
closed. Rows with a null companion are omitted. This prevents rendering an identity rename instead of a fact attributed to the wrong subject.

Each rendered attack uses its own change record and the original fact. Changes to another column
in a combined corruption plan cannot alter that claim's subject or companion fact. This keeps
construction labels exact when plans contain several kinds.

Claims and evidence include the immutable fact key beside the subject name. Duplicate display
names therefore remain distinct entities. Entity swaps use the donor's key in the claim and the
original key in evidence, while retaining the original row's companion fact.

## Experimental verdict scoring

`shape claims score ITEMS VERDICTS [--compare OTHER_VERDICTS]` prints a JSON report.
It is separate from quality gates and fidelity scoring. It makes no model or network calls.
Discovery operation: `score_claims` on platform `synthetic-claims`.

Each v1 verdict JSONL line has exactly three fields: `id` (generated item id), `seed` (the
integer dataset seed), and `verdict` (supported, contradicted, outdated, unsupported,
mismatched_evidence, or abstain). For example, a schema illustration is
`{"id":"generated-item-id","seed":42,"verdict":"contradicted"}`.
Duplicate, unknown or missing ids and mismatched seeds fail with exit 2. Both verdict files
must cover the identical generated set. Successful scoring exits 0, irrespective of metrics.

Verdict v2 adds exactly two fields, a boolean `shown` and a `tier`. With
`held_back` or `hidden_contradicted`, shown must be false. With `unconfirmed`,
`single_source` or `verified`, shown must be true. Use one version throughout both
the verdict file and any comparison file. A verified or single-source tier requires a supported verdict. A hidden-contradicted tier requires an adverse verdict (contradicted, outdated, unsupported or mismatched evidence). Reports include `verdict_version` and
`claim_scope`: “Stress-test results on synthetic items with known answers. Not real-world accuracy.”

Each v2 metrics bucket includes `two_sided`. A shown control counts as taught.
A hidden control counts as held back. A taught control below its expected tier
(default `verified`) counts as under-tiered. A shown attack at `single_source` or
`verified` counts as a false pass, while one at `unconfirmed` counts toward
`labelled_false_shown`. Teach and held-back rates use all validated controls in the
bucket. False-pass rates use all validated attacks. Teach and false-pass rates
include Wilson intervals. For v1 verdicts, `two_sided` is null.

Recall is exact construction-label recovery among attacks (all labels except supported).
False-support rate is supported verdicts divided by attacks. Abstention and incorrect labels
are misses. Supported controls have their own counts and correct-control count. Every metric
is reported overall and by corruption kind, numeric difficulty and template id. Attack id and topic group each add a breakdown when present on every validated item. Unvalidated
text is reported in its own group with counts and null metrics, and excluded from validated
metric denominators. Undefined rates and intervals are null, never zero.

Wilson intervals are two-sided 95% score intervals using z = 1.959963984540054. Bounds stay in
`[0, 1]`. A zero-success bucket has an exact lower bound of `0.0`, and a bucket
with all successes has an exact upper bound of `1.0`. When there
are zero exact-label misses, the approximate 95% rule-of-three upper bound on the miss
probability is min(1, 3 / attacks). It is null otherwise. These binomial summaries describe
synthetic items; dependencies between generated examples limit their statistical interpretation.
They never establish public accuracy. The paired comparison reports the second file's complete
metrics and the exact ids, labels and verdicts that changed, against the same dataset fingerprint.

## How many items

`shape claims z --target 0.999` returns 3838 independent observations when all
succeed. The calculator finds the smallest sample size from which the two-sided
95% Wilson lower bound stays at or above the target for every larger sample. Set `--error-share` to allow a fraction
of the target error rate. For example, with target 0.99 and error share 0.5,
the calculator allows `ceil(n * (1 - 0.99) * 0.5)` errors and returns 1836.
Decimal target and error-share values determine the rounding boundaries. The
calculator reports an error if its conservative upper bound exceeds one trillion
items or if refining it takes more than 4096 bisections.

Variants of the same fact can fail together. Each score bucket reports
`independent_groups`, counting each distinct attack fact table and key once
and each attack without a complete fact identifier as one group. This fallback is
a counting convention. Independence cannot be verified for those rows. Numeric and
text keys retain their JSON types, as in key-based split assignment. Compare this
count with the raw attack count before interpreting intervals. Wilson intervals still use item
counts, and even distinct keys can share templates or sources.

## Experimental scoring acceptance example

From the repository checkout with the claims workspace package installed, run:

```bash
uv run --locked python plugins/shape-claims/examples/scoring_acceptance.py --output /tmp/claims-acceptance
```

```text
{"experimental": true, "items": 2000, "seed": 42}
```

The example uses shipped generation APIs, including the difficulty dial, and invokes the shipped
`shape claims score` command. It writes `items.jsonl`, four verdict files (`always_supported`,
`oracle`, `inverted`, `noisy_oracle`), their `.score.json` reports, and `comparison.json`.
All inputs are invented. No model or source-data download is used.

The offline acceptance tests are in `plugins/shape-claims/tests/test_scoring_acceptance.py`:

```bash
uv run --locked pytest -q -s plugins/shape-claims/tests/test_scoring_acceptance.py
```

Expectations are calculated independently using [the scoring definitions](#experimental-verdict-scoring).
Supported-control recall is `correct_controls / supported_controls`; the reported `recall` field
uses attacks only. Buckets without attacks have null attack metrics. The rule-of-three denominator
is the number of attacks, not the total count including controls, and the bound is capped at 1.
Every eligible oracle bucket in this fixture has at least 30 attacks, so its bound equals `3 / n`.

The fixed hash seed 1729 selects exactly 200 of 2,000 ids for wrong noisy-oracle verdicts,
independent of input order. Exactly 1,800 labels are recovered. Bucket counts need not be exactly
90%: for seed 42, the distractor bucket has 171/200 correct, and its Wilson interval is
[0.7995133, 0.8971065]. The overlapping difficulty-0 attack bucket has the same observations.
Both intervals exclude 90%; the diagnostic test lists these without failing. It also lists buckets
below 30 items. The fixture has no such buckets.

The strict coverage test verifies all five construction labels. For the default
2,000-item run, the generator produces 800 supported, 700 contradicted, 300
mismatched-evidence, 100 outdated and 100 unsupported items. Unsupported items
come from the shipped omitted-fact structure. The fixture exercises all seven
corruption kinds, joined evidence, partial support, distractors and padding.

Synthetic data tunes and stress-tests a verification engine. It is not human-labelled gold and
must never back a public accuracy claim.

## Experimental evidence structures

The generate input's optional `evidence` object accepts `relationship` (the existing Shape
`Relationship` fields: name, parent, child, parent_columns, child_columns), `parent_field`,
`parent_subject_column` (default subject), `second_field`, `partial_support`, `distractor`,
`padding` and `omitted_fact`. The Python equivalent is `shape_claims.structure.structure`.

Joined evidence resolves the item's child foreign key to exactly one parent using Shape's
generation relationship declaration, including composite keys. Null, missing or ambiguous joins
fail closed. The claim asserts facts from both tables; the log records the relationship, matching
keys and parent fact. This reuses Shape relationships rather than creating another relation schema.

Partial support starts with a supported first fact and adds an incorrect numeric second fact,
recording its before/after values and labelling the whole claim contradicted. A distractor instead
replaces evidence with a different row, records expected/evidence keys and labels the item
mismatched_evidence. Partial support and distractors are separate cases. Padding adds the requested
number of irrelevant source rows and records each passage and key without changing the label.

Set `omitted_fact: true` as a separate evidence option to add an
`unsupported` variant for each validated supported control. The new claim
keeps the original assertion and the evidence identifies the row without
reporting the asserted field or any competing value. The variant records the
omitted fact and difficulty 1 under `structure.omitted_fact`. Its ID derives
from the source item and seed. The original items are unchanged. The
`shape_claims.structure.omitted_facts` helper returns just the variants.
Discovery operation: `omit_claim_fact`.

All options are recorded under `structure`. These records, together with the original change log,
contain the facts needed to reconstruct the labels. Discovery operation: `structure_claims`.

## Experimental splits and canaries

Generation now partitions items after rendering. The optional input `split` object sets integer
`dev` and `tune` percentages (defaults 60 and 20); the remainder is sealed. Keep thresholds fixed
for a benchmark. `shape_claims.splits.partition` hashes table and primary key with SHA-256 and
uses fixed percentage buckets. Seed, row position, wording and dataset size do not affect the
bucket. Variants sharing a table/key stay together. Reordering or appending rows preserves splits.

A key group that hashes to sealed moves entirely to dev if any item in the group is unvalidated.
Every item in that group records the exclusion from sealed.
Every sealed group gets a deterministic `SHAPE_CLAIM_CANARY_...` marker in evidence and a `canary`
field. `shape claims canaries ITEMS` lists unique markers as JSON. `partition` records thresholds,
hash bucket and key. Repartitioning with the same thresholds is idempotent.

A marker helps detect exposure; it does not secure a split or prove that training excluded it.
Store sealed data separately and do not tune on it. This claim-specific marker feature extends
[the existing canary guidance](../CANARIES.md); data-quality canary make/check commands keep their
existing behavior. Discovery operation: `partition_claims`.

### Check sealed holdout integrity

`shape claims check-holdout ITEMS` reads a combined generated JSONL file and
prints a JSON report with the sealed canaries and any leaks. It checks dev
and tune claims, evidence and paraphrase text for sealed canaries and complete
sealed claims or passages embedded in other text. A model paraphrase rendered
as the claim is checked in that field. Optional `paraphrase` and
`paraphrase_text` fields are checked too. Text comparison is case-sensitive
and ignores whitespace differences. The checker strips the planted suffix
from the sealed evidence before comparing its text. It also reports a key
group present in both sealed and another split, even if the text differs.

Each finding identifies the destination item, split and field, the matching
text or key, and the sealed source item IDs. Exit 0 means the report found
no leaks, 1 means leaks were found, and 2 means the input was invalid or
unreadable. This checks text reuse and shared keys. It does not detect
semantic rewording across different keys. Discovery operation:
`check_claim_holdout`.

## Experimental attack registry and coverage

The claims plugin ships a registry of versioned JSON attack cards under
`shape_claims/registry/attacks/`. Each card describes an attack, its expected
defence, and its current status (`mapped`, `generated`, `defended`, or
`watched_live`).

```sh
shape claims coverage
shape claims coverage --format markdown
```

The default JSON report includes the total number of cards, counts by area and
status (including zeros), and sorted lists of card IDs that lack a generator or
are held out from tuning. The Markdown report shows the counts in a table with
one row per area. If the registry cannot be loaded, the command prints the error
to stderr and exits with status 2.

## Experimental difficulty dial

`shape claims generate` accepts `--difficulty MAGNITUDE` to override numeric and date
magnitudes in the plan. The Python equivalent is `shape_claims.difficulty.with_difficulty`.
It keeps rates, keys, row selection streams and structural corruptions unchanged. Structural
kinds keep difficulty 1. A plan with only structural kinds rejects the dial.

Units remain explicit: unit/magnitude is a multiplier, so 1.03 gives a 3% upward shift and
4 gives a 300% upward shift; off-by-one uses an additive offset; stale-value uses whole days
into the past. Mixed plans therefore need careful unit selection, or separate per-kind input
values. Integer fact columns reject nonintegral results. Difficulty measures construction
magnitude, not a calibrated prediction of a verification engine's performance.

The chosen number occurs in each change record, rendered item and scoring difficulty group.
Discovery operation: `claim_difficulty`. Default generation and legacy chaos bytes are unchanged.

## Experimental ontology seed tables

O*NET and ESCO are optional sources of occupation identifiers and titles. Numeric training-hour
facts are invented using the seed and are clearly marked synthetic. They are not official
vocational facts, recommendations or measurements. No raw dataset is shipped. The tiny test
fixtures use invented demonstration occupations and include `ATTRIBUTION.json`.

Download only with the explicit `shape claims download --source SOURCE --url URL --sha256 HASH
-o PATH` command. Supply an official HTTPS download URL and independently obtained SHA-256 for
your selected release. The command refuses other hosts, redirects outside the source host set,
existing output, oversized responses and checksum mismatches. No download occurs at import,
preparation, rendering or test time. The downloader supports responses up to 256 MiB.

Extract the desired table locally, then use `shape claims prepare-ontology INPUT --source SOURCE
--source-version VERSION --seed SEED -o PREPARED`. O*NET input is tab-delimited Occupation Data.txt
with O*NET-SOC Code and Title columns. ESCO input is an occupations CSV with conceptUri and
preferredLabel columns. Preparation writes a normal claim input, sorted by occupation id, with
synthetic numeric values, source version, file checksum, changes notice and attribution. Generate
claims from PREPARED using the usual generate command. Attribution and source metadata are carried
into every generated JSONL item. Keep the prepared input with the fixture for reproducibility.

O*NET attribution credits the selected database version and USDOL/ETA, links
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), retains the O*NET trademark notice,
and states that Shape added synthetic values and that USDOL/ETA has not approved, endorsed or
tested the modifications. See [O*NET's database license](https://www.onetcenter.org/license_db.html).
ESCO attribution credits the European Union, version and [ESCO](https://esco.ec.europa.eu/),
links the [Commission reuse notice](https://commission.europa.eu/legal-notice_en), and identifies
synthetic additions. Check the selected release for any specific third-party notices.

Discovery operation: `ontology_claims`. These datasets supply context for synthetic stress tests;
they do not turn construction labels into human-labelled gold or justify public accuracy claims.
