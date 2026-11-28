# Drift: `shape diff`, `ShapeMonitor` and planted drift

Status: available.

## Run the local examples

The examples below use disposable local files from this checkout. The [example test environment](contributing/EXAMPLES.md) sets `SHAPE_DOCS_REPO`, installs core and plugins from source, and prepares local services. Run each page in its own empty directory, in the order shown. Complete output appears beneath each command. Elapsed times, temporary paths, job IDs and generated signing keys vary; the harness validates those runtime fields and compares the remaining output exactly.

<!-- example: 999 -->

```bash {.runnable-reference}
python "$SHAPE_DOCS_REPO/scripts/docs_example_setup.py" DRIFT
```

??? info "Output (exit 0)"

    ```text {.expected}
    Prepared local fixtures for DRIFT
    ```


One engine answers "did the data change?": `shape.drift.engine`. `shape.diff` (two profiles),
`shape.drift.compare` (Shape models and captures), `ShapeMonitor` (rows arriving in a stream),
`ShapeTimeline.changes` and the stream profiler's windows all use its rules and thresholds, so the
same change is the same answer everywhere.

```python
import shape

d = shape.diff(shape.load("baseline.shape"), shape.profile("today.parquet"))
d.drifted            # bool
d.changes            # [{column, kind, baseline, current, severity, score, class, class_reason}, ...]
d.semver             # {"bump": "major", "breaking": 1, "additive": 0, "cosmetic": 3}
d.not_evaluable      # [{column, kind, captured_safe, reason}, ...]
```

