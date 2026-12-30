# Optional Podman backend feasibility

**PROPOSED; runtime NOT_RUN.** [#479](https://github.com/ahliweb/omes/issues/479) (2026-12-30); baseline 89e02e859ebec261e3605af2ba3cd09508fe0691. [ADR-0007](adr/0007-docker-access-policy.md) remains accepted. Native/systemd MVP and supported Docker backend #96 unchanged; #276 isolation and #362 signing have separate owners. [Scope](scope.md) and [architecture](architecture.md) remain authoritative.

OMES owns local lifecycle and compatibility. Assess optional read-only engine/version/OS capability with unknown fail-closed, OCI digest/platform, rootless UID/GID mapping and optional Quadlet. Podman Compose uses an external provider. No raw socket, global alias or arbitrary privileged operations; API socket grants the service user's power. Preserve Hermes upstream deployment topology. Rootless is not a sandbox for hostile workers.

| Check | Expected evidence | Status |
| --- | --- | --- |
| Discovery | authorized, read-only scoped metadata; unknown unsupported | NOT_RUN |
| Lifecycle | pinned OCI image, health/DNS/port, restart and cleanup | NOT_RUN |
| Isolation | no arbitrary privilege/socket, untrusted workers in disposable VM | NOT_RUN |
| Worker contract | unauthorized/replay rejected; #362 owns signing evidence | NOT_RUN |
| Recovery | no dual writer; isolated restore and Docker/native fallback verified | NOT_RUN |

Only synthetic VM experiments after specific approval. Record exact SHA, engine/provider, OCI platform/digest, redacted evidence, elapsed time and resource baseline. Unsupported capabilities remain disabled. Proposal does not establish installer support, management UI parity or signed-worker proof. Separate ADR and atomic implementation issues after evidence and review. No runtime change.
## References / Referensi

- [Podman CLI](https://docs.podman.io/en/latest/markdown/podman.1.html)
- [Compose provider](https://docs.podman.io/en/latest/markdown/podman-compose.1.html)
- [Podman API service](https://docs.podman.io/en/latest/markdown/podman-system-service.1.html)
- [Quadlet](https://docs.podman.io/en/latest/markdown/podman-systemd.unit.5.html)
- [OCI specification](https://github.com/opencontainers/image-spec)
- [Rootless Docker](https://docs.docker.com/engine/security/rootless/)
- [GitHub runner requirements](https://docs.github.com/en/actions/hosting-your-own-runners/managing-self-hosted-runners/about-self-hosted-runners)
