---
issue: 417
type: fixed
---
`tests/integration/health-browser-worker.bats` now backdates files with an absolute epoch (`touch -d "@<epoch>"`), which both GNU and BusyBox `touch` accept, instead of a GNU-only relative date, so the blocking `bats` job of `./scripts/ci-local.sh` passes in the BusyBox-based `bats/bats` container. Test intent is unchanged.
