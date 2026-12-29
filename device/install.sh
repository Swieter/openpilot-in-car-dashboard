#!/usr/bin/env bash
# Install or update the dashboard on a comma, over SSH, from your computer.
#
#   device/install.sh <comma-ip>               copy the files and start it. It stays off after a restart.
#   device/install.sh <comma-ip> --autostart   the same, and start it whenever the comma boots.
#
# Touches only /data/dashboard and, with --autostart, one added line in /data/continue.sh (the comma's own boot
# script). openpilot itself is not changed. device/uninstall.sh takes it all back out.
#
# Needs SSH on (Settings > developer) with your GitHub username as the SSH key source. Set COMMA_SSH_KEY if your key
# is not one that ssh finds by itself. The car must be off.
set -euo pipefail

IP="${1:?usage: device/install.sh <comma-ip> [--autostart]}"
AUTO=0
[[ "${2:-}" == "--autostart" ]] && AUTO=1
HERE="$(cd "$(dirname "$0")/.." && pwd)"
SSH=(ssh -o ConnectTimeout=8)
[[ -n "${COMMA_SSH_KEY:-}" ]] && SSH+=(-i "$COMMA_SSH_KEY")
FILES=(server.py state.py limits.py van.py overlay.py video.py index.html phone.html)
for f in "$HERE"/dashboard/vehicles/*.py; do FILES+=("vehicles/$(basename "$f")"); done

echo "Checking the comma ..."
"${SSH[@]}" "comma@$IP" 'bash -s' <<'REMOTE'
set -eu
[ -d /data/openpilot ] || { echo "No /data/openpilot here. Is this a comma?"; exit 1; }
[ -x /usr/local/venv/bin/python ] || { echo "openpilot's Python is not where it is expected. Nothing was changed."; exit 1; }
# openpilot writes IsOffroad = 1 while the car is off. Anything else, or no answer, counts as on.
[ "$(cat /data/params/d/IsOffroad 2>/dev/null)" = 1 ] || { echo "The car is on, or the comma is still starting. Try again with the car off. Nothing was changed."; exit 1; }
REMOTE

echo "Copying ..."
STAMP="$(date +%Y%m%d-%H%M%S)"
export COPYFILE_DISABLE=1   # with --no-xattrs: leave out macOS file extras, which the comma would warn about
tar -C "$HERE" --no-xattrs -cf - "${FILES[@]/#/dashboard/}" device/start.sh device/stop.sh | "${SSH[@]}" "comma@$IP" "
set -e
new=/data/dashboard-new; rm -rf \$new; mkdir -p \$new; tar --no-same-owner -xf - -C \$new
/usr/local/venv/bin/python - \$new/dashboard/*.py \$new/dashboard/vehicles/*.py <<'PY'
import sys
for f in sys.argv[1:]: compile(open(f).read(), f, 'exec')
PY
mkdir -p /data/dashboard
if [ -f /data/dashboard/server.py ]; then
  b=/data/dashboard/backup-$STAMP; mkdir \$b
  cp -rp /data/dashboard/*.py /data/dashboard/*.html /data/dashboard/*.sh /data/dashboard/vehicles \$b/ 2>/dev/null || true
  echo \"The version that was there is kept in \$b\"
  bash \$new/device/stop.sh   # the new one: an early version of stop.sh could also end this very SSH session
  sleep 1
fi
rm -rf /data/dashboard/vehicles /data/dashboard/honda_can.py   # honda_can.py is from before each car had its own file
cp -r \$new/dashboard/* \$new/device/* /data/dashboard/
chmod +x /data/dashboard/start.sh /data/dashboard/stop.sh
rm -rf \$new
/data/dashboard/start.sh"

if [[ $AUTO == 1 ]]; then
  echo "Setting it to start at boot ..."
  "${SSH[@]}" "comma@$IP" 'bash -s' <<'REMOTE'
set -eu
f=/data/continue.sh
if grep -q '/data/dashboard/start[.]sh' $f; then echo "Already set."; exit 0; fi
if [ "$(grep -c '^exec .*launch_openpilot[.]sh' $f)" != 1 ]; then
  echo "$f does not look the way this script expects, so it was left alone. The dashboard runs until the next restart."; exit 1
fi
cp -p $f /data/dashboard/continue.sh.before
# written to a copy first and checked, so a half-written boot script can never be left behind
sed 's|^\(exec .*launch_openpilot[.]sh.*\)$|(sleep 20; /data/dashboard/start.sh) >/dev/null 2>\&1 \&  # dashboard\n\1|' $f > $f.dash
bash -n $f.dash
chmod --reference=$f $f.dash
mv $f.dash $f
sync
echo "Done. One line was added to $f:"
grep -n '# dashboard' $f
REMOTE
fi

echo "Checking the dashboard answers ..."
sleep 3
"${SSH[@]}" "comma@$IP" "/usr/local/venv/bin/python -c \"
import json, urllib.request as u
i = json.load(u.urlopen('http://127.0.0.1:8099/info', timeout=5))
print('OK, no errors' if not i['errors'] else 'Running, but it cannot read: %s' % i['errors'])\"" ||
  { echo "It did not answer. See /data/dashboard/dashboard.log on the comma."; exit 1; }
echo "Now:        http://$IP:8099   (phone page: http://$IP:8099/phone)"
echo "In the car: http://192.168.43.1:8099 with the comma's tethering on"
