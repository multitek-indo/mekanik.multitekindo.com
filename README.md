# Multitek Mechanic Hub

**Baseline operasional V6.2 — 12 Desember 2026.** Portal manual book dan pengetahuan teknis garment: pencarian lokal, reader, OCR/indexing otomatis, bulk PDF download, document recovery, admin access control.

## Mulai dari sini
- [Pusat dokumentasi (START HERE)](docs/START-HERE.md)
- [Instalasi baru / rebuild](docs/INSTALL-CURRENT.md)
- [Migrasi dan disaster recovery](docs/MIGRATION-CURRENT.md)
- [Maintenance, monitoring, troubleshooting, antrean download](docs/OPERATIONS-CURRENT.md)
- [Release notes & QA V6.2](docs/RELEASE-2026-12-12.md)

Runtime produksi terverifikasi: [c87f940](https://github.com/multitek-indo/mekanik.multitekindo.com/commit/c87f94076bf759fd5d011a3d83da79c28299a6fb), PR #19; 170 regression tests dan 5 adapter smoke tests PASS. Package version 1.1.0, bulk engine 6, discovery V6.1, Admin Recovery Center V6.2. V6.3 belum tersedia.

## Prinsip instalasi
Gunakan baseline terkini sekali, bukan mengulang semua upgrade historis. Git menyimpan kode dan prosedur, bukan PDF/database/credential/state produksi. Backup independen tetap wajib. Lakukan QA di target, jangan menjalankan root script dari checkout yang writable oleh service account. Instalasi baru dan migrasi penuh masih memerlukan acceptance test target.

## Developer
Node >=22 dan Python; `npm test`, `npm run test:index`. Untuk full isolated QA pada host yang memenuhi dependency dan konfigurasi, ikuti panduan instalasi. Preview `npm start` menggunakan localhost. Tidak ada raw PDF publik. Jangan deploy branch eksperimen.

Riwayat pengembangan dan README sebelumnya tetap tersedia pada [baseline runtime](https://github.com/multitek-indo/mekanik.multitekindo.com/blob/c87f94076bf759fd5d011a3d83da79c28299a6fb/README.md) dan [CHANGELOG](CHANGELOG.md). Dokumen lama merupakan referensi detail, bukan target release lama untuk instalasi baru.
