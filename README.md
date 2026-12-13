# Multitek Mechanic Hub

**Acuan rilis: v6.7.0 (Multilingual V1), 13 Desember 2026.** Runtime multilingual telah diterapkan pada commit `5260b92afe8d2af09f3d01922985df704dfdf5b2` (PR #28); sinkronisasi v6.7.0 hanya label, entri terjemahan versi, metadata package dan dokumentasi. Verifikasi SHA deploy dan tag sebelum instalasi. GitHub `main` adalah acuan kode; konfigurasi dan data privat tetap di host.

Portal manual book dan pengetahuan teknis garment: pencarian lokal, reader, OCR/indexing, bulk PDF download, document recovery dan admin access control.

## Mulai dari sini
- [Pusat dokumentasi (START HERE)](docs/START-HERE.md)
- [Release notes v6.7.0](docs/RELEASE-V6.7.0.md)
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
