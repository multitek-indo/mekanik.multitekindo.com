#!/bin/bash
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
DIR=$(cd -- "$(dirname -- "$0")" && pwd -P)
exec /usr/bin/python3 -I "$DIR/pdf_release.py" rollback "$@"
