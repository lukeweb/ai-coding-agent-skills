#!/usr/bin/env bash
# Background adapter for Claude Code CLI. Usage: claude.sh MODE BRIEF RESULT; WORKDIR is required.
# MODEL (optional): CLI model id; empty = the CLI's own default, no model flag is passed.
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

cd "$WORKDIR" || { echo "cannot enter WORKDIR: $WORKDIR" >&2; exit 2; }
# Deny rules for secret files and agent credentials (lib/secret_paths.py); --restricted alone
# would still let the peer read a .env inside the workspace.
command -v python3 >/dev/null 2>&1 || { echo "python3 is required" >&2; exit 3; }
settings=$(python3 -I "$(cd "$(dirname "$0")" && pwd -P)/../../lib/secret_paths.py" claude-settings) ||
  { echo "cannot build the Claude deny settings" >&2; exit 3; }
model_args=()
[ -z "${MODEL:-}" ] || model_args=(--model "$MODEL")
exec claude \
  -p \
  ${model_args[@]+"${model_args[@]}"} \
  --permission-mode "$permission_mode" \
  --settings "$settings" \
  --output-format text \
  "${tools[@]}" \
  < "$brief" > "$result"
