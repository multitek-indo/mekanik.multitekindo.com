# v1.1.0 — Lowongan kerja dan Traktir Kopi

Fitur baru berada pada branch review, belum deployed sampai QA dan acceptance lulus.

## Publik
- /lowongan: daftar terbaru, 20 per halaman, tanpa login.
- /lowongan/pasang: link langsung yang dapat dibagikan kepada HRD. Nama perusahaan wajib. Alamat, PIC, nomor PIC, website sumber, posisi, deskripsi dan poster opsional; minimal salah satu posisi/deskripsi/link/poster agar posting tidak kosong. Persetujuan hak publikasi dan informasi kontak publik wajib.
- /donasi: dukungan sukarela, akses manual tetap gratis. Admin mengisi HTTPS link penyedia pembayaran miliknya; tidak ada rekening atau QRIS buatan, tidak memproses pembayaran di portal.
- Lowongan lolos validasi langsung terbit; tidak ada persetujuan admin. Tampil 30 hari, record lebih tua dari 90 hari dibersihkan saat penyimpanan posting baru. Admin dapat hapus lebih awal. Backup lama dapat menyimpan record terdahulu sampai rotasi.
- Poster optional JPEG/PNG/WebP sampai 10 MiB input; server decode Pillow nonroot, tolak SVG/GIF/animasi/lebih dari 20 juta pixel, re-encode JPEG max 1800 px dan 768 KiB, tanpa EXIF. Tidak ada executable upload atau static upload folder. Header/encoding bukan jaminan bebas konten menipu; jangan anggap lowongan terverifikasi. Pengguna diminta cek perusahaan dan tidak transfer uang rekrutmen.

## Abuse control
Limit sliding window pada pengiriman yang melewati pemeriksaan origin, panjang request dan cookie. IP/jaringan (IPv6 /64) dan cookie browser: dua pengiriman dalam 10 menit atau lima dalam 24 jam; percobaan berikutnya memblokir identitas terkait selama 24 jam. Percobaan yang gagal validasi isi dapat ikut dihitung. Perusahaan dan nomor kontak yang dinormalisasi: tiga dalam 10 menit atau delapan dalam 24 jam, termasuk dari IP berbeda. Satu IP tidak membuktikan satu orang; NAT dan perusahaan bersama dapat kena false positive, pengguna dapat meminta admin membuka blokir. Cookie dapat dihapus, nomor/PIC dapat dipalsukan; ini heuristic, bukan autentikasi identitas dan bukan proteksi absolut. IP memakai CF-Connecting-IP hanya jika MTK_TRUST_CF_IP=1 dan koneksi dari loopback terpercaya, sama dengan guard existing. Jangan percaya header dari proxy luar atau membuka origin publik. Data identitas memakai HMAC dengan secret persisten; tidak simpan raw IP; nomor PIC yang diisi sendiri merupakan data publik posting. Limit global 40 pengiriman/jam, 150/hari, maksimal dua upload berjalan. Exact duplicate 24 jam ditolak. Anti-spam state persisten dalam SQLite. Report agregat maksimum 2.000 identitas, 100 terakhir di admin; kedaluwarsa >30 hari dipangkas saat pengiriman baru. Blokir hanya posting, bukan pencarian/manual book. Rate limiting tidak menghilangkan semua risiko scam dan bot.

## Admin
Admin Center > Lowongan kerja & donasi: daftar 20/halaman, lihat poster (termasuk hidden), sembunyikan/tampilkan/hapus dengan konfirmasi, laporan blokir, buka blokir, pengaturan link pembayaran. Lowongan kedaluwarsa tidak dipublikasikan kembali melalui show; buat posting baru bila masih dibutuhkan. Unblock per identitas; jaringan dan browser bisa memiliki block terpisah. Link donasi kosong menonaktifkan tombol, bukan akses manual. Akses menggunakan Access + Basic auth, CSRF origin dan exact route allowlist yang ada. Jangan menaruh payment link yang memuat secret pribadi. Admin endpoint tidak publik.

