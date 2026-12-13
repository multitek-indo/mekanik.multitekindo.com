# Multitek Mechanic Hub

**Acuan rilis: v6.6.2 (V6.6B), 13 Desember 2026.** Runtime V6.6B telah diterapkan pada commit `71bb3357069b7c3aa09e8233e774694e499868a3` (PR #26). Sinkronisasi v6.6.2 hanya label UI, metadata package dan dokumentasi; tidak ada perubahan logika, konfigurasi, schema atau worker. Verifikasi commit deploy dan tag rilis sebelum instalasi. GitHub `main` adalah acuan kode; konfigurasi dan data privat tetap di host.

Portal manual book dan pengetahuan teknis garment: pencarian lokal, reader, OCR/indexing, bulk PDF download, document recovery dan admin access control.

## Mulai dari sini
- [Pusat dokumentasi (START HERE)](docs/START-HERE.md)
- [Release notes v6.6.2](docs/RELEASE-V6.6.2.md)
- [Instalasi baru / rebuild](docs/INSTALL-CURRENT.md)
- [Migrasi dan disaster recovery](docs/MIGRATION-CURRENT.md)
- [Maintenance dan troubleshooting](docs/OPERATIONS-CURRENT.md)
- [Reader flow control](docs/READER-V66B.md)
- [Riwayat perubahan](CHANGELOG.md)

## Prinsip instalasi
Gunakan satu release yang diverifikasi, bukan mengulang semua upgrade historis. Git menyimpan kode dan prosedur, bukan PDF/database/credential/state produksi. Backup independen wajib. Fresh install dan migrasi penuh belum diuji end-to-end pada host lain; panduan lama memerlukan review target. Jangan jalankan script root dari checkout yang writable oleh service account.

## Developer
Node >=22 dan Python; `npm test`, `npm run test:index`. Lakukan QA terisolasi pada SHA yang tepat, review PR, verifikasi tree dan rollback sebelum deployment. Tidak ada raw PDF publik. Jangan deploy branch eksperimen.
