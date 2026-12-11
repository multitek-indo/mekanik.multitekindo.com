# Multitek Auto Index — rev. 3

## Tujuan dan cakupan
Masukkan PDF yang sah untuk didistribusikan ke `MTK_MANUAL_ROOT` (produksi: `/home/office.multititekindo.com/port3/MANUAL BOOK`). Semua subfolder merek/model terdeteksi secara rekursif. Gunakan staging di luar root untuk unduhan aktif; pindahkan/publikasikan setelah transfer selesai. Jangan menimpa dokumen yang telah terbit. Hanya PDF baru; perubahan dan penghapusan file terindeks tetap workflow review. Dokumen non-PDF, symlink dan folder tersembunyi tidak masuk scanner. Tidak ada full OCR ulang.

## Workflow otomatis
- Opt-in pada private admin service: `MTK_AUTO_INDEX=1`. UI menampilkan mode aktual, bukan asumsi. Saat mode ini aktif, API approval/publish/discard manual tidak dapat digunakan; jika perlu intervensi batch, nonaktifkan mode terlebih dahulu.
- Timer scan 5 menit (+ jitter 15 detik) adalah konfigurasi produksi yang disarankan. ACL repair root berjalan sebelum scanner, jika sudah dipasang. Controller memeriksa antrean sekitar setiap 120 detik; stabilitas minimum 120 detik dan sumber di-hash ulang. Timer incremental 2 menit. Maksimal 20 PDF per batch, OCR tetap sebagai mekanik.
- Controller memvalidasi PDF dengan pdfinfo, batas 1–5000 halaman dan izin ekstraksi. File gagal dicoba maksimal 3 kali per fingerprint (SHA-256 dan signature). Jeda minimum 120 lalu 240 detik; antrean yang valid tidak menunggu file yang sedang retry. PDF tanpa izin ekstraksi yang terkonfirmasi langsung HELD. Scanner-invalid (misalnya header tidak valid) tidak masuk OCR dan diperiksa kembali oleh scanner pada scan berikutnya.
- Jika ekstraksi tingkat dokumen gagal, staging batch yang belum terbit dibatalkan melalui mekanisme resmi, dokumen gagal dicatat, kandidat lain dipilih ulang. Batch yang valid tetap diproses; pekerjaan yang selesai sebelum kegagalan bisa perlu diulang karena snapshot tidak diterbitkan sebagian. Kegagalan sistem (mount, SQLite, snapshot, backup, tools/language pack, policy tidak tersedia) tidak dianggap PDF rusak; controller melaporkan pause, mencoba kembali berkala, dan kegagalan batch infrastruktur yang tidak teridentifikasi membutuhkan review. Tidak pernah memaksa publikasi.
- Sistem memakai aturan keyword tersimpan terakhir, mempertahankan manual locks, lock incomplete OCR, cover settings, dan hash matches terdahulu. Jika token kebijakan berubah setelah klasifikasi, worker mengembalikan status ke ready untuk klasifikasi ulang. Mutasi policy melalui admin dan publikasi memakai lock lintas proses. Jangan edit policy JSON secara langsung saat worker aktif. Kebijakan OFF yang sengaja disimpan tetap dihormati; OCR/filter keyword bukan jaminan kerahasiaan sempurna. Halaman kosong/parsial mengikuti kebijakan terakhir, bukan dianggap otomatis gagal total.
- Worker memverifikasi ulang sumber, signature staging/live, klasifikasi dan quick_check, membuat backup lalu publikasi atomik. Tidak ada raw PDF route publik, tidak ada hak tulis baru pada sumber, dan tidak ada perubahan manifest full awal.

## Admin Center
- Ringkasan: mode aktual, jumlah terbit, kandidat, retry, ditahan, invalid dan kondisi controller.
- Dokumen baru: progress batch tanpa tombol approval/publish saat otomatis aktif.
- Laporan indexing: daftar berpaginasi, path relatif, tahap, alasan/error stderr terpotong maksimal 2000 karakter, riwayat tiga percobaan, waktu retry dan peninjauan.
- Lihat PDF: preview PNG halaman yang dipilih (maksimal 1200 px, batas respons 2 MiB sebelum base64, timeout render 30 detik), hanya via admin autentikasi yang sudah ada, memverifikasi fingerprint. Jika Poppler gagal, gunakan MuPDF (`mutool draw`) bila terpasang, sumber tidak ditahan karena izin ekstraksi, dan ukuran sumber maksimal 32 MiB. Setiap renderer dibatasi 25 detik; output maksimum 1200 px dan 2 MiB. Preview alternatif bukan bukti integritas atau persetujuan publikasi. Jika keduanya gagal, tampilkan diagnostik.
- Unduh file asli (rev.3.1): opsi khusus admin pada laporan kegagalan aktif melalui POST yang sama (Cloudflare Access + autentikasi admin + pemeriksaan Origin dan CSRF). Wajib konfirmasi, ID laporan terikat fingerprint, tidak menerima path bebas, verifikasi ulang signature dan SHA-256 jika tersedia. Unduhan byte asli maksimal 32 MiB, `application/octet-stream`, attachment, no-store; tidak membuat URL PDF publik atau membuka enkripsi. File yang lebih besar diperiksa melalui SSH berizin. File invalid dengan signature belum tersedia memerlukan scan ulang. Periksa hanya sumber terpercaya dalam viewer terisolasi dan diperbarui. Tidak mengubah status held/retry, tidak mengedit file, tidak memicu publish atau bypass filter.
- Simpan file: catat keputusan, tetap held. Minta penghapusan: catat permintaan karantina, **tidak menghapus file**. Coba kembali: reset percobaan held yang masih sama, kecuali hold izin ekstraksi. Untuk invalid scanner, perbaiki/ganti sumber terlebih dahulu.
- File berubah atau hilang dari scan akan keluar dari laporan aktif. Keputusan tersimpan di state; bukan sistem audit permanen. Salin state untuk investigasi historis bila diperlukan.

