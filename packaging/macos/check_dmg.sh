#!/usr/bin/env bash
# Release gate for a MeManga macOS disk image (issue #320).
#
# Usage: packaging/macos/check_dmg.sh --dmg <MeManga-macos-<arch>.dmg>
#            --arch <arm64|x86_64> --signing <adhoc|developer-id>
#
# Mounts the image read-only and checks what a user gets from it:
#   - a compressed (UDZO) image whose checksum verifies;
#   - exactly MeManga.app and an Applications link to /Applications, and
#     no third-party notices inside the app;
#   - a launchable MeManga.app for <arch> with a code signature that
#     codesign verifies: ad-hoc on the unsigned path, Developer ID with a
#     stapled ticket that Gatekeeper accepts on the notarized path;
#   - an app whose own launcher passes the Playwright self-test, run from
#     the mounted image.
# The image is always detached again, also when a check fails.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
macos_app="$here/../macos_app.py"
python="${PYTHON:-python3}"

fail() {
  echo "::error::$*" >&2
  exit 1
}

usage() {
  echo "usage: $0 --dmg <file.dmg> --arch <arm64|x86_64> --signing <adhoc|developer-id>" >&2
  exit 2
}

dmg="" arch="" signing=""
while [ $# -gt 0 ]; do
  [ $# -ge 2 ] || usage
  case "$1" in
    --dmg) dmg="$2" ;;
    --arch) arch="$2" ;;
    --signing) signing="$2" ;;
    *) usage ;;
  esac
  shift 2
done
[ -n "$dmg" ] && [ -n "$arch" ] || usage
case "$arch" in
  arm64 | x86_64) ;;
  *) usage ;;
esac
case "$signing" in
  adhoc | developer-id) ;;
  *) usage ;;
esac
[ -f "$dmg" ] || fail "$dmg does not exist"

# The image itself: compressed read-only format, intact checksum.
info="$(hdiutil imageinfo "$dmg")"
grep -Eq '^[[:space:]]*Format: UDZO$' <<<"$info" \
  || fail "$dmg is not a compressed UDZO image"
hdiutil verify "$dmg"

mnt="$(mktemp -d "${TMPDIR:-/tmp}/memanga-dmg-mount.XXXXXX")"
attached=0

detach() {
  local try
  for try in 1 2 3 4 5; do
    if hdiutil detach "$mnt"; then
      return 0
    fi
    sleep "$try"
  done
  hdiutil detach "$mnt" -force || echo "::warning::could not detach $mnt"
}

cleanup() {
  local status=$?
  if [ "$attached" = 1 ]; then
    detach
  fi
  rmdir "$mnt" 2>/dev/null || true
  exit "$status"
}
trap cleanup EXIT

hdiutil attach "$dmg" -nobrowse -readonly -noautoopen -mountpoint "$mnt"
attached=1

# What the user sees in the window: the app and the link to drag it onto.
entries="$(cd "$mnt" && find . -mindepth 1 -maxdepth 1 ! -name '.*' \
  | sed 's|^\./||' | LC_ALL=C sort | tr '\n' ' ')"
[ "$entries" = "Applications MeManga.app " ] \
  || fail "$dmg holds '$entries' instead of exactly Applications and MeManga.app"
[ -L "$mnt/Applications" ] || fail "Applications in $dmg is not a link"
target="$(readlink "$mnt/Applications")"
[ "$target" = "/Applications" ] \
  || fail "Applications in $dmg points at '$target', not /Applications"

app="$mnt/MeManga.app"
notices="$(find "$app" -iname 'THIRD_PARTY_NOTICES*' | wc -l | tr -d '[:space:]')"
[ "$notices" = "0" ] || fail "MeManga.app in $dmg ships third-party notices"

# A launchable bundle for this leg's architecture, signed either way.
validate_args=(--path "$app" --arch "$arch" --require-signed)
if [ "$signing" = "developer-id" ]; then
  validate_args+=(--require-stapled)
fi
"$python" "$macos_app" validate "${validate_args[@]}"

codesign --verify --deep --strict --verbose=2 "$app"
details="$(codesign --display --verbose=4 "$app" 2>&1)"
echo "$details"
bundle_id="$("$python" -c 'import plistlib, sys; print(plistlib.load(open(sys.argv[1], "rb"))["CFBundleIdentifier"])' "$app/Contents/Info.plist")"
grep -qx "Identifier=$bundle_id" <<<"$details" \
  || fail "MeManga.app in $dmg is not signed as $bundle_id"

if [ "$signing" = "adhoc" ]; then
  grep -qx "Signature=adhoc" <<<"$details" \
    || fail "MeManga.app in $dmg is not ad-hoc signed"
else
  grep -q "^Authority=Developer ID Application" <<<"$details" \
    || fail "MeManga.app in $dmg is not signed with a Developer ID Application certificate"
  xcrun stapler validate "$app"
  # GitHub macOS runners may ship with Gatekeeper disabled, in which case
  # spctl reports "accepted (override=security disabled)" instead of
  # judging the notarization. Turn it on and prove it.
  echo "spctl --status before: $(spctl --status 2>&1 || true)"
  sudo spctl --global-enable 2>/dev/null || sudo spctl --master-enable
  gk_status="$(spctl --status 2>&1 || true)"
  echo "spctl --status after: $gk_status"
  grep -q "assessments enabled" <<<"$gk_status" \
    || fail "could not enable Gatekeeper assessments"
  assessment="$(spctl --assess --type execute --verbose=4 "$app" 2>&1)" || true
  echo "$assessment"
  grep -q "source=Notarized Developer ID" <<<"$assessment" \
    || fail "Gatekeeper does not accept MeManga.app in $dmg as notarized Developer ID software"
fi

# The app's own launcher, run from the read-only image.
if ! "$app/Contents/MacOS/MeManga" --verify-playwright; then
  echo "----- runtime.log -----"
  for log in "$HOME/Library/Application Support/memanga/runtime.log" \
             "$HOME/.config/memanga/runtime.log"; do
    if [ -f "$log" ]; then
      echo "$log:"
      cat "$log"
    fi
  done
  fail "Playwright self-test failed in MeManga.app from $dmg"
fi

# The Qt Quick interface: its QML files, fonts and Qt modules load from
# the read-only image. Its time is printed so builds can be compared; no
# time fails the gate.
started=$SECONDS
if ! "$app/Contents/MacOS/MeManga" --verify-qml; then
  echo "----- runtime.log -----"
  for log in "$HOME/Library/Application Support/memanga/runtime.log" \
             "$HOME/.config/memanga/runtime.log"; do
    if [ -f "$log" ]; then
      echo "$log:"
      cat "$log"
    fi
  done
  fail "the Qt Quick self-test failed in MeManga.app from $dmg"
fi
echo "Qt Quick self-test, start to exit: $((SECONDS - started)) s"

echo "OK: $dmg holds a launchable $arch MeManga.app ($signing signature) and an Applications link"
