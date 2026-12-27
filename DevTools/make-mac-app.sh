#!/bin/bash
# Builds ~/Applications/Claudio Dev.app, which starts this copy of Claudio from
# source as an app of its own: "Claudio Dev" in the Dock, Command+Tab and the
# menu bar instead of "Python". Pass --dock to also keep it in the Dock.
# Run it again after moving the repo or after Homebrew upgrades Python.
#
# macOS names a process after the bundle its executable sits in. The venv's
# python is a stub that execs Homebrew's Python.app, so every source run is
# "Python". Here a copy of Python.app's binary sits in this bundle's
# Contents/MacOS instead, beside a launcher script that execs it on main.py.
#
# Contents/pyvenv.cfg makes the copy a virtual environment whose
# Contents/lib links to the repo's .venv/lib, so it imports the venv's
# packages and sys.executable is the copy: windows opened from the Projects
# menu (`launcher.app_command`) are therefore Claudio Dev too.
set -euo pipefail

repo="$(cd "$(dirname "$0")/.." && pwd)"
venv="$repo/.venv"
app="$HOME/Applications/Claudio Dev.app"

home="$(sed -n 's/^home = //p' "$venv/pyvenv.cfg")"
version="$(sed -n 's/^version = //p' "$venv/pyvenv.cfg")"
short="${version%.*}"
framework="$(cd "$home/.." && pwd -P)/Frameworks/Python.framework/Versions/$short"
binary="$framework/Resources/Python.app/Contents/MacOS/Python"
[ -x "$binary" ] || { echo "No Python.app binary at $binary" >&2; exit 1; }

rm -rf "$app"
mkdir -p "$app/Contents/MacOS"
cp "$binary" "$app/Contents/MacOS/python"
ln -s "$venv/lib" "$app/Contents/lib"

cat > "$app/Contents/pyvenv.cfg" <<EOF
home = $home
include-system-site-packages = false
version = $version
EOF

cat > "$app/Contents/MacOS/Claudio" <<EOF
#!/bin/bash
# Started by Finder or the Dock with / as its folder; main.py opens the saved
# projects root instead, as an installed copy does.
export CLAUDE_TERM_LABEL=dev
exec "\$(dirname "\$0")/python" "$repo/Project/main.py" "\$@"
EOF
chmod +x "$app/Contents/MacOS/Claudio"

cat > "$app/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>CFBundleName</key>
	<string>Claudio Dev</string>
	<key>CFBundleDisplayName</key>
	<string>Claudio Dev</string>
	<key>CFBundleIdentifier</key>
	<string>com.claudio.dev</string>
	<key>CFBundleExecutable</key>
	<string>Claudio</string>
	<key>CFBundlePackageType</key>
	<string>APPL</string>
	<key>CFBundleInfoDictionaryVersion</key>
	<string>6.0</string>
	<key>CFBundleShortVersionString</key>
	<string>0</string>
	<key>NSHighResolutionCapable</key>
	<true/>
	<key>NSMicrophoneUsageDescription</key>
	<string>Claudio listens for voice input when you ask it to.</string>
	<key>NSAudioCaptureUsageDescription</key>
	<string>Claudio checks whether VoiceOver is speaking, so that it does not talk over it. Nothing is recorded or kept.</string>
</dict>
</plist>
EOF

# The copied binary keeps Python.app's signature, which names a different
# Info.plist; an Apple silicon Mac refuses to run it until it is signed again.
# Signed with the self-made certificate when its keychain exists, so macOS
# matches the app by the certificate and keeps its permissions across rebuilds
# (see ProjectBuilds/build-mac.sh); ad hoc otherwise, which loses them each time.
signing_keychain="$HOME/Library/Keychains/claudio-signing.keychain-db"
signing_password="$HOME/.claudio-signing/keychain-password"
if [ -f "$signing_keychain" ] && [ -f "$signing_password" ]; then
    security unlock-keychain -p "$(cat "$signing_password")" "$signing_keychain"
    codesign --force --sign "Claudio Code Signing" --identifier com.claudio.dev \
        "$app/Contents/MacOS/python"
else
    codesign --force --sign - "$app/Contents/MacOS/python"
fi
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$app"
echo "Built $app"

if [ "${1:-}" = "--dock" ]; then
    if defaults read com.apple.dock persistent-apps | grep -q "Claudio%20Dev.app"; then
        echo "Already in the Dock"
    else
        url="file://$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(sys.argv[1]))' "$app")/"
        defaults write com.apple.dock persistent-apps -array-add \
            "<dict><key>tile-data</key><dict><key>file-data</key><dict><key>_CFURLString</key><string>$url</string><key>_CFURLStringType</key><integer>15</integer></dict></dict></dict>"
        killall Dock
        echo "Added to the Dock"
    fi
fi
