#!/usr/bin/env bash
# Symlink the weave skills into a harness's skills folder (default: Claude Code's).
#   ./install.sh                     -> ~/.claude/skills
#   ./install.sh ~/.agents/skills    -> any other harness that reads SKILL.md folders
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
dest="${1:-$HOME/.claude/skills}"
mkdir -p "$dest"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "weave needs Python 3.11+"; exit 1; }
for s in weave weave-status weave-run; do
  target="$dest/$s"
  if [ -e "$target" ] && [ ! -L "$target" ]; then
    echo "skip $target: exists and is not a symlink"; continue
  fi
  ln -sfn "$here/skills/$s" "$target"
  echo "linked $target -> $here/skills/$s"
done
