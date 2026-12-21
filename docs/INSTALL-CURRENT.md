# Instalasi baru — operational baseline v6.7.0

> **Acuan rilis: v6.7.0 (Multilingual V1), 13 Desember 2026.** Runtime multilingual telah diterapkan pada commit `5260b92afe8d2af09f3d01922985df704dfdf5b2` (PR #28); sinkronisasi v6.7.0 hanya label, entri terjemahan versi, metadata package dan dokumentasi. Verifikasi SHA deploy dan tag sebelum instalasi. GitHub `main` adalah acuan kode; konfigurasi dan data privat tetap di host. Bagian prosedur lama bersifat kumulatif/historis dan wajib direview terhadap target sebelum digunakan; jangan jalankan ulang pada produksi yang sudah berjalan.

Baca [START-HERE](START-HERE.md). Ini urutan instalasi **kumulatif**, bukan mengulang upgrade rev.1 sampai V6.2. Untuk migrasi jangan ikuti fresh inventory atau password bootstrap; lihat [MIGRATION-CURRENT](MIGRATION-CURRENT.md). Fresh install belum diuji end-to-end pada host kosong.

## 1. Host dan mount
Ikuti bagian 1–2 [panduan baseline](VPS-INSTALL.md) untuk OS, Node >=22 dengan node:sqlite, Python/SQLite FTS5, Pillow, Poppler, Tesseract eng/ind/chi_sim/chi_tra/jpn, font, UID/GID mekanik, storage/ACL. Abaikan SHA lama pada panduan itu. Target 8 GiB RAM atau lebih, disk untuk koleksi, stage, archive, backup, cache, reserve. Jangan format disk yang berisi data. Path tetap sesuai START-HERE. Tambahkan qpdf, mupdf-tools, python3-venv, httrack, wget, aria2 pada host baru (paket resmi distro). Periksa versi dan ketersediaan; jangan downgrade OS atau disable sandbox untuk kompatibilitas.
 
## 2. Checkout satu baseline
Root hanya untuk OS dan pemasangan root-owned file. Git dijalankan sebagai mekanik.
~~~bash
APP=/home/mekanik/mekanik.multitekindo.com
MOUNT=/home/office.multititekindo.com
REV="${MTK_RELEASE_SHA:?Set exact reviewed release commit from release notes}"
mountpoint -q "$MOUNT" || exit 1
test ! -e "$APP" || exit 1
runuser -u mekanik -- git clone https://github.com/multitek-indo/mekanik.multitekindo.com.git "$APP"
runuser -u mekanik -- git -C "$APP" switch --detach "$REV"
runuser -u mekanik -- git -C "$APP" switch -c deployment-reviewed
test "$(runuser -u mekanik -- git -C "$APP" rev-parse HEAD)" = "$REV"
~~~
MTK_RELEASE_SHA harus diisi SHA lengkap yang telah direview dan diverifikasi terhadap release notes; jangan menggunakan SHA lama atau menebak tag. Fresh install memerlukan QA lengkap pada target. Jangan gunakan branch feature. Jangan git pull tanpa pemeriksaan commit.

## 3. Konfigurasi aplikasi, initial index dan access
Gunakan bagian 4–6 [VPS-INSTALL](VPS-INSTALL.md) untuk env hub/admin, template unit hub, unit scan/incremental/backup/admin, cache/analytics, inisialisasi DB/manifest, initial full OCR, initial approval dan publikasi manual **sebelum mengaktifkan auto-index**, serta uji local HTTP/Basic dan Cloudflare Access. Jangan aktifkan timer pada akhir langkah lama hingga langkah 6 di bawah. Jangan expose port 8080/8081. Review ACL (mekanik hanya baca manual; database/cache writable). Jangan menyalin credential dari Git. Tidak ada source hub unit aktual di repo; template harus dicek untuk Node binary dan drop-in target. Jika jobs/donation diperlukan, siapkan [JOBS-DONATION](JOBS-DONATION.md) job DB dan drop-in sebelum final start. Jangan langsung expose hostname sampai policy/access lulus.

## 4. Install root helper dan dependency downloader
Helper root admin_copy_recovery.py dan config_recovery.py mempunyai blob SHA yang sama seperti panduan baseline bagian 7; gunakan REV saat ini menggantikan SHA lama dan verifikasi hash yang tercatat. multitek-index-status dan ACL service lokal tidak disediakan sebagai installer; gunakan read-only command OPERATIONS-CURRENT atau pulihkan helper yang sudah diaudit dari backup. Jangan menjalankan script checkout writable sebagai root. Untuk script deploy root, ambil git object dari REV yang telah direview ke temporary root-owned file lalu bash -n dan jalankan.

~~~bash
# root; setelah langkah 2–3, ulangi deklarasi bila shell baru
APP=/home/mekanik/mekanik.multitekindo.com
REV="${MTK_RELEASE_SHA:?Set exact reviewed release commit from release notes}"
(
set -Eeuo pipefail
umask 077
for u in mtk-docworker mtk-download-adapter; do
 id "$u" >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin "$u"
done
TMP=$(mktemp -d /run/mtk-install-XXXXXX)
trap 'rm -rf -- "$TMP"' EXIT
for f in install-download-adapters.sh qa-bulk-download.sh install-playwright-userns-profile.sh; do
 runuser -u mekanik -- git -C "$APP" show "$REV:deploy/$f" > "$TMP/$f"
 bash -n "$TMP/$f"
done
bash "$TMP/install-download-adapters.sh"
# Review actual versions: baseline Scrapy 2.20.0, Parsel 1.12.1, Playwright 1.66.0.
# Installer uses supported version ranges, not a fully locked dependency graph.
# If AppArmor blocks Chromium userns, inspect journal and exact executable,
# then use reviewed install-playwright-userns-profile.sh with that path.
# Do not pass --no-sandbox or change global sysctl.
bash "$TMP/qa-bulk-download.sh" "$REV"
)
~~~
If real adapter QA fails due to AppArmor, see [BULK-DOWNLOAD](BULK-DOWNLOAD.md) and exact path script. Re-run QA after correcting platform-specific issue. Do not blindly reinstall dependencies on an existing server. Keep /opt/multitek-download-adapters/requirements-installed.txt in private inventory. QA must pass on target before activation.

## 5. Document pipeline setup (fresh only)
Installer needs mount, live baseline, lock files .incremental.lock and .bulk-index.lock in DATA/database. Full OCR creates bulk lock; incremental worker normally creates incremental lock. With all workers idle and database dir trusted, create missing lock as mekanik, never delete existing lock. Verify path/ownership first. Create fresh root config before installing: default example enables historical HIKARI import and registered source. A new empty installation must disable those until operator has independently authorized and staged matching data. Suggested safe fresh config: {"schema":1,"quarantine_failed":false,"import_hikari_audit":false,"sources":[],"redownload":{}}. Install root:root 0600 at /etc/multitek-document-pipeline.json **only if absent**. Review example download profiles; do not overwrite existing config.

~~~bash
(
set -Eeuo pipefail
umask 077
APP=/home/mekanik/mekanik.multitekindo.com
REV="${MTK_RELEASE_SHA:?Set exact reviewed release commit from release notes}"
DB=/home/office.multititekindo.com/mechanic-hub-data/database
mountpoint -q /home/office.multititekindo.com
test -f "$DB/manuals.sqlite"
for f in .incremental.lock .bulk-index.lock; do
 test ! -L "$DB/$f"
 if [ ! -e "$DB/$f" ]; then
   runuser -u mekanik -- touch "$DB/$f"
 fi
 test -f "$DB/$f"
done
test -f /etc/multitek-document-pipeline.json
TMP=$(mktemp /run/mtk-install-pipeline-XXXXXX)
trap 'rm -f "$TMP"' EXIT
runuser -u mekanik -- git -C "$APP" show "$REV:deploy/install-document-pipeline.sh" > "$TMP"
bash -n "$TMP"
bash "$TMP" "$REV"
)
~~~
Installer installs all seven reviewed root modules, config if absent, admin drop-in, timer/service, private vault/control/report paths, and reloads systemd; does not start services. Validate profile config and permission. Keep network policy unchanged.

## 6. Auto Index and final start
After baseline published and access reviewed, apply MTK_AUTO_INDEX=1 admin drop-in and 5-minute scan timer drop-in from [AUTO-INDEX](AUTO-INDEX.md), with existing 30-document-pipeline.conf preserved. Verify systemd units. Restart hub/admin only in controlled window. Enable scan/incremental/backup/document-pipeline timers after successful local tests, not earlier.
~~~bash
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/multitek-mechanic-*.service /etc/systemd/system/multitek-mechanic-*.timer
systemctl enable --now multitek-mechanic-hub.service multitek-mechanic-admin.service
systemctl enable --now multitek-mechanic-scan.timer multitek-mechanic-incremental.timer multitek-mechanic-backup.timer multitek-mechanic-document-pipeline.timer
systemctl list-timers --all | grep multitek
~~~
If services were started for baseline approval in step 3, restart after drop-ins and before timer enable. Verify HTTP/access, status snapshot, fresh scan, incremental publication of one authorized test PDF, bulk job from known public source, archive/audit/approval with authorized fixture. See OPERATIONS-CURRENT. Create independent backup and record exact deployed commit, dependency versions, unit/ACL inventory. Do not claim fresh host acceptance until all gates passed.

## Opsi reader PDF multibahasa

Pada instalasi yang sudah berjalan, ikuti [panduan khusus reader](PDF-READER-V2.md#instalasi-operator-dari-github). Gunakan checkout yang sama dengan hub dan admin. Bangun operator dengan akun mekanik dari objek Git pada revisi yang diuji dan verifikasi checksum sebelum pemasangan sebagai root. Periksa `multitek-pdf paths` sebelum mengunduh model. Tidak perlu clone kedua, ZIP eksternal, direktori instalasi di /root atau pemasangan ulang pipeline. Gunakan main setelah merge untuk deployment normal. Trial PR hanya untuk uji terbatas dengan backup.