## Penyimpanan dan backup
Default tidak aktif sampai MTK_JOBS_DB dikonfigurasi. Database baru terpisah: /home/office.multititekindo.com/mechanic-hub-data/jobs/jobs.sqlite, owner mekanik, parent 0700, DB 0600. Maksimum 200 posting tersimpan, total blob 128 MiB, SQLite page cap 65.536 (sekitar 256 MiB jika page size 4 KiB). Saat penuh, posting ditolak dan admin dapat hapus posting lama; tidak menghapus posting aktif otomatis. Poster BLOB dan konfigurasi donasi masuk scheduled backup tujuh set setelah activation; restore index UI tidak memulihkan jobs DB. Backup offline seluruh DATA mencakup jobs. Untuk restore jobs saja, hentikan hub/admin, pastikan tidak ada backup worker aktif, backup DB saat ini, quick_check snapshot jobs.sqlite, restore atomic dengan mode 0600 dan ownership mekanik, start dan tes publik/admin. Pertahankan secret di DB untuk konsistensi blokir. Jangan hapus sidecar saat writer hidup. Jangan simpan DB ke Git. Backup config helper mencakup drop-in baru bila terpasang.

## QA
Jalankan worktree terpisah sebagai mekanik, tanpa MTK_JOBS_DB produksi:
~~~bash
unset MTK_JOBS_DB MTK_ADMIN_WEB
export MTK_PRERENDER_ENABLED=0
node --check server.js
node --check js/jobs.js
node --check js/jobs_ui.js
python3 -m py_compile scripts/jobs_admin.py scripts/job_poster.py scripts/admin_server.py scripts/maintenance.py
npm test
npm run test:index
~~~
Tes jobs memakai temp DB dan fixture, bukan data produksi. Setelah QA pass dan merge, lakukan deployment terpin/FF-only ketika worker idle. Jangan deploy draft. Ambil config backup sebelumnya dan pastikan mount benar. Siapkan hanya direktori baru dan drop-in service spesifik (template berikut, review jika file sudah ada):

~~~bash
DATA=/home/office.multititekindo.com/mechanic-hub-data
mountpoint -q /home/office.multititekindo.com || exit 1
install -d -o mekanik -g mekanik -m 0700 "$DATA/jobs"
for svc in hub admin; do
 D="/etc/systemd/system/multitek-mechanic-$svc.service.d"
 install -d -o root -g root -m 0755 "$D"
 test ! -e "$D/jobs.conf" || { echo "Review existing jobs.conf"; exit 1; }
 (umask 022; cat > "$D/jobs.conf" <<'CONF'
[Service]
Environment=MTK_JOBS_DB=/home/office.multititekindo.com/mechanic-hub-data/jobs/jobs.sqlite
ReadWritePaths=/home/office.multititekindo.com/mechanic-hub-data/jobs
CONF
 )
 chmod 0644 "$D/jobs.conf"
done
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/multitek-mechanic-hub.service /etc/systemd/system/multitek-mechanic-admin.service
# Only after validated source deploy, idle workers and operator approval:
systemctl restart multitek-mechanic-hub.service multitek-mechanic-admin.service
~~~
Both applications restart (visitor sessions may reset); no reindex/manual DB migration. Backup timer reads DATA/jobs/jobs.sqlite when present; no new timer. If rollback, preserve jobs DB, remove only dedicated jobs.conf (archive privately), deploy prior compatible code, daemon-reload/restart hub/admin. Older maintenance does not know jobs.sqlite in daily sets, so review retention of such sets after rollback; do not delete backup blindly.

Browser acceptance: public navigation/HP, direct HR link, valid test job immediate listing, poster view, unauthorized admin denied, hide/show/delete from admin, isolated spam test (avoid blocking real network), donation empty/saved, existing search/reader/keyword/backup unchanged. Do not use real payment link or real personal details until owner authorizes. Delete test posting after acceptance; no live mass posting. Before enabling donation use verified owner HTTPS link. No automated transfer or financial record tracking.
