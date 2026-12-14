#!/usr/bin/env bash
# Bounded research-only host QA. Named transient unit is stopped on exit/INT/TERM.
set -Eeuo pipefail
umask 077
export GIT_PAGER=cat SYSTEMD_PAGER=cat
[[ $EUID == 0 ]] || { echo "Root required for isolated transient unit"; exit 1; }
[[ $# == 1 && ( $1 == SUPUMOTOR || $1 == FENGGUANJIA ) ]] || {
    echo "Usage: $0 SUPUMOTOR|FENGGUANJIA"; exit 2;
}
VENDOR=$1
REPO=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
REV=$(git -C "$REPO" rev-parse HEAD)
STATE=mtk-v68-range-qa-20261214
exec 9>/run/lock/mtk-v68-range-qa.lock
flock -n 9 || { echo "Another range QA holds the lock"; exit 1; }
if systemctl is-active --quiet run-p517851-i511553.service; then
    echo "Previous Fengguanjia pilot is still active; stop it before retrying."
    exit 1
fi
command -v qpdf >/dev/null
OUT=$(mktemp -d /var/tmp/mtk-range-short.XXXXXX)
STAGE=$(mktemp -d /run/mtk-range-qa.XXXXXX)
UNIT=""
cleanup() {
    if [[ -n "$UNIT" ]]; then
        systemctl stop "$UNIT" || true
    fi
    rm -rf -- "$STAGE"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
git -C "$REPO" archive "$REV" research/adaptive_range_pilot.py \
    scripts/bulk_download.py scripts/download_intelligence.py scripts/download_range.py \
    | tar -xf - -C "$STAGE"
chmod 755 "$STAGE" "$STAGE/research" "$STAGE/scripts"
chmod 644 "$STAGE"/research/*.py "$STAGE"/scripts/*.py
run_qa() {
    systemd-run --wait --pipe --collect --quiet --expand-environment=no \
        --unit="$UNIT" \
        --property=DynamicUser=yes \
        --property=ProtectSystem=strict \
        --property=ProtectHome=yes \
        --property=PrivateTmp=yes \
        --property=NoNewPrivileges=yes \
        --property=UMask=0077 \
        --property=MemoryMax=256M \
        --property=CPUQuota=100% \
        --property=RuntimeMaxSec=180 \
        --property=TimeoutStopSec=5 \
        --property=KillMode=control-group \
        --property='InaccessiblePaths=-/etc/tosbot-ai -/etc/multitek-document-pipeline.json -/etc/multitek-download-profiles.json' \
        "$@"
}
UNIT="mtk-v68-range-test-$(date +%s)-$$.service"
echo "Offline unit: $UNIT"
run_qa --property=PrivateNetwork=yes \
    /usr/bin/python3 -B "$STAGE/research/adaptive_range_pilot.py" --self-test &
wait "$!"
UNIT="mtk-v68-range-live-$(date +%s)-$$.service"
echo "Live unit: $UNIT"
echo "Vendor: $VENDOR | Commit: $REV"
echo "Results: $OUT"
run_qa --property="StateDirectory=$STATE" --property=StateDirectoryMode=0700 \
    /usr/bin/python3 -B -u "$STAGE/research/adaptive_range_pilot.py" \
    --live --vendor "$VENDOR" > "$OUT/$VENDOR.json" &
wait "$!"
cat "$OUT/$VENDOR.json"
echo "Quarantine: /var/lib/private/$STATE/$VENDOR"
echo "Production changes: NONE"
