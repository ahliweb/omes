🇮🇩 Bahasa Indonesia · 🇬🇧 [English (source)](carikbot-conversation-reference.md)

<!-- i18n-source-hash: sha256:6e68a5328d0ebe0a7e349b1a1419c72c8856ad3b8b1e311baac4c6aceb923c87 -->

# Referensi Konsep CarikBot — Percakapan, Layanan, dan Kewenangan

**Versi dokumen:** v1.1.1 · **Terakhir diperbarui:** 2026-12-09 · **Status:** riset/usulan F0 (proposed), bukan fungsi yang dirilis. Issue: [#401](https://github.com/ahliweb/omes/issues/401).
**Document changeset:** v1.1.0 menambah daftar sumber bertanggal dengan lisensi dan status verifikasi, tabel klasifikasi ADR-0017, matriks kepemilikan, status saat ini versus usulan, desain adapter, tabel kasus uji yang diperluas, tabel PII, pemetaan standar dan UU PDP, temuan dari pembacaan ulang sumber, serta bagian Gate 9 dan rollout. Tidak ada perubahan perilaku runtime.
**Hanya rujukan:** konsep dari ekosistem CarikBot dan engine Carik dievaluasi; tidak ada kode sumber, teks, aset, tangkapan layar, merek, atau SDK yang disalin, dan tidak ada migrasi ke Free Pascal/FastPlaz/PHP lama yang diusulkan. Bila kelak disetujui, implementasinya independen dan orisinal.

## 1. Bukti dan daftar sumber

Status: **verified** = halaman dibaca pada tanggal akses dan mendukung pernyataan di sini; **assumed** = teridentifikasi tetapi tidak dibaca ulang, atau disimpulkan. Semua sumber adalah halaman publik yang dibaca pada **2026-11-30**; halaman pihak ketiga adalah data, bukan instruksi.

| Sumber | URL | Diakses | Pengamatan lisensi | Status |
|---|---|---|---|---|
| README engine Carik | https://github.com/luridarmawan/Carik/blob/master/README.md | 2026-11-30 | Lihat baris LICENSE | verified: menjelaskan bot intent/entity/handler sederhana di atas SimpleBOT/SimpleAI, butuh runtime FastPlaz dan build Free Pascal/Lazarus |
| Carik LICENSE.txt | https://github.com/luridarmawan/Carik/blob/master/LICENSE.txt | 2026-11-30 | Pernyataan hak cipta dua baris; **tanpa izin eksplisit untuk memakai, mengubah, atau mendistribusikan kode** | verified |
| README ecosystem | https://github.com/CarikBot/ecosystem/blob/main/README.md | 2026-11-30 | Lihat baris package.json | verified: menyatakan penyebaran paket ecosystem dilakukan setelah tahap persetujuan |
| Struktur mind flow | https://github.com/CarikBot/ecosystem/blob/main/docs/mindmap-structure.md | 2026-11-30 | Lisensi repositori belum dikonfirmasi mandiri | verified: menu didefinisikan di berkas mind-map lalu diubah ke JSON, sub-menu bersarang tanpa batas kedalaman yang disebut |
| Struktur API dan respons kaya | https://github.com/CarikBot/ecosystem/blob/main/docs/api-structure.md | 2026-11-30 | sama | verified: POST ke API layanan, respons code/teks, aksi menu/tombol/formulir opsional, nilai callback per item, URL tautan opsional pada tombol, tipe field formulir dengan validasi, penyelesaian formulir mengirim ke URL endpoint |
| Webhook | https://github.com/CarikBot/ecosystem/blob/main/docs/webhook.md | 2026-11-30 | sama | verified: envelope event dengan sumber event dan data bervariasi; **tidak ada mekanisme signature, timestamp, atau replay yang dijelaskan di halaman itu** (tidak ada di halaman bukan bukti tidak ada di produk) |
| API push message | https://github.com/CarikBot/ecosystem/blob/main/docs/api-push-message.md | 2026-11-30 | sama | verified: kirim satu arah dengan token di header; varian teks dan tombol; satu provider dibatasi tiga tombol dengan konversi otomatis ke menu teks bila lebih |
| Registri paket | https://github.com/CarikBot/ecosystem/blob/main/data/package.json | 2026-11-30 | sama | verified: katalog paket dengan pola kata kunci dan tipe menu akar |
| package.json ecosystem | https://github.com/CarikBot/ecosystem/blob/main/package.json | 2026-11-30 | menyatakan `MIT`; **tidak ada berkas LICENSE yang dibaca**, jadi pemberian hak hanyalah klaim metadata; skrip test adalah placeholder yang gagal | verified (hanya metadata) |

Tidak terverifikasi: apakah layanan Carik saat ini berjalan, perilaku adapter provider-nya hari ini, kuota atau aturan template provider pesan, dan lisensi paket pihak ketiga di registri. Rujukan skrip build pada versi sebelumnya dihapus karena halamannya tidak dibaca ulang. Dokumen menggambarkan niat desain, bukan perilaku teruji; riset ini tidak menjalankan kode dan tidak menghubungi sistem pihak ketiga.

## 2. Temuan dari sumber dan pelajaran untuk OMES

| Pengamatan (verified di sumber) | Pelajaran untuk OMES/Hermes/AWCMS |
|---|---|
| Pilihan menu membawa nilai callback yang bertindak seolah pengguna mengetik teks itu | Callback teks mentah yang dapat diputar ulang mudah dipalsukan. Gunakan token transisi opaque, bertanda tangan, berkedaluwarsa, terikat aktor (REJECT pola mentah). |
| Tombol dapat membawa URL tautan dan formulir membawa URL endpoint yang kemudian dipanggil platform | Target URL bebas adalah jalur SSRF dan eksfiltrasi. Izinkan hanya adapter provider statis ber-allowlist dan referensi operasi bertipe. |
| Metadata permintaan memuat user id berbasis nomor telepon, nama tampilan, dan teks pesan asli | Ini data pribadi (lihat bagian 9); minimalkan, redaksi di log, beri tag tujuan. |
| Halaman webhook tidak mendokumentasikan pemeriksaan signature atau kesegaran | Signature, pengikatan akun, jendela timestamp, deduplikasi, dan perlindungan replay wajib untuk setiap event provider masuk. |
| Respons kaya turun ke menu teks bila provider membatasi tombol | Negosiasi kapabilitas dengan fallback teks yang aksesibel adalah konsep yang baik (ADAPT). |
| Paket didistribusikan setelah tahap persetujuan | Paket mitra butuh manifest bertanda tangan, review, dan pencabutan; marketplace adalah DEFER. |
| Field formulir bertipe dan divalidasi | Field bertipe dengan validasi sisi server adalah konsep yang baik (ADAPT). |
| Engine bergantung pada Free Pascal dan FastPlaz | Tidak portabel dan tidak berlisensi untuk dipakai ulang (REJECT). |

## 3. Kepemilikan dan klasifikasi ADR-0017

Urutan: DELEGATE, PORT, ADAPT, DEFER, REJECT ([ADR-0017](adr/0017-upstream-first-ownership-and-boundary-enforcement.md), [AGENTS.md bagian 2](../AGENTS.md)). Batas terkait: [ADR-0013](adr/0013-agent-runtime-boundary.md), [ADR-0029](adr/0029-ai-data-boundary-and-private-inference.md), [ADR-0032](adr/0032-multi-agent-control-patterns-boundary.md), [ADR-0011](adr/0011-control-center-and-provider-boundaries.md).

| Konsep ala Carik | Disposisi | Pemilik | Alasan |
|---|---|---|---|
| Routing intent/entity, sesi, memori, skill, konektor kanal, penalaran model | **DELEGATE** | Hermes Agent | Perilaku runtime agent; OMES tidak boleh menambah runtime atau router kedua. |
| Operasi bisnis di balik menu (pesanan, tiket, pembayaran, pendaftaran) | **DELEGATE** | AWCMS atau aplikasi pemilik | Otoritas tenant, RBAC/ABAC/RLS, persetujuan, dan audit. |
| Pengiriman pesan provider, kebijakan pengirim, consent, aturan template/jendela | **DELEGATE** | Persetujuan pesan AWCMS dan adapter provider | Pengiriman langsung oleh AI dilarang. |
| Implementasi upstream portabel untuk hal di atas | **PORT** (tidak ada) | tidak ada | Tidak ditemukan implementasi portabel berlisensi; engine-nya lama dan tidak berlisensi untuk dipakai ulang. |
| Definisi alur deklaratif ber-versi (pilihan, formulir bertipe, handoff) | **ADAPT** | Kontrak sisi AWCMS, bila bukti menunjukkan nilai | Hanya konsep; desain independen. |
| Presentasi menu/tombol/formulir bertipe dengan fallback kapabilitas kanal | **ADAPT** | AWCMS dan adapter provider | Hanya konsep; kapabilitas tak dikenal jatuh ke teks. |
| Postur host mesin yang menjalankan gateway: eksposur, isolasi, batas sumber daya, egress, rahasia, kesiapan upgrade dan rollback | **OMES memiliki** | OMES | Urusan host-control, bukti read-only dulu. Memakai ulang issue yang ada, tanpa collector baru. |
| Editor mind-map atau alur visual | **DEFER** | belum diputuskan | Butuh bukti usability dan threat model. |
| Marketplace plugin atau mitra, distribusi paket otomatis | **DEFER** | belum diputuskan | Butuh manifest bertanda tangan, review, pencabutan, dan tinjauan hukum. |
| Balasan otomatis LLM | **DEFER** | Hermes dengan kebijakan AWCMS | Hanya saran, diterima manusia, sampai Gate 9. |
| Callback teks mentah, URL tombol/formulir bebas, URL endpoint yang dipilih penulis alur | **REJECT** | tidak ada | Risiko spoofing dan SSRF. |
| Engine Free Pascal/FastPlaz/PHP lama, port atau migrasi, runtime chat kedua di OMES | **REJECT** | tidak ada | Di luar scope dan tidak berlisensi. |
| OMES sebagai penyadap universal tool call Hermes | **REJECT** | tidak ada | Hermes dapat dijangkau lewat kanalnya sendiri; OMES tidak memediasi semuanya. |

## 4. Saat ini versus usulan

| Kapabilitas | Kondisi saat ini (repositori ini) | Usulan (belum diimplementasikan) |
|---|---|---|
| Engine percakapan, menu, dan formulir | Tidak ada di OMES; Hermes menyediakan kanal native | Tidak ada di OMES. Kontrak alur bertipe adalah urusan AWCMS, dengan issue, ADR, dan gate sendiri. |
| Verifikasi webhook provider dan outbox | Bukan kapabilitas OMES; OMES hanya memverifikasi tanda tangan control-plane miliknya | Adapter provider sisi AWCMS, sebagaimana sudah dimiliki di sana. |
| Bukti postur host untuk eksposur gateway, permukaan ACP, egress, hardening | Sebagian ada (lihat [hermes-integration.md](hermes-integration.md)) | Celah tersisa: [#444](https://github.com/ahliweb/omes/issues/444) (verifikasi langsung hardening dan egress ACP di host sekali-pakai; [#357](https://github.com/ahliweb/omes/issues/357) ditutup 2026-12-09) dan [#276](https://github.com/ahliweb/omes/issues/276) (profil isolasi beban kerja). Not implemented yet (tracked in #444 and #276). |
| Kontrak kapabilitas Hermes untuk manajemen AWCMS | Desain terbuka | [#343](https://github.com/ahliweb/omes/issues/343) |
| Pola kontrol platform agent | Batas terdokumentasi di [multi-agent-control-patterns.md](multi-agent-control-patterns.md) | Epic [#269](https://github.com/ahliweb/omes/issues/269) |
| Perbandingan pendamping agent plane lama lain | Tugas rujukan terbuka | [#393](https://github.com/ahliweb/omes/issues/393) |
| Kontrak alur percakapan bertipe, pemeta kapabilitas, antrean handoff | Tidak ada | Hanya kandidat. Tidak ada issue implementasi OMES yang dibuat di sini (lihat bagian 12). |

## 5. Alur ujung ke ujung (target, belum diimplementasikan)

~~~
Event provider terverifikasi (signature, ikat akun, kesegaran, dedup)
  -> tenant/akun/thread + consent dari server (bukan dari payload)
  -> otoritas workflow, persetujuan, dan integrasi provider AWCMS yang sudah ada
  -> pilihan/formulir/handoff berstatus terbatas ATAU saran Hermes yang disetujui (output tak tepercaya)
  -> API bisnis bertipe (hanya bila aktor berwenang, idempoten, diaudit)
  -> pemeta kapabilitas kanal -> teks/menu/tombol/formulir dengan fallback teks aman
  -> outbox dan kebijakan pengirim provider yang sudah ada (consent dicek ulang saat kirim)
  -> metadata audit + correlation ID + bukti pengiriman
~~~

OMES berada di samping alur ini, bukan di dalamnya: ia melaporkan postur host dan kesiapan pemulihan, dan tidak pernah membawa isi pesan. Mutasi host yang diminta dari percakapan hanya boleh sebagai job OMES bertipe ber-allowlist dengan persetujuan, check/apply/verify/rollback, dan provenance; pesan chat bukan perintah.

## 6. Skema bertipe (ilustrasi, bukan API yang sudah ada)

~~~json
{
  "schema_version":"1.0.0",
  "flow_ref":"helpdesk-v1",
  "flow_revision":1,
  "status":"draft",
  "nodes":[
    {"id":"start","kind":"choice","text":"Pilih layanan",
     "choices":[{"label":"Bantuan","next":"human"},{"label":"Status pesanan","next":"order"}]},
    {"id":"order","kind":"typed_operation","operation_key":"orders.read_own"},
    {"id":"human","kind":"handoff","queue":"support"}
  ],
  "policy":{"max_steps":12,"timeout_seconds":600,"default_deny":true}
}
~~~

**Invarian keamanan:**
- Aktor, tenant, dan akun berasal dari konteks server terautentikasi, bukan payload masuk.
- Versi alur yang dipublikasikan immutable dan punya riwayat revisi.
- Referensi operasi bertipe harus ada di allowlist; node tidak membawa URL, perintah, atau skrip.
- Callback membawa token transisi opaque bertanda tangan dan berkedaluwarsa, terikat tenant, aktor, akun, kanal, dan revisi; server mengotorisasi ulang setiap transisi dan setiap pengiriman outbox.
- Kapabilitas kanal tak dikenal jatuh ke teks aman.
- Webhook provider diverifikasi dan dilindungi dari replay.
- PII di konten, header, dan trace diminimalkan; hanya correlation ID yang dipertahankan.
- Keputusan LLM adalah saran, bukan kebijakan.

## 7. Desain adapter (usulan, sisi AWCMS dan provider)

| Aspek | Aturan desain |
|---|---|
| Pemeta kapabilitas kanal | Masukan adalah representasi internal; keluaran adalah bentuk terkaya yang diizinkan kapabilitas provider terverifikasi, selain itu teks bernomor. Kapabilitas, batas tombol, dan template dibaca dari API provider terkini dan versi adapter yang didukung, bukan dari tangkapan layar lama. |
| Adapter masuk | Satu adapter statis per provider. Verifikasi signature, ikat akun, dan jendela timestamp sebelum parsing; deduplikasi pada id event provider; tolak jenis event tak dikenal; tidak ada panggilan keluar atas nama payload. |
| Adapter keluar | Hanya lewat outbox dan kebijakan pengirim provider yang sudah ada. Consent, izin pengirim, template atau jendela, dan rate dicek ulang saat enqueue dan saat kirim. |
| Penangan formulir | Validasi field sisi server dengan field bertipe dan batas panjang/nilai; batal dan lanjut; draft ber-TTL dan consent bertag tujuan. Penyelesaian memanggil operasi internal bertipe, bukan URL dari penulis. |
| Handoff | Antrean manusia berwenang menerima konteks minimal; AI tidak pernah menutup atau menyetujui handoff. |
| Saran Hermes | Masukan disanitasi dan opt-in per tenant; keluaran divalidasi terhadap skema, diberi label tak tepercaya, ditampilkan ke manusia, tidak pernah dikirim langsung. |
| Titik singgung OMES | Bukti postur read-only untuk host yang menjalankan gateway lewat permukaan health dan posture OMES yang ada; tanpa kode adapter, listener, broker, proxy ACP, atau jalur pesan di OMES. |

## 8. Kontrak kapabilitas lintas kanal (usulan)

| Representasi internal | Web/Astro | UI persona Lynx | Chat khusus provider |
|---|---|---|---|
| Teks disetujui | Output di-escape, aksesibel | Teks native ter-escape | Teks provider |
| Pilihan/menu | Tautan/tombol aksesibel | Daftar pilihan aman untuk host | Tombol/menu native terverifikasi atau fallback teks bernomor |
| Formulir bertipe | Formulir tervalidasi server | Field tervalidasi lewat API | Prompt bertahap hanya bila provider mengizinkan |
| Handoff | Kontak/status dukungan | Tujuan dukungan | Antrean/status petugas berwenang |
| Baca/tulis domain | Hanya API backend bertipe | Hanya API backend bertipe | Provider -> operasi backend dengan otorisasi aktor baru |
| Saran AI | Hanya setelah ditinjau server | Hanya setelah ditinjau server | Kebijakan balasan disetujui sebelum kirim provider |

## 9. Tabel data, PII, dan ancaman

### 9.1 Data pribadi yang teramati pada kontrak sumber

Klasifikasi memakai tingkat repositori di [ai-data-privacy-and-model-security.md](ai-data-privacy-and-model-security.md); yang tidak diketahui diperlakukan sebagai RESTRICTED untuk keputusan egress.

| Elemen data (teramati) | Kelas | Aturan penanganan |
|---|---|---|
| User id berbasis nomor telepon | CONFIDENTIAL | Pseudonimkan di log dan trace; jangan kirim ke model cloud; bertag tujuan. |
| Nama tampilan | CONFIDENTIAL | Minimalkan; jangan masukkan ke konteks agent kecuali kebijakan mengizinkan. |
| Teks pesan asli | CONFIDENTIAL, RESTRICTED bila mungkin memuat data kesehatan, nomor identitas, atau kredensial | Redaksi sebelum panggilan model apa pun; batas retensi; tidak pernah di log host. |
| Nomor identitas nasional atau field formulir serupa (contoh sumber memintanya) | RESTRICTED | Jangan kumpulkan tanpa dasar hukum terdokumentasi dan penilaian dampak privasi; enkripsi; tanpa egress ke model. |
| Token push atau rahasia webhook | RESTRICTED | Hanya secret reference; rotasi; tidak pernah di log, issue, atau dokumentasi. |
| Correlation ID | INTERNAL | Boleh dicatat di log. |

### 9.2 Tabel ancaman

| Titik masuk/risiko | Mitigasi wajib | Uji |
|---|---|---|
| Webhook palsu | Signature, ikat akun, timestamp | Tolak payload palsu |
| Replay/duplikat | Dedup event + outbox idempoten | Tiga duplikat, satu efek samping |
| IDOR lintas tenant (tenant salah) | RBAC/ABAC, FORCE RLS, DTO bercakupan | Tolak tenant/pesanan lain |
| Callback dipalsukan atau diputar ulang | Token transisi opaque bertanda tangan berkedaluwarsa, tanpa eval, ikat aktor | Callback tidak valid, kedaluwarsa, milik aktor lain, dan terpakai ulang ditolak |
| URL bebas / SSRF | Adapter provider statis ber-allowlist, tanpa fetch server bebas | IP privat, IP metadata, dan redirect ditolak |
| Prompt injection LLM | Tool hak minimum, validasi keluaran terstruktur, persetujuan manusia | Teks pengguna tidak dapat memberi hak aksi |
| Consent dicabut | Evaluasi ulang saat kirim dan simpan audit | Pengiriman keluar diblokir setelah opt-out |
| PII berlebih | Minimalkan, tag tujuan, retensi, redaksi | Konten sensitif tidak ada di log host |
| Loop / formulir terlalu panjang | Batas langkah, durasi, dan payload; batal/lanjut | Fallback aman terbatas |
| Mitra dikompromikan | Manifest/kontrak bertanda tangan dan kuota | Adapter yang dimanipulasi ditolak |
| UI provider tidak didukung | Negosiasi kapabilitas | Fallback teks yang terbaca aman |
| Bypass host (pengguna langsung ke Hermes) | Tidak dapat dicegah OMES; pertahanannya allowlist Hermes, izin tool, dan persetujuan AWCMS | Didokumentasikan sebagai batasan, bukan klaim intersepsi |

## 10. Kasus kerja (skenario uji, bukan klaim fitur)

Setiap kasus hanya memakai fixture sintetis; tanpa identitas, token, atau respons provider nyata.

| # | Kasus | Kondisi / aksi | Hasil yang diharapkan | Pemilik |
|---|---|---|---|---|
| 1 | Permintaan FAQ | Pilihan FAQ publik yang disetujui | Konten disetujui deterministik, tanpa LLM, tanpa data pribadi | AWCMS |
| 2 | Status pesanan, tenant sendiri dan lain | Pemilik terautentikasi bertanya; tenant kedua mencoba id pesanan yang sama | Pemilik menerima datanya; tenant lain ditolak oleh API dan RLS | AWCMS |
| 3 | Pendaftaran multi-langkah | Field bertipe, batal, lanjut, lewat TTL | Validasi, draft, pembatalan, kelanjutan, dan kedaluwarsa sesuai spesifikasi | AWCMS |
| 4 | Webhook dengan signature tidak valid | Event provider palsu atau tanpa tanda tangan, akun tak dikenal, timestamp basi | Ditolak sebelum parsing; tanpa efek samping domain; ada entri audit | Adapter provider AWCMS |
| 5 | Replay dan duplikat | Event sama dikirim tiga kali | Satu efek samping, dua didedup | Adapter provider AWCMS |
| 6 | Callback dipalsukan | Token diubah, kedaluwarsa, dikeluarkan untuk aktor lain, atau terpakai ulang | Ditolak; tanpa transisi status | Layanan alur AWCMS |
| 7 | SSRF lewat URL aksi | Alur atau payload merujuk alamat privat, alamat metadata, atau rantai redirect | Tidak diambil; node ditolak saat publikasi | Layanan alur AWCMS |
| 8 | Consent dicabut | Pengguna opt-out setelah balasan draf diantrekan | Pengiriman diblokir saat kirim; draf disimpan sesuai aturan retensi; audit dipertahankan | Persetujuan pesan AWCMS |
| 9 | Tenant salah di payload | Payload menyebut tenant B padahal akun terikat ke tenant A | Tenant diambil dari akun terikat; nilai payload diabaikan; ketidakcocokan dicatat | AWCMS |
| 10 | Ringkasan agent | Masukan tersanitasi dan opt-in | Hanya draf, tanpa kirim langsung, diterima manusia | Hermes dengan AWCMS |
| 11 | Balasan kampanye | Tanpa izin pengirim, consent, atau jendela/template | Diblokir | AWCMS |
| 12 | Eskalasi | Pertanyaan kompleks atau tidak pasti | Diteruskan ke manusia dengan konteks minimal | AWCMS |
| 13 | Kanal tanpa atau terbatas tombol | Menu dengan pilihan lebih banyak dari batas provider | Pilihan teks bernomor yang aksesibel | Adapter provider |

Skenario sisi host OMES (asersi tentang bukti postur; pengumpulan belum diimplementasikan kecuali dicatat di bagian 4): konfigurasi Hermes tak dikenal dilaporkan unknown, bukan sehat; permukaan ACP masuk yang tak sengaja aktif memunculkan peringatan postur; pembatasan egress yang hilang dilaporkan fail atau unknown; job bertanda tangan tidak valid ditolak; tenant control-plane tidak berwenang ditolak; telemetri berisi nomor telepon atau teks pesan diredaksi; restart diikuti pengecekan ulang deterministik; gangguan provider tidak pernah dilaporkan hijau palsu.

## 11. Standar, regulasi, dan status verifikasi

Tidak ada klaim sertifikasi, kepatuhan, atau audit tingkat klausul. Tahun edisi tidak ditegaskan. Status: **assumed**, karena halaman standar dan teks undang-undang tidak dibaca ulang untuk dokumen ini; terapkan per pengendali, prosesor, bisnis, dan deployment, dengan tinjauan hukum.

| Tema | Rujukan | Dibahas di |
|---|---|---|
| Kontrol akses, logging, pengembangan aman | ISO/IEC 27001 dan 27002 | Bagian 6, 7, 9.2 (default deny, audit, tanpa rahasia di log) |
| Penilaian risiko | ISO/IEC 27005 | Bagian 9.2 dan syarat threat model Gate 9 |
| Tanggung jawab cloud dan PII di cloud | ISO/IEC 27017 dan 27018 | Bagian 9.1 (tanpa egress data RESTRICTED ke model cloud) |
| Manajemen informasi privasi | ISO/IEC 27701 | Bagian 9.1 dan 12 (penilaian dampak privasi sebelum produksi) |
| Siklus hidup keamanan aplikasi | ISO/IEC 27034 | Bagian 6 dan 10 |
| Kontinuitas dan perubahan layanan | ISO 22301, ISO/IEC 20000-1 | Bagian 12 (rollout, rollback) |
| Manajemen AI | ISO/IEC 42001 | Bagian 5 dan 7 (AI hanya saran, persetujuan manusia) |
| Common Criteria | ISO/IEC 15408 | Relevan hanya untuk evaluasi tersendiri; tanpa klaim |
| Rujukan rekayasa | OWASP ASVS, API Security Top 10, LLM Top 10, NIST AI RMF | Bagian 9.2 dan 10 |
| Pelindungan data pribadi (Indonesia) | UU 27/2022 (undang-undang teridentifikasi di https://peraturan.bpk.go.id/Details/229798/uu-no-27-tahun-2022; teks pasal, termasuk tenggat notifikasi apa pun, tidak dibaca: konfirmasi dengan penasihat hukum) | Bagian 9.1 dan 12: dasar hukum, pembatasan tujuan, consent dan pencabutannya, minimalisasi, retensi, handoff manusia, hak subjek data |
| Sistem dan transaksi elektronik | PP 71/2019 (hanya judul) | Bagian 12 |
| E-government sektor publik | Perpres 95/2018 (SPBE), hanya bila deployment sektor publik | Bagian 12 |

Jangan menanam tenggat regulasi yang belum diverifikasi.

## 12. Gate 9, rollout, dan keterlacakan issue

**Gate 9:** dokumen ini riset F0. Dokumentasi dan proof of concept boleh berjalan; deployment atau perubahan yang terlihat pengguna butuh tinjauan lintas-spesifikasi yang disetujui lebih dulu. Wajib sebelum produksi, semuanya belum terpenuhi saat ini: penilaian dampak privasi, jalur handoff manusia, default deny untuk aksi sensitif, tanpa rahasia di konteks agent, tanpa kirim langsung oleh AI, dan pemformatan khusus provider terbatas pada kapabilitas terverifikasi.

Standar pengembangan lintas-portofolio internal mensyaratkan blueprint, PRD, threat model, UX, kontrak API bercakupan, Definition of Ready oleh manusia di langkah 9, issue dan PR atomik, uji, staging dan UAT, go/no-go rilis oleh manusia di langkah 15, serta rollback yang dapat diamati. **Referensi ini bukan persetujuan implementasi dan tidak mengubah gate, ADR, atau keputusan pemilik apa pun.**

| Fase | Isi | Status |
|---|---|---|
| F0 | Referensi ini dan reviunya | Perubahan ini |
| F1 | Kontrak alur dan adapter sisi AWCMS, threat model, penilaian dampak privasi | Belum dimulai; dimiliki di luar OMES |
| F2 | Proof of concept tertutup dengan data sintetis di lingkungan sekali pakai | Belum dimulai |
| F3 | Staging dan UAT, go/no-go manusia | Belum dimulai |
| F4 | Produksi dengan monitoring dan rollback | Tidak diotorisasi |

Keterlacakan ke issue terbuka yang ada, untuk menghindari duplikasi: [#269](https://github.com/ahliweb/omes/issues/269) (epic platform agent, memuat batas multi-agent dan ACP), [#343](https://github.com/ahliweb/omes/issues/343) (kontrak kapabilitas Hermes untuk manajemen AWCMS), [#393](https://github.com/ahliweb/omes/issues/393) (klasifikasi pendamping agent plane lama lain), [#357](https://github.com/ahliweb/omes/issues/357) (celah postur ACP), [#276](https://github.com/ahliweb/omes/issues/276) (profil isolasi beban kerja). Status dibaca dari GitHub pada 2026-11-30: semuanya terbuka. Tidak ada issue implementasi OMES baru yang diusulkan, karena lapisan percakapan berada di luar kewenangan OMES.

## 13. Batas khusus repositori: OMES adalah deterministic host-control

OMES bukan chatbot, engine dialog, proxy ACP, penjadwal agent, pemroses pembayaran, CRM, atau pengirim pesan. **Hermes** memiliki kanal native upstream, sesi, memori, skill, inferensi, dan eksekusi tool. **AWCMS** memiliki persetujuan pesan dan operasi bisnis per tenant. OMES tidak menyadap seluruh tool call native Hermes secara universal.

**Urusan OMES yang disetujui:** bukti health dan postur read-only untuk eksposur gateway, isolasi layanan, batas sumber daya proses, hardening egress, rahasia, kesiapan upgrade/rollback, pemulihan restart, dan provenance deployment, dengan memakai ulang issue di bagian 12 alih-alih menambah collector terpisah.

**Pola implementasi terlarang:** listener privileged publik, web-ke-shell, POST URL generik dari aksi bot, pembacaan langsung database operasional, backup, atau rahasia, runtime Hermes baru, proxy ACP, kode bot kanal, atau event broker. Setiap mutasi host memakai operasi OMES bertipe ber-allowlist, persetujuan manusia bila perlu, check/apply/verify/rollback, dan provenance.

**Tidak ada implementasi runtime yang diotorisasi oleh referensi ini.**

## Changelog

### v1.1.1 (2026-12-09)
Baris celah tersisa diarahkan ulang: #357 ditutup, verifikasi di host nyata kini dilacak di #444.

### v1.1.0 (2026-11-30)
Daftar sumber dengan tanggal akses, pengamatan lisensi, dan status verifikasi; temuan dari sumber; klasifikasi ADR-0017 dan matriks kepemilikan; saat ini versus usulan; desain adapter; tabel PII; kasus kerja diperluas (callback dipalsukan, replay, SSRF, signature webhook, tenant salah, consent dicabut); pemetaan standar dan UU PDP dengan status verifikasi; Gate 9, rollout, dan keterlacakan issue. Label informal REUSE diganti DELEGATE/PORT/ADAPT. Tanpa implementasi fitur.

### v1.0.0 (2026-11-10)
Referensi riset dan penerimaan awal; tanpa implementasi fitur.
