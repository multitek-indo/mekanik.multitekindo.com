#!/usr/bin/env bash
# Legacy 11434 pilot kept for rollback. PR #33 uses pdf_pilot.py with a separate transient service.
# Do not run the legacy pilot alongside the reader or use this script to stop the new service.
set -euo pipefail
umask 077
unit=ollama.service
dir=/etc/systemd/system/ollama.service.d
conf=$dir/90-multitek-pilot.conf
state=/var/lib/multitek-ollama-pilot
die(){ echo "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || die "Run as root"
case "${1:-plan}" in
plan)
  nproc; free -h; lsblk -o NAME,TYPE,SIZE,FSTYPE,MOUNTPOINTS
  cat /sys/fs/cgroup/cgroup.controllers
  systemctl show "$unit" -p LoadState -p ActiveState -p User -p ControlGroup
  command -v ollama && ollama --version
  ;;
apply)
  [[ ${2:-} == --dedicated ]] || die "Confirm dedicated instance with --dedicated"
  dev=${3:-}
  [[ -b "$dev" ]] || die "Supply verified model backing block device"
  [[ $(stat -fc %T /sys/fs/cgroup) == cgroup2fs ]] || die "Require cgroup v2"
  for c in cpu memory io; do grep -qw "$c" /sys/fs/cgroup/cgroup.controllers || die "Missing controller $c"; done
  [[ $(systemctl show "$unit" -p LoadState --value) == loaded ]] || die "Install native Ollama first"
  [[ $(awk '/MemAvailable:/ {print $2}' /proc/meminfo) -ge 5242880 ]] || die "Require 5 GiB available before pilot"
  [[ ! -e "$state" && ! -L "$state" && ! -e "$conf" && ! -L "$conf" ]] || die "Existing pilot state or override"
  mkdir -m 700 "$state"
  systemctl is-active "$unit" > "$state/prior" || true
  mkdir -p "$dir"
  cat > "$state/config" <<EOF
[Service]
Environment=OLLAMA_HOST=127.0.0.1:11434
Environment=OLLAMA_NO_CLOUD=1
Environment=OLLAMA_NUM_PARALLEL=1
Environment=OLLAMA_MAX_LOADED_MODELS=1
Environment=OLLAMA_MAX_QUEUE=1
Environment=OLLAMA_KEEP_ALIVE=30s
CPUAccounting=yes
MemoryAccounting=yes
IOAccounting=yes
CPUQuota=150%
CPUWeight=20
MemoryHigh=3G
MemoryMax=4G
MemorySwapMax=0
IOWeight=20
IOReadBandwidthMax=$dev 40M
IOWriteBandwidthMax=$dev 10M
Nice=10
Restart=no
EOF
  install -m 0644 "$state/config" "$conf"
  systemctl daemon-reload
  systemctl restart "$unit" || { systemctl stop "$unit"; die "Startup failed; rollback required"; }
  cg=$(systemctl show "$unit" -p ControlGroup --value)
  base=/sys/fs/cgroup$cg
  [[ -n "$cg" && $(cat "$base/memory.max") == 4294967296 && $(cat "$base/memory.swap.max") == 0 ]] || { systemctl stop "$unit"; die "Limits not effective; rollback required"; }
  awk '{exit !($1/$2==1.5)}' "$base/cpu.max" || { systemctl stop "$unit"; die "CPU limit mismatch"; }
  grep -q 'rbps=40000000\|rbps=41943040' "$base/io.max" && grep -q 'wbps=10000000\|wbps=10485760' "$base/io.max" || { systemctl stop "$unit"; die "IO limits not effective"; }
  listeners=$(ss -H -ltn 'sport = :11434' | awk '{print $4}')
  [[ "$listeners" == '127.0.0.1:11434' ]] || { systemctl stop "$unit"; die "Unexpected listener; rollback required"; }
  echo "Pilot limits installed; verify loopback and model store before inference."
  ;;
monitor)
  [[ -f "$state/config" ]] || die "Pilot not installed"
  cg=$(systemctl show "$unit" -p ControlGroup --value)
  [[ -n "$cg" ]] || die "Ollama not running"
  base=/sys/fs/cgroup$cg
  initial=$(awk '$1=="oom_kill"{print $2}' "$base/memory.events")
  while systemctl is-active --quiet "$unit"; do
    avail=$(awk '/MemAvailable:/{print $2}' /proc/meminfo)
    echo "$(date -Is) available_kib=$avail memory_bytes=$(cat "$base/memory.current") peak_bytes=$(cat "$base/memory.peak" 2>/dev/null || echo NA)"
    cat "$base/cpu.stat" "$base/io.stat" "$base/memory.events"
    cat /proc/pressure/{cpu,memory,io}
    oom=$(awk '$1=="oom_kill"{print $2}' "$base/memory.events")
    if [[ $avail -lt 1048576 || $oom -gt $initial ]] || ! systemctl is-active --quiet multitek-mechanic-hub.service || ! systemctl is-active --quiet multitek-mechanic-admin.service; then
      systemctl stop "$unit"; die "Emergency stop: resource or service health"
    fi
    sleep 1
  done
  ;;
stop) systemctl stop "$unit";;
rollback)
  [[ -f "$state/config" ]] && cmp -s "$state/config" "$conf" || die "Override changed or missing; manual review required"
  systemctl stop "$unit"
  rm -- "$conf"
  systemctl daemon-reload
  mv "$state" "$state.rolled-back.$(date +%s)"
  echo "Override removed. Ollama remains stopped; restore prior running state manually if safe."
  ;;
*) die "Usage: $0 plan|apply --dedicated /dev/DEVICE|monitor|stop|rollback";;
esac
