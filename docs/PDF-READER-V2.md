# PR #33 · Uji reader multibahasa pada satu VPS

Basis main [e3cf287](https://github.com/multitek-indo/mekanik.multitekindo.com/commit/e3cf2873e63331262ca8688becf2070ce816aa5e). Fitur mati secara default. Tidak ada migrasi database, perubahan unduhan massal atau penggantian PDF master. Jalankan uji saat sepi dan sediakan sesi SSH kedua.

## Pengalaman pembaca

Bahasa dashboard dipakai untuk halaman PDF yang sedang dilihat. Pilihan di reader mengubah preferensi dashboard yang sama. Setelah muat ulang, aplikasi meminta izin lagi dan membuka dokumen di halaman terakhir. Posisi disimpan sementara di history.state selama 60 detik. Teks PDF tidak disimpan dalam localStorage.

Halaman asli ber-watermark tampil sambil menunggu. Setelah 450 ms pada halaman yang sudah dirender, reader meminta terjemahan otomatis. Mode Terjemahan menampilkan teks per baris. Klik baris untuk beralih ke tampilan Berdampingan dan melihat penanda perkiraan. Pilih Asli untuk membaca gambar asli. Berpindah halaman membatalkan permintaan browser yang lama. Pekerjaan server yang sudah diterima bisa selesai dan melayani pembaca lain. Bila server sibuk, dokumen berubah, OCR gagal, atau terjemahan tidak valid, gambar tetap tersedia. Coba lagi setelah 30 detik ketika ada beban tinggi.

Target mencakup Indonesia, Inggris, Mandarin sederhana, Jepang, Thailand, Filipino dan Vietnam. Poppler membaca teks digital. Bila teks terlalu sedikit atau rusak, Tesseract mencoba mengenali gambar. Gunakan Baca ulang dengan OCR untuk halaman campuran. Deteksi bahasa, urutan tabel, posisi penanda dan angka dari scan bisa keliru. Glosarium mencocokkan label utuh. Kalimat lain masuk ke model. Pemeriksaan kode dan satuan menolak sebagian kesalahan. Selalu cocokkan data teknis, negasi, diagram dan peringatan dengan sumber asli. Sistem belum menggambar ulang diagram atau mengekspor PDF baru. Teks terjemahan dapat disalin oleh pembaca berizin. Tinjau hak distribusi sebelum mengaktifkan dokumen terbatas.

## Perlindungan server

Hanya satu proses hub dalam profil ini. Ada satu pekerjaan aktif dan maksimal dua menunggu selama 45 detik. Waktu pemrosesan maksimal 150 detik, batas 180 baris dan 7.200 karakter per halaman. Setiap panggilan maksimal 16 baris atau 720 karakter tersamarkan. Halaman padat dapat melampaui waktu atau ukuran. Worker OCR menggunakan prioritas rendah, satu thread OpenMP dan batas ruang alamat 512 MiB per proses. OCR berjalan di bawah hub dan tidak termasuk kuota cgroup Ollama.

GET /api/document/{id}/page/{page}/translation menerima target dan mode auto atau ocr. Tag sumber harus sesuai PNG. Sesi, grant, ACL dan revisi diverifikasi. Header X-MTK-Action memilih cache, generate atau poll. Permintaan pasif tidak memulai inferensi. Jika belum selesai setelah tiga detik, server memberi HTTP 202. Browser memeriksa hasil tiap sepuluh detik maksimal 20 kali. HTTP 503 berarti belum bisa diproses. Kuota 20 permintaan per menit dan 500 per hari per sesi, 180 per menit dan 3.000 per hari per jaringan, termasuk polling. Permintaan untuk halaman, bahasa dan mode publik yang sama berbagi satu pekerjaan. Pekerjaan hilang saat hub restart.

Cache publik anonim memakai RAM sampai 128 entri dengan estimasi 8 MiB selama 15 menit, ditambah 2.048 slot privat di /var/cache/multitek-pdf-reader, maksimum 64 KiB per slot dan kedaluwarsa logis tujuh hari. Data lama dapat tetap di disk sampai ditimpa. Tidak menyimpan hasil anggota atau dokumen terkunci ke disk. Hasil privat yang menunggu diambil hanya di RAM hingga 30 detik, terikat sesi. Kunci mencakup versi pipeline, model dan digest, ID, SHA PDF, halaman, bahasa dan mode. Naikkan versi pipeline bila mengubah ekstraktor, glosarium, prompt atau paket OCR. Perubahan indeks lain tidak menghanguskan semua hasil. Setiap pembacaan memeriksa sumber dan hak akses lagi.

## Profil sementara Ollama

Gunakan deploy/pdf_pilot.py. Layanan multitek-pdf-ollama.service berjalan pada 127.0.0.1:11435. Skrip tidak menyunting atau me-restart ollama.service di 11434. Skrip lama deploy/ollama-pilot.sh dipertahankan untuk pengguna konfigurasi sebelumnya. Hindari menjalankan dua pilot bersamaan. Model disimpan terpisah di /home/office.multititekindo.com/multitek-pdf-ollama. Jangan membuka port ke luar atau memasang reverse proxy. Layanan hanya untuk host tepercaya. Tidak ada otentikasi antarproses lokal di port ini.

| Parameter | Nilai awal |
|---|---|
| CPU | 200% setara dua CPU logis bila tersedia minimal delapan, 150% untuk empat sampai tujuh |
| RAM Ollama | MemoryHigh 3.328 MiB, MemoryMax 3.840 MiB, swap 0 |
| I/O per perangkat fisik terdeteksi | Baca 48 MiB/detik dan 800 IOPS, tulis 8 MiB/detik dan 200 IOPS |
| Ollama | qwen3:4b lokal, satu model, satu paralel, satu antrean internal, dua thread, konteks 4.096, idle 60 detik |
| Mulai | Minimal 5.500 MiB MemAvailable, empat CPU, cgroup v2 cpu io memory, PSI, root bebas 3 GiB, volume data bebas 8 GiB saat pull atau 4 GiB saat uji |

Skrip menelusuri findmnt dan lsblk sampai disk induk lalu memeriksa cpu.max, memory.high, memory.max, memory.swap.max dan io.max. Pembatas per perangkat tidak membatasi semua I/O host. Page cache dan perangkat bertingkat dapat mengubah angka io.stat. Jika kuota memori tidak cukup, Ollama dapat dihentikan kernel. Jangan menaikkan batas tanpa meninjau pengukuran.

Pengawas memeriksa setiap sekitar dua detik. Pekerjaan baru ditahan ketika RAM tersedia di bawah 2.048 MiB, load satu menit mencapai 70% jumlah CPU, CPU sibuk 85%, iowait 10%, swap keluar bertambah, atau tekanan PSI avg10 melewati batas CPU some 30%, memory full 1% atau io full 5%. Pemeriksaan HTTP lokal juga menahan pekerjaan ketika gagal atau lebih lambat dari nilai terbesar antara 250 ms dan lima kali sampel awal terlama. Tiga sampel berturut-turut memicu penghentian layanan uji. OOM atau RAM tersedia di bawah 1.536 MiB memicu penghentian pada sampel tersebut. Izin dari pengawas kedaluwarsa dalam sembilan detik jika pengawas hilang. RuntimeMaxSec membatasi umur unit bila pengawas mati paksa. Kuota tetap berlaku sampai unit berhenti. Model dan cache tidak dihapus otomatis.

## Uji tanpa mengubah portal

Siapkan binary Ollama resmi milik root, akun sistem ollama dengan akses melintasi mount, util-linux, iproute2 dan systemd. Jangan melonggarkan izin folder dokumen untuk model. Gunakan paket operator terverifikasi di bawah /root. Jalankan satu per satu dan lanjut hanya bila perintah sebelumnya berhasil. Pull mengunduh model dari registry ke penyimpanan khusus. Ulangi hanya saat perlu memasang atau memperbarui model.

~~~bash
set -o pipefail
python3 -I pdf_pilot.py check
python3 -I pdf_pilot.py pull
python3 -I pdf_pilot.py probe | tee probe.jsonl
~~~

Probe mengukur portal lokal, satu permintaan sintetis Mandarin saat model baru dimuat dan satu saat sudah aktif, kemudian menghentikan unit. Cache filesystem mungkin masih hangat. Periksa hasil cold, warm, summary, min_available_MiB, peak_sample_MiB, ai_cpu_pct, read_MiBs, write_MiBs dan p95_ms. Sampel p95 hanya mengukur GET / lokal tanpa Cloudflare. Lakukan pengukuran tambahan pada jam sibuk sebelum memutuskan kapasitas. Jangan membebani portal publik dengan uji serentak.

## QA dan aktivasi terbatas

Jalankan di salinan QA terisolasi tanpa variabel data produksi. Uji burst memakai 20 sesi HTTP lokal, server simulasi lima detik di port 11435 dan PDF sintetis. Pastikan port kosong. Jangan menjalankan burst di VPS produksi. Uji browser memerlukan Playwright dan Chromium. Uji scan memerlukan PyMuPDF, Pillow, Noto CJK dan Tesseract termasuk eng, osd, chi_sim.

~~~bash
npm run i18n:check
npm test
npm run test:index
python3 tests/smoke_pdf_reader.py --chinese-scan --burst
python3 tests/smoke_pdf_reader.py --chinese-scan --browser
~~~

Di VPS, setelah probe diterima, jalankan perintah berikut dari paket operator dan tunggu READY. Biarkan terminal terbuka. Waktu bisa diatur antara 5 dan 120 menit.

~~~bash
python3 -I pdf_pilot.py serve --minutes 30 | tee pilot.jsonl
~~~

Di terminal kedua gunakan bash deploy-pdf.sh --trial untuk memeriksa head PR #33 yang dipatok manifest. Verifikasi PLAN PASS. Jalankan dengan tambahan --target SHA_LENGKAP --apply hanya untuk aktivasi nyata. Ini mengganti checkout aktif menjadi detached HEAD dan me-restart hub, sehingga sesi pembaca terputus. Branch main tidak berpindah. Setelah merge, deployment dari main menggunakan prosedur yang sama tanpa --trial, hanya dari basis bersih setelah rollback uji. Manifest eksternal harus cocok dengan seluruh diff yang diverifikasi. Skrip menyimpan arsip kode, menjalankan QA sebagai mekanik, memeriksa model dan health hub/admin. Jangan menjalankan deployment lain selama uji.

Uji manual di desktop dan ponsel, halaman Mandarin digital, scan, perubahan bahasa pada halaman kedua, ganti dokumen, akun anggota, logout dan fallback. Pantau journalctl -fu multitek-mechanic-hub.service. Bandingkan status 200, 202 dan 503 serta waktu pekerjaan. Verifikasi akurasi tiap bahasa dan kebijakan dokumen.

## Penghentian dan rollback

Ctrl+C di terminal pengawas atau systemctl stop multitek-pdf-ollama.service menghentikan AI. Interaksi dashboard dan cache tetap aktif selama patch terpasang. Berakhirnya waktu uji tidak mengembalikan checkout. Untuk memulihkan portal, gunakan folder ROLLBACK DIRECTORY yang dicetak saat aktivasi.

~~~bash
read -r -p 'Folder backup lengkap ' BACKUP
bash rollback-pdf.sh --backup "$BACKUP"
bash rollback-pdf.sh --backup "$BACKUP" --apply
~~~

Pemulihan memerlukan SHA, backup dan drop-in yang cocok. Jalur trial kembali ke branch main yang belum berubah. Jalur setelah merge memakai git reset --keep pada checkout bersih. Restart hub memutus sesi. Periksa kembali kesehatan dan PDF asli. Tidak ada pemulihan database, PDF master, antrean atau penghapusan instalasi dan model. Jika pemeriksaan gagal, hentikan proses dan tinjau penyebab tanpa reset paksa.

Referensi teknis tersedia di [systemd resource control](https://man7.org/linux/man-pages/man5/systemd.resource-control.5.html), [PSI Linux](https://docs.kernel.org/accounting/psi.html), [Ollama Linux](https://docs.ollama.com/linux), [konfigurasi Ollama](https://docs.ollama.com/faq), [model](https://ollama.com/library/qwen3:4b) dan [Tesseract](https://github.com/tesseract-ocr/tessdata_fast).
