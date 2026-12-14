#!/usr/bin/env bash
# Research-only ephemeral service. Run on a reviewed Linux systemd host as root.
# No apt, Docker, production config, provider keys, public listener or permanent unit.
set -Eeuo pipefail
umask 077
export GIT_PAGER=cat
[[ $EUID == 0 ]] || { echo "Root required for transient unit"; exit 1; }
[[ $# == 1 && $1 == --pilot ]] || { echo "Usage: $0 --pilot"; exit 2; }
UPSTREAM=24d2ed53d4df3d2693700beae5c2db3a610e67e3
PORT=8888
PYTHON=$(command -v python3)
[[ -x $PYTHON ]] || exit 1
if ss -H -lnt "sport = :$PORT" | grep -q .; then
    echo "Port occupied; stop without changing any service"
    exit 1
fi
# StateDirectory is unique, allocated by systemd to a dynamic service account.
NAME="mtk-searxng-pilot-$(date +%s)-$$"
UNIT="$NAME.service"
STARTED=0
READY=0
cleanup() {
    if (( STARTED && ! READY )); then
        systemctl stop "$UNIT" || true
    fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
echo "Pilot unit: $UNIT"
echo "Upstream: $UPSTREAM"
echo "Port: 127.0.0.1:$PORT"
systemd-run --unit="$UNIT" \
    --property=DynamicUser=yes \
    --property="StateDirectory=$NAME" \
    --property=StateDirectoryMode=0700 \
    --property=ProtectSystem=strict \
    --property=ProtectHome=yes \
    --property=PrivateTmp=yes \
    --property=NoNewPrivileges=yes \
    --property='InaccessiblePaths=-/etc/tosbot-ai -/etc/multitek-document-pipeline.json -/etc/multitek-download-profiles.json' \
    --property=CPUQuota=100% \
    --property=MemoryMax=768M \
    --property=TasksMax=80 \
    --property=RuntimeMaxSec=1800 \
    --property=UMask=0077 \
    /bin/bash -Eeuo pipefail -c '
        cd "$STATE_DIRECTORY"
        export HOME="$STATE_DIRECTORY"
        export XDG_CACHE_HOME="$STATE_DIRECTORY/cache"
        export PIP_DISABLE_PIP_VERSION_CHECK=1
        export PIP_NO_CACHE_DIR=1
        export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
        git clone --filter=blob:none --no-checkout https://github.com/searxng/searxng.git src
        git -C src checkout --detach "$1"
        test "$(git -C src rev-parse HEAD)" = "$1"
        "$2" -m venv venv
        # Never install into the system Python. Missing wheels fail closed.
        venv/bin/python -m pip install --only-binary=:all: setuptools wheel pyyaml msgspec typing-extensions pybind11
        venv/bin/python -m pip install --only-binary=:all: --no-build-isolation -e ./src
        venv/bin/python -m pip check
        venv/bin/python - <<'"'"'PY'"'"'
import json, secrets
from pathlib import Path
# JSON is valid YAML; avoid shell interpolation of settings.
data = {
    "use_default_settings": {"engines": {"keep_only": ["bing", "duckduckgo"]}},
    "general": {"debug": False, "instance_name": "Multitek research", "enable_metrics": False},
    "search": {"formats": ["html", "json"], "autocomplete": "", "favicon_resolver": ""},
    "server": {"bind_address": "127.0.0.1", "port": 8888,
               "secret_key": secrets.token_hex(32), "limiter": False,
               "public_instance": False, "image_proxy": False},
    "valkey": {"url": False}
}
Path("settings.yml").write_text(json.dumps(data))
PY
        export SEARXNG_SETTINGS_PATH="$STATE_DIRECTORY/settings.yml"
        export SEARXNG_BIND_ADDRESS=127.0.0.1 SEARXNG_PORT=8888
        export SEARXNG_DEBUG=0 SEARXNG_DISABLE_ETC_SETTINGS=1
        cd src
        exec ../venv/bin/python -m searx.webapp
    ' pilot "$UPSTREAM" "$PYTHON"
STARTED=1
# Probe homepage only; no external search or provider request from this wrapper.
for (( i=0; i<120; i++ )); do
    if ! systemctl is-active --quiet "$UNIT"; then
        echo "Pilot failed before readiness"
        journalctl -u "$UNIT" -n 35 --no-pager
        exit 1
    fi
    if curl --noproxy '*' -fsS --max-time 2 -o /dev/null http://127.0.0.1:8888/; then
        # Confirm loopback listener and owning process belongs to this unit.
        LISTEN=$(ss -H -lntp "sport = :$PORT")
        if [[ $(printf '%s\n' "$LISTEN" | wc -l) != 1 ]] ||
           ! awk '$4=="127.0.0.1:8888" {ok=1} END {exit !ok}' <<<"$LISTEN"; then
            echo "Unexpected listener; stopping pilot"
            exit 1
        fi
        PID=$(systemctl show -p MainPID --value "$UNIT")
        [[ "$PID" =~ ^[1-9][0-9]*$ && "$LISTEN" == *"pid=$PID,"* ]] || {
            echo "Listener ownership mismatch"; exit 1;
        }
        READY=1
        echo "PILOT READY: $UNIT"
        echo "Run the separately authorized matched search benchmark on loopback port 8888."
        echo "Stop: systemctl stop $UNIT"
        echo "State retained under /var/lib/private/$NAME for review; no automatic deletion."
        exit 0
    fi
    sleep 5
done
echo "Pilot readiness budget exceeded"
journalctl -u "$UNIT" -n 35 --no-pager
exit 1
