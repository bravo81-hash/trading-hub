#!/bin/bash
# Stops the hub on this Mac and takes it out of login. Your data, settings and the program itself stay where they are.
set -euo pipefail
for name in staging hub; do
  label="com.tradinghub.$name"
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/$label.plist"
done
APP="$HOME/Applications/Trading Hub.app"
if grep -qs com.tradinghub.button "$APP/Contents/Info.plist"; then rm -rf "$APP"; fi
echo "Stopped. The hub no longer starts at login."

# The private link stays on by itself, also after a restart: close it, and look whether it is really closed.
TS="$(command -v tailscale || true)"
[ -n "$TS" ] || TS=/Applications/Tailscale.app/Contents/MacOS/Tailscale
if [ -x "$TS" ]; then
  if "$TS" serve status 2>/dev/null | grep -qE "(127\.0\.0\.1|localhost):8800"; then "$TS" serve --https=443 off || true; fi
  if left="$("$TS" serve status 2>&1)" && ! grep -qE "(127\.0\.0\.1|localhost):8800" <<<"$left"; then
    echo "The hub's private link on this Mac is closed."
  else
    echo "WARNING: the hub's private link on this Mac may still be open. Close it with: tailscale serve reset" >&2
    echo "$left" >&2
  fi
else
  echo "WARNING: Tailscale wasn't found, so its link to the hub wasn't checked. See: tailscale serve status" >&2
fi
echo "STILL OPEN on the trading PC until you close it there: tailscale serve --tcp=17496 off"
