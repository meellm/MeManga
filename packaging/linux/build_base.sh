#!/usr/bin/env bash
# Prepares the Linux build base of the desktop release (issue #320).
#
# The Linux app is built in Debian 11 (bullseye): a frozen app needs the
# glibc of the system it was built on, and Debian 11 has 2.31, so the
# download runs on Debian 11, Ubuntu 20.04 and later.
# .github/workflows/desktop-build.yml runs this as root in the
# digest-pinned python:3.12-bullseye container, before the Python lock is
# installed. To reproduce the build base by hand:
#
#   docker run --rm -v "$PWD:/src" -w /src python:3.12-bullseye@sha256:<digest> \
#       bash packaging/linux/build_base.sh
#
# apt reads one fixed snapshot of the Debian archive, so every build gets
# the same package versions. A snapshot's Release files are past their
# Valid-Until date by design, so that check is off for these sources only;
# their signatures are still checked against the image's Debian keyring.
#
# The packages are the system libraries that the Qt XCB platform plugin
# and the image format plugins link against, and that PyInstaller bundles
# (without them the frozen app fails on a plain desktop with "Could not
# load the Qt platform plugin 'xcb'"), and binutils for objdump, which
# PyInstaller and packaging/check_floors.py use.
set -euo pipefail

SNAPSHOT=20250724T000000Z
ARCHIVE=https://snapshot.debian.org/archive
PACKAGES=(
  libxcb-cursor0 libxcb-icccm4 libxcb-image0
  libxcb-keysyms1 libxcb-randr0 libxcb-render-util0
  libxcb-shape0 libxcb-sync1 libxcb-util1
  libxcb-xfixes0 libxcb-xkb1 libxkbcommon-x11-0
  libegl1 libgl1 libfontconfig1 libdbus-1-3
  binutils
)

if [ "$(id -u)" -ne 0 ]; then
  echo "error: run as root, as the build container does" >&2
  exit 1
fi
# shellcheck disable=SC1091
. /etc/os-release
if [ "${ID:-}" != "debian" ] || [ "${VERSION_CODENAME:-}" != "bullseye" ]; then
  echo "error: expected Debian 11 (bullseye), found ${PRETTY_NAME:-an unknown system}" >&2
  exit 1
fi

rm -f /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources
cat > /etc/apt/sources.list <<EOF
deb [check-valid-until=no] $ARCHIVE/debian/$SNAPSHOT bullseye main
deb [check-valid-until=no] $ARCHIVE/debian/$SNAPSHOT bullseye-updates main
deb [check-valid-until=no] $ARCHIVE/debian-security/$SNAPSHOT bullseye-security main
EOF

apt_options=(-o Acquire::Retries=5 -o Acquire::http::Timeout=60 -o Acquire::https::Timeout=60)
apt-get "${apt_options[@]}" update
DEBIAN_FRONTEND=noninteractive apt-get "${apt_options[@]}" install -y "${PACKAGES[@]}"

echo "Debian snapshot $SNAPSHOT:"
dpkg-query -W -f='  ${Package} ${Version}\n' "${PACKAGES[@]}"
echo "glibc: $(getconf GNU_LIBC_VERSION)"
