#!/bin/bash
# Stops the hub on this Mac and takes it out of login. Your data, settings and the program itself stay where they are.
set -euo pipefail
for name in staging hub; do
  label="com.tradinghub.$name"
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/$label.plist"
done
echo "Stopped. The hub no longer starts at login."
echo "Close the private links too: 'tailscale serve reset' here, 'tailscale serve --tcp=17496 off' on the trading PC."
