#!/bin/bash
# Run as root ONLY after isolated QA/merge, during idle maintenance.
set -Eeuo pipefail
umask 077
APP=/home/mekanik/mekanik.multitekindo.com
MOUNT=/home/office.multititekindo.com
DB="$MOUNT/mechanic-hub-data/database"
VAULT="$MOUNT/document-pipeline-private"
CONTROL=/var/lib/multitek-document-pipeline
LIB=/usr/local/libexec/multitek-document-pipeline
REV="$1"
[[ "$REV" =~ ^[0-9a-f]{40}$ ]]
test "$(id -u)" = 0
mountpoint -q "$MOUNT"
test "$(runuser -u mekanik -- git -C "$APP" rev-parse HEAD)" = "$REV"
test -z "$(runuser -u mekanik -- git -C "$APP" status --porcelain --untracked-files=no)"
test -f "$DB/.incremental.lock"
test -f "$DB/.bulk-index.lock"
for t in qpdf pdfinfo pdftoppm pdftotext mutool curl setfacl python3
do
 command -v "$t" >/dev/null
done
if systemctl is-active --quiet multitek-mechanic-document-pipeline.service; then
 echo "HOLD: pipeline worker active";exit 1
fi
if ! id mtk-docworker >/dev/null 2>&1; then
 useradd --system --no-create-home --shell /usr/sbin/nologin mtk-docworker
fi
if ! id mtk-download-adapter >/dev/null 2>&1; then
 useradd --system --no-create-home --shell /usr/sbin/nologin mtk-download-adapter
fi
for d in "$VAULT" "$VAULT/originals" "$VAULT/candidates" "$VAULT/incoming" "$LIB" "$CONTROL" "$CONTROL/exports" "$CONTROL/requests"; do
 test ! -L "$d"
 install -d -o root -g root -m 0700 "$d"
 setfacl -b -k "$d"
done
chown root:mekanik "$CONTROL" "$CONTROL/exports" "$CONTROL/requests"
chmod 0750 "$CONTROL" "$CONTROL/exports"
chmod 0730 "$CONTROL/requests"
chmod 0755 "$LIB"
put() {
 local src="$1" dest="$2" mode="$3" tmp
 test ! -L "$dest"
 tmp=$(mktemp)
 runuser -u mekanik -- git -C "$APP" show "$REV:$src" >"$tmp"
 install -o root -g root -m "$mode" "$tmp" "$dest"
 rm -f "$tmp"
}
put scripts/document_pipeline.py "$LIB/document_pipeline.py" 0644
put scripts/document_health.py "$LIB/document_health.py" 0644
put scripts/bulk_download.py "$LIB/bulk_download.py" 0644
put scripts/download_intelligence.py "$LIB/download_intelligence.py" 0644
# Read-only per-job reports; root creates and replaces files atomically.
test ! -L "$CONTROL/bulk-reports"
install -d -o root -g mekanik -m 0750 "$CONTROL/bulk-reports"
setfacl -b -k "$CONTROL/bulk-reports"
if [ ! -e /etc/multitek-download-profiles.json ]; then
 put deploy/download-profiles.example.json /etc/multitek-download-profiles.json 0644
fi
put scripts/download_adapters.py "$LIB/download_adapters.py" 0644
put scripts/download_range.py "$LIB/download_range.py" 0644
put scripts/download_adapter_runner.py "$LIB/download_adapter_runner.py" 0644
put deploy/document-pipeline.service /etc/systemd/system/multitek-mechanic-document-pipeline.service 0644
put deploy/document-pipeline.timer /etc/systemd/system/multitek-mechanic-document-pipeline.timer 0644
if [ ! -e /etc/multitek-document-pipeline.json ]; then
 put deploy/document-pipeline.example.json /etc/multitek-document-pipeline.json 0600
fi
install -d -o root -g root -m 0755 /etc/systemd/system/multitek-mechanic-admin.service.d
put deploy/document-pipeline-admin.conf /etc/systemd/system/multitek-mechanic-admin.service.d/30-document-pipeline.conf 0644
systemd-analyze verify /etc/systemd/system/multitek-mechanic-document-pipeline.service /etc/systemd/system/multitek-mechanic-document-pipeline.timer
systemctl daemon-reload
echo "INSTALL FILES PASS — enable timer only after portal/admin restart and verification."
