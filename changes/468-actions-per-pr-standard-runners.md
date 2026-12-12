---
issue: 468
type: ci
---
`lint.yml` and `compatibility.yml` run again on `pull_request` and on `push` to `main` (plus manual dispatch) on standard GitHub-hosted runners, per the internal cross-portfolio standard (DL-170); new ADR-0039 amends ADR-0034, so `scripts/ci-local.sh` becomes a local pre-push aid and the release-gate evidence source while `upstream-drift.yml` stays manual.
