# MULTITEK MECHANIC HUB

## Runbook instalasi, migrasi VPS & troubleshooting

**Versi aplikasi:** 0.7.4 | **Baseline commit:** `f47db6c227288590ab570570a2a34e0973b00347` | **Dokumen:** REV 01 — 10 Desember 2026

**Dokumentasi teknis administrator — edisi repository publik.** Contoh jalur mengikuti konfigurasi yang sudah ada pada source code. Jangan menyimpan token, password, alamat IP VPS, private key, salinan database, atau backup privat di GitHub. PDF edisi internal disimpan terpisah.

### Status dasar dan ruang lingkup
Log deployment yang diberikan pemilik membuktikan 35 tes Node.js dan 42 tes Python lulus (77/77), kedua service aktif. Perbaikan keyword berhasil menurut konfirmasi pengguna. Ini bukan hasil audit keamanan menyeluruh atau uji migrasi di VPS baru. Load test terdahulu menggunakan 100 sesi lokal dan tujuh PDF; pengujian internet serta koleksi penuh masih perlu diulang. Status terakhir full OCR harus diperiksa langsung, bukan diasumsikan selesai.

Tujuan layanan: menyediakan referensi gratis untuk teknisi garment, melindungi dokumen sensitif, dan mengarahkan pengunjung ke WhatsApp, website resmi, serta YouTube Multitek. Admin hanya bertugas mengelola akses, koleksi dan operasional; tidak ada kewajiban login untuk manual umum.

### Cara menggunakan dokumen
- Instalasi baru: Bab 2–5, lalu Bab 6–8 dan Bab 12.
- Migrasi dengan koleksi lama: Bab 2–3 untuk persiapan, Bab 9–11, lalu Bab 12.
- Gangguan produksi: Bab 13–15; kumpulkan bukti sebelum mengubah konfigurasi.
- Alat tambahan: [`scripts/mtk_rebind_index.py`](../scripts/mtk_rebind_index.py), untuk migrasi offline setelah validasi SHA-256; alat pendamping yang ditambahkan setelah baseline v0.7.4.

### Daftar isi
01. Arsitektur dan inventaris konfigurasi
02. Persiapan VPS dan dependency
03. Mount, akun sistem, permission, repository
04. Environment dan systemd
05. Cloudflare Tunnel dan administrator
06. Indexing awal dan resume
07. Publikasi dan incremental indexing
08. Proteksi, akun, viewer, analytics
09. Backup dan persiapan migrasi
10. Migrasi data, pemulihan identitas PDF
11. Cutover, rollback dan pemulihan bencana
12. Acceptance test dan update release
13. Troubleshooting service, storage dan tunnel
14. Troubleshooting indexing, dokumen dan akses
15. Troubleshooting performa, SEO dan jadwal operasional
16. Referensi, batasan dan checklist serah terima

---
# 01 | Arsitektur & inventaris konfigurasi

```text
Teknisi (HTTPS, tanpa login untuk manual umum)
     |  Cloudflare DNS / Tunnel
     v
cloudflared --> Node.js 127.0.0.1:8080
     |           |-- katalog / pencarian FTS5 / SEO
     |           |-- guard sesi / rate limiter / akun teknisi
     |           |-- Poppler + Pillow -> PNG ber-watermark
     |           |-- Python -> SQLite indeks read-only
     |           |-- gateway admin (Access JWT + Basic auth)
     |                            v
     |                 Python admin 127.0.0.1:8081
     |                            |-- kebijakan / akun / publikasi
     v                            v
Storage mount: PDF asli + data privat (OCR, backup, log)
     ^  scan timer, incremental worker, backup timer
```

### Lokasi dan komponen tetap
| Komponen | Nilai / lokasi |
|---|---|
| Repo | github.com/multitek-indo/mekanik.multitekindo.com |
| Working directory | /home/mekanik/mekanik.multitekindo.com |
| Akun service | mekanik:mekanik (bukan root) |
| Storage mount | /home/office.multititekindo.com |
| Root PDF | /home/office.multititekindo.com/port3/MANUAL BOOK |
| Data privat | /home/office.multititekindo.com/mechanic-hub-data |
| Publik | https://mekanik.multitekindo.com |
| Admin | https://mekanik.multitekindo.com/admin/ |
| Port internal | 8080 Node; 8081 Python admin, keduanya loopback |
| Website / YouTube | https://multitekindo.com / youtube.com/@MultitekIndonesia |

Ejaan `office.multititekindo.com` sengaja mengikuti deployment. Admin dan unit repository memiliki mount path tetap; jangan sekadar mengubah environment ke path baru. Untuk VPS baru paling aman gunakan mount path, struktur direktori relatif PDF, dan hostname publik yang sama. Port 8081 tidak boleh dipetakan langsung ke tunnel.

### Variabel praktis untuk perintah root
```bash
APP=/home/mekanik/mekanik.multitekindo.com
MOUNT=/home/office.multititekindo.com
MANUAL="$MOUNT/port3/MANUAL BOOK"
DATA="$MOUNT/mechanic-hub-data"
DB="$DATA/database/manuals.sqlite"
BASE=https://mekanik.multitekindo.com
```
Gunakan ulang blok di atas saat membuka shell baru. Contoh shell menggunakan Bash. Semua tindakan root ditandai; perintah indexing/test dijalankan sebagai mekanik.

---
# 02 | Persiapan VPS & dependency

### 2.1 Kapasitas dan pemeriksaan awal
Rekomendasi awal, bukan batas resmi: 4–10 vCPU, RAM 8 GB atau lebih, SSD untuk SQLite dan cache, storage sesuai ukuran koleksi + backup + ruang kerja. Kapasitas sebenarnya ditentukan oleh PDF, OCR, I/O, dan jumlah pembaca. Tidak membutuhkan GPU atau API LLM. Pilih Ubuntu/Debian yang mendapat pembaruan keamanan dan mendukung Node >=22 serta Python >=3.10 dengan SQLite FTS5.

```bash
# root: inventaris perangkat sebelum mengubah apa pun
cat /etc/os-release
uname -a
lscpu | head -25
free -h
lsblk -f
findmnt
df -hT
timedatectl
```

### 2.2 Instal paket
```bash
apt-get update
apt-get install -y git curl ca-certificates openssl acl rsync \
  tmux sqlite3 python3 python3-pil fonts-dejavu-core \
  poppler-utils tesseract-ocr tesseract-ocr-eng \
  tesseract-ocr-ind tesseract-ocr-chi-sim \
  tesseract-ocr-chi-tra tesseract-ocr-jpn
# Node harus >=22; cek kandidat distro sebelum memasang
apt-cache policy nodejs npm
# jika kandidat memenuhi syarat:
apt-get install -y nodejs npm
```
Jika Node dari distro terlalu tua, gunakan paket/binary Node.js resmi yang didukung dan verifikasi checksum rilis, atau metode instalasi yang disetujui tim. Pastikan binary yang dipakai systemd sama dengan yang dites; jangan mengandalkan NVM dari shell interaktif. Jangan memaksakan downgrade Python sistem atau memasang pip ke Python OS. Cloudflared dipasang terpisah dari instruksi resmi/dashboard Cloudflare (Bab 5).

```bash
node --version; npm --version; command -v node
/usr/bin/python3 --version
node -e 'const {DatabaseSync}=require("node:sqlite"); 
const d=new DatabaseSync(":memory:");d.close();console.log("SQLite OK")'
/usr/bin/python3 -c 'import sqlite3; from PIL import Image; c=sqlite3.connect(":memory:"); c.execute("CREATE VIRTUAL TABLE t USING fts5(body)"); c.close(); print("FTS5 & Pillow OK")'
pdfinfo -v; pdftoppm -v; pdftotext -v
tesseract --list-langs
ls -l /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
```
Harus tersedia `eng`, `ind`, `chi_sim`, `chi_tra`, `jpn`. Bila `node:sqlite` tidak tersedia, jangan melanjutkan start v0.7.4. Tidak ada npm dependency pihak ketiga pada package.json baseline; `npm test` dan `npm run test:index` cukup untuk tes repo.

---
# 03 | Storage, akun dan repository

### 3.1 Mount penyimpanan terlebih dahulu
Gunakan filesystem yang mendukung SQLite locking dan atomic rename; storage lokal ext4/XFS disarankan. Jangan menaruh DB pada share yang tidak menjamin locking. Siapkan disk melalui hypervisor/provider, tentukan UUID dengan `lsblk -f`, mount ke path tetap dan konfigurasi persistensi `/etc/fstab` sesuai perangkat. Jangan menjalankan mkfs pada disk berisi data. Untuk mount network, pastikan tersedia saat boot dan perilaku kegagalan sesuai kebutuhan.

