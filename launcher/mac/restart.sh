#!/bin/bash
# Restarts the hub and the staging process on the Mac. TWS removes staged orders you have not transmitted when staging
# restarts: transmit or cancel them first. `restart.sh hub` restarts the hub alone and leaves staged orders in TWS.
set -euo pipefail
AGENTS="$HOME/Library/LaunchAgents"
WHO="gui/$(id -u)"
for name in ${1:-hub staging}; do
  label="com.tradinghub.$name"
  [ -f "$AGENTS/$label.plist" ] || { echo "$name isn't installed: run launcher/mac/install.sh" >&2; exit 1; }
  launchctl bootout "$WHO/$label" 2>/dev/null || true
  for _ in $(seq 1 20); do launchctl print "$WHO/$label" >/dev/null 2>&1 || break; sleep 0.5; done
  launchctl bootstrap "$WHO" "$AGENTS/$label.plist"
  echo "$name restarted"
done
