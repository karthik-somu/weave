#!/usr/bin/env bash
# Install weave on a Mac or Linux (WSL too). Windows: install.ps1.
#   from a clone:   ./install.sh [--only unravel] [SKILLS-FOLDER...]    links the skills to the clone, to work on weave itself
#   from a release: curl -fsSL https://github.com/karthik-somu/weave/releases/latest/download/install.sh | bash
#                   downloads only this system's files and keeps one copy, in ~/.weave/app. Options go after `bash -s --`:
#                   --only unravel, SKILLS-FOLDER..., --from FILE (a release that is already here)
# It says what is missing, such as Python, and installs nothing else. The rest is skills/weave/scripts/install.py.
set -euo pipefail

main() {
  local repo=karthik-somu/weave name file="" here="" tmp
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null || {
    echo "weave needs Python 3.11 or later, as python3. Install it, then run this again." >&2; exit 1; }

  here="$(cd "$(dirname "${BASH_SOURCE[0]:-/}")" && pwd)"
  if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "$here/skills/weave/scripts/install.py" ]; then
    exec python3 -B "$here/skills/weave/scripts/install.py" --clone "$@"
  fi

  if [ "${1:-}" = "--from" ]; then
    [ -f "${2:-}" ] || { echo "no file ${2:-} (--from takes a release's .zip)" >&2; exit 1; }
    file="$2"; shift 2
  fi
  case "$(uname -s)" in
    Darwin) name=weave-mac.zip ;;
    Linux) name=weave-linux.zip ;;
    *) echo "weave has no release for $(uname -s). On Windows, use install.ps1 in PowerShell." >&2; exit 1 ;;
  esac
  tmp="$(mktemp -d)"
  # shellcheck disable=SC2064  # `tmp` is this function's own, so it is filled in now
  trap "rm -rf '$tmp'" EXIT
  if [ -z "$file" ]; then
    file="$tmp/$name"
    # Your own GitHub sign-in while the repo is private; without one it works once the repo is public
    { command -v gh >/dev/null && gh release download --repo "$repo" --pattern "$name" --output "$file" </dev/null; } ||
      curl -fsSL -o "$file" "https://github.com/$repo/releases/latest/download/$name" || {
        echo "$name can't be downloaded. While weave's repo is private this needs GitHub's CLI, signed in: gh auth login" >&2; exit 1; }
  fi
  python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$file" "$tmp/new"
  python3 -B "$tmp/new/skills/weave/scripts/install.py" "$@"
}

main "$@"
