#!/bin/bash
# Download and verify one known UTM release without installing into /Applications.
# Run without --apply to read the plan; all downloaded files stay in the chosen cache.
set -euo pipefail
# Installer metadata and temporary files should be private to this Mac user.
umask 077

# Pin both release and SHA-256, rather than downloading an unreviewed future release.
version='5.0.9-2'
digest='1a76ddcf61ab424a5ae1d1b68a16a9b2e84b748716afce905ee77740d8e86127'
url="https://github.com/utmapp/UTM/releases/download/v${version}/UTM.dmg"
# Resolve the repository from this script so callers can run it from another folder.
root=$(cd "$(dirname "$0")/../.." && pwd)
# This directory is private runtime/download data and excluded from source archives.
cache="$root/data/deployment/macos-tools"
# Nothing is downloaded or mounted unless the operator explicitly selects --apply.
apply=0
while [[ $# -gt 0 ]]; do
    # Consume supported arguments while rejecting misspellings and missing values.
    case "$1" in
        --cache)
            [[ $# -ge 2 && -n "$2" ]] || { echo 'Supply a directory after --cache.' >&2; exit 2; }
            cache="$2"
            shift 2
            ;;
        --apply) apply=1; shift ;;
        --help|-h)
            echo 'Usage: bash deploy/macos/prepare_utm.sh [--cache DIRECTORY] [--apply]'
            echo 'Default: print the plan. --apply downloads/verifies UTM in DIRECTORY.'
            exit 0
            ;;
        *) echo "Unknown option: $1" >&2; exit 2 ;;
    esac
done
# Use an absolute cache path; this makes later app and state paths unambiguous.
[[ "$cache" == /* ]] || { echo '--cache must be an absolute path.' >&2; exit 2; }
# Explain the exact destination and version before considering a mutation.
printf 'UTM version: %s\nDownload: %s\nCache: %s\nApp: %s/UTM.app\n' "$version" "$url" "$cache" "$cache"
if [[ "$apply" -eq 0 ]]; then
    echo 'Plan only. Add --apply to download, mount, copy and verify this release.'
    exit 0
fi
# The downloaded application and Virtualization backend require macOS on Apple Silicon.
[[ $(uname -s) == Darwin && $(uname -m) == arm64 ]] || {
    echo 'This workflow requires an Apple Silicon Mac.' >&2; exit 1;
}
# Do not run the tool as root; the VM belongs to the ordinary desktop account.
[[ $(id -u) -ne 0 ]] || { echo 'Run as your normal Mac user, without sudo.' >&2; exit 1; }
# Refuse a redirected cache entry rather than silently writing through a symlink.
[[ ! -L "$cache" ]] || { echo 'The cache directory must not be a symlink.' >&2; exit 1; }
mkdir -p "$cache"
# Keep the installer; it can be reused after the temporary test VM is removed.
dmg="$cache/UTM-${version}.dmg"
# Only create a new download when the pinned installer is absent.
if [[ ! -e "$dmg" ]]; then
    # A unique temporary name avoids treating an interrupted download as complete.
    partial=$(mktemp "$cache/utm-download.XXXXXX")
    # Limit connection waits and retry transient failures; use GitHub's HTTPS release asset.
    if ! /usr/bin/curl --fail --location --show-error --retry 2 --connect-timeout 20 \
        "$url" -o "$partial"; then
        rm -f "$partial"
        exit 1
    fi
    # Verify bytes before publishing the completed installer filename.
    actual=$(/usr/bin/shasum -a 256 "$partial" | /usr/bin/awk '{print $1}')
    if [[ "$actual" != "$digest" ]]; then
        rm -f "$partial"
        echo 'UTM download checksum did not match the pinned release.' >&2
        exit 1
    fi
    # -n refuses to overwrite an installer another process may have just created.
    mv -n "$partial" "$dmg"
    # If another process won that race, remove only our leftover temporary download.
    [[ ! -f "$partial" ]] || rm -f "$partial"
fi
# Recheck retained downloads too: an existing filename is not proof of valid contents.
[[ ! -L "$dmg" && -f "$dmg" ]] || { echo 'Installer must be a regular file.' >&2; exit 1; }
actual=$(/usr/bin/shasum -a 256 "$dmg" | /usr/bin/awk '{print $1}')
[[ "$actual" == "$digest" ]] || { echo 'Cached UTM installer checksum failed.' >&2; exit 1; }
# Keep the staged app local; never overwrite the user's installed /Applications/UTM.app.
app="$cache/UTM.app"
if [[ ! -e "$app" ]]; then
    # Create a unique mountpoint and always try to unmount the read-only disk image.
    mountpoint=$(mktemp -d /private/tmp/research-utm-mount.XXXXXX)
    cleanup_mount() {
        /usr/bin/hdiutil detach "$mountpoint" >/dev/null 2>&1 || true
        rmdir "$mountpoint" 2>/dev/null || true
    }
    trap cleanup_mount EXIT
    # Mount with Finder browsing disabled; no downloaded installer script is executed.
    /usr/bin/hdiutil attach "$dmg" -readonly -nobrowse -mountpoint "$mountpoint"
    # Verify the mounted source before copying its application bundle.
    /usr/bin/codesign --verify --deep --strict "$mountpoint/UTM.app"
    # ditto preserves bundle structure, signatures, permissions and extended attributes.
    /usr/bin/ditto "$mountpoint/UTM.app" "$app"
    # Release the mount immediately, with the EXIT trap available for earlier errors.
    cleanup_mount
    trap - EXIT
fi
# Reject symlinks and unexpected applications instead of trusting the destination name.
[[ ! -L "$app" && -d "$app" ]] || { echo 'UTM.app must be a real application directory.' >&2; exit 1; }
[[ $(/usr/bin/plutil -extract CFBundleIdentifier raw "$app/Contents/Info.plist") == com.utmapp.UTM ]] || {
    echo 'The cached application is not UTM.' >&2; exit 1;
}
# Check the application build too; a valid signature alone does not identify this pinned release.
[[ $(/usr/bin/plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist") == 5.0.9 && \
   $(/usr/bin/plutil -extract CFBundleVersion raw "$app/Contents/Info.plist") == 132 ]] || {
    echo 'The cached UTM app is not the pinned 5.0.9 build 132; choose a new cache directory.' >&2; exit 1;
}
# Check nested signed components and Apple's normal execution/notarization policy.
# Run these normally in Terminal; a restricted automation sandbox may lack security-service access.
/usr/bin/codesign --verify --deep --strict "$app"
/usr/sbin/spctl --assess --type execute --verbose=2 "$app"
# This step prepares the app only; creation, macOS restore and first boot are separate.
printf 'Verified UTM: %s\nOpen this app once, then use deploy/macos/host_vm.py.\n' "$app"
