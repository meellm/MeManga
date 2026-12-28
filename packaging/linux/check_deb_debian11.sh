#!/usr/bin/env bash
# Release gate for the Linux .deb (issue #320) on its oldest target,
# Debian 11 (glibc 2.31). The linux-packages job of desktop-build.yml runs
# it as root in the digest-pinned debian:bullseye slim image, a minimal
# system with none of the libraries the app needs:
#
#   docker run --rm -v "$PWD:/work" -w /work debian:bullseye-<date>-slim@sha256:<digest> \
#       bash packaging/linux/check_deb_debian11.sh MeManga-linux-amd64.deb
#
# apt reads the fixed Debian snapshot of the build base (build_base.sh),
# over plain HTTP because the slim image has no CA certificates; apt checks
# the archive signatures against the image's Debian keyring either way.
#
# The package is installed with its Depends only (no Recommends). Then:
# - the launcher, Python, Qt and the Qt XCB platform plugin must resolve
#   every library they link against, with _internal on the library path as
#   the launcher sets it. Other unresolved libraries are listed and do not
#   gate: Qt plugins MeManga does not use (Wayland, EGLFS, ...) link to
#   libraries the app does not depend on.
# - the app must start and still be running after 20 seconds under Xvfb,
#   which is installed after the library check.
set -euo pipefail

SNAPSHOT=20250724T000000Z
ARCHIVE=http://snapshot.debian.org/archive
APP=/opt/MeManga
CORE=(
  MeManga
  _internal/libpython3.12.so.1.0
  _internal/libQt6Core.so.6
  _internal/libQt6Gui.so.6
  _internal/libQt6Widgets.so.6
  _internal/libQt6DBus.so.6
  _internal/libQt6XcbQpa.so.6
  _internal/PySide6/QtWidgets.abi3.so
  _internal/PySide6/Qt/plugins/platforms/libqxcb.so
)

fail() {
  echo "::error::$*" >&2
  exit 1
}

if [ "$#" -ne 1 ]; then
  echo "usage: $0 <package.deb>" >&2
  exit 2
fi
deb="$(realpath "$1")"
if [ "$(id -u)" -ne 0 ]; then
  fail "run as root, as the container does"
fi
# shellcheck disable=SC1091
. /etc/os-release
if [ "${ID:-}" != "debian" ] || [ "${VERSION_CODENAME:-}" != "bullseye" ]; then
  fail "expected Debian 11 (bullseye), found ${PRETTY_NAME:-an unknown system}"
fi

rm -f /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources
cat > /etc/apt/sources.list <<SOURCES
deb [check-valid-until=no] $ARCHIVE/debian/$SNAPSHOT bullseye main
deb [check-valid-until=no] $ARCHIVE/debian/$SNAPSHOT bullseye-updates main
deb [check-valid-until=no] $ARCHIVE/debian-security/$SNAPSHOT bullseye-security main
SOURCES
apt_options=(-o Acquire::Retries=5 -o Acquire::http::Timeout=60)
apt-get "${apt_options[@]}" update
DEBIAN_FRONTEND=noninteractive apt-get "${apt_options[@]}" install -y \
  --no-install-recommends "$deb"
dpkg -s memanga | grep -E '^(Status|Version):'
echo "glibc: $(getconf GNU_LIBC_VERSION)"

missing=0
for rel in "${CORE[@]}"; do
  file="$APP/$rel"
  [ -f "$file" ] || fail "the installed app has no $rel"
  libraries="$(LD_LIBRARY_PATH="$APP/_internal" ldd "$file" 2>&1 || true)"
  grep -q '=>' <<<"$libraries" || fail "ldd cannot read $rel: $libraries"
  unresolved="$(grep 'not found' <<<"$libraries" || true)"
  if [ -n "$unresolved" ]; then
    echo "::error::$rel needs libraries the package does not depend on:"
    echo "$unresolved"
    missing=1
  fi
done
[ "$missing" -eq 0 ] || fail "the Depends of the package are incomplete"
echo "OK: the launcher, Python, Qt and the XCB platform plugin resolve every library"

echo "----- other unresolved libraries (not a gate) -----"
find "$APP" -type f -name '*.so*' -print0 \
  | while IFS= read -r -d '' file; do
      { LD_LIBRARY_PATH="$APP/_internal" ldd "$file" 2>/dev/null || true; } \
        | sed -n "s|^[[:space:]]*\\(.*not found\\)|${file#"$APP"/}: \\1|p"
    done | sort -u
echo "---------------------------------------------------"

DEBIAN_FRONTEND=noninteractive apt-get "${apt_options[@]}" install -y \
  --no-install-recommends xvfb xauth
home="$(mktemp -d)"
report="$(mktemp)"
xvfb=0
HOME="$home" xvfb-run -a sh -c 'report=$1; shift; "$@"; status=$?; echo "$status" >"$report"; exit "$status"' \
  sh "$report" timeout 20 memanga-desktop || xvfb=$?
status="$(cat "$report")"
find "$home" -type f \( -name runtime.log -o -name crash.log \) \
  -exec sh -c 'for f; do echo "----- $f -----"; cat "$f"; done' sh {} +
[ -n "$status" ] || fail "memanga-desktop did not start (xvfb-run exited with $xvfb)"
[ "$status" -eq 124 ] || fail "memanga-desktop exited with $status within 20 seconds"
[ "$xvfb" -eq 124 ] || [ "$xvfb" -eq 5 ] || fail "the X display was lost (xvfb-run exited with $xvfb)"
echo "OK: memanga-desktop is still running after 20 seconds on Debian 11"
