#!/usr/bin/env bash
# Release gate for the Linux AppImage (issue #320), on the exact file that
# gets uploaded. The linux-packages job of desktop-build.yml runs it on the
# Ubuntu host after linux_package.py appimage:
#
#   bash packaging/linux/check_appimage.sh MeManga-linux-x86_64.AppImage \
#       THIRD_PARTY_NOTICES.txt 2.31
#
# The arguments are the AppImage, the third-party notices generated for its
# build and the glibc floor. The AppImage's own runtime prints its version
# and extracts it (neither needs FUSE). The extracted AppDir must hold
# AppRun, the desktop entry, icons and AppStream metadata, which must pass
# desktop-file-validate and appstreamcli validate --no-net. The app in
# usr/lib/memanga must keep its LGPL components as separate files, must
# not carry the notices file (third_party_notices.py check-bundle) and must
# need no newer glibc than the floor (check_floors.py elf).
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: $0 <AppImage> <THIRD_PARTY_NOTICES.txt> <glibc floor>" >&2
  exit 2
fi
appimage="$(realpath "$1")"
notices="$(realpath "$2")"
floor="$3"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
app_id=io.github.meellm.MeManga

fail() {
  echo "::error::$*" >&2
  exit 1
}

[ -f "$appimage" ] && [ -x "$appimage" ] || fail "$appimage is not an executable file"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"

runtime_version="$("$appimage" --appimage-version 2>&1)" \
  || fail "the AppImage runtime does not run: $runtime_version"
echo "AppImage runtime: $runtime_version"
"$appimage" --appimage-extract >/dev/null || fail "the AppImage does not extract"
root="$work/squashfs-root"

for path in AppRun "$app_id.desktop" "$app_id.png" .DirIcon \
            usr/lib/memanga/MeManga usr/lib/memanga/_internal \
            "usr/share/applications/$app_id.desktop" \
            "usr/share/metainfo/$app_id.metainfo.xml"; do
  [ -e "$root/$path" ] || fail "the AppImage has no $path"
done
for size in 16 32 48 64 128 256 512; do
  icon="usr/share/icons/hicolor/${size}x${size}/apps/$app_id.png"
  [ -f "$root/$icon" ] || fail "the AppImage has no $icon"
done
[ -x "$root/AppRun" ] || fail "AppRun is not executable"
[ -x "$root/usr/lib/memanga/MeManga" ] || fail "usr/lib/memanga/MeManga is not executable"
grep -qxF 'exec "${APPDIR:-$HERE}/usr/lib/memanga/MeManga" "$@"' "$root/AppRun" \
  || fail "AppRun does not start usr/lib/memanga/MeManga"

desktop-file-validate "$root/$app_id.desktop"
desktop-file-validate "$root/usr/share/applications/$app_id.desktop"
appstreamcli validate --no-net "$root/usr/share/metainfo/$app_id.metainfo.xml"

notices_found="$(find "$root" -iname 'THIRD_PARTY_NOTICES*' | wc -l | tr -d '[:space:]')"
[ "$notices_found" -eq 0 ] || fail "the AppImage carries $notices_found notices file(s)"
python3 "$repo/packaging/third_party_notices.py" check-bundle "$root/usr/lib/memanga" \
  --notices "$notices"
python3 "$repo/packaging/check_floors.py" elf "$root/usr/lib/memanga" --glibc "$floor"

echo "OK: $(basename "$appimage") runs its runtime, holds the app and valid metadata"