```bash
mkdir -p "$MOUNT"
# Isi /etc/fstab berdasarkan UUID/filesystem yang BENAR.
# Contoh format saja, bukan nilai nyata:
# UUID=<UUID_DISK> /home/office.multititekindo.com ext4 defaults 0 2
mount -a
mountpoint -q "$MOUNT" || { echo 'STOP: mount belum aktif'; exit 1; }
findmnt -T "$MOUNT"
```
Jangan membuat direktori data saat mount belum aktif: data dapat masuk root disk yang kemudian tertutup mount. Jangan menulis langsung ke storage yang dikelola Nextcloud tanpa prosedur admin storage yang sah.

### 3.2 Akun dan direktori
```bash
id mekanik || useradd --create-home --shell /bin/bash mekanik
install -d -o mekanik -g mekanik -m 0700 "$DATA"
for d in database inventory cache logs backup; do
  install -d -o mekanik -g mekanik -m 0700 "$DATA/$d"
done
# Instal baru saja: jika root PDF belum ada, buat sesuai tata kelola storage.
test -d "$MANUAL" || mkdir -p "$MANUAL"
namei -l "$MANUAL"
getfacl -p "$MOUNT" "$MOUNT/port3" "$MANUAL"
# Beri traversal/read hanya pada jalur manual; tinjau ACL dahulu.
setfacl -m u:mekanik:--x "$MOUNT" "$MOUNT/port3"
setfacl -R -m u:mekanik:r-X "$MANUAL"
find "$MANUAL" -type d -exec setfacl -m d:u:mekanik:r-x {} +
runuser -u mekanik -- test -r "$MANUAL"
runuser -u mekanik -- test -w "$DATA/database"
```
ACL contoh untuk storage yang mengizinkan POSIX ACL; pada storage terkelola minta admin menerapkannya. Audit ACL mask dan izin file baru. Jangan gunakan chmod 777, `chown -R` pada seluruh mount, atau memberi akses folder SOFTWARE. Manual harus tidak writable oleh service (cek file contoh dan direktori). Simpan file PDF menurut merek/model; jangan ubah path yang sudah di-index tanpa revalidasi.

### 3.3 Clone versi yang diketahui
```bash
runuser -u mekanik -- git clone \
  https://github.com/multitek-indo/mekanik.multitekindo.com.git "$APP"
runuser -u mekanik -- git -C "$APP" checkout --detach \
  f47db6c227288590ab570570a2a34e0973b00347
# gunakan branch deployment lokal agar update FF-only bisa dilakukan
runuser -u mekanik -- git -C "$APP" switch -c deployment-v074
```
Gunakan clone hanya pada direktori yang belum ada. Jika repo membutuhkan autentikasi, gunakan akses Git yang berizin, bukan token pada URL. Pada migrasi gunakan commit yang benar-benar tercatat di server lama; jangan menaikkan versi bersamaan dengan perpindahan.

---
# 04 | Environment & systemd

### 4.1 Environment publik (root)
```bash
# Buat hanya untuk fresh install. Pada migrasi restore env yang sudah ada.
install -m 0640 -o root -g mekanik /dev/null /etc/multitek-mechanic-hub.env
cat > /etc/multitek-mechanic-hub.env <<'CONF'
NODE_ENV=production
PORT=8080
MTK_PYTHON=/usr/bin/python3
MTK_MANUAL_ROOT="/home/office.multititekindo.com/port3/MANUAL BOOK"
MTK_DATA_ROOT=/home/office.multititekindo.com/mechanic-hub-data
MTK_INDEX_DB=/home/office.multititekindo.com/mechanic-hub-data/database/manuals.sqlite
OMP_THREAD_LIMIT=2
TMPDIR=/home/office.multititekindo.com/mechanic-hub-data/cache
MTK_ADMIN_WEB=0
CONF
# Bootstrap password hanya jika belum ada hash/konfigurasi admin lama.
if [ ! -e /etc/multitek-mechanic-admin.env ]; then
  (umask 077; printf 'MTK_ADMIN_PASSWORD=%s\n' "$(openssl rand -hex 32)" \
    > /etc/multitek-mechanic-admin.env)
fi
chown root:root /etc/multitek-mechanic-admin.env
chmod 600 /etc/multitek-mechanic-admin.env
```
File admin env harus tetap ada meskipun password bootstrap telah dihapus. Hash admin persisten di `/var/lib/multitek-mechanic-admin/password.json`; file akun teknisi terpisah. Jangan tampilkan rahasia melalui chat, screenshot, atau shell tracing.

### 4.2 Unit publik (template untuk fresh install)
Unit hub tidak tersedia di direktori deploy baseline; berikut template sesuai desain loopback/read-only. Pada migrasi prioritaskan menyalin unit publik asli dan drop-in yang terverifikasi. Sesuaikan `ExecStart` dengan hasil `command -v node` (contoh `/usr/bin/node`).

```ini
# /etc/systemd/system/multitek-mechanic-hub.service
[Unit]
Description=Multitek Mechanic Hub
After=network-online.target
Wants=network-online.target
RequiresMountsFor=/home/office.multititekindo.com
[Service]
Type=simple
User=mekanik
Group=mekanik
WorkingDirectory=/home/mekanik/mekanik.multitekindo.com
EnvironmentFile=/etc/multitek-mechanic-hub.env
ExecStartPre=/usr/bin/mountpoint -q /home/office.multititekindo.com
ExecStart=/usr/bin/node /home/mekanik/mekanik.multitekindo.com/server.js
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=read-only
UMask=0077
[Install]
WantedBy=multi-user.target
```
Jika TMPDIR membutuhkan penulisan pada deployment tertentu, izinkan hanya cache yang ditentukan, bukan database atau manual: `ReadWritePaths=/home/office.multititekindo.com/mechanic-hub-data/cache` melalui drop-in. Uji sebelum membuka publik.

---
# 04 | Unit admin, timers & analytics (lanjutan)

### 4.3 Instal unit yang tersedia di repository
```bash
cd "$APP"
install -m 0644 deploy/multitek-mechanic-admin.service /etc/systemd/system/
for name in scan backup incremental; do
  install -m 0644 "deploy/multitek-mechanic-$name.service" /etc/systemd/system/
  install -m 0644 "deploy/multitek-mechanic-$name.timer" /etc/systemd/system/
done
# Atur jam backup tetap WIB, walau server UTC
install -d /etc/systemd/system/multitek-mechanic-backup.timer.d
cat > /etc/systemd/system/multitek-mechanic-backup.timer.d/schedule.conf <<'CONF'
[Timer]
OnCalendar=
OnCalendar=*-*-* 02:30:00 Asia/Jakarta
CONF
# Analytics optional, sangat berguna untuk funnel customer
install -d -m 0700 -o mekanik -g mekanik /var/lib/multitek-mechanic-analytics
install -d /etc/systemd/system/multitek-mechanic-hub.service.d
cat > /etc/systemd/system/multitek-mechanic-hub.service.d/analytics.conf <<'CONF'
[Service]
Environment=MTK_ANALYTICS_DB=/var/lib/multitek-mechanic-analytics/events.sqlite
ReadWritePaths=/var/lib/multitek-mechanic-analytics
CONF
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/multitek-mechanic-*.service
```

### 4.4 Uji dan mulai lokal
```bash
runuser -u mekanik -- bash -c '
  set -e
  cd /home/mekanik/mekanik.multitekindo.com
  git log -1 --oneline
  node --check server.js
  node --check js/main.js
  npm test
  npm run test:index
'
# Fresh install: siapkan database kosong hanya jika belum ada (Bab 6).
# Migrasi: pulihkan database dahulu (Bab 10).
systemctl enable --now multitek-mechanic-hub multitek-mechanic-admin
systemctl is-active multitek-mechanic-hub multitek-mechanic-admin
ss -ltnp | grep -E ':(8080|8081)\b'
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
```
Aktifkan scan/backup/incremental setelah manifest dan database siap; saat migrasi jangan menyalakan timer sebelum validasi. Scanner: tiap jam dengan jitter hingga 5 menit. Backup: 02:30 WIB + jitter. Worker incremental: setiap 2 menit setelah selesai/idle, bukan berarti semua dokumen selalu diproses. Status oneshot `inactive (dead)` dapat normal jika `Result=success`.

---
# 05 | Cloudflare & administrator

