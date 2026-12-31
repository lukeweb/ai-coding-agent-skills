#!/usr/bin/env bash
# Background adapter for Codex CLI. Usage: codex.sh MODE BRIEF RESULT; WORKDIR is required.
# MODEL (optional): CLI model id; empty = the CLI's own default, no model flag is passed.
set -u
set -o pipefail

[ "$#" -eq 3 ] || { echo "usage: codex.sh MODE BRIEF RESULT" >&2; exit 2; }
mode=$1
brief=$2
result=$3

case "$mode" in
  read|write) ;;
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


# Filesystem boundary: a Codex permission profile from lib/secret_paths.py instead of --sandbox
# (--sandbox would replace the profile). read: the workspace is read-only; write: only the workspace
# and its temporary folder are writable (not /tmp or HOME). Both deny secret files, agent credentials and /proc.
command -v python3 >/dev/null 2>&1 || { echo "python3 is required" >&2; exit 3; }
# A write call's own temporary folder (RUN/tmp/TNN, from the runner) is its TMPDIR and cache folder: the sandbox
# lets it write there and in the worktree only (test runners, package managers).
tmp_env=()
tmp_arg=()
if [ "$mode" = write ] && [ -n "${PEER_TMP:-}" ]; then
  tmp_env=(FACTORY_TMP="$PEER_TMP" TMPDIR="$PEER_TMP" XDG_CACHE_HOME="$PEER_TMP/cache"
    YARN_CACHE_FOLDER="$PEER_TMP/yarn" npm_config_cache="$PEER_TMP/npm")
  tmp_arg=("$PEER_TMP")
fi
profile=()
while IFS= read -r line; do profile+=(-c "$line"); done < <(python3 -I "$(cd "$(dirname "$0")" && pwd -P)/../../lib/secret_paths.py" codex-config "$mode" "$WORKDIR" ${tmp_arg[@]+"${tmp_arg[@]}"})
[ "${#profile[@]}" -eq 4 ] || { echo "cannot build the Codex permission profile" >&2; exit 3; }
model_args=()
[ -z "${MODEL:-}" ] || model_args=(-m "$MODEL")
[ -z "${EFFORT:-}" ] || model_args+=(-c "model_reasoning_effort=\"$EFFORT\"")
# The user's installed skills are listed in Codex's prompt on every turn (about 1.5k tokens): peers get the skills they
# need from the brief (peer_skills), so the list is left out.
model_args+=(-c "skills.include_instructions=false")
# The workspace and its project are marked untrusted for this call: Codex skips their own .codex/ config, hooks and
# rules (AGENTS.md still loads). Hooks run only if the user trusted them; the factory's peer hooks, installed once in
# ~/.codex/hooks.json, act only when FACTORY_PEER=1 (README, Optional hooks).
untrusted=()
while IFS= read -r line; do untrusted+=(-c "$line"); done < <(python3 -I "$(cd "$(dirname "$0")" && pwd -P)/../../lib/secret_paths.py" codex-untrusted "$WORKDIR")
[ "${#untrusted[@]}" -ge 2 ] || { echo "cannot mark the Codex workspace untrusted" >&2; exit 3; }
model_args+=("${untrusted[@]}")
# --json: the events go through lib/codex-stream.py, which saves the call's token usage next to the result.
lib_dir="$(cd "$(dirname "$0")" && pwd -P)/../../lib"
env FACTORY_PEER=1 ${tmp_env[@]+"${tmp_env[@]}"} codex exec \
  --json \
  ${model_args[@]+"${model_args[@]}"} \
  "${profile[@]}" \
  --skip-git-repo-check \
  -C "$WORKDIR" \
  -o "$result" \
  - < "$brief" | python3 -I "$lib_dir/codex-stream.py" "$result" "${MODEL:-}"
