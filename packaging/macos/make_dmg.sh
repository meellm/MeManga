#!/usr/bin/env bash
# Build the MeManga macOS disk image (issue #320).
#
# Usage: packaging/macos/make_dmg.sh <MeManga.app> <out.dmg>
#
# The image is what a user opens from the download: MeManga.app next to a
# link to /Applications, so the app is installed by dragging it across.
# It is a compressed, read-only (UDZO) image with an HFS+ volume named
# MeManga, made with hdiutil alone (no background artwork). The app is
# copied with ditto, which keeps its code signature, any stapled ticket
# and the executable bits.
#
# hdiutil create can fail with "Resource busy" when another process still
# holds the device it just made; on CI runners that is often the system's
# malware scan of the new image. That error is retried up to 5 times,
# force-detaching a leftover MeManga volume in between; any other error
# fails at once.
set -euo pipefail

volname="MeManga"
max_attempts=5

fail() {
  echo "::error::$*" >&2
  exit 1
}

[ $# -eq 2 ] || {
  echo "usage: $0 <MeManga.app> <out.dmg>" >&2
  exit 2
}
app="${1%/}"
out="$2"
case "$app" in
  *.app) ;;
  *) fail "$app is not an .app bundle" ;;
esac
[ -d "$app" ] || fail "$app is not an app bundle directory"
case "$out" in
  *.dmg) ;;
  *) fail "$out does not end in .dmg" ;;
esac

stage="$(mktemp -d "${TMPDIR:-/tmp}/memanga-dmg.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
ditto "$app" "$stage/$(basename "$app")"
ln -s /Applications "$stage/Applications"

attempt=1
while :; do
  if output="$(hdiutil create -volname "$volname" -srcfolder "$stage" \
      -fs HFS+ -format UDZO -ov "$out" 2>&1)"; then
    echo "$output"
    break
  fi
  echo "$output" >&2
  if ! grep -q "Resource busy" <<<"$output"; then
    fail "hdiutil create failed for $out"
  fi
  if [ "$attempt" -ge "$max_attempts" ]; then
    fail "hdiutil create was still busy after $max_attempts attempts"
  fi
  echo "hdiutil create: resource busy (attempt $attempt of $max_attempts), retrying"
  if [ -d "/Volumes/$volname" ]; then
    hdiutil detach "/Volumes/$volname" -force || true
  fi
  sleep $((attempt * 5))
  attempt=$((attempt + 1))
done

[ -f "$out" ] || fail "hdiutil create reported success but $out is missing"
echo "OK: built $out"