### 5.1 Tunnel publik
1. Pasang cloudflared melalui dokumentasi resmi Cloudflare atau perintah setup Linux yang diberikan dashboard Zero Trust. Pilih tunnel milik organisasi. Gunakan kredensial baru yang diizinkan, jangan menyalin token ke runbook.
2. Buat Public Hostname / Published application route `mekanik.multitekindo.com` ke `http://127.0.0.1:8080`. Gunakan hostname yang sama dengan konfigurasi origin aplikasi. Jangan arahkan ke 8081.
3. Aktifkan HTTPS, pastikan DNS/route menunjuk tunnel yang benar. Jangan cache `/api/*`, `/admin` atau `/admin/*` secara paksa; hindari Cache Everything untuk konten privat. Biarkan crawler mengakses halaman SEO yang publik.
4. Jika origin benar-benar loopback dan hanya tunnel/local admin terpercaya yang dapat mengaksesnya, aktifkan header IP Cloudflare lewat drop-in berikut. Jangan percaya header dari reverse proxy tak terpercaya.

```bash
cat > /etc/systemd/system/multitek-mechanic-hub.service.d/security.conf <<'CONF'
[Service]
Environment=MTK_TRUST_CF_IP=1
CONF
systemctl daemon-reload
systemctl restart multitek-mechanic-hub
systemctl status cloudflared --no-pager
ss -ltnp | grep -E ':(8080|8081)\b'
```
Jika cloudflared berjalan dalam Docker/layanan lain, periksa jaringan container; 127.0.0.1 dalam container tidak otomatis menunjuk host. Panduan ini mengasumsikan tunnel pada host yang sama. Firewall: izinkan SSH yang dibutuhkan dan koneksi outbound tunnel; jangan buka 8080/8081 ke internet. Jangan ubah firewall SSH tanpa akses pemulihan console.

### 5.2 Admin via SSH (default / jalur recovery)
```bash
# Dari laptop, gunakan akun SSH berizin; ganti placeholder.
ssh -N -L 127.0.0.1:8081:127.0.0.1:8081 USER@VPS_HOST
```
Buka `http://127.0.0.1:8081/` dari laptop. Username admin adalah `admin`. Password bootstrap hanya dibaca privat dari env oleh root; setelah login ubah ke password kuat. Setelah hash ada dan password baru terbukti bekerja, hapus hanya baris `MTK_ADMIN_PASSWORD` dari env admin (simpan file), restart admin. Jangan hapus hash.

### 5.3 Admin publik HTTPS (opsional)
Buat satu Access self-hosted application mencakup `mekanik.multitekindo.com/admin` dan `/admin/*`. Allow hanya email admin yang disetujui, tanpa Bypass. Salin team domain dan Application AUD yang benar dari dashboard. Edit env hub, ganti nilai lama (jangan duplikasi variabel):
```ini
MTK_ADMIN_WEB=1
MTK_CF_TEAM_DOMAIN=https://YOURTEAM.cloudflareaccess.com
MTK_CF_ADMIN_AUD=YOUR_APPLICATION_AUD
```
Restart hub; buka admin publik. Cloudflare Access memverifikasi identitas, gateway Node memverifikasi JWT signature/issuer/AUD/expiry, admin Python meminta Basic login. Tes dengan incognito tanpa Access: tidak boleh melihat dashboard. Jika gagal, set `MTK_ADMIN_WEB=0`, restart hub, gunakan SSH. Konfigurasi Cloudflare dikerjakan manual, bukan otomatis oleh repo.

---
# 06 | Indexing awal & pemulihan checkpoint

### 6.1 Fresh install: buat skema produksi kosong
Admin publish memerlukan file live untuk backup sebelumnya. Jalankan hanya bila `manuals.sqlite` belum ada. Jangan menimpa database yang sudah berisi koleksi.
```bash
runuser -u mekanik -- bash -c '
set -e; umask 077
cd /home/mekanik/mekanik.multitekindo.com
set -a; source /etc/multitek-mechanic-hub.env; set +a
python3 - <<"PY"
import sqlite3, os, sys
from pathlib import Path
sys.path.insert(0,"scripts")
import manual_index as m
p=Path(os.environ["MTK_INDEX_DB"])
if p.exists(): raise SystemExit("STOP: DB already exists")
with sqlite3.connect(p) as c: c.executescript(m.SCHEMA)
os.chmod(p,0o600)
PY
python3 scripts/manual_index.py inventory \
  --output "$MTK_DATA_ROOT/inventory/full-approved.json"
'
```
Inventory membuat daftar path relatif, brand/model dan SHA-256. Setiap kandidat awalnya `approved:false`. Administrator meninjau hak publikasi, isi dokumen dan metadata sebelum mengubah approved menjadi true pada file yang diizinkan. Jangan auto-approve seluruh koleksi atau mengedit SHA. Simpan backup manifest final, jangan ubah selama OCR berjalan. Dokumen invalid atau folder SOFTWARE/firmware/private/restricted dikecualikan.

### 6.2 Mulai full OCR dalam tmux (bukan service web)
```bash
runuser -u mekanik -- tmux new -s mtk-ocr
# Di dalam sesi tmux mekanik:
cd /home/mekanik/mekanik.multitekindo.com
set -a; source /etc/multitek-mechanic-hub.env; set +a
export OMP_THREAD_LIMIT=2
set -o pipefail
umask 077
nice -n 10 ionice -c 2 -n 7 python3 scripts/bulk_index.py \
  --mount /home/office.multititekindo.com \
  --approval "$MTK_DATA_ROOT/inventory/full-approved.json" \
  --output "$MTK_DATA_ROOT/database/full-ocr-stage.sqlite" \
  --ocr --lang eng+ind+chi_sim+chi_tra+jpn \
  | tee "$MTK_DATA_ROOT/logs/full-index.json"
```
Untuk instalasi lama yang memiliki pilot OCR kompatibel, tambahkan `--reuse "$MTK_DATA_ROOT/database/pilot-ocr.sqlite"` bila file tersebut benar-benar ada dan sudah diverifikasi. Resume proses lama harus menggunakan argumen dan manifest yang sama. Reuse mempercepat dokumen lengkap dengan hash/config cocok; bukan jaminan semua OCR dilewati. `Ctrl+B`, lalu `D` melepaskan tmux tanpa menghentikan worker. `runuser -u mekanik -- tmux attach -t mtk-ocr` untuk kembali. Jangan jalankan dua indexer sekaligus.

---
# 06 | Monitoring dan resume (lanjutan)

### 6.3 Pantau tanpa menghentikan worker
```bash
STAGE="$DATA/database/full-ocr-stage.sqlite"
WORK="$STAGE.work.sqlite"
if [ -f "$WORK" ]; then
  sqlite3 -readonly -header -column "$WORK" \
    'SELECT count(*) AS completed FROM bulk_done;'
elif [ -f "$STAGE" ]; then
  sqlite3 -readonly -header -column "$STAGE" \
    'SELECT count(*) AS docs,sum(pages) AS pages,sum(missing) AS partial FROM docs;'
fi
python3 -c 'import json,sys; print(sum(x.get("approved") is True for x in json.load(open(sys.argv[1]))["documents"]))' \
  "$DATA/inventory/full-approved.json"
pgrep -af '[b]ulk_index.py' || true
free -h; df -h "$MOUNT"
```
Rumus kemajuan: `completed / approved * 100`. Dokumen duplikat termasuk completed. Jumlah `docs` adalah dokumen unik sesuai hash+brand+model, tidak sama dengan jumlah kandidat. `missing` adalah halaman kosong/parsial, bukan skor akurasi OCR. Checkpoint ada tidak berarti proses masih hidup.

### 6.4 Jika proses berhenti atau VPS restart
Pastikan tidak ada `bulk_index.py` yang berjalan. Periksa `full-index.json` (JSON report baru ditulis saat build selesai/gagal; output progress biasanya stderr), log tmux, mount, kapasitas, dan file `.work.sqlite`. Bila checkpoint utuh dan sumber/manifest/config tidak berubah, jalankan ulang perintah yang sama persis, termasuk opsi `--reuse` jika digunakan. Proses membaca `bulk_done` dan melanjutkan dari dokumen yang belum selesai.

```bash
# Pemeriksaan saat tidak ada writer aktif
sqlite3 -readonly "$WORK" 'PRAGMA quick_check;'
sqlite3 -readonly "$WORK" 'SELECT key,value FROM bulk_meta;'
```
Jangan menghapus `.work.sqlite` atau `.bulk-index.lock` untuk memaksa resume. Lock kernel dilepas saat proses berakhir; file lock yang tertinggal bukan bukti lock aktif. Jika source berubah, jangan mengubah hash manifest supaya lolos. Pulihkan sumber asli yang disetujui atau review ulang dan buat staging output baru. Jika migrasi mengubah device/inode, gunakan Bab 10.

### 6.5 Saat 100%
`full-ocr-stage.sqlite` harus tersedia, `.work.sqlite` sudah tidak ada, dan `full-index.json` berisi `ready:true`, `failures:[]`. Jalankan `PRAGMA quick_check`, bandingkan jumlah approved/completed dengan manifest, dan periksa sampel manual digital/scan. Jangan menganggap tahap ini sudah mempublikasikan data. Database produksi tetap terpisah sampai admin melakukan publish.

