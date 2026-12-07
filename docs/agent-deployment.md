# Agent deployment (native OMES + Hermes: systemd MVP + rootless Docker Compose)

> Status: describes the actual repository state on this branch (issues
> [#87](https://github.com/ahliweb/omes/issues/87) and
> [#96](https://github.com/ahliweb/omes/issues/96)). Two backends are
> implemented: the systemd MVP from
> [docs/agent-orchestration-roadmap.md section 2.1](agent-orchestration-roadmap.md)
> and the rootless Docker Compose isolation backend from
> [section 2.2](agent-orchestration-roadmap.md). The Coolify phase
> (section 2.3) is **not implemented**. See
> [docs/hermes-deployment-guide.md §17](hermes-deployment-guide.md#17-per-agent-deployments-omes-agent)
> for the condensed runbook version. This revision (`Part of #87`,
> `Part of #96`) additionally closes four of the five follow-up gaps the
> original #87/#96 PRs listed: `omes doctor` integration (section 11),
> `omes agent logs` for the compose backend (section 11), containerized-
> Hermes health reuse of `lib/omes/py/health/hermes.py`'s provider/
> channel layers (section 9.4), and `lib/omes/runtime.sh` unit-name
> integration (section 7a). Ubuntu Server 24.04 VM/CI evidence and a real
> (non-shimmed) Docker daemon are still **not available in this
> environment** for either backend - see "Left for follow-up" (section
> 10) at the end of this document, which has been trimmed to what
> actually remains.

## 1. What this is

`omes agent` (`lib/omes/cmd/agent.sh`, `lib/omes/py/agent/`) manages the
declared lifecycle of a **Hermes-runtime agent deployment** as a systemd
service, isolated by logical name. It does not reimplement any part of
Hermes itself (reasoning, messaging, memory, skills, model/provider
routing - see AGENTS.md section 2); it only declares, plans, applies,
verifies, backs up, and rolls back the *deployment* of an already-
installed Hermes instance pointed at an agent-specific `HERMES_HOME`.

It reuses, rather than duplicates:

- [#79](https://github.com/ahliweb/omes/issues/79)'s layered health
  model (`lib/omes/py/health/`) for the health/readiness aggregation;
- [#81](https://github.com/ahliweb/omes/issues/81)'s hardening
  directives (`modules/hermes-gateway/hardening.sh`'s `hardening_render`)
  for the security portion of the per-agent systemd drop-in;
- [#82](https://github.com/ahliweb/omes/issues/82)'s Hermes data-class
  backup engine (`lib/omes/py/hermesbackup/`) for the backup step of
  `apply`.

## 2. Manifest

A manifest is a JSON file (not YAML - ADR-0012 avoids adding a YAML
dependency) at `$OMES_CONFIG_DIR/agents/<name>.json` (see
[docs/configuration.md](configuration.md) for `OMES_CONFIG_DIR`'s
resolution). Its shape mirrors
[docs/agent-orchestration-roadmap.md section 4](agent-orchestration-roadmap.md#4-proposed-manifest-boundary)
field-for-field, and is validated against the versioned schema at
[`contracts/agent/v1/agent-deployment.schema.json`](../contracts/agent/v1/agent-deployment.schema.json)
(valid/invalid examples under
[`contracts/agent/v1/fixtures/agent-deployment/`](../contracts/agent/v1/fixtures/agent-deployment/) (schema fixtures, validated by `scripts/check-contracts.py`) and [`contracts/agent/v1/fixtures-semantic/`](../contracts/agent/v1/fixtures-semantic/README.md) (schema-valid manifests that only the semantic checks reject)):

```json
{
  "apiVersion": "omes.ahliweb.com/v1",
  "kind": "AgentDeployment",
  "metadata": {
    "name": "researcher",
    "workspace": "ahliweb",
    "environment": "production"
  },
  "spec": {
    "runtime": "hermes",
    "profile": "researcher",
    "role": "generic",
    "backend": "systemd",
    "serviceMode": "user",
    "restartPolicy": "always",
    "capabilities": ["web-search", "document-read"],
    "deny": ["docker-control", "firewall-write"],
    "resources": { "memory": "1G", "cpu": "1.0", "pids": 128 },
    "health": { "command": "omes agent health researcher", "timeout": "10s" },
    "storage": { "memory": "private", "sessions": "isolated", "skills": "managed" },
    "secrets": ["provider-primary"]
  }
}
```

The manifest never contains a secret **value** - `spec.secrets` is a
list of reference **names** only (schema-enforced pattern), never an API
key, token, or password. The MVP validator (`lib/omes/py/agent/manifest.py`,
using the tiny stdlib schema engine in `lib/omes/py/agent/jsonschema_lite.py`
— **not** `scripts/check-contracts.py`, which is a different agent's
tool for `contracts/control-center/v1`) also enforces, beyond what the
schema's regexes alone express:

- `metadata.name` must match `^[a-z][a-z0-9-]{1,31}$` and contain no
  path-traversal or separator characters (defence in depth: it is also
  used to derive the systemd unit name and the isolated `HERMES_HOME`);
- `spec.runtime` must be `hermes` (the MVP's only supported runtime -
  any other value fails preflight before any mutation, per issue #87's
  acceptance criteria);
- `spec.backend` must be `systemd` or `compose`; these are the implemented
  native backends. Coolify is not accepted by this validator and remains an
  optional staged adapter.
- `spec.serviceMode` must be `user` or `system`;
- a manifest file's `metadata.name` must match the filename it is looked
  up under (`<name>.json`) - a mismatch is rejected as a duplicate/
  confused declaration rather than silently accepted under either name.

`spec.backend` selects `"systemd"` (this section) or `"compose"`
(section 8, issue #96). `spec.compose` is required when-and-only-when
`spec.backend` is `"compose"`; it is validated by
[`lib/omes/py/agent/compose.py`](../lib/omes/py/agent/compose.py), not
described further here - see section 8.

### 2.1 RuntimeDeployment v2 (ADR-0018, issue #174)

Per [ADR-0018](adr/0018-runtimedeployment-v2-and-hermes-profile-references.md), OMES introduces **RuntimeDeployment v2** (`apiVersion: omes.ahliweb.com/v2`, `kind: RuntimeDeployment`) to enforce architectural separation between OMES host placement and Hermes agent runtime intelligence:

- Validated against [`contracts/agent/v2/runtime-deployment.schema.json`](../contracts/agent/v2/runtime-deployment.schema.json) with fixtures in [`contracts/agent/v2/fixtures/runtime-deployment/`](../contracts/agent/v2/fixtures/runtime-deployment/).
- Replaces `spec.profile` with `runtime.profileRef`, referencing an upstream profile verified via `hermes profile list`.
- Moves host placement to `placement` (`backend`, `serviceScope`, `restartPolicy`).
- Retains host resource quotas under `resources` (`memory`, `cpu`, `pids`).
- Strictly prohibits smuggling runtime roles (`role`), capabilities (`capabilities`), deny rules (`deny`), storage semantics (`storage`), or secret payloads into the manifest (`additionalProperties: false`).
- Upstream Hermes natively owns bot personas, skills, approval policies, memory backend, and API keys ($HERMES_HOME/.env) within the referenced profile.

```json
{
  "apiVersion": "omes.ahliweb.com/v2",
  "kind": "RuntimeDeployment",
  "metadata": {
    "name": "researcher",
    "workspace": "ahliweb",
    "environment": "production"
  },
  "runtime": {
    "kind": "hermes",
    "profileRef": "researcher"
  },
  "placement": {
    "backend": "native",
    "serviceScope": "user",
    "restartPolicy": "always"
  },
  "resources": {
    "memory": "1G",
    "cpu": "1.0",
    "pids": 128
  },
  "security": {
    "hardeningProfile": "strict",
    "exposurePolicy": "loopback",
    "isolationClass": "standard"
  },
  "recovery": {
    "policy": "production"
  },
  "health": {
    "adapter": "hermes-native"
  }
}
```

## 3. CLI

```text
omes agent list                          # every declared/applied agent + state
omes agent check <name>                  # preflight only: manifest + privilege + profileRef, no mutation
omes agent plan <name>                   # prints the computed plan (unit, paths, limits), no mutation
omes agent apply <name> [--dry-run] [--yes]
omes agent migrate <name> [--dry-run] [--output <path>] [--json] # migrates v1 manifest to v2 with audit
omes agent status <name> [--json]
omes agent health <name> [--json]
omes agent isolation-drift <name> [--json] # compose backend only: read-only declared-vs-running isolation check (#276)
omes agent cleanup check [--retention-days N] [--include-running] [--json]   # read-only: OMES-owned orphans and expired workspaces (#276)
omes agent cleanup apply [--retention-days N] [--include-running] [--dry-run] [--yes] [--correlation-id ID] [--json]  # opt-in removal (#276)
omes agent restart <name>
omes agent logs <name>                   # journalctl passthrough, scoped to the agent's unit
omes agent rollback <name> [--yes]
```

`omes agent` is an **optional extension command**
([lib/omes/cmd/README.md](../lib/omes/cmd/README.md),
[docs/cli.md section 4.12](cli.md)); it is never referenced by any
installer profile. All lifecycle logic is stdlib Python
(`lib/omes/py/agent/cli.py`, ADR-0012); `lib/omes/cmd/agent.sh` is a
thin dispatcher plus the `logs` passthrough (which needs no Python
round-trip).

### 3.1 Privilege

- `serviceMode: user` **must not** be applied as root; it is applied by
  the target operator account via `systemctl --user`.
- `serviceMode: system` **requires** root to apply (writing to
  `/etc/systemd/system`), matching the existing
  `modules/hermes-gateway-system` non-root service-user policy - the
  running agent process itself is never root, only the installation
  step is. OMES never auto-escalates with `sudo`.

A privilege mismatch fails with exit 5 before any mutation.

### 3.2 `apply`: check -> plan -> backup -> mutate -> verify

1. **check**: load + validate the manifest; verify privilege matches
   `serviceMode`; verify `systemctl` and `hermes` are on `PATH`.
2. **plan**: pure computation (`lib/omes/py/agent/plan.py`) of the upstream unit
   name (`hermes-gateway[-<profile>].service`, ADR-0019), legacy unit name
   (`omes-agent-<name>.service`), the agent's isolated
   `HERMES_HOME` (`~/agents/<name>/hermes` for `user` mode; a
   root-owned equivalent tree for `system` mode - never shared between
   agents), the resource-limit drop-in lines, and the secret
   **reference names** (never values).
3. **backup**: if the agent's `HERMES_HOME` already exists (i.e. this is
   not the first apply), calls `lib/omes/py/hermesbackup`'s `create`
   with `--recovery-class omes-host` (issue #82's default classes:
   `config`, `skills`), scoped to that `HERMES_HOME`. This recovery class
   is pinned explicitly (issue #235) rather than left to
   `hermesbackup`'s own default, because the native `portable-profile`
   recovery class always includes Restricted-class session state
   (ADR-0020) and must never be created as a side effect of a routine
   lifecycle command - see [docs/hermes-backup.md](hermes-backup.md)
   section 3a. A fresh agent with no prior `HERMES_HOME` has nothing
   to back up yet - not an error.
4. **mutate**:
   - detects and cleans up any legacy `omes-agent-<name>.service` unit or drop-ins (stopping and disabling them);
   - delegates base unit file installation to upstream `hermes gateway install` (Hermes owns base unit lifecycle; in multiplexed mode, separate unit creation is skipped);
   - writes *only* the OMES resource/hardening drop-in overlay (`10-omes-agent-resources.conf`);
   - reloads systemd (`daemon-reload`);
   - enables and starts the service via `hermes gateway start` / `systemctl enable --now`.
5. **verify**: confirms the unit is active; then runs the health model
   once more and records `healthy` or `degraded` accordingly.

`--dry-run` runs steps 1-2 only and prints the planned unit name, paths,
environment **references** (never secret values), and resource limits;
it makes no filesystem or systemd mutation and writes no state. `apply`
without `--yes` requires an interactive y/N confirmation; with neither a
TTY nor `--yes` it refuses (matching every other OMES mutating command).

Re-running `apply` against an already-`ready`/`healthy`/`degraded`
deployment restarts the same cycle from `preflighted` rather than being
rejected - this is what makes `apply` idempotent (issue #87's
acceptance criterion): the drop-in overlay content is deterministic from
the manifest, and `systemctl enable --now`/`daemon-reload` are
themselves idempotent.

### 3.3 Upstream base unit and OMES drop-in overlay

Under ADR-0019, base service unit files are installed and owned exclusively
by upstream Hermes (`hermes gateway install`). OMES never generates or
overwrites the base service unit definition. Instead, OMES manages only
the host resource/hardening drop-in overlay:
(`hermes gateway start --home <agent HERMES_HOME>`) - OMES never
reimplements the tool-execution loop or messaging. A secret reference,
if any is declared, becomes `EnvironmentFile=-<HERMES_HOME>/.env` (the
leading `-` makes a missing file non-fatal); OMES never writes that
file's contents itself.

The resource/hardening drop-in combines two things, one reused and one
this issue's own:

- the **hardening** directives (`NoNewPrivileges`, `ProtectSystem=full`,
  etc.) are produced by calling
  `modules/hermes-gateway/hardening.sh`'s existing `hardening_render`
  function (via a small `bash -c 'source ...; hardening_render ...'`
  bridge in `lib/omes/py/agent/hardening_bridge.py`) rather than
  duplicating those directives - default profile `conservative`,
  overridable with `OMES_AGENT_HARDENING=off|conservative|strict`
  (mirrors `OMES_HERMES_HARDENING`'s values, see
  [docs/hermes-hardening.md](hermes-hardening.md), but is a separate
  variable since it governs a different unit);
- the **resource limits** (`MemoryMax`/`MemoryHigh`/`CPUQuota`/
  `TasksMax`) and **restart policy** lines come directly from the
  manifest's `spec.resources`/`spec.restartPolicy` and always take
  precedence over any same-named directive `hardening_render` also
  emits (de-duplicated at render time).

### 3.4 Health

`omes agent health <name>` reuses `lib/omes/py/health`'s layered model
(`lib/omes/py/agent/health.py`): the **gateway** layer checks
`systemctl is-enabled`/`is-active` for this agent's own unit (not the
shared `hermes-gateway` unit); the **provider** and **channel** layers
are the exact functions #79 already implements
(`check_provider`/`check_channel`), reused unmodified. Every check is
read-only; the channel layer only ever calls Telegram's `getMe`/
`getWebhookInfo` (never `getUpdates`/`setWebhook`/`deleteWebhook` -
issue #87's explicit requirement, inherited from #79).

### 3.5 Rollback

`omes agent rollback <name>` stops and disables the unit and removes
**only** the paths this tool itself wrote (the unit file and its
drop-in, tracked in the agent's own state file) - it never touches
`HERMES_HOME` or any file an operator or Hermes itself created.

Before transitioning to `rolled-back`, OMES performs post-operation
read-back verification: confirming the unit is stopped (`is-active`),
disabled (`is-enabled`), managed unit files and drop-in directories are removed
from disk, and `daemon-reload` succeeds. If any step fails or verification
read-back detects leftover state, rollback fails closed, transitions lifecycle state
to `failed`, records the applied vs failed steps, and returns exit code 6
(`EX_ROLLBACK`). Subsequent rollback invocations can re-converge safely.

## 4. State and provenance

Per-agent state lives at
`<state-dir>/agents/<name>/state.json` (root: `/var/lib/omes`; user:
`${XDG_STATE_HOME:-$HOME/.local/state}/omes`, same resolution as every
other OMES state, see [docs/configuration.md](configuration.md)),
written atomically (temp file + `os.replace`, mode `0600`). It records:

- `state`: the current lifecycle state (section 5 below);
- `history`: a bounded (last 50) list of `{from, to, at, detail}`
  transitions;
- `managedPaths`: exactly the paths `rollback` is allowed to remove;
- `provenance`: `omesVersion` (from `VERSION`), `gitRef` (`git rev-parse
  HEAD` at apply time, best-effort), `hermesVersion` (`hermes --version`
  output, best-effort) - **no credentials**, ever.

## 5. Lifecycle states

```text
declared -> preflighted -> planned -> backed-up -> applied -> verified -> ready -> healthy
```

Failure states, reachable from any in-progress state:
`degraded | failed | rolled-back`. See
[docs/agent-orchestration-roadmap.md section 5](agent-orchestration-roadmap.md#5-lifecycle-contract)
for the full contract this implements
(`lib/omes/py/agent/lifecycle.py`).

## 6. Isolation

Every agent gets its own `HERMES_HOME`, its own upstream systemd unit
(`hermes-gateway[-<profile>].service`, ADR-0019), and its own state directory. Nothing is
shared between two agents by default: not sessions, not memory, not
browser profiles, not credentials, not the resource/hardening drop-in.
Declaring a second manifest with a different `metadata.name` produces an
entirely independent deployment.

## 7. Secrets

Manifests and OMES state never contain a secret value - only reference
**names** (`spec.secrets`, schema-pattern-constrained to bare
identifiers). The rendered unit references
`$HERMES_HOME/.env` via `EnvironmentFile=-`; populating that file with
real values is an operator responsibility outside this tool's scope
(the same boundary `omes agent-backup`/`hermesbackup` already draws -
see [docs/hermes-backup.md](hermes-backup.md)).

## 7a. Relationship to `lib/omes/runtime.sh` (issues #85, #175)

[`lib/omes/runtime.sh`](../lib/omes/runtime.sh) (issue #85, ADR-0013, ADR-0019)
defines `runtime_supported`/`runtime_require`/`runtime_describe`/
`runtime_home`/`runtime_service_unit` for the **shared** Hermes gateway
service (`hermes-gateway`, one per user/system scope). For individual
profiles, `lib/omes/runtime.sh` defines:
**`runtime_agent_service_unit <profile-ref> <scope>`** which prints
`hermes-gateway[-<profile-ref>].service` (`hermes-gateway.service` for default profile,
`hermes-gateway-<profile-ref>.service` otherwise; ADR-0019), and is the one
source of truth for that naming shape (see
[docs/agent-runtime-boundary.md](agent-runtime-boundary.md) section 2 and
[ADR-0019](adr/0019-delegate-native-hermes-gateway-lifecycle.md)).

`lib/omes/py/agent/runtime_bridge.py` reads it via the same
`bash -c 'source ...; <function> <argv>'` bridge pattern
`lib/omes/py/agent/hardening_bridge.py` already uses for
`hardening_render` - fixed script paths, fixed argv, no shell
interpolation of untrusted data, never a secret. `lib/omes/py/agent/cli.py`'s
`_build_systemd_plan()` resolves the unit name through this bridge and
passes it into `lib/omes/py/agent/plan.py`'s `build_plan(manifest,
unit_name_override=...)`; `plan.py` itself stays a pure, subprocess-free
function (its own `unit_name()` remains as the literal-identical
fallback used when the bridge cannot run, e.g. in a unit test that calls
`build_plan` directly with no override) so `omes agent plan`'s tests
do not need bash/systemd/PATH plumbing to stay fast and deterministic.
`runtime_home hermes` and the runtime==`hermes` check are still
re-derived directly in `lib/omes/py/agent/manifest.py`/`paths.py` rather
than bridged - those facts do not vary per invocation the way the unit
name selection does, and bridging every runtime fact through a
subprocess call would add latency to every `omes agent` invocation for
no behavioral benefit.

## 8. Compose backend: rootless Docker Compose isolation (issue #96)

### 9.1 When to use it vs. systemd

Use `backend: "systemd"` (the default, section 1-8 above) when a plain
Hermes install under an isolated `HERMES_HOME` and a `systemctl` unit is
enough - the common case. Use `backend: "compose"` when an agent needs
stronger isolation than a systemd service can give it: a pinned,
immutable filesystem (the image), a dedicated network namespace, no
ambient access to the host's other services, and a container-scoped
process/resource boundary - e.g. an agent that runs untrusted or
lightly-trusted generated code, browses the web with its own browser
profile, or otherwise should not share the host's process/network
namespace with anything else. It is optional: agents that work well
under systemd are not required to move to it (roadmap section 2.2: "This
phase must not be implemented by silently turning the entire OMES server
profile into a Docker platform").

### 9.2 Rootless requirements

This backend requires a **rootless** Docker daemon (Docker's own
rootless mode: `dockerd-rootless.sh` / the `docker-ce-rootless-extras`
package, running as the operator's own non-root user, with its own
per-user socket - typically `unix:///run/user/<uid>/docker.sock`, never
`/var/run/docker.sock`). `omes agent check`, and the start of
`omes agent apply` (before any file is written or any container
started), calls
[`lib/omes/py/agent/compose_preflight.py`](../lib/omes/py/agent/compose_preflight.py),
which runs only read-only commands (`docker context show`,
`docker context inspect --format '{{.Endpoints.docker.Host}}'`,
`docker info --format '{{.SecurityOptions}}'`, `id -nG`) and refuses
(exit 4) if:

- the active context's `SecurityOptions` do not report `name=rootless`;
- the active context's endpoint is the well-known rootful socket path
  (`/var/run/docker.sock` or `/run/docker.sock`), even if
  `SecurityOptions` somehow claimed otherwise;
- the invoking user's only path to that Docker access is membership in
  the `docker` group on a daemon that is not reported as rootless -
  group membership on a rootful daemon is root-equivalent and is never
  treated as a substitute for a rootless daemon.

**What OMES will never do for this backend:**

- add the operator to the `docker` group (no `usermod`/`gpasswd`, ever,
  for this backend - unlike `modules/containers`' explicit,
  operator-requested `--allow-docker-group` opt-in for the *host*
  Docker install, which is a different concern entirely);
- run `sudo` on the agent's behalf;
- grant the agent container access to the Docker socket, at any path,
  under any name (`spec.compose.volumes` rejects any host path
  containing `docker.sock`, structurally, regardless of intent);
- allow `privileged`, host PID namespace, or host network mode - these
  are not fields the manifest schema exposes at all
  (`additionalProperties: false`), and `network: "host"`/`"none"` are
  rejected explicitly as defence in depth;
- allow a host bind mount outside the agent's own OMES-managed state
  directory (`<state-dir>/agents/<name>/...`) - not another agent's
  directory, not an arbitrary host path;
- allow a non-loopback port bind (`ports` entries must be
  `127.0.0.1:<port>:<port>`; the list is empty by default);
- accept an image reference that is not pinned by digest (`@sha256:...`)
  - a tag-only reference (e.g. `:latest`) is rejected before any
  mutation.

### 9.3 Manifest shape

```json
{
  "apiVersion": "omes.ahliweb.com/v1",
  "kind": "AgentDeployment",
  "metadata": { "name": "compose-worker", "workspace": "ahliweb", "environment": "staging" },
  "spec": {
    "runtime": "hermes",
    "profile": "compose-worker",
    "role": "generic",
    "backend": "compose",
    "serviceMode": "user",
    "restartPolicy": "on-failure",
    "resources": { "memory": "512M", "cpu": "0.5", "pids": 64 },
    "health": { "command": "omes agent health compose-worker", "timeout": "10s" },
    "storage": { "memory": "private", "sessions": "isolated", "skills": "managed" },
    "secrets": ["provider-primary"],
    "compose": {
      "image": "registry.example.com/agents/compose-worker@sha256:<64 hex>",
      "project": "omes-agent-compose-worker",
      "network": "omes-agent-compose-worker-net",
      "user": "1000:1000",
      "capDrop": ["ALL"],
      "readOnlyRootfs": true,
      "ports": ["127.0.0.1:8081:8080"]
    }
  }
}
```

`spec.compose.topology` (and `compose.topology` in RuntimeDeployment v2)
defines the container topology:
- `"shared"`: multiple profiles share a single container supervised by upstream
  s6-overlay (the official upstream default for efficiency; profiles keep
  independent data directories under `/opt/data`);
- `"dedicated"`: an isolated container per profile for dedicated CPU/memory
  cgroups, network segmentation, or compliance boundaries (default in v1 and
  when `security.isolationClass: "rootless-container"` in v2).

Persistent runtime data is mounted at `/opt/data` conforming to the official
Hermes container layout (ADR-0021). When omitted from `volumes`, OMES
automatically mounts `<state-dir>/agents/<name>/data` (dedicated) or
`<state-dir>/shared-hermes/data` (shared) to `/opt/data:rw`. Containers with
`readOnlyRootfs: true` configure standard tmpfs mounts for `/run` and `/tmp`
to support in-container s6 supervision.

`spec.compose.egress` (and `compose.egress` in RuntimeDeployment v2) selects
the network egress mode: `"open"` (default when omitted), `"none"` or the
opt-in `"allowlist"` (with `egressAllowlist` and `egressProxyImage`); see
section 9.6.

`spec.compose.project` and `.network` default to `omes-agent-<name>` and
`omes-agent-<name>-net` (or `omes-shared-hermes` and `omes-shared-hermes-net`
in shared topology) when omitted. `spec.compose.capDrop` defaults to
`["ALL"]` and, if given explicitly, must equal exactly `["ALL"]` - this
backend never re-adds a capability. `spec.compose.readOnlyRootfs`
defaults to `true`. `spec.compose.user` must be a non-root `uid:gid`
(both parts non-zero). `spec.resources` (memory/cpu/pids) is the same
field the systemd backend uses, reused here and rendered into the
compose file's `mem_limit`/`mem_reservation`/`cpus`/`pids_limit`.
Validation lives in
[`lib/omes/py/agent/compose.py`](../lib/omes/py/agent/compose.py)`.validate_compose_spec`,
called from `manifest.py`'s semantic checks; fixtures under
[`contracts/agent/v1/fixtures/agent-deployment/`](../contracts/agent/v1/fixtures/agent-deployment/)
(`valid-compose-generic.json` and five `invalid-compose-*.json` cases).

### 9.4 Rendering, backup, and lifecycle

`omes agent apply` for this backend follows the same
check -> plan -> backup -> mutate -> verify lifecycle as systemd:

1. **check**: manifest validation, privilege check, then the rootless
   Docker preflight (section 8.2) - all before any mutation.
2. **plan**: `compose.build_plan()` computes the project/network/image/
   volumes/ports/resource limits and the rendered file's path
   (`<state-dir>/agents/<name>/compose/compose.yaml`).
3. **backup**: the agent's `HERMES_HOME`, if it already exists, is
   backed up via `lib/omes/py/hermesbackup` exactly as the systemd
   backend does (default classes `config`, `skills`); additionally, the
   *previously rendered* `compose.yaml` (if this is not the first apply)
   is copied aside to
   `<state-dir>/agents/<name>/compose-backups/<timestamp>/compose.yaml`
   before being overwritten, so a failed update can be rolled back to
   exactly the file that was previously running.
4. **mutate**: the compose file is (re-)rendered deterministically (no
   PyYAML - a plain, flat string template, ADR-0012) and written
   atomically, then `docker compose -p <project> -f <file> up -d`.
   Re-applying an unchanged manifest re-renders byte-identical content
   and re-runs an already-idempotent `up -d` - a true no-op.
5. **verify**: [`lib/omes/py/agent/compose_health.py`](../lib/omes/py/agent/compose_health.py)
   builds a layered result: the container/gateway layer (`docker compose
   ps --format json` must report `running` with no unhealthy
   healthcheck), a `runtime` layer (`hermes --version`/`hermes doctor`
   run *inside* the container via `docker compose exec -T`, since the
   `hermes` binary lives in the container's filesystem, never the
   host's), the manifest's own `spec.health.command` (also via `docker
   compose exec -T <service> sh -c '<command>'`), and - the issue #96
   follow-up this revision closes - the **provider** and **channel**
   layers reused from
   [`lib/omes/py/health/hermes.py`](../lib/omes/py/health/hermes.py):
   `check_channel` is called completely unmodified (the compose
   backend's `env_file:` reference is a *host* path, so the existing
   host-side `.env` lookup already reflects what the container was
   started with - no container round-trip needed for that layer); the
   provider (Ollama) layer's *reachability probe* runs *through* `docker
   compose exec -T <service> sh -c 'curl ...'`, since an isolated
   compose network does not automatically share the host's loopback
   interface, so "is Ollama reachable" has to be answered from inside
   the container's own network namespace. Every check stays read-only; a
   container that cannot be exec'd into at all (project down, `docker`
   missing) marks the affected layer `not_applicable` rather than
   failing the whole health report - see
   [`tests/py/agent/test_compose_health.py`](../tests/py/agent/test_compose_health.py).

`omes agent rollback` for this backend runs `docker compose down`, then
restores the most recent `compose-backups/` entry (if one exists) and
re-runs `up -d` - or, if there is no previous version (first apply being
rolled back), simply leaves the project down. `omes agent remove`
(compose backend only; not implemented for systemd, which has no
removable named volume and where `rollback` already covers unit/drop-in
teardown) runs `docker compose down --volumes` and deletes the agent's
own `<state-dir>/agents/<name>/compose/` directory - never
`HERMES_HOME`, never another agent's resources.

Every container the renderer emits (the agent and, for `egress: "allowlist"`, the proxy sidecar) carries OMES
ownership labels (`com.ahliweb.omes.managed=true`, `.instance`, `.project`, `.component`, and `.agent` for a dedicated
topology; the sidecar also carries `.egress-allowlist-sha256` and `.egress-proxy-config-sha256`). They hold
identifiers and digests only, never a secret or a host path. They are what `omes agent cleanup` (section 9.8) uses to
prove ownership and what the sidecar drift check (section 9.7.1) compares. A container created before this revision
carries none: the next `omes agent apply` recreates it with labels (a one-time recreate, because the rendered file
changed), and until then cleanup treats it as not OMES-owned and never touches it.

Provenance recorded on `apply` includes `composeImageDigest` (the
manifest's pinned `@sha256:...` reference) and `composeFileSha256` (the
rendered file's own hash) alongside the existing `omesVersion`/`gitRef`/
`hermesVersion` fields (section 4) - never a secret value.

### 9.5 Secrets

Exactly as the systemd backend (section 7): `spec.secrets` holds
reference **names** only. The rendered compose service references
`env_file: [<HERMES_HOME>/.env]` - never `environment:` with inline
values - so a secret value never appears in the compose file, in
`omes agent plan`'s output, or in any log line.

### 9.6 Per-deployment egress mode (issue #276)

`spec.compose.egress` (v1) / `compose.egress` (v2) is an optional enum:
`"open"`, `"none"` or `"allowlist"`. It lives in the compose spec next to
`network` (it configures that network), so it applies to both manifest versions;
the v2 `security` object is host-systemd hardening and was deliberately not
extended.

| Value | Rendered topology | Effect |
|---|---|---|
| omitted or `"open"` | agent on `driver: bridge`, `internal: false` | Unchanged from before #276: outbound access through the Docker bridge. This stays the default, so existing manifests re-render byte-identically; defaulting to `"none"` would break every existing deployment that needs a model provider, and there is no repository precedent for a breaking secure-by-default change here. |
| `"none"` | agent on `driver: bridge`, `internal: true` | Docker gives the network no route to the outside world: no external egress at all. |
| `"allowlist"` | agent only on an `internal: true` network; a proxy sidecar on that network and on a second, non-internal `<network>-egress` network | The agent has no direct route out; its `HTTP_PROXY`/`HTTPS_PROXY` (and lowercase variants) point at the sidecar, which permits only the declared hostnames. |

#### `egress: "allowlist"` (opt-in)

Additional fields (same compose object, both manifest versions):

- `egressAllowlist`: non-empty list (at most 64) of hostnames.
- `egressProxyImage`: the forward-proxy image, **operator-supplied and pinned by
  digest** (`name@sha256:<64 hex>`). OMES ships no default proxy image and
  invents no digest. A missing, tag-only or otherwise unpinned image is a
  validation error (fail closed).

Validation (`lib/omes/py/agent/compose.py`, `hostname_error`): hostnames only,
lowercase RFC 1123 labels, at least two labels, at most 253 characters. Rejected:
wildcards, IPv4/IPv6 literals (and ports/URLs), `localhost`, single-label names,
`.local`, `.localhost` and `.internal` names, an empty list, duplicates. Matching
is exact: `api.example.com` does not permit `www.api.example.com`; list each
name. `allowlist` is also rejected in combination with published `ports` (the
agent sits only on an internal network, where Docker does not publish host
ports), with a shared topology (one allowlist would apply to every profile in the
container; for v2 this includes the implicit `shared` of `isolationClass:
"standard"`), and `egressAllowlist`/`egressProxyImage` are rejected unless
`egress` is `"allowlist"`.

Rendering (`render_compose_yaml`, still a single deterministic `compose.yaml`):

```yaml
services:
  <agent>:
    networks:
      - "<network>"                       # internal: true, the only network
    depends_on:
      - "<agent>-egress-proxy"
    environment:
      HTTPS_PROXY: "http://<agent>-egress-proxy:8888"   # plus HTTP_PROXY, http_proxy, https_proxy
      NO_PROXY: "localhost,127.0.0.1,::1"               # plus no_proxy
  <agent>-egress-proxy:
    image: "<egressProxyImage>"
    user: "65534:65534"
    read_only: true
    cap_drop: ["ALL"]
    security_opt: ["no-new-privileges:true"]
    networks:
      - "<network>"
      - "<network>-egress"
networks:
  <network>:
    internal: true
  <network>-egress:
    internal: false
```

The sidecar publishes no ports, mounts no host path, reads no `env_file`, has a
tmpfs for `/run` and `/tmp`, and has fixed small limits. Its configuration is
rendered inline as two Compose top-level `configs:` entries (`content:`, which
needs Docker Compose 2.23.1 or newer; the compose preflight does not check the
Compose version yet, so an older Compose rejects the file at apply time, the deployment is recorded
as `failed` (no automatic rollback; run `omes agent rollback`) — a preflight version check is Not implemented yet (tracked
in #276)), so the compose file stays the only managed
file and `apply`, re-apply (byte-identical output for the same manifest,
independent of allowlist order) and `rollback` (restore of the previous compose
file) behave exactly as for existing renders. The config holds hostnames only;
no secret is ever rendered into it or into the agent `environment:`.

Config dialect: the renderer (`render_proxy_config`, a pure function) emits
**tinyproxy** configuration: `FilterDefaultDeny Yes`, `FilterURLs Off`,
`ConnectPort 443`, `Filter "/etc/tinyproxy/allowlist.filter"`, and a filter file
with one anchored, dot-escaped pattern per hostname (`^api\.example\.com$`),
sorted. The sidecar starts with `tinyproxy -d -c /etc/tinyproxy/tinyproxy.conf`,
so the operator's image must provide a `tinyproxy` binary at that path
convention. OMES does not build, pull-test or vouch for that image.

Exact behavior and limits:

- `"none"` is all-or-nothing, Docker's `internal: true`, and cannot be combined
  with `ports`.
- `"none"` also cuts the container off from model providers and from any
  service on the host, including a host-loopback Ollama, so it only fits agents
  whose model and tools are reachable inside the container's own network. The
  `provider` health layer probes from inside the container and will report
  `fail` for such an agent if `OMES_OLLAMA_ENABLED=1`. `"allowlist"` has the same
  property for anything not on the allowlist and not reachable through the proxy.
- The allowlist is enforced by a proxy, so it only covers clients that honor the
  proxy environment variables and speak HTTP/HTTPS; a process in the agent that
  ignores them has no route out at all (the network is internal), it is not
  silently allowed. CONNECT is limited to port 443.
- All existing refusals are unchanged (rootless daemon required, no Docker
  socket, no `privileged`/host PID/host network, loopback-only ports,
  digest-pinned images, host paths under the agent's state directory).
- This is a declaration that `apply` renders; it is not proven by a packet
  probe. `omes agent isolation-drift` (section 9.7) checks that the running
  agent network's `Internal` flag matches it (for `"allowlist"` the agent network
  must be internal) and, for `"allowlist"`, compares the running proxy sidecar and its
  egress network with the declaration (section 9.7.1). Not implemented yet (tracked in
  [#276](https://github.com/ahliweb/omes/issues/276)): runtime egress probe, scheduled
  drift runs, and a matrix job. Orphan cleanup is section 9.8.
- Only the compose backend has this option. The systemd backend's equivalent is
  the opt-in `hermes-restricted` module (`IPAddressDeny=any`).
- Shim-tested only: the rendered tinyproxy config and compose structure are
  asserted by unit tests and a golden file, never run against a real proxy image
  or a real rootless daemon (see section 12).

Fixtures: `valid-compose-egress-none.json`, `valid-compose-egress-allowlist.json`,
`invalid-compose-egress-unknown.json` and the `invalid-compose-egress-allowlist-*.json`
schema-level cases (wildcard, single-label, empty list, unpinned proxy image)
under `contracts/agent/v1/fixtures/agent-deployment/` and
`contracts/agent/v2/fixtures/runtime-deployment/`, plus
`invalid-compose-egress-none-with-ports.json` and the
`invalid-compose-egress-allowlist-*.json` semantic cases (ports, IP literal,
duplicate, `.internal`, missing proxy image, list without `allowlist` mode)
under `contracts/agent/v1/fixtures-semantic/agent-deployment/`. The rendered
sidecar golden is `tests/py/agent/golden/compose-egress-allowlist-sidecar.golden`.

### 9.7 Declared-versus-running isolation drift check (issue #276)

```bash
omes agent isolation-drift <name> [--json]
```

Implemented in
[`lib/omes/py/agent/isolation_drift.py`](../lib/omes/py/agent/isolation_drift.py)
for `backend: "compose"` only (any other backend exits 2). It is strictly
read-only: it computes the declared plan (`compose.build_plan`) and runs exactly
two fixed-argv, timeout-bounded commands (two more for `egress: "allowlist"`,
section 9.7.1), never a shell string, never a restart, never `sudo`:

```text
docker inspect --type container <container name>
docker network inspect <project>_<network>
```

It compares these fields, each reported as a finding
`{field, declared, observed, severity}`:

| Field | Declared | Severity when it differs |
|---|---|---|
| `image` | the digest-pinned reference | high |
| `user` | `compose.user` (skipped, and listed under `skipped`, when the manifest omits it) | critical if the container runs as root, else high |
| `capDrop` | `["ALL"]` | high |
| `capAdd` | nothing: the renderer never emits `cap_add`, and Docker reports "none added" as `null` | high; critical when `ALL` or `SYS_ADMIN` is added |
| `readOnlyRootfs` | the plan value (default `true`) | high |
| `noNewPrivileges` | always `true` | high |
| `securityOpt.seccomp` | Docker's default profile (no override; the renderer emits no seccomp option) | high for `unconfined`, medium for a custom profile (the profile body is never echoed) |
| `securityOpt.apparmor` | Docker's default profile (no override; also read from the top-level `AppArmorProfile` when it is `unconfined`) | high for `unconfined`, medium for a custom profile |
| `securityOpt.undeclared` | `no-new-privileges` only; any other entry (for example `label=disable`, `systempaths=unconfined`) is reported | high |
| `devices` | nothing: the renderer never emits `devices`; each mapping is reported as `host:container:permissions` | high |
| `ipcMode` | `private` (Docker's default; the empty string older engines report is accepted too) | critical for `host`, high for `container:<id>`, low for any other value such as `shareable` or `none` |
| `network.internal` | `true` for `egress: "none"` and `egress: "allowlist"` (the agent's own network) | high when an internal network was declared but the network is not internal; low when the network is stricter than declared |
| `network.attached` | exactly the plan's `<project>_<network>` for the agent container (the default `bridge` is drift); the sidecar is section 9.7.1 | high |
| `memory`, `cpus`, `pidsLimit` | `resources.memory`/`cpu`/`pids` | medium |
| `mounts.dockerSocket` | no mount whose source or destination contains `docker.sock` | critical |
| `mounts.undeclared`, `mounts.mode[...]`, `mounts.missing` | the plan's bind mounts | high / high or medium / medium |
| `privileged`, `networkMode`, `pidMode` | never privileged, never host network or host PID | critical |

Fields the renderer does not declare. `compose.py` renders `cap_drop`,
`security_opt: ["no-new-privileges:true"]`, `read_only`, the network
`internal` flag, limits and the declared mounts, and nothing for `cap_add`,
`devices`, `ipc`, `privileged`, `pid`, seccomp or AppArmor. The check therefore
treats Docker's default as the declaration for those fields and reports only an
undeclared override. Two consequences are explicit rather than silent:

- The default seccomp and AppArmor profiles are not visible in `docker inspect`,
  so the check can detect an override but cannot prove the default is active.
  Both controls are listed in `skipped` as "not declared by the renderer" on
  every run, and a clean result must not be read as proof that the default
  profiles are enforced. The daemon-level view (`docker info` security options)
  is the preflight's job (section 8), not this check's.
- `DeviceCgroupRules`, `DeviceRequests`, `UsernsMode`, `UTSMode`, `Sysctls` and
  `ExtraHosts` are not compared. Not implemented yet (tracked in
  [#276](https://github.com/ahliweb/omes/issues/276)).

A field that is absent from the inspect output, or has an unexpected type
(for example `CapAdd` as a string, `Privileged` as `"false"`, or a device entry
without `PathOnHost`), is listed under `unverified` and is never assumed to be
the safe value, so the overall status cannot be `ok` (fail closed, ADR-0032
rule 3). Docker's `null` for "nothing set" is a valid empty value for `CapAdd`,
`SecurityOpt` and `Devices`.

Overall `status`:

- `ok`: every field was observed and matches. Never reported without evidence.
- `drift`: at least one finding. Positive evidence of drift wins over fields
  that could not be observed.
- `unknown`: docker is not installed, the daemon is unreachable, the inspect
  call fails or times out, the container does not exist or is not running, the
  output is malformed, or no drift was seen but some fields could not be
  observed (they are listed under `unverified`).

`skipped` holds informational notes for controls the manifest or renderer does
not declare (the `user` default, seccomp, AppArmor); it never makes a result
`unknown` and never counts as verification.

`--json` prints one object on stdout (`status`, `findings`, `unverified`,
`skipped`, `reason`, `container`, `project`, `network`, `egress`, `running`,
`readOnly: true`); errors and diagnostics go to stderr. Exit codes: `0` only for `ok`; `7` for both `drift` and `unknown`
(the `status` field tells them apart); `4` for a missing or invalid manifest;
`2` for a non-compose backend.

#### 9.7.1 Egress allowlist proxy sidecar drift (issue #276)

When the manifest declares `egress: "allowlist"`, the same `isolation-drift` run also compares the proxy sidecar and
its egress network with the declaration
([`lib/omes/py/agent/egress_sidecar_drift.py`](../lib/omes/py/agent/egress_sidecar_drift.py)). It adds exactly two more
fixed-argv, timeout-bounded, read-only commands (stdin closed, never a shell string, never a restart, never `sudo`):

```text
docker inspect --type container <sidecar container name>
docker network inspect <project>_<network>-egress
```

Each mismatch is a finding with a **stable reason code** (part of the `--json` contract: codes are added, never
renamed). Sidecar findings also carry `"component": "egress-proxy"`.

| Code | Declared | Severity |
|---|---|---|
| `SIDECAR_ABSENT` | the sidecar container exists (inspect reports "No such container/object") | high |
| `SIDECAR_NOT_RUNNING` | running | medium |
| `SIDECAR_IMAGE_MISMATCH` | `egressProxyImage` (digest-pinned reference) | high |
| `SIDECAR_ALLOWLIST_DIGEST_MISMATCH` | sha256 of the rendered `allowlist.filter` (label `com.ahliweb.omes.egress-allowlist-sha256`) | high |
| `SIDECAR_PROXY_CONFIG_DIGEST_MISMATCH` | sha256 of the rendered `tinyproxy.conf` (label `com.ahliweb.omes.egress-proxy-config-sha256`) | high |
| `SIDECAR_USER_MISMATCH` | `65534:65534` | critical for root, else high |
| `SIDECAR_CAP_DROP_MISMATCH`, `SIDECAR_CAP_ADD` | `cap_drop: [ALL]`, nothing added | high; critical for `ALL`/`SYS_ADMIN` added |
| `SIDECAR_ROOTFS_WRITABLE` | read-only rootfs | high |
| `SIDECAR_NO_NEW_PRIVILEGES_MISSING` | `no-new-privileges` | high |
| `SIDECAR_PRIVILEGED`, `SIDECAR_HOST_NETWORK`, `SIDECAR_HOST_PID` | never | critical |
| `SIDECAR_DEVICES` | no device mapping | high |
| `SIDECAR_DOCKER_SOCKET_MOUNT` | no mount whose source or destination contains `docker.sock` | critical |
| `SIDECAR_UNDECLARED_MOUNT` | only its two config files (tmpfs ignored) | high |
| `SIDECAR_NETWORK_ATTACHMENT_MISMATCH` | exactly `<project>_<network>` and `<project>_<network>-egress` (a default `bridge` attachment is drift) | high |
| `SIDECAR_EGRESS_NETWORK_INTERNAL` | the egress network is **not** `internal` (it is the one network with a route out) | medium |

The agent container's own network findings now carry stable codes too: `AGENT_NETWORK_ATTACHMENT_MISMATCH` (the agent
must be attached to its internal network only, never the default `bridge`), `AGENT_NETWORK_INTERNAL_MISMATCH`,
`AGENT_HOST_NETWORK`, `AGENT_HOST_PID` and `AGENT_DOCKER_SOCKET_MOUNT`. The older per-field findings (for example
`capDrop`, `image`) keep identifying themselves by `field` only.

A field or label that cannot be read (a failed or timed-out inspect, malformed JSON, a label created before labels
existed, a missing or wrongly typed field) is listed under `unverified` as `sidecar.*` and the status is `unknown`,
never `ok`. Positive drift wins over unverified fields. The result adds a `sidecar` object (`container`, `image`,
`allowlistSha256`, `proxyConfigSha256`, `running`).

What this does **not** prove (Not implemented yet, tracked in
[#276](https://github.com/ahliweb/omes/issues/276)): the allowlist is compared through the digest label the engine
recorded when the container was created, so it detects a manifest edited after the last apply and a container created
from a different configuration; it does not read the file back from inside the running proxy, so an in-place edit of
the mounted file is not detected. `skipped` says so on every run. There is also no runtime egress probe, no real
proxy-image run and no real rootless-daemon evidence (shim-tested only).

#### Isolation profile matrix (compose backend)

What each control is, who enforces it, and what verifies it today. "Declared"
means `compose.py` renders it; "default" means the renderer emits nothing and
Docker's default is the expectation.

| Control | Compose backend: declared as | Enforcing authority | Verified by `isolation-drift` | Not implemented yet (tracked in #276) |
|---|---|---|---|---|
| `cap_drop` | `["ALL"]`, always | Container engine (rootless Docker) | `capDrop` (running value equals declaration) | real-daemon evidence |
| `cap_add` | none, never rendered | Container engine | `capAdd` (any added capability is drift) | real-daemon evidence |
| seccomp | default (nothing rendered) | Container engine | `securityOpt.seccomp` flags an override only; the default is listed under `skipped` | proof the default profile is active |
| AppArmor | default (nothing rendered) | Host LSM via the container engine | `securityOpt.apparmor` flags an override only; the default is listed under `skipped` | proof the default profile is active |
| `no-new-privileges` | `security_opt`, always | Container engine / kernel | `noNewPrivileges` | real-daemon evidence |
| devices | none, never rendered | Container engine | `devices` (any mapping is drift) | `DeviceCgroupRules`, `DeviceRequests` |
| IPC namespace | default `private` (nothing rendered) | Container engine / kernel | `ipcMode` (`host`, `container:*`, `shareable`, `none` are drift) | none beyond real-daemon evidence |
| privileged / host PID / host network | impossible to declare (schema and `validate_compose_spec` refuse) | OMES validation, then the engine | `privileged`, `pidMode`, `networkMode` | real-daemon evidence |
| egress | `egress: "open"` (default), `"none"` (`internal: true`) or `"allowlist"` (agent on an `internal: true` network plus a proxy sidecar, section 9.6) | Container engine network (Docker `internal`) | `network.internal`, `network.attached` (agent) and the sidecar codes of section 9.7.1 | runtime egress probe, in-container allowlist read-back |

For the systemd backend the equivalent controls are the hardening profile units
and, for egress, the opt-in `hermes-restricted` module
(`IPAddressDeny=any`); `isolation-drift` does not cover that backend (it exits
2). Logical isolation (Hermes sessions, memory, worktrees) is Hermes-owned and is
not inspected.

Limits (Not implemented yet, tracked in
[#276](https://github.com/ahliweb/omes/issues/276)): the check proves the
configuration the container engine holds, not runtime behavior (no egress packet
probe); the sidecar allowlist is compared through its creation-time digest label
(section 9.7.1); cleanup of orphaned networks and compose projects (as opposed to
containers, section 9.8) is not implemented; it is
not run by any scheduled job (a timer is not implemented yet, tracked in
[#276](https://github.com/ahliweb/omes/issues/276); `omes agent doctor` runs
it on demand, section 11.1); and it has been
exercised only against the Docker shim, never a real rootless daemon (see
section 12). The new hardening fields are asserted from Docker's documented
`docker inspect` output, not observed live.

### 9.8 Orphan cleanup and workspace retention for OMES-owned workloads (issue #276)

```bash
omes agent cleanup check [--retention-days N] [--include-running] [--json]
omes agent cleanup apply [--retention-days N] [--include-running] [--dry-run] [--yes] [--correlation-id ID] [--json]
```

Implemented in [`lib/omes/py/agent/cleanup.py`](../lib/omes/py/agent/cleanup.py). `check` is strictly read-only (fixed
argv `docker ps -a --filter label=...` and `docker inspect`, stdin closed, bounded timeout, plus filesystem `lstat`
and `scandir`). `apply` is explicit and opt-in; nothing runs it on a schedule or from `omes agent doctor`. Authority:
OMES/OS host and container lifecycle hygiene. Hermes sessions, memory and worktrees are Hermes-owned and are never
inspected or removed here.

**Ownership is proven, never inferred.** Anything without OMES's own marker is "not ours" and is listed under
`notOwned` as informational, never removed:

| Resource | Proof of OMES ownership | Otherwise |
|---|---|---|
| Container | the engine reports label `com.ahliweb.omes.managed=true`, label `com.ahliweb.omes.instance` equal to this installation's identifier (a digest of its state directory), a known `com.ahliweb.omes.component` (`agent`, `shared-agent`, `egress-proxy`), and a `com.ahliweb.omes.project` equal to the Compose project label the engine itself recorded | `CONTAINER_FOREIGN_INSTANCE` (another OMES installation on the same daemon) or `CONTAINER_OWNERSHIP_UNPROVEN` |
| Workspace | a real directory (not a symlink) owned by the invoking user, directly under `<state>/agents/<agent>/workspaces/<id>/`, with a regular same-owner `.omes-workspace.json` marker whose `schema`, `agent`, `id` and `instance` all match | `WORKSPACE_OWNERSHIP_UNPROVEN` (no marker, forged or mismatched marker, symlink, other owner, wrong name) |

An **orphan** is an owned container whose name is not in the set of containers the *current, valid* agent manifests
declare (`ORPHAN_AGENT_ABSENT`: its agent has no manifest, for example after `remove` failed halfway;
`ORPHAN_SERVICE_NOT_DECLARED`: for example a proxy sidecar left behind after a manifest moved from `allowlist` to
`none`). If any manifest cannot be read or validated, the declared set is incomplete: the whole report is `unknown`,
no container is classified, and `apply` refuses (a broken manifest must never turn a live container into an
"orphan").

An agent that still has an OMES state directory but no manifest is not provably gone (`omes agent remove` deletes that
directory), so its containers, and any shared container while such an agent exists, are reported as
`CONTAINER_AGENT_STATE_PRESENT` and never removed: restore the manifest or run `omes agent remove`.

**Retention policy** (the most conservative defaults; a flag overrides, never below 1 day, at most 3650):

- Default window: **30 days**.
- Orphan container: removable only when stopped for longer than the window (measured from when it stopped, or from
  creation if it never ran). Inside the window it is reported as `CONTAINER_RETAINED_WITHIN_WINDOW` with an
  `eligibleAt`. A **running** orphan is reported (`CONTAINER_RUNNING_REQUIRES_FLAG`) and is stopped and removed only
  with `--include-running`, and only after the same window measured from creation. Unreadable times or state are
  `CONTAINER_AGE_UNKNOWN` / `CONTAINER_STATE_UNKNOWN` and never removable.
- Workspace: expired when the newest of the marker `createdAt` and the newest file modification time inside it is
  older than the window. A marker with `"hold": true` is exempt (`WORKSPACE_HELD`, the legal-hold hook). A tree that
  crosses a filesystem or mount point, is unreadable, or has more than 50000 entries is reported
  (`WORKSPACE_TREE_UNSAFE`, `WORKSPACE_TREE_TOO_LARGE`) and never removed.

**Today OMES creates no temporary agent workspaces.** The marker writer (`cleanup.write_marker`) is the only
sanctioned way to produce an OMES-owned workspace and nothing in `omes agent apply` calls it yet, so on a real host
the workspace half finds nothing until a creator exists (Not implemented yet, tracked in
[#276](https://github.com/ahliweb/omes/issues/276)). Agent data directories (`<state>/agents/<name>/data`), `HERMES_HOME`,
backups and `compose-backups/` are never candidates.

`apply` flow (AGENTS.md section 3): fresh `check` (an `unknown` result is refused, exit 4) -> rootless-daemon
preflight when a container is involved (exit 4 on a rootful daemon) -> `--dry-run` prints the plan and changes nothing,
otherwise `--yes` (or an interactive `y`) is required -> an audit record is written **before** the first mutation (an
unwritable audit log refuses the run) -> for every target the ownership proof is re-run immediately before touching it
(a changed target is `skipped_changed`) -> removal -> verification. Containers: `docker stop --time 30 <full id>` (only
for a running orphan) then `docker rm <full id>`, then a `docker inspect` that must report the container gone; no
`-f`, no `-v`, and no volume, network, image or bind-mounted host path is removed. **No signal is ever sent to a host
process.** Workspaces: unlink without following symlinks and without crossing a filesystem boundary, the marker
removed last so a partial failure stays provably OMES-owned and can be retried, then a check that the path is gone.

Evidence and classification (`--json` on stdout, diagnostics on stderr): `operation` (`agent.cleanup.check` or
`agent.cleanup.apply`, a CLI operation only: it is **not** in the Control Center safe-operation allowlist),
`correlationId` (`--correlation-id` or generated), `idempotencyKey` (`planDigest`, a sha256 of the sorted targets and
policy; a second run finds nothing left), per-target `outcome` (`removed`, `already_absent`, `skipped_changed`,
`failed`, `verify_failed`), `verified`, and `retry` (`none`, `retryable`, `manual`). A timeout or a failed `docker rm`
is never reported as success. The hash-chained audit log is `<state>/audit/agent-cleanup.jsonl` (same record shape as
the jobs audit log; identifiers, codes and counts only, never command output).

Exit codes: `check` 0 only for `ok`, 7 for `findings` and `unknown`; `apply` 0 for `ok`, `noop` and `dry_run`, 2 for a
bad flag, 4 for a refused precondition, 1 for a missing confirmation, 6 when a removal failed, 7 when a removal could
not be verified.

**Secure deletion: what is and is not guaranteed.** Removal means unlinking files and deleting a container through the
engine. It does **not** overwrite data blocks. Contents may remain recoverable from the storage device, from journal
or copy-on-write metadata, from snapshots, from backups taken earlier, and on SSDs from wear-levelled cells. Data that
must not survive needs encryption at rest and key destruction, which OMES does not provide here. The only guarantee
is that the verified path or container no longer exists afterwards. The threat model is the invoking user's own
account: a process running as the same user could race a path swap between verification and removal; this is not a
defence against that.

Not implemented yet (tracked in [#276](https://github.com/ahliweb/omes/issues/276)): cleanup of orphaned networks and
volumes, orphan **host** processes (deliberately not provided: OMES sends no signal to host processes), a schedule or
`omes agent doctor` wiring for cleanup, a workspace creator, and real rootless-daemon evidence (shim-tested only).

## 11. `omes doctor` integration and `omes agent logs` (compose)

### 11.1 `omes doctor` integration (issue #87/#96 follow-up)

`omes agent doctor` (`lib/omes/py/agent/cli.py`'s `cmd_doctor`) reports
**every deployed agent** - every name under the agent state directory,
`lib/omes/py/agent/paths.py`'s `agents_state_dir()` (`<state-dir>/agents/`)
- with its current lifecycle state and a health summary, entirely
read-only and bounded by `OMES_HEALTH_TIMEOUT` (default 10s) per agent.
It reuses the exact same health implementations `omes agent health`
uses - `lib/omes/py/agent/health.py` for `backend: "systemd"`,
`lib/omes/py/agent/compose_health.py` for `backend: "compose"` - rather
than a third health mechanism. A missing/invalid manifest for a
still-declared agent is reported as `"ok": false` with an `error` field,
never a crash of the whole report:

```json
{"agents": [{"name": "researcher", "state": "healthy", "backend": "systemd", "serviceMode": "user", "ok": true, "ready": true, "connected": true, "health": {"layers": {"...": "..."}}}], "ok": true}
```

`bin/omes`'s top-level `cmd_doctor` (`docs/cli.md` section 4) calls this
automatically - via the existing generic extension-command loader
(`_omes_run_extension_command agent doctor --json`, the same mechanism
`lib/omes/cmd/README.md` already documents for every `lib/omes/cmd/*.sh`
file; **no second doctor-hook mechanism was invented** for this) -
whenever `lib/omes/cmd/agent.sh` is present and at least one agent has
ever been declared (an install with no agents ever run is entirely
unaffected: no extra check, no extra line). Each agent becomes one
`agent:<name>` row (`OK` when the agent reports `ready`, `WARN`
otherwise, mirroring the existing `module_doctor` convention where a
degraded dependency is advisory, not a hard `FAIL` that blocks the whole
platform doctor run) in `omes doctor`'s own check list and JSON `checks`
array - see `docs/cli.md`'s `omes doctor` and `omes agent doctor`
sections for the exact schema, and
[`tests/py/agent/test_cli.py`](../tests/py/agent/test_cli.py) /
[`tests/integration/agent.bats`](../tests/integration/agent.bats) for the
tests.

For `backend: "compose"` agents, `omes agent doctor` also runs the
read-only isolation-drift check of section 9.7 (the same
`isolation_drift.check`, the same fixed-argv `docker inspect` / `docker network inspect` calls,
the same `OMES_HEALTH_TIMEOUT` bound; nothing is mutated) and adds an
`isolationDrift` object to each agent entry:

```json
{"status": "ok", "container": "omes-agent-researcher", "findings": [], "unverified": [], "reason": null}
```

`status` is `ok`, `drift`, `unknown` (daemon unreachable, container absent
or stopped, inspect failed or malformed, or a field not observed; never
reported as `ok`) or `not_applicable` (non-compose backend, where the check
is not implemented; never reported as `ok`). Effect on the report: `ok` and
`not_applicable` leave the agent's `ok` as health decided it; `drift` and
`unknown` set the agent's `ok` to `false` and add a `warning` field (never
an `error`), so the row reads `WARN` and the top-level `omes doctor` row is a
`WARN` that names the drift status. The process exit code is unchanged:
`omes agent doctor` always exits `0`; read `agents[].isolationDrift.status`
(or run `omes agent isolation-drift`, which exits `7` for `drift` and
`unknown`) to act on it. Agents with no drift behave exactly as before. A
scheduled run is not implemented yet (tracked in #276).

This intentionally does **not** detect "manifest edited since last
apply" drift - see section 12.

### 11.2 `omes agent logs` for `backend: "compose"` (issue #96 follow-up)

`lib/omes/cmd/agent.sh`'s `logs` subcommand now branches on the agent's
`spec.backend` (read via a small manifest lookup, mirroring the existing
`_agent_manifest_service_mode` helper): `backend: "systemd"` is
unchanged (a plain `journalctl` passthrough scoped to the agent's own
unit); `backend: "compose"` resolves the agent's `project`/`composeFile`
via `omes agent plan --json` and runs

```bash
docker compose -p <project> -f <compose file> logs --no-color --tail <n>
```

`--tail` defaults to `200`; `--follow` is accepted but **never** the
default - `omes agent logs <name>` always returns rather than streaming
forever, matching the same "no unbounded default" posture the rest of
OMES's CLI already holds (`docs/cli.md` section 1). Any other arguments
are passed through to `docker compose logs` verbatim.
`tests/shims/docker` gained `SHIM_DOCKER_COMPOSE_LOGS_EXIT` for testing
the failure path; see
[`tests/integration/agent-compose.bats`](../tests/integration/agent-compose.bats).

## 12. Left for follow-up (not satisfied by this PR)

This list is trimmed to what actually remains after this revision
(`Part of #87`, `Part of #96`); resolved items now live in section 11 and
section 9.4/7a above rather than here.

- **Ubuntu Server 24.04 / Linux Mint VM evidence**: this environment has
  no VM to run a real `systemctl`/`hermes` install against, and no
  rootless Docker daemon to run a real `docker compose up`/`ps`/`exec`
  against; all testing here uses `tests/shims/systemctl`,
  `tests/shims/hermes`, and `tests/shims/docker`. There is no evidence
  yet of a real image pull by digest or real container resource-limit
  enforcement (`mem_limit`/`cpus`/`pids_limit`) on an actual rootless
  daemon. Real-host verification for both backends is tracked as
  follow-up (see the PR body).
- **Compose backend (#276) - real-daemon evidence and egress allowlist**:
  `omes agent isolation-drift`, `egress: "none"` and the `egress: "allowlist"`
  rendering are tested only against
  `tests/shims/docker`; there is no run against a real rootless daemon, so the
  `docker inspect` field names (including `CapAdd`, `SecurityOpt`, `Devices` and
  `IpcMode`) are asserted from Docker's documented output, not observed live (Not implemented yet, tracked in
  [#276](https://github.com/ahliweb/omes/issues/276)). A runtime egress probe,
  a real proxy image run is likewise Not implemented yet (tracked in #276). The sidecar drift check (section 9.7.1) and the orphan
  cleanup (section 9.8) are shim-tested only; the browser-worker isolation addendum (#294/#298) is
  Not implemented yet (tracked in #276).
- **Compatibility recording** (#83) and a dedicated **provenance**
  issue (#84) are referenced by `provenance.collect()` but not
  otherwise integrated here.
- **Coolify backend** remains out of scope by design (see
  docs/agent-orchestration-roadmap.md section 2.3 and issue #87's
  explicit non-goals).
- **Compose backend (#96) - named volumes**: only host bind-mounts under
  the agent's own state directory are supported (`spec.compose.volumes`
  has no notion of a Docker-managed named volume). `omes agent remove`
  passes `docker compose down --volumes` defensively for forward
  compatibility, but there is nothing for it to prune today.
- **Compose backend (#96) - `check_provider`'s reachability probe is not
  the literal `lib/omes/py/health/hermes.py` function**: section 9.4
  reuses `check_channel` verbatim, but the provider layer's HTTP call is
  reimplemented as a `docker compose exec -T ... curl` probe (see
  `lib/omes/py/agent/compose_health.py`) rather than executing
  `hermes.py`'s own `check_provider` function unmodified inside the
  container, because that function calls a stdlib `httpjson` import path
  that assumes a host-reachable Python environment, not a guarantee any
  agent image makes. The probe reports the same layer_result/status
  contract, but is a container-adapted equivalent, not a literal call
  into the same function object - a genuine "run `hermes.py`'s exact
  Python code inside an arbitrary agent image" would additionally
  require shipping (or vendoring) `lib/omes/py/health` into every agent
  image, which this PR does not do.
- **`omes doctor` integration is per-agent state, not per-manifest
  drift**: `omes agent doctor`/`omes doctor` report the *current*
  lifecycle state and live health of every agent under the state
  directory; they do not detect a manifest that was edited after the
  last `apply` (i.e. "declared spec no longer matches what is running").
  For compose agents, `omes agent isolation-drift` (section 9.7, issue
  #276) now compares the declared isolation posture with the running
  container on demand; `omes agent doctor` runs it for compose agents
  (section 11.1) but no timer does, and
  manifest-versus-last-applied drift for the systemd backend (and for
  compose fields other than isolation) is still not implemented.
