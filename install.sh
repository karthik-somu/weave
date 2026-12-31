#!/usr/bin/env bash
# Install weave on a Mac or Linux (WSL too). Windows: install.ps1.
#   from a clone:   ./install.sh [--only unravel] [SKILLS-FOLDER...]    links the skills to the clone, to work on weave itself
#   from a release: curl -fsSL https://github.com/karthik-somu/weave/releases/latest/download/install.sh | bash
#                   downloads only this system's files and keeps one copy, in ~/.weave/app. Options go after `bash -s --`:
#                   --only unravel, SKILLS-FOLDER..., --from FILE (a release that is already here)
# Either way it adds the commands `weave` and `loom`, in ~/.local/bin.
# It says what is missing, such as Python, and installs nothing else. The rest is skills/weave/scripts/install.py.
set -euo pipefail

main() {
  local repo=karthik-somu/weave name file="" here="" tmp found said
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null || {
    found="$(python3 -c 'import sys; print(".".join(map(str, sys.version_info[:3])))' 2>/dev/null)" || found=""
    said="there is no python3 here"; [ -z "$found" ] || said="python3 here is $found"
    echo "weave needs Python 3.11 or later, and $said. Nothing was installed." >&2
    echo "Get it from https://www.python.org/downloads/ or your system's package manager (Ubuntu 24.04 or later: sudo apt install python3), then run this again." >&2
    exit 1; }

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
    # Your own GitHub sign-in when `gh` has one; without it the plain download works too, so what `gh` says of that isn't shown
    { command -v gh >/dev/null && gh release download --repo "$repo" --pattern "$name" --output "$file" </dev/null 2>/dev/null; } ||
      curl -fsSL -o "$file" "https://github.com/$repo/releases/latest/download/$name" || {
        echo "$name can't be downloaded; the reason is above. Look at your internet connection, then run this again. Nothing was installed." >&2; exit 1; }
  fi
  python3 -c 'import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])' "$file" "$tmp/new"
  # through `curl | bash` this script is what stdin gives, so a yes or no is read from the terminal itself, where there is one
  if [ ! -t 0 ] && [ -t 1 ] && (: </dev/tty) 2>/dev/null; then
    python3 -B "$tmp/new/skills/weave/scripts/install.py" "$@" </dev/tty
  else
    python3 -B "$tmp/new/skills/weave/scripts/install.py" "$@"
  fi
}

main "$@"