---
# 07 | Publikasi & incremental indexing

### 7.1 Publikasi full OCR pertama
1. Buka Admin Center, pastikan mount aktif, web active, checkpoint tidak berjalan dan staging siap.
2. Tinjau hak publikasi dan sampel hasil OCR. Buka Proteksi dokumen sensitif, pilih aturan keyword yang diinginkan, simpan/klasifikasikan ulang hingga staging tercakup. Jika masih ada dokumen rahasia, jangan gunakan mode OFF sebelum publish.
3. Klik Publikasikan full OCR dan konfirmasi `PUBLISH`. Backend memvalidasi manifest, seluruh path approved, source signature, hitungan report, integritas SQLite, dan semua ID/SHA produksi lama tetap tersedia. Backup live dibuat sebelum atomic replacement.
4. Jika request timeout, periksa status, backup, dan database produksi sebelum mencoba ulang; jangan klik berkali-kali. Verifikasi katalog melalui browser incognito; uji dokumen publik, dokumen terbatas, pencarian, watermark, dan sitemap.

```bash
sqlite3 -readonly "$DB" 'PRAGMA quick_check;'
sqlite3 -readonly -header -column "$DB" \
  'SELECT count(*) AS docs,sum(pages) AS pages,sum(missing) AS partial FROM docs;'
# Aktifkan timers setelah manifest & produksi siap
systemctl enable --now multitek-mechanic-scan.timer \
  multitek-mechanic-backup.timer multitek-mechanic-incremental.timer
systemctl list-timers --all | grep multitek
```
Jangan publikasikan stage full lama kembali setelah incremental menambah dokumen: validasi dapat menolak karena stage akan menghapus data produksi. Stage full asli dan report diperlukan sebagai basis validasi incremental, jangan dihapus untuk menghemat ruang.

### 7.2 Menambahkan PDF baru
Letakkan PDF yang sudah selesai diupload pada root `MANUAL BOOK`, berdasarkan brand/model. Jangan menimpa, memindahkan atau menghapus PDF yang sedang di-index. Scanner otomatis mendeteksi kandidat `new`; untuk scan segera:
```bash
systemctl start multitek-mechanic-scan.service
journalctl -u multitek-mechanic-scan.service -n 30 --no-pager
```
Admin Center > Persetujuan dokumen & incremental indexing: muat kandidat, pilih maksimal 20 PDF per batch, konfirmasi hak publikasi dan approve. Worker membuat snapshot staging dari live dan melakukan OCR hanya pada tambahan. Setelah `ready`, periksa hasil lalu konfirmasi publikasi batch secara terpisah. Pada mode proteksi aktif, dokumen baru belum diklasifikasi terkunci; klasifikasikan lagi setelah publikasi. Bila mode OFF, dokumen baru yang dipublish langsung publik. Hanya judul/cover aman tersedia untuk dokumen terbatas.

### 7.3 Perubahan / penghapusan PDF lama
Scanner menandai `changed` / `missing`, bukan memperbarui otomatis. `resolve` menolak PDF dengan signature yang berbeda. Incremental append-only tidak menyelesaikan replace/delete/rename. Gunakan maintenance terencana, backup, review hash dan staging baru dengan workflow yang disesuaikan; jangan paksa publish yang membuang ID lama atau mengedit database live. Pemindahan relatif menghasilkan ID baru. Hubungi pengelola kode jika diperlukan proses penggantian/penghapusan resmi.

---
# 08 | Proteksi, akun & operasional website

### 8.1 Aturan aktual v0.7.4
| Kondisi | Akses publik |
|---|---|
| Keyword terisi, dokumen cocok | Terkunci |
| Tidak cocok, sudah diklasifikasi, tidak dikunci manual | Publik (setelah save mode keyword) |
| OCR kosong/parsial, tidak cocok keyword | Catatan saja setelah save mode keyword |
| Belum diklasifikasi, proteksi aktif | Terkunci sementara |
| Kunci manual, proteksi aktif | Terkunci |
| Keyword kosong dan disimpan, konfirmasi OFF | Semua dokumen yang dipublikasi terbuka |

Menu Admin > Proteksi dokumen sensitif: muat dokumen, masukkan hingga 40 keyword (koma/baris baru), simpan dan klasifikasikan. Pencocokan OR, case-insensitive, kata/kode utuh dalam metadata dan OCR; frasa diperlakukan sebagai token berurutan. `ddl-9000c` dinormalisasi ke `ddl 9000c`. Lock dapat berlaku pada hash sama di berbagai revisi. Setelah upgrade dari mode lama, simpan ulang agar OCR parsial tidak ikut mengunci. Jika kosong, kunci manual disimpan tapi dinonaktifkan sementara; saat keyword diisi lagi kunci manual kembali aktif. Jangan gunakan OFF bila PDF rahasia masih dipublish. OCR dapat melewatkan kata pada gambar/skema; periksa manual yang sensitif dan kunci manual. Cover asli dokumen terbatas hanya diizinkan setelah diperiksa.

### 8.2 Akun teknisi dan admin
Admin membuat akun teknisi (username 3–40 karakter, huruf kecil/angka/._-, password 12–128 karakter). Tidak ada registrasi mandiri. Semua akun aktif boleh membaca seluruh dokumen terbatas, bukan Admin Center. Password disimpan scrypt + salt. Reset/disable/delete membatalkan sesi; sesi member 8 jam, sesi anonymous 24 jam, grant dokumen 30 menit. Restart hub menghapus sesi serta counter RAM. Admin login berbeda (PBKDF2, min 8 karakter; anjurkan password unik panjang dan Access MFA).

### 8.3 Viewer, highlight & search
Klik judul atau Baca PDF; dokumen terbatas meminta login. Ctrl+F mencari dalam manual, panah mengunjungi kata aktif dan halaman berikutnya. Highlight Poppler memakai bounding box; fallback OCR satu halaman melalui worker terpisah. Jika kata tidak bisa dipetakan, halaman/excerpt tetap tersedia. Tidak ada pengiriman PDF mentah. Screenshot tetap diizinkan dengan watermark; watermark bukan DRM. Error/Parameter Finder dan reference assistant hanya mengembalikan kandidat bukti, bukan diagnosis/setting yang terverifikasi otomatis. Cocokkan model, revisi dan halaman sumber.

### 8.4 Kanal bisnis & SEO
WhatsApp, website, YouTube dan tombol share adalah jalur langsung ke tim Multitek. Analytics menghitung klik agregat, bukan customer unik, chat yang diterima atau omzet. Daftar calon customer manual telah dipensiunkan. Sitemap dan halaman brand/model/SEO memakai metadata live; submit sitemap via Search Console dengan hak properti domain. Tidak ada jaminan ranking.

---
# 09 | Backup & persiapan migrasi

### 9.1 Data yang wajib dipertahankan
| Data | Lokasi / penjelasan |
|---|---|
| PDF asli | $MANUAL; struktur relatif harus sama |
| Indeks produksi | $DATA/database/manuals.sqlite |
| Stage/checkpoint | full-ocr-stage.sqlite dan/atau .work.sqlite; pilot-ocr.sqlite bila ada |
| Manifest & report | $DATA/inventory/full-approved.json; $DATA/logs/full-index.json; seluruh inventory/log |
| Incremental | incremental-job.json, incremental-stage.sqlite (jika ada); ledger dalam live |
| Kebijakan/akun | document-access.json, member-accounts.json |
| Review dan legacy leads | technical-reviews.sqlite, business-leads.sqlite (jika ada) |
| Backup | $DATA/backup/ termasuk backup/scheduled/ |
| Credential admin | /var/lib/multitek-mechanic-admin/password.json |
| Analytics | /var/lib/multitek-mechanic-analytics/events.sqlite |
| Konfigurasi | /etc/multitek-mechanic-*.env, unit dan seluruh drop-in systemd |
| Tunnel / DNS / Access | Inventaris route, aplikasi Access, AUD, kebijakan; buat kredensial connector baru secara aman |

Backup harian bawaan menyimpan snapshot SQLite live/review/legacy leads dan kebijakan/akun jika ada, tujuh set harian berhasil, pada disk yang sama. Tidak mencakup PDF asli, checkpoint, admin hash, analytics, seluruh env/tunnel. Backup pada tanggal UTC yang sudah ada tidak ditimpa. Backup manual admin hanya live index. Keduanya belum cukup untuk disaster recovery. Terapkan salinan terenkripsi off-site dengan hak akses terbatas; uji restore rutin.

