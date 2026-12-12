# Integrasi orkestrasi agent dan CI/CD portabel

## Metadata

- Version: `v1.0.0`
- Last updated: `2026-12-12`
- Changeset: `Rencana penguatan CI/CD hybrid.`
- Tipe: `referensi`

Status: usulan implementasi; keputusan pemilik eksplisit tetap berlaku. Pelacak: https://github.com/ahliweb/omes/issues/463.

## Lingkup (P1)

Orkestrasi agent hanya meminta job, tidak menjadi pemberi approval. Definisikan adapter submit/status/cancel, correlation ID, idempotency key, durable task state, retry dan recovery; evidence exact SHA/pipeline digest, artifact dan status; bedakan NOT_RUN/stale/verified. Human gate dan release lock sebelum deploy; policy deny by default, agent tidak menerima production secret. Simulasi provider outage, duplicate dispatch dan resume tanpa deploy ganda. Pertahankan CI publik GitHub-hosted; adapter independen opsional.

## Acceptance criteria

Review AGENTS/ADR dan issue; gunakan script kanonik; bukti terikat SHA dan digest, NOT_RUN tidak verified; test failure/retry; check SUCCESS, approval manusia sesuai matriks, release lock dan rollback. Jangan ubah host, secret, role atau deploy tanpa prosedur. Update indeks dan changelog saat implementasi.

## Referensi

- [GitHub runner](https://docs.github.com/en/actions/reference/runners/self-hosted-runners)
- [Secure use](https://docs.github.com/en/actions/reference/security/secure-use)
- [Docker security](https://docs.docker.com/engine/security/)
- [NIST SSDF](https://csrc.nist.gov/pubs/sp/800/218/final), [SLSA](https://slsa.dev/)

## Changelog

### 2026-12-12 - v1.0.0

- Baseline roadmap; belum ada perubahan runtime.
