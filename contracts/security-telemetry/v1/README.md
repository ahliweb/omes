# Security telemetry contracts (v1)

**Status: contracts for a PROPOSED ADR. Runtime: Not implemented yet.**

These are versioned JSON Schema **wire contracts** for the Linux security intelligence
capability proposed in epic [#375](https://github.com/ahliweb/omes/issues/375) and decided
in [ADR-0037](../../../docs/adr/0037-security-intelligence-zero-database-access-boundary.md).
The ADR is **Proposed**: accepting it is the owner's Gate 9 decision and has not happened.
Issue [#377](https://github.com/ahliweb/omes/issues/377) was scoped by the owner (2026-12-09)
to **contracts only**: schemas, fixtures, a reference checker, tests and documentation.

A schema existing here does **not** mean a producer or consumer exists. There is no collector,
no active sanitiser, no systemd unit, no analyst or retrieval code and no host access.
Not implemented yet (tracked in #378, #379, #380, #381, #382, #383, #384).

## What is here

| Schema | Record | Owner of the producer (not implemented) |
|---|---|---|
| `security-event.schema.json` | One sanitised observation: host posture, application-access aggregate or external-alert summary | #378 (host), #379 (access), #381 (external alert) |
| `security-finding.schema.json` | A deterministic, evidence-linked `ATTEMPT` or `INDICATOR`, optionally with integrity evidence | #381 (rules); schema and ownership are #377 |
| `collector-posture.schema.json` | A collector's lifecycle, policy, scope grant, per-source support and effective isolation state | #378 |
| `privacy-evidence.schema.json` | What the sanitiser did over a window: counts by closed reason, pseudonymisation, canary result, retention declaration | #380 |
| `recommendation.schema.json` | An **advisory**, text-free recommendation about findings | Hermes produces (#382); OMES only validates the shape |
| `reference-provenance.schema.json` | Publisher, URL, hash, pinned revision, licence and indexing decision of one reference document | OMES records provenance; the corpus belongs to the external publisher and retrieval service |

Supporting code: `tests/py/contracts/security_telemetry_reference.py` is a **test-side reference
checker** for rules the validator subset cannot express (see "Two layers of checking"). It lives
under `tests/` because the owner chose "contracts only": nothing under `lib/omes` imports or calls
it. #380 may later promote it into `lib/` when the ADR is accepted. Tests: `tests/py/contracts/test_security_telemetry_contract.py`.

## Design rules

1. **Allowlist only.** Every object is closed (`additionalProperties: false`). Every string is
   an enum, a constant or a bounded pattern; there is no free-text slot. Arrays have `maxItems`
   and integers have `minimum` and `maximum`. A test enforces all of this on every schema.
2. **Nothing that could carry forbidden content.** No field exists for database content, SQL or
   other queries, connection strings, credentials, cookies, authorization headers, HTTP
   bodies, query strings, user agents, raw log lines, file content, raw IP addresses or
   usernames, prompts, or commands. The Control Center guard C1 keys (`command`, `cmd`,
   `shell`, `script`, `exec`, `argv`, `shell_command`, `raw_command`) are absent from every
   schema, and the reference checker keeps a larger forbidden-name list that is also asserted
   against the schemas' property names. A recommendation has **no narrative or hypothesis
   field**: it is a closed action category, closed rationale codes, confidence, uncertainty,
   references and citations. The bounded form of any advisory prose is decided with #382.
3. **Source network identity is a pseudonym or nothing.** `source` is `none`, `unknown` or a
   keyed pseudonym (`^[0-9a-f]{32}$`, so a literal address cannot match) with its key epoch.
   Identifying network metadata is personal data (ADR-0037, `docs/security.md` §8.12): a record
   that carries a pseudonym must be `CONFIDENTIAL` (owner decision **O-2** keeps pseudonyms
   CONFIDENTIAL until a documented privacy review), enforced in the schema by a `source.kind`
   to `classification` rule.
4. **HTTP is aggregates, templates and enums.** Method, status, route category, an optional
   route **template** (`/api/v1/users/{id}`: lowercase literal words that start with a letter
   and `{name}` placeholders; no query, fragment, digits-only segment, uppercase or
   percent-encoding), duration bucket and counters. A crafted label that still fits the template
   shape is residual risk (threat `SI-02`).
5. **Explicit unknown.** Counts that a source could not observe are the string `"unknown"`,
   never 0. `freshness` is `live`, `stale` or `unknown`. Isolation, canary and integrity
   states each have an explicit `unknown` that is never promoted to a healthy value.
   Integrity `unknown` is a different state from `changed` and `unchanged`, and the latter two
   require an approved baseline reference and version (research recommendation R4).
6. **Unknown licence blocks indexing.** `reference-provenance` carries publisher, HTTPS URL
   (no userinfo, port, query or fragment), retrieval time, `sha256`, a pinned revision (a
   moving `main`, `master`, `head`, `latest` or `trunk` is not a pin), licence and terms, and the
   indexing decision. Indexing is allowed only for a known, human-reviewed licence with
   redistribution `allowed` or `restricted` (research recommendation R5; `SIR-10`). Retrieved
   text is `untrusted_data` and no telemetry is indexed.
7. **One tenant, one host.** `tenant_id` is a single token (a list, wildcard or joined value
   does not match the pattern). References to other records carry the referenced record's
   tenant and host so a mixed-tenant reference is detectable (`SIR-13`).

## Mapping to existing contracts

### Classification (`contracts/ai-egress/v1`)

The `classification` field uses the existing ADR-0029 vocabulary. The enum is a **subset** of
`PUBLIC`, `INTERNAL`, `CONFIDENTIAL`, `RESTRICTED`; the generic ai-egress enum is **not widened**.
`SECURITY_TELEMETRY` is the constant `data_domain` tag on every record and is deliberately not a
classification value (ADR-0037 rule 6; a test asserts both).

| Record | Allowed classes | Why |
|---|---|---|
| `security-event`, `security-finding` | `INTERNAL`; `CONFIDENTIAL` (mandatory when `source.kind` is `pseudonym`) | Counters and posture are INTERNAL; a linkable pseudonym is personal data |
| `collector-posture`, `privacy-evidence` | `INTERNAL` | Bounded host evidence |
| `recommendation` | `INTERNAL`, `CONFIDENTIAL` | CONFIDENTIAL when it relies on a pseudonym-bearing finding (the subset cannot compare two records; a consumer applies the maximum) |
| `reference-provenance` | `PUBLIC`, `INTERNAL` | Public corpus metadata |

`RESTRICTED` never appears: restricted material (credentials, tokens, private keys) is
rejected before a record exists (ADR-0037 rule 3 and `SIR-03`), and an unclassified value is
treated as RESTRICTED for egress by the existing evaluator. These records are **not** egress
requests; model-bound use passes the sanitiser (#380) and the existing evaluator
(`lib/omes/py/privacy/egress_policy.py`). `privacy-evidence.egress_reason_codes` reuses the 20
pinned `AI_EGRESS_*` codes (a test pins the pattern and the evaluator's `REASON_CODES`);
no code is added.

### Identifier model (`contracts/observability/v1/correlation-envelope.schema.json`)

The ID and time model is the correlation envelope's. A test asserts the patterns and enums below
are identical, so a drift in either contract fails CI.

| Security record field | Correlation envelope field | Note |
|---|---|---|
| `schema_version` | `schema_version` | Same value; fail closed on any other major version |
| `event_id` | `event_id` | Deduplication key; every record type uses it |
| `source_authority` | `source_authority` | A **subset** of the authority enum |
| `tenant_id`, `correlation_id`, `causation_id`, `trace_id`, `span_id` | same names | Same patterns (W3C trace and span IDs) |
| `observed_at`, `source_timestamp` | same names | UTC, `Z`; `collected_at` is added for host collectors |
| `freshness`, `redaction_state`, `evidence_ref` | same names | Same enums and pattern |
| `record_type` | `event_type` (informal) | A closed discriminator; a future emitter maps it to `security.<record_type>` |
| `host_id` | none | Added: one monitored host (`reference-provenance` has none) |
| `status` | `status` | **Not shared**: the envelope's lifecycle enum does not fit evidence health; this contract uses per-record closed vocabularies |

## Two layers of checking

1. **Schema** (`scripts/check-contracts.py`, stdlib validator, supported keywords only; `$ref`,
   `format`, `if`, `not` and `patternProperties` are rejected). Every `invalid-*.json` fixture
   must fail and its sibling `.reason.txt` substring must appear in the validator output.
   Where a `oneOf` fails the validator reports only a generic message, so the in-observation
   failures also carry a `.detail.txt` that the test checks against the branch selected by
   `observation.kind`.
2. **Reference checker** (`security_telemetry_reference.validate_record(record, now=..., max_age_seconds=...)`).
   Rules a field-by-field schema cannot hold: calendar-valid timestamps (`2026-02-31T...` matches
   the pattern), timestamp skew (300 s, the worker request window), a record that claims
   `live` while older than the caller's window, references whose tenant or host differ from the
   record's, `status: ok` that hides unknown isolation or a revoked scope, an expired integrity
   result reported as `changed`, `rejected_total` that does not equal its parts, egress codes
   outside the pinned set, control characters (`$` in a pattern matches before a trailing
   newline), and the forbidden-name list. Fixtures named `semantic-invalid-*.json` are valid
   against the schema and rejected by the checker for the reason in their `.reason.txt`;
   `check-contracts.py` ignores them by design. The staleness window is a parameter: it is
   policy, not contract.

Neither layer is a runtime gate today. Rejecting an event **before** it is stored, logged,
traced or sent to a model is the sanitiser's job: Not implemented yet (tracked in #380).

## Fixture coverage

Counts
(`valid` / `invalid` / `semantic-invalid`): security-event 8 / 32 / 3, security-finding 5 / 21 / 5,
collector-posture 3 / 13 / 5, privacy-evidence 3 / 15 / 6, recommendation 3 / 15 / 3,
reference-provenance 4 / 19 / 2.

| Issue #377 acceptance case | Fixture names (substring) |
|---|---|
| Secret-like content in a free-text slot | `canary-in-*` (the canary is the synthetic `CANARY-NOT-A-SECRET`) |
| SQL text, DB record fields | `sql-*`, `unknown-key-sql-text`, `unknown-key-database-content` |
| Query strings | `query-string-*`, `unknown-key-query-string` |
| Auth headers, bodies, raw log lines | `unknown-key-auth-header`, `unknown-key-http-body`, `unknown-key-raw-log-line` |
| Unrecognised keys | `unknown-key-*` in every schema |
| Oversized payloads and cardinality overflow | `oversize-*`, `cardinality-overflow-*`, `citations-overflow` |
| Mixed tenant | `mixed-tenant-*`, `semantic-invalid-*-another-tenant`, `semantic-invalid-*-another-host` |
| Stale or skewed data | `semantic-invalid-*-stale-*`, `semantic-invalid-02-source-timestamp-after-observed-at` |
| Command smuggling | `command-smuggling`, `argv-smuggling`, `remediation-script` |
| Raw IP address | `raw-ip-*`, `unknown-key-raw-source-ip` |
| Unknown licence | `unknown-licence-indexing-allowed` and the other `*-indexing-allowed` cases |
| Integrity `unknown` versus `changed` | `valid-03-integrity-unknown-*`, `valid-04-integrity-changed-*`, `invalid-10..13` |

The canary values contain no `key=`, `token=` or `password` names, no high-entropy strings and
no credential URLs, because a secret scanner failing on a fixture breaks every branch.

## Retention and owner decisions

- **O-4 pending (retention ceilings).** `privacy-evidence.retention` has a finite, bounded field
  and **no unlimited option**: `persisted` is `none`, `local_bounded` or `unknown`;
  `local_bounded` requires integer `max_age_seconds` and `identifying_metadata_max_age_seconds`
  (1 to 31,536,000 s). The upper bound is a **structural sanity bound only**, not a recommended or
  approved ceiling. Concrete per-class ceilings are owner decision O-4, still pending; the schema
  bound can be tightened by policy without changing the contract.
- **O-2.** Pseudonymised source identifiers stay `CONFIDENTIAL`.
- **O-3.** Local security evidence is excluded from every OMES backup class; no schema field
  implies a backup.
- **O-6.** No sensor or SIEM is named: `external_alert_summary.producer_class` is the generic
  `sensor`, `siem` or `unknown`.

## Compatibility and versioning

- The set lives under `contracts/security-telemetry/v1/` and follows the rules in
  [contracts/README.md](../../README.md): within `v1` only additive, backward-compatible changes;
  a breaking change needs `v2`. Fixtures are the executable compatibility contract.
- Objects are closed and `schema_version` is an enum (`["1.0.0"]`). A consumer therefore rejects
  any record from a producer on a version the consumer has not been updated to (fail closed by
  design), so a new optional property is a **coordinated** change: add the new version to the
  enum, add the property and fixtures, update producers and consumers together. Removing a
  property, narrowing an enum or tightening a bound is a breaking change (`v2`).
- Migration audit: every schema change is a diff in this directory with changed or added fixtures
  and a change fragment under `changes/`. Version history: `1.0.0`, issue #377 (this set).
- **Direction of vendoring.** The contract is changed here first. A future AWCMS consumer
  re-vendors it pinned by SHA-256; editing the vendored copy is drift. No AWCMS consumer exists
  yet: Not implemented yet (tracked in #384; the Control Center is implemented in `ahliweb/awcms`).
- Cross-host transport of these records is blocked until
  [#362](https://github.com/ahliweb/omes/issues/362) is closed with AWCMS verification, and trace
  continuity is tracked in [#356](https://github.com/ahliweb/omes/issues/356).

## Known limits

- A value that fits the allowed shape can still mislead (a crafted route label, a colliding
  pseudonym). The contracts bound shape, not truth.
- A pattern cannot prove a route segment is not an identifier that starts with a letter.
- The validator subset has no cross-field comparison, `format` or `not`: those rules live in the
  reference checker and in the `source.kind` and licence `anyOf` branches.
- Nothing here establishes that any host is protected or that any event was sanitised.
