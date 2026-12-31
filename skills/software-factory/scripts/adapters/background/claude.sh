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
    # Edits are allowed only under WORKDIR (an isolated worktree, checked by run-agent.sh); everything else that
    # would ask is denied (dontAsk). Shell commands run only in Claude's sandbox, with no network and no
    # unsandboxed retry; the CLI refuses to start when the sandbox cannot run (Linux: bubblewrap and socat).
    # --restricted ignores user and project settings, so none of them can widen this.
    permission_mode=dontAsk
    tools=(--restricted --strict-mcp-config --tools "Read,Grep,Glob,Edit,Write,Bash"
      --disallowedTools "mcp__*,WebFetch,WebSearch")
    ;;
  *) echo "unknown mode: $mode" >&2; exit 2 ;;
esac

[ -n "${WORKDIR:-}" ] && [ -d "$WORKDIR" ] || {
  echo "WORKDIR missing or invalid" >&2
  exit 2
}
[ -s "$brief" ] || { echo "brief missing or empty: $brief" >&2; exit 2; }

lib_dir="$(cd "$(dirname "$0")" && pwd -P)/../../lib"  # before the cd: $0 may be relative
cd "$WORKDIR" || { echo "cannot enter WORKDIR: $WORKDIR" >&2; exit 2; }
# Deny rules for secret files and agent credentials (lib/secret_paths.py); --restricted alone
# would still let the peer read a .env inside the workspace. Write mode adds the sandbox settings.
command -v python3 >/dev/null 2>&1 || { echo "python3 is required" >&2; exit 3; }
settings_args=(claude-settings)
# A write call's own temporary folder (RUN/tmp/TNN, from the runner) is its cache folder: the sandbox lets it write
# there and in the worktree only (package managers). TMPDIR stays Claude's own: its sandbox creates its sockets
# there, and this path is too long for a socket.
tmp_env=()
tmp_arg=()
if [ "$mode" = write ] && [ -n "${PEER_TMP:-}" ]; then
  tmp_env=(FACTORY_TMP="$PEER_TMP" XDG_CACHE_HOME="$PEER_TMP/cache" YARN_CACHE_FOLDER="$PEER_TMP/yarn"
    npm_config_cache="$PEER_TMP/npm")
  tmp_arg=("$PEER_TMP")
fi
[ "$mode" = read ] || settings_args=(claude-settings write "$WORKDIR" ${tmp_arg[@]+"${tmp_arg[@]}"})
settings=$(python3 -I "$lib_dir/secret_paths.py" "${settings_args[@]}") ||
  { echo "cannot build the Claude deny settings" >&2; exit 3; }
model_args=()
[ -z "${MODEL:-}" ] || model_args=(--model "$MODEL")
[ -z "${EFFORT:-}" ] || model_args+=(--effort "$EFFORT")
# A peer lives minutes, so it uses the 5-minute prompt cache: writing it costs 1.25x the input price,
# the 1-hour cache 2x. The runner clears the environment, so the variable is set here.
# json output ends in one result object; the filter writes its answer to RESULT and its token usage and cost to
# RESULT's .usage.json (lib/claude-stream.py).
set -o pipefail
env FORCE_PROMPT_CACHING_5M=1 FACTORY_PEER=1 ${tmp_env[@]+"${tmp_env[@]}"} claude \
  -p \
  ${model_args[@]+"${model_args[@]}"} \
  --permission-mode "$permission_mode" \
  --settings "$settings" \
  --output-format json \
  "${tools[@]}" \
  < "$brief" | python3 -I "$lib_dir/claude-stream.py" "$result"
