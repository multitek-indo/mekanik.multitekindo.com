#!/bin/bash
set -Eeuo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
exec /usr/local/sbin/multitek-pdf rollback "$@"
