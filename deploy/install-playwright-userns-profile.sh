#!/bin/bash
# Enable Chromium's own user-namespace sandbox on Ubuntu with a narrowly
# scoped AppArmor exception. No global sysctl or sandbox-disable flags.
set -Eeuo pipefail
umask 077
test "$(id -u)" = 0
BIN="$1"
PROFILE=/etc/apparmor.d/multitek-playwright-headless
NAME=multitek-playwright-headless
test -x /usr/sbin/apparmor_parser
echo "========== USER NAMESPACE DIAGNOSTICS =========="
sysctl kernel.apparmor_restrict_unprivileged_userns
sysctl user.max_user_namespaces
sysctl kernel.unprivileged_userns_clone 2>/dev/null || true
journalctl -k -b --no-pager -o cat |
    grep -Ei 'apparmor="DENIED".*(userns|chrome-headless)|userns_create' |
    tail -20 || true

# Do not modify policy if the relevant AppArmor restriction is not enabled.
test "$(sysctl -n kernel.apparmor_restrict_unprivileged_userns)" = 1 || {
    echo "HOLD: AppArmor userns restriction is not enabled; investigate other sandbox causes"
    exit 1
}
test "$(sysctl -n user.max_user_namespaces)" -gt 0
if [ -e /proc/sys/kernel/unprivileged_userns_clone ]; then
    test "$(sysctl -n kernel.unprivileged_userns_clone)" = 1
fi
python3 - "$BIN" <<'PY'
import os,re,stat,sys
from pathlib import Path
value=sys.argv[1]
if not re.fullmatch(r"/opt/multitek-download-adapters/browsers/chromium_headless_shell-[0-9]+/chrome-headless-shell-linux64/chrome-headless-shell",value):
    raise SystemExit("Unexpected Chromium executable path")
p=Path(value)
for q in (p,*p.parents):
    st=q.lstat()
    if st.st_uid!=0 or st.st_mode&0o022:
        raise SystemExit("Untrusted ownership or writable path: "+str(q))
    if q==p:
        if not stat.S_ISREG(st.st_mode) or not st.st_mode&0o111:
            raise SystemExit("Not a regular executable")
    elif not stat.S_ISDIR(st.st_mode):
        raise SystemExit("Not a trusted directory: "+str(q))
print("ROOT-OWNED EXACT CHROMIUM PATH: VERIFIED")
PY
TMP=$(mktemp /etc/apparmor.d/.mtk-playwright-XXXXXX)
trap 'rm -f "$TMP"' EXIT
cat > "$TMP" <<EOF
abi <abi/4.0>,
include <tunables/global>

profile $NAME $BIN flags=(unconfined) {
    userns,
}
EOF
# Never overwrite a different existing administrator policy.
if [ -e "$PROFILE" ] || [ -L "$PROFILE" ]; then
    test ! -L "$PROFILE"
    test "$(stat -c %u "$PROFILE")" = 0
    cmp -s "$TMP" "$PROFILE" || {
        echo "HOLD: Existing Multitek AppArmor profile differs; review before replacing"
        exit 1
    }
fi
/usr/sbin/apparmor_parser -Q -T "$TMP"
if [ ! -e "$PROFILE" ]; then
    chmod 0644 "$TMP"
    # Atomic same-directory installation, without overwriting another policy.
    ln "$TMP" "$PROFILE"
    if ! /usr/sbin/apparmor_parser -r -T "$PROFILE"; then
        rm -f "$PROFILE"
        exit 1
    fi
else
    /usr/sbin/apparmor_parser -r -T "$PROFILE"
fi
echo "========== PROFILE LOADED =========="
grep -F "$NAME " /sys/kernel/security/apparmor/profiles
echo "GLOBAL USERNS RESTRICTION: $(sysctl -n kernel.apparmor_restrict_unprivileged_userns)"
echo "CHROMIUM USERNS PROFILE: INSTALLED"
echo "Chromium sandbox and systemd network/filesystem isolation must still pass real smoke QA."