### 9.2 Inventaris server lama (root, simpan privat)
```bash
umask 077
B="/root/mtk-migration-$(date +%Y%m%d-%H%M%S)"
mkdir -m 700 "$B"
git -C "$APP" rev-parse HEAD > "$B/commit.txt"
git -C "$APP" status --porcelain > "$B/git-status.txt"
node --version > "$B/node-version.txt"
python3 --version > "$B/python-version.txt"
findmnt -T "$MOUNT" > "$B/mount.txt"
id mekanik > "$B/service-user.txt"
systemctl list-timers --all > "$B/timers.txt"
systemctl cat multitek-mechanic-hub multitek-mechanic-admin > "$B/units.txt"
getfacl -p "$MOUNT" "$MANUAL" "$DATA" > "$B/acl.txt"
```
Periksa git-status; jika ada modifikasi lokal, arsipkan/review patch secara privat. Jangan menganggap clone mereplikasi konfigurasi lokal. Pastikan storage baru cukup menampung PDF, semua DB, backup, salinan staging pemulihan dan reserve. Jangan menyalin token ke tiket/chat. Jika memungkinkan, selesaikan full OCR dan batch incremental dahulu untuk mengurangi kompleksitas cutover.

---
# 09 | Backup konsisten sebelum cutover (lanjutan)

### 9.3 Quiesce (server lama; butuh maintenance window)
Pra-salin PDF yang tidak berubah jika koleksi besar, tetapi final copy harus setelah write freeze. Bekukan penambahan/ubah file dari Nextcloud/storage. Selesaikan atau discard batch incremental lewat admin: status ideal idle/published/discarded/failed tanpa pekerjaan aktif. Batch `publish_requested` harus direkonsiliasi dahulu agar tidak menggandakan publikasi. Jika full OCR masih berjalan, hentikan secara terkontrol dengan Ctrl+C pada tmux asli dan tunggu proses selesai. Jangan kill -9 atau reboot paksa.

```bash
systemctl stop multitek-mechanic-scan.timer \
  multitek-mechanic-backup.timer multitek-mechanic-incremental.timer
# Tunggu oneshot yang sudah berjalan selesai; cek status berikut.
systemctl show multitek-mechanic-scan multitek-mechanic-backup \
  multitek-mechanic-incremental -p ActiveState -p SubState -p Result
pgrep -af '[b]ulk_index.py|[i]ncremental.py|[m]aintenance.py' || true
# Setelah semua worker benar-benar idle, hentikan layanan:
systemctl stop multitek-mechanic-admin multitek-mechanic-hub
# Jangan stop cloudflared bersama jika melayani aplikasi lain.
find "$DATA/database" /var/lib/multitek-mechanic-analytics \
  -maxdepth 1 -type f \( -name '*-wal' -o -name '*-shm' -o -name '*-journal' \) -ls
```
Jika ada sidecar, jangan hapus. Untuk DB yang tidak memiliki writer, gunakan `sqlite3 "$SOURCE" ".backup '$DEST'"` ke file baru (set umask 077), `PRAGMA quick_check` dan pertahankan original/sidecar; pulihkan snapshot konsisten pada target. Periksa terutama analytics. Untuk indeks dengan sidecar yang belum bersih, gunakan snapshot sebagai input helper. Jangan mengganti DB saat writer hidup.

### 9.4 Arsip dan transfer aman
```bash
# Root, setelah freeze. Pastikan B berada pada storage backup cukup besar.
# Arsip data privat, termasuk checkpoint; cache bersifat sementara.
tar --acls --xattrs -cpf "$B/data.tar" \
  -C "$MOUNT" mechanic-hub-data
# Arsip PDF; dapat diganti rsync terkontrol untuk koleksi besar.
tar --acls --xattrs -cpf "$B/manuals.tar" \
  -C "$MOUNT" 'port3/MANUAL BOOK'
# Konfigurasi: hanya path yang ada, jangan masukkan kredensial tunnel publik.
# Salin unit, drop-in, env, admin hash dan analytics ke direktori privat.
mkdir -p "$B/config"
cp -a --parents /etc/multitek-mechanic-*.env \
  /etc/systemd/system/multitek-mechanic-* \
  /var/lib/multitek-mechanic-admin "$B/config/"
if [ -d /var/lib/multitek-mechanic-analytics ]; then
  cp -a --parents /var/lib/multitek-mechanic-analytics "$B/config/"
fi
tar -cpf "$B/config.tar" -C "$B/config" .
(cd "$B" && sha256sum data.tar manuals.tar config.tar > ARCHIVES.sha256)
```
Jika arsip terlalu besar, gunakan rsync `-aHAX` melalui jalur SSH/VPN/backup storage yang telah diotorisasi, tanpa `--delete`; gunakan `--dry-run` terlebih dahulu. Transfer direktori backup termasuk checksum melalui media terenkripsi/SSH berizin; jangan membuka root SSH baru atau menjadikan backup world-readable. Untuk konfigurasi, checksum/arsipkan juga sebelum transfer, simpan ACL dan pemilik. Simpan server lama sampai acceptance test selesai.

---
# 10 | Migrasi data ke VPS baru

### 10.1 Restore ke target secara aman
Instal dependency dan buat mount serta akun sesuai Bab 2–3. Samakan UID/GID mekanik jika dapat dilakukan tanpa bentrok akun; bila berbeda, set ownership hanya pada data privat yang dipindahkan dan ACL manual sesuai Bab 3. Clone commit lama yang tercatat. Jangan aktifkan layanan, timer, atau public route sebelum pemeriksaan.

```bash
# VPS baru, root. B adalah lokasi salinan backup yang telah ditransfer.
# Ganti sesuai lokasi nyata, bukan path contoh server lama.
B=/root/mtk-restored-bundle
(cd "$B" && sha256sum -c ARCHIVES.sha256)
mountpoint -q "$MOUNT" || exit 1
# Lihat daftar file sebelum ekstraksi; hanya archive milik sendiri.
tar -tf "$B/data.tar" | head -30
tar -tf "$B/manuals.tar" | head -30
# HANYA untuk target kosong; jika data sudah ada, restore ke staging dahulu.
tar --acls --xattrs -xpf "$B/data.tar" -C "$MOUNT"
tar --acls --xattrs -xpf "$B/manuals.tar" -C "$MOUNT"
chown -R mekanik:mekanik "$DATA"
chmod 700 "$DATA" "$DATA/database" "$DATA/inventory" "$DATA/backup"
# Kembalikan ACL read-only manual sesuai Bab 3 bila UID berubah.
```
Ekstrak config.tar ke direktori staging privat jika belum ada. Restore konfigurasi dengan membandingkan `$B/config/etc/` dan file target (jangan menimpa sistem yang tidak terkait). Salin env dan unit/drop-in terpilih ke lokasi aslinya. Restore admin hash serta analytics ke `/var/lib/` dengan owner `mekanik:mekanik`, mode folder 0700 dan file privat 0600. Bila terdapat SQLite sidecar, restore set lengkap ke lokasi privat dan buat snapshot bersih sebelum digunakan. Pastikan dependency/node path di unit sesuai target, lalu daemon-reload. Tahan tunnel publik hingga cutover.

### 10.2 Mengapa copy DB biasa tidak cukup
`manual_index.resolve` memeriksa tuple `(bytes, mtime_ns, st_dev, st_ino)` setiap membuka sumber. Bulk checkpoint memeriksa semua `bulk_done` dan `bulk_meta` berisi root path, device, inode, fingerprint manifest, config. Walau rsync mempertahankan mtime, inode/device di filesystem baru biasanya berbeda. Gejala: cover gagal, 404/503, resume menolak `Checkpoint source changed`, atau scanner menandai banyak changed. Jangan melemahkan validasi ini.

Dua opsi: (A) jika memindahkan VM/disk utuh, cek signature dan root meta; bila semuanya cocok, indeks dapat tetap dipakai. (B) untuk copy file lintas VPS, gunakan prosedur rebind terverifikasi Bab 10.3 pada salinan database, atau rebuild staging menggunakan manifest dan `--reuse` untuk OCR lengkap yang cocok. Rebuild full dari manifest awal saja tidak mencakup incremental yang telah dipublikasikan; pertahankan ledger. Jangan gunakan database lama tanpa validasi.

---
# 10 | Rebind indeks setelah migrasi (lanjutan)

### 10.3 Alat pendamping offline
`mtk_rebind_index.py` disertakan sebagai alat migrasi tambahan khusus skema baseline. Ia membuat salinan SQLite, memverifikasi hash asli dari manifest dan ledger incremental terhadap file baru (termasuk path duplikat bulk), lalu memperbarui hanya metadata signature pada `docs`, `bulk_done`, `incremental_done` dan root identity `bulk_meta`. ID, SHA, teks FTS, config OCR, dan approval tidak diubah. Input DB tidak ditimpa. Input harus bersih tanpa sidecar dan file PDF harus dibekukan. Helper menolak hash/path/manifest tidak cocok, output yang sudah ada, dan SQLite rusak. Bukan malware scan, bukan verifikasi isi OCR. Diuji pada fixture simulasi, belum pada VPS/koleksi nyata. Review sebelum memakai; simpan backup independen.