[Run this example](#local-example-1).


A change is reported only when it passes its threshold, so a stable column produces no record.
`severity` is fixed per kind. `score` is the size of the change from 0 to 1: a structural change
(column added, dtype changed) scores 1, the others their natural distance (see the table).

## Share-safe JSON exports cannot be diffed

`shape diff` refuses either input when it is a `shape-safe-profile` JSON export, including
exports from `shape profile safe`. It names the safe input, says to diff the `.shape` captures
instead, and exits 2 (unusable input), with or without `--fail-on-drift`. `shape.diff` raises
`ValueError` identifying the baseline or current safe input with the same guidance. This is
the share-safe baseline refusal described in `docs/PROJECT.md`.

## Comparisons withheld by safe captures

`shape profile` writes the safe capture by default (`docs/PRIVACY_MODEL.md`): a sensitive column
has no raw minimum or maximum, no distribution fit that names the minimum, no placeholder values,
and categories below `k` rows are folded into `__OTHER__`. `shape diff` compares what both sides
hold. A comparison that needs something one side left out is not a change and not a pass: it is
listed in `not_evaluable` (also in the `--json` output and the `shape diff` result), with the
column, the `kind` that could not be judged (`range_change`, `distribution_change`,
`category_shift`, `true_rate_change`, `placeholder_surge`), the side or sides that were captured
safe (`captured_safe`: `baseline`, `current`) and a reason. It never sets `drifted` and never
fails `--fail-on-drift`. Two safe captures fold alike, so their categories are compared as they are;
a safe capture against a full one is compared on the statistics both keep (null rate, cardinality,
mean, spread, quantiles, pattern, length). To judge the rest, re-profile with `--capture full`.

## JSON schema

Use `shape-diff-result-v1.schema.json` from the wheel's `shape/schemas/` directory to validate
`shape diff --json FILE` output or the `result` field of a successful bridge `diff` response.
A CLI profile comparison writes an object with `drifted`, `changes` and `semver`. A CLI capture
comparison writes an array of changes. With `--json -`, the CLI adds the machine result
envelope. Validate a profile result at the top level and a capture result in the `payload` array.
A bridge result includes `change_count` and can return `changes` as a reference to a JSON file.

The same directory contains `shape-data-dictionary-v1.schema.json` for the
[JSON data dictionary](DICTIONARY.md).

## What is compared

| Kind | Reported when (default) | Severity | Score |
|---|---|---|---|
| `table_added`, `table_removed` | any | high | 1 |
| `column_added`, `column_removed` | any | high | 1 |
| `column_renamed` | a pair supplied in the rename map | low | 0 |
| `dtype_change` | any | high | 1 |
| `row_count_change` | the table's row count over baseline's > `row_count_ratio_max` = 2.0 or < `row_count_ratio_min` = 0.5 (not for a stream window) | medium | 1 - min(r, 1/r); 1 from an empty table |
| `null_rate_change` | null rate moved by more than `null_rate` = 0.05 (absolute) | medium | the change |
| `cardinality_change` | distinct values over baseline's > `cardinality_ratio_max` = 1.5 or < `cardinality_ratio_min` = 0.67 | medium | 1 - min(r, 1/r) |
| `mean_shift` | mean moved by more than `mean_shift_std` = 0.5 baseline standard deviations | medium | z / (1 + z) |
| `distribution_change` | the fitted family's name differs, and the two samples differ by more than two samples of their sizes do by chance (KS critical value, alpha = 0.001) | low | 0.2 |
| `new_categorical_values` | a category the baseline did not have | low | share of rows with it |
| `category_shift` | total variation distance of the category proportions > `category_tvd` = 0.10 | medium | the distance |
| `true_rate_change` | share of true values (booleans, 0/1 columns) moved by more than `true_rate` = 0.10 | medium | the change |
| `pattern_change` | the detected pattern differs (`email`, `ssn`, `uuid`, ...; none counts) | medium | 1 |
| `spread_change` | standard deviation ratio > `std_ratio_max` = 1.5 or < `std_ratio_min` = 0.67 | medium | 1 - min(r, 1/r) |
| `distribution_shift` | KS distance, read from the quantiles, > `ks_distance` = 0.10 | medium | the distance |
| `range_change` | the min or max moved past the baseline's by more than `range_margin_std` = 2 times the baseline's spread, and the 1% / 99% quantile moved with it | low | e / (1 + e) |
| `length_change` | mean string length moved by more than `length_ratio` = 25% | low | the relative change |
| `outlier_rate_change` | outlier rate moved by more than `outlier_rate` = 0.02 | low | the change |
| `uniqueness_change` | distinct values per row moved by more than `uniqueness_rate` = 0.05 (unique-like columns) | medium | the change |
| `dependency_broken` | an approximate functional dependency of the baseline (`zip -> city`) lost more than `dependency_confidence` = 0.02 of its confidence (never below the sampling noise); a baseline determinant that was unique counts as confidence 1 (`docs/JOINT.md`) | high | the drop |
| `placeholder_surge` | the share of rows holding a placeholder value (`00000`, `-1`, `N/A`, ...) rose by more than `placeholder_share` = 0.01 | medium | the rise |
| `implausible_rate_change` | the share of implausible rows rose by more than `implausible_rate` = 0.02 | medium | the rise |
| `association_shift` | an association measure (Cramer's V, Theil's U, correlation ratio, Pearson, Spearman) moved by more than `association_shift` = 0.2 | low | the change |
| `reference_match_change` | the share of rows whose columns are a real combination of a reference fell by more than `reference_match_rate` = 0.02 | high | the drop |
| `zero_inflation_change` | a numeric column's share of zeros moved by more than `zero_share` = 0.05 (absolute, and never below four standard errors of the two shares), or its `zero_inflation` went from not inflated to inflated while the share moved by more than four standard errors (`docs/PROFILING_NOTES.md`) | medium | the larger of the move and the share above the expected one |
| `heaping_change` | the current column is heaped (`heaping.heaped`) and the baseline was not, or both are and the ratio rose to `heaping_ratio` = 2.0 times the baseline's; in both cases the ratio rose by more than four standard errors | low | `1 - 1/ratio` when it appeared, else `1 - baseline ratio / current ratio` |
| `benford_change` | Benford conformity (`close`, `acceptable`, `marginal`, `nonconformity`) got worse by `benford_class_steps` = 2 classes or more, and the MAD rose by more than three standard errors of the difference; both sides must be applicable | medium | steps / 3 |
| `tail_change` | the Hill tail index alpha fell by more than `tail_alpha_drop` = 0.3 of the baseline's, to below `tail_alpha_max` = 3, and by more than three standard errors of the difference | low | `1 - current / baseline` |
| `multivariate_outlier_rate_change` | the share of multivariate outliers (`joint.multivariate_outliers`, `docs/JOINT.md`) rose by more than `multivariate_outlier_rate` = 0.02, and by more than six binomial standard errors of the two rates; both profiles must analyse the same columns | low | the rise |
| `structure_change` | the effective dimension of the numeric columns (`joint.pca`) changed by two or more, or the largest principal angle between the two profiles' leading subspaces (of the baseline's effective dimension, over the shared columns) exceeded `structure_angle` = 30 degrees and the sampling noise of that subspace | low | `steps / columns`, or the angle / 90 |
| `cohort_shift` | the baseline's cohorts (`joint.cohorts`), each matched to the nearest current cohort by its summary, moved their shares by a total variation distance above `cohort_tvd` = 0.10, and above three standard errors summed over the cohorts; both profiles must have found cohorts | low | the distance |
| `mixture_change` | the Gaussian mixture of a numeric column changed: `k` differs, `multimodal` flipped, or, for equal `k`, a component's weight (components paired in order of mean) moved by more than `mixture_weight` = 0.1; and the KS distance between the two fitted mixtures' CDFs beats the critical value of the sample sizes (alpha = 0.001, at most 4,000 values per side) | low | `abs(k change) / 3` for a `k` change, else the largest weight move (at least 0.5 for a `multimodal` flip) |
| `seasonality_change` | both sides are applicable, against the same time column, and the `seasonal` flag flipped with the strength moved by 0.1 or more, or both are seasonal and the period changed, or the strength moved by more than `seasonality_strength` = 0.2 | medium | the strength move (at least 0.5 for a flip or a period change) |
| `hour_of_day_change`, `day_of_week_change` | total variation distance of the mix > `temporal_tvd` = 0.20 (day of week: both columns span 14 days or more) | low | the distance |

