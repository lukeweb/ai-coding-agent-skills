#!/usr/bin/env bash
# Usage: check-staged.sh   (run from the repository root, after staging, before every commit)
# Blocks a commit that would add secret files or secret-looking lines. Reports file names and
# line numbers only, never the matched text. Exit 0: clean; 1: found something; 2: cannot check.
set -u
umask 077

lib="$(cd "$(dirname "$0")" && pwd -P)/lib"
# shellcheck source=lib/secrets.sh
. "$lib/secrets.sh" || { echo "cannot load secret patterns" >&2; exit 2; }
git rev-parse --git-dir >/dev/null 2>&1 || { echo "not a Git repository" >&2; exit 2; }

found=0
# Secret file names: the same globs the peers are denied (lib/secret_paths.py).
while IFS= read -r -d '' path; do
  if python3 -I "$lib/secret_paths.py" is-secret "$path"; then
    echo "staged secret file: $path"
    found=1
  fi
done < <(git diff --cached --name-only --diff-filter=ACMR -z)

# Secret-looking added lines in every staged text file.
tmp=$(mktemp "${TMPDIR:-/tmp}/factory-staged.XXXXXX") || exit 2
trap 'rm -f "$tmp"' EXIT
while IFS= read -r -d '' path; do
  git diff --cached --no-color --unified=0 -- "$path" | sed -n 's/^+\([^+]\)/\1/p; s/^+$//p' > "$tmp"
  [ -s "$tmp" ] || continue
  lines=$(secret_lines "$tmp")
  case $? in
    0) echo "secret-looking added lines in $path (added line numbers $lines)"; found=1 ;;
    1) ;;
    *) echo "cannot scan $path (binary?); check it yourself" ; found=1 ;;
  esac
done < <(git diff --cached --name-only --diff-filter=ACMR -z)

[ "$found" -eq 0 ] && echo "OK: no secrets found in staged changes"
exit "$found"
