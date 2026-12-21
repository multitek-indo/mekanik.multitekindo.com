# Multitek Mechanic Hub — acuan operasional v6.8.0

**Target rilis: v6.8.0 (Adaptive Download), 15 Desember 2026.** Baseline produksi v6.7.0 tetap berlaku sampai acceptance deployment; lihat [release notes v6.8.0](RELEASE-V6.8.0.md). GitHub `main` adalah acuan kode; data dan konfigurasi privat tetap di host.

| Kebutuhan | Dokumen aktif |
|---|---|
| Versi, QA, deployment dan rollback | [RELEASE-V6.7.0.md](RELEASE-V6.7.0.md) |
| Install baru / rebuild host (perlu QA target) | [INSTALL-CURRENT.md](INSTALL-CURRENT.md) |
| Migrasi / disaster recovery (perlu QA target) | [MIGRATION-CURRENT.md](MIGRATION-CURRENT.md) |
| Operasional / maintenance / troubleshooting | [OPERATIONS-CURRENT.md](OPERATIONS-CURRENT.md) |
| Reader | [READER-V66.md](READER-V66.md), [READER-V66B.md](READER-V66B.md) |
| Uji reader PDF multibahasa di satu VPS | [PDF-READER-V2.md](PDF-READER-V2.md) · opsional, mati secara default |
| Detail Auto Index | [AUTO-INDEX.md](AUTO-INDEX.md) |
| Detail downloader & recovery | [BULK-DOWNLOAD.md](BULK-DOWNLOAD.md) (historical feature notes) |

## Versi yang berlaku
- v6.8.0 / Adaptive Download adalah target versi produk; nomor internal modul atau schema lama bukan target deployment.
- Runtime yang telah diuji dan diterapkan: `5260b92afe8d2af09f3d01922985df704dfdf5b2`; 71/71 Node, 139/139 Python, 14/14 browser QA, 7/7 staging HTTP, 8/8 production asset checks (PR #28).
- Release alignment tidak mengubah runtime logic. Gunakan SHA/tag rilis yang telah diverifikasi, bukan commit historis.
- Fresh install/migration end-to-end di VPS lain belum diverifikasi. Kebijakan automatic archive audit tetap mengikuti konfigurasi host.

## Arsitektur dan lokasi tetap
Browser HTTPS -> Cloudflare Tunnel -> Node loopback 8080 -> SQLite FTS5 + PNG reader. Admin Access + Basic -> Python loopback 8081 -> request spool -> root-owned document pipeline (single writer, lock) -> nonroot PDF/network worker -> MANUAL BOOK -> scanner -> incremental OCR/index/policy -> publication. External crawlers memakai private network namespace/relay, bukan koneksi bebas. Tidak ada raw public PDF route.

| Komponen | Lokasi |
|---|---|
| Git checkout (mekanik) | /home/mekanik/mekanik.multitekindo.com |
| Mount | /home/office.multititekindo.com |
| MANUAL BOOK | MOUNT/port3/MANUAL BOOK |
| DATA | MOUNT/mechanic-hub-data |
| Cache terjemahan publik | DATA/cache/pdf-v2-slot-* |
| Model khusus reader | DATA/ollama/models, hanya dibuat oleh perintah pull |
| Operator reader dari Git | /usr/local/sbin/multitek-pdf |
| Rollback lokal reader | /var/lib/multitek-deployments/pdf-* |
| Live DB | DATA/database/manuals.sqlite |
| Manifest baseline | DATA/inventory/full-approved.json |
| Full stage / checkpoint | DATA/database/full-ocr-stage.sqlite / full-ocr-stage.sqlite.work.sqlite |
| Incremental state/stage | DATA/database/incremental-job.json / incremental-stage.sqlite |
| Auto-index state | DATA/database/auto-index-state.json |
| Access / accounts | DATA/database/document-access.json / member-accounts.json |
| Jobs DB (bila enabled) | DATA/jobs/jobs.sqlite |
| VAULT | MOUNT/document-pipeline-private (state.json, originals, candidates, incoming, transfer cache) |
| CONTROL | /var/lib/multitek-document-pipeline (requests, status.json, bulk-reports, exports) |
| Worker root copy | /usr/local/libexec/multitek-document-pipeline |
| Config | /etc/multitek-document-pipeline.json, /etc/multitek-download-profiles.json |
| Env | /etc/multitek-mechanic-hub.env, /etc/multitek-mechanic-admin.env |
| Admin hash | /var/lib/multitek-mechanic-admin/password.json |
| Analytics | /var/lib/multitek-mechanic-analytics/events.sqlite |
| Adapter venv | /opt/multitek-download-adapters |
| Deployment backups | MOUNT/httrack-recovery/deployment-backups |

Git adalah sumber kode, template, dokumentasi dan QA. Git **bukan** backup PDF, state, database, akun, secret, tunnel atau OS. Unit hub aktual dan beberapa helper/drop-in lokal (mis. ACL dan index-status) tidak seluruhnya terdapat di repository; template baseline tersedia, backup konfigurasi asli wajib untuk migrasi. Jangan masukkan file tersebut tanpa sanitasi atau credential ke Git. File dokumen lama tetap tersedia melalui riwayat Git dan diberi status historis; jangan memakai SHA atau prosedur lama sebagai target instalasi baru.
