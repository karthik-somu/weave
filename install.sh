#!/usr/bin/env bash
# Symlink the weave skills into a harness's skills folder (default: Claude Code's).
#   ./install.sh                         -> all skills into ~/.claude/skills
#   ./install.sh ~/.agents/skills        -> any other harness that reads SKILL.md folders
#   ./install.sh --only unravel [dest]   -> just /unravel, to understand a repo without running weave
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
skills=(weave weave-run unravel)
if [ "${1:-}" = "--only" ]; then
  [ -n "${2:-}" ] || { echo "usage: ./install.sh --only <skill> [dest]"; exit 1; }
  skills=("$2"); shift 2
fi
dest="${1:-$HOME/.claude/skills}"
mkdir -p "$dest"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "weave needs Python 3.11+"; exit 1; }
for s in "${skills[@]}"; do
  [ -d "$here/skills/$s" ] || { echo "no skill '$s' in $here/skills"; exit 1; }
  target="$dest/$s"
  if [ -e "$target" ] && [ ! -L "$target" ]; then
    echo "skip $target: exists and is not a symlink"; continue
  fi
  ln -sfn "$here/skills/$s" "$target"
  echo "linked $target -> $here/skills/$s"
done
# /weave-status was replaced by /unravel (viewing) and /weave-run (acting) in v0.5.0
old="$dest/weave-status"
if [ -L "$old" ] && [ "$(readlink "$old")" = "$here/skills/weave-status" ]; then
  rm "$old" && echo "removed $old (replaced by /unravel and /weave-run)"
fi
