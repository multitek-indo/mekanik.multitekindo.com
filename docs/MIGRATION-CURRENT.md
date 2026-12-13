# Migrasi / disaster recovery — operational baseline v6.6.2

> **Acuan rilis: v6.6.2 (V6.6B), 13 Desember 2026.** Runtime V6.6B telah diterapkan pada commit `71bb3357069b7c3aa09e8233e774694e499868a3` (PR #26). Sinkronisasi v6.6.2 hanya label UI, metadata package dan dokumentasi; tidak ada perubahan logika, konfigurasi, schema atau worker. Verifikasi commit deploy dan tag rilis sebelum instalasi. GitHub `main` adalah acuan kode; konfigurasi dan data privat tetap di host. Bagian prosedur lama bersifat kumulatif/historis dan wajib direview terhadap target sebelum digunakan; jangan jalankan ulang pada produksi yang sudah berjalan.

Baca [START-HERE](START-HERE.md). Git bukan backup runtime. Jangan gabungkan migrasi dengan upgrade. Pertahankan source VM dan off-site backup sampai sign-off. Panduan [VPS-MIGRATION](VPS-MIGRATION.md) berisi perintah dasar archive, restore selektif dan hash rebind; **override freeze, cakupan backup dan start** dengan dokumen ini.

## 1. Freeze semua writer
Selesaikan batch incremental yang belum published, review pending requests, hentikan perubahan MANUAL BOOK dari Nextcloud/operator, catat status job. Stop **keempat** timer, tunggu oneshot inactive/failed dan MainPID=0, pastikan full OCR/adapters/manual recovery lain tidak aktif. Jangan kill -9. Stop hub/admin setelah freeze. Jangan stop shared cloudflared.
~~~bash
systemctl stop multitek-mechanic-{scan,incremental,backup,document-pipeline}.timer
systemctl show multitek-mechanic-{scan,incremental,backup,document-pipeline}.service -p ActiveState -p MainPID -p Result
# Setelah seluruh writer betul-betul idle:
systemctl stop multitek-mechanic-hub.service multitek-mechanic-admin.service
~~~
Jika dibatalkan, start kembali layanan dan timer yang sebelumnya aktif. Jangan biarkan dua writer pada storage sama.

## 2. Backup konsisten
Gunakan bagian 2–3 panduan lama untuk inventaris UID/GID, ACL, dependency, commit.txt, SQLite quick_check, archive manual/data/recovery/config. Jangan gunakan skrip freeze lama yang hanya mematikan tiga timer. Archive manual+DATA termasuk full-stage, manifest dan ledger, job DB, accounts/policy, index checkpoints. Periksa seluruh SQLite dan sidecars setelah freeze; snapshot bersih, jangan hapus WAL/SHM. Salinan di disk yang sama bukan disaster recovery.

Tambahan wajib V6.2 (B adalah direktori backup root 0700 pada media independen yang sudah diperiksa):
~~~bash
(
set -Eeuo pipefail
umask 077
MOUNT=/home/office.multititekindo.com
: "${B:?Set B to reviewed independent backup directory}"
mountpoint -q "$MOUNT"
test -d "$B"
test ! -e "$B/pipeline-vault.tar"
test ! -e "$B/pipeline-host.tar"
tar --acls --xattrs --numeric-owner -cpf "$B/pipeline-vault.tar" -C "$MOUNT" document-pipeline-private
# CONTROL includes pending requests, reports, status and expiring exports.
# Some exports expire; retain them privately, do not expose.
tar --acls --xattrs --numeric-owner -cpf "$B/pipeline-host.tar" -C /  var/lib/multitek-document-pipeline  etc/multitek-document-pipeline.json  etc/multitek-download-profiles.json  usr/local/libexec/multitek-document-pipeline  etc/systemd/system/multitek-mechanic-document-pipeline.service  etc/systemd/system/multitek-mechanic-document-pipeline.timer
# Optional local units/drop-ins, ACL script, AppArmor exact profile and
# index-status helper: inventory and archive those present separately.
cp /opt/multitek-download-adapters/requirements-installed.txt "$B/adapter-requirements.txt"
(cd "$B" && sha256sum ./*.tar > ARCHIVES.sha256 && sha256sum -c ARCHIVES.sha256)
)
~~~
Before running, verify B actually independent and sufficient capacity, no other writer, all required files exist; if some absent record and resolve rather than omit silently. Archive any pipeline service/timer drop-ins, root ACL helper, /etc/apparmor.d/multitek-playwright-headless if present, other local customizations, permissions, OS/fstab and Cloudflare credentials separately in encrypted restricted backup. Config recovery helper does not cover all pipeline config; do not rely solely on it. Preserve exact code commit and git remote access, not access tokens in Git.

## 3. Restore target offline
Follow VPS-MIGRATION sections 4–5 for checksum, staging, restoring manual/data/config and rebind. Install OS/dependencies from INSTALL-CURRENT, no fresh inventory/initial OCR or new password. Do not activate sources or services. Verify archive content and extract vault to empty MOUNT preserving ACL/ownership; extract host archive to private staging, not / directly. Restore CONTROL including pending requests and reports, reviewed root config/profile and service/drop-ins, UID/GID mapping. Root worker modules installed from exact reviewed source (not arbitrary archive code); compare restored hashes to commit, use install-document-pipeline.sh only after validating its prerequisites and permissions. Reinstall adapter environment for target OS with recorded versions or supported compatible versions, validate actual browser sandbox. Do not copy incompatible venv binaries across distros. Re-run isolated QA.

Rebind live and full stage SQLite if inode/device changed, using scripts/mtk_rebind_index.py with approved manifest and hash verification as in old guide. Do not apply SQL signature updates blindly. If copied mid-batch or partial checkpoints, hold and review compatibility; do not resume blindly. Recovery records may carry original filesystem fingerprints; verify hashes, keep archives, let scan refresh changed identities, do not rewrite state by hand. Existing pending requests remain pending; inspect before reactivating. Validate file counts, DB quick_check, policy, ACL and protected docs.

## 4. Cutover and rollback
Use VPS-MIGRATION sections 6–8 with **four** timers and pipeline status check. Start hub/admin private, test 8080/8081 and Access, verify DB and samples, then switch only this hostname. Keep old writers off. Start scan/incremental/backup/document-pipeline only after explicit operator approval; verify queues/resume state and one authorized test job. Capture new private config backup. Rollback: freeze target including pipeline, record/reconcile new writes, route back and resume old host only when consistent. Never restore stale DB/state over newly published PDFs. Whole-host failover is not automatic; RPO/RTO unmeasured. No end-to-end migration on new VPS verified yet.
