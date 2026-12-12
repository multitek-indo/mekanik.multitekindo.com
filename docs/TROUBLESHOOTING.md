# Troubleshooting Multitek Mechanic Hub — v1.0.0

> **Referensi historis.** Untuk baseline V6.2 gunakan [panduan aktif](OPERATIONS-CURRENT.md) dan [START-HERE](START-HERE.md). Jangan checkout SHA lama atau menjalankan urutan deployment lama tanpa mengikuti override panduan aktif.


Prinsip: observasi -> isolasi -> uji -> koreksi minimum -> verifikasi. Jangan restart semua service, menghapus checkpoint, memaksa SQL, chmod 777, membuka port admin, atau menjalankan helper mutable sebagai root. Periksa [runbook](MECHANIC-HUB-RUNBOOK.md) untuk baseline. Jangan mengirim secret/env, JWT, akun, isi manual terbatas atau log privat ke pihak luar.

## 1. Pemeriksaan awal (read-only)

~~~bash
MOUNT=/home/office.multititekindo.com
DATA="$MOUNT/mechanic-hub-data"
APP=/home/mekanik/mekanik.multitekindo.com
systemctl status multitek-mechanic-hub.service multitek-mechanic-admin.service --no-pager
systemctl show multitek-mechanic-hub.service -p MainPID -p Result -p NRestarts -p ExecMainStatus
systemctl show multitek-mechanic-incremental.service -p ActiveState -p SubState -p MainPID -p Result
journalctl -u multitek-mechanic-hub.service -n 80 --no-pager
journalctl -u multitek-mechanic-admin.service -n 80 --no-pager
journalctl -u multitek-mechanic-incremental.service -n 80 --no-pager
ss -ltnp | grep -E ':(8080|8081)\b'
mountpoint "$MOUNT"; findmnt -T "$MOUNT"
df -hT / "$MOUNT"; df -i / "$MOUNT"
free -h; uptime
curl -sS --max-time 10 -o /dev/null -w 'Origin %{http_code}\n' http://127.0.0.1:8080/
curl -sS --max-time 10 -o /dev/null -w 'Admin %{http_code}\n' http://127.0.0.1:8081/
curl -sS --max-time 15 -o /dev/null -w 'Public %{http_code}\n' https://mekanik.multitekindo.com/
~~~
Expected origin/public 200, admin 401 tanpa Basic. Periksa service state dan log secara lokal; sensor CPU/storage OS bukan pemeriksaan kesehatan SMART fisik.

## 2. Website, tunnel dan service

| Gejala | Isolasi | Koreksi dan verifikasi |
|---|---|---|
| Public 502/1033, origin 200 | cloudflared status/journal, route/DNS, jaringan outbound | Perbaiki connector terkait/hostname ke 8080; jangan restart shared tunnel sembarangan |
| Origin gagal, public 502 | service PID, journal, mount, Node path | Perbaiki origin dahulu; start unit terkait |
| 502 sesaat saat restart | PID baru, journal, local readiness | Ulangi curl setelah service siap; bukan bukti tunnel rusak |
| 203/EXEC | systemctl cat unit, command -v node/python3 | Sesuaikan binary absolut, daemon-reload lalu start |
| 217/USER | id mekanik, ownership | Buat akun sah, jangan User=root |
| ExecStartPre mountpoint gagal | lsblk -f, findmnt, fstab | Pulihkan mount; jangan bypass guard atau tulis ke root disk |
| EADDRINUSE | ss -ltnp | Identifikasi service yang menggunakan port, jangan kill sembarang |
| EROFS / permission denied | namei, getfacl, test as mekanik, unit ReadWritePaths | Koreksi hak minimum; jangan melemahkan sandbox |
| StartLimitHit | journal, Result | Perbaiki penyebab, systemctl reset-failed unit lalu start |
| Node SQLite tidak tersedia | node versi dan node:sqlite dari binary systemd | Node >=22 dengan SQLite, tes ulang |
| Pillow/Poppler gagal | /usr/bin/python3 import PIL, pdfinfo/pdftoppm, font | Instal dependency yang hilang, tes sebagai mekanik |

Tunnel:
~~~bash
systemctl status cloudflared.service --no-pager
journalctl -u cloudflared.service -n 80 --no-pager
getent hosts mekanik.multitekindo.com
timedatectl
~~~
Cek dashboard organisasi, connector sehat, route canonical, Access policy. Jika internet lokasi mati total, tunnel tidak dapat menembus tanpa jaringan atau origin lain; restore/migrasi terencana lebih tepat daripada membuka port. Jangan mengubah firewall SSH tanpa console recovery.

