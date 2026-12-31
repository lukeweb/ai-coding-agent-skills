#!/usr/bin/env bash
# Usage: brief.sh RUN NAME ROLE < TASK_TEXT   (run from the project root)
# Writes RUN/briefs/NAME.md: the role file references/roles/ROLE.md, the files peer_skills lists for ROLE in
# .agent-workflow/factory.yml (YAML front matter removed), the run's shared context.md, and last the task text from
# stdin (the parts that repeat between calls come first, so their start is the same). NAME is TNN-TYPE-ROLE-AGENT; an existing
# brief is never overwritten. Prints the brief's size.
set -euo pipefail
[ "$#" -eq 3 ] || { echo "usage: brief.sh RUN NAME ROLE < task" >&2; exit 2; }
run=$1 name=$2 role=$3
here="$(cd "$(dirname "$0")" && pwd -P)"
case "$role" in architect|implementer|reviewer|tester) ;; *) echo "ROLE must be architect, implementer, reviewer or tester" >&2; exit 2 ;; esac
[[ "$name" =~ ^T[0-9]+-[a-z0-9]+(-[a-z0-9]+)*$ ]] || { echo "NAME must be TNN-TYPE-ROLE-AGENT" >&2; exit 2; }
[ -d "$run/briefs" ] && [ ! -L "$run/briefs" ] || { echo "no briefs folder in $run" >&2; exit 2; }
out="$run/briefs/$name.md"
[ ! -e "$out" ] && [ ! -L "$out" ] || { echo "$out exists; a brief is never overwritten" >&2; exit 2; }
strip() { sed '1{/^---$/!q};1,/^---$/d' "$1"; }  # drop a leading YAML front matter block
task=$(cat)
[ -n "$task" ] || { echo "the task text (stdin) is empty" >&2; exit 2; }
{
  cat "$here/../references/roles/$role.md"
  python3 -I "$here/factory_config.py" peer-skills "$role" | while IFS= read -r file; do
    printf '\n---\n\n# Installed skill: %s\n\n' "$file"; strip "$file"
  done
  if [ -f "$run/context.md" ]; then printf '\n---\n\n'; cat "$run/context.md"; fi
  printf '\n---\n\n# Your task\n\n%s\n' "$task"
} > "$out"
wc -c < "$out" | xargs printf '%s: %s bytes\n' "$out"
