#!/bin/bash
# Build Claudio for macOS: stamp the version, run PyInstaller, then wrap
# Claudio.app in a disk image at ProjectBuilds/output/Claudio-<version>.dmg.
# The Mac counterpart of build.bat, sharing its stamp step and pickup.spec.
#
# Signing is chosen by the environment:
#   CLAUDIO_SIGN_IDENTITY  an identity from the keychain, such as "Developer ID
#                          Application: ...". Unset, the self-made "Claudio Code
#                          Signing" identity is used when its keychain exists
#                          (below), and the app is signed ad hoc otherwise.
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

# macOS keeps a permission for the app's designated requirement. An ad hoc
# signature's requirement is the hash of that one build, so every build is a
# new app and loses Accessibility and Screen Recording; one signed by a
# certificate is matched by the certificate, so permissions survive builds and
# updates. Gatekeeper still refuses it on another Mac until allowed, as only a
# Developer ID is trusted there.
#
# The certificate lives in a keychain of its own whose password is in a file,
# so a build never stops on a keychain prompt. LOSING THE KEYCHAIN MEANS A NEW
# CERTIFICATE, and every user then grants every permission again: keep a copy
# of ~/.claudio-signing, which also holds the certificate as a .p12.
if [ -n "$profile" ] && [ -z "$identity" ]; then
    echo "CLAUDIO_NOTARY_PROFILE is set without CLAUDIO_SIGN_IDENTITY;" \
         "Apple notarises only a Developer ID signature." >&2
    exit 1
fi

signing_keychain="$HOME/Library/Keychains/claudio-signing.keychain-db"
signing_password="$HOME/.claudio-signing/keychain-password"
self_made=""
if [ -z "$identity" ] && [ -f "$signing_keychain" ] && [ -f "$signing_password" ]; then
    security unlock-keychain -p "$(cat "$signing_password")" "$signing_keychain"
    identity="Claudio Code Signing"
    self_made=1
fi

echo "=== 1/4 Stamping build (version + git hash) ==="
"$python" ProjectBuilds/stamp_build.py
version="$("$python" -c 'import sys; sys.path.insert(0, "Project"); from version import __version__; print(__version__)')"

echo
echo "=== 2/4 Building Claudio.app with PyInstaller ==="
# The hardened runtime comes with a real identity only, and with it the
# exceptions Claudio needs (entitlements.plist).
#
# THE SELF-MADE CERTIFICATE HAS NO TEAM ID, and the hardened runtime's library
# validation loads only libraries of the app's own team: without an exception
# the app cannot load its own bundled Python ("mapping process and mapped file
# (non-platform) have different Team IDs"). PyInstaller always turns the
# runtime on with an identity, so that build adds disable-library-validation;
# a Developer ID build keeps validation.
entitlements=""
if [ -n "$identity" ]; then
    entitlements="$root/ProjectBuilds/entitlements.plist"
    if [ -n "$self_made" ]; then
        entitlements_dir="$(mktemp -d)"
        trap 'rm -rf "$entitlements_dir"' EXIT
        entitlements="$entitlements_dir/entitlements.plist"
        cp "$root/ProjectBuilds/entitlements.plist" "$entitlements"
        /usr/libexec/PlistBuddy -c \
            "Add :com.apple.security.cs.disable-library-validation bool true" \
            "$entitlements"
    fi
    export CLAUDIO_ENTITLEMENTS="$entitlements"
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
trap 'rm -rf "$staging" "${entitlements_dir:-}"' EXIT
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
