#!/usr/bin/env bash
# Publish the rendered Homebrew cask to the project's tap (issue #320).
# The release job of release.yml runs it after the GitHub release exists,
# and only when the repository has the optional HOMEBREW_TAP_TOKEN
# credential (write access to the tap repository's contents) and the tag
# is a stable version:
#
#   HOMEBREW_TAP_TOKEN=... bash packaging/homebrew/push_tap.sh memanga.rb 1.2.3
#
# It clones the tap (HOMEBREW_TAP_REPOSITORY, by default
# meellm/homebrew-memanga), puts the cask at Casks/memanga.rb and pushes
# one commit, "memanga <version>", to the tap's default branch. A cask
# that is already there unchanged is left as it is. The credential goes to
# git as an HTTP header for this run only; it is never written to the
# clone's configuration or shown in the log.
#
# Users then install with:
#   brew tap meellm/memanga && brew trust --cask meellm/memanga/memanga
#   brew install --cask memanga
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "usage: $0 <memanga.rb> <version>" >&2
  exit 2
fi
cask="$(realpath "$1")"
version="$2"
tap="${HOMEBREW_TAP_REPOSITORY:-meellm/homebrew-memanga}"

fail() {
  echo "::error::$*" >&2
  exit 1
}

[ -n "${HOMEBREW_TAP_TOKEN:-}" ] || fail "HOMEBREW_TAP_TOKEN is not set"
[ -f "$cask" ] || fail "no cask at $cask"
grep -qxF "  version \"$version\"" "$cask" || fail "the cask is not for version $version"

auth="$(printf 'x-access-token:%s' "$HOMEBREW_TAP_TOKEN" | base64 | tr -d '\n')"
echo "::add-mask::$auth"
git_auth=(-c "http.https://github.com/.extraheader=AUTHORIZATION: basic $auth")

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
git "${git_auth[@]}" clone --quiet --depth 1 "https://github.com/$tap.git" "$work/tap"
mkdir -p "$work/tap/Casks"
cp "$cask" "$work/tap/Casks/memanga.rb"
cd "$work/tap"
git add Casks/memanga.rb
if git diff --cached --quiet; then
  echo "The tap already has this cask; nothing to push."
  exit 0
fi
git -c user.name="github-actions[bot]" \
    -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
    commit --quiet -m "memanga $version"
git "${git_auth[@]}" push --quiet origin HEAD
echo "Pushed Casks/memanga.rb for memanga $version to $tap"
