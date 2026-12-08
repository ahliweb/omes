# OMES control jobs (issue #90)

> Status: implemented in this repository as `omes job` (`lib/omes/cmd/job.sh`,
> `lib/omes/py/jobs/`). This is the OMES-side half of the boundary defined
> in [docs/control-center-contracts.md](control-center-contracts.md) (#89):
> it validates, stores, approves, executes, and audits jobs. It does not
> implement a Control Center, an HTTP API, a transport, or a tenant
> database — see "What remains in awcms-one" below.

## 1. The job boundary

```text
   deployment.request (contracts/control-center/v1/deployment.request.schema.json)
             │
             ▼
   omes job submit --file request.json
     - schema validation (lib/omes/py/jobs/schema.py)
     - idempotency check (replay -> original job, audited)
     - tenant/target scope check (OMES_JOBS_TENANT_ID / OMES_JOBS_SERVER_ID)
             │
             ▼
        job record (queued)  <state-dir>/jobs/<job-id>.json, mode 0600
             │
             ▼
   omes job approve <id> --actor <id>     (destructive operations only,
             │                             or auto-approved per policy)
             ▼
        job record (approved)
             │
             ▼
   omes job run <id>
     - map operation -> fixed bin/omes argv (never a shell, never a
       request field)
     - execute with a bounded timeout
     - read-back verification (re-run the corresponding status/health
       command; timeout != success)
             │
             ▼
   succeeded | failed | rolled_back   (audited, evidence attached)
```

Every state transition is appended to `<state-dir>/jobs/audit.jsonl` as
one redacted, hash-chained JSON line (`lib/omes/py/jobs/audit.py`, the
same pattern as `lib/omes/py/content/reports.py`'s audit log).

## 2. Job store layout

```
<state-dir>/jobs/                  mode 0700
<state-dir>/jobs/<job-id>.json     one job record, mode 0600
<state-dir>/jobs/idempotency.json  idempotency_key -> job_id index, mode 0600
<state-dir>/jobs/audit.jsonl       append-only, hash-chained, mode 0600
```

`<state-dir>` is `lib/omes/core.sh`'s `omes_state_dir()` (root:
`/var/lib/omes`; user: `${XDG_STATE_HOME:-$HOME/.local/state}/omes`;
override: `OMES_STATE_DIR`). `lib/omes/py/jobs/paths.py` reimplements
this same resolution in Python (it does not shell out to read it,
per ADR-0012).

A job record's `job_id` is derived from a hash of its `idempotency_key`
plus a timestamp (`job-<sha256[:12]>-<UTC stamp>`), so a duplicate
request never overwrites the original file even before the idempotency
index is consulted.

## 3. State machine

```
queued -> approved -> running -> succeeded
                                -> failed  (-> running, if error.retryable
                                             and attempts < max_attempts:
                                             a bounded retry re-entry,
                                             not a generic reopening)
                                -> rolled_back  (operation == rollback only)
                                -> cancelled    (omes job cancel, only after the
                                                 executor is proven stopped, 7.2)
queued -> cancelled
queued -> expired
approved -> cancelled
approved -> expired
```

| From | To | Trigger |
|---|---|---|
| `queued` | `approved` | `omes job approve` (destructive ops), or automatically inside `omes job run` (non-destructive ops in `OMES_JOBS_AUTO_APPROVE`) |
| `queued` | `cancelled` | `omes job cancel` |
| `queued` | `expired` | `omes job expire`, `created_at` older than `OMES_JOBS_TTL_SECONDS` |
| `approved` | `running` | `omes job run` |
| `approved` | `cancelled` | `omes job cancel` |
| `approved` | `expired` | `omes job expire` |
| `running` | `succeeded` | operation executed and (if applicable) read-back confirmed the desired state |
| `running` | `failed` | operation failed (any classification), or read-back mismatched/timed out |
| `running` | `rolled_back` | operation was `rollback` AND read-back confirmed the desired state |
| `running` | `cancelled` | `omes job cancel`, only after the recorded executor was signalled and a later read of its identity proved it gone — see §7.2 |
| `running` | `succeeded` / `rolled_back` / `failed` | `omes job reconcile`, only for an orphaned `running` record (executor proven gone) — see §7.1; same targets as above, no new state |
| `failed` | `running` | `omes job run` called again, only when `error.retryable` is true and `attempts < max_attempts` (default 3) |

`succeeded`, `cancelled`, `expired`, and `rolled_back` are always
terminal. `failed` is terminal unless the failure was classified
retryable and attempts remain — see §6.

A `running` record whose executor has died is not left in `running`
forever: `omes job reconcile` (§7.1) moves it to a terminal state using only
the transitions `running -> succeeded | failed | rolled_back`. No new state
exists.

`omes job cancel` on a `running` job (issue #395, §7.2) is the one path to
`running -> cancelled`. It records the intent, stops only the recorded
executor and reports `cancelled` only after read-back proves it stopped;
otherwise the job stays `running` and the result is `failed` /
`outcome_unknown`. `store.cancel()` itself still rejects `running`: the
primitive is only for `queued`/`approved` jobs, where nothing executes.

## 4. Approval policy

Destructive operations — `restore`, `rollback`, `stop`, `configure` —
require `omes job approve <id> --actor <id>` before `run`. `configure` is
included conservatively: OMES cannot yet distinguish a benign
configuration change from an "uninstall-like" one, so every `configure`
job requires approval until that distinction exists.

`OMES_JOBS_AUTO_APPROVE` (default `preflight,status,health_resources,backup`) is an
explicit, documented allowlist of operation names `omes job run` may
auto-approve directly from `queued`. An operation in the destructive set
is **never** auto-approvable regardless of this variable's contents —
the allowlist can only widen which *non-destructive* operations skip an
explicit approval step, never bypass the destructive-operation gate.

Approving `restore` or `rollback` requires the job to already carry a
`backup_id` or `rollback_ref` (`store.approve()` raises
`ApprovalRequiredError` otherwise) — the wire contract
(`rollback.request.schema.json`) already requires `rollback_ref`; this is
belt-and-suspenders for `restore`, where a backup reference is optional
at the schema level but mandatory before OMES will actually approve
destroying/overwriting current state.

Every approval records the deciding `actor` in the audit log
(`lib/omes/py/jobs/audit.py`'s `append(event="approved", ...)`).

### 4.1 Policy decision envelopes (issue #358)

`store.submit()` records the decisions OMES itself makes as
`policy-decision` envelopes (`contracts/observability/v1/policy-decision.schema.json`,
produced by `lib/omes/py/jobs/decisions.py`) and composes them with the
existing pure composer (`observability.policy_decision.compose`) before a job
is queued. This is not a second policy engine: the allowlist, tenant resolver
and approval policy above remain the only sources of these facts.

| Policy id | Decision | Reason code |
|---|---|---|
| `omes.jobs.allowlist` | allow / deny | `OPERATION_ALLOWLISTED` / `OPERATION_NOT_ALLOWLISTED` |
| `omes.jobs.tenant_scope` | allow / deny | `TENANT_SCOPE_MATCH` / `TENANT_MISMATCH` / `TENANT_NOT_CONFIGURED` |
| `omes.jobs.approval` | allow / approval_required | `APPROVAL_NOT_REQUIRED` / `APPROVAL_REQUIRED_DESTRUCTIVE_OPERATION` / `APPROVAL_REQUIRED_NOT_AUTO_APPROVED` |

`approval_required` carries an opaque `approval_ref`
(`omes:job-approval/<digest>`) that points at the existing `omes job approve`
step. It is a reference only: OMES never creates or grants an approval here
and runs no approval inbox. The `AI_EGRESS_*` codes are reserved for egress
decisions and are never used.

Consumption: `submit(..., external_decisions=[...], required_authorities=(...))`
accepts decisions about the same tenant, correlation id and operation (for
example from a fake provider in tests). Any `deny` wins. `unavailable`, stale
or non-live evidence, a missing required authority, an invalid decision and a
mixed tenant, correlation or action all fail closed (`PolicyUnavailableError`
or `PolicyDeniedError`; nothing is written). An external decision claiming
authority `omes` is rejected. `allow` and `approval_required` queue the job
exactly as before; OMES's own denials still raise `TenantNotConfiguredError`,
`CrossTenantError` or `ValidationFailedError` (tenant messages unchanged). The
envelope `correlation_id` is the request's, prefixed `corr:` when shorter than
the envelope's 8-character minimum.

Evidence: a new job record has a bounded `policy` object (the composed
result's closed fields and the three OMES envelopes) and the `submitted`
audit line carries `detail.policy` (decision, reason code, policy id,
approval refs). No free text and no secrets.

Not implemented yet (tracked in #358): AWCMS and Hermes emitting the
envelope, a field in `deployment.request.schema.json` that carries an
external decision (it needs schema, fixtures and docs together), a re-check
at `omes job run` time, and Mission Control reading the composed result.

## 5. Operation → command table

`lib/omes/py/jobs/runner.py`'s `build_argv()` is the **only** place a
job's operation becomes an actual `bin/omes` invocation. It is a Python
literal mapping, never built from request fields:

| Operation | `bin/omes` argv | Read-back after execution |
|---|---|---|
| `preflight` | `check --json` | none (read-only) |
| `status` | `status --json` | none (read-only) |
| `health_resources` | `health resources --json` | none (read-only; issue #404) |
| `backup` | `backup --json --yes` | `status --json` |
| `restore` | `restore --json --yes [--from <backup_id>]` | `status --json` |
| `rollback` | `restore --json --yes --from <rollback_ref>` | `status --json` |
| `install`, `configure`, `update`, `start`, `stop`, `restart` | **not_implemented** (typed failure, no shell fallback) | n/a |

`rollback` reuses `omes restore --from <timestamp>` because that already
**is** this repository's rollback mechanism (docs/rollback.md); there is
no separate `omes rollback` verb to invent, and inventing a parallel path
to the same backup/restore engine would be the kind of duplicated
authority AGENTS.md §2 warns against.

`install`, `configure`, `update`, `start`, `stop`, and `restart` have no
existing `bin/omes` command that targets a remote/logical deployment the
way a Control Center would mean them (as opposed to, say, `configure`
meaning "edit a module's local config", which is not what this contract
models). Per issue #90's instruction, these are implemented as a typed
`not_implemented` failure — `error.code == "not_implemented"`,
`retryable: false` — **never** as an arbitrary shell command standing in
for the missing verb.

## 6. Retry classification

`runner._run_argv()` classifies every execution outcome:

| Outcome | `error.code` | `retryable` |
|---|---|---|
| Subprocess exceeded `OMES_JOBS_TIMEOUT_SECONDS` | `timeout` | `true` |
| `bin/omes` not found / OS-level exec failure | `environment_error` | `false` |
| `bin/omes` exited `8` (network required but unavailable, docs/cli.md) | `transport_error` | `true` |
| `bin/omes` exited any other non-zero code | `operation_failed` | `false` |
| Read-back did not confirm desired state | `reconciliation_mismatch` | `false` |
| Operation has no command mapping | `not_implemented` | `false` |
| Orphaned `running` job whose read-back mismatched (`omes job reconcile`, §7.1) | `reconciliation_mismatch` | `false` |
| Orphaned `running` job whose outcome could not be verified (`omes job reconcile`, §7.1) | `outcome_unknown` | `false` |

A retryable failure may be retried by calling `omes job run <id>` again
while `attempts < max_attempts` (default 3, `store.DEFAULT_MAX_ATTEMPTS`).
A non-retryable failure is terminal; `run` raises `InvalidTransitionError`
if called again.

## 7. Read-back verification and reconciliation

For any operation with a read-back command (`backup`, `restore`,
`rollback`), `runner.run()` re-runs that command after execution and
validates the result (`_compare_desired_observed()`):

- a timed-out read-back is **never** treated as success;
- a read-back reporting `ok: false` is treated as a mismatch;
- when the backend supplies both `desired` and `observed` objects, they must
  match exactly; an incomplete pair or mismatch is rejected;
- legacy status output that supplies only `ok: true` remains supported for
  backwards compatibility;
- a mismatch reports `failed` with `error.code ==
  "reconciliation_mismatch"` and both the execute and read-back evidence
  attached under `record["evidence"]`, so an operator/Control Center can
  see exactly what was observed rather than only "it failed";
- `rollback` only reaches the terminal `rolled_back` state when its
  read-back confirms success — a `rollback` job whose read-back
  mismatches reports `failed`, never a false `rolled_back`.

### 7.1 Orphaned `running` jobs (issue #271)

`runner.run()` persists `running` before it executes the operation. If the
`omes job run` process then dies (crash, `kill -9`, OOM, reboot), nothing else
would ever move the record. `omes job reconcile` closes that gap without
adding a state, a scheduler or a daemon. Status: **Implemented**
(`lib/omes/py/jobs/identity.py`, `lib/omes/py/jobs/reconcile.py`).

**Executor identity (replaces a lease or heartbeat).** When a job enters
`running` the runner records, on the job record:

```json
"runner": {"pid": 4242, "boot_id": "<kernel boot id or null>",
           "started_at": "2026-10-03T00:00:00Z", "pid_start_ticks": 1234567}
```

`boot_id` comes from `/proc/sys/kernel/random/boot_id` (`null` if
unreadable); `pid_start_ticks` is the process start time from
`/proc/<pid>/stat` (`null` if unreadable) and exists only so a recycled pid is
not mistaken for the original runner. `runner` is internal to the local job
record: it is not part of `job-status.response` (whose `additionalProperties`
is `false`; its `state` enum is unchanged), is not in `omes job list --json`
summaries, and is never sent to the Control Center. `omes job status --json`
prints the raw local record, which already carries non-wire fields such as
`attempts` and `history`, so it now includes `runner` too.

**Orphan detection (`reconcile.assess`)** is deterministic and conservative:
if an orphan cannot be proven, the job is left alone.

| Evidence | Verdict |
|---|---|
| Recorded `boot_id` differs from the current one (both known) | orphan (`boot_id_changed`): the host rebooted |
| Recorded pid does not exist (`os.kill(pid, 0)` raises `ProcessLookupError`) | orphan (`pid_not_alive`) |
| Pid exists but its start time differs from `pid_start_ticks` | orphan (`pid_reused`): not this job's runner |
| Pid exists and start time matches or cannot be compared | **not** orphaned (`runner_alive`) |
| Liveness cannot be determined (other `OSError`) | **not** orphaned (`indeterminate`) |
| No usable `runner` (record written before #271) | orphan candidate (`legacy_record_stale`) only if `updated_at` is older than `OMES_JOBS_ORPHAN_LEGACY_SECONDS` (default `3600`); otherwise **not** orphaned |

A process that is gone cannot write to the record, so a proven orphan's own
runner cannot overwrite a reconciliation; a live runner is never touched.
The verdict is only as fresh as the record it was computed from, so
`reconcile_job` does not trust the batch snapshot: it re-reads the record from
disk before assessing it and returns `unchanged` with reason
`no_longer_running` if the state is no longer `running`; it then runs the
read-back (which may take up to `OMES_JOBS_TIMEOUT_SECONDS`) and re-reads the
record once more immediately before writing. If the on-disk state is no longer
`running`, or its `runner` identity differs from the one that was assessed
(for example a retry started a new run), nothing is written and no audit
entry is appended, so a terminal state saved by the real runner (or by a
concurrent `omes job reconcile`) is never overwritten. The transition is
applied to that freshly loaded record. This is a re-check, not a lock: the job
store has no file locking, so a save landing in the short interval between the
final re-read and the write is not excluded.

**Reconciliation (`omes job reconcile [--job <id>]`).** For every orphaned
`running` job the operation's existing read-back command is re-run
(`runner.readback_argv()`, the same `status --json` used after `backup`,
`restore` and `rollback`) and only what it proves is reported:

| Read-back result | Terminal state | `error` |
|---|---|---|
| Complete `desired`/`observed` pair, equal | `succeeded` (`rolled_back` for a `rollback` job, as in a normal run), `evidence.readback` attached, history note `reconciled after orphaned run` | `null` |
| Pair present and unequal, or `ok: false` | `failed` | `reconciliation_mismatch`, `retryable: false` |
| Read-back unavailable, unsupported (`preflight`/`status`/unmapped operations have no read-back), timed out, failed to execute, unparseable, or without a complete `desired`/`observed` pair | `failed` | `outcome_unknown`, `retryable: false`, message ends `manual review required` |

Reconciliation is deliberately **stricter** than a normal run: after a normal
run an exit code of 0 plus a bare `ok: true` status is accepted (§7), but for
an orphan there is no exit code and no proof the mutation ever finished, so a
bare `ok: true` cannot prove anything about this job and yields
`outcome_unknown`. A job is never reported `succeeded` without read-back
evidence, and time passing is never evidence. A reconciled `failed` job is
not retryable: an operator resubmits (new idempotency key) after reviewing it.

Every reconciled job transitions via `store.apply_transition()`, is saved
with `evidence.reconciliation` (orphan reason, classification, previous
runner identity), and appends one hash-chained `reconciled_orphan` audit
entry (`from: running`). Reconciliation is idempotent: a second run finds no
`running` job, executes no command, writes nothing and appends no audit
entry.

Tenant scope is default-deny and identical to `submit` (issue #318, see §9).
`reconcile` resolves the local tenant through the same
`store.resolve_local_tenant()` as `store.submit()`, **before** it loads or
lists any job. If no local tenant is configured (`OMES_JOBS_TENANT_ID` unset
or empty, and no enrolled tenant passed by an in-process caller), both the
batch run and `--job <id>` raise `TenantNotConfiguredError`, and
`omes job reconcile` exits 1 with `{"error": "tenant_not_configured",
"reason": ...}` under `--json` (the reason on stderr otherwise). Nothing is
read back, written, transitioned or audited, and `--job` does not reveal
whether the id exists (the tenant check comes first). Before #318 an unset
`OMES_JOBS_TENANT_ID` made a batch run reconcile every `running` job of every
tenant. With a tenant configured, a batch run skips (and counts in
`skipped_out_of_scope`) any job whose `tenant_id` differs, and `--job <id>` on
such a job is refused with `{"error": "cross_tenant_rejected", ...}` and
exit 1; a record with a missing `tenant_id` never matches.
`OMES_JOBS_SERVER_ID` stays optional and, when set, applies the same
skip/refuse rule to `target.server_id`.

### 7.2 Confirmed cancellation of a `running` job (issue #395)

Status: **Implemented** (`lib/omes/py/jobs/cancel.py`, the cancellation
support in `lib/omes/py/jobs/runner.py`). Out of scope: cancelling a Hermes
agent run (Hermes-owned) and any AWCMS screen for it.

`omes job cancel <job-id> --actor <id> [--json]` dispatches on the job's state:
`queued`/`approved` jobs are cancelled exactly as before (nothing executes);
a `running` job goes through `cancel.cancel_running()`. The principle is the
one reconcile uses: **intent is not a stop, and a signal is not a stop.**

**Identity.** The executor is the process recorded by `runner.run()` as
`record["runner"]` (§7.1): `pid`, `boot_id`, `pid_start_ticks`, plus
`cancel_support` (new in #395, see below). `cancel` signals that one process,
and only while all of this still holds at the moment of signalling:

1. the record carries a complete identity: `pid > 1`, a boot id and a start
   time (a record written before start times were recorded is never
   signalled);
2. the current boot id equals the recorded one;
3. the pid is not this process, its parent or any ancestor of it (read from
   `/proc/<pid>/stat`), and never `0`, `1` or a negative number: only a
   positive pid is ever passed to the kernel, never a process group;
4. the process exists, is not a zombie, and the start time in
   `/proc/<pid>/stat` field 22 equals `pid_start_ticks`;
5. the executor declared `cancel_support >= 1` (it stops its own child on
   SIGTERM; an older runner would die on SIGTERM and orphan the command it
   started, so it is never signalled).

Delivery is TOCTOU-safe: a pidfd is opened first, then the boot id and start
time are read again, and the signal goes through the pidfd
(`signal.pidfd_send_signal`), which names that exact process and cannot hit a
recycled pid. If the process died and its pid was reused in between, the start
times differ and nothing is sent. There is no `os.kill` fallback: without pidfd
support nothing is signalled. The signal is always **SIGTERM**. There is
**no SIGKILL escalation against the executor**; the conservative default is to
report `outcome_unknown` instead (decision recorded in #395). Identity is
re-read after the signal, never inferred from the signal call succeeding.

**What the executor does on SIGTERM.** While `runner.run()` executes a job,
SIGTERM does not mean "die now". The handler (installed before the record is
saved as `running`, restored afterwards, main thread only) only sets a flag; the
runner then sends SIGTERM to **its own direct child** (the `bin/omes` command it
spawned, never a pid read from a record and never a process group), escalates to
SIGKILL against that same child after `CHILD_TERM_GRACE_SECONDS` (5 s), and
raises `RunCancelledError` **without writing the record**. `omes job run` prints
that the run was stopped and exits 1; `omes worker poll` reports the run as
failed to the Control Center. Grandchildren spawned by `bin/omes` itself are not
signalled (see "Remaining gaps").

**State machine of `cancel_running()`** (the record only changes state on the
`cancelled` edge; every other edge leaves it `running`, except step 4 where
reconciliation decides):

| Step | Condition | Result |
|---|---|---|
| 1 | Tenant scope (default-deny, same resolver as `submit`/`reconcile`, §9) | `tenant_not_configured` / `cross_tenant_rejected`, exit 1, nothing read back, written or audited; a non-`running` job is `InvalidTransitionError` |
| 2 | Intent | `cancellation = {status: "requested", requested_at, requested_by, signal}` saved and audited (`cancel_requested`) **before** anything is signalled |
| 3 | Identity unverifiable (rules 1-5 above, unreadable `/proc`, protected pid, unsupported pidfd, signal denied) | no signal; `cancellation.status = "refused"`, audit `cancel_refused`; result `failed` / `outcome_unknown`, not retryable; record stays `running` |
| 4 | Executor already gone (boot id changed, pid absent, pid reused, zombie) | nothing was stopped, so **not** reported `cancelled` (the operation may have completed): `cancellation.status = "executor_already_gone"` and the existing §7.1 read-back reconciliation decides (`succeeded` / `failed` + `reconciliation_mismatch` or `outcome_unknown`); result `reconciled` |
| 5 | Executor alive, identity matches exactly | verified SIGTERM; `cancellation.status = "signalled"`, audit `cancel_signal_sent` |
| 6 | Bounded wait (`OMES_JOBS_CANCEL_WAIT_SECONDS`, default 30, max 300) re-reading identity every 0.2 s; stops as soon as the executor is proven gone | proven gone: re-read the record, and if still `running` under the same runner, `running -> cancelled` (`cancelled` audit entry, `cancellation.status = "stopped"`, `verified_by`, `verified_at`, `partial_effects_possible`, `previous_runner`); a record that moved on meanwhile is returned `unchanged`, never overwritten. Still alive at the deadline: `cancellation.status = "stop_unconfirmed"`, audit `cancel_not_confirmed`; result `failed` / `outcome_unknown`, retryable (run `omes job cancel` again); record stays `running` |

A timeout is never success, the passage of time is never evidence, and a
process that may still be executing is never recorded as terminal.
`cancelled` means **the executor stopped**, not that the host is unchanged: for
an operation that mutates (`backup`, `restore`, `rollback`; the ones with a
read-back command) `cancellation.partial_effects_possible` is `true` and an
operator reviews the result with `omes status` (and, if needed, `omes restore`
from a backup), exactly as for an orphan reconciled to `outcome_unknown`.

**Exit codes and output.** Exit 0 only when the job is `cancelled` after a
verified stop; exit 1 for every other outcome (not proven stopped, executor
already gone and reconciled, job moved on, tenant refusal). With `--json`,
stdout is `{"job_id", "outcome": "cancelled" | "failed" | "reconciled" |
"unchanged", "state", "reason", "error", "cancellation"}`; `error` is
`{"code": "outcome_unknown", "message", "retryable"}` when the stop was not
proven. The executor's pid and boot id are not echoed in the result (they stay
in the local record and the audit entry). Tenant scope applies to the
`running` path only; cancelling a `queued`/`approved` job keeps its existing
behavior.

**Interaction with `omes job reconcile`.** A `requested` or `signalled`
cancellation younger than `OMES_JOBS_CANCEL_WAIT_SECONDS + 60` s is
"in progress": reconcile leaves that record alone (`cancellation_in_progress`)
so the two cannot race for it. A stale intent (the cancelling process died)
stops counting after that window and reconcile then resolves the record
normally. This is a re-check, not a lock (the store has no file locking, §7.1):
a write landing between a re-read and a save is not excluded.

**Remaining gaps.** Cancelling stops the runner and its direct child only;
grandchildren that `bin/omes` itself spawned are not signalled and may finish
the mutation (hence `partial_effects_possible`). A job whose runner was started
before #395 has no `cancel_support` and is never signalled: it reports
`outcome_unknown` and is left to `omes job reconcile` once it ends.

### 7.3 Automatic reconcile: opt-in systemd user timer (issue #395)

Status: **Implemented**, **off by default**
(`modules/job-reconcile-timer/module.sh`). Nothing in a profile installs it
(`MODULE_PROFILES` is empty), no daemon or boot hook ships with OMES, and
`omes install` of any profile leaves it absent. It only ever runs
`omes job reconcile` (§7.1): it never runs, cancels or signals a job.

Opt in (user scope, no root, no `sudo`):

```bash
OMES_JOBS_TENANT_ID=<tenant> omes install --module job-reconcile-timer --dry-run
OMES_JOBS_TENANT_ID=<tenant> omes install --module job-reconcile-timer
```

| Variable | Default | Meaning |
|---|---|---|
| `OMES_JOBS_TENANT_ID` | none, **required** | Written to `~/.config/omes/job-reconcile.env` (mode 0600). Reconcile is tenant-scoped and default-deny (#318), so the module refuses to install a timer that would refuse on every run. |
| `OMES_JOBS_SERVER_ID` | unset | Optional, written to the same file. |
| `OMES_STATE_DIR` | unset | If set when installing, written so the unit reads the same job store as your shell. |
| `OMES_JOB_RECONCILE_INTERVAL_MIN` | `15` | Minutes between runs, integer 5-1440. The cadence is deliberately conservative: reconcile is cheap, but it re-runs a read-back for each provable orphan. |

What it manages, all under the invoking user's home, each carrying a marker
line `# Managed by OMES (module job-reconcile-timer, issue #395)...`:

- `~/.config/systemd/user/omes-job-reconcile.service` (`Type=oneshot`,
  `ExecStart=<OMES_ROOT>/bin/omes job reconcile --actor omes-job-reconcile-timer`,
  `NoNewPrivileges=yes`, `PrivateTmp=yes`, `TimeoutStartSec=15min`);
- `~/.config/systemd/user/omes-job-reconcile.timer`
  (`OnBootSec=5min` doubles as the boot hook, then `OnUnitInactiveSec=<interval>min`);
- `~/.config/omes/job-reconcile.env`.

`module_check` is read-only and refuses to continue when the tenant or any value
is invalid or when a same-named file without the marker exists. `module_apply` is
idempotent: it rewrites a file only when its content differs, reloads systemd
only after a change, and enables the timer only if it is not already enabled and
active. `module_verify` checks the three files and that the timer is enabled and
active. A user timer only fires while the user has a session; the module does
not enable lingering (on a headless host that stays an operator decision,
`loginctl enable-linger <user>`).

**Rollback (documented and tested with shims).** Either run the module's
rollback (`omes uninstall --module job-reconcile-timer`, add `--dry-run` to preview) or by hand:

```bash
systemctl --user disable --now omes-job-reconcile.timer
rm -f ~/.config/systemd/user/omes-job-reconcile.timer \
      ~/.config/systemd/user/omes-job-reconcile.service \
      ~/.config/omes/job-reconcile.env
systemctl --user daemon-reload
```

The module's rollback disables the timer and removes only files that still carry
the OMES marker (a same-named file you wrote is left in place with a warning).
It never touches the job store, job records or the audit log, signals nothing,
and lets a reconcile run already in progress finish. Reconciling manually with
`omes job reconcile` keeps working with or without the timer.

## 8. Idempotency and audit

- Every request must carry `idempotency_key` (enforced by the
  `deployment.request` schema, #89). `store.submit()` looks the key up in
  `<state-dir>/jobs/idempotency.json` before creating anything; a hit
  returns the original job record unchanged and appends a `replayed`
  audit entry — the operation is never executed twice for the same key.
- Every transition (`submitted`, `replayed`, `approved`, `run_started`,
  `succeeded`, `failed`, `rolled_back`, `cancelled`, `expired`,
  `reconciled_orphan`, and for a running-job cancellation, §7.2, also
  `cancel_requested`, `cancel_signal_sent`, `cancel_refused` and
  `cancel_not_confirmed`) is
  appended to `audit.jsonl` as one hash-chained line
  (`entry["line_hash"] = sha256(json.dumps(entry_without_hash,
  sort_keys=True) + prev_hash)`), so any rewrite of an earlier line is
  detectable by recomputing the chain (`audit.verify_chain()`).
- Every audit entry and every captured command-output tail is passed
  through `audit.redact_structure()`/`audit.capped_redacted_tail()`
  before being written: any field whose name matches
  `token|password|secret|credential|api_key|passphrase|cookie`
  (case-insensitive) is replaced with `[REDACTED]`, and command output is
  capped to the last 4096 characters (a failure reason is usually at the
  end, not the beginning) with the same redaction applied.

### 8.1 Correlation and trace IDs (issue #356)

Evidence, not authority (ADR-0032): these identifiers line up what AWCMS asked
for, what the job store recorded and what the worker reported. They are never
read by the operation allowlist, approval policy, tenant check or argv builder,
and grant nothing. They are opaque tokens with a pattern and a length bound; they
never carry free text or secrets, and a malformed value is rejected, never
sanitised, truncated or echoed back.

| Field | Shape | Origin |
| --- | --- | --- |
| `correlation_id` | `^[A-Za-z0-9_.:-]{1,128}$`, required | Caller (AWCMS). Flows unchanged. |
| `causation_id` | `^[A-Za-z0-9_.:-]{8,128}$`, optional | Caller only (the `event_id` that caused the job). Never generated: absent means a root job. |
| `trace_id` | W3C trace-id, 32 lowercase hex, not all zero, optional | Caller, else generated locally. |
| `span_id` | W3C span-id, 16 lowercase hex, not all zero, optional | Caller, else generated locally. |

- **Contracts.** `causation_id`, `trace_id` and `span_id` are optional, additive
  properties on `operation-request`, `deployment.request`,
  `worker-poll.response` (`job`), `worker-result.request` and
  `job-status.response`; the last two also carry optional `generated_ids`
  (`trace_id` and/or `span_id`) naming the IDs OMES generated locally. No required
  field changed, no command, shell or argv key was added, and every existing
  fixture still validates.
- **Submit.** `store.submit()` validates the IDs before anything is written
  (`InvalidCorrelationError`; `omes job submit --json` reports
  `invalid_correlation_id`). Supplied `trace_id`/`span_id` are stored unchanged;
  missing ones are generated and listed in the record's `generated_ids`. An
  idempotent replay returns the original record and its original IDs.
- **Audit.** Every job audit line carries `correlation_id` and, when present,
  `causation_id`, `trace_id` and `span_id` as top-level fields. The hash chain
  covers them. Records written before #356 simply lack the optional ones.
- **Worker.** `poll_and_dispatch_once()` forwards the caller's IDs into the local
  submit and echoes `correlation_id`, `causation_id`, `trace_id`, `span_id` and
  `generated_ids` in the `worker-result.request`. A malformed ID in a poll
  response fails the poll-response contract check, so nothing is stored or
  executed. A job that is rejected locally (wrong tenant, unsupported operation)
  echoes only the IDs the caller supplied; nothing is generated for it.
- **Envelopes.** `jobs.correlation.envelopes_for_job(record)` is a pure,
  rebuildable projection of a job record's state history into
  `contracts/observability/v1/correlation-envelope` events (`source_authority`
  `omes`, `classification` `INTERNAL`, `redaction_state` `none_required`). The
  `event_id` is `<job_id>.<index>`, so re-projecting yields identical events and
  `observability.envelope.reduce_events()` dedupes and orders them regardless of
  delivery order. Each event's `causation_id` is the previous event, the first
  one's is the job's caller-supplied `causation_id`. Envelopes carry identifiers
  and closed enums only: no parameters, output, error text or actor. If an
  identifier cannot be expressed in the envelope contract (for example a
  `correlation_id` shorter than the envelope's 8-character minimum) the projection
  raises `CorrelationError` rather than rewriting it. Nothing persists envelopes
  and no CLI command emits them.
- **OpenTelemetry: deferred.** The IDs are W3C Trace Context shaped so a later
  exporter can use them, but OMES adds no OpenTelemetry SDK, exporter or
  collector. Revisit when an operator actually runs a collector.
- Not implemented yet (tracked in #356): an envelope store or `omes job`
  subcommand that emits envelopes, producers other than the job record, the AWCMS
  side (it must re-vendor the changed contracts), and propagation across the
  Hermes delegation and ACP boundaries (only where upstream exposes IDs).

## 9. Tenant and target scope

`OMES_JOBS_TENANT_ID` names the tenant this OMES instance is enrolled
under. The check is default-deny (issue #279):

- If it is unset (or empty), `store.submit()` raises
  `TenantNotConfiguredError` and `omes job submit` refuses **every**
  request, emitting `{"error": "tenant_not_configured", "reason": ...}`
  with `--json` and exiting 1 — there is no implicit "any tenant is fine"
  default. Hosts that previously submitted jobs without the variable must
  now set it.
- If it is set, a request whose `tenant_id` does not match is rejected as
  `CrossTenantError` (`{"error": "cross_tenant_rejected", ...}`).
  `TenantNotConfiguredError` subclasses `CrossTenantError`, so any
  handler of the latter stays fail-closed.

Both rejections happen before the idempotency lookup and before anything
is written: no job record, idempotency index entry, or audit line is
created. The rejection itself is therefore not written to the job audit
log (there is no job to attach it to) — a Control Center-side audit of
the rejected call is the Control Center's own responsibility (see "What
remains in awcms-one").

The pull worker (`omes worker`, issue #192) does not read
`OMES_JOBS_TENANT_ID`: it passes the tenant it was enrolled under
(`omes worker enroll --tenant`, stored in its credentials) to
`store.submit(enrolled_tenant_id=...)`, so the local check is against the
enrolled tenant and works on hosts without the variable.

**Worker key and request signing (issue #362, ADR-0027).** `omes worker enroll`
generates a real Ed25519 key locally with the OpenSSL 3 command line (no Python
crypto dependency), keeps the private key in its own mode `0600` file
`$OMES_STATE_DIR/worker/worker_ed25519.key` (never in `credentials.json`, and not
included in any OMES backup) and sends the raw public key plus a
`challenge_signature` over a versioned string that binds the enrollment challenge,
tenant, server and public key. Every poll, result and
heartbeat request is signed (`X-OMES-Worker-Id`, `X-OMES-Timestamp`,
`X-OMES-Nonce`, `X-OMES-Signature`; the canonical string is specified in
[contracts/README.md](../contracts/README.md)); a request that cannot be signed is
never sent. Enrollment fails closed when OpenSSL is missing or lacks Ed25519.
Credentials from before #362 held a fabricated key and are refused with a
re-enrollment message, not migrated.

**Key rotation and local revocation (issue #362, ADR-0027 section 7).**
`omes worker rotate-key [--json] [--dry-run]` generates a new Ed25519 key in a new
`0600` file next to the current one (`worker_ed25519.key.next`, same `0700` directory,
in no backup) and sends one `OMES-WORKER-ROTATE-V1` request to the allowlisted
endpoint `POST /api/v1/worker/rotate-key`. The request binds the worker id, tenant,
server, old key id, new public key, idempotency key, correlation id, nonce and
timestamp, and is signed by the **old** key (continuity) **and** the **new** key
(possession). Rotation is a worker transport request, not a job operation: the
safe-operation allowlist and `operation-request.schema.json` are unchanged, and the
worker talks to a closed set of six endpoint paths. State machine, persisted in
`worker/rotation.json` (`0600`, ids and outcome codes only, no key material):

| State | Meaning | Keys on disk | Next |
|---|---|---|---|
| (none) | no rotation in flight | active key | `rotate-key` prepares |
| `prepared` | new key generated, attempt not finished | active + `.next` | a crash mid-send is treated as unknown on resume |
| `outcome_unknown` | timeout, 5xx, 408/429, unverifiable or mismatching answer, or a rejection of a retry | active + `.next` (both kept) | run `rotate-key` again |
| `server_confirmed` | verified `rotated`/`already_rotated`; local switch not finished | active + `.next` | rolled **forward** only, with no network request; `poll`/`heartbeat` finish it first |
| (done) | credentials, key file and public key agree on the new key | new key only; the old key file is unlinked (not a secure erase) | `omes worker heartbeat` confirms with the server |

The switch happens only after a schema-valid success response whose echoed ids match
this request; a timeout or accepted-but-unverified answer is never success. Both keys
are kept on an unknown outcome and the CLI reports `outcome_unknown` (exit 8). Retry and
reconcile path: run `omes worker rotate-key` again. It resumes with the same new key and
the same idempotency key but a fresh nonce and timestamp; a Control Center that already
applied the first attempt answers `already_rotated` and the worker finishes the local
switch. A rejection that arrives after an earlier unknown attempt is itself treated as
unknown, because the earlier attempt may have been applied; if a pending rotation can
no longer be resumed (for example its key file is gone) the way out is a fresh
`omes worker enroll`, which also clears the pending rotation. A rejection on the
first attempt discards the new key and leaves the old key unchanged. Each step appends
hash-chained evidence (`worker_key_rotation_*`, key ids and outcome codes only) to
`jobs/audit.jsonl`, and `--dry-run` signs a request with a throwaway new key and
validates it against `worker-rotate-key.request` without writing or sending anything.

`omes worker revoke-key [--json] [--dry-run] [--reason ...] [--no-notify]` revokes the
current key on this host **first**: a `0600` marker `worker_ed25519.key.revoked` makes
`worker_signing.sign_bytes` refuse to sign (poll, result, heartbeat and rotation all
fail, nothing is sent), a pending rotation is discarded, and re-enrollment is required
(`omes worker enroll` clears the marker). The Control Center is then told with an
`OMES-WORKER-REVOKE-V1` notice signed by the revoked key at
`POST /api/v1/worker/revoke-key`. If it is offline, rejects, or answers something
unverifiable, the host stays revoked and the result says so
(`server_notified: false`, exit 8, or 1 for an explicit rejection); re-running the
command resends the notice with the same idempotency key. See
[cli.md section 4.17](cli.md#417-control-center-pull-worker-omes-worker) for the
interface and the `--json` shape.

**Not implemented yet (tracked in #362):** the Control Center verifying the proof of
possession, request signatures, rotation and revocation requests, nonce replay and
clock skew, its key registry update and `already_rotated`/idempotent answers (the
fake verifier in `tests/py/jobs/test_worker_keys.py` is a reference only), response
signing, and the AWCMS re-vendor of the four new contracts.

**Effective-tenant precedence (`store.resolve_local_tenant()`).** There is
one resolver, used by `store.submit()` and by orphan reconciliation
(`store.assert_record_in_local_scope()` / `reconcile.reconcile()`, issue #318):

1. `enrolled_tenant_id`, when the caller supplies a non-empty one, **wins**
   over the environment: if both are set and differ, the enrolled tenant is
   the one enforced and `OMES_JOBS_TENANT_ID` is ignored;
2. otherwise `OMES_JOBS_TENANT_ID` (an empty string counts as unset);
3. otherwise `TenantNotConfiguredError` (default-deny), never "any tenant".

`omes job submit` and `omes job reconcile` run in the operator's shell and
pass no enrolled tenant, so for them the effective tenant is
`OMES_JOBS_TENANT_ID` alone. The `enrolled_tenant_id` keyword is used by the
pull worker for `submit` and is accepted by `reconcile.reconcile()` for
in-process callers that hold enrolled credentials; the CLI has no flag for it.

`OMES_JOBS_SERVER_ID` stays optional: if set, it applies the same
mismatch check to `target.server_id`; if unset, the target server is not
checked.

## 10. What remains in awcms-one

This repository ships:

- the versioned wire contract (#89, `contracts/control-center/v1/`);
- the local, stdlib-only job store, state machine, approval gate,
  execution mapping, retry classification, read-back reconciliation, and
  hash-chained audit log (`lib/omes/py/jobs/`);
- the `omes job` CLI as the only way to drive any of the above.

It does **not** ship, and issue #90 does not require it to ship:

- an HTTP/API server, or any network listener;
- a tenant database, RBAC/ABAC, or multi-tenant identity;
- a transport connecting a Control Center process to this CLI — implemented as an outbound-only pull-worker client via `omes worker` / `lib/omes/py/jobs/worker.py` (issue #192, ADR-0027);
- a UI, approval workflow beyond the CLI actor string, or notification
  system;
- `install`/`configure`/`update`/`start`/`stop`/`restart` execution
  against a target deployment — these remain `not_implemented` until a
  concrete deployment target abstraction exists (tracked by the
  agent-deployment work, issue #87, and any future OMES issue that adds
  them, not by #90).

Per AGENTS.md §4 and the issue-#90 acceptance criteria: everything listed
as implemented above is genuinely implemented and tested in this
repository (see `tests/py/jobs/`); everything in this section is
explicitly left for `awcms-one` or a future issue, not silently assumed.

## 11. Related documents

- [docs/control-center-contracts.md](control-center-contracts.md) (#89) — the wire contract `omes job submit` validates against.
- [docs/control-center-threat-model.md](control-center-threat-model.md) (#89) — STRIDE analysis referencing this design throughout its mitigation column.
- [docs/rollback.md](rollback.md) — the `omes restore` mechanism `rollback`/`restore` operations reuse.
- [docs/security.md](security.md), [docs/threat-model.md](threat-model.md) — the rows this document's controls are cross-referenced from.
