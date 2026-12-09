🇮🇩 Bahasa Indonesia · 🇬🇧 [English (source)](hermes-ai-management-capability-matrix.md)

<!-- i18n-source-hash: sha256:b891011f28659ff22308703f508b5ae71aee3353a7637a25500fd42f5503c6de -->

# Matriks Kapabilitas Manajemen AI Hermes (pin `v2026.9.24`)

**Versi dokumen:** v1.0.0 · **Terakhir diperbarui:** 2026-12-10 · **Status:** riset dan bahan keputusan untuk [ADR-0038](adr/0038-operator-only-hermes-ai-management-boundary.md) yang berstatus **Proposed**; bukan implementasi dan bukan kapabilitas yang sudah dirilis. Issue: [#343](https://github.com/ahliweb/omes/issues/343); pelacakan implementasi: [#344](https://github.com/ahliweb/omes/issues/344).
**Document changeset:** v1.0.0 menambah matriks fitur berversi untuk kapabilitas manajemen Hermes-native (64 baris), kosakata klasifikasi, daftar sumber bertanggal akses, temuan utama untuk #344, ringkasan tenancy dan Gate TI-1, pemetaan model ancaman, dan prosedur verifikasi ulang. Tidak ada perubahan perilaku runtime, kontrak, entri allowlist, atau berkas model ancaman.
**Baseline:** Hermes Agent `v2026.9.24` (v0.21.5), pin di [`lib/omes/versions.sh`](../lib/omes/versions.sh) baris 46. `main` upstream tidak dipakai.
**Metode bukti:** dokumentasi upstream dibaca pada tag yang dipin pada 2026-12-10 (daftar di bagian 3) ditambah berkas repositori yang dikutip sebagai `file:line`. **Tidak ada yang dijalankan pada instalasi Hermes yang hidup.** Karena itu setiap baris di bawah berasal dari dokumentasi atau repositori, bukan terverifikasi langsung. Baris berstatus `UNVERIFIED` tidak punya antarmuka terdokumentasi, terstruktur, atau terkonfirmasi versi sama sekali.

## 1. Tujuan dan batas

[ADR-0038](adr/0038-operator-only-hermes-ai-management-boundary.md) (Proposed) mencatat keputusan pemilik 2026-12-10 bahwa aksi manajemen AI Hermes yang diekspos lewat AWCMS Control Center bersifat **hanya operator** di tingkat host, tanpa akses tulis per tenant sampai isolasi runtime per tenant terbukti. Matriks ini adalah bukti keputusan itu dan masukan kontrak untuk [#344](https://github.com/ahliweb/omes/issues/344): ia mendaftar setiap kapabilitas manajemen Hermes-native, menyatakan apakah OMES boleh mengamatinya, mengubahnya lewat job allowlist bertipe, harus melewatkannya lewat persetujuan, atau tidak boleh mengeksposnya, dan menyebut buktinya.

Dokumen ini **tidak** menambah operasi ke allowlist operasi aman, tidak mengubah `contracts/`, dan tidak mengklaim kemampuan create, read, update, atau delete apa pun. Hermes memiliki runtime; OMES memiliki job host bertipe dan bukti read-only; AWCMS memiliki otorisasi operator, persetujuan, dan layar tinjauan ([AGENTS.md](../AGENTS.md) bagian 2).

## 2. Cara membaca matriks

**Kelas** (apa yang boleh dilakukan Control Center, hanya operator pada semua kasus):

| Kelas | Arti |
|---|---|
| `RO` | Pengamatan read-only lewat antarmuka Hermes yang didukung dengan allowlist kunci atau perintah tertutup, disanitasi dan berlabel `configured` (bukan `effective`). |
| `TM-E` | Mutasi bertipe yang dicakup operasi yang **sudah ada** di allowlist dan punya pemetaan runner. |
| `TM-F` | Mutasi bertipe yang memerlukan job allowlist **di masa depan**, ditambahkan contract-first. Hanya yang membatasi (memperketat). Belum diimplementasikan. |
| `AR` | Perlu persetujuan: memperluas kewenangan, biaya, atau eksposur, atau memindahkan data sensitif. Memerlukan job bertipe di masa depan plus persetujuan eksplisit pemilik dan berada di luar tahap pertama. Belum diimplementasikan. |
| `NA` | Tidak tersedia bagi Control Center: tidak ada antarmuka aman yang didukung, antarmuka memerlukan kredensial yang memberi lebih dari aksinya, konten bersifat privat atau tidak tepercaya, atau kapabilitas tetap Hermes-native. |

**Status** (kekuatan bukti): `repo+doc` didukung kode atau dokumen repositori dan halaman upstream pada pin; `repo` hanya oleh repositori; `doc` hanya oleh dokumentasi upstream pada pin (tidak terverifikasi langsung); `UNVERIFIED` tidak punya antarmuka terstruktur terdokumentasi, atau nama kunci atau efeknya belum terbukti pada pin. Baris `RO` berstatus `UNVERIFIED` adalah kandidat yang **tidak boleh diimplementasikan #344** sebelum diverifikasi di host disposable.

**Pelacakan.** Job atau layar OMES yang belum ada ditulis "Not implemented yet (tracked in #344)" (atau issue yang disebut di sel). Kelas menyebut kemungkinan, bukan janji.

**Kode bukti.** `S1` sampai `S13` adalah halaman upstream di bagian 3. Bukti repositori berupa berkas dan baris. Nomor baris dokumentasi tidak dipakai untuk halaman upstream karena halaman itu teks hidup pada sebuah tag.

## 3. Daftar sumber (tanggal akses 2026-12-10)

Halaman dibaca dari tag `v2026.9.24` (teks mentah berkas repositori, bukan salinan yang dirender atau diringkas). Pernyataan tentang Hermes di bawah adalah isi halaman ini pada tag; `main` upstream berbeda (lihat catatan pin di [docs/research/openbot-hermes-reference-2026-11-25.md](research/openbot-hermes-reference-2026-11-25.md)).

| ID | Halaman pada tag `v2026.9.24` | Judul |
|---|---|---|
| S1 | [reference/cli-commands.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/reference/cli-commands.md) | CLI Commands Reference |
| S2 | [user-guide/profiles.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/profiles.md) | Profiles |
| S3 | [reference/toolsets-reference.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/reference/toolsets-reference.md) | Toolsets Reference |
| S4 | [user-guide/features/skills.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/skills.md) | Skills System |
| S5 | [user-guide/features/memory.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/memory.md) | Persistent Memory |
| S6 | [user-guide/features/cron.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/cron.md) | Scheduled Tasks (Cron) |
| S7 | [user-guide/sessions.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/sessions.md) | Sessions |
| S8 | [user-guide/configuration.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/configuration.md) | Configuration |
| S9 | [user-guide/security.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/security.md) | Security |
| S10 | [user-guide/features/api-server.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/api-server.md) | API Server |
| S11 | [user-guide/features/delegation.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/delegation.md) | Subagent Delegation |
| S12 | [user-guide/features/web-dashboard.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/web-dashboard.md) | Web Dashboard |
| S13 | [user-guide/features/acp.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/acp.md) | ACP |

Bukti repositori terkait: [docs/hermes-integration.md](hermes-integration.md) bagian 17.1 sampai 17.3, 18, dan 19, [docs/hermes-backup.md](hermes-backup.md), [docs/agent-deployment.md](agent-deployment.md) bagian 9.7, [docs/multi-agent-control-patterns.md](multi-agent-control-patterns.md), [docs/control-center-contracts.md](control-center-contracts.md), [docs/control-center-ai-ux-contract.md](control-center-ai-ux-contract.md), [docs/browser-transfer-compatibility-matrix.md](browser-transfer-compatibility-matrix.md) bagian 4.

## 4. Ringkasan

64 baris. Kelas: `RO` 23, `TM-E` 1, `TM-F` 8, `AR` 5, `NA` 27. Status: `repo+doc` 14, `repo` 5, `doc` 34, `UNVERIFIED` 11. 48 baris bertumpu pada dokumentasi upstream (dengan atau tanpa bukti repositori) dan tidak terverifikasi langsung.

## 5. Matriks

### A. Identitas runtime, kesehatan, dan siklus hidup

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-01 | Versi Hermes terpasang | `hermes --version` | `RO` | Sudah ada sebagai pembacaan health; baseline dipin di `lib/omes/versions.sh:46`. | `hermes_adapter.py:74`; S1 global options | `repo+doc` |
| M-02 | Pemeriksaan mandiri runtime | `hermes doctor` | `RO` | Sudah ada sebagai lapisan health Hermes. | `hermes_adapter.py:87`; S1 `hermes doctor` | `repo+doc` |
| M-03 | Status layanan gateway | `hermes gateway status` | `RO` | Sudah ada sebagai lapisan health Hermes. | `hermes_adapter.py:117`; S1 `hermes gateway` | `repo+doc` |
| M-04 | Konektivitas per kanal (Telegram, Slack, dan lainnya) | No structured CLI output documented; `hermes status` is text; dashboard `GET /api/messaging/platforms` needs dashboard auth | `NA` | Not implemented yet (tracked in #344). Sumber CLI terstruktur tanpa kredensial harus diverifikasi lebih dulu. | S1 `hermes status`; S12 Admin endpoints | `UNVERIFIED` |
| M-05 | Kesiapan rinci terotentikasi (`GET /health/detailed`) | API server, authenticated (bearer scheme; no read-only scope documented) | `NA` | Tidak dipakai. Kredensial bearer API server juga membuka toolset yang mencakup perintah terminal dan tidak ada scope yang lebih sempit terdokumentasi (ADR-0038 aturan 4); OMES membaca health lewat CLI. | S10 `GET /health/detailed`, Authentication | `doc` |
| M-06 | Start, stop, restart gateway | `hermes gateway start|stop|restart` | `TM-F` | Nama `start`, `stop`, `restart` ada di enum `operation-request` tetapi runner tidak memetakan argv untuk ketiganya. Not implemented yet (tracked in #344). | `operation-request.schema.json:47-57`; `runner.py:110-112`; S1 `hermes gateway`; ADR-0019 | `repo+doc` |
| M-07 | Backup path yang dikelola OMES (job `backup`) | Not a Hermes feature | `TM-E` | Job allowlist yang sudah ada (`omes backup --json --yes`). Mencakup path yang dikelola OMES, bukan data internal Hermes. | `runner.py:92-93`; `docs/hermes-integration.md` section 19 | `repo` |
| M-08 | Backup atau restore state Hermes (ekspor profil, runtime penuh) | `hermes backup`, `hermes import`, `hermes profile export|import` | `AR` | Delegasi CLI lokal sudah ada (`omes agent-backup`, ADR-0020) tetapi belum ada job allowlist. Job di masa depan akan membawa kredensial, memori, dan sesi sehingga perlu flag cakupan eksplisit plus persetujuan. Not implemented yet (tracked in #344). | `docs/hermes-backup.md:65-66`; S1 `hermes backup`, `hermes import` | `repo+doc` |
| M-09 | Memperbarui Hermes di tempat | `hermes update` | `NA` | Tidak diekspos. Baseline berpindah lewat perubahan yang ditinjau dengan digest installer terverifikasi (ADR-0006, ADR-0026); operasi `update` tidak memetakan argv. | `lib/omes/versions.sh:46-48`; `runner.py:110-112`; S1 `hermes update` | `repo+doc` |

### B. Model dan provider

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-10 | Provider terkonfigurasi (non-rahasia) | `hermes config get model.provider --json` | `RO` | Sudah ada di dalam `omes health ai-privacy` (allowlist kunci tertutup). | `provenance/versions.py:75`; S1 `hermes config get` | `repo+doc` |
| M-11 | Nama model default terkonfigurasi | OMES allowlist uses `model.name`; the pinned CLI reference example reads `model.default` | `RO` | Kunci mana yang kanonik pada pin belum terbukti. Periksa sebelum #344 membacanya. Not implemented yet (tracked in #344). | `provenance/versions.py:76`; S1 `hermes config get` | `UNVERIFIED` |
| M-12 | Provider fallback (hanya keberadaan) | `hermes fallback list`; keys `fallback_model`, `fallback_providers` | `RO` | Sudah ada hanya sebagai sinyal keberadaan; nilainya tidak diinterpretasi. | `provenance/versions.py:78-79`; S1 `hermes fallback` | `repo+doc` |
| M-13 | Pin model dan provider delegasi | `delegation.model`, `delegation.provider` | `RO` | Sudah ada (`omes health agent-runtime`). `delegation.base_url` dan `delegation.api_key` sengaja tidak dapat dibaca. | `hermes_config.py:60-70`; S11 Model Override | `repo+doc` |
| M-14 | Katalog provider dan daftar model per provider | `hermes model` (interactive wizard); `GET /api/model/options` (bearer) | `NA` | Tidak diekspos: jalur CLI interaktif dan menangani kredensial, jalur API memerlukan kunci full-toolset. | S1 `hermes model`; S10 `GET /api/model/options` | `doc` |
| M-15 | Mengubah provider atau model default | `hermes config set model.provider ...`; `/model --global` | `AR` | Job bertipe di masa depan atas enumerasi provider yang sudah terkonfigurasi, melalui evaluator egress, tanpa kredensial di payload (ADR-0038 aturan 6). Not implemented yet (tracked in #344). | S1 `hermes model`, `hermes config set`; ADR-0029 | `doc` |
| M-16 | Menambah atau mengubah kredensial provider, login OAuth, pool kredensial | `hermes model`, `hermes auth`, `hermes secrets`, `hermes config set UPPER_SNAKE` (writes `.env`), dashboard `PUT /api/env` | `NA` | Tidak pernah lewat Control Center. Operator memasukkan kredensial di host; OMES hanya merujuknya lewat `secret_reference` (#354). | S1 `hermes auth`, `hermes secrets`, `hermes config set`; S12 `PUT /api/env`; AGENTS.md section 3 | `doc` |
| M-17 | Jendela rate-limit provider, token, biaya, dan analitik aktivitas | `hermes usage --json`; `hermes insights` (no JSON documented); `hermes sessions stats` | `NA` | Dilaporkan sebagai `unknown`, tidak pernah nol. `hermes usage` melakukan panggilan jaringan dengan kredensial provider operator; OMES tidak pernah menjalankannya. Kebijakan biaya milik AWCMS (#359). | `docs/hermes-integration.md:733-734`; S1 `hermes usage`, `hermes insights` | `repo+doc` |

### C. Skill

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-18 | Inventaris skill terpasang | `hermes skills list` (no `--json` documented); `GET /v1/skills` (bearer) | `RO` | Not implemented yet (tracked in #344). Perlu sumber yang dapat dibaca mesin dan terverifikasi; nama dan deskripsi adalah teks tidak tepercaya (ADR-0038 aturan 7). | S1 `hermes skills`; S10 Skills and toolsets discovery | `UNVERIFIED` |
| M-19 | Menonaktifkan skill | Config key `skills.disabled` is named once in the CLI reference; `hermes skills config` is interactive | `TM-F` | Pengetatan. Semantik kunci dan waktu berlaku tidak terdokumentasi selain satu penyebutan. Not implemented yet (tracked in #344). | S1 `hermes config set`, `hermes skills config` | `UNVERIFIED` |
| M-20 | Mengaktifkan skill | `hermes skills config`; dashboard `PUT /api/skills/toggle` | `AR` | Memperluas kewenangan agen; di luar tahap pertama. Not implemented yet (tracked in #344). | S1 `hermes skills`; S12 `PUT /api/skills/toggle` | `doc` |
| M-21 | Memasang, memperbarui, atau mengaudit skill dari hub, tap, atau URL | `hermes skills install|update|check|audit` (direct URL, `--force`) | `NA` | Tidak diekspos: unggah skill sembarang dan konten pihak ketiga yang belum ditinjau (AM-10). | S1 `hermes skills` | `doc` |
| M-22 | Perubahan skill oleh agen dan curator | Agent `skill_manage` actions; `hermes curator status|run|pause|pin|archive` | `NA` | Hanya Hermes-native. Agen dapat mengubah atau menghapus skill apa pun; keluaran JSON untuk status curator tidak terdokumentasi. | S4 Skills System; S1 `hermes curator` | `doc` |

### D. Tool, ekstensi, dan persetujuan

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-23 | Permukaan tool ACP terkonfigurasi | `platform_toolsets.acp`, `agent.disabled_toolsets` | `RO` | Sudah ada (`omes health acp`), berlabel `configured`. | `acp_posture.py:100-101`; `docs/hermes-integration.md:633`; S13 | `repo+doc` |
| M-24 | Tool aktif per platform (non-ACP) | `hermes tools --summary` (text); `platform_toolsets.*` | `RO` | Not implemented yet (tracked in #344). Nama kunci untuk platform selain ACP dan sumber terstruktur belum diverifikasi. | S3 Per-platform; S1 `hermes tools` | `UNVERIFIED` |
| M-25 | Menonaktifkan toolset di semua tempat | `agent.disabled_toolsets` (documented global switch applied after per-platform config) | `TM-F` | Pengetatan, hanya nama toolset yang dienumerasi. Not implemented yet (tracked in #344). | S8 Configuration (disabled_toolsets); S1 `hermes config set` | `doc` |
| M-26 | Mengaktifkan atau memperluas toolset | `hermes tools enable`, `platform_toolsets` | `AR` | Memperluas kewenangan; di luar tahap pertama. Not implemented yet (tracked in #344). | S3 Core Toolsets (`kanban` row), Relationship to `hermes tools` | `doc` |
| M-27 | Inventaris server MCP | `hermes mcp list` (no `--json` documented) | `RO` | Not implemented yet (tracked in #344). Definisi server dapat memuat perintah dan environment; hanya nama dan status aktif yang dapat diproyeksikan. | S1 `hermes mcp` | `UNVERIFIED` |
| M-28 | Menambah, menghapus, atau mengonfigurasi ulang server MCP, plugin, dan hook shell | `hermes mcp add|remove`, `hermes plugins install|enable`, `hermes hooks` | `NA` | Tidak diekspos: masing-masing membawa perintah, URL, environment, atau skrip (AM-10). | S1 `hermes mcp`, `hermes plugins`, `hermes hooks` | `doc` |
| M-29 | Membaca kebijakan persetujuan | `approvals.mode`, `approvals.cron_mode`, `approvals.unattended_mode`, `approvals.deny` | `RO` | Kunci belum ada di allowlist baca OMES. Menambahkannya adalah perubahan yang ditinjau. Not implemented yet (tracked in #344). | S9 Approval Modes | `doc` |
| M-30 | Memperketat mode persetujuan (`smart` ke `manual`) | `approvals.mode` (`smart`, `manual`, `off`) | `TM-F` | Pengetatan, hanya nilai terenumerasi; glob `approvals.deny` adalah teks bebas sehingga dikecualikan. Not implemented yet (tracked in #344). | S9 Approval Modes | `doc` |
| M-31 | Melonggarkan persetujuan (`mode: off`, `--yolo`) | `approvals.mode: off`, `--yolo` | `NA` | Tidak pernah diekspos. | S9 YOLO Mode; S1 global options | `doc` |
| M-32 | Menyelesaikan persetujuan run Hermes yang tertunda | `POST /v1/runs/{run_id}/approval` (bearer) | `NA` | Hermes-native. Persetujuan AWCMS atas job OMES bukan persetujuan Hermes dan tidak pernah menyelesaikannya (ADR-0038 aturan 5). | S10 `POST /v1/runs/{run_id}/approval` | `doc` |

### E. Memori

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-33 | Status provider memori | `hermes memory status` (no `--json` documented) | `RO` | Not implemented yet (tracked in #344). Perlu sumber terstruktur yang terverifikasi. | S1 `hermes memory` | `UNVERIFIED` |
| M-34 | Isi memori, ubah provider, reset memori | `MEMORY.md`/`USER.md` under the Hermes home; `hermes memory setup|off`; `POST /api/memory/reset` | `NA` | Tidak diekspos: data pribadi privat agen, reset destruktif. OMES tidak pernah membaca home Hermes. | S5 How It Works; S1 `hermes memory`; S12 Admin endpoints | `doc` |

### F. Sesi dan tugas

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-35 | Pohon tugas terdelegasi (observer read-only) | Observer events `hermes.observer.v1` | `RO` | Kontrak dan perakitan pohon sudah ada; itulah proyeksi read-only yang dipakai ulang. Ingesti langsung dan layar milik AWCMS. | `lib/omes/py/agent/orchestration.py`; `hermes-orchestration-tree.schema.json`; ADR-0028 | `repo` |
| M-36 | Daftar, metadata, dan statistik sesi | `hermes sessions list|stats`; `GET /api/sessions` (bearer) | `NA` | Tidak diekspos: sesi berada di penyimpanan privat; judul dan ID dapat memuat data pengguna. Struktur keluaran `stats` tidak terdokumentasi. | S1 `hermes sessions`; S10 Sessions API | `doc` |
| M-37 | Transkrip sesi, ekspor, pencarian, prune, hapus, perbaikan | `hermes sessions export|prune|delete|repair`; `GET /api/sessions/{id}/messages` | `NA` | Tidak diekspos: prompt dan transkrip mentah (ADR-0029); retensi adalah keputusan kebijakan operator dan AWCMS. | S1 `hermes sessions`; S7 Export Sessions; S10 Sessions API | `doc` |
| M-38 | Memulai run atau chat agen, menghentikan run | `hermes chat`; `POST /v1/runs`; `POST /v1/runs/{run_id}/stop` (bearer) | `NA` | Tidak ada konsol chat agen atau pengiriman run sembarang (cakupan #344). Menghentikan run yang sedang berjalan tetap menjadi butir tinjau ulang. | S1 `hermes chat`; S10 Runs API | `doc` |
| M-39 | Papan dan tugas Kanban | `hermes kanban boards list --json`, `list --json`, `show --json` | `NA` | Tidak diekspos: isi tugas dan komentar adalah data agen di penyimpanan papan privat. | S1 `hermes kanban` | `doc` |

### G. Cron dan penghentian darurat

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-40 | Inventaris dan kesehatan job cron | `hermes cron list|status|doctor` (no `--json` documented; `doctor` exits non-zero on issues) | `RO` | Not implemented yet (tracked in #344). Nama dan prompt job adalah teks bebas tidak tepercaya; proyeksikan ID, jadwal, status, dan run terakhir saja. | S1 `hermes cron`; S6 | `UNVERIFIED` |
| M-41 | Menjeda atau melanjutkan satu job cron | `hermes cron pause|resume <id>` | `TM-F` | Dapat dibalik. Gunakan ID job yang opaque, jangan nama (nama ambigu). Not implemented yet (tracked in #344). | S1 `hermes cron`; S6 name-based lookup | `doc` |
| M-42 | Membuat, mengubah, menjalankan, atau menghapus job cron | `hermes cron create|edit|run|remove`; `POST /api/jobs` | `NA` | Tidak diekspos: prompt, skill, dan target pengiriman adalah teks bebas untuk agen yang berkemampuan tool (AM-09). | S1 `hermes cron`; S10 Jobs API | `doc` |
| M-43 | Penghentian darurat global untuk pekerjaan terjadwal baru | `hermes pause [--reason ...]`, `hermes resume` | `TM-F` | Kandidat penonaktifan darurat. Tidak mematikan pekerjaan yang sedang berjalan, dan run cron manual tetap berjalan saat dijeda. Not implemented yet (tracked in #344). | S1 `hermes pause`; S6 Pausing everything | `doc` |
| M-44 | Membaca kembali status dijeda | No read command documented | `NA` | Sampai ada pembacaan kembali yang terdokumentasi, keberhasilan penghentian darurat adalah `unknown` (ADR-0038 aturan 8, AIM-09). | S1 `hermes pause`; S6 | `UNVERIFIED` |

### H. Kanal, akses, dan pesan

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-45 | Baca pairing dan allowlist, setujui pairing, ubah allowlist | `hermes pairing list|approve`; `*_ALLOWED_USERS` in `.env` | `NA` | Tidak diekspos: daftar memuat ID pengguna platform (data pribadi); approve memberi akses; allowlist berada di berkas kredensial. | S1 `hermes pairing`; S9 User Authorization | `doc` |
| M-46 | Mencabut pengguna yang dipasangkan | `hermes pairing revoke <platform> <user-id>` | `TM-F` | Pengetatan. ID pengguna adalah data pribadi: dari operator, tidak dicatat di log. Not implemented yet (tracked in #344). | S1 `hermes pairing` | `doc` |
| M-47 | Setup kanal dan token, langganan webhook, pengiriman keluar | `hermes gateway setup`, `hermes whatsapp`, `hermes webhook`, `hermes send`; dashboard `PUT /api/messaging/platforms/{id}` | `NA` | Tidak diekspos: kredensial, rahasia webhook sekali pakai, dan pengiriman pesan. Pengiriman CRM adalah persetujuan dan pengiriman deterministik AWCMS (#343 butir 7). | S1 `hermes send`, `hermes webhook`; S12 Admin endpoints | `doc` |

### I. Profil, agen, dan tenancy

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-48 | Inventaris profil | `hermes profile list` | `RO` | Sudah ada sebagai pembacaan health. | `hermes_adapter.py:146`; S1 `hermes profile` | `repo+doc` |
| M-49 | Detail profil | `hermes profile show|info <name>` (no structured output documented) | `RO` | Not implemented yet (tracked in #344). Perlu sumber terstruktur yang terverifikasi. | S1 `hermes profile` | `UNVERIFIED` |
| M-50 | Membuat, mengkloning, mengganti nama, menghapus, mengimpor, atau memasang profil; mengubah model, deskripsi, atau SOUL | `hermes profile create|delete|rename|import|install|update`; dashboard profile editors | `NA` | Tidak diekspos: profil membawa SOUL, config, skill, cron, dan MCP, dan pemasangan distribusi mengimpor semuanya sekaligus (AM-05). | S1 `hermes profile`; S2 (distribution, Profiles vs workspaces vs sandboxing); S12 Profiles | `doc` |
| M-51 | Menetapkan tenant atau workspace ke profil | Not a Hermes concept: a profile is state, a workspace is `terminal.cwd`, a sandbox is separate | `NA` | Hermes tidak punya model tenant. Pengikatan tenant ke instance adalah milik AWCMS dan tidak tersedia untuk tulis sampai Gate TI-1 (ADR-0038 aturan 9). | S2 Profiles vs workspaces vs sandboxing | `doc` |
| M-52 | Multipleksing gateway per profil dan otentikasi API per profil | `gateway.multiplex_profiles`, `/p/<profile>/` routes, per-profile `API_SERVER_KEY` | `NA` | Hanya masukan untuk Gate TI-1. Ini adalah pengarahan rute dan pengikatan otentikasi di dalam satu instalasi Hermes, dan profil bukan sandbox (S2), sehingga bukan batas tenant. | S10 Multi-profile routing; S2 | `doc` |
| M-53 | Eksposur dashboard dan server backend | `hermes dashboard`, `hermes serve` (default bind `127.0.0.1`, port 9119; public bind requires an auth provider) | `RO` | Eksposur listener dibaca oleh `omes audit exposure`, yang memetakan listener lewat nama proses; belum terbukti apakah ia membedakan dashboard dari gateway. | `exposure.py`; `docs/hermes-integration.md` section 18; S1 `hermes dashboard`; S12 Authentication | `UNVERIFIED` |
| M-54 | REST API dashboard (tulis config, env, sesi, cron, MCP) | `PUT /api/config`, `PUT /api/env`, `GET /api/sessions/{id}/messages`, and others | `NA` | Tidak pernah dipanggil oleh OMES atau Control Center: permukaan administrasi satu operator (ADR-0038 aturan 4). | S12 REST API, Admin endpoints | `doc` |

### J. Delegasi, anggaran, dan batas

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-55 | Batas delegasi (baca) | `delegation.max_concurrent_children`, `max_spawn_depth`, `max_iterations`, `child_timeout_seconds`, `orchestrator_enabled`, `worktree_isolation`, `subagent_auto_approve`, `oneshot_max_children` | `RO` | Sudah ada (`omes health agent-runtime`), berlabel `configured`, bukan `effective`. | `hermes_config.py:60-70`; `docs/hermes-integration.md:594`; S11 Configuration | `repo+doc` |
| M-56 | Anggaran run, batas giliran, dan loop caps (baca) | `agent.max_turns`, `agent.run_budget_seconds`, `agent.loop_caps.max_subagents`, `agent.loop_caps.max_web_searches` | `RO` | Sudah ada (`omes health budget`); kunci yang tidak ada adalah `unknown`, null eksplisit adalah peringatan. | `budget_posture.py:126-129`; `docs/hermes-integration.md:704`; S8 | `repo+doc` |
| M-57 | Menurunkan batas (memperketat) | `hermes config set <key> <value>` on the keys of M-55 and M-56 | `TM-F` | Allowlist kunci tertutup dan batas numerik, hanya memperketat pada tahap pertama. Not implemented yet (tracked in #344). | S1 `hermes config set`; S11; S8 | `doc` |
| M-58 | Menaikkan atau menghapus batas | Same keys | `AR` | Memperluas biaya dan kewenangan; di luar tahap pertama. Not implemented yet (tracked in #344). | S11 Depth Limit and Nested Orchestration (cost warning) | `doc` |
| M-59 | Plafon token atau biaya | No Hermes configuration key defines one | `NA` | Kebijakan anggaran milik AWCMS (`contracts/budget/v1/`); penegakan oleh Hermes, provider, atau infrastruktur. Intake pemakaian dan konsumsi: Not implemented yet (tracked in #359). | `docs/hermes-integration.md:704-740` | `repo` |
| M-60 | Batas sumber daya host untuk unit gateway dan layanan compose (baca) | systemd unit properties; `docker inspect` | `RO` | Sudah ada sebagai bukti read-only, bukan bukti batas efektif. | `docs/hermes-integration.md:704` | `repo` |
| M-61 | Drift isolasi deklarasi versus berjalan (backend compose) | Not a Hermes feature | `RO` | Sudah ada sebagai `omes agent isolation-drift` (#276). Bukti isolasi yang tersisa: Not implemented yet (tracked in #276). | `docs/agent-deployment.md:705` | `repo` |

### K. Diagnostik, log, dan alat egress

| ID | Kapabilitas | Permukaan Hermes pada pin | Kelas | OMES saat ini dan pelacakan | Bukti | Status |
|---|---|---|---|---|---|---|
| M-62 | Audit rantai pasok instalasi Hermes | `hermes security audit --json` | `RO` | Not implemented yet (tracked in #344). Perintah ini menanyakan layanan kerentanan eksternal sehingga termasuk egress dan harus melewati batas egress lebih dulu. | S1 `hermes security` | `doc` |
| M-63 | Log, dump dukungan, dan unggah debug | `hermes logs`, `hermes dump`, `hermes debug` | `NA` | Tidak diekspos: log dapat memuat prompt dan identitas, dan `debug` mengunggah log ke layanan dukungan. | S1 `hermes logs`, `hermes dump`, `hermes debug` | `doc` |
| M-64 | Egress proxy dan subscription proxy | `hermes egress`, `hermes proxy` | `NA` | Tidak diekspos: injeksi kredensial dan pelampiran kredensial OAuth. | S1 `hermes egress`, `hermes proxy` | `doc` |

## 6. Temuan utama untuk #344

1. **Tidak ada job allowlist yang sudah ada yang mengubah setelan Hermes.** Enum `operation-request` menyebut `start`, `stop`, `restart`, dan `update`, tetapi runner tidak memetakan argv untuk semuanya; hanya `preflight`, `status`, `health_resources`, `backup`, `restore`, dan `rollback` yang berjalan (`runner.py:79-112`). Setiap baris `TM-F` dan `AR` adalah pekerjaan baru di balik perubahan kontrak di sini lebih dulu, lalu di-vendor ulang ke hulu.
2. **Endpoint penemuan read-only memakai kredensial full-toolset yang sama.** `GET /v1/skills`, `GET /v1/toolsets`, dan API sesi dijaga `API_SERVER_KEY` yang sama, yang menurut halaman pin memberi "full access to hermes-agent's toolset, including terminal commands" (S10). `/health/detailed` hanya terdokumentasi sebagai "authenticated". Tidak ada scope read-only yang terdokumentasi untuk satu pun dari mereka. Karena itu OMES membaca lewat CLI dan tidak memegang kunci itu (baris M-05, M-18, M-36).
3. **Profil bukan tenant dan bukan sandbox.** Halaman profil pin menyatakan profil tidak mensandbox agen dan login OAuth sekali-pakai dibagi lewat penyimpanan auth root (S2). Otentikasi API per profil mengikat routing, bukan identitas OS (M-52). Maka tenancy adalah konsep AWCMS tanpa batas yang menegakkan di runtime sampai Gate TI-1 (bagian 7).
4. **Beberapa daftar tidak punya keluaran JSON terdokumentasi** (`skills list`, `cron list`, `mcp list`, `memory status`, `profile show`, `tools --summary`, `status`, `insights`). Pengecualian terdokumentasi adalah `config get <key> --json`, `usage --json`, `security audit --json`, dan perintah list serta show `kanban`. Proyeksi yang mengurai teks manusia akan rapuh dan berstatus `UNVERIFIED`.
5. **Ketidakcocokan nama kunci perlu keputusan sebelum #344 membaca nama model.** Allowlist OMES membaca `model.name` (`provenance/versions.py:76`); contoh referensi CLI pin membaca `model.default` (M-11).
6. **Penghentian darurat bersifat parsial.** `hermes pause` menghentikan awal terjadwal baru dan giliran gateway tetapi tidak mematikan pekerjaan yang sedang berjalan, dan run cron manual tetap berjalan; pembacaan kembali status dijeda tidak terdokumentasi (M-43, M-44). Keberhasilan harus tetap `unknown` sampai ada pembacaan kembali yang terverifikasi.
7. **Teks bebas dari Hermes tidak tepercaya.** Nama skill dan cron, deskripsi profil, dan judul sesi harus dibatasi panjang dan di-escape serta tidak boleh sampai ke model yang mengusulkan aksi manajemen (ADR-0038 aturan 7).
8. **REST API dashboard dan API server adalah permukaan administrasi satu operator** yang dapat menulis `.env`, `config.yaml`, dan job cron serta membaca pesan sesi (M-54). OMES dan Control Center tidak memanggilnya.

## 7. Ringkasan tenancy dan Gate TI-1

Hermes memiliki profil, workspace (`terminal.cwd`), dan sandbox sebagai hal yang terpisah; tenant bukan salah satunya (S2). Sampai setiap butir **Gate TI-1** di [ADR-0038 aturan 9](adr/0038-operator-only-hermes-ai-management-boundary.md) terbukti dan ADR pengganti diterima, tidak ada peran tenant yang punya akses tulis ke baris mana pun di atas, dan "multitenancy host bersama" berarti bukti host read-only lingkup operator, atau instance runtime terpisah per tenant yang memenuhi TI-1a sampai TI-1g. Gerbang itu menyebut bukti yang masih kurang: bukti rootless-daemon nyata, probe egress runtime dan allowlist egress per tujuan ([#276](https://github.com/ahliweb/omes/issues/276)), metadata isolasi per tenant di Mission Control ([#277](https://github.com/ahliweb/omes/issues/277)) dan envelope korelasi ([#356](https://github.com/ahliweb/omes/issues/356)), sumber pemakaian anggaran dan penghentian darurat bercakupan ([#359](https://github.com/ahliweb/omes/issues/359)), verifikasi AWCMS atas permintaan worker bertanda tangan ([#362](https://github.com/ahliweb/omes/issues/362)), dan uji negatif lintas tenant ([#344](https://github.com/ahliweb/omes/issues/344)).

## 8. Model ancaman untuk batas ini

Baris ancaman ada di [ADR-0038](adr/0038-operator-only-hermes-ai-management-boundary.md) (`AM-01` sampai `AM-14`). Baris penunjuk untuk `docs/threat-model.md` diusulkan terpisah dan perubahan ini tidak mengedit berkas itu. Pemetaan kategori di #343 ke baris ancaman dan baris matriks:

| Kategori | Baris ancaman | Baris matriks |
|---|---|---|
| Tenant crossover | AM-01, AM-07 | M-51, M-52, M-36 |
| Confused deputy lewat Control Center | AM-02 | M-05, M-32, M-38 |
| Prompt injection ke aksi manajemen | AM-03, AM-09, AM-10 | M-18, M-21, M-28, M-40, M-42 |
| Paparan kredensial | AM-04, AM-08 | M-14, M-16, M-45, M-47, M-54, M-63, M-64 |
| Eskalasi privilese lewat edit profil | AM-05 | M-26, M-31, M-50 |
| Bukti basi atau dikarang | AM-06, AM-11 | M-04, M-17, M-43, M-44, M-56 |

## 9. Verifikasi ulang dan gerbang versi

1. Perubahan `HERMES_BASELINE_VERSION` di `lib/omes/versions.sh` mengharuskan membaca ulang halaman di bagian 3 pada tag baru dan memeriksa ulang setiap baris sebelum baris mana pun tetap dapat dipakai. Otomasi pemeriksaan ini Not implemented yet (tracked in #344), bersama perluasan laporan drift upstream ([ADR-0026](adr/0026-upstream-drift-automation.md)).
2. Untuk memindahkan baris dari `doc` atau `UNVERIFIED` menjadi terverifikasi, jalankan di **host disposable** dengan instalasi Hermes pada pin, profil sintetis, privilese minimum, dan tanpa data produksi, lalu catat versi Hermes, perintah persisnya, status keluar, dan keluaran yang disanitasi. Jangan membaca penyimpanan privat, jangan menjalankan perintah yang membawa kredensial, dan jangan mengarang flag: pakai hanya perintah yang dikutip matriks ini.
3. Hasil langsung yang tidak cocok dengan baris terdokumentasi mengubah baris itu menjadi perilaku yang teramati dan menjadi pemicu tinjau ulang ADR-0038.
4. Belum ada eksekusi seperti itu untuk versi matriks ini.

## 10. Belum diimplementasikan

Semua yang berkelas `TM-F`, `AR`, atau `RO` dengan sel "Not implemented yet" di atas; skema proyeksi kapabilitas dan health tersanitasi untuk AWCMS; layar dan uji AWCMS; job bertipe beserta perubahan kontraknya; verifikasi langsung baris `UNVERIFIED`. Semuanya dilacak di [#344](https://github.com/ahliweb/omes/issues/344) kecuali sel menyebut issue lain.

## Changelog

- 2026-12-10, v1.0.0: matriks awal pada Hermes `v2026.9.24` (64 baris, 11 `UNVERIFIED`), ditulis untuk ADR-0038 yang Proposed.
