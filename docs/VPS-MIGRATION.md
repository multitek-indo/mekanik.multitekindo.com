# Migrasi VPS dan Disaster Recovery — v1.0.0

> **Referensi historis.** Untuk baseline V6.2 gunakan [panduan aktif](MIGRATION-CURRENT.md) dan [START-HERE](START-HERE.md). Jangan checkout SHA lama atau menjalankan urutan deployment lama tanpa mengikuti override panduan aktif.


Tujuan: memindahkan website, koleksi manual, hasil OCR, proteksi, akun dan konfigurasi tanpa OCR ulang yang tidak diperlukan. Prosedur ini dirancang dari source v1.0.0 dan pengalaman produksi; belum merupakan hasil simulasi cutover VPS baru. Pertahankan server lama dan backup independen sampai sign-off. Jangan migrasi sambil upgrade aplikasi.

## 1. Pilih skenario
- VM/disk utuh: backup dan restore VM melalui hypervisor/provider. External disk/mount mungkin tidak termasuk snapshot VM. Pastikan disk manual dan data ikut atau dicadangkan terpisah. Periksa signature PDF setelah boot.
- Copy file ke VPS/disk baru: inode dan device hampir pasti berubah. Gunakan rebind offline terhadap salinan SQLite, bukan sekadar menyalin DB.
- Server lama hilang: gunakan backup terakhir yang mencakup manifest, PDF, live DB, full stage, report dan state. Jika komponen tidak lengkap, jangan memaksa incremental atau publikasi; lakukan recovery sesuai bagian 8.

Tetapkan maintenance window dan otoritas cutover. Ukur ukuran koleksi, ruang target, laju transfer, perubahan sejak backup; RPO/RTO belum terukur. Target awal kapasitas mengikuti [instalasi](VPS-INSTALL.md), termasuk ruang ekstra untuk dua salinan indeks dan cache. Jangan membuat dua writer pada storage sama.

## 2. Inventaris server lama dan backup independen

Root; simpan di volume backup yang benar-benar berbeda, bukan disk sumber atau Git. Contoh B harus diganti dengan lokasi backup milik sendiri. Jangan menyalin isi output privat ke chat.

~~~bash
APP=/home/mekanik/mekanik.multitekindo.com
MOUNT=/home/office.multititekindo.com
MANUAL="$MOUNT/port3/MANUAL BOOK"
DATA="$MOUNT/mechanic-hub-data"
B=/path/to/independent-backup/mtk-cutover
# Pastikan lokasi B nyata, terenkripsi/berizin, cukup besar dan bukan mount sumber.
umask 077
mkdir -m 700 "$B"  # harus direktori baru
findmnt -T "$B"
findmnt -T "$MOUNT"
df -h "$B" "$MOUNT"
runuser -u mekanik -- git -C "$APP" rev-parse HEAD > "$B/commit.txt"
runuser -u mekanik -- git -C "$APP" status --porcelain > "$B/git-status.txt"
id mekanik > "$B/service-user.txt"
node --version > "$B/node-version.txt"
command -v node > "$B/node-path.txt"
python3 --version > "$B/python-version.txt"
dpkg-query -W > "$B/packages.txt"
findmnt -T "$MOUNT" > "$B/mount.txt"
lsblk -f > "$B/disks.txt"
systemctl list-timers --all > "$B/timers.txt"
systemctl cat multitek-mechanic-hub.service multitek-mechanic-admin.service > "$B/units.txt"
getfacl -p "$MOUNT" "$MOUNT/port3" "$MANUAL" "$DATA" > "$B/acl-top.txt"
~~~

Review git-status; backup perubahan lokal yang sah secara privat sebelum melanjutkan. Catat UID/GID mekanik, pemilik storage/ACL, tipe filesystem, UUID, node binary, route hostname dan Access team/AUD dari dashboard. Catat juga mode tunnel (token service atau locally managed). Jangan menjalankan systemctl cat cloudflared atau menyalin token ke dokumentasi publik; simpan kredensial dengan mekanisme secret/backup resmi milik organisasi. Tidak perlu mengubah SSH user atau firewall secara global.

Boleh pre-copy PDF melalui rsync -aHAX --numeric-ids ke staging dengan dry-run, tanpa --delete. Final copy tetap harus dilakukan setelah freeze. Jangan gunakan rsync terhadap DB aktif sebagai satu-satunya backup.

