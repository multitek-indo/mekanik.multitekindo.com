#!/usr/bin/env bash
# Isolated native mapping diagnosis of the retained pilot. No installs or internet.
set -Eeuo pipefail
umask 077
export SYSTEMD_PAGER=cat
[[ $EUID == 0 ]] || { echo "Root required for transient unit"; exit 1; }
[[ $# == 1 && $1 =~ ^mtk-searxng-pilot-[0-9]+-[0-9]+$ ]] || {
    echo "Usage: $0 mtk-searxng-pilot-TIMESTAMP-PID"; exit 2;
}
NAME=$1
PILOT="/var/lib/private/$NAME"
if systemctl is-active --quiet "$NAME.service"; then
    echo "Original pilot active; refusing concurrent diagnosis"; exit 1
fi
[[ -d "$PILOT/venv" && ! -L "$PILOT" ]] || {
    echo "Retained pilot unavailable"; exit 1;
}
CODE=$(cat <<'PY'
import errno
import mmap
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(os.environ["STATE_DIRECTORY"])
print("Diagnostic UID:", os.getuid(), "State:", root, flush=True)
print("Security label:", Path("/proc/self/attr/current").read_text().strip(), flush=True)
paths = sorted(root.glob("venv/lib/python*/site-packages/msgspec/_core*.so"))
if len(paths) != 1:
    sys.exit("Expected exactly one retained msgspec native library")
library = paths[0]
def probe(label, path, offset=0, length=4096):
    print("\nCASE:", label, path, flush=True)
    st = path.stat()
    print("UID/GID:", st.st_uid, st.st_gid, "mode:", oct(stat.S_IMODE(st.st_mode)))
    print("ST_NOEXEC:", bool(os.statvfs(path).f_flag & os.ST_NOEXEC), flush=True)
    subprocess.run(["/usr/bin/findmnt", "-T", str(path), "-o", "TARGET,SOURCE,FSTYPE,OPTIONS"], check=False)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:
        print("OPEN: FAIL", exc.errno, errno.errorcode.get(exc.errno), flush=True)
        return False
    try:
        length = min(length, st.st_size - offset)
        ok = True
        for name, prot in [("READ", mmap.PROT_READ),
                           ("READ_EXEC", mmap.PROT_READ | mmap.PROT_EXEC)]:
            try:
                with mmap.mmap(fd, length, flags=mmap.MAP_PRIVATE,
                               prot=prot, offset=offset):
                    pass  # Map only; never call mapped machine code.
                print("MMAP", name, "PASS", flush=True)
            except OSError as exc:
                print("MMAP", name, "FAIL", exc.errno,
                      errno.errorcode.get(exc.errno), flush=True)
                ok = False
        return ok
    finally:
        os.close(fd)

probe("SYSTEM_INTERPRETER", Path(sys.executable).resolve())
with tempfile.NamedTemporaryFile(dir=root, prefix="mapdiag-") as f:
    f.write(b"\0" * 4096)
    f.flush()
    probe("STATE_SYNTHETIC", Path(f.name))
ok = probe("MSGSPEC_CODE_SEGMENT", library, offset=0x6000, length=0x40f2d)
if ok:
    print("\n===== IMPORT RETEST AS DYNAMIC USER (OFFLINE) =====", flush=True)
    try:
        r = subprocess.run([str(root / "venv/bin/python"), "-I", "-B", "-c",
                            "import msgspec; print('MSGSPEC_IMPORT_PASS')"],
                           timeout=15, check=False)
        print("IMPORT_EXIT:", r.returncode, flush=True)
    except OSError as exc:
        print("IMPORT_LAUNCH_FAIL:", exc.errno, errno.errorcode.get(exc.errno), flush=True)
    except subprocess.TimeoutExpired:
        print("IMPORT_TIMEOUT", flush=True)
else:
    print("Import skipped after mapping failure.", flush=True)
print("\nMAPPING_DIAGNOSTIC_COMPLETED", flush=True)
PY
)
echo "===== SAME STATE DIRECTORY / NEW ISOLATED DIAGNOSTIC UNIT ====="
systemd-run --wait --pipe --collect --expand-environment=no \
    --unit="mtk-sx-mapdiag-$(date +%s)-$$" \
    --property=DynamicUser=yes \
    --property="StateDirectory=$NAME" \
    --property=StateDirectoryMode=0700 \
    --property=ProtectSystem=strict \
    --property=ProtectHome=yes \
    --property=PrivateTmp=yes \
    --property=PrivateNetwork=yes \
    --property=NoNewPrivileges=yes \
    --property='InaccessiblePaths=-/etc/tosbot-ai -/etc/multitek-document-pipeline.json -/etc/multitek-download-profiles.json' \
    --property=CPUQuota=100% \
    --property=MemoryMax=256M \
    --property=TasksMax=30 \
    --property=RuntimeMaxSec=90 \
    --property=UMask=0077 \
    /usr/bin/python3 -I -S -B -u -c "$CODE"
