#!/bin/bash
# One combined QA pass. No production DB, worker, timers or vendor requests.
# --install-deps is explicit: install CLI/browser dependencies on the host.
set -Eeuo pipefail
umask 077
APP=/home/mekanik/mekanik.multitekindo.com
REV="$1"
# Explicit research/feature checkout. Never install dependencies in this mode.
if [[ "${2:-}" == --isolated-checkout ]]; then
    [[ $# == 3 && "$3" == /var/tmp/mtk-discovery-v68.* ]] || exit 2
    APP="$3"
    GIT_READ=(git -C "$APP")
else
    GIT_READ=(runuser -u mekanik -- git -C "$APP")
fi
[[ "$REV" =~ ^[0-9a-f]{40}$ ]]
test "$(id -u)" = 0
test "$("${GIT_READ[@]}" rev-parse "$REV^{commit}")" = "$REV"
QA=$(mktemp -d /tmp/mtk-rev5-qa-XXXXXX)
SMOKE=$(mktemp -d /run/mtk-rev5-code-XXXXXX)
FIXTURE=$(mktemp -d /run/mtk-cross-mount-XXXXXX)
LOG=$(mktemp -d /tmp/mtk-rev5-logs-XXXXXX)
trap 'rc=$?; echo "QA LOG DIRECTORY: $LOG"; rm -rf -- "$QA" "$SMOKE" "$FIXTURE"; exit "$rc"' EXIT

if [ "${2:-}" = "--install-deps" ]; then
    "${GIT_READ[@]}" show "$REV:deploy/install-download-adapters.sh" > "$SMOKE/install-deps.sh"
    bash -n "$SMOKE/install-deps.sh"
    bash "$SMOKE/install-deps.sh" 2>&1 | tee "$LOG/dependencies.log"
    rm "$SMOKE/install-deps.sh"
fi

echo "========== UPSTREAM DEPENDENCY INVENTORY =========="
/opt/multitek-download-adapters/bin/python -I -c 'from importlib.metadata import version; import scrapy, parsel, playwright; print("Scrapy:",version("Scrapy"),"Parsel:",version("parsel"),"Playwright:",version("playwright"))'
echo "========== ISOLATED REGRESSION =========="
"${GIT_READ[@]}" archive "$REV" | tar -xf - -C "$QA"
chown -R mekanik:mekanik "$QA"
cd "$QA"
runuser -u mekanik -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$QA" MTK_PRERENDER_ENABLED=0 npm test > "$LOG/node.log" 2>&1 || { tail -60 "$LOG/node.log"; exit 1; }
tail -12 "$LOG/node.log"
runuser -u mekanik -- env -i PATH=/usr/local/bin:/usr/bin:/bin HOME="$QA" python3 -m unittest discover -s tests -p 'test_*.py' -v > "$LOG/python.log" 2>&1 || { tail -60 "$LOG/python.log"; exit 1; }
tail -12 "$LOG/python.log"

echo "========== ROOT-OWNED SMOKE CODE =========="
for F in document_pipeline.py document_health.py bulk_download.py download_adapters.py download_adapter_runner.py download_range.py download_intelligence.py document_pipeline_admin.py; do
    "${GIT_READ[@]}" show "$REV:scripts/$F" > "$SMOKE/$F"
done
for F in smoke_document_pipeline.py smoke_download_adapters.py; do
    "${GIT_READ[@]}" show "$REV:tests/$F" > "$SMOKE/$F"
done
python3 -m py_compile "$SMOKE/"*.py
chmod 0755 "$SMOKE"
chmod 0644 "$SMOKE/"*.py
mkdir -m 700 "$FIXTURE/manuals" "$FIXTURE/vault"

echo "========== CROSS-MOUNT PIPELINE SMOKE =========="
systemd-run \
    --unit="multitek-rev5-qa-$(date +%s)" --wait --pipe --collect --service-type=oneshot \
    --property=PrivateTmp=yes --property=PrivateDevices=yes --property=NoNewPrivileges=yes \
    --property=ProtectSystem=strict --property=ProtectKernelTunables=yes --property=ProtectKernelModules=yes \
    --property=ProtectControlGroups=yes --property=RestrictSUIDSGID=yes \
    --property="RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6" \
    --property="ReadWritePaths=$FIXTURE" --property="BindPaths=$FIXTURE/manuals $FIXTURE/vault" \
    --property=CPUQuota=80% --property=MemoryMax=1G --property=TasksMax=32 \
    --property=Nice=15 --property=UMask=0077 --property=TimeoutStartSec=300 \
    /usr/bin/python3 -E -s "$SMOKE/smoke_document_pipeline.py" "$FIXTURE" \
    2>&1 | tee "$LOG/pipeline-smoke.log"
grep -Fxq 'CROSS-MOUNT EXDEV REPRODUCED: PASS' "$LOG/pipeline-smoke.log"
grep -Fxq 'BULK JOB / DISCOVERY / REAL PDF INGESTION: PASS' "$LOG/pipeline-smoke.log"
grep -Fxq 'TYPICAL QUERY / CDN ROBOTS / REAL PDF INGESTION: PASS' "$LOG/pipeline-smoke.log"
grep -Fxq 'LOGIN REDIRECT ISOLATION / PUBLIC REDIRECT / PDF INGESTION: PASS' "$LOG/pipeline-smoke.log"
grep -Fxq 'V6 EARLY TOOL SELECTION / BATCH / REPORT / REAL PDF INGESTION: PASS' "$LOG/pipeline-smoke.log"
grep -Fxq 'V68 ADAPTIVE RANGE / RESTART RESUME / REAL PDF INGESTION: PASS' "$LOG/pipeline-smoke.log"
grep -Fxq 'V681 COMPLETE STAGING / INDEX BUSY / RESTART / ZERO REDOWNLOAD: PASS' "$LOG/pipeline-smoke.log"
grep -Fxq 'V61 ARCHIVE AUDIT / EXPLICIT PUBLICATION / ORIGINAL RETAINED: PASS' "$LOG/pipeline-smoke.log"
grep -Fxq 'ISOLATED SYSTEMD SMOKE: PASS' "$LOG/pipeline-smoke.log"

echo "========== REAL EXTERNAL TOOL SMOKE =========="
/usr/bin/python3 -E -s "$SMOKE/smoke_download_adapters.py" 2>&1 | tee "$LOG/adapters-smoke.log"
grep -Fxq 'PLAYWRIGHT / PARSEL / PUBLIC JSON DISCOVERY: PASS' "$LOG/adapters-smoke.log"
grep -Fxq 'ALL EXTERNAL DOWNLOAD ADAPTERS: SMOKE PASS' "$LOG/adapters-smoke.log"

echo "COMMIT: $REV"
echo "LOG: $LOG"
echo "V6.8.1 PRODUCTION HARDENING: ALL QA PASS"