## 3. Freeze dan ambil snapshot konsisten

Selesaikan atau discard batch incremental melalui Admin Center sebelum maintenance. Jika publish_requested, selesaikan dan verifikasi dulu. Jangan discard pekerjaan yang masih diperlukan. Status akhir yang disarankan published/idle/discarded. Selesaikan full OCR sebelum migrasi bila memungkinkan. Jika harus memindah checkpoint, hentikan proses secara terkontrol dari tmux, bukan kill -9; simpan manifest dan command lengkap. Hentikan penambahan/ubah file dari aplikasi storage/Nextcloud dan recovery/download/import. Pastikan tidak ada operator lain menjalankan tindakan admin. Stop hanya timer Multitek, tunggu oneshot idle, lalu stop dua aplikasi:

~~~bash
systemctl stop multitek-mechanic-scan.timer \
 multitek-mechanic-backup.timer multitek-mechanic-incremental.timer
systemctl show multitek-mechanic-scan.service multitek-mechanic-backup.service \
 multitek-mechanic-incremental.service -p ActiveState -p SubState -p MainPID -p Result
pgrep -af '[b]ulk_index.py|[i]ncremental.py|[m]aintenance.py|[i]mport_recovery.py|[r]ecover_jack.py' || true
~~~

Lanjut hanya bila semua writer selesai; status inactive untuk oneshot normal, PID 0. Verifikasi job JSON. Setelah itu:
~~~bash
systemctl stop multitek-mechanic-admin.service multitek-mechanic-hub.service
find "$DATA/database" /var/lib/multitek-mechanic-analytics \
 -maxdepth 1 -type f \( -name '*-wal' -o -name '*-shm' -o -name '*-journal' \) -ls
~~~

Jangan hentikan cloudflared bersama jika melayani aplikasi lain. Gunakan maintenance route/edge yang sesuai. Jangan hapus sidecar WAL/SHM/journal. Jika ada sidecar, simpan set lengkap sebagai bukti; untuk DB yang tidak memiliki writer buat snapshot SQLite .backup ke file baru, quick_check, gunakan salinan bersih. Jika recovery/hot journal tidak dapat diselesaikan dengan aman, isolasi dan periksa salinan, bukan database tunggal. Periksa semua DB, termasuk analytics. Rekonsiliasi checkpoint sebelum lanjut.

Daftar data WAJIB:
- Seluruh manual asli yang disetujui + duplikat ledger dan kandidat baru; pertahankan path relatif, ACL, nama Unicode.
- Seluruh DATA privat: live, full stage, full report, manifest, ledger, state job, scan, policy, akun teknisi, review dan lead legacy, backup dan log. Cache sementara tidak wajib.
- Config env dan unit/drop-in, admin hash, analytics, root helpers dan snapshot konfigurasi. Recovery JACK/JUKI bukan bagian DATA; simpan terpisah.
- Cloudflare route, Access policy dan kredensial organisasi melalui backup rahasia terpisah; fstab/OS/network/SSH dan VM disk melalui mekanisme infrastruktur yang sesuai.

Buat snapshot config (setelah audit permission), arsipkan seluruh data yang dibekukan. Perintah berikut mengasumsikan tidak ada sidecar bermasalah; jika ada, tangani dahulu. Jangan tar saat writer aktif.

