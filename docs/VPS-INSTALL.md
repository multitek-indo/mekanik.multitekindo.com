# Instalasi VPS baru — v1.0.0

> **Referensi historis.** Untuk baseline V6.2 gunakan [panduan aktif](INSTALL-CURRENT.md) dan [START-HERE](START-HERE.md). Jangan checkout SHA lama atau menjalankan urutan deployment lama tanpa mengikuti override panduan aktif.


Gunakan dokumen ini untuk VPS kosong. Untuk memindahkan data lama, ikuti [migrasi](VPS-MIGRATION.md), jangan membuat manifest/index baru. Jalankan blok Bash satu per satu; root hanya untuk administrasi OS, aplikasi dan OCR sebagai mekanik. Semua contoh memakai path tetap di [runbook](MECHANIC-HUB-RUNBOOK.md). Jangan menyalin prompt terminal. Simpan kredensial di luar repo.

## 1. Persiapan

Rekomendasi awal: 4–10 vCPU, RAM 8 GiB atau lebih, SSD dan disk yang cukup untuk PDF, beberapa snapshot indeks, backup, OCR sementara dan cache 10 GiB di root filesystem. Baseline produksi 10 vCPU/7,2 GiB RAM dilaporkan sehat; bukan jaminan kapasitas pengunjung. Ubuntu/Debian yang masih didukung; akses console/SSH yang sah.

~~~bash
# root, ulangi deklarasi saat shell baru
APP=/home/mekanik/mekanik.multitekindo.com
MOUNT=/home/office.multititekindo.com
MANUAL="$MOUNT/port3/MANUAL BOOK"
DATA="$MOUNT/mechanic-hub-data"
DB="$DATA/database/manuals.sqlite"
REV=4e53af604749f9293909d312a304af583260a983
cat /etc/os-release
lsblk -f
findmnt
free -h
df -hT
timedatectl
apt-get update
apt-get install -y git curl ca-certificates openssl acl rsync tmux \
 sqlite3 python3 python3-pil fonts-dejavu-core poppler-utils \
 tesseract-ocr tesseract-ocr-eng tesseract-ocr-ind \
 tesseract-ocr-chi-sim tesseract-ocr-chi-tra tesseract-ocr-jpn
apt-cache policy nodejs npm
~~~

Pasang Node.js >=22 dan npm dari distro bila versi mencukupi, atau distribusi resmi Node yang didukung dengan checksum resmi. Jangan menjalankan installer acak/pip global atau menggunakan NVM interaktif untuk unit systemd. Pilih binary absolut yang akan digunakan di unit. Referensi: https://nodejs.org/en/download. Cek:

~~~bash
node --version; npm --version; command -v node
node -e 'const {DatabaseSync}=require("node:sqlite"); new DatabaseSync(":memory:").close()'
/usr/bin/python3 -c 'import sqlite3; from PIL import Image; c=sqlite3.connect(":memory:"); c.execute("CREATE VIRTUAL TABLE x USING fts5(body)"); c.close(); print("FTS5/Pillow OK")'
pdfinfo -v; pdftoppm -v; pdftotext -v
tesseract --list-langs
test -r /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf
~~~

Harus ada eng, ind, chi_sim, chi_tra, jpn. package.json tidak memerlukan dependency npm eksternal; tidak perlu npm install rutin.

## 2. Storage dan akses

Siapkan disk melalui provider/hypervisor. Tentukan UUID dan tipe filesystem nyata dengan lsblk -f. Buat mount point, isi /etc/fstab sesuai UUID yang telah diperiksa (contoh format: UUID=<UUID> /home/office.multititekindo.com ext4 defaults 0 2). Jangan mkfs disk berisi data, jangan memakai /dev/sdb1 secara membabi buta. Hanya edit entry mount yang terkait. SQLite perlu locking/atomic rename yang benar; ext4 lokal disarankan. Jangan gunakan share network tanpa validasi.

~~~bash
mkdir -p "$MOUNT"
# setelah entri fstab yang benar disimpan
mount "$MOUNT"
mountpoint -q "$MOUNT" || exit 1
findmnt -T "$MOUNT"
id mekanik || useradd --create-home --shell /bin/bash mekanik
install -d -o mekanik -g mekanik -m 0700 "$DATA"
for d in database inventory cache logs backup; do
    install -d -o mekanik -g mekanik -m 0700 "$DATA/$d"
done
# Khusus fresh install, buat direktori manual melalui admin storage jika belum ada.
test -d "$MANUAL" || mkdir -p "$MANUAL"
namei -l "$MANUAL"
getfacl -p "$MOUNT" "$MOUNT/port3" "$MANUAL"
~~~

