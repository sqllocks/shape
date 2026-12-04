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
Supported controls and unsupported evidence cases belong to later rendering steps.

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
