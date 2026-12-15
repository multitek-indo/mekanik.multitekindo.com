#!/usr/bin/env bash
# Research-only ephemeral service. Run on a reviewed Linux systemd host as root.
# No apt, Docker, production config, provider keys, public listener or permanent unit.
set -Eeuo pipefail
umask 077
export GIT_PAGER=cat
[[ $EUID == 0 ]] || { echo "Root required for transient unit"; exit 1; }
[[ $# -ge 1 && $# -le 2 && $1 == --pilot ]] || { echo "Usage: $0 --pilot [retained-pilot-name]"; exit 2; }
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
STATE="$NAME"
if [[ $# == 2 ]]; then
    [[ $2 =~ ^mtk-searxng-pilot-[0-9]+-[0-9]+$ ]] || exit 2
    STATE="$2"
    if systemctl is-active --quiet "$STATE.service"; then
        echo "Retained pilot active; refusing concurrent use"; exit 1
    fi
    [[ -d /var/lib/private/$STATE/src/.git && ! -L /var/lib/private/$STATE ]] || {
        echo "Retained source unavailable"; exit 1;
    }
fi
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
systemd-run --expand-environment=no --unit="$UNIT" \
    --property=DynamicUser=yes \
    --property="StateDirectory=$STATE" \
    --property=StateDirectoryMode=0700 \
    --property=ProtectSystem=strict \
    --property=ProtectHome=yes \
    --property='TemporaryFileSystem=/opt:rw,exec,nosuid,nodev,mode=1777,size=512M' \
    --property=PrivateTmp=yes \
    --property=NoNewPrivileges=yes \
    --property='InaccessiblePaths=-/etc/tosbot-ai -/etc/multitek-document-pipeline.json -/etc/multitek-download-profiles.json' \
    --property=CPUQuota=100% \
    --property=MemoryMax=1G \
    --property=TasksMax=80 \
    --property=RuntimeMaxSec=1800 \
    --property=UMask=0077 \
    /bin/bash -Eeuo pipefail -c '
        # StateDirectory remains noexec; application lives in the private tmpfs.
        APP=$(mktemp -d /opt/mtk-searxng-app.XXXXXX)
        export APP
        "$2" -I -S -B -u - <<'"'"'PY'"'"'
import mmap, os, tempfile
from pathlib import Path
app = Path(os.environ["APP"])
state = Path(os.environ["STATE_DIRECTORY"])
print("STATE_NOEXEC:", bool(os.statvfs(state).f_flag & os.ST_NOEXEC), flush=True)
if os.statvfs(app).f_flag & os.ST_NOEXEC:
    raise SystemExit("APP_PREFLIGHT_FAIL: executable mount unavailable")
with tempfile.NamedTemporaryFile(dir=app) as f:
    f.write(b"\0"*4096)
    f.flush()
    with mmap.mmap(f.fileno(),4096,flags=mmap.MAP_PRIVATE,prot=mmap.PROT_READ|mmap.PROT_EXEC):
        pass
print("APP_READ_EXEC_MMAP: PASS", flush=True)
PY
        cd "$APP"
        export HOME="$STATE_DIRECTORY"
        export XDG_CACHE_HOME="$STATE_DIRECTORY/cache"
        export PIP_DISABLE_PIP_VERSION_CHECK=1
        export PIP_NO_CACHE_DIR=1
        export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
        if [[ "$3" == reuse ]]; then
            cp -a "$STATE_DIRECTORY/src" ./src
            echo "RETAINED_SOURCE_REUSED"
        else
            git clone --filter=blob:none --no-checkout https://github.com/searxng/searxng.git src
            git -C src checkout --detach "$1"
        fi
        test "$(git -C src rev-parse HEAD)" = "$1"
        git -C src diff --quiet HEAD --
        git -C src diff --cached --quiet
        "$2" -m venv venv
        # Never install into the system Python. Missing wheels fail closed.
        export PIP_CONFIG_FILE=/dev/null
        # The upstream checkout is a Python package tree and webapp.py has a
        # module entry point. For this research pilot, no editable install,
        # setup.py develop, build isolation or package metadata is necessary.
        unset PYTHONPATH PYTHONHOME PYTHONSAFEPATH
        venv/bin/python -m pip install --only-binary=:all: -r src/requirements.txt
        venv/bin/python -m pip check
        venv/bin/python -I -B -c "import msgspec; print(\"MSGSPEC_IMPORT_PASS\", flush=True)"
        test -f src/searx/webapp.py
        test -f src/searx/settings.yml
        test -f src/searx/data/engine_traits.json
        echo "DEPENDENCIES_PASS; EDITABLE_INSTALL_SKIPPED"
        venv/bin/python - <<'"'"'PY'"'"'
import json, os, secrets
from pathlib import Path
# JSON is valid YAML; avoid shell interpolation of settings.
data = {
    "use_default_settings": {"engines": {"keep_only": ["duckduckgo"]}},
    # Keep the same actual upstream for the timeout retest; no engine rotation.
    "engines": [{"name": "duckduckgo", "disabled": False, "timeout": 12.0}],
    "outgoing": {"request_timeout": 12.0, "max_request_timeout": 15.0},
    "general": {"debug": False, "instance_name": "Multitek research", "enable_metrics": False},
    "search": {"formats": ["html", "json"], "autocomplete": "", "favicon_resolver": ""},
    "server": {"bind_address": "127.0.0.1", "port": 8888,
               "secret_key": secrets.token_hex(32), "limiter": False,
               "public_instance": False, "image_proxy": False},
    "valkey": {"url": False}
}
Path(os.environ["STATE_DIRECTORY"], "settings-pilot-v2.yml").write_text(json.dumps(data))
PY
        export SEARXNG_SETTINGS_PATH="$STATE_DIRECTORY/settings-pilot-v2.yml"
        export SEARXNG_BIND_ADDRESS=127.0.0.1 SEARXNG_PORT=8888
        export SEARXNG_DEBUG=0 SEARXNG_DISABLE_ETC_SETTINGS=1
        cd src
        ../venv/bin/python -B -u -c "from searx import get_setting; e=get_setting(\"engines\"); assert len(e)==1 and e[0][\"name\"]==\"duckduckgo\" and not e[0].get(\"disabled\",False) and e[0][\"timeout\"]==12.0; print(\"SEARCH_CONFIG_PASS: duckduckgo timeout=12s max=15s\"); assert get_setting(\"outgoing.max_request_timeout\")==15.0"
        echo "STARTING_PINNED_SOURCE_MODULE"
        exec ../venv/bin/python -B -u -m searx.webapp
    ' pilot "$UPSTREAM" "$PYTHON" "$(if [[ $# == 2 ]]; then echo reuse; else echo fresh; fi)"
STARTED=1
# Probe homepage only; no external search or provider request from this wrapper.
for (( i=0; i<120; i++ )); do
    if ! systemctl is-active --quiet "$UNIT"; then
        echo "Pilot failed before readiness"
        journalctl -u "$UNIT" -n 120 --no-pager
        exit 1
    fi
    if curl --noproxy '*' -fs --max-time 2 -o /dev/null http://127.0.0.1:8888/; then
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
        echo "State retained under /var/lib/private/$STATE; private application tmpfs disappears on stop."
        exit 0
    fi
    sleep 5
done
echo "Pilot readiness budget exceeded"
journalctl -u "$UNIT" -n 120 --no-pager
exit 1
