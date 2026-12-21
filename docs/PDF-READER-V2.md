# PR #33 · Uji reader multibahasa pada satu VPS

Basis main [e3cf287](https://github.com/multitek-indo/mekanik.multitekindo.com/commit/e3cf2873e63331262ca8688becf2070ce816aa5e). Fitur mati secara default. Tidak ada migrasi database, perubahan unduhan massal atau penggantian PDF master. Jalankan uji saat sepi dan sediakan sesi SSH kedua.

## Struktur yang diikuti

Ikuti [START-HERE](START-HERE.md), [INSTALL-CURRENT](INSTALL-CURRENT.md) dan unit admin di deploy/. Pengaturan host privat tetap berada di server. Kredensial dan PDF tidak masuk Git.

| Komponen | Lokasi |
|---|---|
| Satu checkout untuk hub dan admin | /home/mekanik/mekanik.multitekindo.com |
| MOUNT | /home/office.multititekindo.com |
| DATA | MOUNT/mechanic-hub-data |
| PDF dan indeks | MOUNT/port3/MANUAL BOOK dan DATA/database/manuals.sqlite |
| Cache terjemahan | DATA/cache/pdf-v2-slot-* milik mekanik. Cache PNG tidak berubah |
| Model | DATA/ollama/models milik ollama. Hanya pull yang menyiapkan direktori privat DATA/ollama |
| Laporan opsional | DATA/logs, ditulis sebagai mekanik |
| Kode dan tes | deploy/, js/, scripts/ dan tests/ pada commit GitHub yang diperiksa |
| Perintah sistem | /usr/local/sbin/multitek-pdf, satu file root sesuai pola helper di repo |
| Pengaturan layanan | /etc/multitek-mechanic-hub.env dan /etc/multitek-mechanic-admin.env tidak diedit |
| Aktivasi | /etc/systemd/system/multitek-mechanic-hub.service.d/85-pdf-translation.conf |
| Status sementara | /run/multitek-pdf-pilot/ready.json, hilang saat reboot |
| Backup kode lokal | /var/lib/multitek-deployments/pdf-* sesuai [Deployment Manager](DEPLOYMENT-MANAGER.md) |

Mount memakai ejaan **multititekindo** sesuai repo. Skrip menolak perbedaan path. Jangan membuat mount pengganti atau mengubah nama folder agar pemeriksaan lolos. Hub dan admin tetap berjalan sebagai mekanik. Layanan sementara Ollama hanya melihat DATA/ollama sebagai /home/ollama dalam namespace layanannya melalui ProtectHome=tmpfs dan BindPaths. Lokasi tersebut tidak dibuat sebagai checkout di host. Pengawas mencocokkan perangkat dan inode sesudah layanan mulai. Jangan memberi akses akun ollama ke seluruh DATA atau MANUAL BOOK. Jangan menjalankan kode pada checkout writable sebagai root.

## Jika pemeriksaan portal gagal

**Tunda unduhan, probe dan aktivasi.** Jangan mematikan pembatas atau menghapus berkas model. Periksa respons hub dan jurnal sebelum memutuskan apakah aman mengulang uji. Bila portal saat ini masih gagal, prioritaskan pemulihan hub. Periksa status unit serta catatan sistem. Jangan me-restart layanan secara otomatis.

Blok berikut hanya membaca status dan log. Bisa dijalankan sebelum memasang pembaruan apa pun. Gunakan Bash sebagai root. Secara default blok membaca log pdf-test terbaru. Untuk memilih berkas lain, isi variabel LOG_NAME dengan nama berkas tanpa path sebelum menjalankan blok. Baris waktu pertama berasal dari log. Jurnal systemd difilter dari lima menit sebelum hingga satu menit sesudah sampel terakhir, dalam UTC. Jurnal yang kosong belum membuktikan tidak ada beban lain.

~~~bash
(
  set -u
  cd /
  systemctl show multitek-mechanic-{hub,admin}.service multitek-pdf-ollama.service \
    --no-pager -p Id -p ActiveState -p SubState || true
  HTTP=$(curl --noproxy '*' --max-time 3 -sS -o /dev/null \
    -w '%{http_code} %{time_total} s' http://127.0.0.1:8080/) || HTTP=ERROR
  echo "Hub HTTP $HTTP"
  cat /proc/pressure/io
  [[ $HTTP == '200 '* ]] || { echo 'HOLD hub'; exit 1; }
  systemctl list-timers --all --no-pager 'multitek-mechanic-*'
  T=$(runuser -u mekanik -- /usr/bin/python3 -I - "${LOG_NAME:-}" <<'PY'
from datetime import datetime
import json, os, pathlib, re, stat, sys
base=pathlib.Path("/home/office.multititekindo.com/mechanic-hub-data/logs")
logs=[f for f in base.glob("pdf-test-*.log") if re.fullmatch(r"pdf-test-[A-Za-z0-9]{8}\.log",f.name)
      and (not sys.argv[1] or f.name==sys.argv[1]) and stat.S_ISREG(f.lstat().st_mode)]
if not logs:sys.exit("Log uji tidak ditemukan")
path=max(logs,key=lambda f:f.lstat().st_mtime_ns)
with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as src:
    st=os.fstat(src.fileno())
    if not stat.S_ISREG(st.st_mode):sys.exit("Log tidak valid")
    src.seek(max(0,st.st_size-65536))
    lines=src.read(65536).splitlines()
print("Log",path.name,file=sys.stderr)
fields="portal_ms portal_after_stop_ms strikes io_full_pct iowait_pct read_MiBs write_MiBs dirty_MiB writeback_MiB relay_MiB avail_MiB"
rows=[]
for line in lines:
    try:
        row=json.loads(line)
        if row.get("event") not in ("pull","stopped","downloaded","cold_sample","warm_sample","summary"):continue
        time=datetime.strptime(row["time"],"%Y-%m-%dT%H:%M:%S%z")
        rows.append((time,row))
    except (ValueError,KeyError,TypeError,AttributeError):continue
if not rows:sys.exit("Tidak ada sampel valid")
for time,row in rows[-8:]:
    values=[k+"="+str(row[k]) for k in fields.split() if type(row.get(k)) in (int,float)]
    print(time.isoformat(),row["event"],*values,file=sys.stderr)
print(int(rows[-1][0].timestamp()))
PY
  ) || exit 1
  [[ $T =~ ^[0-9]{10}$ ]] || exit 1
  journalctl --utc --no-pager -n 40 -o short-iso --since="@$((T-300))" --until="@$((T+60))" \
    _PID=1 UNIT=multitek-mechanic-{scan,incremental,backup,hub,admin}.service UNIT=multitek-pdf-ollama.service
)
~~~

Pada versi terdahulu, portal_ms=-1 bisa berarti timeout, galat koneksi, HTTP selain 200 atau isi kosong. Kegagalan probe loopback tidak mengukur lama gangguan pengunjung. Periksa timer aktual dan jurnal scan, incremental, backup, hub dan admin. Jangan menonaktifkan timer atas dasar kesamaan waktu saja. Jika perlu, bandingkan juga grafik disk dan latensi penyimpanan VPS pada waktu yang sama.

## Instalasi operator dari GitHub

Gunakan hanya pada checkout yang sudah ada. Diperlukan Python 3.10+, Git, systemd, util-linux dan iproute2. Gunakan commit penuh TESTED dan checksum OPERATOR_SHA256 yang dipublikasikan bersama hasil QA di [PR #33](https://github.com/multitek-indo/mekanik.multitekindo.com/pull/33). Periksa sumber dan kedua nilai sebelum memasang. Build berjalan sebagai mekanik dari blob Git, meskipun checkout aktif masih di main. Berkas sementara dihapus setelah selesai. Tidak ada ZIP yang diunggah atau manifest yang diedit manual. CRC dan SHA diverifikasi secara terpisah saat QA.

~~~bash
read -r -p 'Commit penuh PR teruji ' TESTED
read -r -p 'SHA-256 operator dari QA ' OPERATOR_SHA256
(
  set -euo pipefail
  umask 077
  cd /
  ACTION=install
  APP=/home/mekanik/mekanik.multitekindo.com
  BIN=/usr/local/sbin/multitek-pdf
  PREV=$BIN.prev-3d536cb
  OLD=59d5133840c934674bad5ce8b7ca37963284083509a6d91f5b3130a9787c4c1a
  RUN=/run/multitek-pdf-pilot
  DROP=/etc/systemd/system/multitek-mechanic-hub.service.d/85-pdf-translation.conf
  hold() { echo "HOLD $*" >&2; exit 1; }
  verify_file() {
    [[ ! -L $1 && -f $1 && $(stat -c %u:%g:%a "$1") == 0:0:750 ]] || hold "$1"
    printf '%s  %s\n' "$2" "$1" | sha256sum -c - || hold "checksum $1"
  }
  [[ $EUID == 0 && $TESTED =~ ^[a-f0-9]{40}$ && $OPERATOR_SHA256 =~ ^[a-f0-9]{64}$ ]] || hold pins
  G=(runuser -u mekanik -- git --no-replace-objects -C "$APP")
  ORIGIN=$("${G[@]}" remote get-url origin)
  case "${ORIGIN%.git}" in
    https://github.com/multitek-indo/mekanik.multitekindo.com|git@github.com:multitek-indo/mekanik.multitekindo.com) ;;
    *) hold origin ;;
  esac
  exec 8>>/run/lock/multitek-deployment.lock
  flock -n 8 || hold deployment
  if [[ -e $RUN || -L $RUN ]]; then
    [[ -d $RUN && ! -L $RUN && $(stat -c %u:%a "$RUN") == 0:755 ]] || hold "$RUN"
    exec 9>>"$RUN/pilot.lock"
    flock -n 9 || hold pilot
  fi
  [[ ! -e $DROP && ! -L $DROP && ! -e $RUN/ready.json ]] || hold activation
  [[ $(systemctl show multitek-pdf-ollama.service -p LoadState --value) == not-found ]] || hold service
  [[ $("${G[@]}" rev-parse HEAD) == e3cf2873e63331262ca8688becf2070ce816aa5e ]] || hold baseline
  STATUS=$("${G[@]}" status --porcelain --untracked-files=no)
  [[ -z $STATUS ]] || hold checkout
  TMP=$(mktemp /usr/local/sbin/.multitek-pdf.XXXXXXXX)
  trap 'rm -f -- "$TMP"' EXIT
  if [[ $ACTION == restore ]]; then
    verify_file "$BIN" "$OPERATOR_SHA256"
    verify_file "$PREV" "$OLD"
    cp -- "$PREV" "$TMP"
    EXPECTED=$OLD
  elif [[ $ACTION == install ]]; then
    "${G[@]}" fetch --no-tags origin refs/pull/33/head
    [[ $("${G[@]}" rev-parse FETCH_HEAD) == "$TESTED" ]] || hold revision
    "${G[@]}" cat-file blob "$TESTED:deploy/build_pdf_operator.py" |
      runuser -u mekanik -- /usr/bin/python3 -I - "$APP" "$TESTED" > "$TMP"
    EXPECTED=$OPERATOR_SHA256
    printf '%s  %s\n' "$EXPECTED" "$TMP" | sha256sum -c - || hold build
    if [[ -e $BIN || -L $BIN ]]; then
      [[ ! -L $BIN && -f $BIN ]] || hold "$BIN"
      if cmp -s "$TMP" "$BIN"; then
        verify_file "$BIN" "$EXPECTED"
        "$BIN" --version
        "$BIN" paths
        exit 0
      fi
      verify_file "$BIN" "$OLD"
      if [[ ! -e $PREV && ! -L $PREV ]]; then ln -T -- "$BIN" "$PREV"; fi
      verify_file "$PREV" "$OLD"
    fi
  else
    hold action
  fi
  chown root:root "$TMP"
  chmod 0750 "$TMP"
  verify_file "$TMP" "$EXPECTED"
  "$TMP" --version
  mv -T -- "$TMP" "$BIN"
  "$BIN" paths
)
~~~

Blok ini untuk instalasi atau pembaruan **sebelum aktivasi**, pada baseline main e3cf287 yang bersih. Di PR, kedua nilai di atas sudah diisi. Blok dapat diulang untuk versi yang sama. Pembaruan hanya menerima operator lama 3d536cb dengan checksum yang cocok. Versi sebelumnya tetap tersedia di /usr/local/sbin/multitek-pdf.prev-3d536cb. Cadangan prev-806d792 dan prev-1428b69 dari tahap sebelumnya tetap ada jika sudah dibuat. Penggantian memakai rename pada filesystem yang sama. Jangan mengganti operator selama uji, atau menjalankan deployment lain bersamaan.

Untuk membatalkan **pembaruan operator** sebelum aktivasi, jalankan ulang blok yang sama dengan kedua nilai revisi **baru**, ubah hanya ACTION=install menjadi ACTION=restore. Ini memeriksa checksum versi baru dan salinan lama, lalu mengembalikan helper lama tanpa mengunduh ulang. Bila portal sudah diaktifkan, gunakan pemulihan portal di bagian akhir terlebih dahulu.

Sesudah merge, operator harus tetap berasal dari commit teruji. Jika referensi PR telah dihapus, ambil commit teruji yang tersimpan dan verifikasi SHA lengkap serta checksum yang sama sebelum instalasi. Operator hanya menerima deployment main dengan tree yang identik.

Perintah paths memeriksa origin Git, SHA checkout, mount, izin cache, indeks, direktori log, User, WorkingDirectory dan lokasi yang benar-benar dipakai kedua proses melalui MainPID. Perintah ini tidak mengaktifkan AI atau mengubah data. Hanya variabel path yang dicocokkan. Tidak perlu menempelkan file env, kata sandi atau token. Bila model lama ditemukan langsung di MOUNT/multitek-pdf-ollama, skrip menahan pembuatan penyimpanan kedua. Periksa kepemilikan, cadangkan dan tinjau migrasi terpisah. Tidak ada penghapusan atau pemindahan otomatis.

## Pengalaman pembaca

Bahasa dashboard dipakai untuk halaman PDF yang sedang dilihat. Pilihan di reader mengubah preferensi dashboard yang sama. Setelah muat ulang, aplikasi meminta izin lagi dan membuka dokumen di halaman terakhir. Posisi disimpan sementara di history.state selama 60 detik. Teks PDF tidak disimpan dalam localStorage.

Halaman asli ber-watermark tampil sambil menunggu. Setelah 450 ms pada halaman yang sudah dirender, reader meminta terjemahan otomatis. Mode Terjemahan menampilkan teks per baris. Klik baris untuk beralih ke tampilan Berdampingan dan melihat penanda perkiraan. Pilih Asli untuk membaca gambar asli. Berpindah halaman membatalkan permintaan browser yang lama. Pekerjaan server yang sudah diterima bisa selesai dan melayani pembaca lain. Bila server sibuk, dokumen berubah, OCR gagal, atau terjemahan tidak valid, gambar tetap tersedia. Coba lagi setelah 30 detik ketika ada beban tinggi.

Target mencakup Indonesia, Inggris, Mandarin sederhana, Jepang, Thailand, Filipino dan Vietnam. Poppler membaca teks digital. Bila teks terlalu sedikit atau rusak, Tesseract mencoba mengenali gambar. Gunakan Baca ulang dengan OCR untuk halaman campuran. Deteksi bahasa, urutan tabel, posisi penanda dan angka dari scan bisa keliru. Glosarium mencocokkan label utuh. Kalimat lain masuk ke model. Pemeriksaan kode dan satuan menolak sebagian kesalahan. Selalu cocokkan data teknis, negasi, diagram dan peringatan dengan sumber asli. Sistem belum menggambar ulang diagram atau mengekspor PDF baru. Teks terjemahan dapat disalin oleh pembaca berizin. Tinjau hak distribusi sebelum mengaktifkan dokumen terbatas.

## Perlindungan server

Hanya satu proses hub dalam profil ini. Ada satu pekerjaan aktif dan maksimal dua menunggu selama 45 detik. Waktu pemrosesan maksimal 150 detik, batas 180 baris dan 7.200 karakter per halaman. Setiap panggilan maksimal 16 baris atau 720 karakter tersamarkan. Halaman padat dapat melampaui waktu atau ukuran. Worker OCR menggunakan prioritas rendah, satu thread OpenMP dan batas ruang alamat 512 MiB per proses. OCR berjalan di bawah hub dan tidak termasuk kuota cgroup Ollama.

GET /api/document/{id}/page/{page}/translation menerima target dan mode auto atau ocr. Tag sumber harus sesuai PNG. Sesi, grant, ACL dan revisi diverifikasi. Header X-MTK-Action memilih cache, generate atau poll. Permintaan pasif tidak memulai inferensi. Jika belum selesai setelah tiga detik, server memberi HTTP 202. Browser memeriksa hasil tiap sepuluh detik maksimal 20 kali. HTTP 503 berarti belum bisa diproses. Kuota 20 permintaan per menit dan 500 per hari per sesi, 180 per menit dan 3.000 per hari per jaringan, termasuk polling. Permintaan untuk halaman, bahasa dan mode publik yang sama berbagi satu pekerjaan. Pekerjaan hilang saat hub restart.

Cache publik anonim memakai RAM sampai 128 entri dengan estimasi 8 MiB selama 15 menit, ditambah 2.048 slot privat di DATA/cache dengan prefiks pdf-v2-slot-, maksimum 64 KiB per slot dan kedaluwarsa logis tujuh hari. Data lama dapat tetap di disk sampai ditimpa. Tidak menyimpan hasil anggota atau dokumen terkunci ke disk. Hasil privat yang menunggu diambil hanya di RAM hingga 30 detik, terikat sesi. Kunci mencakup versi pipeline, model dan digest, ID, SHA PDF, halaman, bahasa dan mode. Naikkan versi pipeline bila mengubah ekstraktor, glosarium, prompt atau paket OCR. Perubahan indeks lain tidak menghanguskan semua hasil. Setiap pembacaan memeriksa sumber dan hak akses lagi.

## Profil sementara Ollama

Gunakan perintah multitek-pdf dari revisi Git yang diuji. Layanan multitek-pdf-ollama.service berjalan pada 127.0.0.1:11435. Skrip tidak menyunting atau me-restart ollama.service di 11434. Skrip lama deploy/ollama-pilot.sh dipertahankan untuk pengguna konfigurasi sebelumnya. Hindari menjalankan dua pilot bersamaan. Model tersimpan di DATA/ollama/models. Jangan membuka port ke luar atau memasang reverse proxy. Layanan hanya untuk host tepercaya. Tidak ada otentikasi antarproses lokal di port ini.

| Parameter | Nilai awal |
|---|---|
| CPU | 200% setara dua CPU logis bila tersedia minimal delapan, 150% untuk empat sampai tujuh |
| RAM Ollama | MemoryHigh 3.328 MiB, MemoryMax 3.840 MiB, swap 0 |
| I/O per perangkat fisik terdeteksi | Baca 48 MiB/detik dan 800 IOPS, tulis 8 MiB/detik dan 200 IOPS |
| Ollama | qwen3:4b lokal, satu model, satu paralel, satu antrean internal, dua thread, konteks 4.096, idle 60 detik |
| Mulai | Minimal 5.500 MiB MemAvailable, empat CPU, cgroup v2 cpu io memory, PSI, root bebas 3 GiB, volume data bebas 8 GiB saat pull atau 4 GiB saat uji |

Skrip menelusuri findmnt dan lsblk sampai disk induk lalu memeriksa cpu.max, memory.high, memory.max, memory.swap.max dan io.max. Pembatas per perangkat tidak membatasi semua I/O host. Page cache dan perangkat bertingkat dapat mengubah angka io.stat. Jika kuota memori tidak cukup, Ollama dapat dihentikan kernel. Jangan menaikkan batas tanpa meninjau pengukuran.

Pengawas memeriksa setiap sekitar dua detik. Pekerjaan baru ditahan ketika RAM tersedia di bawah 2.048 MiB, load satu menit mencapai 70% jumlah CPU, CPU sibuk 85%, iowait 10%, swap keluar bertambah, atau tekanan PSI avg10 melewati batas CPU some 30%, memory full 1% atau io full 5%. Pemeriksaan HTTP lokal juga menahan pekerjaan ketika gagal atau lebih lambat dari nilai terbesar antara 250 ms dan lima kali sampel awal terlama. Pada pull, probe, startup dan canary, satu kegagalan pemeriksaan portal (portal_ms=-1) langsung meminta penghentian unit uji. Pengawas merekam portal_error tanpa isi respons. Pada serve yang sudah aktif, kegagalan portal saat restart hub mendapat toleransi tiga sampel bila tidak ada tekanan aktif lain. Izin pekerjaan baru tetap dicabut sejak sampel pertama. Respons lambat yang masih berhasil dan tekanan aktif lain tetap mengikuti aturan tiga sampel berturut-turut. OOM atau RAM tersedia di bawah 1.536 MiB memicu penghentian pada sampel tersebut. Izin dari pengawas kedaluwarsa dalam sembilan detik jika pengawas hilang. RuntimeMaxSec membatasi umur unit bila pengawas mati paksa. Kuota tetap berlaku sampai unit berhenti. Model dan cache tidak dihapus otomatis.

Saat ada penahanan, interval_s dan device_io memberi konteks per nomor perangkat dari event host. read_sectors, written_sectors dan busy_ms adalah selisih penghitung [disk host](https://docs.kernel.org/admin-guide/iostats.html). in_flight adalah jumlah operasi berjalan saat sampel diambil. pilot_rbytes dan pilot_wbytes adalah selisih byte cgroup uji pada perangkat yang sama bila tersedia. Nilai yang tidak ada atau kembali ke bawah angka sebelumnya diabaikan. Jangan mengatribusikan seluruh I/O disk ke Ollama. Setelah penghentian unit pull, portal_after_stop_ms merupakan satu pemeriksaan ulang hub. Nilai negatif tetap memblokir kelanjutan otomatis. Konfirmasi kesehatan secara terpisah sebelum uji berikutnya.

### Pembatas unduhan model

Khusus untuk pull, operator menjalankan deploy/pdf_pull.py dari paket terverifikasi di unit sementara yang sama dengan Ollama sebagai user ollama. Skrip dan FIFO untuk laporan berada sementara di /run/multitek-pdf-pilot/pull-*/ dan dibersihkan saat keluar normal atau HOLD. Tidak perlu mengubah direktori aplikasi, berkas env, firewall, pengaturan jaringan host, sysctl atau layanan Ollama standar.

Peluncur memasang [HTTPS_PROXY](https://docs.ollama.com/faq#how-do-i-use-ollama-behind-a-proxy) hanya pada proses Ollama untuk pull. Proxy mendengarkan pada port acak 127.0.0.1, memakai kredensial sekali jalan dan hanya mengizinkan CONNECT ke alamat publik port 443 pada subdomain yang disetujui untuk Ollama dan Cloudflare R2. TLS tetap ditangani Ollama. Jangan menyalin environment proses atau kredensial proxy ke laporan. Probe dan serve menjalankan Ollama langsung dengan akses jaringan dibatasi ke localhost.

Semua koneksi yang melewati proxy berbagi maksimal 3 MiB/detik ke Ollama. Batas disk tetap 8 MiB/detik untuk tulis. Batas jaringan memberi ruang untuk penulisan bertahap. Laju tulis sesaat dapat berbeda karena cache. Ini tidak membatasi jaringan layanan lain. Waktu pull dibatasi 30 menit untuk permintaan lokal dan 31 menit untuk unit. Gunakan jendela sepi. Biarkan Ollama mengelola sendiri berkas unduhan yang ada.

Setelah caps_verified, periksa pull_ready dan kolom log berikut.

| Kolom | Arti |
|---|---|
| relay_MiB | Data kumulatif yang diteruskan, termasuk overhead TLS. Bukan persentase model yang selesai |
| relay_denied | Koneksi yang ditolak. Periksa kompatibilitas registry dan versi Ollama bila meningkat |
| dirty_MiB | Halaman cache dengan perubahan yang belum ditulis ke disk |
| writeback_MiB | Halaman yang sedang ditulis oleh kernel |
| write_MiBs | Laju tulis yang tercatat di cgroup |

Pengawas menggunakan [memory.stat cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) dan menghentikan pull jika total dirty dan writeback terukur mencapai 128 MiB, bila total itu melebihi data proxy setidaknya 16 MiB, atau laporan peluncur terputus. Pengawas menolak sukses tanpa lalu lintas terukur. Batas ini merupakan pengaman tambahan pada saat sampling. Jika binary mengabaikan HTTPS_PROXY atau registry berubah, hentikan uji untuk pemeriksaan. Jangan mematikan verifikasi TLS atau memaksa unduhan tanpa pembatas.

### Membaca log saat unduhan ditahan

Saat mulai, PSI I/O full avg10 (psi_io) minimal 5% tetap menolak proses. Selama uji, pengawas menghitung juga io_full_pct dari selisih waktu macet kumulatif full total dibagi waktu monoton antarbacaan. Interval dengan io_full_pct minimal 5% langsung menahan izin dan menambah strikes meski avg10 masih rendah. Jika hanya avg10 yang tinggi, **IO recovery** tetap menahan pekerjaan baru tanpa menghitung ulang lonjakan lama. Unduhan yang sedang berlangsung bisa berlanjut dalam kuota. Pengawas menunggu kondisi sehat sebelum melanjutkan tahap berikutnya. Penahanan tanpa jeda selama 30 detik menghentikan unit meskipun jumlah strikes belum mencapai tiga. Batas CPU, RAM, swap, iowait dan HTTP tetap berlaku saat pemulihan.

Bila mendapat HOLD, periksa hold, strikes, hold_s, psi_io, io_full_pct, iowait_pct, swap_out_delta, portal_ms dan avail_MiB. Nilai PSI tersebut berlaku untuk host. Nilai read_MiBs atau write_MiBs nol pada cgroup belum memastikan penyebab. Jangan menaikkan kuota atau menghapus DATA/ollama. Jika portal gagal, jalankan pemeriksaan pada bagian awal dan tinjau penyebab sebelum menjadwalkan uji berikutnya. Adanya direktori model saja belum berarti unduhan berhasil. Pastikan ada event downloaded dan proses keluar sukses sebelum probe. Hentikan pada HOLD berikutnya dan tinjau log.

## Uji tanpa mengubah portal

Bila ada insiden portal yang belum selesai, jangan jalankan langkah ini. Sesudah paths lulus, siapkan binary Ollama resmi milik root dan akun sistem ollama. Periksa sebelum mengunduh. Jalankan perintah satu per satu. Hentikan bila ada HOLD. Pull menggunakan internet dan beberapa GB penyimpanan untuk memasang atau memperbarui model di volume data. Probe dan serve memakai inferensi lokal. Hindari menjalankan dua instance model bersamaan.

~~~bash
multitek-pdf paths
multitek-pdf check
multitek-pdf pull
multitek-pdf probe
~~~

Untuk menyimpan log, gunakan perintah berikut sebagai pengganti probe di atas. Gunakan cara sama untuk serve. Perintah tee berjalan sebagai mekanik.

~~~bash
set -o pipefail
LOGS=/home/office.multititekindo.com/mechanic-hub-data/logs
multitek-pdf probe | runuser -u mekanik -- tee "$LOGS/pdf-probe-$(date +%Y%m%d-%H%M%S).jsonl"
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

Di VPS, setelah probe diterima, jalankan perintah berikut dari sesi root dan tunggu READY. Biarkan terminal terbuka. Waktu bisa diatur antara 5 dan 120 menit.

~~~bash
multitek-pdf serve --minutes 30
~~~

Di terminal kedua, periksa HEAD main yang bersih pada basis yang diminta, backup independen dan periode maintenance. Siapkan Node 22+ dengan node:sqlite, npm, Pillow, Poppler serta Tesseract eng, chi_sim dan osd. Jalankan rencana terlebih dulu.

~~~bash
multitek-pdf deploy --trial
~~~

Skrip memeriksa SHA PR, tree dan SHA-256 setiap file yang berubah. QA dijalankan sebagai mekanik dari git archive sementara. Uji model sintetis dan health hub 8080 serta admin 8081 harus lolos. Bila PLAN PASS cocok dan Anda siap mengubah portal aktif, jalankan langkah berikut. Simpan ROLLBACK DIRECTORY.

~~~bash
read -r -p 'SHA target hasil PLAN PASS ' TARGET
multitek-pdf deploy --trial --target "$TARGET" --apply
~~~

Trial mengganti checkout aktif sementara menjadi detached HEAD dan me-restart hub, sehingga sesi pembaca terputus. Branch main tidak berpindah. Setelah merge, pulihkan trial terlebih dulu. Gunakan multitek-pdf deploy tanpa --trial dan gunakan SHA target dari PLAN PASS baru untuk multitek-pdf deploy --target "$TARGET" --apply. Pengawas harus tetap berjalan. Jangan melakukan deployment lain atau git pull selama uji. Fitur ini memerlukan sesi pengawas setiap kali menjalankan uji.

Uji manual di desktop dan ponsel, halaman Mandarin digital, scan, perubahan bahasa pada halaman kedua, ganti dokumen, akun anggota, logout dan fallback. Pantau journalctl -fu multitek-mechanic-hub.service. Bandingkan status 200, 202 dan 503 serta waktu pekerjaan. Verifikasi akurasi tiap bahasa dan kebijakan dokumen.

## Penghentian dan rollback

Ctrl+C di terminal pengawas atau systemctl stop multitek-pdf-ollama.service menghentikan AI. Interaksi dashboard dan cache tetap aktif selama patch terpasang. Berakhirnya waktu uji tidak mengembalikan checkout. Untuk memulihkan portal, gunakan folder ROLLBACK DIRECTORY yang dicetak saat aktivasi.

~~~bash
read -r -p 'Folder backup lengkap ' BACKUP
multitek-pdf rollback --backup "$BACKUP"
multitek-pdf rollback --backup "$BACKUP" --apply
~~~

Pemulihan memerlukan SHA, backup dan drop-in yang cocok. Jalur trial kembali ke branch main yang belum berubah. Jalur setelah merge memakai git reset --keep pada checkout bersih. Restart hub memutus sesi. Periksa kembali kesehatan dan PDF asli. Tidak ada pemulihan database, PDF master, antrean atau penghapusan instalasi dan model. Jika pemeriksaan gagal, hentikan proses dan tinjau penyebab tanpa reset paksa.

Referensi teknis tersedia di [systemd resource control](https://man7.org/linux/man-pages/man5/systemd.resource-control.5.html), [PSI Linux](https://docs.kernel.org/accounting/psi.html), [Ollama Linux](https://docs.ollama.com/linux), [konfigurasi Ollama](https://docs.ollama.com/faq), [model](https://ollama.com/library/qwen3:4b) dan [Tesseract](https://github.com/tesseract-ocr/tessdata_fast).
