#!/usr/bin/env bash
# Symlink the weave skills into every Harness's skills folder that is present.
#   ./install.sh                         -> ~/.claude/skills and ~/.agents/skills, plus ~/.hermes/skills and
#                                           ~/.gemini/config/skills when those exist
#   ./install.sh DIR [DIR...]            -> only these folders
#   ./install.sh --only unravel [DIR...] -> just /unravel, to understand a repo without running weave
# ~/.agents/skills is read by Codex, OpenCode, Gemini and (in a workspace) Antigravity.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
skills=(weave weave-run unravel)
if [ "${1:-}" = "--only" ]; then
  [ -n "${2:-}" ] || { echo "usage: ./install.sh --only <skill> [dir...]"; exit 1; }
  skills=("$2"); shift 2
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "weave needs Python 3.11+"; exit 1; }
dests=("$@")
if [ ${#dests[@]} -eq 0 ]; then
  dests=("$HOME/.claude/skills" "$HOME/.agents/skills")
  for d in "$HOME/.hermes/skills" "$HOME/.gemini/config/skills"; do
    [ -d "$d" ] && dests+=("$d")
  done
fi
for dest in "${dests[@]}"; do
  mkdir -p "$dest"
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
done
