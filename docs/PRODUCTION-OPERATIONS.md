# Operasional produksi, backup dan maintenance — v1.0.0

> **Referensi historis.** Untuk baseline V6.2 gunakan [panduan aktif](OPERATIONS-CURRENT.md) dan [START-HERE](START-HERE.md). Jangan checkout SHA lama atau menjalankan urutan deployment lama tanpa mengikuti override panduan aktif.


> Mode otomatis baru (opt-in): ikuti [Auto Index rev.3](AUTO-INDEX.md) untuk retry, laporan gagal, timer 5 menit dan deployment. Langkah approval/publish manual di bawah hanya berlaku saat otomatisasi nonaktif.

Mulai dari [runbook utama](MECHANIC-HUB-RUNBOOK.md). Tidak ada kewajiban melakukan OCR full ulang atau restart VPS untuk pekerjaan rutin.

## 1. Pemeriksaan kesehatan (root, read-only)

~~~bash
DATA=/home/office.multititekindo.com/mechanic-hub-data
MOUNT=/home/office.multititekindo.com
APP=/home/mekanik/mekanik.multitekindo.com
mountpoint -q "$MOUNT" || { echo "STOP: mount tidak aktif"; exit 1; }
runuser -u mekanik -- git -C "$APP" rev-parse HEAD
runuser -u mekanik -- node -p "require('$APP/package.json').version"
systemctl is-active multitek-mechanic-hub.service \
 multitek-mechanic-admin.service multitek-mechanic-incremental.timer \
 multitek-mechanic-scan.timer multitek-mechanic-backup.timer cloudflared.service
systemctl list-timers --all | grep multitek
python3 - "$DATA/database/incremental-job.json" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1])
d=json.loads(p.read_text()) if p.is_file() else {"status":"idle"}
for k in ("status","completed","added","duplicates","pages","missing","error"):
    print(k+":",d.get(k,"-"))
print("total:",len(d.get("documents",[])))
PY
sqlite3 -readonly -header -column "$DATA/database/manuals.sqlite" \
 'SELECT count(*) AS documents,sum(pages) AS pages,sum(missing) AS missing_pages FROM docs;'
free -h; uptime; df -h / "$DATA"; df -i "$DATA"
du -sh "$DATA/backup"
find "$DATA/backup" -maxdepth 1 -type f -name 'manuals-*.sqlite' | wc -l
curl -fsS --max-time 15 -o /dev/null -w 'Public HTTP %{http_code}\n' https://mekanik.multitekindo.com/
~~~

Gunakan PRAGMA quick_check secara terkontrol, bukan setiap refresh, terutama jika ada OCR. Hasil yang diharapkan ok:
~~~bash
nice -n 19 ionice -c 3 sqlite3 -readonly "$DATA/database/manuals.sqlite" 'PRAGMA quick_check;'
~~~

6/6 active adalah status dua aplikasi, tiga timer, cloudflared; worker oneshot inactive normal ketika idle. MemAvailable lebih penting dari free. Load bukan persen CPU; bandingkan vCPU, CPU/iowait dan tren. Baseline 3.984/170.742/879 adalah snapshot tanggal 11 Desember, tidak dipaksakan sebagai target setiap hari.

## 2. Pengelolaan PDF harian
Admin Center https://mekanik.multitekindo.com/admin/:
1. Tambah file PDF yang disetujui ke lokasi merek/model. Tidak menimpa dokumen lama. Scan otomatis hourly+jitter; untuk scan segera (jika idle) systemctl start multitek-mechanic-scan.service.
2. Dokumen baru: pilih maksimal 20, review hak publikasi, konfirmasi proses. Worker memeriksa antrean setiap 2 menit setelah idle.
3. Setelah siap (ready), periksa jumlah dokumen, duplikat, halaman missing, hak akses dan kunci manual. Terbitkan satu konfirmasi menggunakan keyword aktif yang tersimpan; tidak perlu mengetik PUBLISH atau save keyword lagi.
4. publish_requested berarti permintaan diterima, belum terbit. Worker memvalidasi signature, klasifikasi dan stage, membuat safety backup lalu mengganti database secara atomik.
5. Jika diperlukan dan worker idle, systemctl start multitek-mechanic-incremental.service untuk memproses permintaan sekarang. Jangan restart/kill worker. Periksa status published dan live totals. Browser ditutup tidak menghentikan proses.

