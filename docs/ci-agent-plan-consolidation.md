# CI and agent plan consolidation (issue #463)

> Status: audit and status register, documentation only. Audited 2026-12-12
> against `main` at `89e02e8`. Nothing here implements a new capability; an item
> that has not been run is `NOT_RUN`, never "verified". Tracker:
> [#463](https://github.com/ahliweb/omes/issues/463).

## 1. Purpose and scope

Several documents describe parts of the same story: how agents are deployed,
how control jobs run, how CI gates a change and how an optional external
provider might take part. This register states, per topic, which document owns
it, what is implemented with evidence, what is only designed, and which
statements were found stale or duplicated. It adds no mechanism and makes no
decision; the owner decides anything marked "decision needed".

```mermaid
flowchart LR
    Roadmap[agent-orchestration-roadmap.md] --> Agent[omes agent: systemd and compose]
    Roadmap --> Coolify[coolify-adapter.md]
    Roadmap --> CC[control-center-and-integrations.md]
    CC --> Jobs[jobs.md: omes job]
    Coolify -.->|not wired yet| Jobs
    CI[ci.md: ci-local.sh and security leg] --> Release[release gate: scripts/release.sh]
    Jobs -.->|candidate evidence model, #463| Release
```

The diagram shows the owning documents and the two links that are still only
candidates: Coolify to `omes job`, and job evidence to the release gate.

## 2. Ownership map (one owner per topic)

| Topic | Owning document | Evidence it is implemented |
|---|---|---|
| Staged agent backends and boundary | [agent-orchestration-roadmap.md](agent-orchestration-roadmap.md) | See section 3 |
| Agent lifecycle commands and manifest | [agent-deployment.md](agent-deployment.md) | `lib/omes/py/agent/`, `contracts/agent/v1/`, `tests/py/agent/` |
| Control job state machine, approval, operation table | [jobs.md](jobs.md) | `lib/omes/py/jobs/` |
| Per-PR check, workflows, security leg | [ci.md](ci.md), [ADR-0034](adr/0034-local-ci-as-the-per-pr-check.md) | `scripts/ci-local.sh`, `.github/workflows/` |
| Release gate on SHA-bound evidence | [ci.md](ci.md) section 8 | `scripts/release.sh`, `scripts/release-ci-gate.py` |
| Optional Coolify adapter | [coolify-adapter.md](coolify-adapter.md) | `contracts/coolify/v1/`, `lib/omes/py/coolify/` (fake provider) |
| Control Center and provider sequence | [control-center-and-integrations.md](control-center-and-integrations.md), [ADR-0011](adr/0011-control-center-and-provider-boundaries.md) | `contracts/control-center/v1/` |

Rule for future edits: add to the owning document and link from the others;
do not restate another document's contract.

## 3. Status register

"Evidence" is a path or command that anyone can check in the repository. A
row with no run evidence is `NOT_RUN`.

| Item | Claimed in | Verified state on `main` | Run evidence |
|---|---|---|---|
| `omes agent` CLI, systemd backend (#87) | roadmap 2.1, agent-deployment | Code and tests present (`lib/omes/py/agent/`, `tests/py/agent/`) | Unit tests exist; VM run on Ubuntu Server 24.04: `NOT_RUN` |
| Rootless Compose backend (#96) | roadmap 2.2 | Schema accepts `spec.backend: compose`; code and tests present | Real rootless Docker daemon: `NOT_RUN` |
| Coolify contracts and fake provider (#97) | roadmap 2.3, coolify-adapter | `contracts/coolify/v1/`, `lib/omes/py/coolify/`, `tests/py/coolify/` | Live Coolify instance: `NOT_RUN` |
| `spec.backend: coolify` in agent manifest | roadmap 2.3 | Not present in `contracts/agent/v1/agent-deployment.schema.json` | `NOT_RUN` (not started) |
| Coolify dispatch from `omes job` | coolify-adapter 7 | Not present in the `build_argv()` operation table | `NOT_RUN` (not started) |
| `omes job` submit, approve, run, cancel, reconcile | jobs.md | Implemented (`lib/omes/py/jobs/`, `tests/py/jobs/`) | Unit tests; behavior on a real host: see jobs.md |
| `install`, `configure`, `update`, `start`, `stop`, `restart` as job operations | jobs.md 5 and 10 | Typed `not_implemented` failure by design | n/a |
| Per-PR check is local (`scripts/ci-local.sh`) | ci.md 1, ADR-0034 | Implemented; result is self-reported | Enforcement by GitHub: not provided (owner setting) |
| Security leg (`keamanan.yml`) | ci.md 11 | Runs on every pull request and on push to `main` | Per-run results are in the GitHub checks, not asserted here |
| SHA-bound release evidence | ci.md 8 | Implemented in the release gate | Per release |
| Evidence model with pipeline digest and `NOT_RUN`/`stale`/`verified` states | #463 | Not implemented; needs a contract and an ADR | `NOT_RUN` |
| Typed external provider (for example Ansible) | #463 | No contract, adapter or provider exists | `NOT_RUN` |
| Fake-provider failure tests (outage, duplicate dispatch, resume) | #463 | Not written | `NOT_RUN` |
| Nomad or Kubernetes | roadmap 2.5 | Evidence-gated, not evaluated | `NOT_RUN` |

## 4. Contradictions and stale statements found

Resolved in this change (documentation only):

1. The roadmap header said the agent CLI and Compose backend are implemented
   "on the `feat/87-agent-lifecycle` and `feat/96-compose-backend` branches".
   Both are on `main`; the header now says so and names what is `NOT_RUN`.
2. `coolify-adapter.md` section 7 said the agent manifest "lives on a separate
   branch stack" not on `main`. The manifest is on `main`; what is still true is
   that it defines only the `systemd` and `compose` backends.
3. `jobs.md` pointed to issue #87 as the place where `install`, `start` and
   related operations would be implemented. `omes agent` is a separate CLI and
   is not dispatched through the job operation table; this is now stated.
4. The CI document and the roadmap did not point at each other or at #463; both
   now link to this register.

Not resolved here (need an owner decision or a separate atomic change):

- The Coolify section of the roadmap (2.3) shows the manifest shape
  `spec.coolify{...}` as if planned; whether to extend the agent schema or to
  keep Coolify outside the manifest is a decision needed, with an ADR if the
  schema changes.
- The Control Center and provider sequence in roadmap 2.4 duplicates milestone
  text that also lives in `control-center-and-integrations.md`; a later edit
  should reduce 2.4 to a link. Left alone to avoid a large rewrite in this PR.

## 5. Overlaps with the open plan for #463

The proposed plan for portable CI/CD and an optional provider (a separate
documentation change under review for #463) lists an "audit first" item. This
register is that audit. It does not duplicate the plan: the plan's candidate
work (evidence model, adapter semantics, failure tests, human gate and release
lock) is unchanged and remains `NOT_RUN`. Once that plan is merged, its
section 3 item 1 should link here.

## 6. Out of scope

- Any change to `contracts/`, fixtures, `scripts/check-contracts.py` or the
  operation table: an evidence schema needs an ADR first.
- Fake-provider tests for new behavior (also needs the ADR).
- Servers, runners, secrets, branch protection and permissions.

## Changelog

### 2026-12-12 - v1.0.0

- First version: ownership map, status register with `NOT_RUN` markers, and the contradictions found in the roadmap, Coolify, jobs and CI documents.
