---
issue: 404
type: added
---
Add `omes health resources` and the matching read-only `health_resources` job operation: a versioned, schema-validated host capacity snapshot (CPU, memory and swap, disk and inodes per mount, network counters, container and hermes-gateway stats, host alias, OMES version, optional delta against a caller-supplied previous snapshot) that reports unreadable values as `unavailable` and never reads secrets or environment values.