| Status | Makna |
|---|---|
| idle/published/discarded | Tidak ada batch yang perlu diterbitkan |
| queued | Antrean disetujui |
| building | OCR berlangsung pada staging |
| ready | Staging siap ditinjau |
| publish_requested | Penerbitan diminta |
| failed | Baca error; jangan ulang buta, gunakan discard/reapprove setelah diagnosis |

Dokumen tambahan dicatat di incremental_done. Full stage, initial full-approved.json, full-index.json dan bulk_done tetap dipertahankan. Jangan gunakan scripts/manual_index.py index langsung ke live; jangan mengganti initial manifest untuk menambah dokumen. File lama berubah/hilang tidak masuk append-only path.

## 3. Proteksi dan akun
Keyword disimpan server-side, ditampilkan kembali saat refresh. Perubahan keyword perlu tindakan Save yang eksplisit; kosong draft bukan OFF. Mode OFF adalah keputusan eksplisit dan menangguhkan kunci; jangan gunakan untuk diagnosis dokumen sensitif. Incomplete OCR dapat dikunci sesuai pengaturan, bukan berarti semua dokumen parsial salah. Unknown/unclassified ditahan ketika proteksi aktif. Kunci manual untuk dokumen sensitif yang tidak terdeteksi OCR; review judul, isi, brand/model, dan identitas revisi. Akun teknisi di menu Akun teknisi, berbeda dari Basic admin dan Cloudflare Access. Uji logout/revoke/guest. Jangan mengedit hash/password/account JSON secara manual.

Viewer memakai sesi anonim HttpOnly/Secure pada produksi, document grant dan watermark. Tidak ada raw PDF route. Caching tidak melewati access checks; tidak menjamin perlindungan absolut dari screenshot/scraping. OCR 99,49% berdasarkan flag missing, bukan akurasi hasil pencarian, bukan sertifikasi teknis. FTS/assistant mencari referensi sumber, bukan diagnosis otomatis.

## 4. Recovery JACK/JUKI dan import batch

JACK downloader menggunakan API resmi yang sudah ada pada implementasi dan tidak mengubah produksi. Jalankan sebagai mekanik, hak tulis hanya pada recovery folder. Pastikan tmux belum memiliki session aktif dengan nama sama. Contoh logging untuk monitoring Admin Center:
~~~bash
runuser -u mekanik -- tmux new -s recovery_jack
# di tmux mekanik:
cd /home/mekanik/mekanik.multitekindo.com
umask 077
set -o pipefail
nice -n 19 ionice -c 3 python3 -u scripts/recover_jack.py \
 | tee /home/office.multititekindo.com/httrack-recovery/JACK-api/run.log
~~~
Pastikan parent log tersedia dan writable. Archive run.log lama secara privat sebelum retry. --plan-only hanya discovery. Retry melewati file valid, tiga percobaan untuk error jaringan tertentu, stop 401/403/429; jangan bypass. .part bukan PDF siap. Log recovery-results.jsonl dan summary.json berada pada JACK-api. JUKI HTTrack terpisah; validasi PDF sebelum impor, jangan menyalin cache HTML/part sebagai PDF. Riwayat dua kegagalan terakhir belum diidentifikasi ulang; audit latest path dari log, bukan menebak nama.

