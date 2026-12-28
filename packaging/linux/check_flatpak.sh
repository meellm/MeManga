#!/usr/bin/env bash
# Release gate for the Linux Flatpak bundle (issue #320), on the exact file
# that gets uploaded. The flatpak-packages job of desktop-build.yml runs it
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
# repository is printed at the end; it does not gate, because its Flathub
# rules (built from source, and so on) do not apply to a bundle of the
# release build.
#
# When a check fails, the gate prints what flatpak reports about the app,
# the exported files, the app's data and logs, and the libraries the app
# and the browsers cannot find inside the sandbox.
#
#   bash packaging/linux/check_flatpak.sh --permissions < permissions.txt
#
# checks only the output of `flatpak info --show-permissions` given on
# standard input (the unit tests run this part on its own).
#
# The app's data goes to ~/.var/app/io.github.meellm.MeManga and is
# deleted on uninstall; run it with a throwaway HOME on a machine whose
# data matters.
set -euo pipefail

app_id=io.github.meellm.MeManga

fail() {
  echo "::error::$*" >&2
  exit 1
}

# The permission check reads `flatpak info --show-permissions` from $perms.
perm_set() {
  # The values of "<key>=a;b;" in the [Context] section, sorted.
  sed -n "s/^$1=//p" <<<"$perms" | tr ';' '\n' | sed '/^$/d' | LC_ALL=C sort \
    | paste -s -d ' ' -
}
expect_perms() {
  local got
  got="$(perm_set "$1")"
  [ "$got" = "$2" ] || fail "$1 is '$got', expected '$2'"
}
# Exactly the permissions of the manifest's finish-args: no other socket
# (pulseaudio, ssh-auth, ...), device, file system, D-Bus name or kind of
# permission.
check_permissions() {
  local keys sockets names
  keys="$(awk -F= '/^\[/ { context = ($0 == "[Context]"); next }
                   context && /^[a-z-]+=/ { print $1 }' <<<"$perms" \
            | LC_ALL=C sort | paste -s -d ' ' -)"
  [ "$keys" = "devices filesystems shared sockets" ] \
    || fail "the [Context] permissions are '$keys', expected 'devices filesystems shared sockets'"
  expect_perms shared "ipc network"
  # flatpak 1.14 (Ubuntu 24.04) lists fallback-x11 as x11 too
  # ("sockets=x11;wayland;fallback-x11;"); other versions list it alone.
  sockets="$(perm_set sockets)"
  case "$sockets" in
    "fallback-x11 wayland" | "fallback-x11 wayland x11") ;;
    *) fail "sockets is '$sockets', expected 'fallback-x11 wayland' (x11 may be listed with fallback-x11)" ;;
  esac
  expect_perms devices "dri"
  expect_perms filesystems "xdg-download"
  names="$(grep -E '^[^=]+=(talk|own|see|none)$' <<<"$perms" || true)"
  [ "$names" = "org.freedesktop.secrets=talk" ] \
    || fail "the D-Bus policy is '$names', expected only org.freedesktop.secrets=talk"
}

if [ "$#" -eq 1 ] && [ "$1" = "--permissions" ]; then
  perms="$(cat)"
  check_permissions
  echo "OK: the permissions are the manifest's"
  exit 0
fi

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
  echo "usage: $0 <bundle.flatpak> <THIRD_PARTY_NOTICES.txt> [<work dir>]" >&2
  echo "       $0 --permissions < <output of flatpak info --show-permissions>" >&2
  exit 2
fi
bundle="$(realpath "$1")"
notices="$(realpath "$2")"
work="${3:+$(realpath "$3")}"
repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
runtime_branch=26.08
remote_url=https://dl.flathub.org/repo/flathub.flatpakrepo
data="$HOME/.var/app/$app_id"
exports=""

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

# Run inside the sandbox: the libraries that the Qt platform plugin and the
# browsers Playwright downloaded cannot find.
missing_libraries='
for f in $(find /app/lib/memanga -name "libqxcb.so*" 2>/dev/null) \
         $(find "${XDG_CACHE_HOME:-$HOME/.cache}/ms-playwright" -maxdepth 4 -type f \
             \( -name firefox -o -name libxul.so -o -name chrome \
                -o -name chrome-headless-shell -o -name headless_shell \) 2>/dev/null); do
  echo "$f:"
  LD_LIBRARY_PATH="$(dirname "$f")" ldd "$f" 2>&1 | grep -E "not found|error" || echo "  (none missing)"
done'