## Karantina file yang diminta dihapus
Admin web tetap read-only. Root memeriksa path relatif dan alasan di laporan, memastikan file tidak terindeks atau sedang diproses, mencatat SHA-256 dan memindahkan hanya file yang telah ditinjau ke folder karantina di luar MANUAL BOOK pada mount yang sama. Jangan gunakan wildcard atau penghapusan rekursif. Setelah pemindahan, lakukan scan berikutnya. File terindeks, file berubah, atau permintaan menghapus dokumen asli perlu workflow review terpisah. Tidak ada penghapusan permanen otomatis.

## Deployment
Gunakan branch baru dan pull request. QA terhadap **commit akhir** (bukan hanya branch sebelum merge), pada git archive/worktree sementara tanpa environment/database produksi. Jalankan tes di TESTING.md termasuk Node admin gateway, Python auto_index, auto_index_review, incremental, admin_workflow, maintenance dan restricted_access.
Sebelum update: backup konfigurasi dan DB, hentikan timer sementara, pastikan worker scan/incremental/backup dan full OCR tidak aktif; jangan kill OCR. Jangan deploy pada batch building/publish_requested/ready; selesaikan atau review dahulu. Update fast-forward commit yang lulus QA sebagai mekanik (administrasi root). Restart private admin **dan hub** karena allowlist gateway berubah; pastikan konfigurasi lain (jobs, Cloudflare, ACL, keyword) tidak tertimpa. Pastikan drop-in:
```ini
# /etc/systemd/system/multitek-mechanic-admin.service.d/20-auto-index.conf
[Service]
Environment=MTK_AUTO_INDEX=1
```
```ini
# /etc/systemd/system/multitek-mechanic-scan.timer.d/20-auto-index.conf
[Timer]
OnCalendar=
OnCalendar=*-*-* *:00/5:00
RandomizedDelaySec=15s
Persistent=true
```
Jalankan systemctl daemon-reload, start kembali timer incremental/scan/backup, verifikasi service aktif dan portal HTTP 200. Jangan ubah permission write untuk user mekanik. Gunakan `journalctl -u multitek-mechanic-admin.service --no-pager` dan `/usr/local/sbin/multitek-index-status` jika tersedia. State aktif: `database/auto-index-state.json`; status batch: `database/incremental-job.json`. Jangan mengedit state/DB live manual.

## Acceptance produksi
1. Pastikan UI menunjukkan mode otomatis dan tidak meminta approval/publish.
2. Tambahkan satu PDF berizin yang belum diindeks dengan frasa uji unik. Pastikan scan → queued → building → ready → publish_requested → published tanpa klik. Cek path/hash di docs atau duplicate ledger; cari frasa di portal dengan hak akses yang tepat.
3. Pada lingkungan QA/fixture (bukan sengaja menambah kerusakan ke produksi), uji satu PDF rusak dan satu valid; pastikan retry 3 kali, held, dokumen valid terbit, laporan berisi stderr. Uji invalid-header, preview yang gagal, review keep/removal/retry, identitas berubah, unauthorized POST. Pastikan keyword terbaru, lock manual, dan akses restricted tetap berlaku.
4. PR/merge saja bukan bukti deployment atau satu siklus sukses.

## Pause / rollback
Untuk kembali ke mode manual, set MTK_AUTO_INDEX=0 di drop-in admin (jangan menghapus konfigurasi lain), daemon-reload lalu restart private admin ketika idle. Antrean yang sudah diminta bisa dilanjutkan worker; selesaikan/review sebelum perubahan kode. Rollback kode melalui revert commit yang direview, ulangi QA, restart admin dan hub. Pertahankan database dan backup hasil publikasi yang valid; tidak perlu restore database hanya untuk rollback UI/controller. State retry disimpan terpisah, jangan hapus tanpa backup. Jika perlu, kembalikan interval scan lama melalui drop-in timer.
