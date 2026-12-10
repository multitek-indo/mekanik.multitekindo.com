# Audit dokumentasi v1.0.0

Tanggal 11 Desember 2026. Acuan source tree stabil [4e53af6](https://github.com/multitek-indo/mekanik.multitekindo.com/commit/4e53af604749f9293909d312a304af583260a983), PR #1–5, log terminal yang disediakan operator dan riwayat percakapan proyek yang tersedia. Ini audit dokumentasi terhadap kode dan bukti operasional, bukan akses langsung ke VPS, bukan audit pentest, bukan bukti restore lintas VPS. Riwayat chat yang tidak tersedia, konfigurasi rahasia dan log yang belum dikirim tidak diasumsikan.

| Dokumen sebelum audit | Ketidaksesuaian / kekurangan | Koreksi |
|---|---|---|
| MECHANIC-HUB-RUNBOOK.md (REV01 v0.7.4) | baseline 77 tes, worker 4/cache 128 MiB, status full OCR belum selesai, belum mengintegrasikan Admin rev2, recovery helper, retention dan config backup | Runbook utama v1.0.0, pecah prosedur install/migration/operations/troubleshooting; versi lama tetap di Git history |
| VPS-INSTALL.md (v0.3.0–0.3.2) | private trial path, direct indexing legacy, raw PDF wording, dependency kurang chi_tra/Pillow/font, belum ada unit/timer/drop-in dan root helper terkini | Fresh install end-to-end, five-language OCR staging, pinned helpers, permission dan tunnel |
| README.md | tautan runbook 0.7.4/16 bab, deskripsi sejarah bisa dianggap aktif | Entry point v1.0.0, tandai bagian release historis |
| TESTING.md (v0.3.0) | menyarankan static export/unduh/Live Server sebagai QA produksi, tidak mencakup guard, admin/SQLite/backup | QA stable 109 tests, 8 acceptance, keamanan dan restore rehearsal |
| ADMIN.md | instruksi lama PUBLISH, manual backup tak dibatasi, kosong keyword lama, restore manual | Tandai historis; arahkan alur Admin rev2 dan operasi terkini |
| RECOVERY-IMPORT.md | non-root copy langsung pada source read-only; save keyword ulang dan ketik PUBLISH lama | Gunakan root helper terpin, review plan SHA, non-root apply/queue, one-click publish |
| CACHE-IMPORT.md | opsional cache dan copy helper benar, tetapi pin/actual status/ruang root belum terintegrasi | Tautkan install/operasi; cache private dan helper pin terverifikasi |
| PERFORMANCE-RECOVERY.md | benchmark/koleksi awal 3904 bukan baseline launch; "no persistent cache" historis; recovery retry belum tercatat | Tandai snapshot historis dan status akhir di runbook |
| PRERENDER.md | petunjuk pilot pra-merge v0.8.3; status produksi OFF belum ditonjolkan | OFF pada stable launch; aktivasi ditunda, referensi ops |
| ADMIN-SIMPLE-WORKFLOW.md | rev1 belum menunjukkan sidebar rev2 dan latest | Tautkan rev2; workflow one-click tetap |
| ADMIN-RECOVERY.md | desain benar, bukti actual permission/retention belum dicatat, root helper pin tidak eksplisit | Tambahkan hasil nyata dan prosedur install/diagnosis |
| CHANGELOG.md | 0.8.4 development lama ada tetapi 1.0.0 sudah merekam stable baseline | Pertahankan changelog historis; tambahkan catatan dokumentasi, jangan mengubah versi aplikasi |

## Bukti penting dari pekerjaan yang telah dilakukan
- Full OCR 3.904 dokumen awal, append-only berkembang 3.924 -> 3.944 -> 3.964 -> 3.984. Batch 3 20 dokumen/923 halaman/3 partial. Final live 170.742 halaman/879 partial, quick_check ok. Tidak perlu reindex untuk update docs/UI.
- Root importer dibutuhkan karena mekanik read-only pada koleksi asli; pemilik storage bukan service. Helper SHA pin, no overwrite, lock, validate/queue sebagai nonroot.
- Admin rev2 merge 043ce14a21841bf0162f2b1c1b561b1b84e9666c, deploy hanya restart admin; PID web tetap, local admin 401 expected, public HTTP 200. Sidebar, backup, pemulihan keyword. Retention aktual 7->5 setelah publikasi, 4,2 GiB total backup.
- Root config helper terverifikasi blob 5c6b37f4cbe5b3566540adda88583466abb8e6ba. Dua kegagalan unsafe dir/file dan PermissionError nonroot diselesaikan koreksi root go-w; snapshot 16 file/76 KiB sukses.
- Recovery JACK run awal 298 existing valid +161 downloaded +7 gagal; retry 378 existing +81 recovery valid +5 downloaded +2 gagal. Empat kandidat invalid_structure/missing_eof, valid recovery 168 halaman total, unindexed. Tidak ada replacement aktual.
- QA 122/122 merupakan branch eksperimen v0.8.5-A/B, bukan main. Stable 109/109 + owner acceptance 8/8. PR #4 dipertahankan draft; PR #5 merged release metadata v1.0.0. Deployment footer/tag terakhir belum dilaporkan pada audit.
- Pre-render engine terpasang, OFF, belum production benchmark; disk cache on-demand dengan worker/cache baseline yang dilaporkan. Final server sehat saat log diambil, bukan SLA.

## Yang masih perlu diverifikasi saat kesempatan maintenance berikut
Tidak menjadi pekerjaan fitur tambahan atau syarat merge dokumentasi.
1. Rekam exact commit dan footer produksi/tag; jangan mengklaim deployment dari merge saja.
2. Capture privat effective systemd unit/env/drop-in (jangan publish rahasia), UUID/fstab, UID/GID ACL, versi Node/Python/Poppler, tunnel Access. Template install tidak identik dengan unit hub aktual, yang tidak ada dalam repo deploy.
3. Restore rehearsal pada VPS/VM isolated dengan backup off-site: rebind live/full stage, validate manifest dan ledger, tes search/protection, acceptance dan rollback. Belum ada bukti migrasi aktual; helper lama belum ada regression khusus pada stable suite. Jangan jalankan percobaan pada produksi.
4. Review backup harian/off-site aktual dan retensi, admin config restore test pada fixture. Credential/Cloudflare/analytics/VM tidak termasuk backup manual. Catat RPO/RTO berdasarkan rehearsal, bukan asumsi.
5. Review warning Python unclosed database dan benchmark penuh saat sepi jika dibutuhkan; tidak menyatakan security/performance certified.

Dokumen ini tidak menambahkan runtime code, unit aktif, database, secret, atau restart layanan. Referensi source utama: server.js, js/admin_gateway.js, js/content_guard.js, js/restricted_access.js, js/prerender.js, js/render_disk_cache.js, scripts/admin_server.py, admin_workflow.py, maintenance.py, incremental.py, bulk_index.py, manual_index.py, mtk_rebind_index.py, backup_recovery.py, config_recovery.py, import_recovery.py, admin_copy_recovery.py, recover_jack.py, deploy/*.service/timer. Simpan riwayat privat operator terpisah.
