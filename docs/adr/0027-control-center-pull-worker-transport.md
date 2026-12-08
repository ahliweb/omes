# ADR-0027 — Control Center Secure Pull-Worker Transport

- **Status:** Accepted
- **Date:** 2026-09-21
- **Decision maker:** @ahliweb
- **Related:** ADR-0012 (Control Center job contracts), ADR-0017 (Upstream-first ownership and boundary enforcement), ADR-0023 (Control Center UI/UX design system), ADR-0024 (Content workflow boundary), [docs/control-center-and-integrations.md](../control-center-and-integrations.md), [docs/jobs.md](../jobs.md), [docs/security.md](../security.md), [Issue #192](https://github.com/ahliweb/omes/issues/192), Epic [#195](https://github.com/ahliweb/omes/issues/195)
- **Supersedes / Amends:** Operationalizes the host execution and communication boundary for the AWCMS-one web GUI by establishing an outbound-only pull-worker transport.

---

## Context

The OMES Control Center (governed by ADR-0023 and AWCMS) provides an operator-facing control plane for fleet inventory, deployment status, and job management. However, bridging the web control plane to distributed OMES target hosts presents critical security and operational risks:
1. Running an inbound privileged daemon (HTTP/gRPC/WebSocket listener) on OMES hosts introduces network exposure, requires managing public ingress, and risks remote code execution.
2. Relying on inbound SSH with stored credentials in the web database creates high-value credential targets, complicates firewall/NAT traversal, and risks arbitrary shell escapes.
3. Web panels often couple directly to host filesystems or internal Hermes databases, violating authority boundaries.

Under ADR-0017 and the OMES Security Architecture ([docs/security.md](../security.md)):
- OMES hosts must not expose public privileged listeners by default.
- Inbound arbitrary shell execution is strictly prohibited.
- Host mutations must execute only via allowlisted, schema-validated OMES operations (`jobs.runner`).
- Web control planes must communicate with hosts using scoped identities, short-lived challenges, and zero raw credential storage.

Issue [#192](https://github.com/ahliweb/omes/issues/192) establishes the communication transport between AWCMS Control Center and OMES target hosts.

---

## Evaluation of Options (11-Criteria Matrix)

We evaluated two primary architectural options:
- **Option A (Inbound Privileged Listener / Inbound SSH Execution):** Control Center connects directly to OMES hosts via inbound HTTPS API listeners or SSH tunnels to trigger jobs and stream output.
- **Option B (Outbound-Only Pull-Worker Architecture - Recommended):** OMES host runs a least-privilege background pull-worker that initiates outbound HTTPS connections to the Control Center to fetch queued jobs, dispatch them locally via allowlisted `jobs.runner`, and report sanitized status and heartbeats.

| Criterion | Option A (Inbound Listener / SSH) | Option B (Outbound Pull-Worker) |
|---|---|---|
| **1. Advantages & Disadvantages** | Pro: Real-time immediate job push. Con: Inbound firewall holes required, public attack surface, complex NAT traversal, credential storage risk. | Pro: Zero inbound ports, works seamlessly behind NAT/firewalls, host controls execution rate, no stored root credentials. Con: Polling introduces slight dispatch latency (configurable debounced polling / long-polling). |
| **2. Security** | Critical Risk: Exposes privileged listening port to host network; SSH keys in web DB create single point of failure for fleet compromise. | Outstanding: Outbound TLS only; challenge-based enrollment with a locally generated Ed25519 key and proof of possession (OMES side implemented, issue #362); signed poll/result/heartbeat requests with nonce and timestamp (OMES side implemented, issue #362); Control Center signature, nonce and clock-skew verification Not implemented yet (tracked in #362); zero arbitrary shell escape. |
| **3. Performance** | Direct socket push. | Highly efficient: Lightweight JSON poll requests with backoff and heartbeat telemetry; low CPU/bandwidth consumption. |
| **4. Maintainability** | Complex: Managing dynamic port bindings, mTLS certificates, firewall rules, and SSH key rotations per host. | High: Standardized REST/JSON contracts validated with JSON Schema; isolated worker module (`lib/omes/py/jobs/worker.py`). |
| **5. Scalability** | Degrades across multi-cloud, hybrid, and dynamic IP environments. | Seamless: Target hosts behind private VPCs, NAT gateways, or mobile connections poll out reliably without network reconfiguration. |
| **6. Accessibility** | Requires network operator intervention to configure firewall port forwarding for every new host. | Simple self-service: Single registration challenge token allows host to enroll and begin pulling jobs immediately. |
| **7. SEO Impact** | Neutral. | Neutral. |
| **8. UI/UX Implications** | Connection errors when hosts change IP addresses or sleep. | Resilient: Control Center accurately displays worker heartbeat and online/offline status based on reported telemetry. |
| **9. Compatibility** | Requires dedicated ingress configuration on Ubuntu Server and Linux Mint. | 100% compatible across all Tier-1 operating systems and cloud environments without special firewall rules. |
| **10. Operational Complexity** | High: Network firewalls, ingress controllers, VPNs, and SSH bastion hosts required. | Minimal: Standard HTTPS outbound traffic allowed by default in all corporate and cloud network policies. |
| **11. Long-Term Implications** | Fragile security perimeter; vulnerable to supply-chain and perimeter penetration. | Enduring zero-trust architecture aligned with NIST SP 800-207 and CIS hardening benchmarks. |

---

## Decision

We adopt **Option B**:
1. **Pull-Worker Transport Architecture:**
   - OMES runs an outbound-only pull-worker service (`lib/omes/py/jobs/worker.py` and CLI `omes worker`).
   - The worker establishes HTTPS connections exclusively to the configured Control Center endpoint.
   - The worker does not listen on any network port.
2. **Challenge-Based Enrollment:**
   - Control Center generates a short-lived, single-use enrollment token for a server record.
   - Host runs `omes worker enroll --endpoint <url> --tenant <id> --server <id> --challenge <token>`.
   - Host generates a real Ed25519 key pair locally with the OpenSSL 3 command line (fixed argv, timeout, no shell; no Python crypto dependency). The private key is written to its own file `$OMES_STATE_DIR/worker/worker_ed25519.key`, created mode `0600` before OpenSSL writes to it; `credentials.json` (mode `0600`) holds only the public key, the worker id and the key file name. Neither file is part of any OMES backup.
   - The enrollment request carries the raw 32-byte public key (base64), `public_key_algorithm: "ed25519"` and `challenge_signature`, the base64 raw 64-byte signature over the versioned canonical string `OMES-WORKER-ENROLL-V1 \n enrollment_challenge \n tenant_id \n server_id \n public_key` (newline separated; a line break in any component is rejected), so the proof of possession is bound to its tenant, server and key.
   - Fail closed: a missing or too old OpenSSL raises `EnrollmentError`; there is no fallback key. Credentials written before #362 contain a fabricated key; they are refused with a re-enrollment message and are never migrated.
   - Private key material never leaves the host.
3. **Execution Safety Boundaries:**
   - Worker polls `/api/v1/worker/poll`.
   - Every received job is validated against `contracts/control-center/v1/operation-request.schema.json`.
   - Target scope (`tenant_id`, `server_id`), contract version, and idempotency key are strictly verified.
   - Unknown operations or unverified capabilities are rejected with typed error responses (`unsupported_capability`).
   - Execution is strictly delegated to `jobs.runner.run_job()`, invoking fixed `bin/omes` arguments without shell wrappers.
4. **Sanitized Evidence Reporting:**
   - Results are posted to `/api/v1/worker/result`.
   - All output is scanned and redacted: zero secrets, passwords, or raw environment variables are reported.
   - Post-mutation read-back verification (`status --json`) confirms host state before reporting success.
5. **Heartbeat & Telemetry:**
   - Worker transmits periodic heartbeats (`contracts/control-center/v1/worker-heartbeat.request.schema.json`) detailing OMES version, supported contract version, capability digest, and platform telemetry.
6. **Request Signing (OMES side implemented, issue #362):**
   - Every poll, result and heartbeat request is signed with the enrolled key over the canonical string `OMES-WORKER-SIG-V1 \n METHOD \n PATH \n hex(sha256(body)) \n nonce \n timestamp` (newline separated) and carries the headers `X-OMES-Worker-Id`, `X-OMES-Timestamp`, `X-OMES-Nonce` and `X-OMES-Signature`. The format is specified in [contracts/README.md](../../contracts/README.md); the headers are not part of the request/response JSON schemas but have their own checked contract, `contracts/control-center/v1/worker-request-signature.headers.schema.json`.
   - If signing fails (key missing, key file accessible to group/other, OpenSSL error) the request is not sent.
   - The key file and `credentials.json` are replaced as one recoverable step (previous key kept as `.prev`, `credentials.json` written by temp file + fsync + rename, rollback on failure); a failure that cannot be rolled back leaves the worker not enrolled with a re-enroll message, and an interrupted update is settled or refused the next time credentials load, never used as a mismatching pair.
   - The enrollment request carries no `X-OMES-*` headers: the Control Center does not know the key yet, so there is nothing to verify a header signature against. Its proof is `challenge_signature`.
   - The compatibility manifest reports `worker_protocol.request_signing: "ed25519-v1"`, which describes the worker only.
   - **Not implemented yet (tracked in #362):** Control Center verification of `challenge_signature` and of request signatures, nonce storage and replay rejection, and clock-skew enforcement (the documented bound is 300 seconds). Until AWCMS verifies, signing is evidence the worker produces, not a control that rejects anything.
7. **Key Rotation and Local Revocation (OMES side implemented, issue #362):**
   - `omes worker rotate-key` generates a new Ed25519 key in its own `0600` file next to the current one and sends `OMES-WORKER-ROTATE-V1` (worker id, tenant, server, old key id, new public key, idempotency key, correlation id, nonce, timestamp) to the allowlisted `POST /api/v1/worker/rotate-key`, signed by the old key (continuity) and the new key (possession). The request carries no `X-OMES-*` headers: the two body signatures authenticate it, so a retry can still be verified after the Control Center retired the old key.
   - The worker switches only after a schema-valid success response (`rotated` or `already_rotated`) whose echoed ids match the request. A timeout, a 5xx/408/429 or an unverifiable or mismatching answer keeps both keys and reports `outcome_unknown`; re-running the command resumes with the same new key and idempotency key. A rejection after an earlier unknown attempt is itself unknown. A confirmed switch is rolled forward only. The old private key file is removed with `unlink` (not a secure erase).
   - `omes worker revoke-key` writes a local `.revoked` marker first (the key then signs nothing more, re-enrollment is required) and then sends an `OMES-WORKER-REVOKE-V1` notice, signed by the revoked key, to the allowlisted `POST /api/v1/worker/revoke-key`; offline or unverifiable, the host stays revoked and the result says the Control Center was not notified.
   - Both are worker transport requests, not job operations; the safe-operation allowlist is not extended. Contracts: `worker-rotate-key.{request,response}`, `worker-revoke-key.{request,response}`; compatibility manifest operations `rotate_key` and `revoke_key`. Operator interface: [docs/cli.md section 4.17](../cli.md#417-control-center-pull-worker-omes-worker); state machine: [docs/jobs.md](../jobs.md).
   - **Not implemented yet (tracked in #362):** Control Center verification of rotation and revocation requests, its key registry update and idempotent `already_rotated` answer, nonce storage, response signing, and the AWCMS re-vendor of the four new contracts.
