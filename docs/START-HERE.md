# Multitek Mechanic Hub — acuan operasional V6.2

> **Update operasional 12 Desember 2026:** runtime terakhir terverifikasi V6.3 (`b9ee3f3`); V6.4 (`2723ed1`) telah lulus 178 regression tests dan 5 adapter smoke tests, tetapi deployment belum terkonfirmasi. [Deployment Manager](DEPLOYMENT-MANAGER.md) disiapkan untuk update terkontrol, QA manager masih pending. Baseline V6.2 di bawah adalah referensi instalasi/migrasi kumulatif, bukan bukti runtime terbaru.
Tanggal baseline: 12 Desember 2026. **Mulai dari halaman ini**, bukan dari commit pengembangan lama.

| Kebutuhan | Dokumen aktif |
|---|---|
| Install baru / rebuild host | [INSTALL-CURRENT.md](INSTALL-CURRENT.md) |
| Migrasi / disaster recovery | [MIGRATION-CURRENT.md](MIGRATION-CURRENT.md) |
| Operasional / maintenance / troubleshooting | [OPERATIONS-CURRENT.md](OPERATIONS-CURRENT.md) |
| Versi, bukti QA, release dan rollback | [RELEASE-2026-12-12.md](RELEASE-2026-12-12.md) |
| Detail Auto Index | [AUTO-INDEX.md](AUTO-INDEX.md) |
| Detail downloader & recovery | [BULK-DOWNLOAD.md](BULK-DOWNLOAD.md), baca bagian V6.1 dan V6.2 |

## Versi yang berlaku
- Runtime produksi yang diverifikasi: `c87f94076bf759fd5d011a3d83da79c28299a6fb` (PR #19).
- Portal package.json masih 1.1.0. Bulk engine internal 6; discovery/recovery V6.1; Admin Recovery Center V6.2. Label yang berbeda ini bukan downgrade.
- Nama release operasional yang ditetapkan: `v2026.12.12-v6.2` (calendar-versioned bundle, bukan perubahan SemVer runtime). Tag harus dibuat setelah tree diperiksa.
- 55 Node + 115 Python tests PASS, cross-mount ingestion/recovery dan lima external adapters PASS, commit QA 40c03f72b73429b565c539fb0a2a6c68e8651b11; merge identik.
- Deployment production V6.2 12 Des 2026: HTTP 200, six service/timers active, no worker restart. HOHSING: 66 imported, 13 equivalent candidates, 12 RETRY_BULK pada snapshot 05:10 server time. GC6930A 68/68 render matched dalam audit offline, belum bukti publikasi final. ZOJE hanya request queued pada screenshot terakhir.
- V6.3 autonomous audit/publication policy **belum diimplementasikan**. Fresh install/migration end-to-end di VPS lain belum diverifikasi.

## Arsitektur dan lokasi tetap
Browser HTTPS -> Cloudflare Tunnel -> Node loopback 8080 -> SQLite FTS5 + PNG reader. Admin Access + Basic -> Python loopback 8081 -> request spool -> root-owned document pipeline (single writer, lock) -> nonroot PDF/network worker -> MANUAL BOOK -> scanner -> incremental OCR/index/policy -> publication. External crawlers memakai private network namespace/relay, bukan koneksi bebas. Tidak ada raw public PDF route.

| Komponen | Lokasi |
|---|---|
| Git checkout (mekanik) | /home/mekanik/mekanik.multitekindo.com |
| Mount | /home/office.multititekindo.com |
| MANUAL BOOK | MOUNT/port3/MANUAL BOOK |
| DATA | MOUNT/mechanic-hub-data |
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
