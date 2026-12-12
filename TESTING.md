# QA — Multitek Mechanic Hub

## Current baseline V6.2 (12 December 2026)
Exact host-tested commit 40c03f72b73429b565c539fb0a2a6c68e8651b11; runtime merge c87f94076bf759fd5d011a3d83da79c28299a6fb has identical tree. 55 Node + 115 Python = 170/170, cross-mount pipeline and five actual adapter binaries in isolated fixtures PASS. See [release notes](docs/RELEASE-2026-12-12.md). For install/upgrade use deploy/qa-bulk-download.sh with the reviewed commit; do not pass --install-deps on existing production just to retest. Docs-only changes need link/tree verification, not a worker restart. Fresh installation and migration acceptance remain outstanding. Historical sections below preserve original test scope, not latest version numbers.

Acuan stable app commit 4e53af604749f9293909d312a304af583260a983, Admin rev2 043ce14a21841bf0162f2b1c1b561b1b84e9666c. Baseline rev2 lulus 44 Node +65 Python (109/109), 8 acceptance browser dinyatakan lulus. Final server quick_check ok, six services active, public HTTP 200. 122/122 pada PR #4 bukan stable release. QA code baru wajib diulang sesuai scope.

## Admin review rev.3.1

Uji Poppler normal, fallback MuPDF (opsional), kedua renderer gagal, unduhan original byte-identical untuk laporan aktif, penolakan file berubah/ID tidak valid/konfirmasi hilang/ukuran berlebih, POST tanpa autentikasi dan GET. Pastikan preview tidak mengubah status dan unduhan tidak membuka URL publik. Verifikasi browser setelah deployment; MuPDF yang tidak terpasang bukan error fatal.

## Auto Index rev.3 — QA wajib terhadap merge commit akhir

Jalankan tes Python auto_index, auto_index_review, incremental, admin_workflow, restricted_access, maintenance dan jobs_admin; jalankan Node admin_gateway dan seluruh npm test/test:index. Pastikan fixture database terpisah, tidak menggunakan environment produksi. Uji backoff tiga percobaan, kelanjutan dokumen valid, stale fingerprint, source permission, policy token berubah, preview admin dan penolakan request tanpa autentikasi. Uji browser Admin Center rev.3 dan satu siklus publikasi produksi sesuai [AUTO-INDEX.md](docs/AUTO-INDEX.md). Test baru belum diklaim lulus sampai output aktual tersedia.

## Regression terisolasi
Sebagai mekanik, gunakan worktree terpisah (commit yang direview), tidak mengubah production env/database, MTK_PRERENDER_ENABLED=0:
~~~bash
node --check server.js
node --check js/main.js
python3 -m py_compile scripts/admin_server.py scripts/backup_recovery.py scripts/config_recovery.py
npm test
npm run test:index
~~~
Jangan arahkan fixture ke database produksi. Node SQLite experimental warning dan ResourceWarning Python tercatat; investigate jika perlu, bukan alasan melewati test. Uji restore pada fixture/copy, bukan live.

## Final acceptance
1. Search merek/model.
2. Search kode error/isi manual dan verifikasi halaman sumber.
3. Watermarked PNG reader, pindah halaman dan zoom.
4. Guest dan direct URL restricted ditolak, raw PDF/database/.git tidak tersedia.
5. Login akun teknisi, logout/revoke dan hak sesuai.
6. Admin Access + Basic, sidebar, keyword aktif, backup list dan status; restore disabled saat busy.
7. Mobile dan desktop, navigasi keyboard.
8. Kontak bisnis WhatsApp, website, YouTube tanpa auto-send.

Jangan memakai Live Server untuk tes backend. Jangan menguji dengan export/download PDF raw. Static export script merupakan legacy/offline. Katalog metadata publik, dokumen restricted tetap terkunci; no index/source directory exposure. Uji akses incognito dan login canonical HTTPS. Jangan disable protection untuk sekadar tes.

## Server dan migrasi
Ikuti [operasi](docs/PRODUCTION-OPERATIONS.md) untuk counts, timers, mount, quick_check, backup, public/local health. Ikuti [migrasi](docs/VPS-MIGRATION.md) untuk restore rehearsal dan hash-rebind live + full-stage. Belum ada hasil end-to-end pada VPS baru. Load smoke lokal hanya pada jam sepi; cek argumen script, ukur p50/p95, error, resource dan dokumen unik; bukan SLA atau benchmark public. OCR coverage bukan akurasi; sampel 30–50 query yang diketahui bila mengevaluasi kualitas, jangan klaim akurasi tanpa bukti.

## Document Pipeline rev.4
Run all Node/Python suites plus `python3 -m py_compile scripts/document_health.py scripts/document_pipeline.py scripts/document_pipeline_admin.py scripts/auto_index.py scripts/admin_server.py`, `bash -n deploy/install-document-pipeline.sh` and `node --check js/admin_gateway.js`. See docs/DOCUMENT-PIPELINE.md for systemd sandbox, archive/restore, HIKARI migration and browser acceptance tests. No production data in QA.

## Bulk Download Center rev.5
Run the combined deploy/qa-bulk-download.sh <reviewed SHA> entrypoint. Use --install-deps only when explicitly provisioning a new compatible host and after reviewing dependency changes. It runs full regression, cross-mount actual ingestion, and real isolated HTTrack/Wget/Scrapy/Playwright/aria2 smoke fixtures including verified resume-cache reuse. See docs/BULK-DOWNLOAD.md.