diagnose() {
  set +e
  echo "::group::Flatpak diagnostics"
  flatpak --version
  flatpak remotes --user --show-details
  flatpak list --user --all --columns=application,branch,arch,origin
  flatpak ps
  if flatpak info --user "$app_id" >/dev/null 2>&1; then
    flatpak info --user "$app_id"
    flatpak info --user --show-metadata "$app_id"
    flatpak info --user --show-permissions "$app_id"
  else
    echo "$app_id is not installed for this user"
  fi
  if [ -n "$exports" ] && [ -d "$exports" ]; then
    echo "----- exported files -----"
    find "$exports" -name "$app_id*" -exec ls -l {} \;
  fi
  if [ -d "$data" ]; then
    echo "----- $data -----"
    find "$data" -maxdepth 4 | head -n 200
    find "$data" -name runtime.log -print -exec tail -n 200 {} \;
  fi
  if flatpak info --user "$app_id" >/dev/null 2>&1; then
    echo "----- libraries not found inside the sandbox -----"
    with_session_bus timeout 120 flatpak run --user --command=sh "$app_id" \
      -c "$missing_libraries"
    echo "----- flatpak run -v (the sandbox flatpak sets up) -----"
    with_session_bus timeout 60 flatpak run -v --user --command=true "$app_id" 2>&1 \
      | tail -n 80
  fi
  echo "::endgroup::"
}
on_exit() {
  local status=$?
  trap - EXIT
  if [ "$status" -ne 0 ]; then
    diagnose
  fi
  exit "$status"
}
trap on_exit EXIT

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

perms="$(flatpak info --user --show-permissions "$app_id")"
echo "$perms"
check_permissions

location="$(flatpak info --user --show-location "$app_id")"
echo "Installed at $location"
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

# The browsers Playwright downloads must start inside the sandbox.
status=0
with_session_bus flatpak run --user "$app_id" --verify-playwright || status=$?
if [ "$status" -ne 0 ]; then
  fail "the Playwright self-test failed in the Flatpak (exit $status)"
fi

# The Qt Quick interface loads inside the sandbox (no display here: the
# self-test selects Qt's offscreen platform itself).
status=0
with_session_bus flatpak run --user "$app_id" --verify-qml || status=$?
if [ "$status" -ne 0 ]; then
  fail "the Qt Quick self-test failed in the Flatpak (exit $status)"
fi

# The app starts and keeps running (timeout ends it: 124). Its window must
# open on Xvfb, not on the Wayland desktop of a host that has one: without
# the Wayland socket, fallback-x11 gives the sandbox the X11 display.
report="$(mktemp)"
xvfb=0
with_session_bus xvfb-run -a -s "-ac -screen 0 1280x800x24" \
  sh -c 'report=$1; shift; "$@"; status=$?; echo "$status" >"$report"; exit "$status"' \
  sh "$report" timeout 20 flatpak run --user --nosocket=wayland --unset-env=WAYLAND_DISPLAY "$app_id" \
  || xvfb=$?
status="$(cat "$report")"
[ -n "$status" ] || fail "the app did not start in the Flatpak (xvfb-run exited with $xvfb)"
if [ "$status" -ne 124 ]; then
  fail "the app did not keep running in the Flatpak (exit $status, expected 124)"
fi
[ "$xvfb" -eq 124 ] || [ "$xvfb" -eq 5 ] || fail "the X display was lost (xvfb-run exited with $xvfb)"

# Ending flatpak run ends the sandbox; an instance left running is shown
# and stopped before uninstalling.
if flatpak ps --columns=application | grep -qxF "$app_id"; then
  echo "::warning::$app_id is still running after its sandbox was ended"
  flatpak ps
  flatpak kill "$app_id" || true
fi
flatpak uninstall --user -y --noninteractive --delete-data "$app_id"
if flatpak info --user "$app_id" >/dev/null 2>&1; then
  fail "uninstalling left $app_id installed"
fi
[ ! -e "$desktop" ] || fail "uninstalling left $desktop"
if [ -e "$data" ]; then
  echo "Note: uninstalling with --delete-data left $data:"
  find "$data" -maxdepth 3 | head -n 50
fi

if [ -n "$work" ]; then
  # Not a gate: its output is printed and its result ignored. org.flatpak.Builder
  # is a large download, so each part has a time limit.
  echo "::group::flatpak-builder-lint (not a gate)"
  builder_installed=yes
  flatpak info --user org.flatpak.Builder >/dev/null 2>&1 || builder_installed=no
  if timeout 900 flatpak install --user -y --noninteractive flathub org.flatpak.Builder; then
    with_session_bus timeout 300 flatpak run --command=flatpak-builder-lint org.flatpak.Builder \
      manifest "$work/$app_id.yml" || true
    with_session_bus timeout 300 flatpak run --command=flatpak-builder-lint org.flatpak.Builder \
      repo "$work/repo" || true
    if [ "$builder_installed" = no ]; then
      flatpak uninstall --user -y --noninteractive org.flatpak.Builder || true
    fi
  else
    echo "org.flatpak.Builder could not be installed; no lint report"
  fi
  echo "::endgroup::"
fi

echo "OK: $(basename "$bundle") installs, runs Playwright, starts and uninstalls cleanly"
