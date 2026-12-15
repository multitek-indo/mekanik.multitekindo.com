# Multitek Mechanic Hub

**Target rilis: v6.8.1 (Production Hardening), 15 Desember 2026.** Baseline produksi v6.8.0 tetap berlaku sampai acceptance deployment; lihat [runbook v6.8.1](docs/RELEASE-V6.8.1-HARDENING.md). GitHub `main` adalah acuan kode; data dan konfigurasi privat tetap di host.

Portal manual book dan pengetahuan teknis garment: pencarian lokal, reader, OCR/indexing, bulk PDF download, document recovery dan admin access control.

## Mulai dari sini
- [Pusat dokumentasi (START HERE)](docs/START-HERE.md)
- [Release notes v6.8.1](docs/RELEASE-V6.8.1-HARDENING.md)
- [Release notes v6.8.0](docs/RELEASE-V6.8.0.md)
- [Instalasi baru / rebuild](docs/INSTALL-CURRENT.md)
- [Migrasi dan disaster recovery](docs/MIGRATION-CURRENT.md)
- [Maintenance dan troubleshooting](docs/OPERATIONS-CURRENT.md)
- [Reader flow control](docs/READER-V66B.md)
- [Multilingual V1](docs/MULTILINGUAL-V1.md)
- [Riwayat perubahan](CHANGELOG.md)

## Prinsip instalasi
Gunakan satu release yang diverifikasi, bukan mengulang semua upgrade historis. Git menyimpan kode dan prosedur, bukan PDF/database/credential/state produksi. Backup independen wajib. Fresh install dan migrasi penuh belum diuji end-to-end pada host lain; panduan lama memerlukan review target. Jangan jalankan script root dari checkout yang writable oleh service account.

## Developer
Node >=22 dan Python; `npm test`, `npm run test:index`. Lakukan QA terisolasi pada SHA yang tepat, review PR, verifikasi tree dan rollback sebelum deployment. Tidak ada raw PDF publik. Jangan deploy branch eksperimen.