```bash
# Letakkan file helper yang disertakan pada jalur privat, bukan web root.
install -o mekanik -g mekanik -m 0700 "$APP/scripts/mtk_rebind_index.py" \
  /home/mekanik/mtk_rebind_index.py
install -d -o mekanik -g mekanik -m 0700 "$DATA/rebound"
# Lakukan untuk semua indeks aktif yang tersedia; contoh output terpisah.
runuser -u mekanik -- bash -c '
set -e
set -a; source /etc/multitek-mechanic-hub.env; set +a
for n in manuals.sqlite full-ocr-stage.sqlite \
  full-ocr-stage.sqlite.work.sqlite pilot-ocr.sqlite; do
  src="$MTK_DATA_ROOT/database/$n"
  [ -f "$src" ] || continue
  python3 /home/mekanik/mtk_rebind_index.py \
    --input "$src" --output "$MTK_DATA_ROOT/rebound/$n" \
    --root "$MTK_MANUAL_ROOT" \
    --manifest "$MTK_DATA_ROOT/inventory/full-approved.json"
done
'
```
Pilot legacy tanpa bulk metadata tetap dapat diproses jika semua ID dan hash ada pada manifest yang dipakai. Jika pilot memiliki manifest yang berbeda, gunakan manifest pilot aslinya secara terpisah atau jangan restore pilot yang tidak diperlukan. Jika DB bulk memiliki fingerprint manifest berbeda, helper wajib menolak; temukan manifest asli, jangan menulis ulang fingerprint. Jika batch incremental belum terminal, jangan mengandalkan rebind terhadap job JSON: `base_signature`, `stage_signature` dan signature dokumen di job juga berubah. Selesaikan/discard di server lama; bila terpaksa pindah, pertahankan backup job dan lakukan rescan/reapprove batch belum dipublish melalui workflow admin setelah rekonsiliasi ledger.

### 10.4 Verifikasi dan ganti hanya pada target offline
```bash
# root: pastikan layanan/worker target masih mati dan tidak ada sidecar.
for f in "$DATA"/rebound/*.sqlite; do
  [ -f "$f" ] || continue
  sqlite3 -readonly "$f" 'PRAGMA quick_check;'
  sqlite3 -readonly "$f" 'SELECT count(*),sum(pages),sum(missing) FROM docs;'
done
```
Bandingkan setiap output dengan sumber dan report. Setelah SEMUA output tervalidasi, simpan input asli dalam folder backup privat (termasuk snapshot yang sudah bersih); pindahkan output sesuai nama file database asli dengan `mv -T` pada filesystem yang sama. Jangan mengganti file individual jika ada validasi gagal. Manifest dan report harus tetap sama persis. `document-access.json` / member / review tetap berlaku berdasarkan ID/hash/config; jalankan klasifikasi ulang pada mode aktif. Resume checkpoint dengan argumen asli hanya jika stage final belum ada. Jangan auto-publish.

---
# 11 | Cutover, rollback & disaster recovery

### 11.1 Cutover target
1. Pastikan backup dan output restore lengkap; cek service user read-only manual dan write akses data privat, mount benar, Node/Python, unit/drop-in.
2. Jalankan unit test baseline, mulai dua service. Periksa katalog, ACL, satu PDF publik digital/scan dan dokumen terbatas. Untuk tes UI HTTPS, gunakan hostname asli melalui route terkontrol; port SSH lokal cukup untuk admin, bukan pengujian member login publik karena Origin di-hardcode ke HTTPS hostname.
3. Pastikan tunnel target siap; gunakan connector baru dengan route yang terkontrol. Jangan menjalankan dua origin dengan database berbeda dalam tunnel yang sama secara bersamaan (traffic dapat terbagi). Jaga origin lama tetap beku, hentikan hanya connector lama yang terkait bila tidak melayani aplikasi lain, atau pindah public hostname ke tunnel target. Jangan hapus DNS/Access lama tanpa rencana rollback.
4. Buka domain publik, lakukan acceptance test Bab 12. Jika full OCR sebelumnya belum selesai, resume dari checkpoint yang sudah diverifikasi. Aktifkan timers setelah stage/live/manifest siap. Untuk incremental, jalankan scan baru agar baseline cache lama tidak dianggap sumber kebenaran.
5. Setelah stabil dan backup off-site baru telah diuji, pensiunkan VPS lama sesuai kebijakan retensi. Jangan segera hapus sumber backup.

### 11.2 Rollback migrasi
Jika ada kegagalan kritis: tahan penambahan PDF, perubahan akun/kebijakan dan publikasi pada target. Matikan timer target dan layanan terkait secara aman setelah worker idle. Kembalikan route ke origin lama dan start ulang layanan lama; resume OCR hanya jika perlu. Tes endpoint publik. Jika ada perubahan sah pada target sejak cutover, rekonsiliasi terlebih dahulu; rollback dapat membuang perubahan tersebut. Jangan biarkan kedua VPS menulis koleksi/database yang sama. Downtime/RPO/RTO bergantung ukuran koleksi, transfer, verifikasi, dan DNS/tunnel; tidak ada SLA otomatis.

### 11.3 Restore indeks dari backup
Pilih backup yang dikenal baik, pastikan PDF asli cocok dan kumpulkan backup kondisi saat ini. Hentikan worker/timer dan layanan admin/hub, periksa sidecar. `PRAGMA quick_check` pada salinan backup. Jika backup berasal dari filesystem berbeda atau file telah dipindahkan, rebind terverifikasi dahulu (Bab 10). Restore hanya file yang dibutuhkan, dengan temp copy di folder database, permission 0600, owner mekanik dan atomic rename. Contoh saat mount sama dan semua validasi sumber selesai:
```bash
# SOURCE harus menunjuk salinan backup yang telah diverifikasi.
SOURCE=/path/to/verified/manuals.sqlite
TEMP=$(mktemp "$DATA/database/.restore-XXXXXX.sqlite")
cp -- "$SOURCE" "$TEMP"
chown mekanik:mekanik "$TEMP"; chmod 600 "$TEMP"
[ "$(sqlite3 -readonly "$TEMP" 'PRAGMA quick_check;')" = ok ] || exit 1
# Backup DB lama dan pastikan sidecar tidak ada sebelum menjalankan mv.
mv -T -- "$TEMP" "$DB"
```
Sesuaikan kebijakan dokumen dengan snapshot (review dan klasifikasi ulang); review yang tidak cocok SHA tidak boleh dipercaya. Jangan memulihkan akun/credential lama tanpa menilai revokasi dan perubahan password sejak backup. Rebind tidak mengubah backup lama. Setelah recovery, start service, uji akses, baru aktifkan timers. Untuk database rusak, jangan menjalankan SQL recovery langsung pada satu-satunya copy.

---
# 12 | Acceptance test & update release

### 12.1 Pengujian dasar
```bash
systemctl is-active multitek-mechanic-hub multitek-mechanic-admin
mountpoint -q "$MOUNT"; ss -ltnp | grep -E ':(8080|8081)\b'
for p in / /api/catalog /database/manuals.sqlite /server.js /.git/config; do
  printf '%s ' "$p"; curl -sS -o /dev/null -w '%{http_code}\n' "$BASE$p"
done
```
Ekspektasi masing-masing: 200, 401, 404, 404, 404 (tanpa sesi; edge dapat menolak lebih awal). Tes login admin incognito tanpa Access harus ditolak/dialihkan. Browser: buka katalog, uji cover, pencarian, viewer, zoom, Ctrl+F highlight, link WhatsApp/website/YouTube, HP dan PC. Aktifkan keyword uji yang diketahui pada dokumen yang sesuai, simpan, periksa jumlah lock dan alasan, uji URL langsung tanpa akun; uji akun teknisi, reset/disable, lalu guest kembali ditolak. Jangan gunakan mode OFF pada koleksi rahasia untuk sekadar tes. Periksa pengujian hak akses tidak membocorkan isi dokumen.

### 12.2 Uji beban terkontrol
```bash
cd "$APP"
runuser -u mekanik -- node scripts/load_smoke.js
```
100 anonymous session melalui loopback, catalog + grant + PNG halaman pertama. Target awal 100/100 berhasil; catat p50, p95, max, CPU/RAM/IO dan jumlah PDF berbeda. Ulangi setelah koleksi lengkap, pada waktu sepi. Hindari tes berulang segera karena budget issuance 180/10 menit per jaringan. Test ini bukan simulasi seluruh traffic internet atau 100 OCR highlight bersamaan. Latensi tinggi/429/503 perlu analisis worker dan quota, bukan sekadar menaikkan limit. Jangan uji beban melalui public internet tanpa izin/koordinasi.

