# Reader PDF multibahasa · kandidat untuk v6.8.1

Basis kode publik [e3cf287](https://github.com/multitek-indo/mekanik.multitekindo.com/commit/e3cf2873e63331262ca8688becf2070ce816aa5e). Nomor versi aplikasi tetap 6.8.1 sampai penerimaan rilis. Perubahan ini khusus reader. Tidak mengubah unduhan massal, indeks FTS, asisten, admin, atau file master.

## Cara menggunakan

Pilih bahasa di dashboard kemudian buka PDF. Jika operator mengaktifkan fitur, halaman yang sudah tampil diterjemahkan setelah jeda 450 ms. Mode awal Berdampingan menampilkan halaman asli dengan teks hasil terjemahan di kanan atau di bawah pada layar kecil. Klik baris untuk menandai sumbernya. Mode Terjemahan menampilkan teks dengan navigasi halaman. Jika teks tidak bisa diverifikasi, halaman asli tetap terlihat. Mode Asli membatalkan permintaan. Target dalam reader dapat diganti untuk sesi baca itu saja.

Glosarium menangani label yang cocok persis. Kalimat lain diproses oleh Ollama lokal dengan model qwen3:4b. Teks hasil terjemahan dapat disalin oleh pembaca yang mendapat izin. PDF asli dan watermark PNG dipertahankan. Hasil terjemahan berupa susunan baris teks. Grafik, posisi kolom tabel dan diagram tidak digambar ulang. Posisi penanda perkiraan. Pengguna harus mencocokkan nilai, satuan, negasi dan instruksi kerja dengan dokumen asli. Sistem dapat menolak hasil yang kode atau angkanya berubah, tetapi kesalahan pengenalan awal, unit yang tidak dikenali, atau arti yang keliru masih mungkin terjadi.

## Konfigurasi

Fitur mati secara default. Setel MTK_PDF_TRANSLATE=1 di layanan hub hanya jika layanan model lokal siap. File aplikasi tidak memuat kunci akses. Backend hanya memanggil http://127.0.0.1:11434/api/generate dengan model tetap, tanpa redirect. Gunakan instance Ollama tepercaya khusus lokal dengan OLLAMA_NO_CLOUD=1, antarmuka loopback dan tanpa log isi prompt. Pastikan tidak ada proxy yang memindahkan trafik localhost. Hindari penggunaan endpoint UI MTK_I18N_TRANSLATE_URL untuk dokumen. Setelah mengganti model atau paket OCR, restart hub untuk mengosongkan cache.

Hanya ada satu pekerjaan ekstraksi/terjemahan aktif per proses hub. Enam peminta dapat menunggu selama 12 detik. Batas 90 detik per pekerjaan, 180 baris, 7.200 karakter per halaman, 1.200 karakter tersamarkan per kelompok dan 32 baris per panggilan. Input di luar batas atau hasil yang tidak lolos validasi kembali ke tampilan asli. Pengaturan ini merupakan batas awal. Ukur latensi, memori, CPU dan antrean pada host sebelum membuka trafik penuh.

Akses memerlukan sesi reader, izin dokumen aktif, ACL dan tag sumber yang cocok dengan PNG. Izin dokumen dan revisi indeks diperiksa kembali ketika memproses teks. Endpoint GET /api/document/{id}/page/{page}/translation?target=id&mode=auto juga menerima mode=ocr. Target id, en, zh-Hans, ja, th, fil dan vi. Tidak ada parameter untuk teks bebas, model, URL, file atau path. Tidak ada penyimpanan teks di localStorage. Cache proses untuk pengunjung anonim pada dokumen publik dibatasi 128 entri, estimasi 8 MiB, masa guna 15 menit. Cache bergantung pada revisi, SHA, halaman, mode, bahasa dan versi pemrosesan. Anggota dan dokumen terbatas melewati cache. Batas tambahan per sesi 20 permintaan per menit dan 500 per hari. Per jaringan 180 per menit dan 3.000 per hari.

OCR memakai Poppler, Pillow dan Tesseract. Halaman tanpa cukup teks atau dengan karakter rusak dicoba ulang. Teks digital yang sebagian tersedia dapat membuat OCR tidak otomatis berjalan. Gunakan tombol baca ulang dengan OCR pada halaman campuran. Pilihan paket bergantung pada hasil deteksi tulisan, petunjuk teks dan konfigurasi indeks. Maksimal dua paket. Han tanpa petunjuk memakai chi_sim. Untuk halaman pendek, bahasa serupa dan hasil scan miring, deteksi dapat salah.

## QA dan deploy

Gunakan Node 22 yang mendukung node:sqlite atau lebih baru, Python 3, Pillow, Poppler, Tesseract dan Git. Perintah berikut dijalankan di checkout pengujian terisolasi, tanpa variabel DB produksi.

~~~bash
npm run i18n:check
npm test
npm run test:index
# Opsional di mesin QA dengan PyMuPDF, Tesseract eng + chi_sim, Noto CJK
python3 tests/smoke_pdf_reader.py --chinese-scan
# Jika Chromium dan Python Playwright tersedia
python3 tests/smoke_pdf_reader.py --chinese-scan --browser
# Menguji model nyata melalui data sintetis
node scripts/check_pdf_model.js
~~~

Periksa pada staging dengan PDF digital, scan Mandarin, halaman campuran, daftar parameter dan diagram. Uji akses publik dan anggota termasuk penolakan setelah logout. Ganti bahasa, lompat halaman cepat, gunakan pencarian serta zoom, matikan model di staging untuk menguji fallback. Cocokkan dengan sumber untuk seluruh bahasa yang akan dipakai. Jalankan uji lintas browser, catat P95 waktu respons dan penggunaan sumber daya. Pemeriksaan otomatis model hanya mencakup dua kalimat Mandarin ke Indonesia. Simpan digest yang tercetak bersama bukti QA.

Deploy dari main setelah review dan merge. Pakai salinan tepercaya dari paket rilis di bawah /root, berisi deploy-pdf.sh, rollback-pdf.sh, pdf_release.py dan reader-release.json. Manifest eksternal berisi base serta sha256 setiap file yang berubah terhadap base. Gunakan manifest dari hasil QA. Membuat ulang manifest dari main saat deploy akan menghilangkan pemeriksaan terhadap file yang diuji. Manager khusus reader memakai lock deployment yang sama dengan manager bulk dan hanya me-restart hub. Restart mengakhiri sesi baca dan login anggota. Data, scheduler dan layanan admin tetap berjalan. Jangan menjalankan kedua manager bersamaan.

Perintah tanpa --apply menjalankan pemeriksaan dan QA, termasuk inferensi sintetis. Tidak mengaktifkan perubahan di layanan. Aktivasi memerlukan --target berupa SHA lengkap yang sama dengan hasil PLAN PASS. Backup privat menyimpan arsip kode lama dan manifest. Setelah aktivasi, verifikasi lagi menggunakan manual nyata. Catat nilai ROLLBACK DIRECTORY. Pemulihan menggunakan git reset --keep hanya pada main yang bersih, SHA yang sesuai, dan drop-in yang belum diubah. Tidak ada force push, penghapusan database, pemulihan antrean lama atau penghapusan model. Jika terjadi pemadaman atau SIGKILL, gunakan rollback manual. Jika ada HOLD, periksa jurnal dan kondisi checkout, jangan jalankan reset paksa.

Referensi untuk operator tersedia di [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs), [mode lokal](https://docs.ollama.com/faq), [qwen3:4b](https://ollama.com/library/qwen3:4b) dan [Tesseract](https://github.com/tesseract-ocr/tessdata_fast).

## Single-server pilot: resource envelope and emergency rollback

Use a dedicated native systemd Ollama service, not a shared instance. Before changing anything, inspect `systemctl cat ollama.service`, `nproc`, `free -h`, `lsblk -o NAME,TYPE,SIZE,MOUNTPOINTS`, `stat -fc %T /sys/fs/cgroup` and existing consumers. Require cgroup v2 and CPU, memory and I/O controllers. Record baseline hub/admin latency and memory for five minutes. Do not activate on a host with less than 5 GiB MemAvailable at baseline without revising the budget.

Create a new, previously absent drop-in /etc/systemd/system/ollama.service.d/90-multitek-pilot.conf (never overwrite existing configuration):

~~~ini
[Service]
Environment=OLLAMA_HOST=127.0.0.1:11434
Environment=OLLAMA_NO_CLOUD=1
Environment=OLLAMA_NUM_PARALLEL=1
Environment=OLLAMA_MAX_LOADED_MODELS=1
Environment=OLLAMA_MAX_QUEUE=1
Environment=OLLAMA_KEEP_ALIVE=30s
CPUAccounting=yes
MemoryAccounting=yes
IOAccounting=yes
CPUQuota=150%
CPUWeight=20
MemoryHigh=4G
MemoryMax=5G
MemorySwapMax=0
IOWeight=20
Nice=10
Restart=no
~~~

CPUQuota=150% means 1.5 logical CPUs, not 150% of the host. MemoryHigh is a reclaim/throttling threshold; MemoryMax is a hard cgroup limit that can cause OOM. The existing 8192-token context may not fit; failure is a pilot result, not a reason to remove limits. IOWeight is relative, not a hard cap. After identifying the actual backing block device for the model store and checking controller support, add IOReadBandwidthMax=/dev/DEVICE 40M and IOWriteBandwidthMax=/dev/DEVICE 10M, replacing DEVICE with the verified device. Do not guess from mount names. Verify effective io.max before enabling traffic. These caps are provisional and apply to Ollama, not OCR or hub.

Run systemctl daemon-reload, systemctl restart ollama.service and verify systemctl show ollama.service -p ControlGroup -p CPUQuotaPerSecUSec -p MemoryHigh -p MemoryMax -p MemorySwapMax -p IOWeight. Check ss -ltnp for loopback only, Ollama version and local-only behavior. Inspect the cgroup cpu.max, memory.max, memory.swap.max and io.max. Stop if limits are not effective. Run the synthetic model canary before enabling the reader.

### Measurement and stop criteria

Collect baseline, one cold request, ten sequential warm requests, and a small controlled burst of two clients in staging. Do not load-test public production traffic. Sample every second: host MemAvailable, /proc/pressure/{cpu,memory,io}, cgroup memory.current, memory.peak (if supported), memory.events, cpu.stat, io.stat, hub/admin HTTP latency and status. CPU usage and I/O throughput are counter deltas divided by sample interval. Record request durations, fallback count, queue rejection and Ollama journal errors. Existing reader has one active job per hub process, six pending, 12 s queue wait and 90 s page deadline; cache is volatile and public-only. Do not persist restricted translations.

Abort pilot on any OOM increment, MemAvailable below 1 GiB, hub/admin health failure, sustained latency above twice baseline, or unexpected swap activity. These are operator stop criteria, not an automated watchdog. Report measured peak under the cap, throttling and rejected work; this is not an uncapped capacity estimate.

### Rollback levels

1. Emergency AI stop: systemctl stop ollama.service (only dedicated pilot instance). Existing reader falls back to original PDF on translation failure. Verify hub/admin health.
2. Feature off: create a separate previously absent /etc/systemd/system/multitek-mechanic-hub.service.d/99-pdf-emergency-off.conf containing [Service] and Environment=MTK_PDF_TRANSLATE=0 on separate lines. Reload systemd and restart only hub; sessions will be interrupted. Verify effective environment and original PDF. Preserve 85-pdf-translation.conf for release rollback integrity. Remove only the emergency override when explicitly re-enabling after QA.
3. Full release rollback: use the original trusted rollback-pdf.sh and recorded backup directory, plan first then --apply. Do not force reset or modify the managed 85 drop-in. Leave emergency override in place until verified safe.
4. Ollama configuration rollback: with pilot stopped, remove only the newly created 90-multitek-pilot.conf, reload systemd, and restore the prior service running state only if safe. Do not delete model files or revert unrelated overrides.

The uploaded earlier release manifest is no longer valid for a changed PR tree. Regenerate the external release manifest from the reviewed, tested tree against the original base and rerun release QA before deployment. No production deployment is authorized by this document.
