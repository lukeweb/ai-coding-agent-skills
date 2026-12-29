#!/usr/bin/env bash
# Visible Claude adapter: same read-only permissions as multi-agent-dev's claude.sh, but runs in a new Herdr
# pane next to the lead and streams progress there. Usage: claude.sh MODE BRIEF RESULT
# WORKDIR is required. Needs HERDR_ENV/HERDR_PANE_ID, which run-agent.sh passes to the adapter (not to the peer).
set -u

[ "$#" -eq 3 ] || { echo "usage: claude.sh MODE BRIEF RESULT" >&2; exit 2; }
mode=$1
brief=$2
result=$3

case "$mode" in
  read)
    permission_mode=plan
    tools=(--restricted --tools "Read,Grep,Glob" --disallowedTools "mcp__*")
    ;;
  write)
    echo "Claude write mode is disabled: acceptEdits does not confine writes to WORKDIR" >&2
    exit 3
    ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac

[ -n "${WORKDIR:-}" ] && [ -d "$WORKDIR" ] || {
  echo "WORKDIR missing or invalid" >&2
  exit 2
}
[ -s "$brief" ] || { echo "brief missing or empty: $brief" >&2; exit 2; }
command -v claude >/dev/null 2>&1 || { echo "claude CLI not found in PATH" >&2; exit 3; }

lib_dir="$(cd "$(dirname "$0")" && pwd -P)/../lib"
# shellcheck source=../lib/herdr-pane.sh
. "$lib_dir/herdr-pane.sh"
herdr_require_env

# stream-json lets the pane show tool calls live; the filter writes only the final answer to RESULT.
# A peer lives minutes, so it uses the 5-minute prompt cache: writing it costs 1.25x the input price,
# the 1-hour cache 2x. The runner clears the environment, so the variable is set here.
peer_cmd=(env FORCE_PROMPT_CACHING_5M=1 claude
  -p
  --permission-mode "$permission_mode"
  --output-format stream-json
  --verbose
  "${tools[@]}")
peer_filter=(python3 -I "$lib_dir/claude-stream.py" "$result")

name=$(basename "$brief" .md)
herdr_run_visible "claude · $mode · $name" "$brief"