The first five thresholds (`null_rate`, `cardinality_ratio_max`, `cardinality_ratio_min`,
`mean_shift_std`, `min_severity`) and the first seven kinds are the contract of `docs/plans`
section 12.3 and keep their values.

### Rules that keep a stable feed quiet

- **Sampling noise.** `category_tvd`, `true_rate`, `ks_distance`, `outlier_rate` and `temporal_tvd`
  never go below the noise two samples of that size show by themselves (about twice the expected
  distance, or four standard errors; the KS distance uses the critical value at alpha = 0.001). Two
  samples of one distribution do not drift, however tight the setting.
- **Univariate depth.** `zero_inflation_change`, `heaping_change`, `benford_change` and
  `tail_change` read the column fields `zero_share`, `zero_inflation`, `heaping`, `benford` and
  `tail_index` of a profile made with `shape profile --univariate` (`docs/PROFILING_NOTES.md`). A
  profile made without it or before those fields existed, a stream window, and a key or a 0/1
  column have none, and report none of the four kinds.
  Each is held to sampling noise, like the other rates: a flag can flip between two samples of one
  distribution that sits on its edge (a log-normal with sigma 0.8 has a Benford MAD of 0.0123, in
  the middle of the marginal band, and samples of 1,500 values land from `acceptable` to
  `nonconformity`), so the move behind the flag must be real. `zero_share` and the heaping ratio
  must move by more than four standard errors, the Benford MAD (standard error at most
  `sqrt(sum p(1-p) / n) / 9`) and the tail index (`alpha / sqrt(k)` each) by more than three
  standard errors of the difference. A Hill estimate on a few hundred values is noisy, so a 30%
  fall on its own would flag two samples of one distribution. A fall in heaping, an improvement in Benford conformity and a lighter tail are not
  changes.
- **Multivariate depth.** `multivariate_outlier_rate_change`, `structure_change` and `cohort_shift`
  read the table's `joint.multivariate_outliers`, `joint.pca` and `joint.cohorts` (`docs/JOINT.md`);
  a profile written before them, a profile profiled with `--no-joint`, a table too small for the
  entry and a stream window have none, and report none of the three. The thresholds are table-level
  (settable globally or by policy, not per column), and each is held to sampling noise: the outlier
  rate by six binomial standard errors (the robust fit moves with the sample, so a skewed table's
  rate varies up to 1.6 times its binomial spread), the subspace angle by three times the
  asymptotic sampling angle of the baseline's spectrum (a flat spectrum at the cut makes the
  subspace arbitrary, so it is never compared), the cohort shares by three standard errors summed
  over the cohorts. `dependency_broken` also covers the two-column determinants
  (`(a, b) -> c`) of `joint.dependencies`: a pair that leaves the list because one column alone now
  explains the dependent, because the pair became a key, or because the budget ran out is not a
  break.
- **Mixtures and seasonality.** `mixture_change` and `seasonality_change` read the column fields
  `mixture` and `seasonality`. The `k` of a mixture of skewed data is unstable between two samples
  (a log-normal is fitted with three or four components), so a change in `k`, in `multimodal` or in
  a weight only counts when the two fitted mixtures also differ as distributions by more than
  sampling noise. The period of a series that is not seasonal is whichever candidate fits the noise
  best, so a period change counts only when both sides are seasonal. A side that is not applicable
  (fewer than three periods, no time column, a constant or sparse series) has nothing to compare,
  and a profile written before these fields existed reports neither kind.
- **Small samples.** With fewer than `min_rows` = 30 non-null values a column gets no distribution
  comparison (category mix, spread, KS, range, outliers, true rate, hour of day).
