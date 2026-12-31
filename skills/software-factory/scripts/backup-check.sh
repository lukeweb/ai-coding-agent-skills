#!/usr/bin/env bash
# Usage: backup-check.sh BRANCH   (run from the project root)
# Is everything a backup branch changed (all its commits since it left HEAD's history) the same in HEAD? Exit 0: yes,
# the branch may be deleted; 1: no, keep it; 2: cannot tell, keep it. Only reads; uncommitted files do not count.
set -uo pipefail
[ "$#" -eq 1 ] || { echo "usage: backup-check.sh BRANCH" >&2; exit 2; }
branch=$(git rev-parse --verify --quiet --end-of-options "refs/heads/$1^{commit}") || { echo "no branch $1" >&2; exit 2; }
base=$(git merge-base "$branch" HEAD) || { echo "$1 and HEAD have no common commit" >&2; exit 2; }
files=()
while IFS= read -r -d '' path; do files+=("$path"); done < <(git diff --name-only --no-renames -z "$base" "$branch")
if [ "${#files[@]}" -eq 0 ]; then
  [ "$base" = "$branch" ] && { echo "$1: already in HEAD's history"; exit 0; }
  echo "$1: no changed files found; keep it" >&2
  exit 2
fi
git --literal-pathspecs diff --quiet --no-ext-diff "$branch" HEAD -- "${files[@]}"
case $? in
  0) echo "$1: all ${#files[@]} changed files are the same in HEAD" ;;
  1) echo "$1: HEAD differs in some of its ${#files[@]} changed files; keep it"; exit 1 ;;
  *) echo "$1: cannot compare; keep it" >&2; exit 2 ;;
esac
