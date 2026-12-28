#!/usr/bin/env bash
# Visible adapter (new Herdr pane) for a text-only external agent: sends the brief to an OpenAI-compatible chat API
# (for example OpenRouter) with lib/api_call.py. Usage: external-api.sh MODE BRIEF RESULT.
# Read mode only: the agent has no tools, so it cannot read or change files.
# Needs PROVIDER, BASE_URL, MODEL and FACTORY_SECRETS from run-agent.sh.
set -u

[ "$#" -eq 3 ] || { echo "usage: external-api.sh MODE BRIEF RESULT" >&2; exit 2; }
mode=$1
brief=$2
result=$3

case "$mode" in
  read) ;;
  write) echo "write mode is not available for a text-only API agent" >&2; exit 3 ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac
[ -s "$brief" ] || { echo "brief missing or empty: $brief" >&2; exit 2; }
for name in PROVIDER BASE_URL MODEL FACTORY_SECRETS; do
  [ -n "${!name:-}" ] || { echo "$name is required for an external agent" >&2; exit 2; }
done
command -v python3 >/dev/null 2>&1 || { echo "python3 is required" >&2; exit 3; }
lib_dir="$(cd "$(dirname "$0")" && pwd -P)/../../lib"
# shellcheck source=../../lib/herdr-pane.sh
. "$lib_dir/herdr-pane.sh"
herdr_require_env

peer_cmd=(python3 -I "$lib_dir/api_call.py" "$FACTORY_SECRETS" "$PROVIDER" "$BASE_URL" "$MODEL" "$brief" "$result")
peer_filter=()

name=$(basename "$brief" .md)
herdr_run_visible "$PROVIDER · $mode · $name" "$brief" /dev/null