- **Keys.** A primary key, or a dense unique integer column (a counter), has no `mean_shift`,
  `spread_change`, `distribution_shift`, `range_change`, `outlier_rate_change` or
  `distribution_change`: its values say how many rows were loaded, not how the data behaves.
- **Unique columns.** A column with as many distinct values as rows (95% or more) is compared by
  distinct values per row, not by count, so a Sunday file with 2,645 ids and a Tuesday file with
  3,997 are the same. When one side is unique-like and the other is not, a fall in uniqueness is
  reported unless the current sample is more than twice as large, and a rise unless it is less than
  half the size (a small sample is naturally more unique). When the two samples differ by more than
  1.5 times and either has more than half its rows distinct, the distinct count mostly tracks the
  sample size and `cardinality_change` is skipped.
- **Dates.** Date strings are temporal values, not categories: a column that holds one date per
  file does not report `new_categorical_values` every day.
- **Flags.** A boolean or 0/1 column is compared by its true rate (`true_rate_change`) instead of
  its mean, spread or category mix.
- **Windows.** A stream profiler's window and a stored `.shape` baseline are different profilers; a
  numeric column typed `integer` by one and `float` by the other is not a `dtype_change`, and the
  window's event-time column (`_shape_event_time`) is not a column the baseline lacks.
- The extremes of a heavy-tailed column vary a lot between two samples of one distribution, so such
  a column can show a `range_change` now and then. It is low severity: raise `range_margin_std`, or
  ignore the column.
- **Floating-point rounding.** A column holding one constant float value has a mean and a standard
  deviation that differ in their last digits between two row counts. Means and spreads that differ
  by less than 1e-9 of the column's magnitude are equal, so such a column shows no `mean_shift` or
  `spread_change`; a real move of the constant, or a spread that appears, still does.
