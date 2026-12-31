#!/usr/bin/env bash
# Visible Antigravity adapter (agy): runs in a new Herdr pane next to the lead.
# Usage: antigravity.sh MODE BRIEF RESULT. WORKDIR is required.
# Needs HERDR_ENV/HERDR_PANE_ID, which run-agent.sh passes to the adapter (not to the peer).
# MODEL (optional): CLI model id; empty = the CLI's own default, no model flag is passed.
# Read mode only. agy has no per-run read-only flag and its --sandbox silently does nothing
# where the OS sandbox is unavailable, so the adapter fails closed:
#   - before the call, ~/.gemini/antigravity-cli/settings.json must deny command(*), write_file(*), mcp(*);
#   - after the call, the Git state of WORKDIR must be unchanged.
set -u

[ "$#" -eq 3 ] || { echo "usage: antigravity.sh MODE BRIEF RESULT" >&2; exit 2; }
mode=$1
brief=$2
result=$3

case "$mode" in
  read) ;;
  write)
    echo "Antigravity write mode is disabled: agy cannot confine file edits to WORKDIR" >&2
    exit 3
    ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac

[ -n "${WORKDIR:-}" ] && [ -d "$WORKDIR" ] || {
  echo "WORKDIR missing or invalid" >&2
  exit 2
}
[ -s "$brief" ] || { echo "brief missing or empty: $brief" >&2; exit 2; }
command -v agy >/dev/null 2>&1 || { echo "agy (Antigravity CLI) not found in PATH" >&2; exit 3; }

lib_dir="$(cd "$(dirname "$0")" && pwd -P)/../../lib"
# shellcheck source=../../lib/herdr-pane.sh
. "$lib_dir/herdr-pane.sh"
herdr_require_env
python3 -I "$lib_dir/antigravity.py" check-settings "$HOME/.gemini/antigravity-cli/settings.json" || exit 3

# Fingerprint of tracked changes, untracked files and their contents. Ignored files are not covered.
workspace_state() {
  {
    git -C "$WORKDIR" rev-parse HEAD
    git -C "$WORKDIR" status --porcelain=v1 --untracked-files=all
    git -C "$WORKDIR" diff HEAD --binary
    git -C "$WORKDIR" ls-files -o --exclude-standard -z |
      (cd "$WORKDIR" && xargs -0 git hash-object --)
  } 2>&1 | git hash-object --stdin
}
before=$(workspace_state) || { echo "cannot read the Git state of WORKDIR" >&2; exit 2; }

# The prompt is passed as an argument (stdin prompts are not documented for text input).
# The pane shows agy's progress on stderr, then the response; the filter writes RESULT.
model_args=()
[ -z "${MODEL:-}" ] || model_args=(--model "$MODEL")
peer_cmd=(agy -p "$(cat "$brief")" ${model_args[@]+"${model_args[@]}"} --mode plan --output-format json)
peer_filter=(python3 -I "$lib_dir/antigravity.py" result "$result")

name=$(basename "$brief" .md)
herdr_run_visible "antigravity · $mode · $name" "$brief" /dev/null
status=$?

after=$(workspace_state)
if [ "$before" != "$after" ]; then
  rm -f "$result"
  echo "agy changed the workspace in read mode; result discarded. Inspect WORKDIR with git status." >&2
  exit 4
fi
exit "$status"
