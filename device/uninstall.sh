#!/usr/bin/env bash
# Take the dashboard off a comma, over SSH, from your computer.
#
#   device/uninstall.sh <comma-ip>          stop it and take its line out of the boot script. The files stay.
#   device/uninstall.sh <comma-ip> --all    also delete /data/dashboard, including your bookmarks and backups.
set -euo pipefail
IP="${1:?usage: device/uninstall.sh <comma-ip> [--all]}"
SSH=(ssh -o ConnectTimeout=8)
[[ -n "${COMMA_SSH_KEY:-}" ]] && SSH+=(-i "$COMMA_SSH_KEY")
ALL=0
[[ "${2:-}" == "--all" ]] && ALL=1

"${SSH[@]}" "comma@$IP" "ALL=$ALL bash -s" <<'REMOTE'
set -eu
[ "$(cat /data/params/d/IsOffroad 2>/dev/null)" = 1 ] || { echo "The car is on, or the comma is still starting. Try again with the car off. Nothing was changed."; exit 1; }
f=/data/continue.sh
if grep -q '/data/dashboard/start[.]sh' $f; then
  grep -v '/data/dashboard/start[.]sh' $f > $f.dash
  bash -n $f.dash
  grep -q '^exec .*launch_openpilot[.]sh' $f.dash || { rm -f $f.dash; echo "$f looks unusual, so it was left alone."; exit 1; }
  chmod --reference=$f $f.dash
  mv $f.dash $f
  sync
  echo "It no longer starts at boot."
else
  echo "It was not set to start at boot."
fi
[ -x /data/dashboard/stop.sh ] && /data/dashboard/stop.sh || true
if [ "$ALL" = 1 ]; then rm -rf /data/dashboard; echo "Deleted /data/dashboard."; else echo "Files are still in /data/dashboard."; fi
REMOTE
