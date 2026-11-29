# Shape 0.9.5 release runbook (Owner)

The Owner approved a single release on 2026-11-29. Shape 0.9.4 was prepared in
`7ec93bdc` and was skipped before tagging or publishing. Its `deltalake>=0.17`
requirement resolves to deltalake 1.7.0 on a fresh install. Compatibility with
that version landed on main in [#76](https://github.com/sqllocks/shape/pull/76).
Shape 0.9.5 ships the changes recorded under both 0.9.5 and 0.9.4 in
[CHANGELOG.md](../../CHANGELOG.md).

## 1. Merge the preparation PR

Verify that the required checks are green on the PR head and merge through
GitHub. Record the merge SHA and check links in the PR. Check out that SHA and
run `python scripts/check_versions.py --release --expect 0.9.5 --list` and
`python scripts/check_docs_owners.py --release`. Confirm that Unreleased is
empty and review the known limitations and open issues. Verify CI and Nightly
on that SHA and confirm the trusted publishers and environments for the core
and all 12 plugins using [release checklist §1](../RELEASE_CHECKLIST.md#1-before-the-release-owner-once).

## 2. Run Release build on the merge commit

Verify that `main` points to the recorded merge SHA. In Actions, select
**Release build**, choose **Run workflow** on `main` and tick **release**.
Verify the run SHA and version, wait for all jobs to pass and retain both
`release-dist` and `release-sbom`. This rehearsal publishes nothing.
Record the run link and the Owner's approval for TestPyPI in the PR.

## 3. Publish to TestPyPI and verify

With `main` still at the verified SHA, manually run **Publish** on `main`
with `repository` set to `testpypi`. Verify the SHA and approve the
deployments for all 13 projects. Require every build, upload, index hash and
installed smoke job, including Alpine, to pass.

Run **Re-record baseline from a published build** on `main` with version
`0.9.5`, index `testpypi` and `release_commit` set to the verified SHA.
Download `rerecorded-baseline` and review every workload against the committed
published baseline and both changelog sections. Resolve unexplained changes
and equivalence failures before proceeding. Record the run link and the
Owner's acceptance in the PR.

## 4. Tag the merge commit to publish to PyPI

Confirm that the approved TestPyPI run built the recorded merge SHA. Create
an annotated `v0.9.5` tag on that SHA, push the tag and verify its remote
target. The tag triggers **Publish** to PyPI. Approve all 13 PyPI deployments
and verify every build, upload, index hash and installed smoke job. Review
the tag-triggered Container and Documentation runs.

## 5. Check the release and follow rollback procedures if needed

Follow [release checklist §6](../RELEASE_CHECKLIST.md#6-after-the-release)
with version 0.9.5. Check all index files and their provenance against the
release SBOM and attestations. Verify a clean `sqllocks-shape[all]==0.9.5`
install, the smoke suite, the Fabric pure wheel and the container image.
Create the GitHub release from the existing tag with the changes from both
changelog sections and attach the release SBOM files.

Re-record the published baseline using version `0.9.5`, index `pypi` and
the same merge SHA. Review it against the TestPyPI recording before updating
the baseline store, version and performance records together in a signed-off
PR. Add the actual release date to the 0.9.5 heading through a signed-off PR.

For a partial upload, rerun failed jobs of the original workflow. For a bad
PyPI release, yank 0.9.5 across all 13 projects and fix forward. For incorrect
tags, container problems and TestPyPI recovery, use
[release checklist §7](../RELEASE_CHECKLIST.md#7-rollback).
