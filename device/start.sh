#!/usr/bin/env bash
# Start the dashboard on the comma (live mode). Runs at the lowest priority, so openpilot always goes first.
cd /data/dashboard || exit 1
if pgrep -f "^[^ ]*python /data/dashboard/server[.]py" >/dev/null; then
  echo "dashboard already running (pid $(pgrep -f "^[^ ]*python /data/dashboard/server[.]py"))"; exit 0
fi
# the same Python and settings openpilot itself uses
export VIRTUAL_ENV=/usr/local/venv
export PYTHONPATH=/data/openpilot
export OMP_NUM_THREADS=1
nohup nice -n 19 /usr/local/venv/bin/python /data/dashboard/server.py live > /data/dashboard/dashboard.log 2>&1 &
sleep 1
echo "started pid $(pgrep -f "^[^ ]*python /data/dashboard/server[.]py") -> http://$(hostname -I | awk '{print $1}'):8099"
