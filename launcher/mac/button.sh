#!/bin/bash
# Makes the "Trading Hub" app in your own Applications folder: a button that runs open-hub.sh.
# Usage: launcher/mac/button.sh [--dock]      --dock also puts it in the Dock, once.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/Applications/Trading Hub.app"
ID=com.tradinghub.button
die() { echo "$*" >&2; exit 1; }
case "$*" in ""|--dock) ;; *) die "Not known: $*. Usage: launcher/mac/button.sh [--dock]" ;; esac
[ "$(uname)" = "Darwin" ] || die "This is for a Mac. On Windows use launcher\\install-launcher.ps1."
if [ -e "$APP" ] && ! grep -qs "$ID" "$APP/Contents/Info.plist"; then die "$APP is another program: left alone."; fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
NEW="$TMP/Trading Hub.app/Contents"
mkdir -p "$NEW/MacOS" "$NEW/Resources" "$TMP/hub.iconset"
for s in 16 32 128 256 512; do
  sips -z $s $s "$HERE/icon.png" --out "$TMP/hub.iconset/icon_${s}x${s}.png" >/dev/null
  sips -z $((s * 2)) $((s * 2)) "$HERE/icon.png" --out "$TMP/hub.iconset/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$TMP/hub.iconset" -o "$NEW/Resources/hub.icns"
printf '#!/bin/bash\nexec %q\n' "$HERE/open-hub.sh" > "$NEW/MacOS/trading-hub"
chmod +x "$NEW/MacOS/trading-hub"
cat > "$NEW/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$ID</string>
  <key>CFBundleName</key><string>Trading Hub</string>
  <key>CFBundleDisplayName</key><string>Trading Hub</string>
  <key>CFBundleExecutable</key><string>trading-hub</string>
  <key>CFBundleIconFile</key><string>hub</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSUIElement</key><true/>
</dict></plist>
PLIST
plutil -lint -s "$NEW/Info.plist"
codesign --force --sign - "$TMP/Trading Hub.app" 2>/dev/null || true      # signed on this Mac, for this Mac
mkdir -p "$HOME/Applications"
rm -rf "$APP"
mv "$TMP/Trading Hub.app" "$APP"
echo "The button is $APP"

if [ "${1:-}" = --dock ]; then
  link="file://${APP// /%20}/"
  if defaults read com.apple.dock persistent-apps 2>/dev/null | grep -qF "$link"; then
    echo "It is in the Dock already."
  else
    defaults write com.apple.dock persistent-apps -array-add "<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>$link</string><key>_CFURLStringType</key><integer>15</integer></dict></dict></dict>"
    killall Dock
    echo "It is in the Dock now."
  fi
fi
