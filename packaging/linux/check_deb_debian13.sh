#!/usr/bin/env bash
# Release gate for the Linux .deb (issue #320) on a current system,
# Debian 13. The linux-packages job of desktop-build.yml runs it as root in
# the digest-pinned debian:trixie slim image:
#
#   docker run --rm -v "$PWD:/work" -w /work debian:trixie-<date>-slim@sha256:<digest> \
#       bash packaging/linux/check_deb_debian13.sh MeManga-linux-amd64.deb
#
# The app is built on Debian 11 and carries that system's GLib, Cairo and
# Pango; Debian 13's own are newer. The browsers Playwright downloads link
# against the system's GTK, so they must not get the app's libraries: with
# them, Firefox stops with "Couldn't load XPCOM". The package is installed
# as a user installs it, with its Recommends (the browsers' libraries).
# Then, as a normal user:
# - memanga-desktop --verify-playwright must download Firefox and Chromium,
#   start each and load a page in it (network access needed);
# - memanga-desktop --verify-qml must load the Qt Quick interface without a
#   display (it selects Qt's offscreen platform itself);
# - the app must start and still be running after 20 seconds under Xvfb.
set -euo pipefail

APP=/opt/MeManga
USER_NAME=memanga-check
USER_HOME="/home/$USER_NAME"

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
if [ "${ID:-}" != "debian" ] || [ "${VERSION_CODENAME:-}" != "trixie" ]; then
  fail "expected Debian 13 (trixie), found ${PRETTY_NAME:-an unknown system}"
fi

apt_options=(-o Acquire::Retries=5 -o Acquire::http::Timeout=60)
apt-get "${apt_options[@]}" update
DEBIAN_FRONTEND=noninteractive apt-get "${apt_options[@]}" install -y "$deb"
DEBIAN_FRONTEND=noninteractive apt-get "${apt_options[@]}" install -y \
  --no-install-recommends xvfb xauth
dpkg -s memanga | grep -E '^(Status|Version):'
echo "glibc: $(getconf GNU_LIBC_VERSION)"
echo "system GLib: $(dpkg-query -W -f='${Version}' 'libglib2.0-0t64')"
echo "GLib in the app: $(find "$APP/_internal" -maxdepth 1 -name 'libglib-2.0.so.*' \
  -printf '%f\n' | sort | paste -sd' ' -)"

useradd --create-home --shell /bin/bash "$USER_NAME"
as_user() {
  runuser -u "$USER_NAME" -- env HOME="$USER_HOME" "$@"
}
print_logs() {
  find "$USER_HOME" -type f \( -name runtime.log -o -name crash.log \) \
    -exec sh -c 'for f; do echo "----- $f -----"; cat "$f"; done' sh {} +
}

# The browsers start from the app with the system's libraries and each
# loads a page (the self-test checks its title).
set +e
output="$(as_user memanga-desktop --verify-playwright 2>&1)"
status=$?
set -e
echo "$output"
if [ "$status" -ne 0 ]; then
  print_logs
  fail "memanga-desktop --verify-playwright exited with $status on Debian 13"
fi
if ! grep -q '^\[Verify\] PASS' <<<"$output"; then
  print_logs
  grep -rqs '^\[Verify\] PASS' "$USER_HOME" \
    || fail "the Playwright self-test reported no PASS"
fi
echo "OK: Firefox and Chromium start from the app and load a page on Debian 13"

# The Qt Quick interface loads with the system's libraries, no display.
set +e
output="$(as_user memanga-desktop --verify-qml 2>&1)"
status=$?
set -e
echo "$output"
if [ "$status" -ne 0 ]; then
  print_logs
  fail "memanga-desktop --verify-qml exited with $status on Debian 13"
fi
if ! grep -q '^\[Verify\] PASS: QML interface loaded' <<<"$output"; then
  print_logs
  fail "the Qt Quick self-test reported no PASS"
fi
echo "OK: the Qt Quick interface loads on Debian 13"

report="$(as_user mktemp)"
xvfb=0
as_user xvfb-run -a sh -c 'report=$1; shift; "$@"; status=$?; echo "$status" >"$report"; exit "$status"' \
  sh "$report" timeout 20 memanga-desktop || xvfb=$?
status="$(cat "$report")"
print_logs
[ -n "$status" ] || fail "memanga-desktop did not start (xvfb-run exited with $xvfb)"
[ "$status" -eq 124 ] || fail "memanga-desktop exited with $status within 20 seconds"
[ "$xvfb" -eq 124 ] || [ "$xvfb" -eq 5 ] || fail "the X display was lost (xvfb-run exited with $xvfb)"
echo "OK: memanga-desktop is still running after 20 seconds on Debian 13"
