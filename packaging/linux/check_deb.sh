#!/usr/bin/env bash
# Release gate for the Linux .deb (issue #320), on the exact file that gets
# uploaded. The linux-packages job of desktop-build.yml runs it on the
# Ubuntu host, where sudo needs no prompt, after linux_package.py deb:
#
#   bash packaging/linux/check_deb.sh MeManga-linux-amd64.deb \
#       THIRD_PARTY_NOTICES.txt 2.31
#
# The arguments are the package, the third-party notices generated for its
# build and the glibc floor. The package must be "memanga" for this host's
# architecture, list the app, command, desktop entry, icons, metadata and
# copyright file, and carry no notices file. lintian's report is printed
# and does not gate: a binary bundle in /opt cannot be lintian-clean. apt
# then installs it (with its Depends, without Recommends); the installed
# desktop entry and AppStream metadata must validate, and the installed
# app must keep its LGPL components as separate files and need no newer
# glibc than the floor. Removing it must remove /opt/MeManga and the command.
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: $0 <package.deb> <THIRD_PARTY_NOTICES.txt> <glibc floor>" >&2
  exit 2
fi
deb="$(realpath "$1")"
notices="$(realpath "$2")"
floor="$3"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
app_id=io.github.meellm.MeManga

fail() {
  echo "::error::$*" >&2
  exit 1
}

dpkg-deb --info "$deb"
[ "$(dpkg-deb --field "$deb" Package)" = memanga ] || fail "the package is not named memanga"
arch="$(dpkg-deb --field "$deb" Architecture)"
[ "$arch" = "$(dpkg --print-architecture)" ] \
  || fail "the package is for $arch, this host is $(dpkg --print-architecture)"
contents="$(dpkg-deb --contents "$deb" | awk '{print $6}')"
for path in ./opt/MeManga/MeManga ./opt/MeManga/_internal/ ./usr/bin/memanga-desktop \
            "./usr/share/applications/$app_id.desktop" \
            "./usr/share/metainfo/$app_id.metainfo.xml" \
            ./usr/share/doc/memanga/copyright; do
  grep -qxF "$path" <<<"$contents" || fail "the package has no $path"
done
for size in 16 32 48 64 128 256 512; do
  icon="./usr/share/icons/hicolor/${size}x${size}/apps/$app_id.png"
  grep -qxF "$icon" <<<"$contents" || fail "the package has no $icon"
done
if grep -qi 'THIRD_PARTY_NOTICES' <<<"$contents"; then
  fail "the package carries the third-party notices file"
fi

echo "----- lintian (not a gate) -----"
lintian --no-tag-display-limit "$deb" || true
echo "--------------------------------"

if dpkg -s memanga >/dev/null 2>&1; then
  fail "memanga is already installed on this host"
fi
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$deb"
dpkg -s memanga | grep -E '^(Status|Version):'
dpkg -s memanga | grep -qx 'Status: install ok installed' || fail "memanga is not installed"
[ -x /opt/MeManga/MeManga ] || fail "/opt/MeManga/MeManga is not executable"
[ -x /usr/bin/memanga-desktop ] || fail "/usr/bin/memanga-desktop is not executable"
desktop-file-validate "/usr/share/applications/$app_id.desktop"
appstreamcli validate --no-net "/usr/share/metainfo/$app_id.metainfo.xml"
python3 "$repo/packaging/third_party_notices.py" check-bundle /opt/MeManga --notices "$notices"
python3 "$repo/packaging/check_floors.py" elf /opt/MeManga --glibc "$floor"

sudo DEBIAN_FRONTEND=noninteractive apt-get remove -y memanga
[ ! -e /opt/MeManga ] || fail "removing the package left /opt/MeManga"
[ ! -e /usr/bin/memanga-desktop ] || fail "removing the package left /usr/bin/memanga-desktop"

echo "OK: $(basename "$deb") installs, validates and removes cleanly"
