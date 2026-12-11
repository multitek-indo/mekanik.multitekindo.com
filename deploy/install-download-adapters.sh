#!/bin/bash
# Explicit root-only dependency installation for the isolated adapter runner.
# Does not enable or restart Multitek application services.
set -Eeuo pipefail
umask 022
test "$(id -u)" = 0
export DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l
apt-get update
apt-get install -y --no-install-recommends httrack wget aria2 python3-venv
VENV=/opt/multitek-download-adapters
test ! -L "$VENV"
if [ ! -d "$VENV" ]; then
    python3 -m venv "$VENV"
fi
test "$(stat -c %u "$VENV")" = 0
"$VENV/bin/python" -m pip install --disable-pip-version-check 'Scrapy>=2.13,<3' 'playwright>=1.50,<2'
PLAYWRIGHT_BROWSERS_PATH="$VENV/browsers" \
    "$VENV/bin/python" -m playwright install --with-deps chromium
"$VENV/bin/python" -m pip check
"$VENV/bin/python" -m pip freeze > "$VENV/requirements-installed.txt"
if ! id mtk-download-adapter >/dev/null 2>&1; then
    useradd --system --no-create-home --shell /usr/sbin/nologin mtk-download-adapter
fi
test "$(id -u mtk-download-adapter)" -ne 0
test "$(id -u mtk-download-adapter)" != "$(id -u mekanik)"
test "$(id -u mtk-download-adapter)" != "$(id -u mtk-docworker)"
chown -R root:root "$VENV"
chmod -R go-w "$VENV"
for tool in httrack wget aria2c; do command -v "$tool"; done
"$VENV/bin/python" -c 'import scrapy, playwright; print("Scrapy",scrapy.__version__,"Playwright import OK")'
echo "ADAPTER DEPENDENCIES: INSTALLED"
