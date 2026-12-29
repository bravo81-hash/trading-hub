#!/bin/bash
# The "Trading Hub" button in the Dock (30 Dec 2026): opens the hub's page in the browser, and first starts the hub and
# staging if they are off. What already runs is left alone, so staged orders stay in TWS. Safe to click any time.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
WHO="gui/$(id -u)"
PORT="${HUB_PORT:-8800}"
URL="http://127.0.0.1:$PORT/"
WAIT="${HUB_WAIT:-90}"      # seconds

up() { curl -fsS --noproxy '*' --max-time 5 "${URL}api/health" >/dev/null 2>&1; }
wait_up() { local end=$((SECONDS + WAIT)); until up; do [ "$SECONDS" -lt "$end" ] || return 1; sleep 1; done; }
say() { osascript -e 'on run a' -e 'display dialog (item 1 of a) with title "Trading Hub" buttons {"OK"} default button 1' -e 'end run' "$1" >/dev/null 2>&1; }
ask() { osascript -e 'on run a' -e 'display dialog (item 1 of a) with title "Trading Hub" buttons {"Close", "Restart the hub"} default button 2 cancel button 1' -e 'end run' "$1" >/dev/null 2>&1; }

if [ ! -f "$AGENTS/com.tradinghub.hub.plist" ]; then
  say "The hub isn't set up to run on this Mac. Run launcher/mac/install.sh in the trading-hub folder."
  exit 1
fi
up || osascript -e 'display notification "Starting the hub. The page opens by itself." with title "Trading Hub"' >/dev/null 2>&1
for name in hub staging; do      # staging too: without it Confirm stays grey (BUG-69)
  label="com.tradinghub.$name"
  if [ -f "$AGENTS/$label.plist" ] && ! launchctl print "$WHO/$label" >/dev/null 2>&1; then
    launchctl bootstrap "$WHO" "$AGENTS/$label.plist" || true
  fi
done
if ! wait_up; then
  ask "The hub doesn't answer after $WAIT seconds. Restarting it leaves staging and your staged orders alone." || exit 1
  "$HERE/restart.sh" hub >/dev/null 2>&1
  wait_up || { say "The hub still doesn't answer. What went wrong is in data/hub.log in the trading-hub folder."; exit 1; }
fi
open "${URL}today"
