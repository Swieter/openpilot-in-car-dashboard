#!/usr/bin/env bash
# Stop only the dashboard process.
if pkill -f "^[^ ]*python /data/dashboard/server[.]py"; then echo "dashboard stopped"; else echo "dashboard was not running"; fi
