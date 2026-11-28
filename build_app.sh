#!/bin/zsh
# Builds dist/TOOTHLESS.app (dragon icon, mic + automation permissions) and installs it to /Applications.
set -e
ROOT="$(cd "$(dirname "$0")" && pwd)"
APP="$ROOT/dist/TOOTHLESS.app"
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$ROOT/assets/toothless.icns" "$APP/Contents/Resources/toothless.icns"

cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>TOOTHLESS</string>
  <key>CFBundleDisplayName</key><string>TOOTHLESS</string>
  <key>CFBundleIdentifier</key><string>com.apar.toothless</string>
  <key>CFBundleVersion</key><string>1.0</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>toothless</string>
  <key>CFBundleIconFile</key><string>toothless</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>TOOTHLESS listens for your voice commands.</string>
  <key>NSAppleEventsUsageDescription</key><string>TOOTHLESS controls apps on your Mac for you.</string>
  <key>NSSpeechRecognitionUsageDescription</key><string>TOOTHLESS transcribes what you say, locally.</string>
</dict></plist>
EOF

cat > "$APP/Contents/MacOS/toothless" <<EOF
#!/bin/zsh
cd "$ROOT"
export PATH="/usr/local/bin:/opt/homebrew/bin:\$PATH"
exec "$ROOT/.venv/bin/python" -m toothless >> "$ROOT/data/toothless.log" 2>&1
EOF
chmod +x "$APP/Contents/MacOS/toothless"
touch "$APP"
echo "built $APP"

if [[ "$1" == "--install" ]]; then
  rm -rf /Applications/TOOTHLESS.app
  cp -R "$APP" /Applications/TOOTHLESS.app
  echo "installed → /Applications/TOOTHLESS.app"
fi
