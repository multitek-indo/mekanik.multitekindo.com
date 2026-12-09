# Multitek Mechanic Hub — v0.1.0

Portal referensi teknis gratis untuk mekanik garment. Fondasi MVP, bukan production release. HTML, CSS, JavaScript dan Node.js 22+, tanpa dependency npm. Pola lokal dan palet merah/gelap mengikuti identitas website Multitek. Logo sementara berupa wordmark teks.

## Preview lokal (VS Code)

```bash
git clone https://github.com/multitek-indo/mekanik.multitekindo.com.git
cd mekanik.multitekindo.com
npm start
```

Buka http://localhost:8080. Tidak perlu npm install. Jika port bentrok, PowerShell: `$env:PORT=8081; npm start`. Bisa juga buka index.html dengan Live Server.

```bash
npm test
```

## Katalog dan keamanan

- data/catalog.js adalah allowlist publik yang dipelihara manual. Data awal berupa tautan produsen, bukan file manual. Akses tautan eksternal perlu diverifikasi sebelum peluncuran.
- Tambahkan entri id, brand, model, kind (manual/error/parameter), title, description, url, source, status, dan code jika relevan. Pastikan sumber resmi, model/control box/revisi yang benar, halaman referensi dan hak redistribusi. Jangan mengarang kode error.
- Pisahkan Nextcloud Public Library dari folder engineering dan software komersial. Jangan commit credential, software, data customer, token, atau link privat ke repo publik. Integrasi WebDAV memakai proses export allowlist di luar browser.
- Pengajuan servis menyiapkan link WhatsApp menggunakan kontak perusahaan dari website referensi. Tidak ada submit ke backend, database customer, analytics atau TosBot pada versi ini.
- Server Node hanya untuk preview loopback; jangan expose sebagai server produksi.

## Versioning

SemVer, main stabil, feature branch untuk pengembangan, review sebelum merge. Perbarui package.json, label versi di index.html dan CHANGELOG.md pada setiap release. Buat tag Git setelah review: `git tag -a v0.1.0 -m "Mechanic Hub local preview"`, lalu `git push origin v0.1.0`. Jangan force-push. Gunakan git revert untuk rollback.

## Roadmap

- v0.1.x: QA browser/mobile, periksa link dan brand, isi katalog awal.
- v0.2.0: Manual Book Library berdasarkan file publik berizin; halaman model dan PDF.
- v0.3.0: Error Code Finder berdasarkan manual terverifikasi.
- v0.4.0: Parameter mesin dan referensi setting.
- v0.5.0: pipeline export Nextcloud ke hosting publik independen.
- v0.6.0: engineering tools tambahan.
- v0.7.0: integrasi TosBot via API berotorisasi dan antrean lead.
- v0.8.0: katalog layanan software berlisensi.
- v0.9.0: partner mekanik dan analytics minimal.
- v1.0.0: rilis produksi setelah pengujian, keamanan dan hak publikasi disetujui.
