# Multitek Mechanic Hub — v0.3.0

Portal kerja mekanik garment. Mobile-first, logo asli Multitek, menu ringkas dan pencarian manual lokal. Tidak memerlukan dependency npm.

## Preview
Node.js 22+. `git pull`, lalu `npm start` (localhost:8080). Atau VS Code Live Server seperti sebelumnya (port 2222). Gunakan HTTP lokal, bukan file://. `npm test` untuk pengujian.

## VPS / pencarian isi PDF (v0.3.0)

Lihat [VPS installation](docs/VPS-INSTALL.md). Mode utama membaca folder MANUAL BOOK secara rekursif melalui approval manifest, mengindeks isi per halaman dengan Poppler/Tesseract dan SQLite FTS5, serta menyediakan API katalog, pencarian dan PDF. Gunakan npm start, bukan Live Server, untuk API. Mode snapshot sebelumnya tetap tersedia untuk trial lokal saja.

## Manual dari server sendiri (fallback snapshot v0.2.0)
Tidak ada redirect ke produsen untuk manual. Portal membaca library/catalog.json dan PDF dari folder library/pdfs. Katalog belum berisi dokumen aktual karena akses file Nextcloud belum tersedia.

1. Buat folder terpisah **manual-public-approved** di luar repository. Hanya salin/sinkronkan manual yang sudah diperiksa dan boleh dibagikan. JANGAN arahkan ke root Nextcloud atau folder software.
2. Struktur: manual-public-approved/JUKI/DDL-9000C/Instruction Manual.pdf (contoh struktur, bukan inventaris aktual).
3. Nextcloud Desktop atau rclone dapat menyinkronkan folder publik tersebut ke folder staging lokal. Gunakan akun khusus read-only yang hanya diberi akses ke folder publik. Jangan simpan app password di repository.
4. Dari terminal project:
   
   ```powershell
   npm run library:publish -- --approved "D:\manual-public-approved"
   ```
   
   Di Linux gunakan path absolut folder staging. Generator membaca PDF di tingkat merek/model, cek header PDF, hash dan duplikasi, lalu membuat snapshot library/catalog.json dan library/pdfs. Tidak menyalin EXE/APK/ZIP atau folder software/firmware; tidak mengikuti symlink. Header PDF bukan pemindaian malware: administrator wajib memeriksa isi, keamanan, dan hak publikasi sebelumnya. Generator menolak snapshot kosong dan mempertahankan snapshot lama saat validasi gagal. Untuk pencabutan seluruh koleksi, hapus/pindahkan folder library yang dihasilkan secara manual dan pastikan deployment menghapus file lama.
5. Refresh browser. Baca PDF di portal atau unduh langsung. Mobile yang tidak mendukung iframe PDF bisa memakai Buka PDF di tab baru.
6. Ulangi export setelah koleksi diperbarui. Folder library diabaikan Git; jangan commit PDF atau rahasia. Untuk hosting publik, deploy hanya aset publik (index, css, js, data, assets dan library hasil export), bukan repository utuh. Server Node ini untuk localhost, bukan produksi. Publikasikan snapshot ke hosting independen bila jaringan kantor tidak stabil.

## Software Request
Nama awal dari screenshot: PM-1, JUKI Smart App, SM-300BD, YANO2017-7-11. Nama folder lain ditampilkan sebagai kategori, bukan diklaim sebagai nama aplikasi. Visual referensi resmi JUKI bersumber dari halaman produk/solusi dan masih perlu uji browser serta izin penggunaan sebelum peluncuran. Preview eksternal memiliki fallback. Screenshot SM-300BD dan YANO2017 belum terverifikasi; gunakan screenshot asli yang boleh dibagikan nanti. Katalog metadata saja; tidak ada URL file software. JUKI Smart App adalah aplikasi gratis produsen; dukungan teknis merupakan layanan terpisah. Jangan menawarkan distribusi tanpa hak atau menyiratkan afiliasi resmi.

## Versioning
SemVer. Update package.json, label versi, CHANGELOG dan tests pada perubahan. Tag setelah QA: `git tag -a v0.3.0 -m "Indexed manual search"` lalu `git push origin v0.3.0`. Rollback via git revert; snapshot library berada di luar Git.

## Berikutnya
- Impor koleksi manual aktual dan QA di VS Code, mobile dan desktop.
- v0.2.x: review metadata dan gambar, sinkronisasi folder publik Nextcloud.
- v0.3.0: error code terverifikasi; v0.4.0 parameter; v0.7.0 TosBot.
