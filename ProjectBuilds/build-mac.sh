#!/bin/bash
# Build Claudio for macOS: stamp the version, run PyInstaller, then wrap
# Claudio.app in a disk image at ProjectBuilds/output/Claudio-<version>.dmg.
# The Mac counterpart of build.bat, sharing its stamp step and pickup.spec.
#
# Signing is chosen by the environment:
#   CLAUDIO_SIGN_IDENTITY  a "Developer ID Application: ..." identity from the
#                          keychain. Unset, the app is signed ad hoc: it runs on
#                          this Mac, and Gatekeeper refuses it on any other.
#   CLAUDIO_NOTARY_PROFILE a notarytool keychain profile, made once with
#                          `xcrun notarytool store-credentials`. Set, the disk
#                          image is notarised and the ticket stapled to it.
#                          Needs CLAUDIO_SIGN_IDENTITY: Apple notarises only
#                          Developer ID signatures.
#
# Bump the semantic version in Project/version.py by hand before a release;
# this script never changes it.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
python=".venv/bin/python"
identity="${CLAUDIO_SIGN_IDENTITY:-}"
profile="${CLAUDIO_NOTARY_PROFILE:-}"

if [ -n "$profile" ] && [ -z "$identity" ]; then
    echo "CLAUDIO_NOTARY_PROFILE is set without CLAUDIO_SIGN_IDENTITY;" \
         "Apple notarises only a Developer ID signature." >&2
    exit 1
fi

echo "=== 1/4 Stamping build (version + git hash) ==="
"$python" ProjectBuilds/stamp_build.py
version="$("$python" -c 'import sys; sys.path.insert(0, "Project"); from version import __version__; print(__version__)')"

echo
echo "=== 2/4 Building Claudio.app with PyInstaller ==="
# The hardened runtime comes with a real identity only, and with it the
# exceptions Claudio needs (entitlements.plist).
if [ -n "$identity" ]; then
    export CLAUDIO_ENTITLEMENTS="$root/ProjectBuilds/entitlements.plist"
else
    unset CLAUDIO_ENTITLEMENTS
fi
export CLAUDIO_SIGN_IDENTITY="$identity"
"$python" -m PyInstaller ProjectBuilds/pickup.spec --noconfirm \
    --workpath ProjectBuilds/build --distpath ProjectBuilds/dist
app="ProjectBuilds/dist/Claudio.app"
codesign --verify --deep --strict "$app"

echo
echo "=== 3/4 Making the disk image ==="
# The image opens on Claudio.app beside a link to Applications, the usual
# drag-to-install layout.
mkdir -p ProjectBuilds/output
dmg="ProjectBuilds/output/Claudio-$version.dmg"
staging="$(mktemp -d)"
trap 'rm -rf "$staging"' EXIT
cp -R "$app" "$staging/"
ln -s /Applications "$staging/Applications"
rm -f "$dmg"
hdiutil create -volname "Claudio $version" -srcfolder "$staging" \
    -fs HFS+ -format UDZO -ov "$dmg"
if [ -n "$identity" ]; then
    codesign --force --timestamp --sign "$identity" "$dmg"
fi

echo
echo "=== 4/4 Notarising ==="
if [ -n "$profile" ]; then
    xcrun notarytool submit "$dmg" --keychain-profile "$profile" --wait
    xcrun stapler staple "$dmg"
    spctl --assess --type open --context context:primary-signature -v "$dmg"
else
    echo "Skipped: CLAUDIO_NOTARY_PROFILE is not set."
fi

echo
echo "Build complete: $dmg"