- **Row counts.** `row_count_change` compares the exact row counts of a table, so there is no
  sampling noise to allow for; the defaults (more than double, fewer than half) let a 1.5 times
  larger extract of the same data pass. A stream window is not compared by size (its size is its
  width), and `ShapeMonitor` drops the kind (its buffer is a window of the stream). Set
  `row_count_ratio_max` to a large number to turn the kind off. Two profiles of samples (`shape
  profile --sample`) are compared on the rows their sources had (`population_rows` in the
  profile's `sampling` record) when both state it, not on the sizes of their samples.
- **Profiles read differently.** When two profiles were sampled by different methods, or one was
  sampled and the other not, `shape diff` adds a note to its result (`notes` in `--json`, present
  only then; `--fail-on-drift` ignores it). Some differences between a sample and the whole table
  are sampling error, not change. A profile written before the sampling record existed draws no
  note.
- **The fitted family's name** (`distribution_change`, low) flips between samples of one
  distribution (a normal column fit as log-normal). The name is reported only when the data also
  moved: the KS distance between the samples, read from the quantiles, must exceed the critical
  value for their sizes (alpha = 0.001, no 0.10 floor, so the bigger the samples, the smaller the
  move that counts). Without quantiles to compare, only samples of `min_rows` or more name a
  family. The size of a real distribution change is `distribution_shift`.

## Comparing renamed columns

When an upstream tool renames a column, pass `--rename orders.status=order_status` to
`shape diff BASE.shape CURRENT.shape` to compare the baseline `status` with the current
`order_status`. Repeat the flag for more pairs, including swaps such as
`--rename orders.a=b --rename orders.b=a`. Use the baseline table name for single-table inputs.
Each current column can be the target of one pair. An unknown table or column is a usage
error (exit 2).

In Python, pass `renames={"orders": {"status": "order_status"}}` to `shape.diff` or
`shape.drift.compare`. The bridge `diff` command accepts the same object from API 1.7.
Mapped column changes use the current column name and carry `renamed_from` with the baseline name.
The rename itself is one low-severity, additive `column_renamed` change. Changes to the column's
type or statistics keep their usual severity and class. Column filters, thresholds, and planned
changes use the current column name. With no map, removed and added columns are reported separately.

## Change classes

`severity` says how large a change is. The **class** says what it does to the people who read the
data: **breaking** (readers that worked yesterday can fail today), **additive** (something new,
nobody who read the old data is affected) or **cosmetic** (the schema and the constraints are
unchanged, values moved). Every change carries `class` and a one-line `class_reason`, and the
result summarises them as a version bump (`d.semver`, and `d.to_dict(semver=True)`; plain
`d.to_dict()` keeps its shipped `drifted` and `changes`):

| Class | Kinds |
|---|---|
| breaking | `table_removed`, `column_removed`, `dtype_change`, `pattern_change`, `dependency_broken`, `reference_match_change`; `null_rate_change` when the baseline null rate is 0 and the current one is above 0; `uniqueness_change` when the baseline column was a primary key or had as many distinct values as non-null rows and the current one does not |
| additive | `table_added`, `column_added`, `column_renamed`, `new_categorical_values` |
| cosmetic | every other kind: `row_count_change`, `cardinality_change`, `mean_shift`, `spread_change`, `distribution_shift`, `distribution_change`, `category_shift`, `true_rate_change`, `range_change`, `length_change`, `outlier_rate_change`, `hour_of_day_change`, `day_of_week_change`, `placeholder_surge`, `implausible_rate_change`, `association_shift`, `zero_inflation_change`, `heaping_change`, `benford_change`, `tail_change`, `multivariate_outlier_rate_change`, `structure_change`, `cohort_shift`, `mixture_change`, `seasonality_change`; `null_rate_change` and `uniqueness_change` otherwise |

The table lives in `shape.drift.semver` (`DEFAULT_CLASSES`) and a test fails when a kind of the
table above has no default class, so a new kind cannot ship without one.
`shape.drift.semver.classify(change, classes=None)` returns the `Classification` (`class_` and
`reason`) of one change record.

**Widening.** A `dtype_change` whose current Arrow type can hold every value of the baseline type
carries `detail.widening: true`: a signed integer to a wider signed one, an unsigned integer to a
wider integer, `float32` to `float64`, an integer of 32 bits or fewer to `float64`, `string` to
`large_string`, `binary` to `large_binary`, a decimal with more precision and the same scale.
Widening is still **breaking** by default (readers see another type), so nothing that fails a gate
today passes; set the pseudo-kind `dtype_widening` to `additive` to class widening that way.
`int64` to `int32`, a different scale and every other type change are never widening. A profile
records a type family (`integer`, `float`, `string`), not a width, so the flag appears where the
Arrow types are known: the schema drift gate of `shape verify` (`int32` to `int64`) and any change
record that names Arrow types.

**Overrides.** The drift policy (`policy=` or `--policy POLICY.json`, a contract's `"drift"`
object, a source's `classes` in `shape.yml`) takes two more keys:

```json
{
  "classes": {"column_added": "cosmetic", "dtype_widening": "additive"},
  "column_classes": {"amount_*": {"mean_shift": "breaking"}, "orders.status": {"new_categorical_values": "breaking"}}
}
```

`classes` is `{kind: class}`; `column_classes` is `{pattern: {kind: class}}` with patterns as for
`column_thresholds`, the most specific winning (`*`, a glob, the column name, `table.column`). A
policy class replaces the default, in both branches of `null_rate_change` and `uniqueness_change`.
A planned-change entry (`docs/PLANNED_CHANGES.md`) may carry a `class`, which wins over the policy
for the changes it matches. An unknown kind or an unknown class (a severity such as `high` is not
one) raises `ValueError`, and exits 2 on the command line.

**The bump.** `semver` counts the *unplanned* changes: `major` when any is breaking, else `minor`
when any is additive, else `patch` when any is cosmetic, else `none`. Planned changes
(`docs/PLANNED_CHANGES.md`) are counted apart, under `semver.planned`, and never change the bump;
a `severity` entry that still counts is counted at its class. `--version-from X.Y.Z` (or
`semver.next_version(version, bump)`) adds `semver.next_version`: `2.0.0`, `1.5.0`, `1.4.3` and
`1.4.2` for the four bumps of `1.4.2`.

[Run this example](#local-example-3).


**Failing on a class.** `shape diff --fail-on breaking|additive|cosmetic` (and
`shape.diff(..., fail_on=...)`, which sets `DiffResult.failed`) fails when an unplanned change of
that class or a stricter one (breaking, then additive, then cosmetic) is reported. `--fail-on-drift`
and `min_severity` keep their meaning, and both flags may be given: the run fails when either
fails. Planned changes with action `expect` never count. A removed column gives `bump: major` and
exit 1 with `--fail-on breaking`; an added column alone gives `minor`, exit 0 with
`--fail-on breaking` and exit 1 with `--fail-on additive`; a mean shift alone gives `patch`.
The schema drift gate of `shape verify` uses the same classes and takes its `fail_on` from the
verify configuration or from `shape.yml` (`docs/PROJECT.md`, `docs/VERIFY.md`); its default,
`breaking`, gives the results it always gave.

## Planned changes

A change you expect (a release adds a column, a migration changes a type) is listed in a
planned-change file with a window and a reason; inside the window `shape diff --fail-on-drift` and
the gates report it as planned instead of failing. See `docs/PLANNED_CHANGES.md`.

## The sweep: planted drift as a regression test

`tests/diff/test_drift_sweep.py` generates pairs of datasets with Shape's own generators, records
every planted change in an answer key (column, kind, size), runs `shape diff` at the default
thresholds and asserts two things:

- **Zero false negatives.** Every planted change is reported as one of the kinds that find it.
  The planted changes are the `DriftPlan` events (null rate, category weights, a new category, a
  scale of a log-normal, normal and uniform column, a boolean rate, a column added, dropped and
  retyped), the generation engine's row counts (2.5 times and 0.4 times the baseline) and the
  chaos generator's corruptions (case and whitespace, null creep, type change, negative amounts,
  duplicates, PII fill).
- **A bounded false-positive rate.** On pairs of one distribution (a fresh sample of the same
  size, and a fresh sample 1.5 times as large) at most **5%** of the pairs report any change, and
  at most **0.5%** of the (pair, column) comparisons do. `distribution_change` and
  `row_count_change` never fire on them.

`SHAPE_DRIFT_SWEEP=fast` (default; CI runs it in both kernel modes) uses 2,000 rows, 5 trials of
each planted case and 50 same-distribution pairs. `SHAPE_DRIFT_SWEEP=full` (the nightly job) uses
20,000 rows, 40 trials and 400 pairs. `python tests/diff/test_drift_sweep.py` prints the report.
Measured on the full size: 0 of 760 planted changes missed; 2 of 400 same-distribution pairs
reported a change (both a `range_change` of the heavy-tailed log-normal column, which the notes
above describe), against 203 of 400 (a `distribution_change` of a normal or uniform column) before
`distribution_change` respected sample size.

## Tuning

Thresholds, per-column thresholds, an ignore list and an `only` list work the same in Python and on
the command line.

```python
shape.diff(
    base, today,
    thresholds={"null_rate": 0.02},                       # every column
    column_thresholds={"order_total": {"mean_shift_std": 0.25}, "amount_*": {...}, "*": {...}},
    ignore_columns=["order_id", "customer.updated_at", "tmp_*"],
    only_columns=["order_total", "status"],               # leave out everything else
    policy="drift_policy.json",                           # or a dict: all four in one file
)
```

- A pattern is a column name, `table.column` or a glob (`*`, `?`). For a dataset the changes are
  named `table.column`; a bare name matches that column in every table. `table.column` also
  matches in a single-table profile, whose table is the profile's name.
- A table-level change (`row_count_change`, `table_added`, `table_removed`) matches `*`, the
  table's name and `table.*`; a column name does not match it. In a dataset the record names its
  table in a `table` field.
- Per-column thresholds apply least specific first: `*`, a glob, the column name, `table.column`.
  `min_severity` can be set per column as well.
- The joint-analysis kinds (placeholders, dependencies, associations, reference pairs, implausible
  rows) follow the thresholds and `min_severity` of the columns they name (the strictest, when
  they name several). A change on several columns is dropped when any of them is ignored, and kept
  when any is in the `only` list; implausible rows are matched through the columns that hold
  placeholders or break a dependency.
- An unknown threshold, a value that is not a number of 0 or more (NaN included; `min_severity`
  is `low`, `medium` or `high`), an unknown policy key, or a policy whose `thresholds` or
  `columns` is not an object raises `ValueError`. An infinite threshold turns its comparison off.
- A policy file is `{"thresholds": {...}, "columns": {...}, "ignore": [...], "only": [...],
  "classes": {...}, "column_classes": {...}}` (the last two: "Change classes"). A
  contract may carry the same object as `"drift"`, so a team keeps one policy file:
  `shape diff a.shape b.shape --policy contract.json`. `shape check` ignores the `drift` key.

<!-- example: 5 -->

Syntax reference. Replace the named arguments with your inputs.

```
shape diff BASE.shape CURRENT.shape
    [--null-rate X] [--cardinality-ratio-max X] [--cardinality-ratio-min X]
    [--mean-shift-std X] [--min-severity low|medium|high]
    [--threshold KEY=VALUE]...           any threshold by name, e.g. category_tvd=0.2
    [--column-threshold COLUMN:KEY=VALUE]...
    [--ignore COL1,COL2] [--only COL1,COL2] [--policy POLICY.json]
    [--json RESULT.json] [--fail-on-drift] [--fail-on breaking|additive|cosmetic]
    [--version-from X.Y.Z]
```


On a terminal, a change's `baseline` and `current` lists (or mappings) of more than 20 entries
show their first 20, and `values_omitted` says how many were left out on each side; piped or
redirected standard output is complete. `--json RESULT.json` writes the complete result to the
file instead of standard output; `--json -` prints the complete `shape-result` document.

`shape explain DIFF.json` turns the `--json` result into a plain-English narrative (see
`docs/EXPLAIN.md`).

Contract rules for flags: `"min_true_rate"` and `"max_true_rate"` on a column (a number from 0 to
1; a column that is not a boolean or 0/1 is a violation).

## Windows and streams

`shape.diff` takes a stream window (`WindowProfile`), its `.profile` document, or a profile-engine
document wherever it takes a `Profile`:

```python
closed = profiler.process(batch)
shape.diff(shape.load("baseline.shape"), closed[0]).drifted
```

`ShapeMonitor(reference, every=500)` compares the buffered rows with `reference` (a profile, a Shape
model or a capture) every `every` rows with the same engine and takes `shape.diff`'s `thresholds`,
`ignore_columns`, `column_thresholds`, `only_columns` and `policy`. A `MonitorEvent` has
`rows_seen`, `max_drift` (the largest score; 0 when nothing passed its threshold) and `drifts`:
objects with `column`, `kind`, `severity`, `score`, `path`, `before` and `after`; `event.changes`
gives them as `shape.diff` records. `shape.drift.compare(before, after)` and
`ShapeTimeline.changes()` return the same objects; `shape.drift.gate` checks their scores.
A `path` is `columns.<column>.<field>` for a column change, `rows` for the row count and
`joint.<dependency or association>[.<measure>]` for a joint change (`joint.zip -> city`,
`joint.state ~ city.cramers_v`); for a dataset it starts with `tables.<table>.`, and a table
added or removed is `tables.<table>`. `gate(..., overrides={path: limit})` uses these paths.

## Planting drift: `shape generate-drift`

`DriftPlan` (`shape.generation.drift_plan`) applies a list of events to a generation schema one day
at a time. Each day is generated by the ordinary engine from a copy of the schema with that day's
events applied, so every strategy, rule and relationship still holds, and the per-day schemas are a
diffable history. `shape time-travel` evolves rows (growth, churn); this changes what the data looks
like, and it writes the answer key.

| Event | Spec |
|---|---|
| `null_rate` | `{"to": 0.4}` |
| `category_weights` | `{"weights": {"completed": 40, "shipped": 40, "cancelled": 20}}` (a new key appears) |
| `new_category` | `{"value": "lost", "share": 0.02}` |
| `distribution` | `{"params": {"mean": {"add": 0.3365}, "sigma": {"factor": 1.5}, "probability": 0.95}}` or `{"scale": 1.4}` |
| `add_column` | `{"definition": {"type": "string", "generator": {...}}}` |
| `drop_column` | none |
| `type_change` | `{"to": {"type": "string", "generator": {...}}}` |
| `rename_column` | `{"to": "order_status"}` |

Every event names `table` and `column` (or one `column` of the form `"table.column"`), and `start` (an ISO date or a day number, day 0 being the
plan's start). `end` (exclusive) makes a window: the schema reverts. `ramp_days: N` builds the
change up in a straight line over N days, then holds (`add_column`, `drop_column`, `type_change` and
`rename_column` are on or off). A parameter is a bare number (set), `{"set": v}`, `{"add": v}` or `{"factor": v}`.
`scale` multiplies the values: `log_normal` adds `ln(factor)` to `mean` (x1.4 is `mean += ln 1.4`),
`normal` scales `mean` and `std_dev`, `uniform` its `min` and `max`, `pareto` its `min`. A boolean
or 0/1 column is a `bernoulli` distribution, so its rate can drift too. A `new_category` is not in
the schema before its day.

```json
{"start": "2026-03-01", "days": 14, "events": [
  {"kind": "null_rate", "table": "orders", "column": "note", "start": "2026-03-04",
   "ramp_days": 4, "to": 0.4},
  {"kind": "new_category", "table": "orders", "column": "status", "start": "2026-03-06",
   "value": "lost", "share": 0.08},
  {"kind": "distribution", "table": "orders", "column": "total", "start": "2026-03-08", "scale": 1.4},
  {"kind": "type_change", "table": "orders", "column": "vip", "start": "2026-03-11",
   "end": "2026-03-13", "to": {"type": "string",
   "generator": {"strategy": "weighted_enum", "values": {"yes": 1, "no": 1}}}}
]}
```

`rename_column` gives the column its new name from the start day, in its place among the columns:
`{"kind": "rename_column", "column": "orders.status", "to": "order_status", "start": 5}`. The
primary key, relationships, foreign keys that point at the column and correlations follow the
rename. A column that a rule or another column's generator names cannot be renamed (the rename
would break it): the plan raises an error that says which. An unknown column, and a rename onto a
name the table already has, raise `ShapeError` naming both the column and the new name, on every
day (not only from the start day). Events on a renamed column must use the name it has on their
days. With `end` the rename is a window and the old name returns.

[Run this example](#local-example-8).


writes `feed/<date>/<table>.parquet`, `feed/_specs/<date>.json` (that day's schema) and
`feed/ground_truth.json`. A plan may declare `"format": "shape-drift-plan"` and `"version": 1`;
a plan of a newer version is refused with a message that asks for a newer Shape. The seed of day N is the schema's seed (or `--seed`) plus N: a rerun gives
the same files and each day is a fresh sample.

```python
from shape.generation.drift_plan import DriftPlan

plan = DriftPlan.load("plan.json")
plan.schema_at(schema, "2026-03-08")             # the schema of one day
result = plan.generate_day(schema, 7, row_counts={"orders": 4000})
plan.ground_truth()                              # the answer key
plan.expected_changes(0, 10)                     # what shape.diff should report between two days
```

The answer key (`ground_truth.json`, `"format": "shape-drift-ground-truth"`, version 1) lists every event (`id`, `kind`, `table`,
`column`, `start`, `end`, `ramp_days`, `full_effect_from` (null when the window ends before the
ramp does), `peak_weight` (the most the event takes effect, 0 to 1), `shape`: `step`, `ramp`, `window` or
`ramp_window`, `spec`, and `detected_as`: the `shape.diff` kinds that find it) and, for every day,
which events had taken effect and how far (0 to 1). `expected_changes(a, b)` turns it into the
changes to expect between two days, so a test can plant drift, profile two days and check the diff:
small steps of a ramp stay under the thresholds, so compare days far enough apart.

A history of profiles becomes drift tables and a Power BI semantic model with
`shape publish-report` ([DRIFT_REPORT.md](DRIFT_REPORT.md)).

A rename is one record in the answer key's `expected_changes`: `kinds` is `["column_removed"]` for
the old name, and `rename` holds the new name and the kind that finds it:

```python
plan.expected_changes(0, 10)
# [{"event": "e1", "column": "status", "kinds": ["column_removed"], "size": 1.0,
#   "rename": {"from": "status", "to": "order_status", "added_kinds": ["column_added"]}}]
```

The answer key describes the default comparison, which reports `column_removed` on the old name and
`column_added` on the new one. Supply a [rename map](#comparing-renamed-columns) to compare the pair
and report `column_renamed`. The starter scenarios (`docs/SCENARIO_LIBRARY.md`) plant add, rename,
drop and retype on a schedule and check the default diff against a written answer key.


## Complete local run

Run these commands in order after preparing the fixtures above.

<a id="local-example-1"></a>

### Example 2

<!-- example: 1 -->

```bash {.runnable-reference}
shape diff baseline.shape today.shape --fail-on-drift --ignore order_id --null-rate 0.02
```

??? info "Output (exit 0)"

    ```text {.expected}
    shape: note: today.shape is not signed: its origin is not verified (check it with --verify PUBKEY)
    shape: note: baseline.shape is not signed: its origin is not verified (check it with --verify PUBKEY)
    bump: none (0 breaking, 0 additive, 0 cosmetic)
    {"changes": [], "drifted": false, "semver": {"additive": 0, "breaking": 0, "bump": "none", "cosmetic": 0}}
    ```

<a id="local-example-3"></a>

### Example 4

<!-- example: 3 -->

```bash {.runnable-reference}
shape diff base.shape today.shape --fail-on breaking --version-from 1.4.2
```

??? info "Output (exit 0)"

    ```text {.expected}
    shape: note: today.shape is not signed: its origin is not verified (check it with --verify PUBKEY)
    shape: note: base.shape is not signed: its origin is not verified (check it with --verify PUBKEY)
    version: 1.4.2
    bump: none (0 breaking, 0 additive, 0 cosmetic)
    {"changes": [], "drifted": false, "fail_on": "breaking", "failed": false, "semver": {"additive": 0, "breaking": 0, "bump": "none", "cosmetic": 0, "next_version": "1.4.2"}}
    ```

<a id="local-example-8"></a>

### Example 9

<!-- example: 8 -->

```bash {.runnable-reference}
shape generate-drift orders.gen.json plan.json -o feed/ --rows orders=4000 --format parquet
```

??? info "Output (exit 0)"

    ```text {.expected}
    Planted 1 events over 3 days from 2026-03-01
      e1: distribution on orders.amount from 2026-03-02

    Written 7 files to feed// (answer key: ground_truth.json)
    ```
