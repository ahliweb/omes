# OMES contracts

This directory holds versioned JSON Schema contracts for boundaries between
OMES and external control planes (currently: the planned AWCMS-based
Control Center, issue [#89](https://github.com/ahliweb/omes/issues/89), plus
the cross-plane `observability` envelopes, issues [#272](https://github.com/ahliweb/omes/issues/272) and [#274](https://github.com/ahliweb/omes/issues/274)).
These are **wire contracts, not implementation**. A schema existing here
does not mean the producing/consuming service exists yet; see
[docs/control-center-and-integrations.md](../docs/control-center-and-integrations.md)
section 11 for what is actually implemented.


## Browser transfer (proposed)

`contracts/browser-transfer/v1/` contains optional, sanitized browser worker readiness and per-record transfer event **wire contracts only** (#294/#296). They are not an executable Playwright/Hermes adapter, a second business workflow engine, an AWCMS record database, or a browser permission boundary. See [browser transfer v1 README](browser-transfer/v1/README.md); the corresponding design is tracked in #295 and [PR #307](https://github.com/ahliweb/omes/pull/307). Existing `contracts/control-center/v1/` safe host operations must not be expanded into free-form browser actions. The readiness document has a read-only host-evidence producer, `omes health browser-worker` (#298, [docs/browser-worker-readiness.md](../docs/browser-worker-readiness.md)); it adds no executor, no worker and no public listener.

## Layout convention

```
contracts/<area>/v<major>/<schema-name>.schema.json
contracts/<area>/v<major>/fixtures/<schema-name>/valid-*.json
contracts/<area>/v<major>/fixtures/<schema-name>/invalid-*.json
contracts/<area>/v<major>/fixtures/<schema-name>/invalid-*.reason.txt   (optional)
```

- `<area>` is a bounded contract domain (e.g. `control-center`).
- `<major>` is the contract's major version (`v1`, `v2`, ...). A directory
  is immutable once published outside this repository's own history —
  see "Compatibility rules" below.
- Every schema file must have at least one `valid-*.json` fixture that
  passes and at least one `invalid-*.json` fixture that fails.
  `scripts/check-contracts.py` enforces this and fails the build if either
  is missing.
- An `invalid-*.json` fixture may have a sibling `invalid-*.reason.txt`
  file containing a substring that must appear in the validator's error
  output. This lets tests assert an invalid fixture fails for the
  *intended* reason (e.g. "additional properties not allowed", not some
  unrelated typo) rather than merely failing for any reason.

## Validator subset and fail-closed keyword enforcement

`scripts/check-contracts.py` (core logic in
`lib/omes/py/jobs/schema.py`, unified with `lib/omes/py/agent/jsonschema_lite.py`)
implements a deliberately small, dependency-free subset of JSON Schema draft
2020-12 (issue #172):

### Supported validation keywords

```
type, required, properties, additionalProperties, enum, const,
pattern, minimum, maximum, minLength, maxLength, minItems, maxItems,
items, oneOf, anyOf
```

### Allowlisted metadata annotations

```
$schema, $id, title, description
```

### Fail-closed enforcement (issue #172)

Any other JSON Schema keyword (`$ref`, `format`, `if`/`then`/`else`, `allOf`,
`not`, `uniqueItems`, `patternProperties`, ...) is **rejected** with a
`SchemaError` naming the exact schema path and keyword (e.g. `$.properties.a:
unsupported JSON Schema keyword '$ref'`).

OMES deliberately fails closed in CI and runtime contract loading rather than
silently ignoring constraints. Schema authors must stay strictly within this
supported subset. If a contract requires semantics outside this subset, it must
either be rewritten within the supported keywords or trigger an explicit
architecture/ADR decision to expand the stdlib engine.

Standards-compliant Draft 2020-12 validation was evaluated for CI. In keeping
with ADR-0012's Python-stdlib-only policy, third-party PyPI dependencies (such as
`jsonschema`) are excluded from both runtime and CI to prevent supply-chain
risks and network dependencies. The stdlib validator provides deterministic,
air-gapped contract assurance across all platforms.

The validator additionally runs two checks that are **not** part of JSON
Schema and cannot be turned off by a schema:

- **Key-based:** no field whose name matches
  `token|password|secret|credential|api_key|passphrase|cookie|authorization`
  (case-insensitive) may hold a raw scalar value anywhere in an instance.
  The only allowed shape behind such a field name is a `secret_ref`
  object (`{"store": ..., "key": ...}`) or `null`.
- **Pattern-based:** any string value, regardless of its field name,
  that matches a well-known secret-value shape (Stripe, GitHub, AWS,
  Slack, or a generic bearer token prefix) is rejected too — a
  key-name-only ban would miss a secret placed under a misleadingly
  generic field name (e.g. `notes`).

See [docs/control-center-contracts.md](../docs/control-center-contracts.md)
"Authentication and secret-reference rules".

## Compatibility rules

- Within a `v<major>` directory, only **additive, backward-compatible**
  changes are allowed: new optional properties, new enum values that
  existing consumers can ignore, widened `pattern`/`minimum`/`maximum`
  ranges. A change that removes a property, narrows an enum, tightens
  `additionalProperties` from `true`/schema to `false` on an existing
  producer's shape, or otherwise could break an existing valid message is
  a **breaking change** and requires a new `v<major+1>` directory.
- A `v<major>` directory, once referenced by a merged PR outside this
  change, is never renamed or deleted. Deprecation is documented, not
  silent removal.
- Every schema file's fixtures are the compatibility contract in
  executable form: a proposed change that breaks an existing `valid-*`
  fixture (without that fixture being deliberately updated in the same
  PR, with the reason explained in the PR description) is a compatibility
  regression.

### Documented exception: issue #221 (`worker-result.request`, `worker-poll.response`)

Issue #221 amended `worker-result.request.schema.json` (removed the
required `job_id` property) and `worker-poll.response.schema.json` (gave
`job` a real, closed shape) **in place within `v1`**, rather than cutting
a `v2` directory, even though both changes are breaking under the rule
above. This is a deliberate, maintainer-approved exception, not a
precedent for skipping the `v<major+1>` rule generally:

- `job_id` was required on `worker-result.request` but nothing in the `v1`
  contract set ever gave the worker a server-known value to put there
  (`worker-poll.response.job` was an untyped `{"type": "object"}`, and
  `operation-request.schema.json` has no `job_id` property under its own
  `additionalProperties: false`). The field was unimplementable as
  written, not merely inconvenient.
- `contracts/control-center/v1` has exactly one known consumer (AWCMS),
  which pins this repository's contracts by commit hash and runs a CI
  drift gate on that pin (issue #197). The break is therefore detectable
  immediately and cheap to re-pin, unlike a change against an open
  ecosystem of unknown consumers.
- Consumers must re-pin/re-vendor `contracts/control-center/v1/` after
  this change lands and update any code that sent `job_id` on
  `worker-result.request` (it now fails `additionalProperties: false`) or
  that assumed `worker-poll.response.job` was untyped.

See `worker-result.request.schema.json` and
`worker-poll.response.schema.json` for the field-level detail, and
`changes/221-worker-result-job-id-contract-fix.md` for the change
fragment.

### Additive change: issue #356 (correlation and trace IDs)

Issue #356 added optional `causation_id`, `trace_id` and `span_id` properties to
`operation-request`, `deployment.request`, `worker-poll.response` (`job`),
`worker-result.request` and `job-status.response`, plus an optional
`generated_ids` array on `worker-result.request` and `job-status.response`. This
is a compatible change: nothing became required and existing fixtures still
validate. The IDs are opaque, pattern-bounded tokens and are evidence, not
authority (see [docs/jobs.md §8.1](../docs/jobs.md#81-correlation-and-trace-ids-issue-356)).
AWCMS pins `contracts/control-center/v1/` by SHA-256, so it must re-vendor these
five files; editing its vendored copy is drift.

### Change: issue #362 (worker enrollment key and request signing)

Issue #362 changes `worker-enrollment.request.schema.json` **in place within `v1`**.
Unlike #356 this is not purely additive: the worker had been sending a fabricated
`public_key`, and a real key needs a proof, so the contract now requires:

- `public_key`: base64 of the raw 32-byte Ed25519 public key (pattern
  `^[A-Za-z0-9+/]{43}=$`; the old `ssh-ed25519 ...` shape no longer validates);
- `public_key_algorithm`: `"ed25519"` (required, the only allowed value);
- `challenge_signature`: base64 of the raw 64-byte Ed25519 signature over the
  `OMES-WORKER-ENROLL-V1` string below (required).

The enrollment proof is bound to its context. The signed message is these five
fields joined by a single `\n` (no trailing newline), UTF-8 encoded:

```text
OMES-WORKER-ENROLL-V1
<enrollment_challenge>
<tenant_id>
<server_id>
<public_key, the base64 of the raw 32 bytes exactly as sent>
```

A signer rejects a line break (`\n` or `\r`) in any of the four values, so one
message cannot be read as another. Signing only the challenge would let a proof be
reused with another tenant, server or key; the Control Center must rebuild this exact
string from the request body it received and verify `challenge_signature` against the
`public_key` in that same body before it trusts the key.

`worker-enrollment.request/valid-01.json` was updated and the invalid fixtures
`invalid-missing-challenge-signature`, `invalid-missing-public-key-algorithm`,
`invalid-unsupported-algorithm`, `invalid-ssh-formatted-public-key` and
`invalid-short-challenge-signature` were added. The fixture values are synthetic
byte patterns, not keys. AWCMS pins `contracts/control-center/v1/` by SHA-256: it
must re-vendor `worker-enrollment.request.schema.json` and its fixtures (editing its
vendored copy is drift) and verify the enrollment proof. The compatibility manifest
schema (`compatibility/v1`) gained the `worker_protocol.request_signing` value
`ed25519-v1`.

#### Request signature headers (`OMES-WORKER-SIG-V1`)

The headers are transport metadata, not JSON body fields, so they are not in the
request/response JSON schemas; they have their own machine-checkable contract,
`worker-request-signature.headers.schema.json` (a map from the canonical header name
to its value, with valid and invalid fixtures validated by
`python3 scripts/check-contracts.py`; a unit test checks that the headers the worker
really emits validate against it). The worker adds them to every `poll`, `result` and `heartbeat` POST:

| Header | Value |
|---|---|
| `X-OMES-Worker-Id` | the `worker_id` returned by enrollment |
| `X-OMES-Timestamp` | UTC time, `YYYY-MM-DDTHH:MM:SSZ` |
| `X-OMES-Nonce` | single-use, `nonce_` plus 32 hex characters (pattern `^[A-Za-z0-9_.:-]{16,128}$`); for `poll` it equals the body's `nonce` |
| `X-OMES-Signature` | base64 of the raw 64-byte Ed25519 signature |

The signed message is these six fields joined by a single `\n` (no trailing newline),
UTF-8 encoded:

```text
OMES-WORKER-SIG-V1
<METHOD, upper case, always POST today; no line break>
<URL path only, e.g. /api/v1/worker/poll - no scheme, host or query; no line break>
<lowercase hex sha256 of the exact request body bytes as sent>
<X-OMES-Nonce>
<X-OMES-Timestamp>
```

A verifier must: look up the public key enrolled for `X-OMES-Worker-Id`; hash the
raw body bytes it received (not a re-serialization); verify the Ed25519 signature;
reject a timestamp more than 300 seconds from its clock; and reject a nonce already
seen for that worker within the skew window (keep nonces at least that long). The
`enroll` request carries no `X-OMES-*` headers: the Control Center does not know the
key yet, so there is nothing to verify a header signature against; its proof of
possession is `challenge_signature`. The signer also refuses a line break in the
method, path, nonce or timestamp and a timestamp that is not `YYYY-MM-DDTHH:MM:SSZ`.
Control Center verification is Not implemented yet (tracked in #362). The reference
implementation of the signer is `lib/omes/py/jobs/worker_signing.py`; the test
fake verifier is in `tests/py/jobs/test_worker_signing.py`.

### Change: issue #362 (worker key rotation and local revocation)

Issue #362 adds four **new** files to `v1`; nothing existing changed, so this is purely additive:
`worker-rotate-key.request`, `worker-rotate-key.response`, `worker-revoke-key.request` and
`worker-revoke-key.response` (each with valid and invalid fixtures), for the worker-initiated requests
`POST /api/v1/worker/rotate-key` and `POST /api/v1/worker/revoke-key`. They are worker transport requests, not
job operations: `operation-request.schema.json` and the safe-operation allowlist are **not** extended, and no
schema declares a command, shell or argv field (guard C1). The worker talks to a closed set of six endpoint
paths (`worker_keys.WORKER_ENDPOINT_PATHS`). The key id in v1 is the base64 of the raw 32-byte public key.

Key rotation (`OMES-WORKER-ROTATE-V1`) is signed twice over **one** string, joined by a single `\n` (no
trailing newline), UTF-8 encoded: the old key proves continuity (`old_key_signature`), the new key proves
possession (`new_key_signature`):

```text
OMES-WORKER-ROTATE-V1
<worker_id>
<tenant_id>
<server_id>
<old_key_id>
<new_public_key>
<idempotency_key>
<correlation_id>
<nonce>
<timestamp>
```

Local revocation (`OMES-WORKER-REVOKE-V1`) is signed once by the key being revoked (`key_signature`):

```text
OMES-WORKER-REVOKE-V1
<worker_id>
<tenant_id>
<server_id>
<key_id>
<reason>
<idempotency_key>
<correlation_id>
<nonce>
<timestamp>
```

Neither request carries `X-OMES-*` headers: the signatures in the body are the authentication, which also lets
a retry be verified after the Control Center already retired the old key. A signer rejects a line break in any
component, a malformed nonce and a timestamp that is not `YYYY-MM-DDTHH:MM:SSZ`.

A verifier must rebuild the exact string from the body it received and verify every signature against the key
**it** has registered for that worker (never against `new_public_key` alone); reject a timestamp more than 300
seconds from its clock and a nonce already seen; and apply the rotation atomically with the key registry update.
Idempotency: `idempotency_key` is stable across every retry of one rotation (a new `nonce` and `timestamp` are
used for each attempt). A retry whose `old_key_id` is the worker's previous key and whose `new_public_key` is its
current key, with both signatures valid, is answered `already_rotated` (success); `rejected` means the rotation
was NOT applied and carries a closed-vocabulary `reason_code`. The worker echo-checks `tenant_id`, `server_id`,
`worker_id`, `old_key_id`, `new_key_id` and `idempotency_key` and switches only on `rotated` or `already_rotated`.
A timeout, a 5xx, a 408/429, a schema-invalid or mismatching answer is `outcome_unknown` and keeps both keys.

AWCMS pins `contracts/control-center/v1/` by SHA-256: it must re-vendor the four new files (editing its vendored
copy is drift). **AWCMS re-vendor and server-side verification: Not implemented yet (tracked in #362).** The
fixture values are synthetic byte patterns, not keys. The compatibility manifest now lists the four files in its
digest and advertises the operations `rotate_key` and `revoke_key`.

## Areas

| Area | Owner | Status |
|---|---|---|
| `control-center/v1` | issue #89 | Contracts defined; no implementation of the AWCMS producer/OMES consumer sides exists in this repository yet, except the OMES-side job runner (`lib/omes/py/jobs/`, issue #90), which validates `deployment.request` against this contract before running an operation. |
| `ai-egress/v1` | issue #214 (ADR-0029) | Metadata-only AI data-classification and model-egress decision request/response contracts. Implemented and consumed by the deterministic evaluator `lib/omes/py/privacy/egress_policy.py`. Restricted local-only runtime enforcement and privacy evidence are implemented in #215-#218; Control Center projection is implemented in #217. `provider-assurance-evidence.schema.json` (issue #237, threat AI-07) records the section 5 provider due-diligence checklist as structured, versioned evidence-reference-only fields, embedded in the request as `provider_assurance` and required for the evaluator to approve `cloud_sanitized`. |
| `observability/v1` | issue #272 (ADR-0032 rule 5) | Cross-plane correlation/event envelope (`correlation-envelope.schema.json`): identifiers, closed status, freshness, ADR-0029 classification and redaction state only; **evidence, not authority**, with no free-text, command or credential field. Validated and converged by `lib/omes/py/observability/envelope.py` (stdlib-only; reuses `jobs/schema.py`). Job, worker and audit identifier propagation is implemented (issue [#356](https://github.com/ahliweb/omes/issues/356), PR #366). Not implemented yet (tracked in #356): the AWCMS side, Hermes/ACP propagation and any producer that emits the envelope. Also holds the policy/capability decision envelope (`policy-decision.schema.json`, issue [#274](https://github.com/ahliweb/omes/issues/274), ADR-0032 rule 7): it records a decision already made by AWCMS, OMES, Hermes or infrastructure (closed `decision`, `reason_code`, evidence freshness, opaque `approval_ref`) with no free-text reason or approval object, and `lib/omes/py/observability/policy_decision.py` validates and composes such decisions (deny beats unavailable beats approval-required beats allow; stale or expired evidence is unavailable). No policy engine or approval inbox. `reason_code`: the `AI_EGRESS_` prefix is reserved and pinned to the 20 codes of `privacy/egress_policy.py` (issue [#358](https://github.com/ahliweb/omes/issues/358)); other codes remain an open upper-snake-case set. The OMES job store emits it for the decisions OMES owns and consumes the composed result at submit time (`lib/omes/py/jobs/decisions.py`, `store.submit`; issue [#358](https://github.com/ahliweb/omes/issues/358)). Not implemented yet (tracked in #358): AWCMS and Hermes emitting it and any worker or AWCMS consumer. |
| `budget/v1` | issue #359 (ADR-0032 rule 8) | AWCMS budget-policy and usage-record **wire contracts** (`budget-policy.schema.json`, `budget-usage-record.schema.json`). The policy declares limits per scope (tenant, worker or agent run; parent and child quotas are independent) with `enforcement` `hard_deny` or `soft_warning`, a named `enforcing_authority` per limit, deciding authority `awcms` only, and an expiring fenced concurrency lease; the usage record carries `source` and `confidence`, and missing usage is the string `unknown`, never 0. Closed objects, no command, argv, shell, prompt or free-text field. `lib/omes/py/observability/budget_policy.py` validates both and evaluates a supplied policy for OMES host-side admission only (limits whose enforcing authority is `omes`); it meters nothing and routes nothing. Not implemented yet (tracked in #359): usage intake from a real source, AWCMS consumption and re-vendoring, upstream awcms#1541 coordination, and a scoped emergency stop. |
| `compatibility/v1` | issue #352 (ADR-0036 section 4) | Non-secret OMES worker compatibility manifest (`worker-compatibility-manifest.schema.json`): product version, outbound-pull worker protocol, sha256 digest of the pinned `control-center/v1` worker schemas, declared `omes_control` contract range, platform and capability posture, with a replayable `consumer-scenarios.json` decision table. **Evidence, not authority.** Produced and checked by `scripts/generate-worker-compat-manifest.py`. See [docs/worker-compatibility-manifest.md](../docs/worker-compatibility-manifest.md). Not implemented yet (tracked in #352): signing, publishing as a tagged-release asset, a reviewed installer URI/sha256 and verified AWCMS builds. |
