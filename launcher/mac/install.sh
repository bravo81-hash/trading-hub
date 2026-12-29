#!/bin/bash
# Installs the hub on a Mac, or brings an installed one up to date (24 Dec 2026). Your data and settings stay.
# It restarts the hub and staging, and TWS then removes staged orders you have not transmitted: transmit or cancel them first.
# The hub and the staging process start when you log in to the Mac, and macOS starts either again if it stops.
# Usage: launcher/mac/install.sh [--no-start]      Guide: docs/MAC.md
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
PORT="${HUB_PORT:-8800}"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
START=yes
die() { echo "$*" >&2; exit 1; }
case "$*" in
  "") ;;
  --no-start) START=no ;;
  *) die "Not known: $*. Usage: launcher/mac/install.sh [--no-start]" ;;
esac
[ "$(uname)" = "Darwin" ] || die "This is for a Mac. On Windows use launcher\\install-launcher.ps1."
case "$ROOT/" in
  "$HOME/Downloads/"*|"$HOME/Documents/"*|"$HOME/Desktop/"*)
    die "Move the trading-hub folder to $HOME/trading-hub first: macOS doesn't let background programs read Downloads, Documents or Desktop." ;;
esac

find_python() {
  local p
  for p in python3.13 python3.12 /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /usr/local/bin/python3.13 /usr/local/bin/python3.12 python3; do
    if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys; sys.exit(0 if (3, 12) <= sys.version_info[:2] <= (3, 13) else 1)' 2>/dev/null; then
      command -v "$p"; return 0
    fi
  done
  return 1
}

PY="$ROOT/backend/.venv/bin/python"
if [ ! -x "$PY" ]; then
  BASE="$(find_python)" || die "Python 3.12 is needed. Install it from https://www.python.org/downloads/macos/ and run this again."
  echo "Setting up Python ($BASE)"
  "$BASE" -m venv "$ROOT/backend/.venv"
fi
command -v npm >/dev/null 2>&1 || die "Node.js is needed to build the pages. Install the LTS version from https://nodejs.org and run this again."

echo "Installing the hub's parts"
(cd "$ROOT/backend" && "$PY" -m pip install --quiet --disable-pip-version-check -e ".[tws]" -c constraints.txt && "$PY" -m pip install --quiet --disable-pip-version-check keyring)
echo "Building the pages"
(cd "$ROOT/frontend" && npm ci --no-audit --no-fund --loglevel=error && npm run build >/dev/null)

mkdir -p "$ROOT/data"
chmod 700 "$ROOT/data"      # his trades: not for another user of this Mac
[ ! -f "$ROOT/settings.local.yaml" ] || chmod 600 "$ROOT/settings.local.yaml"

# Nothing is handed to macOS yet: a hub that started at the next login would make an empty database, and `move in` refuses then.
if [ "$START" = no ]; then
  if [ -f "$AGENTS/com.tradinghub.hub.plist" ] || [ -f "$AGENTS/com.tradinghub.staging.plist" ]; then
    echo "Updated. The hub set up here earlier still runs the old version until launcher/mac/restart.sh, or launcher/mac/uninstall.sh stops it."
  else
    echo "Installed, not started, and not set to start at login."
  fi
  exit 0
fi

mkdir -p "$AGENTS"
escape() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }
agent() {   # label, module and its words, seconds between restarts, file for what it says before its own log opens
  local file="$AGENTS/$1.plist" a words=""
  for a in $2; do words="$words<string>$a</string>"; done
  cat > "$file" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$1</string>
  <key>ProgramArguments</key><array><string>/usr/bin/caffeinate</string><string>-i</string><string>$(escape "$PY")</string><string>-m</string>$words</array>
  <key>WorkingDirectory</key><string>$(escape "$ROOT/backend")</string>
  <key>EnvironmentVariables</key><dict><key>TRADING_HUB_LOG</key><string>file</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>$3</integer>
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$(escape "$ROOT/data/$4")</string>
  <key>StandardErrorPath</key><string>$(escape "$ROOT/data/$4")</string>
</dict></plist>
PLIST
  plutil -lint -s "$file" || die "Could not write $file"
}
agent com.tradinghub.hub "trading_hub serve" 10 hub.out.log
# staging leaves by itself while staging.enabled is false; macOS then looks again once a minute
agent com.tradinghub.staging "trading_hub.staging" 60 staging.out.log

"$HERE/button.sh" || echo "The button couldn't be made; the hub doesn't need it. Try launcher/mac/button.sh later." >&2
"$HERE/restart.sh"
for _ in $(seq 1 45); do
  if curl -fsS --noproxy '*' "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then
    echo "The hub is running: http://127.0.0.1:$PORT/"; exit 0
  fi
  sleep 2
done
die "The hub didn't answer within 90 seconds. See $ROOT/data/hub.log and hub.out.log."