Admin publik 403/login loop: cek path /admin dan /admin/* di Access, Allow email, team domain/AUD, signature/issuer/expiry dan jam, Basic login terpisah. Gunakan SSH fallback (port 8081 lokal) jika perlu. Jika Access bermasalah, tutup web admin dengan MTK_ADMIN_WEB=0 dan restart hub terencana; jangan expose 8081.

## 3. Database, OCR dan publication

~~~bash
python3 - "$DATA/database/incremental-job.json" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1])
d=json.loads(p.read_text()) if p.exists() else {"status":"idle"}
print("Status:",d.get("status"),"Error:",d.get("error","-"))
print("Progress:",d.get("completed",0),"/",len(d.get("documents",[])))
PY
systemctl list-timers --all | grep multitek
pgrep -af '[b]ulk_index.py|[i]ncremental.py|[m]aintenance.py|[r]ecover_jack.py' || true
ls -l "$DATA/database/"*.sqlite
~~~

- **publish_requested + AssertionError** pernah terjadi: script menuntut published terlalu dini. Tidak berarti database rusak. Tunggu timer atau systemctl start multitek-mechanic-incremental.service bila idle; cek published, error dan totals. Tidak klik publish berkali-kali.
- **ready tetapi live tidak bertambah:** stage belum terbit. Review hak/keyword, klik satu konfirmasi. Backup dan validasi terjadi sebelum atomic replacement.
- **queued tidak berjalan:** cek timer enabled/active, last run, MainPID, log, mount, baseline full stage/report/manifest, disk dan lock. Jangan hapus lock file (flock terikat inode).
- **building lama:** lihat progres/journal, CPU dan PDF besar. Full OCR checkpoint durable; incremental build yang terputus akan membangun ulang batch dari live copy, bukan resume setiap halaman. Jangan kill -9. Jika gagal, pahami error, archive bukti, discard/reapprove melalui admin bila aman.
- **Full checkpoint berhenti:** periksa .work.sqlite, quick_check setelah writer idle, manifest SHA dan konfigurasi/lang asli. Resume command persis sama, jangan membuat approval baru untuk memaksa.
- **PDF differs from approved SHA-256 / checkpoint source changed:** source berubah. Restore byte asli dari backup sah atau review/rebuild terencana. Jangan mengubah hash/signature secara manual. Jika pindah disk, gunakan rebind di [migrasi](VPS-MIGRATION.md).
- **SQLite busy / sidecar:** cek writer yang sah dan disk; jangan rm WAL/SHM/journal. Freeze dan snapshot konsisten. Jika quick_check bukan ok, hentikan publikasi, arsipkan database dan sidecar, recovery pada copy. UI restore tidak bisa membuat safety backup dari live yang rusak; gunakan offline technician recovery.
- **Missing pages >0:** jumlah halaman flag parsial, bukan jumlah dokumen rusak; tidak otomatis perlu OCR full ulang. Review sampel, bahasa OCR dan kualitas scan. Missing tidak mengizinkan akses sensitif.
- **Initial baseline tidak cocok:** live bulk_done harus cocok approved paths dan fingerprint manifest, full stage/report ready. Restore pasangan yang tepat, bukan membuat ledger/JSON palsu.

Pemeriksaan khusus, ketika writer tidak aktif:
~~~bash
sqlite3 -readonly "$DATA/database/manuals.sqlite" 'PRAGMA quick_check;'
sqlite3 -readonly -header -column "$DATA/database/manuals.sqlite" \
 'SELECT count(*) AS docs,sum(pages) AS pages,sum(missing) AS missing FROM docs;'
sqlite3 -readonly "$DATA/database/manuals.sqlite" 'SELECT key,value FROM bulk_meta;'
sha256sum "$DATA/inventory/full-approved.json"
~~~
Output path/hash privat. Periksa manifest fingerprint; jangan memperbaiki dengan UPDATE meta.

## 4. PDF reader, search, proteksi, akun

| Gejala | Penanganan |
|---|---|
| 401 pada catalog/grant | Sesi/cookie belum dibuat/expired; reload, gunakan HTTPS canonical, cek cookie/clock |
| 403 halaman langsung | Grant, manual lock, keyword, unknown classification atau Origin; periksa hak akun, jangan bypass |
| 429 | Rate limiter; tunggu Retry-After, kurangi request, jangan tingkatkan limit tanpa pengujian |
| 503/reader lambat | Periksa queue, source signature, resource, Poppler; ulangi saat sepi |
| Cover gagal setelah rsync | Periksa inode/device/mtime dan SHA; rebind offline |
| Pencarian kosong | Brand/model, OCR/FTS, kode dinormalisasi (E-07 = E07, bukan E007); buka halaman sumber |
| Highlight gagal | Koordinat Poppler/OCR tidak dapat dipetakan; halaman/excerpt masih perlu dicek |
| Keyword mengunci terlalu banyak | Cek title/model/OCR, match hash revisi, manual/unclassified/incomplete mode; save aturan yang benar |
| Keyword kosong masih terkunci | Draf kosong bukan OFF; lihat active policy. Jangan hapus document-access.json atau menonaktifkan proteksi untuk tes |
| Akun teknisi gagal | Akun aktif/credential, cookie, hostname HTTPS, waktu, quota; reset via admin |
| Admin password salah | Cloudflare Access dan Basic terpisah; gunakan prosedur reset root di bawah |

Untuk PDF spesifik, query id/rel/sha/signature di DB secara privat, cek namei/getfacl/stat dan sha256sum, pdfinfo sebagai mekanik. Jangan tampilkan isi manual terbatas ke publik. Source dapat rusak meski header/EOF lulus; validasi halaman sampel. File recovery yang berbeda bukan bukti revisi benar.

Reset Basic admin hanya root yang berwenang, saat tidak ada admin action; tidak mengubah akun teknisi:
~~~bash
(
set -euo pipefail
systemctl stop multitek-mechanic-admin.service
umask 077
R=$(mktemp -d /root/mtk-admin-recovery.XXXXXX)
cp -a /etc/multitek-mechanic-admin.env "$R/"
printf 'MTK_ADMIN_PASSWORD=%s\n' "$(openssl rand -hex 32)" > "$R/bootstrap.env"
install -o root -g root -m 0600 "$R/bootstrap.env" /etc/multitek-mechanic-admin.env
if [ -f /var/lib/multitek-mechanic-admin/password.json ]; then
 mv /var/lib/multitek-mechanic-admin/password.json "$R/"
fi
systemctl start multitek-mechanic-admin.service
echo "Private recovery archive: $R"
)
~~~
Login melalui SSH fallback, baca bootstrap secara privat, ubah password dari UI. Setelah hash baru dan login berhasil, hapus hanya baris bootstrap dari env; restart admin saat idle. Jika gagal, stop admin, restore env/hash lama dari archive dengan owner/mode benar, start dan cek journal. Jangan menghapus hash sebelum ada bootstrap. Jangan paste password.

## 5. Permission helper root — kendala yang pernah terjadi

Unsafe configuration directory: backup.timer.d mode 775. schedule.conf 664. Unsafe configuration file: hub.service dan lima drop-in hub mode 664. PermissionError muncul ketika koreksi dijalankan sebagai mekanik. Solusi yang terbukti: root menghapus group/other write, mempertahankan owner root; direktori 755 dan unit/conf 644. Env tetap 600/640, tidak diberi read baru.

Audit sebelum koreksi, jangan otomatis chown atau recursive chmod:
~~~bash
python3 -I - <<'PY'
from pathlib import Path
import stat
base=Path("/etc/systemd/system")
paths=list(base.glob("multitek-mechanic-*.service"))+list(base.glob("multitek-mechanic-*.timer"))
for p in base.glob("multitek-mechanic-*.d"):
    paths.append(p)
    if p.is_dir() and not p.is_symlink():
        paths.extend(p.glob("*.conf"))
paths+=list(Path("/etc").glob("multitek-mechanic-*.env"))
for p in sorted(set(paths)):
    s=p.lstat()
    mode=stat.S_IMODE(s.st_mode)
    safe=s.st_uid==0 and (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode))
    print(f"{mode:04o} UID={s.st_uid} {'REVIEW' if not safe or mode&0o022 else 'OK'} {p}")
PY
~~~
Periksa juga parent dengan namei -l. Jika root-owned regular dan hanya write bits terlalu luas, koreksi file/directory yang benar-benar teridentifikasi dengan chmod go-w -- /exact/approved/path sebagai root. Symlink/nonroot/ACL aneh memerlukan review, bukan bypass. Jangan gunakan recursive chmod. Tidak perlu reload/restart jika hanya menghapus write permission. Verifikasi helper blob sesuai [install](VPS-INSTALL.md), backup dan list. Permission denied pada root helper saat user mekanik adalah perilaku yang diinginkan; jangan beri sudo tambahan.

## 6. Backup/restore dan storage

- Backup gagal: mount, free space, permission database/backup, SQLite quick_check. Reserve 2 GiB + estimasi salinan. Periksa timer, journal. Daily date sama bisa already_exists, bukan kegagalan. Manual pool >5 sementara terjadi sebelum backup terverifikasi berikutnya atau pruning gagal; archive backup penting sebelum membuat backup baru.
- Restore UI ditolak: batch queued/building/ready/publish_requested, checkpoint/stage, lock, sidecar, manifest/ledger/signature, policy atau disk. Selesaikan pekerjaan atau pilih backup kompatibel; jangan hapus guard. Timeout belum berarti gagal/sukses; cek totals dan safety backup.
- Restore keyword lama hanya memuat draf; save eksplisit. Tidak restore account/revoke history.
- Konfigurasi restore menolak missing parent, symlink, owner/mode unsafe atau checksum salah. Restore per file, lalu review unit dan restart hanya jika diperlukan. Jangan restore config dari UID/GID berbeda secara buta.
- Root disk penuh: cek /var/cache, journal, temp; data mount penuh: backup/working stage. Jangan hapus manual atau SQLite aktif. Cache boleh dibangun ulang, tapi hapus hanya direktori cache private yang sudah diverifikasi setelah hub berhenti pada maintenance window. Jangan kosongkan cache saat warm/render aktif. Log kernel I/O error/OOM perlu investigasi perangkat; jangan melakukan fsck pada filesystem mounted rw.

## 7. Recovery JACK/JUKI

Incomplete response: transfer Content-Length tidak lengkap; rerun resmi dengan backoff, skip file valid. Downloaded PDF failed validation: header/EOF/pdfinfo tidak lulus, jangan impor .part/HTML. HTTP 401/403/429: berhenti, hormati akses/rate limit. Jangan bypass sumber. Kegagalan dua PDF terakhir harus dibaca dari latest log. Untuk ringkasan terbaru:
~~~bash
runuser -u mekanik -- tmux ls
# jika session ada:
runuser -u mekanik -- tmux capture-pane -t recovery_jack_retry -p | tail -20
python3 - <<'PY'
from pathlib import Path
import json
base=Path("/home/office.multititekindo.com/httrack-recovery/JACK-api")
p=base/"recovery-results.jsonl"
latest={}
with p.open() as f:
    for line in f:
        try:
            r=json.loads(line);latest[r["path"]]=r
        except (ValueError,KeyError):continue
for r in latest.values():
    if r["status"] in ("failed","catalog_error","collision","stopped"):
        print(r["path"],r["status"],r.get("detail","-"))
print((base/"summary.json").read_text())
PY
~~~
Admin monitoring membaca run.log; retry sebelumnya via tmux tanpa tee bisa membuat dashboard log lama. Jangan anggap log lama bukti proses aktif. Archive log sebelum run baru, gunakan logging di [operasi](PRODUCTION-OPERATIONS.md). Root import helper gagal karena parent folder tidak ada: admin storage buat hanya folder yang sudah diizinkan, atur ACL read-only untuk mekanik, review plan ulang. Hash mismatch/duplicate/reserved: regenerate, jangan paksa. Existing corrupt PDF: replacement tidak tersedia stable v1.0.0, simpan recovery terpisah dan tunda.

## 8. Performa, cache dan warning QA

~~~bash
free -h; uptime; df -h / "$MOUNT"
ps -eo pid,user,%cpu,%mem,etime,comm --sort=-%cpu | head -20
systemctl show multitek-mechanic-hub.service -p MemoryCurrent -p MemoryPeak -p TasksCurrent
journalctl -k -n 100 --no-pager | grep -Ei 'oom|out of memory|I/O error' || true
du -sh /var/cache/multitek-mechanic-render
~~~
Disk cache private mode 0700 milik service, 10 GiB dan 20.000 entries; cache disabled message karena owner/mode tidak sesuai adalah fail-closed/fallback, bukan alasan chmod 777. Check cgroup mount sandbox, cache directory owner, free space. RAM 256 MiB dan worker 6 baseline; jangan menaikkan keduanya sekaligus. Jika Poppler/Pillow/font berubah, bump MTK_RENDER_CACHE_EPOCH via reviewed drop-in dan restart web terencana. Pre-render OFF; jangan aktifkan di tengah OCR. Benchmark terkontrol setelah feature freeze, bukan SLA.

Node ExperimentalWarning SQLite dan Python ResourceWarning unclosed database terlihat di tes lama; bukan kegagalan bila suite lulus, juga bukan bukti bebas leak. Investigasi ResourceWarning di worktree memakai PYTHONTRACEMALLOC=10 PYTHONWARNINGS=default npm run test:index. Fixture [failed] a.pdf dengan SHA mismatch memang tes negatif; bedakan log produksi. Tes gagal: stop deployment, perbaiki pada branch. Jangan memasukkan draft v0.8.5 karena 122 test lulus.

## 9. Eskalasi
Jika indikasi data loss, secret exposure, filesystem I/O error atau dokumen sensitif terbuka: tahan publikasi, batasi route/akses terkait, preserve log/backup, cabut/rotasi credential yang terdampak, eskalasi admin. Catat timestamp, commit, status job, count sebelum/sesudah, service, error dan langkah yang dicoba. Redaksi secret sebelum berbagi. Restore dari copy terverifikasi, bukan eksperimen pada satu-satunya produksi.
