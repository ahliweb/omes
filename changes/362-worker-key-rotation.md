---
issue: 362
type: security
---
`omes worker rotate-key [--json] [--dry-run]` replaces the worker Ed25519 key with a request signed by both the old and the new key and switches only after a verified success response (a timeout keeps both keys and reports `outcome_unknown`, and a retry resumes idempotently), and `omes worker revoke-key [--json] [--dry-run] [--reason] [--no-notify]` revokes the key on the host first so it signs nothing more, then notifies the Control Center if it can; four new `worker-rotate-key` and `worker-revoke-key` contract schemas with fixtures and the compatibility manifest operations `rotate_key` and `revoke_key` are added, and Control Center verification and the AWCMS re-vendor are Not implemented yet (tracked in #362).
