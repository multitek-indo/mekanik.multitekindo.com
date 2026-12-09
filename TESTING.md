# QA v0.2.0

Jalankan npm test (unit tests kalkulator, pencarian, URL, HTTP, import PDF). Belum ada hasil eksekusi CI untuk commit ini.

Manual QA:
1. npm start / Live Server, lihat logo, menu dan mobile 390px.
2. Tanpa library, katalog menampilkan status kosong/tidak tersedia dan request manual, bukan link produsen.
3. Salin PDF yang berizin ke staging manual-public-approved/Merek/Model; npm run library:publish -- --approved <folder>.
4. Refresh, cari merek/model/judul, Baca PDF, Unduh, cek fallback tab baru.
5. Pastikan software hanya metadata, tombol request membuka WhatsApp tanpa mengirim otomatis, tidak ada link ke APK/ZIP/private storage.
6. Cek visual JUKI, fallback saat gambar tidak dapat diakses, dan jangan gunakan screenshot yang tidak terverifikasi.
7. Cek kalkulator, form konsultasi, navigasi keyboard dan layout tanpa overflow.