~~~bash
(
set -euo pipefail
umask 077
mountpoint -q "$MOUNT"
test -d "$B"
python3 -I /usr/local/sbin/multitek-config-recovery backup
sqlite3 -readonly "$DATA/database/manuals.sqlite" 'PRAGMA quick_check;' | grep -qx ok
sqlite3 -readonly -header -column "$DATA/database/manuals.sqlite" \
 'SELECT count(*) AS documents,sum(pages) AS pages,sum(missing) AS missing_pages FROM docs;' > "$B/live-totals.txt"
tar --acls --xattrs --numeric-owner -cpf "$B/data.tar" \
 --exclude='mechanic-hub-data/cache/*' -C "$MOUNT" mechanic-hub-data
tar --acls --xattrs --numeric-owner -cpf "$B/manuals.tar" -C "$MOUNT" 'port3/MANUAL BOOK'
mkdir -m 700 "$B/config"
cp -a --parents /etc/multitek-mechanic-hub.env /etc/multitek-mechanic-admin.env \
 /etc/systemd/system/multitek-mechanic-* \
 /var/lib/multitek-mechanic-admin \
 /usr/local/sbin/multitek-copy-recovery /usr/local/sbin/multitek-config-recovery \
 /var/backups/multitek-mechanic-config "$B/config/"
if [ -d /var/lib/multitek-mechanic-analytics ]; then
 cp -a --parents /var/lib/multitek-mechanic-analytics "$B/config/"
fi
tar --acls --xattrs --numeric-owner -cpf "$B/config.tar" -C "$B/config" .
if [ -d "$MOUNT/httrack-recovery" ]; then
 tar --acls --xattrs --numeric-owner -cpf "$B/recovery.tar" -C "$MOUNT" httrack-recovery
fi
(cd "$B"; sha256sum ./*.tar > ARCHIVES.sha256; sha256sum -c ARCHIVES.sha256)
)
~~~

Bisa menggunakan rsync -aHAX --numeric-ids --dry-run untuk memeriksa transfer besar sebelum run aktual; tanpa --delete. Transfer arsip, checksum, inventaris dan backup privat melalui storage terenkripsi atau SSH/VPN berizin. Hash membuktikan integritas transfer, bukan kerahasiaan. Jangan mengekspos backup melalui web. Simpan satu salinan independen yang tidak akan disentuh prosedur restore. Jika B terletak pada disk yang sama, itu bukan disaster recovery.

## 4. Persiapkan target offline

Pasang dependency dan mount sesuai [VPS-INSTALL](VPS-INSTALL.md) Bab 1–2, path sama. Pada Bab 2 hanya siapkan mount dan user; tunda pembuatan DATA/MANUAL sampai archive dipulihkan. Jangan menjalankan bab fresh inventory/OCR, unit/env fresh, atau bootstrap password baru pada migrasi. Samakan UID/GID jika tersedia dan tidak bentrok akun; jangan ubah UID user lain untuk memaksa. Clone commit tepat dari commit.txt menggunakan akun mekanik; buat branch deployment lokal. Jalankan regression test. Pastikan semua unit/timer target belum aktif, target belum diroute publik.

~~~bash
# root di VPS baru, variabel berikut sesuai lokasi salinan backup target
APP=/home/mekanik/mekanik.multitekindo.com
MOUNT=/home/office.multititekindo.com
MANUAL="$MOUNT/port3/MANUAL BOOK"
DATA="$MOUNT/mechanic-hub-data"
B=/path/to/transferred-bundle
(cd "$B" && sha256sum -c ARCHIVES.sha256)
mountpoint -q "$MOUNT" || exit 1
test ! -e "$DATA" && test ! -e "$MANUAL" || { echo "STOP: target tidak kosong; restore ke staging"; exit 1; }
tar -tf "$B/data.tar" | head -30
tar -tf "$B/manuals.tar" | head -30
# hanya setelah review daftar archive milik sendiri; jangan ekstrak archive asing
tar --acls --xattrs --numeric-owner -xpf "$B/data.tar" -C "$MOUNT"
tar --acls --xattrs --numeric-owner -xpf "$B/manuals.tar" -C "$MOUNT"
if [ -f "$B/recovery.tar" ]; then
 test ! -e "$MOUNT/httrack-recovery" || exit 1
 tar --acls --xattrs --numeric-owner -xpf "$B/recovery.tar" -C "$MOUNT"
fi
~~~

Apabila persiapan sudah membuat direktori kosong, jangan menghapusnya sembarangan; periksa kosong dan gunakan staging untuk restore. Samakan ownership hanya untuk data aplikasi yang dipindahkan, dengan audit UID/GID/ACL. Jangan chown -R seluruh mount atau PDF asli. Jika UID/GID berbeda, remap hanya ownership dan ACL milik akun lama yang memang bagian layanan; pastikan hak pemilik storage tidak berubah. Recreate DATA/cache jika kosong dan set owner mekanik mode 0700. Simpan hash admin dan akun lama; jangan reset password hanya karena pindah server.

Ekstrak config.tar ke staging root-only, bukan langsung ke /. Bandingkan setiap unit, env, drop-in dan file state dengan target. Pulihkan file Multitek secara selektif dengan owner/mode asli yang sesuai target. Root:root 0644 unit dan 0755 drop-in dir, env hub root:mekanik 0640, admin root:root 0600. Admin state/analytics mekanik mode 0700 dir dan file privat 0600. Pastikan path binary Node/Python cocok. Instal helper dari Git blob pin sesuai [VPS-INSTALL](VPS-INSTALL.md), bukan menjalankan source mutable sebagai root. Jika UID/GID berubah, konfigurasi snapshots lama memiliki group numerik lama; jangan restore file lama secara buta. Ambil snapshot baru setelah konfigurasi target benar. Jangan menyalin fstab/SSH/firewall/cloudflared seluruhnya ke target.

### Contoh restore konfigurasi selektif (root di target kosong)

Ekstrak hanya archive milik sendiri yang checksum-nya telah diverifikasi, ke staging baru. Jangan restore seluruh archive langsung ke /. Tinjau daftar nama, tipe, ownership, mode, isi env dan unit secara privat sebelum install. Jika target sudah mempunyai konfigurasi, backup dan bandingkan terlebih dahulu.

~~~bash
C=$(mktemp -d /root/mtk-config-stage.XXXXXX)
chmod 0700 "$C"
tar --acls --xattrs --numeric-owner -xpf "$B/config.tar" -C "$C"
# Daftar nama/mode saja, jangan cat environment berisi rahasia.
find "$C/etc" "$C/var/lib" -type f -printf '%m %u:%g %p\n'
# Konfirmasi unit/ExecStart, path, ACL, secret dan port sebelum lanjut.
~~~

Setelah review, target benar-benar offline, dan destination belum ada, salin unit dan env yang sesuai. Script ini hanya untuk fresh destination; jika file sudah ada, berhenti dan lakukan merge konfigurasi manual. C harus menunjuk direktori staging di atas.

~~~bash
(
set -euo pipefail
test "$(id -u)" = 0
test -d "$C/etc/systemd/system"
for n in hub.service admin.service incremental.service incremental.timer scan.service scan.timer backup.service backup.timer; do
 S="$C/etc/systemd/system/multitek-mechanic-$n"
 D="/etc/systemd/system/multitek-mechanic-$n"
 test -f "$S" && test ! -L "$S"
 test ! -e "$D" && test ! -L "$D"
done
for name in hub admin; do
 S="$C/etc/multitek-mechanic-$name.env"
 D="/etc/multitek-mechanic-$name.env"
 test -f "$S" && test ! -L "$S"
 test ! -e "$D" && test ! -L "$D"
done
for n in hub.service admin.service incremental.service incremental.timer scan.service scan.timer backup.service backup.timer; do
 S="$C/etc/systemd/system/multitek-mechanic-$n"
 D="/etc/systemd/system/multitek-mechanic-$n"
 # Pastikan seluruh file/drop-in telah direview sebelum menyalin.
 install -o root -g root -m 0644 "$S" "$D"
 if [ -d "$S.d" ]; then
  test ! -L "$S.d"
  test ! -e "$D.d" && test ! -L "$D.d"
  install -d -o root -g root -m 0755 "$D.d"
  for f in "$S.d/"*.conf; do
   [ -e "$f" ] || continue
   test -f "$f" && test ! -L "$f"
   install -o root -g root -m 0644 "$f" "$D.d/"
  done
 fi
done
install -o root -g mekanik -m 0640 "$C/etc/multitek-mechanic-hub.env" /etc/multitek-mechanic-hub.env
install -o root -g root -m 0600 "$C/etc/multitek-mechanic-admin.env" /etc/multitek-mechanic-admin.env
P="$C/var/lib/multitek-mechanic-admin/password.json"
test -f "$P" && test ! -L "$P"
test ! -e /var/lib/multitek-mechanic-admin/password.json
install -d -o mekanik -g mekanik -m 0700 /var/lib/multitek-mechanic-admin
install -o mekanik -g mekanik -m 0600 "$P" /var/lib/multitek-mechanic-admin/password.json
systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/multitek-mechanic-*.service /etc/systemd/system/multitek-mechanic-*.timer
)
~~~

Jika backup belum mempunyai hash admin, jangan menganggap password lama masih tersedia: pulihkan dari backup sah atau jalankan prosedur recovery Basic admin setelah target offline siap. Jangan restore analytics SQLite mentah bila terdapat sidecar: buat snapshot bersih terverifikasi terlebih dahulu. Untuk analytics bersih dan target kosong, install dir 0700 dan events.sqlite 0600 milik mekanik, periksa quick_check. Root helper dipasang dari commit terpin sesuai bab instalasi. Simpan config snapshot lama sebagai archive privat; buat snapshot baru di target setelah UID/GID, env dan permission benar. Jangan start layanan sampai database live dan full stage lolos langkah berikut.

## 5. Rebind signature PDF — langkah penting

Resolver memeriksa bytes, mtime nanoseconds, device dan inode dari docs. bulk_done dan incremental_done juga menyimpan signature; bulk_meta menyimpan root/dev/inode dan fingerprint manifest. Copy file mempertahankan byte tetapi biasanya mengubah inode. Memaksa SQL UPDATE tanpa hash dapat merusak integritas dan proteksi.

Helper scripts/mtk_rebind_index.py pada stable tree membuat OUTPUT baru, memverifikasi SHA setiap path yang diacu oleh DB dan approval/ledger, lalu menyesuaikan metadata signature tanpa mengubah isi FTS/ID/SHA. Ia tidak menjalankan OCR. Tidak mengubah manifest, PDF, input DB atau job JSON. Full stage juga wajib direbind bila identitas berubah; jika hanya live direbind, incremental/restore dapat menolak baseline. Helper lama belum diuji pada koleksi nyata; review output dan gunakan validator tambahan. Jangan rebind backup massal; simpan asli, rebind salinan saat diperlukan.

Saat semua writer target mati dan sumber beku, jalankan:
~~~bash
runuser -u mekanik -- bash -s <<'BASH'
set -euo pipefail
umask 077
cd /home/mekanik/mekanik.multitekindo.com
DATA=/home/office.multititekindo.com/mechanic-hub-data
ROOT="/home/office.multititekindo.com/port3/MANUAL BOOK"
MANIFEST="$DATA/inventory/full-approved.json"
OUT="$DATA/rebound-$(date +%Y%m%d-%H%M%S)"
mkdir -m 700 "$OUT"
for n in manuals.sqlite full-ocr-stage.sqlite; do
    test -f "$DATA/database/$n"
    nice -n 19 ionice -c 3 python3 scripts/mtk_rebind_index.py \
      --input "$DATA/database/$n" --output "$OUT/$n" --root "$ROOT" --manifest "$MANIFEST"
    test "$(sqlite3 -readonly "$OUT/$n" 'PRAGMA quick_check;')" = ok
    sqlite3 -readonly -header -column "$OUT/$n" \
      'SELECT count(*) AS documents,sum(pages) AS pages,sum(missing) AS missing FROM docs;'
done
echo "REBOUND_OUTPUT=$OUT"
BASH
~~~

Compare counts and check manifest fingerprint unchanged. If any SHA mismatch, stop; find correct source version from backup. No bypass. For VM/disk move with unchanged identity, rebind may be unnecessary but validation required. For checkpoint not finished use original matching manifest/config; rebind checkpoint only on separate copy after review, never promote incomplete stage. A missing full stage can block ready_base; do not fake report or ledger. If original full stage is lost, recover matching stage and report, or plan a controlled rebuild with exact manifest and preserve incremental ledger. Rebuilding only initial manifest loses subsequent docs if used as live.

Before promoting output, validate both with production backup validator (read-only):
~~~bash
# substitute verified output path; run as mekanik
runuser -u mekanik -- bash -s -- /path/to/rebound-directory <<'BASH'
set -e
cd /home/mekanik/mekanik.multitekindo.com
python3 - "$1" <<'PY'
from pathlib import Path
import sys
sys.path.insert(0,"scripts")
import admin_server as a, backup_recovery as b
root=Path("/home/office.multititekindo.com/port3/MANUAL BOOK").resolve()
manifest=Path("/home/office.multititekindo.com/mechanic-hub-data/inventory/full-approved.json")
approved, fingerprint=a.manifest_info(manifest)
for n in ("manuals.sqlite","full-ocr-stage.sqlite"):
    print(n,b.validate(Path(sys.argv[1])/n,root,approved,fingerprint))
PY
BASH
~~~

Promotion only after validation and target offline: keep original input DBs in independent backup plus a private local before-rebind directory. Copy verified output to temp files on target database filesystem, set owner mekanik mode 0600, fsync files and atomic rename individually. The two renames are not a cross-file transaction; keep services OFF until both validated; if any fails restore both from pre-rebind copies. Example after substituting correct OUT:
~~~bash
(
set -euo pipefail
OUT=/path/to/rebound-directory
SAVE="$DATA/before-rebind-$(date +%Y%m%d-%H%M%S)"
install -d -o mekanik -g mekanik -m 0700 "$SAVE"
for n in manuals.sqlite full-ocr-stage.sqlite; do
 for suffix in -wal -shm -journal; do
  test ! -e "$DATA/database/$n$suffix" || exit 1
 done
 test "$(sqlite3 -readonly "$OUT/$n" 'PRAGMA quick_check;')" = ok
 cp -a "$DATA/database/$n" "$SAVE/$n"
done
for n in manuals.sqlite full-ocr-stage.sqlite; do
 TMP=$(mktemp "$DATA/database/.rebind-install-XXXXXX")
 install -o mekanik -g mekanik -m 0600 "$OUT/$n" "$TMP"
 test "$(sqlite3 -readonly "$TMP" 'PRAGMA quick_check;')" = ok
 sync -f "$TMP"
 mv -T -- "$TMP" "$DATA/database/$n"
 sync -f "$DATA/database"
done
)
~~~

Never rewrite pending job base_signature/stage_signature. Terminal published/idle/discarded can remain as history. If migrated nonterminal job, preserve job/stage privately and resolve through approved discard/reapproval on target; do not edit JSON to force publication. Re-run maintenance scan after rebind. Keep full report and original approval unchanged. If current state is uncertain, stop before starting timer.

## 6. Start and cutover

1. Verify permissions and mount, daemon-reload, systemd-analyze verify. Start hub and admin only, no timers yet. Test 127.0.0.1:8080 (200), :8081 (401 unauthenticated), SQLite quick_check, totals matching source.
2. Validate original live docs, sample search/reader, protected access, admin login, account rights. If policy missing or unclassified, keep route private; restore correct current policy and classify explicitly. Do not disable protection.
3. Prepare target cloudflared connector and Access route. Use separate controlled testing route or local SSH; public login origin requires canonical HTTPS hostname, so final browser verification occurs at controlled cutover. Do not start a second origin with different DB under same tunnel load balancing.
4. Freeze source, switch only related hostname/connector to target. If tunnel serves other apps, don't stop entire tunnel. Check local then public HTTP/Access. Keep source offline for rollback. Verify eight acceptance tests, run fresh scan, enable three timers, make new config snapshot and independent backup.
5. Record actual cutover timestamp, commit, counts, resource metrics, log errors and ownership. No retirement of old host until backup restore rehearsal and sign-off.

## 7. Rollback cutover

Stop new writes/approvals/accounts on target, stop timers and wait for workers idle. Record any changes since cutover; reconcile before rollback (new documents/accounts might otherwise be lost). Stop target hub/admin, route hostname back to known-good source, restart old services and timers after checks. Do not run both writers against shared data. Confirm public HTTP and protected paths. If rollback is after a source file change, don't restore a DB that no longer matches PDF signatures. Keep both copies and diagnose.

## 8. Disaster recovery if old server unavailable

Use independent verified bundle; determine last known-good snapshot and data loss window. Daily backup is per-file consistency, not cross-file or whole-VM transaction. Local backup may share failed disk. For missing/corrupt live DB, never run destructive .recover on only copy; archive DB and sidecars, inspect duplicate. Use compatible backup and validate all indexed source signatures; if new disk, rebind offline as above. Admin UI restore requires healthy live backup and same-source signature, so cannot repair missing/corrupt live directly. Offline technician may restore selected DB only after freeze, verify, preserve current access/account policy and source compatibility. Reclassify unknown docs under current protection before opening public route; restoring historical passwords/accounts may undo revocation, require explicit review. If only PDFs survive, full OCR rebuild and fresh approvals are last resort; recover prior technical review/account/ledger where available. Don't expose unreviewed PDFs. Document what is lost and rebuild incrementally.