### 12.3 Update release (bukan saat migrasi)
```bash
# Backup dan catat commit lama terlebih dahulu. Periksa status git bersih.
runuser -u mekanik -- bash -c '
set -e; cd /home/mekanik/mekanik.multitekindo.com
 git status --short
 test -z "$(git status --porcelain)"
 git fetch origin main
 git merge --ff-only origin/main
 git log -1 --oneline
 node -p "require(\"./package.json\").version"
 node --check server.js; node --check js/main.js
 npm test; npm run test:index
' && systemctl restart multitek-mechanic-hub multitek-mechanic-admin
```
Pastikan commit yang diharapkan menjadi ancestor HEAD dengan `git merge-base --is-ancestor <EXPECTED_SHA> HEAD`. Jika tes gagal jangan restart. Periksa release notes untuk dependency, unit baru, dan migrasi data; jangan mengganti unit/drop-in lokal tanpa review. Rollback kode ke commit yang telah disetujui hanya bila format data kompatibel; gunakan checkout detached pada commit lama atau worktree terpisah, tidak memakai reset --hard tanpa backup. Setelah rollback, tes ulang. Indexer aktif bisa mengimpor source saat berjalan; hindari update yang mengubah modul indexing/config sampai checkpoint aman.

---
# 13 | Troubleshooting service, storage & tunnel

### 13.1 Mulai dari bukti, bukan restart acak
```bash
systemctl status multitek-mechanic-hub multitek-mechanic-admin --no-pager
journalctl -u multitek-mechanic-hub -n 100 --no-pager
journalctl -u multitek-mechanic-admin -n 100 --no-pager
systemctl show multitek-mechanic-hub -p ExecMainStatus -p Result -p NRestarts
ss -ltnp | grep -E ':(8080|8081)\b'
mountpoint "$MOUNT"; df -hT "$MOUNT"; df -i "$MOUNT"
free -h; uptime
```
| Gejala | Isolasi dan tindakan |
|---|---|
| `203/EXEC` | Periksa ExecStart, path Node/Python, mode executable. `command -v node`; `systemctl cat ...`. Perbaiki unit lalu daemon-reload. |
| `217/USER` | `id mekanik`, pastikan akun/group ada. Jangan mengganti User=root. |
| ExecStartPre gagal | Mount tidak aktif/beda path. `findmnt`, cek fstab/storage; jangan bypass mount guard. |
| Permission denied / EROFS | `namei -l`, `getfacl`, test sebagai mekanik; periksa ProtectSystem/ReadWritePaths. Tambah izin sekecil mungkin. |
| `EADDRINUSE` | `ss -ltnp` cari pemilik port; jangan kill proses lain tanpa konfirmasi. |
| SQLite module unavailable | Node >=22 dengan node:sqlite; cek binary systemd. Pillow/FTS5 dan bahasa OCR harus tersedia. |
| Admin bootstrap error | Env admin kosong atau hash hilang/rusak. Restore hash terverifikasi atau prosedur reset Bab 14. |
| Disk penuh | Cek disk dan inode, backup dan cache. Jangan hapus PDF, stage atau checkpoint sembarangan. |
| Service start limit | Perbaiki root cause; `systemctl reset-failed NAMA`, start ulang setelah itu. |

### 13.2 Cloudflare / jaringan
```bash
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/"
systemctl status cloudflared --no-pager
journalctl -u cloudflared -n 80 --no-pager
getent hosts mekanik.multitekindo.com
```
Jika localhost 200 tapi publik 502/1033 atau timeout: cek connector health, DNS/route, konfigurasi service URL, jaringan outbound (Cloudflare tunnel), firewall dan time sync. Jika localhost gagal, perbaiki origin dulu. Untuk Access loop/403, cek path `/admin` dan `/admin/*`, Allow email, team/AUD, waktu sistem, JWT, Basic login. Gunakan SSH fallback. Jangan expose 8081 untuk mengatasi Access. Jangan membuka port publik atau menonaktifkan seluruh firewall. Jika cloudflared melayani banyak domain, jangan restart tunnel sembarangan.

---
# 14 | Troubleshooting indexing, PDF dan akses

| Gejala | Bukti / solusi |
|---|---|
| Index tidak bertambah | Cek pgrep, tmux, log stderr, checkpoint count. Dokumen scan tebal dapat lama; jangan menilai hanya dari satu polling. |
| Checkpoint ada tetapi worker mati | Mount/source/config/manifest sama? Cek quick_check, resume perintah asli. Migrasi inode berubah: Bab 10. |
| `PDF differs from approved SHA-256` | File berubah/rusak; hentikan publikasi. Restore file asli yang disetujui atau review ulang dan staging baru. |
| `Manifest, root or extraction settings changed` | Bandingkan bulk_meta dengan manifest/config asli. Jangan mengganti hash metadata untuk memaksa lolos. |
| `Storage not mounted` | Perbaiki mount; tidak boleh membuat DB pada root filesystem. |
| Full OCR ready, katalog masih sedikit | Stage belum publish; validasi report dan lakukan publikasi admin. |
| Incremental tidak mulai | Full stage/manifest/report/live bulk ledger harus cocok. Cek timer, status job, batas 20, lock, disk. |
| Scanner menunjukkan changed setelah copy | Device/inode/mtime berubah. Verifikasi SHA dan rebind offline. Scan kembali. |
| Cover atau PDF gagal dibuka | Cek auth, grant, source permission/signature, Poppler/Pillow, queue. Tidak memperbaiki dengan membuka raw PDF. |
| Keyword tertentu mengunci PDF lain | Baca reason_counts. Pada v0.7.4 simpan ulang keyword untuk menghapus legacy OCR lock. Cek manual lock, unclassified dan hash revisi lain. |
| Keyword kosong tetapi terkunci | Pastikan v0.7.3+ benar-benar terpasang; simpan kosong, konfirmasi OFF, refresh incognito. Jangan hapus policy file (fail-closed). |
| Highlight tidak muncul | Ada hasil FTS? Cek endpoint highlight (status browser), worker, Poppler bbox/OCR. Jika tidak bisa dipetakan, excerpt/halaman tetap valid; OCR bukan jaminan. |
| Login teknisi gagal | Cek akun aktif, password, hostname HTTPS, cookies, waktu, quota. Gunakan reset admin, bukan ubah hash langsung. |
| 401 / 403 / 429 | 401: sesi/credential; 403: grant/ACL/Origin/Access; 429: rate limit, tunggu Retry-After. Jangan bypass guard. |

### 14.1 Diagnostik sumber dan aturan (read-only)
```bash
runuser -u mekanik -- bash -c '
set -a; source /etc/multitek-mechanic-hub.env; set +a
cd /home/mekanik/mekanik.multitekindo.com
sqlite3 -readonly -header -column "$MTK_INDEX_DB" \
 "SELECT id,title,pages,missing FROM docs LIMIT 5;"
# Ganti ID dengan hasil yang benar. Output resolve mengandung path privat.
python3 scripts/manual_index.py resolve --id=DOC_ID
'
```
Jika PDF gagal, gunakan `namei`, `stat`, `sha256sum` terhadap file spesifik (privat) dan bandingkan dengan record DB. Jangan mempublikasikan daftar path/hash internal. Periksa Admin Center untuk status policy dan akun; jangan `cat` member-accounts.json ke chat.

---
# 14 | Recovery admin & validasi keyword (lanjutan)

### 14.2 Reset password administrator saat terkunci
Hanya root yang berwenang. Cloudflare Access berbeda dari Basic admin; perbaiki Access dengan akun Cloudflare yang sah. Prosedur berikut reset Basic admin, bukan akun teknisi. Simpan hash lama di backup root-only untuk rollback; jangan hapus tanpa bootstrap baru.
```bash
systemctl stop multitek-mechanic-admin
R=$(mktemp -d /root/mtk-admin-recovery.XXXXXX)
chmod 700 "$R"
cp -a /etc/multitek-mechanic-admin.env "$R/"
(umask 077; printf 'MTK_ADMIN_PASSWORD=%s\n' "$(openssl rand -hex 32)" \
  > "$R/new-bootstrap.env") && \
  install -m 0600 -o root -g root "$R/new-bootstrap.env" \
    /etc/multitek-mechanic-admin.env || exit 1
if [ -f /var/lib/multitek-mechanic-admin/password.json ]; then
  mv /var/lib/multitek-mechanic-admin/password.json "$R/" || exit 1
fi
systemctl start multitek-mechanic-admin
```
Baca bootstrap secara privat, login via SSH fallback, ganti password melalui admin dan pastikan hash baru terbentuk. Hapus baris bootstrap dari env setelah berhasil, restart admin. Jangan kirim hash/credential atau recovery archive ke pihak luar. Jika gagal start, stop admin, restore env/hash lama (owner benar), baca log. Semua sesi teknisi terpisah dan tidak otomatis direset oleh langkah ini.