Rencana import baru:
~~~bash
runuser -u mekanik -- bash -s <<'BASH'
set -euo pipefail
cd /home/mekanik/mekanik.multitekindo.com
export MTK_MANUAL_ROOT="/home/office.multititekindo.com/port3/MANUAL BOOK"
export MTK_DATA_ROOT="/home/office.multititekindo.com/mechanic-hub-data"
export MTK_INDEX_DB="$MTK_DATA_ROOT/database/manuals.sqlite"
PLAN="$MTK_DATA_ROOT/inventory/recovery-jack-$(date +%Y%m%d-%H%M%S).json"
nice -n 19 ionice -c 3 python3 scripts/import_recovery.py plan --brand JACK --output "$PLAN"
python3 - "$PLAN" <<'PY'
import json,sys
from collections import Counter
d=json.load(open(sys.argv[1]))
for x in d["documents"]:print(x["path"])
print("Selected:",len(d["documents"]),"Remaining:",d["remaining"])
print("Skipped:",dict(Counter(x["reason"] for x in d["skipped"])))
PY
sha256sum "$PLAN"
BASH
~~~
Untuk JUKI gunakan --brand JUKI dan filename recovery-juki-YYYYMMDD-HHMMSS.json. Review plan dan hak distribusi; hash plan adalah identitas persetujuan, bukan tanda tangan. Ketika batch sebelumnya terminal dan tidak ada writer:
~~~bash
# root: isi PLAN dan SHA sesuai hasil review, bukan placeholder
PLAN=/home/office.multititekindo.com/mechanic-hub-data/inventory/recovery-jack-YYYYMMDD-HHMMSS.json
SHA=REVIEWED_SHA256
(
set -euo pipefail
echo "$SHA  $PLAN" | sha256sum -c -
test "$(git hash-object /usr/local/sbin/multitek-copy-recovery)" = \
 ce27b146a237eff0b4e672511043fde0ac19ed69
nice -n 19 ionice -c 3 python3 -I /usr/local/sbin/multitek-copy-recovery --plan "$PLAN" --confirm-sha "$SHA"
runuser -u mekanik -- bash -s -- "$PLAN" "$SHA" <<'BASH'
set -euo pipefail
cd /home/mekanik/mekanik.multitekindo.com
export MTK_MANUAL_ROOT="/home/office.multititekindo.com/port3/MANUAL BOOK"
export MTK_DATA_ROOT="/home/office.multititekindo.com/mechanic-hub-data"
export MTK_INDEX_DB="$MTK_DATA_ROOT/database/manuals.sqlite"
nice -n 19 ionice -c 3 python3 scripts/import_recovery.py apply --plan "$1" --confirm-sha "$2" --queue
BASH
)
~~~
Root helper memerlukan parent folder yang sudah ada, tidak menimpa existing path atau reserved ledger, file baru root:mekanik 0640. Tidak mengubah ACL atau DB. Jika copy berhasil tetapi queue gagal, file tetap kandidat; scan/review dan approve di Admin Center, jangan copy ulang membabi buta. Jika duplicate same model regenerate plan. Batch ready tetap perlu publish terpisah. Empat file lama rusak dengan recovery valid (A4C, S3022BHE, MS-90A, C7) belum terindeks, replacement_required bukan izin overwrite. PR #4 eksperimen tidak termasuk release.

## 5. Backup, restore dan off-site

| Backup | Isi | Retensi |
|---|---|---|
| Manual + sebelum publikasi | manuals.sqlite | 5 file total |
| Scheduled daily (tanggal UTC) | index, review/lead bila ada, document-access dan member-accounts bila ada, manifest backup | 7 set |
| Config root helper | dua env, unit/timer/drop-in Multitek | 5 set |
| Off-site / VM | data lengkap termasuk PDF, manifest, stage, hash admin, analytics, secret tunnel secara terpisah | kebijakan organisasi |

Backup harian dijadwalkan 02:30 WIB bila schedule.conf sesuai, jitter sampai lima menit, Persistent=true; satu set per tanggal UTC, existing tidak ditimpa. Masing-masing file snapshot konsisten, bukan transaksi seluruh file. Reserve 2 GiB plus estimasi salinan; manual pool pruning hanya setelah snapshot terverifikasi, bukan saat deploy. Backup lokal tidak mencakup kehilangan disk. Analytics, PDF, admin hash, OS, tunnel tidak termasuk scheduled daily. Simpan backup independen sesuai [migrasi](VPS-MIGRATION.md).

Admin > Cadangan & pemulihan: pilih cadangan manual/harian, ketik PULIHKAN. Restore menolak batch/stage/lock aktif, DB/manifest/signature tidak cocok, policy hilang, disk tidak cukup. Membuat safety backup live, hanya mengganti index dan mereset job selesai. PDF, current keyword/manual lock dan akun tetap. Jika request timeout, cek hasil dan safety snapshot sebelum retry. Restore index lama bisa membuat dokumen tambahan tidak tampil; scan dan approve kembali. Jika live rusak/missing, lakukan recovery offline (UI membutuhkan live sehat). Tidak menguji restore produksi untuk sekadar QA.

Keyword historis: Perlindungan dokumen > Ubah kata kunci > Ambil kata kunci lama, pilih daily. Hanya draf, review dan save secara eksplisit. Tidak memulihkan akun atau keputusan akses lama.

