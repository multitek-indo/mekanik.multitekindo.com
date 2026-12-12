# Runbook produksi Multitek Mechanic Hub v1.0.0

> **Referensi historis.** Untuk baseline V6.2 gunakan [panduan aktif](START-HERE.md) dan [START-HERE](START-HERE.md). Jangan checkout SHA lama atau menjalankan urutan deployment lama tanpa mengikuti override panduan aktif.


> Untuk mode penambahan PDF otomatis, retry per dokumen, laporan kegagalan dan konfigurasi deployment terbaru, lihat [Multitek Auto Index rev.3](AUTO-INDEX.md). Workflow manual di bawah hanya digunakan saat mode otomatis dinonaktifkan.

Revisi 02 — 11 Desember 2026. Dokumentasi operator berbahasa Indonesia. Acuan kode stabil:
[4e53af604749f9293909d312a304af583260a983](https://github.com/multitek-indo/mekanik.multitekindo.com/commit/4e53af604749f9293909d312a304af583260a983).
Perubahan dokumentasi sesudah commit tersebut bukan perubahan runtime.

## Mulai dari sini

| Kebutuhan | Panduan |
|---|---|
| VPS kosong / install ulang | [VPS-INSTALL.md](VPS-INSTALL.md) |
| Pindah VPS, disk, VM atau pulihkan bencana | [VPS-MIGRATION.md](VPS-MIGRATION.md) |
| Pengoperasian harian, backup, impor, update | [PRODUCTION-OPERATIONS.md](PRODUCTION-OPERATIONS.md) |
| Diagnosis dan recovery masalah | [TROUBLESHOOTING.md](TROUBLESHOOTING.md) |
| Temuan audit dan bukti baseline | [DOCUMENTATION-AUDIT.md](DOCUMENTATION-AUDIT.md) |

Panduan detail fitur yang tetap relevan: [ADMIN-SIMPLE-WORKFLOW.md](ADMIN-SIMPLE-WORKFLOW.md),
[ADMIN-RECOVERY.md](ADMIN-RECOVERY.md), [CACHE-IMPORT.md](CACHE-IMPORT.md),
[RECOVERY-IMPORT.md](RECOVERY-IMPORT.md), [PRERENDER.md](PRERENDER.md).
Riwayat teknis lama: [ADMIN.md](ADMIN.md), [PERFORMANCE-RECOVERY.md](PERFORMANCE-RECOVERY.md),
[runbook v0.7.4 REV 01](https://github.com/multitek-indo/mekanik.multitekindo.com/blob/4e53af604749f9293909d312a304af583260a983/docs/MECHANIC-HUB-RUNBOOK.md).
Jika instruksi historis berbeda, ikuti lima panduan terkini di tabel atas. Jangan menjalankan contoh lama tanpa review.

## Baseline yang terverifikasi dari log operator
11 Desember 2026 sekitar 02:52 WIB:
- 3.984 PDF terbit, 170.742 halaman, 879 halaman missing/partial. Coverage berdasarkan flag 99,49%, bukan akurasi OCR.
- Batch incremental ketiga: 20/20, 923 halaman, tiga partial, published. SQLite quick_check = ok.
- Hub, admin, scan/backup/incremental timer, cloudflared: enam active. HTTP publik 200.
- Backup database manual/prepublish lima file; total folder backup sekitar 4,2 GiB; retensi berjalan setelah publikasi.
- RAM 7,2 GiB, available 6,0 GiB; swap 3,8 GiB, digunakan 162 MiB; root filesystem 48 GiB (31% digunakan), data 314 GiB (27% digunakan).
- Baseline stabil Admin rev.2: 44 Node + 65 Python = 109/109. Delapan acceptance browser dinyatakan lulus oleh pemilik.
- Root configuration backup pertama sukses: 16 file, 76 KiB, snapshot 20261210T192426-709980Z. Root helper integrity diverifikasi.
- PR #5 merge v1.0.0: perubahan identitas versi dan dokumentasi saja. Pada saat audit ini log deployment akhir v1.0.0/tag belum diterima; jangan mengklaim footer atau tag telah terverifikasi tanpa cek.
- PR #4 (v0.8.5-A/B) masih terpisah: 122 tes fixture lulus, empat kandidat unindexed dengan EOF hilang, belum diganti. Tidak termasuk stable release. Retry recovery JACK berakhir 464 dari 466 hasil valid/berhasil (dua gagal). Sisa import dan pre-render benchmark ditunda, tidak memblokir rilis stabil.

## Arsitektur

~~~text
Browser HTTPS (guest / akun teknisi)
    -> Cloudflare Tunnel -> Node 127.0.0.1:8080
         -> katalog, FTS5, resolver PDF, Poppler/Pillow PNG watermark
         -> cache privat RAM + disk, sesi/grant/rate limit
         -> /admin/ : Access JWT + Basic admin -> Python 127.0.0.1:8081
              -> approval, kebijakan, akun, backup
    Storage ext4 / mount tetap
         -> PDF asli (read-only bagi mekanik)
         -> SQLite + manifest + staging + kebijakan + backup
    systemd timer scan / incremental OCR / backup
~~~

| Komponen | Lokasi atau nilai |
|---|---|
| Repository | https://github.com/multitek-indo/mekanik.multitekindo.com |
| Checkout | /home/mekanik/mekanik.multitekindo.com |
| Service account | mekanik:mekanik (bukan root) |
| Storage mount | /home/office.multititekindo.com |
| Manual root | /home/office.multititekindo.com/port3/MANUAL BOOK |
| Data root | /home/office.multititekindo.com/mechanic-hub-data |
| Database live | DATA/database/manuals.sqlite |
| Full stage | DATA/database/full-ocr-stage.sqlite |
| Full checkpoint | DATA/database/full-ocr-stage.sqlite.work.sqlite |
| Full report | DATA/logs/full-index.json |
| Manifest awal | DATA/inventory/full-approved.json |
| Incremental | DATA/database/incremental-job.json dan incremental-stage.sqlite |
| Scan | DATA/inventory/maintenance-scan.json |
| Policy / akun teknisi | DATA/database/document-access.json dan member-accounts.json |
| Review / lead legacy | DATA/database/technical-reviews.sqlite dan business-leads.sqlite |
| Admin Basic hash | /var/lib/multitek-mechanic-admin/password.json |
| Analytics | /var/lib/multitek-mechanic-analytics/events.sqlite |
| Cache PNG private | /var/cache/multitek-mechanic-render |
| Recovery JACK | MOUNT/httrack-recovery/JACK-api/files |
| Recovery JUKI | MOUNT/httrack-recovery/JUKI-httrack |
| Env | /etc/multitek-mechanic-hub.env dan /etc/multitek-mechanic-admin.env |
| Config snapshots | /var/backups/multitek-mechanic-config |
| Helper root | /usr/local/sbin/multitek-copy-recovery dan multitek-config-recovery |
| Publik | https://mekanik.multitekindo.com/ |
| Admin | https://mekanik.multitekindo.com/admin/ |

MOUNT dan DATA adalah singkatan di tabel. Ejaan mount sengaja dipertahankan. Pada produksi perangkat yang dilaporkan /dev/sdb1 ext4; jangan menggunakan nama device tersebut secara otomatis di VPS baru. Unit dan beberapa helper mengunci mount/path tertentu. Pertahankan path dan hostname kecuali melakukan perubahan kode teruji.

## Batas dan keputusan
- Node >=22 dengan node:sqlite; Python >=3.10, SQLite FTS5, Poppler, Tesseract lima bahasa, Pillow dan font DejaVu. Tidak perlu LLM/GPU.
- Worker render 6, RAM cache 256 MiB, disk cache 10 GiB/20.000 entri, pre-render OFF adalah baseline konfigurasi yang dilaporkan. Default kode berbeda (4/128, disk cache opt-in).
- Unit hub aktual dan isi semua drop-in tidak disimpan di Git. Template instalasi baru bukan salinan aktual. Migrasi harus mengambil backup konfigurasi asli secara privat.
- Backup lokal tidak sama dengan backup luar server atau VM. Retensi lima manual/prepublish, tujuh harian, lima konfigurasi. Backup konfigurasi tidak menyertakan admin hash, Cloudflare, OS, PDF atau database.
- Seluruh perubahan file lama yang telah diindeks memerlukan prosedur tersendiri. Tidak ada production replacement manager di v1.0.0. Tidak ada auto-approval/publish. Jangan gunakan helper eksperimen dari PR #4.
- Pengujian fresh install dan migrasi end-to-end pada VPS baru belum dilakukan; helper rebind telah ada sebagai alat offline lama, bukan bukti migrasi aktual. Uji pada salinan dan pertahankan server lama.
- Dokumentasi publik tidak boleh memuat password, token, private key, IP, kredensial tunnel, manifest/data rahasia atau isi backup. Simpan inventaris aktual terenkripsi di luar Git.