### 14.3 Uji hasil keyword secara terarah
Pada layar admin periksa sumber (Produksi vs Staging vs Checkpoint), status `Keyword`, `Manual`, `Belum diklasifikasi`, dan `OCR kosong/parsial`. Angka matched hashes semua sumber tidak sama dengan jumlah dokumen produksi. Pada v0.7.4 penyimpanan keyword baru menggunakan mode keyword/manual saja. Contoh `ddl-9000c`: jika hasil produksi menunjukkan satu keyword match dan tidak ada manual lock/unclassified, hanya satu PDF terkunci. Dokumen lain yang kebetulan menyebut model di isi PDF dapat ikut cocok secara sah. Jika masih salah, periksa judul, brand, model, hasil OCR, dan revisi hash yang sama. Simpan ulang setelah full OCR/incremental. Jika ingin mengunci hanya satu dokumen, gunakan manual lock ketika mode proteksi aktif; mode OFF menangguhkan semua kunci.

### 14.4 Penanganan peringatan tes
`ExperimentalWarning: SQLite is an experimental feature` pada Node 22 dan `ResourceWarning: unclosed database` saat unit test Python tercatat pada log baseline. 77 tes tetap lulus, namun warning kedua perlu investigasi sumber koneksi; tidak membuktikan kebocoran service produksi. Saat diagnosis, jalankan tes dengan `PYTHONTRACEMALLOC=10 PYTHONWARNINGS=default npm run test:index` sebagai mekanik di waktu sepi. Periksa traceback alokasi dan tutup koneksi di kode/fixture yang terbukti bermasalah. Jangan menonaktifkan warning sebagai solusi. Pesan `[failed] a.pdf: PDF differs ...` pada fixture test adalah skenario negatif yang memang diharapkan; bedakan dari log produksi.

---
# 15 | Performa, SEO & jadwal operasional

### 15.1 Monitoring kapasitas
```bash
free -h; uptime; df -h "$MOUNT"; df -i "$MOUNT"
ps -eo pid,user,%cpu,%mem,etime,comm --sort=-%cpu | head -20
systemctl show multitek-mechanic-hub -p MemoryCurrent -p TasksCurrent
journalctl -k -n 100 --no-pager | grep -Ei 'oom|out of memory|I/O error' || true
systemctl list-timers --all | grep multitek
```
Load average adalah jumlah task runnable/uninterruptible, bukan persentase CPU. Gunakan CPU per core, mem available, swap trend, I/O wait dan p95 sebagai bukti. Jangan mempercepat OCR dengan menaikkan semua worker sekaligus saat ada pembaca. Baseline: render 4 worker, query 6, highlight 1 worker terpisah; render cache 128 MiB dengan maksimal 240 gambar, antrean bounded. Rate limiter berbasis sesi dan jaringan; halaman 45/menit per sesi, 1.800/menit per jaringan; search 20/menit per sesi, 600/menit per jaringan. Ini bukan SLA, bukan perlindungan absolut. IP bersama perusahaan dapat terkena batas. Review analytics security, jangan melonggarkan limit tanpa pengujian. Distributed scraping dan salinan yang sudah diperoleh tidak dapat dicegah total.

### 15.2 SEO / analytics
```bash
curl -sS "$BASE/robots.txt"
curl -sS "$BASE/sitemap.xml" | head -c 1800; echo
# Cek analytics hanya jika file sudah ada; tidak mengungkap data personal.
A=/var/lib/multitek-mechanic-analytics/events.sqlite
if [ -f "$A" ]; then
  sqlite3 -readonly -header -column "$A" \
    'SELECT day,kind,sum(n) AS total FROM counts GROUP BY day,kind ORDER BY day DESC LIMIT 30;'
fi
```
Sitemap hanya mencerminkan koleksi live. Jika sitemap hanya home, periksa indeks, route dan metadata. Submit ke Google Search Console, inspeksi URL manual publik, periksa canonical dan akses crawler. Jangan memaksa indexing private API/admin. Analytics merupakan agregat klik dan dapat undercount/spoof; evaluasi bersama chat/customer yang benar-benar diterima tim. Backup analytics terpisah.

### 15.3 Rutinitas yang disarankan
| Frekuensi | Pemeriksaan |
|---|---|
| Harian | Status service, mount, error/429, backup terbaru, disk, OCR progress bila aktif. |
| Mingguan | Review keyword/manual lock dan akun aktif, kandidat baru, keamanan cloudflared, verifikasi 5–10 PDF sampel. |
| Bulanan | Uji restore off-site, update OS/dependency terjadwal, review kapasitas, audit tautan customer dan Search Console. |
| Sebelum perubahan | Backup, catat commit dan config, tentukan rollback, cek worker, uji release. |
| Setelah perubahan | Acceptance test, monitor p95, log, akses guest/member dan timer. |

Reboot kernel hanya pada maintenance window setelah checkpoint konsisten dan backup tersedia. Jangan reboot ketika proses aktif tanpa rencana resume. Patch keamanan rutin penting, tetapi tidak menjamin semua manual bebas risiko.

---
# 16 | Referensi & checklist serah terima

### Sumber teknis yang diperiksa
Repository baseline `f47db6c227288590ab570570a2a34e0973b00347`, sumber utama: `server.js`, `js/content_guard.js`, `js/restricted_access.js`, `js/admin_gateway.js`, `js/main.js`, `scripts/manual_index.py`, `scripts/bulk_index.py`, `scripts/incremental.py`, `scripts/admin_server.py`, `scripts/admin_credentials.py`, `scripts/maintenance.py`, `scripts/load_smoke.js`, `scripts/page_highlight.py`, `docs/ADMIN.md`, `docs/VPS-INSTALL.md`, `deploy/*.service` dan `deploy/*.timer`. Dokumen instalasi repository mengandung catatan versi lama; runbook ini mengikuti implementasi v0.7.4, bukan instruksi legacy yang masih menyebut raw PDF atau index tanpa checkpoint.

- Repo: https://github.com/multitek-indo/mekanik.multitekindo.com
- Commit baseline: https://github.com/multitek-indo/mekanik.multitekindo.com/commit/f47db6c227288590ab570570a2a34e0973b00347
- Log deployment pemilik 10 Desember 2026: v0.7.4, Node 35 pass, Python 42 pass, dua service active.
- Node.js resmi: https://nodejs.org/en/download
- Cloudflare Tunnel: https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/
- SQLite backup: https://sqlite.org/backup.html

### Checklist final instalasi/migrasi
- [ ] Commit target cocok, 77/77 tes baseline lulus (atau jumlah sesuai versi lebih baru).
- [ ] Mount aktif dan storage cukup; semua PDF sumber SHA sesuai; root PDF tidak writable oleh service.
- [ ] Port 8080/8081 loopback, tidak ada direktori privat yang dapat diakses dari internet.
- [ ] Database live/stage/work yang dipindah lolos quick_check, signature dan manifest terverifikasi; count konsisten.
- [ ] Admin Access dan Basic auth berhasil; anonymous admin ditolak; credential privat disimpan dengan aman.
- [ ] Mode keyword sesuai, tidak ada dokumen sensitif terbuka tanpa sengaja; guest dan member diuji.
- [ ] PDF viewer, watermark, highlight, search, cover, mobile/desktop berfungsi.
- [ ] Direct WhatsApp, website dan YouTube berfungsi; analytics dan sitemap diperiksa.
- [ ] Timers scan, backup, incremental terpasang; backup off-site dan restore diuji.
- [ ] Load smoke 100 pengguna lokal berhasil; uji koleksi penuh dan akses publik terkontrol.
- [ ] Server lama masih tersedia untuk rollback sampai sign-off.

### Batasan dan keputusan runbook
Template unit hub adalah rancangan sesuai arsitektur, bukan salinan unit aktual yang ada di VPS; gunakan unit lama bila tersedia. Helper rebind merupakan alat pendamping baru yang diuji dengan fixture lokal (termasuk penolakan SHA berbeda), belum dijalankan pada database asli. Prosedur migrasi memerlukan maintenance window, akses SSH/console dan kredensial Cloudflare yang sah. Jenis filesystem, cara mount, UID/GID, tunnel, status indexing, dan kapasitas target harus diverifikasi langsung. Publikasi dokumentasi dan helper ini tidak mengubah aplikasi runtime, server, database, atau Cloudflare. Dokumen ini tidak menggantikan penilaian hak publikasi manual milik produsen.
