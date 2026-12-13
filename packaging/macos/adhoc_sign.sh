#!/usr/bin/env bash
# Ad-hoc sign MeManga.app on the unsigned release path (issue #320).
#
# Usage: packaging/macos/adhoc_sign.sh <MeManga.app>
#
# Without the paid Apple Developer ID credentials the macOS app ships
# without a trusted signature. A downloaded bundle that is not
# consistently signed can be reported by Gatekeeper as "damaged", with no
# way past it. An ad-hoc signature (the "-" identity) seals the whole
# bundle. Gatekeeper then says instead that it cannot verify the
# developer, and the user can allow the app once in System Settings >
# Privacy & Security > Open Anyway. Ad-hoc signing adds no trust; it only
# makes the bundle consistent.
#
# --deep also signs every library in Contents/Frameworks, so the seal is
# made over code signed the same way.
#
# The notarized path signs the bundle with the Developer ID identity
# instead and does not run this script.
set -euo pipefail

fail() {
  echo "::error::$*" >&2
  exit 1
}

[ $# -eq 1 ] || {
  echo "usage: $0 <MeManga.app>" >&2
  exit 2
}
app="${1%/}"
[ -d "$app" ] || fail "$app is not an app bundle directory"
plist="$app/Contents/Info.plist"
[ -f "$plist" ] || fail "$plist is missing"

python="${PYTHON:-python3}"
bundle_id="$("$python" -c 'import plistlib, sys; print(plistlib.load(open(sys.argv[1], "rb"))["CFBundleIdentifier"])' "$plist")"

codesign --force --deep --sign - "$app"
codesign --verify --deep --strict --verbose=2 "$app"

details="$(codesign --display --verbose=4 "$app" 2>&1)"
echo "$details"
grep -qx "Signature=adhoc" <<<"$details" || fail "$app is not ad-hoc signed"
grep -qx "Identifier=$bundle_id" <<<"$details" \
  || fail "$app signature identifier is not $bundle_id"
echo "OK: $app is ad-hoc signed as $bundle_id"
