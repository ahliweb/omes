# Integrasi orkestrasi agent dan CI/CD portabel

## Metadata

- Version: `v1.1.0`
- Last updated: `2026-12-12`
- Changeset: `Integrasi DevSecOps dan batas penggunaan Ansible.`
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

## Ansible dan DevSecOps (validasi 2026-12-12)

Integrasi Ansible opsional melalui typed provider: capabilities/validate/inspect/plan/execute/verify/evidence sesuai kontrak yang disepakati. OMES tetap memiliki lifecycle hostnya sendiri; provider eksternal observe_only untuk resource OMES. Agent tidak menerima shell/extra-vars bebas atau secret; tidak menyetujui operasi sendiri. Uji tanpa provider, deny unauthorized operation, stale plan, duplicate request, rollback dan recovery.

DevSecOps end-to-end: threat model/data classification, review, secret/SAST/SCA dan IaC lint sesuai ekosistem, pin dependency/toolchain, SBOM/provenance/signing sesuai artifact, negative/integration/security test, release gate dan least privilege deployment, monitoring/drift/CVE/incident/rollback. Reuse pipeline kanonik dan kontrol existing; tidak menambah scanner redundan. Jika memakai Ansible, operator memakai reviewed role/inventory dan pinned isolated EE; check mode bukan sandbox, preview credential read-only, approval bound to plan/target/digest, no free-form shell/extra-vars, no secrets from PR. Uji syntax/lint, idempotence dua run dan postcondition. Bukti exact SHA/toolchain/policy/artifact digest, NOT_RUN bukan verified. Tidak ada runtime atau deployment lewat dokumen ini.

Referensi: [Ansible check mode](https://docs.ansible.com/projects/ansible/latest/playbook_guide/playbooks_checkmode.html), [SSDF](https://csrc.nist.gov/pubs/sp/800/218/final), [SLSA](https://slsa.dev/).

## Changelog

### 2026-12-12 - v1.1.0

- Rencana DevSecOps/Ansible dan acceptance criteria.

### 2026-12-12 - v1.0.0

- Baseline roadmap; belum ada perubahan runtime.
