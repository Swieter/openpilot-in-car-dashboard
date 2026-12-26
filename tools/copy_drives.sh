#!/usr/bin/env bash
# Copy recorded drives from a comma to this folder's logs/ over SSH, so they can be replayed.
# Copy only: nothing on the comma is changed or deleted.
#
#   tools/copy_drives.sh <comma-ip>                      every drive still on the comma
#   tools/copy_drives.sh <comma-ip> 0000012a             drives whose name contains this
#   tools/copy_drives.sh <comma-ip> 0000012a --video     camera files too
#
# Needs SSH on (Settings > developer) with your GitHub username as the SSH key source. Set COMMA_SSH_KEY if your key is
# not one that ssh finds by itself.
#
# These files hold your VIN, your routes and more. logs/ is ignored by git; keep it that way.
set -euo pipefail

IP="${1:?usage: tools/copy_drives.sh <comma-ip> [drive] [--video]}"
FILTER="${2:-}"
[[ "$FILTER" == "--video" ]] && FILTER=""
VIDEO=0
for a in "$@"; do [[ "$a" == "--video" ]] && VIDEO=1; done

REMOTE_ROOT=/data/media/0/realdata
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SSH_OPTS=(-o ConnectTimeout=8 -o ServerAliveInterval=15 -o ControlMaster=auto -o ControlPath=/tmp/comma-ssh-%r@%h -o ControlPersist=120)
[[ -n "${COMMA_SSH_KEY:-}" ]] && SSH_OPTS+=(-i "$COMMA_SSH_KEY")
SSH=(ssh "${SSH_OPTS[@]}" "comma@$IP")

echo "Connecting to comma@$IP ..."
# List segment folders that have a finished rlog (skip ones still being written).
SEGS="$("${SSH[@]}" "cd $REMOTE_ROOT && for d in *--*; do
  [ -d \"\$d\" ] || continue
  ls \"\$d\"/*.lock >/dev/null 2>&1 && continue
  ls \"\$d\"/rlog* >/dev/null 2>&1 && echo \"\$d\"
done" | grep -- "${FILTER}" | sort -t- -k1,1 -k5,5n || true)"

if [[ -z "$SEGS" ]]; then
  echo "No finished segments found${FILTER:+ matching '$FILTER'}."
  exit 0
fi
echo "$(echo "$SEGS" | wc -l | tr -d ' ') segments to check."

HAVE_RSYNC=0
"${SSH[@]}" 'command -v rsync >/dev/null' && command -v rsync >/dev/null && HAVE_RSYNC=1

INCLUDES=(rlog.zst rlog.bz2 rlog qlog.zst qlog.bz2 qlog)
[[ $VIDEO == 1 ]] && INCLUDES+=(qcamera.ts fcamera.hevc ecamera.hevc dcamera.hevc)

copied=0; skipped=0
while read -r seg <&3; do
  route="${seg%--*}"
  dest="$REPO/logs/${route}/${seg}"
  mkdir -p "$dest"
  for f in "${INCLUDES[@]}"; do
    if [[ -s "$dest/$f" ]]; then skipped=$((skipped+1)); continue; fi
    if "${SSH[@]}" "test -f $REMOTE_ROOT/$seg/$f"; then
      echo "  $seg/$f"
      if [[ $HAVE_RSYNC == 1 ]]; then
        rsync -t --partial -e "ssh ${SSH_OPTS[*]}" "comma@$IP:$REMOTE_ROOT/$seg/$f" "$dest/$f"
      else
        scp -q "${SSH_OPTS[@]}" "comma@$IP:$REMOTE_ROOT/$seg/$f" "$dest/$f.part" && mv "$dest/$f.part" "$dest/$f"
      fi
      copied=$((copied+1))
    fi
  done
  rmdir "$dest" 2>/dev/null || true
done 3<<< "$SEGS"

echo "Done. Copied $copied files, $skipped already here. Logs are in $REPO/logs/"
