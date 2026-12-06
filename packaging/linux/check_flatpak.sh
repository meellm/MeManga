#!/usr/bin/env bash
# Release gate for the Linux Flatpak bundle (issue #320), on the exact file
# that gets uploaded. The sandbox-packages job of desktop-build.yml runs it
# after linux_package.py flatpak:
#
#   bash packaging/linux/check_flatpak.sh MeManga-linux-x86_64.flatpak \
#       THIRD_PARTY_NOTICES.txt [<work dir of linux_package.py flatpak>]
#
# It installs the bundle for the user (the runtime comes from Flathub),
# checks the runtime, the sandbox permissions and the installed files (no
# notices file; the LGPL components as separate files; the exported desktop
# entry, icons and AppStream metadata validate), then runs the app's
# Playwright self-test inside the sandbox and starts the app under Xvfb: it
# must still be running after 20 seconds. Uninstalling must remove it.
# With the work dir, flatpak-builder-lint's report on the manifest and the
# repository is printed; it does not gate, because its Flathub rules (built
# from source, and so on) do not apply to a bundle of the release build.
#
# The app's data goes to ~/.var/app/io.github.meellm.MeManga and is
# deleted on uninstall; run it with a throwaway HOME on a machine whose
# data matters.
set -euo pipefail

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  echo "usage: $0 <bundle.flatpak> <THIRD_PARTY_NOTICES.txt> [<work dir>]" >&2
  exit 2
fi
bundle="$(realpath "$1")"
notices="$(realpath "$2")"
work="${3:+$(realpath "$3")}"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
app_id=io.github.meellm.MeManga
runtime_branch=26.08
remote_url=https://dl.flathub.org/repo/flathub.flatpakrepo

fail() {
  echo "::error::$*" >&2
  exit 1
}

# flatpak run needs a runtime directory and a session bus.
if [ -z "${XDG_RUNTIME_DIR:-}" ]; then
  if [ -d "/run/user/$(id -u)" ]; then
    export XDG_RUNTIME_DIR="/run/user/$(id -u)"
  else
    XDG_RUNTIME_DIR="$(mktemp -d)"
    export XDG_RUNTIME_DIR
  fi
fi
with_session_bus() {
  if [ -n "${DBUS_SESSION_BUS_ADDRESS:-}" ] || [ -S "$XDG_RUNTIME_DIR/bus" ]; then
    "$@"
  else
    dbus-run-session -- "$@"
  fi
}
print_logs() {
  echo "----- runtime.log -----"
  find "$HOME/.var/app/$app_id" -name runtime.log -exec cat {} \; 2>/dev/null || true
}

flatpak --version
arch="$(flatpak --default-arch)"
flatpak remote-add --user --if-not-exists flathub "$remote_url"
if flatpak info --user "$app_id" >/dev/null 2>&1; then
  fail "$app_id is already installed for this user"
fi

flatpak install --user -y --noninteractive --bundle "$bundle"
flatpak info --user "$app_id"
runtime="$(flatpak info --user --show-runtime "$app_id")"
[ "$runtime" = "org.freedesktop.Platform/$arch/$runtime_branch" ] \
  || fail "the app runs on $runtime, not org.freedesktop.Platform/$arch/$runtime_branch"

# Exactly the permissions of the manifest's finish-args.
perms="$(flatpak info --user --show-permissions "$app_id")"
echo "$perms"
perm_set() {
  sed -n "s/^$1=//p" <<<"$perms" | tr ';' '\n' | sed '/^$/d' | sort | paste -sd' ' -
}
[ "$(perm_set shared)" = "ipc network" ] || fail "shared is not ipc and network"
[ "$(perm_set sockets)" = "fallback-x11 wayland" ] || fail "sockets are not wayland and fallback-x11"
[ "$(perm_set devices)" = "dri" ] || fail "devices is not dri"
[ "$(perm_set filesystems)" = "xdg-download" ] || fail "filesystems is not xdg-download"
grep -qxF 'org.freedesktop.secrets=talk' <<<"$perms" \
  || fail "the app cannot talk to org.freedesktop.secrets"
[ "$(grep -c '=talk$' <<<"$perms")" = 1 ] || fail "the app talks to more D-Bus names"

location="$(flatpak info --user --show-location "$app_id")"
files="$location/files"
[ -x "$files/lib/memanga/MeManga" ] || fail "the app has no lib/memanga/MeManga"
[ -x "$files/bin/memanga-desktop" ] || fail "the app has no bin/memanga-desktop"
[ -f "$files/share/licenses/$app_id/LICENSE" ] || fail "the app has no LICENSE"
[ -z "$(find "$location" -iname '*THIRD_PARTY_NOTICES*')" ] \
  || fail "the app carries the third-party notices file"
python3 "$repo/packaging/third_party_notices.py" check-bundle "$files/lib/memanga" \
  --notices "$notices"
appstreamcli validate --no-net "$files/share/metainfo/$app_id.metainfo.xml"

# What the desktop shows: the exported menu entry and icons, in the user
# installation that holds the app (<installation>/app/<id>/...).
installation="${location%%/app/$app_id/*}"
[ "$installation" != "$location" ] || fail "cannot tell the installation of $location"
exports="$installation/exports/share"
desktop="$exports/applications/$app_id.desktop"
[ -f "$desktop" ] || fail "no exported desktop entry $desktop"
cat "$desktop"
desktop-file-validate "$desktop"
grep -q "^Exec=.*flatpak run .*$app_id" "$desktop" || fail "the menu entry does not run the Flatpak"
for size in 16 32 48 64 128 256 512; do
  icon="$exports/icons/hicolor/${size}x${size}/apps/$app_id.png"
  [ -f "$icon" ] || fail "no exported icon $icon"
done

if [ -n "$work" ]; then
  echo "----- flatpak-builder-lint (not a gate) -----"
  builder_installed=yes
  flatpak info --user org.flatpak.Builder >/dev/null 2>&1 || builder_installed=no
  if flatpak install --user -y --noninteractive flathub org.flatpak.Builder; then
    flatpak run --command=flatpak-builder-lint org.flatpak.Builder \
      manifest "$work/$app_id.yml" || true
    flatpak run --command=flatpak-builder-lint org.flatpak.Builder \
      repo "$work/repo" || true
    if [ "$builder_installed" = no ]; then
      flatpak uninstall --user -y --noninteractive org.flatpak.Builder || true
    fi
  fi
  echo "---------------------------------------------"
fi

# The browsers Playwright downloads must start inside the sandbox.
status=0
with_session_bus flatpak run --user "$app_id" --verify-playwright || status=$?
if [ "$status" -ne 0 ]; then
  print_logs
  fail "the Playwright self-test failed in the Flatpak (exit $status)"
fi

# The app starts and keeps running (timeout ends it: 124).
status=0
with_session_bus xvfb-run -a -s "-ac -screen 0 1280x800x24" \
  timeout 20 flatpak run --user "$app_id" || status=$?
if [ "$status" -ne 124 ]; then
  print_logs
  fail "the app did not keep running in the Flatpak (exit $status, expected 124)"
fi

flatpak uninstall --user -y --noninteractive --delete-data "$app_id"
if flatpak info --user "$app_id" >/dev/null 2>&1; then
  fail "uninstalling left $app_id installed"
fi
[ ! -e "$desktop" ] || fail "uninstalling left $desktop"

echo "OK: $(basename "$bundle") installs, runs Playwright, starts and uninstalls cleanly"
