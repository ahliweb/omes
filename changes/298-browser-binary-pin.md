---
issue: 298
type: added
---
`omes health browser-worker` gains an optional `--browser-sha256 <64 hex>` pin of the resolved browser executable: a different digest is `blocked` with `BROWSER_BINARY_HASH_MISMATCH`, a pinned binary that cannot be hashed is `unknown` with `BROWSER_BINARY_HASH_UNREADABLE`, and a malformed pin is a usage error (exit 2). The digest is computed in-process in bounded chunks only after the existing root ownership/permission checks pass. Without a pin the binary is not read, states and reason codes are unchanged and the human output reports `pin: not_configured`; the JSON contract document is unchanged. `omes health versions` now reports the Playwright-cache Chromium revision as `components.playwright_chromium` (metadata only, `null` with a reason when absent), sharing the discovery code with the readiness check. Per-job isolation, egress and cgroup evidence remain Not implemented yet (tracked in #298, depends on #276).
