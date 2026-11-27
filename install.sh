#!/usr/bin/env bash
# Install a version of the kit on this Mac.
#
#   ./install.sh [REF]     REF: a commit, branch or tag of this clone (default: HEAD)
#
# Run it from a clone of the kit. The version is unpacked, by its full commit SHA,
# into ~/.local/share/agent-sandbox-kit/versions/<sha>/ and made read-only;
# `current` points at it, and the `agentctl` launcher goes to ~/.local/bin.
# Installing another version moves `current`; the old one stays until you remove it.
#
# Why a read-only copy outside any repository: the kit runs on the Mac with your
# permissions, and an agent can change anything in a repository it works in.
set -euo pipefail

src="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
data="${AGENT_SANDBOX_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/agent-sandbox-kit}"
bindir="${AGENT_SANDBOX_BIN:-$HOME/.local/bin}"

ref="${1:-HEAD}"
sha="$(git -C "$src" rev-parse --verify --quiet "$ref^{commit}")" || { echo "not a commit in $src: $ref" >&2; exit 1; }
dest="$data/versions/$sha"

# Say what is about to run on this Mac with your permissions, and ask, when a
# person is there to answer: a clone may have some other branch checked out.
where="$(git -C "$src" describe --tags --always "$sha" 2>/dev/null || echo "$sha")"
branches="$(git -C "$src" branch -a --contains "$sha" --format='%(refname:short)' 2>/dev/null | tr '\n' ' ')"
echo "kit $sha ($where), on: ${branches:-no branch}"
if [ -t 0 ] && [ "${AGENT_SANDBOX_YES:-0}" != "1" ]; then
  printf 'Install it? [y/N] '
  read -r answer || answer=""
  case "$answer" in y|Y|yes) ;; *) echo "not installed"; exit 1 ;; esac
fi

if [ -f "$dest/tools/run.py" ]; then
  echo "kit $sha is already installed in $dest"
else
  mkdir -p "$data/versions"
  tmp="$(mktemp -d "$data/versions/.tmp.XXXXXX")"
  git -C "$src" archive "$sha" | tar -x -C "$tmp"
  printf '%s\n' "$sha" > "$tmp/.kit-version"
  # rename(2), not mv: if another install of the same version got there first, mv
  # would put this copy inside it. Then that one stays and this one is dropped.
  if ! python3 -I -c 'import os, sys; os.rename(sys.argv[1], sys.argv[2])' "$tmp" "$dest" 2>/dev/null; then
    rm -rf "$tmp"
    [ -f "$dest/tools/run.py" ] || { echo "could not install into $dest" >&2; exit 1; }
  fi
  # Read-only, so nothing run later edits it by accident.
  # To remove a version: chmod -R u+w "$dest" && rm -rf "$dest"
  chmod -R a-w "$dest"
  echo "installed kit $sha in $dest"
fi

# Switch `current` in one step: a running launcher sees the old or the new, never neither.
# Not `mv`: onto an existing link to a directory it moves the new link INTO that
# directory, and GNU and BSD disagree on the flag that stops it. rename(2) does not.
rm -f "$data/.current.new"
ln -s "versions/$sha" "$data/.current.new"
python3 -I -c 'import os, sys; os.replace(sys.argv[1], sys.argv[2])' "$data/.current.new" "$data/current"

mkdir -p "$bindir"
cp "$dest/libexec/agentctl" "$bindir/.agentctl.new"
chmod 755 "$bindir/.agentctl.new"
mv -f "$bindir/.agentctl.new" "$bindir/agentctl"
echo "current: $sha"
echo "launcher: $bindir/agentctl"
case ":$PATH:" in *":$bindir:"*) ;; *) echo "add $bindir to your PATH" ;; esac
