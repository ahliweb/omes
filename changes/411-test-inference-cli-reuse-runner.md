---
issue: 411
type: changed
---
The inference-endpoint CLI hygiene test now reuses the shared CLI runner helper instead of calling the subprocess API directly, removing two security-audit findings from the test file. Test behavior and environment are unchanged; test-only change.