Jika root manual berada di storage aplikasi lain, koordinasikan dengan admin storage/Nextcloud dan jangan edit file di balik aplikasi tanpa prosedur yang sah. Tinjau pemilik dan ACL sebelum memberi akses. Contoh untuk pohon manual yang memang diizinkan, bukan seluruh mount: traversal pada induk dan read/traverse manual yang disetujui. Jangan memberi akses folder SOFTWARE/private/firmware; jika pohon berisi data terbatas, terapkan ACL hanya ke subtree yang telah direview, jangan recursive seluruh manual. Simpan ACL lama ke backup privat. Contoh untuk direktori merek yang telah diperiksa:

~~~bash
setfacl -m u:mekanik:--x "$MOUNT" "$MOUNT/port3"
setfacl -m u:mekanik:r-x "$MANUAL"
# ganti dengan subtree yang disetujui dan audit isinya terlebih dahulu:
APPROVED_SUBTREE="$MANUAL/JACK"
# hanya setelah memastikan semua isinya boleh dibaca service:
# setfacl -R -m u:mekanik:r-X "$APPROVED_SUBTREE"
# find "$APPROVED_SUBTREE" -type d -exec setfacl -m d:u:mekanik:r-x {} +
runuser -u mekanik -- test -r "$MANUAL"
runuser -u mekanik -- test -w "$DATA/database"
runuser -u mekanik -- test ! -w "$MANUAL"
~~~

Periksa direktori dan satu PDF tiap subtree juga tidak writable oleh mekanik. ACL mask dapat mempengaruhi hak user lain; pastikan storage owner tetap dapat bekerja. Jangan chmod 777, chown -R seluruh mount, atau memberikan sudo kepada mekanik. Recovery source perlu izin baca/tulis terpisah, bukan write pada manual asli.

## 3. Checkout kode dan tes terisolasi

~~~bash
test ! -e "$APP" || exit 1
runuser -u mekanik -- git clone \
 https://github.com/multitek-indo/mekanik.multitekindo.com.git "$APP"
runuser -u mekanik -- git -C "$APP" switch --detach "$REV"
runuser -u mekanik -- git -C "$APP" switch -c deployment-v100
runuser -u mekanik -- bash -s <<'BASH'
set -e
cd /home/mekanik/mekanik.multitekindo.com
node -p 'require("./package.json").version'
node --check server.js
export MTK_PRERENDER_ENABLED=0
npm test
npm run test:index
BASH
~~~

Expected v1.0.0 dan 44 Node + 65 Python lulus (109), berdasarkan baseline stabil; jalankan tes pada mesin target. Branch lokal deployment bisa fast-forward ke commit rilis selanjutnya. Jika ingin main seperti VPS lama, gunakan branch main hanya setelah memastikan HEAD yang dituju tepat; jangan reset main paksa. Jangan ikut branch feature/pdf-replacement-manager.

## 4. Environment dan unit systemd

Fresh install saja. Migrasi: gunakan backup konfigurasi aktual. Contoh hub env tidak menyertakan credential Cloudflare dan membuka admin web hanya setelah Access siap. Buat dengan editor root atau blok berikut pada host kosong:

~~~bash
test ! -e /etc/multitek-mechanic-hub.env || exit 1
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
if [ ! -e /etc/multitek-mechanic-admin.env ]; then
    (umask 077; printf 'MTK_ADMIN_PASSWORD=%s\n' "$(openssl rand -hex 32)" \
      > /etc/multitek-mechanic-admin.env)
fi
chown root:root /etc/multitek-mechanic-admin.env
chmod 0600 /etc/multitek-mechanic-admin.env
~~~

Unit hub tidak tersedia dalam deploy repo. Ini template baru, bukan rekaman unit aktual. Pastikan ExecStart menunjuk binary Node yang sudah diuji. Jangan timpa unit jika sudah ada. Buat /etc/systemd/system/multitek-mechanic-hub.service dengan mode 0644 root:root:

~~~ini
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
ReadWritePaths=/home/office.multititekindo.com/mechanic-hub-data/cache
UMask=0077

[Install]
WantedBy=multi-user.target
~~~

Pasang tujuh unit/timer repo. Fresh target, pastikan tidak ada konfigurasi konflik; jika ada bandingkan dulu.

~~~bash
for n in admin.service incremental.service incremental.timer scan.service scan.timer backup.service backup.timer; do
    test ! -e "/etc/systemd/system/multitek-mechanic-$n" || exit 1
done
for n in admin.service incremental.service incremental.timer scan.service scan.timer backup.service backup.timer; do
    install -o root -g root -m 0644 "$APP/deploy/multitek-mechanic-$n" /etc/systemd/system/
