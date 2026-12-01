#!/usr/bin/env bash
# Visible Codex adapter: runs the same `codex exec` call as multi-agent-dev's codex.sh, but in a new
# Herdr pane next to the lead so the user can watch it. Usage: codex.sh MODE BRIEF RESULT
# WORKDIR is required. Needs HERDR_ENV/HERDR_PANE_ID, which run-agent.sh passes to the adapter (not to the peer).
set -u

[ "$#" -eq 3 ] || { echo "usage: codex.sh MODE BRIEF RESULT" >&2; exit 2; }
mode=$1
brief=$2
result=$3

case "$mode" in
  read) sandbox=read-only ;;
  write) sandbox=workspace-write ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac

[ -n "${WORKDIR:-}" ] && [ -d "$WORKDIR" ] || {
  echo "WORKDIR missing or invalid" >&2
  exit 2
}
[ -s "$brief" ] || { echo "brief missing or empty: $brief" >&2; exit 2; }

if [ "$mode" = write ]; then
  top=$(git -C "$WORKDIR" rev-parse --show-toplevel 2>/dev/null) || {
    echo "write mode requires a Git worktree" >&2
    exit 2
  }
  [ "$(cd "$top" && pwd -P)" = "$(cd "$WORKDIR" && pwd -P)" ] || {
    echo "WORKDIR must be the worktree root" >&2
    exit 2
  }
fi

command -v codex >/dev/null 2>&1 || { echo "codex CLI not found in PATH" >&2; exit 3; }
# shellcheck source=../lib/herdr-pane.sh
. "$(cd "$(dirname "$0")" && pwd -P)/../lib/herdr-pane.sh"
herdr_require_env

peer_cmd=(codex exec
  --sandbox "$sandbox"
  --config 'sandbox_workspace_write.writable_roots=[]'
  --skip-git-repo-check
  -C "$WORKDIR"
  -o "$result"
  -)
peer_filter=()

name=$(basename "$brief" .md)
herdr_run_visible "codex · $mode · $name" "$brief"
