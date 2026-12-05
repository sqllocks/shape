# Synthetic claim fixtures

Status: experimental. Target: 0.9.6.

`sqllocks-shape-claims` constructs labelled attacks for claim-verification and fact-checking
systems using synthetic fact tables. It supplies seven fact corruptions through the optional
`claim_corruptor` chaos hook. The plugin is versioned in lockstep with Shape.

Synthetic data tunes and stress-tests a verification engine. It is not human-labelled gold
and must never be presented as backing a public accuracy claim.

See the [claim fixture guide](../../docs/plugins/claims.md) and
[development setup](../../CONTRIBUTING.md). Run tools through `uv run --locked`.