done
D=/etc/systemd/system/multitek-mechanic-hub.service.d
install -d -o root -g root -m 0755 "$D"
install -d -o mekanik -g mekanik -m 0700 /var/lib/multitek-mechanic-analytics
umask 022
cat > "$D/performance.conf" <<'CONF'
[Service]
Environment=MTK_RENDER_WORKERS=6
Environment=MTK_RENDER_CACHE_MIB=256
CONF
cat > "$D/analytics.conf" <<'CONF'
[Service]
Environment=MTK_ANALYTICS_DB=/var/lib/multitek-mechanic-analytics/events.sqlite
ReadWritePaths=/var/lib/multitek-mechanic-analytics
CONF
cat > "$D/disk-cache.conf" <<'CONF'
[Service]
CacheDirectory=multitek-mechanic-render
CacheDirectoryMode=0700
Environment=MTK_RENDER_DISK_CACHE_DIR=/var/cache/multitek-mechanic-render
Environment=MTK_RENDER_DISK_CACHE_GIB=10
CONF
cat > "$D/90-prerender.conf" <<'CONF'
[Service]
Environment=MTK_PRERENDER_ENABLED=0
CONF
install -d -o root -g root -m 0755 /etc/systemd/system/multitek-mechanic-backup.timer.d
cat > /etc/systemd/system/multitek-mechanic-backup.timer.d/schedule.conf <<'CONF'
[Timer]
OnCalendar=
OnCalendar=*-*-* 02:30:00 Asia/Jakarta
CONF
chmod 0644 "$D"/*.conf /etc/systemd/system/multitek-mechanic-backup.timer.d/schedule.conf
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/multitek-mechanic-*.service \
 /etc/systemd/system/multitek-mechanic-*.timer
~~~

Pastikan /var/cache punya ruang cap 10 GiB + reserve (disarankan >2 GiB tambahan), jika tidak kurangi cap atau nonaktifkan cache dengan review. Fresh template merekonstruksi nilai performa yang diketahui; isi drop-in aktual harus disalin dari konfigurasi lama bila migrasi. Tahan timer sampai baseline siap. Jangan melemahkan sandbox untuk mengatasi permission.

## 5. Fresh library: index awal, bukan untuk migrasi

Siapkan data PDF yang sah. Buat live kosong dan inventory private sebagai mekanik:

~~~bash
runuser -u mekanik -- bash -s <<'BASH'
set -euo pipefail
umask 077
cd /home/mekanik/mekanik.multitekindo.com
export MTK_MANUAL_ROOT="/home/office.multititekindo.com/port3/MANUAL BOOK"
export MTK_DATA_ROOT="/home/office.multititekindo.com/mechanic-hub-data"
export MTK_INDEX_DB="$MTK_DATA_ROOT/database/manuals.sqlite"
test ! -e "$MTK_INDEX_DB"
test ! -e "$MTK_DATA_ROOT/inventory/full-approved.json"
python3 - <<'PY'
import os,sqlite3,sys
from contextlib import closing
sys.path.insert(0,"scripts")
import manual_index as m
with closing(sqlite3.connect(os.environ["MTK_INDEX_DB"])) as c:
    c.executescript(m.SCHEMA)
    c.commit()
PY
python3 scripts/manual_index.py inventory --output "$MTK_DATA_ROOT/inventory/full-approved.json"
BASH
~~~

Review inventory offline; approved=false default. Hanya set true pada dokumen yang sah dan sesuai, jangan mengubah SHA atau auto-approve. Simpan manifest final; jangan ubah setelah full OCR atau selama checkpoint. Invalid dan duplikat perlu ditinjau. Gunakan terminal tmux sebagai mekanik:

~~~bash
runuser -u mekanik -- tmux new -s mtk-ocr
# di dalam tmux:
cd /home/mekanik/mekanik.multitekindo.com
export MTK_MANUAL_ROOT="/home/office.multititekindo.com/port3/MANUAL BOOK"
export MTK_DATA_ROOT="/home/office.multititekindo.com/mechanic-hub-data"
export MTK_INDEX_DB="$MTK_DATA_ROOT/database/manuals.sqlite"
export OMP_THREAD_LIMIT=2
umask 077
set -o pipefail
nice -n 19 ionice -c 3 python3 scripts/bulk_index.py \
 --mount /home/office.multititekindo.com \
 --approval "$MTK_DATA_ROOT/inventory/full-approved.json" \
 --output "$MTK_DATA_ROOT/database/full-ocr-stage.sqlite" \
 --ocr --lang eng+ind+chi_sim+chi_tra+jpn \
 | tee "$MTK_DATA_ROOT/logs/full-index.json"
~~~

Detach Ctrl+B lalu D. Resume dengan command persis sama jika checkpoint masih kompatibel. Full report harus ready=true, failures=[] dan stage quick_check ok; jangan publish checkpoint. Pertahankan stage, report, manifest dan ledger setelah publikasi karena incremental memerlukannya. Full OCR baru tidak diperlukan untuk memulihkan koleksi lama yang memiliki indeks valid.

## 6. Start lokal, konfigurasi admin & tunnel

~~~bash
systemctl enable --now multitek-mechanic-hub.service multitek-mechanic-admin.service
systemctl is-active multitek-mechanic-hub.service multitek-mechanic-admin.service
ss -ltnp | grep -E ':(8080|8081)\b'
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/
curl -sS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8081/
~~~

Expected hub 200, admin 401 tanpa Basic. Kedua port hanya loopback. Dari komputer admin gunakan SSH forward:
~~~bash
ssh -N -L 127.0.0.1:8081:127.0.0.1:8081 USER@VPS_HOST
~~~
Buka http://127.0.0.1:8081/, username admin. Baca bootstrap privat sebagai root; ganti password via UI. Setelah login baru berhasil dan password.json tersedia, hapus hanya baris MTK_ADMIN_PASSWORD dari env admin, pertahankan file mode 600; restart admin saat idle. Hash admin tetap disimpan.

Admin: review stage dan proteksi keyword/manual/incomplete, klasifikasi sebelum mengonfirmasi publikasi awal. Jangan buka dokumen rahasia melalui mode OFF. Setelah live sesuai, aktifkan timers:
~~~bash
systemctl enable --now multitek-mechanic-scan.timer \
 multitek-mechanic-backup.timer multitek-mechanic-incremental.timer
systemctl list-timers --all | grep multitek
~~~

Cloudflare: instal cloudflared dari sumber resmi/dashboard organisasi. Jangan menaruh token tunnel pada Git, chat atau history. Published hostname mekanik.multitekindo.com -> http://127.0.0.1:8080 pada host yang sama. Jangan expose 8080/8081 melalui firewall. Pastikan DNS, HTTPS dan konektor sehat; jangan cache /api/* atau /admin*. Tidak perlu IP publik origin untuk tunnel. Jika Cloudflare menggunakan container, loopback container berbeda; sesuaikan jaringan dengan aman. Referensi https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/.

Hanya jika origin loopback dan akses langsung terbatas pada tunnel/local terpercaya, buat security.conf:
~~~ini
[Service]
Environment=MTK_TRUST_CF_IP=1
~~~
Admin publik opsional: Access Self-hosted untuk /admin dan /admin/*; Allow hanya administrator yang disetujui, tanpa Bypass. Edit env hub (jangan duplikasi): MTK_ADMIN_WEB=1, MTK_CF_TEAM_DOMAIN=https://YOURTEAM.cloudflareaccess.com, MTK_CF_ADMIN_AUD=YOUR_APPLICATION_AUD. Jangan menyalin placeholder tanpa menggantinya dari dashboard. Gateway memverifikasi JWT Access dan admin meminta Basic secara terpisah. daemon-reload/restart hub saat tidak ada admin action; jangan restart shared tunnel sembarangan. Uji guest dan incognito. Jika gagal set MTK_ADMIN_WEB=0 dan gunakan SSH fallback.

## 7. Pasang helper root yang dipin, bukan Python dari checkout writable

Review source dua helper terlebih dahulu. Instal dari commit stabil, bukan HEAD yang tidak diketahui:
~~~bash
(
set -euo pipefail
APP=/home/mekanik/mekanik.multitekindo.com
REV=4e53af604749f9293909d312a304af583260a983
TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT
for item in \
 'scripts/admin_copy_recovery.py|ce27b146a237eff0b4e672511043fde0ac19ed69|multitek-copy-recovery' \
 'scripts/config_recovery.py|5c6b37f4cbe5b3566540adda88583466abb8e6ba|multitek-config-recovery'
do
 IFS='|' read -r SOURCE HASH NAME <<< "$item"
 runuser -u mekanik -- git -C "$APP" show "$REV:$SOURCE" > "$TMP"
 test "$(git hash-object "$TMP")" = "$HASH"
 install -o root -g root -m 0750 "$TMP" "/usr/local/sbin/$NAME"
done
python3 -I /usr/local/sbin/multitek-config-recovery backup
python3 -I /usr/local/sbin/multitek-config-recovery list
)
~~~
Pastikan unit/dir root-owned dan tidak group/world-writable. Jika gagal lihat troubleshooting. Config snapshot tidak mencakup Cloudflare/hash admin/OS/data.

## 8. Sign-off
Jalankan final check dan delapan acceptance test di [operasi produksi](PRODUCTION-OPERATIONS.md). Pastikan backup off-site tersedia. Jangan publikasikan hostname baru sampai kontrol akses lulus. Instalasi baru dan pemulihan total belum dibuktikan pada VPS baru; gunakan panduan ini sebagai prosedur yang harus diuji di target, bukan jaminan.
