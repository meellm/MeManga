#!/usr/bin/env bash
# Release gate for the Linux snap (issue #320), on the exact file that gets
# uploaded. The sandbox-packages job of desktop-build.yml runs it after
# linux_package.py snap, on a host with snapd where sudo needs no prompt:
#
#   bash packaging/linux/check_snap.sh MeManga-linux-amd64.snap \
#       THIRD_PARTY_NOTICES.txt
#
# The snap must be "memanga" (core24, strict) for this host's architecture,
# hold the app, its desktop entry and icon, and carry no notices file. It is
# installed with --dangerous (it is not from the Snap Store); the plugs that
# connect on their own must be connected, and the installed app must keep
# its LGPL components as separate files. Then the app's Playwright
# self-test runs inside the snap and the app starts under Xvfb: it must
# still be running after 20 seconds. Removing it (with --purge, which also
# deletes the app's data in ~/snap/memanga) must remove it.
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "usage: $0 <memanga.snap> <THIRD_PARTY_NOTICES.txt>" >&2
  exit 2
fi
snap_file="$(realpath "$1")"
notices="$(realpath "$2")"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
name=memanga

fail() {
  echo "::error::$*" >&2
  exit 1
}
print_logs() {
  echo "----- runtime.log -----"
  find "$HOME/snap/$name" -name runtime.log -exec cat {} \; 2>/dev/null || true
}

snap version
snap debug confinement || true

listing="$(unsquashfs -l "$snap_file")"
for path in meta/snap.yaml meta/gui/icon.png "meta/gui/$name.desktop" \
            lib/memanga/MeManga lib/memanga/_internal \
            usr/share/metainfo/io.github.meellm.MeManga.metainfo.xml; do
  grep -qxF "squashfs-root/$path" <<<"$listing" || fail "the snap has no $path"
done
if grep -qi 'THIRD_PARTY_NOTICES' <<<"$listing"; then
  fail "the snap carries the third-party notices file"
fi
snap_yaml="$(unsquashfs -cat "$snap_file" meta/snap.yaml)"
echo "$snap_yaml"
grep -qx "name: $name" <<<"$snap_yaml" || fail "the snap is not named $name"
grep -qx 'base: core24' <<<"$snap_yaml" || fail "the snap's base is not core24"
grep -qx 'confinement: strict' <<<"$snap_yaml" || fail "the snap is not strictly confined"
grep -qxF -e "- $(dpkg --print-architecture)" <<<"$snap_yaml" \
  || fail "the snap is not built for $(dpkg --print-architecture)"

if snap list "$name" >/dev/null 2>&1; then
  fail "$name is already installed on this host"
fi
sudo snap install --dangerous "$snap_file"
snap list "$name"

# The plugs snapd connects on its own; removable-media and
# password-manager-service are connected by the user (the app works
# without them).
connections="$(snap connections "$name")"
echo "$connections"
for plug in desktop desktop-legacy wayland x11 opengl network home browser-support; do
  slot="$(awk -v p="$name:$plug" '$2 == p {print $3}' <<<"$connections")"
  [ -n "$slot" ] && [ "$slot" != "-" ] || fail "the $plug plug is not connected"
done
for plug in removable-media password-manager-service; do
  awk -v p="$name:$plug" '$2 == p {found = 1} END {exit !found}' <<<"$connections" \
    || fail "the snap has no $plug plug"
done

python3 "$repo/packaging/third_party_notices.py" check-bundle "/snap/$name/current/lib/memanga" \
  --notices "$notices"
desktop="/var/lib/snapd/desktop/applications/${name}_${name}.desktop"
[ -f "$desktop" ] || fail "no installed desktop entry $desktop"
cat "$desktop"
desktop-file-validate "$desktop"
# snapd drops an Exec or Icon it does not accept; the menu entry needs both.
grep -q "^Exec=.*/snap/bin/$name\( \|$\)" "$desktop" \
  || fail "the menu entry does not run the snap"
grep -q "^Icon=/snap/$name/" "$desktop" || fail "the menu entry has no icon from the snap"

# The browsers Playwright downloads must start inside the snap.
status=0
snap run "$name" --verify-playwright || status=$?
if [ "$status" -ne 0 ]; then
  print_logs
  fail "the Playwright self-test failed in the snap (exit $status)"
fi

# The app starts and keeps running (timeout ends it: 124). The snap has a
# /tmp of its own, so the X server takes connections without the
# authority file (-ac).
status=0
xvfb-run -a -s "-ac -screen 0 1280x800x24" timeout 20 snap run "$name" || status=$?
if [ "$status" -ne 124 ]; then
  print_logs
  fail "the app did not keep running in the snap (exit $status, expected 124)"
fi

sudo snap remove --purge "$name"
if snap list "$name" >/dev/null 2>&1; then
  fail "removing the snap left $name installed"
fi
[ ! -e "$desktop" ] || fail "removing the snap left $desktop"

echo "OK: $(basename "$snap_file") installs, runs Playwright, starts and removes cleanly"