Konfigurasi sebelum perubahan:
~~~bash
python3 -I /usr/local/sbin/multitek-config-recovery backup
python3 -I /usr/local/sbin/multitek-config-recovery list
# contoh, ganti ID dengan snapshot yang benar dan review isinya secara privat:
# python3 -I /usr/local/sbin/multitek-config-recovery restore --snapshot SNAPSHOT_ID --file hub-env --confirm RESTORE
~~~
Restore satu file menciptakan safety snapshot; helper tidak create parent dir, reload/restart, hapus file baru, atau restore seluruh VPS. Verifikasi UID/GID dan dependency target. Lakukan daemon-reload hanya jika unit berubah; restart service terkait saat idle jika config/env perlu diterapkan. Backup config mengandung secret env; jangan tampilkan isi. Snapshot bukan pengganti backup Proxmox/OS.

## 6. Release dan rollback kode
Pisahkan dari migrasi. Freeze fitur sampai release stabil. Ambil backup data/config sesuai ruang lingkup. Catat commit lama, checkout status, expected new commit, diff dan release notes. Tes di worktree sebagai mekanik dengan MTK_PRERENDER_ENABLED=0, npm test, npm run test:index dan syntax checks. Jangan restart ketika test gagal. Jangan merge branch eksperimen ke production tanpa review.

Deployment: tunggu worker/timer idle dan tidak ada admin action jika modul backend berubah. Fetch, pastikan expected SHA, diff sesuai release, git merge --ff-only expected SHA. Jangan git reset --hard atau git pull tanpa audit. Hanya restart unit yang terdampak; update docs dan label v1.0.0 tidak perlu restart web (server membaca index.html per request). Perubahan admin-only perlu restart admin, bukan web. Perubahan Node/env/drop-in perlu restart hub; daemon-reload jika unit berubah. Verifikasi local/public health dan PID jika restart tidak diinginkan. Jangan melakukan rollback DB untuk perubahan UI; rollback kode via commit/revert yang kompatibel dengan data. Jika hasil meragukan, simpan log dan bekukan publikasi.

Tag release v1.0.0 belum terverifikasi saat audit. Setelah deployment kode rilis terkonfirmasi, jika tag belum ada dan pemilik punya hak push, buat annotated tag tepat pada commit aplikasi, bukan commit dokumen baru:
~~~bash
git ls-remote --tags origin refs/tags/v1.0.0 'refs/tags/v1.0.0^{}'
# jika benar-benar belum ada, dengan akun Git berizin:
# git tag -a v1.0.0 4e53af604749f9293909d312a304af583260a983 -m "Multitek Mechanic Hub stable release"
# git push origin refs/tags/v1.0.0
~~~
Jangan force/move tag. Gunakan kredensial Git yang sah. Jika tag ada dengan SHA beda, investigasi. Release PR bukan bukti tag/deployment.

## 7. Acceptance test dan jadwal
Setelah install/migrasi/perubahan besar, catat timestamp, commit, hasil server check dan 8 browser checks:
- Search merek/model; search error/isi; viewer PDF dan pindah halaman.
- Guest tidak bisa buka dokumen terkunci via URL langsung; akun teknisi hak sesuai; logout/revoke benar.
- Admin Center/sidebar/backup bekerja; HP/desktop; kontak bisnis.

Incognito tanpa Access tidak boleh melihat dashboard; raw PDF/database/server.js/.git tidak boleh disajikan. Jangan expose port 8081. Uji backup/restore dengan salinan terisolasi, bukan produksi. Uji beban lokal scripts/load_smoke.js hanya saat sepi; periksa argument CLI source, mulai 10 lalu 25/50/100 sesuai kapasitas, jangan overload produksi. Data lama 100/100 local bukan SLA; pre-render OFF. Catat P50/P95, error, RAM/CPU/disk dan dokumen berbeda. Cache bukan backup; tidak perlu migrasi cache.

Harian: health, backup terbaru, disk, log, antrean. Mingguan: review hak akses dan kandidat, sampel manual, status tunnel. Bulanan: patch OS terencana, off-site backup dan restore rehearsal, review p95/resource dan Search Console. Sebelum perubahan: backup + rollback. Setelah perubahan: acceptance. Jangan menambah pekerjaan fitur yang tidak diperlukan untuk maintenance.
