#!/usr/bin/env bash
# Usage: TRANSPORT=background|herdr [MODEL=cli-model-id] run-agent.sh AGENT MODE BRIEF RESULT [TIMEOUT_SECONDS]
# WORKDIR is required for write mode; read mode defaults to the current directory.
# TRANSPORT selects the adapter set: scripts/adapters/background/ (peer runs in the background) or
# scripts/adapters/herdr/ (peer runs in a new Herdr pane next to the lead). MODEL is optional; empty
# means the agent CLI uses its own default model. EFFORT=low|medium|high|xhigh|max is optional (codex and claude: the
# reasoning effort). Resolve them from factory.yml with factory_config.py.
# External agents (an API provider such as OpenRouter) also need ENGINE=codex|api, PROVIDER, BASE_URL and a
# MODEL; WIRE_API=responses|chat is optional (engine codex). Their key is read only from
# <project>/.agent-workflow/factory.secrets.yml, never from the environment.
set -u
set -o pipefail
umask 077

fail() {
  echo "FAIL: $1" >&2
  exit "${2:-1}"
}

canonicalize_dir_path() {
  local path=$1 suffix="" component physical
  while [ ! -d "$path" ]; do
    [ "$path" != / ] || return 1
    component=${path##*/}
    suffix="/$component$suffix"
    path=${path%/*}
    [ -n "$path" ] || path=/
  done
  physical=$(cd "$path" && pwd -P) || return 1
  printf '%s%s' "$physical" "$suffix"
}

cleanup() {
  [ -z "${peer_tmp:-}" ] || rm -rf -- "$peer_tmp"
  [ -z "${err_file:-}" ] || rm -f "$err_file"
  [ -z "${out_file:-}" ] || rm -f "$out_file"
  if [ "${lock_acquired:-0}" -eq 1 ]; then
    rmdir "$lock_dir" 2>/dev/null || true
  fi
}
trap cleanup EXIT
# GNU timeout runs in its own process group, so signals sent to this runner (or its
# group) do not reach it. Forward TERM to the running peer and wait for it to stop
# before cleanup releases the workspace lock.
peer_pid=""
on_signal() {
  if [ -n "$peer_pid" ]; then
    kill -TERM "$peer_pid" 2>/dev/null
    wait "$peer_pid" 2>/dev/null
    # Show what the peer and adapter reported before stopping (secrets redacted).
    show_adapter_stdout
    if [ -n "${err_file:-}" ] && [ -s "$err_file" ]; then
      tail -n 60 "$err_file" | secret_redact >&2
    fi
    if [ -n "${result_abs:-}" ] && [ -f "$result_abs" ]; then
      rm -f "$result_abs"
      echo "FAIL: interrupted; partial result discarded" >&2
    fi
  fi
  exit "$1"
}
# Adapter stdout (for example the final message `codex exec` prints) may contain the same
# secrets as the result, so it is captured and shown only after the call, redacted.
show_adapter_stdout() {
  if [ -n "${out_file:-}" ] && [ -s "$out_file" ]; then
    tail -n 200 "$out_file" | secret_redact
  fi
}
trap 'on_signal 129' HUP
trap 'on_signal 130' INT
trap 'on_signal 143' TERM

[ "$#" -ge 4 ] && [ "$#" -le 5 ] ||
  fail "usage: run-agent.sh AGENT MODE BRIEF RESULT [TIMEOUT]" 2

agent=$1
mode=$2
brief=$3
result=$4
limit=${5:-600}

case "$agent" in
  ""|*[!a-z0-9-]*) fail "invalid agent name" 2 ;;
esac
case "$mode" in
  read|write) ;;
  *) fail "MODE must be read or write" 2 ;;
esac
case "$limit" in
  ""|*[!0-9]*) fail "TIMEOUT must be a positive integer from 1 to 86400" 2 ;;
esac
[ "${#limit}" -le 5 ] || fail "TIMEOUT must be from 1 to 86400 seconds" 2
limit_num=$((10#$limit))
[ "$limit_num" -gt 0 ] && [ "$limit_num" -le 86400 ] ||
  fail "TIMEOUT must be a positive integer from 1 to 86400" 2

[ "$brief" != "$result" ] || fail "BRIEF and RESULT must be different files" 2

case "${TRANSPORT:-}" in
  background|herdr) ;;
  *) fail "TRANSPORT must be background or herdr" 2 ;;
esac
case "${MODEL:-}" in
  *[!A-Za-z0-9._:/-]*) fail "MODEL may contain only letters, digits and . _ : / -" 2 ;;
esac
case "${EFFORT:-}" in
  ''|low|medium|high|xhigh|max) ;;
  *) fail "EFFORT must be low, medium, high, xhigh or max" 2 ;;
esac
case "$agent:${EFFORT:-}" in
  codex:*|claude:*|*:) ;;
  *) fail "EFFORT applies only to codex and claude" 2 ;;
esac
engine=${ENGINE:-cli}
case "$engine" in
  cli) PROVIDER="" BASE_URL="" WIRE_API="" ;;
  codex|api)
    [[ "${PROVIDER:-}" =~ ^[a-z0-9-]+$ ]] || fail "PROVIDER must use lowercase letters, digits and hyphens" 2
    [[ "${BASE_URL:-}" =~ ^https://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~/-]*)?$ ]] ||
      [[ "${BASE_URL:-}" =~ ^http://(127\.0\.0\.1|localhost)(:[0-9]+)?(/[A-Za-z0-9._~/-]*)?$ ]] ||
      fail "BASE_URL must be an https:// URL (http:// only for localhost)" 2
    [ -n "${MODEL:-}" ] || fail "an external agent needs a MODEL" 2
    case "${WIRE_API:-responses}" in responses|chat) ;; *) fail "WIRE_API must be responses or chat" 2 ;; esac
    ;;
  *) fail "ENGINE must be cli, codex or api" 2 ;;
esac
if [ "$TRANSPORT" = herdr ]; then
  [ "${HERDR_ENV:-}" = 1 ] && [ -n "${HERDR_PANE_ID:-}" ] ||
    fail "transport herdr needs the lead to run inside a Herdr pane; set transport: background otherwise" 2
fi

script_dir=$(cd "$(dirname "$0")" && pwd -P) || fail "cannot resolve script directory"
if [ "$engine" = cli ]; then
  adapter="$script_dir/adapters/$TRANSPORT/$agent.sh"
else
  adapter="$script_dir/adapters/$TRANSPORT/external-$engine.sh"
fi
[ -x "$adapter" ] || fail "no executable adapter for '$agent'; agent unavailable" 2

cwd=$(pwd -P) || fail "cannot resolve current directory"
case "$brief" in /*) brief_input=$brief ;; *) brief_input="$cwd/$brief" ;; esac
case "$result" in /*) result_input=$result ;; *) result_input="$cwd/$result" ;; esac
brief_dir=$(cd "$(dirname "$brief_input")" 2>/dev/null && pwd -P) ||
  fail "brief directory does not exist" 2
brief_abs="$brief_dir/$(basename "$brief_input")"

[ -f "$brief_abs" ] && [ ! -L "$brief_abs" ] && [ -s "$brief_abs" ] ||
  fail "brief must be a non-empty regular file, not a symlink" 2

# Derive and validate the run root from the canonical brief path before creating results/.
case "$brief_dir" in
  */.agent-workflow/runs/*/briefs) ;;
  *) fail "BRIEF must be inside .agent-workflow/runs/RUN_ID/briefs" 2 ;;
esac
run_dir=${brief_dir%/briefs}
run_id=${run_dir##*/}
run_parent=${run_dir%/*}
[ "${run_parent##*/}" = runs ] || fail "invalid run directory" 2
workflow_parent=${run_parent%/*}
[ "${workflow_parent##*/}" = .agent-workflow ] || fail "invalid run directory" 2
project_root=${workflow_parent%/*}
[ -n "$project_root" ] || fail "invalid run directory" 2
worktrees_dir="$workflow_parent/worktrees"
secrets_file=""
if [ "$engine" != cli ]; then
  secrets_file="$workflow_parent/factory.secrets.yml"
  python3 -I "$script_dir/lib/provider_key.py" check "$secrets_file" "$PROVIDER" ||
    fail "the key for provider $PROVIDER is not available (see references/configuration.md, External agents)" 2
fi
[[ "$run_id" =~ ^[0-9]{8}-[0-9]{6}-[a-z0-9]+(-[a-z0-9]+)*$ ]] ||
  fail "RUN_ID must use YYYYMMDD-HHMMSS-slug" 2
expected_result_dir="$run_dir/results"
result_parent=$(canonicalize_dir_path "${result_input%/*}") ||
  fail "cannot resolve RESULT directory"
[ "$result_parent" = "$expected_result_dir" ] ||
  fail "RESULT must be a direct file inside this run's results directory" 2
mkdir -p "$expected_result_dir" || fail "cannot create result directory"
result_dir=$(cd "$expected_result_dir" 2>/dev/null && pwd -P) || fail "cannot resolve result directory"
[ "$result_dir" = "$expected_result_dir" ] || fail "RESULT directory must not be a symlink"
result_abs="$result_dir/$(basename "$result_input")"
[ "$brief_abs" != "$result_abs" ] || fail "BRIEF and RESULT must be different files" 2
brief_name=${brief_abs##*/}
result_name=${result_abs##*/}
[ "$brief_name" = "$result_name" ] || fail "brief and result filenames must match" 2
[[ "$result_name" =~ ^T[0-9]{2,}-[a-z0-9-]+-[a-z0-9-]+-${agent}\.md$ ]] ||
  fail "filename must follow TASK-TYPE-ROLE-$agent.md" 2
task_id=${result_name%%-*}
for existing in "$brief_dir"/"$task_id"-*.md "$result_dir"/"$task_id"-*.md; do
  [ -e "$existing" ] || continue
  [ "$existing" = "$brief_abs" ] || [ "$existing" = "$result_abs" ] ||
    fail "TASK_ID is already used in this run: $task_id" 2
done

# Canonicalize the workspace and require an actual linked Git worktree for writes.
if [ "$mode" = write ]; then
  [ -n "${WORKDIR:-}" ] && [ -d "$WORKDIR" ] || fail "write mode requires an existing WORKDIR" 2
  top=$(git -C "$WORKDIR" rev-parse --show-toplevel 2>/dev/null) ||
    fail "WORKDIR is not inside a git repository" 2
  main=$(git -C "$top" worktree list --porcelain 2>/dev/null |
    awk '/^worktree / { print substr($0, 10); exit }')
  [ -n "$main" ] || fail "cannot determine primary working tree" 2
  top=$(cd "$top" && pwd -P) || fail "cannot resolve WORKDIR path"
  main=$(cd "$main" && pwd -P) || fail "cannot resolve primary working tree path"
  [ "$top" != "$main" ] || fail "WORKDIR is the primary working tree" 2
  git -C "$top" worktree list --porcelain | grep -Fqx "worktree $top" ||
    fail "WORKDIR is not a registered Git worktree" 2
  # Agents never work outside the project: write worktrees live in <project>/.agent-workflow/worktrees/NAME,
  # and must belong to the same project as this run (paths are canonical, so symlinks cannot escape).
  [ "$main" = "$project_root" ] || fail "WORKDIR belongs to a different project than this run" 2
  [ "${top%/*}" = "$worktrees_dir" ] ||
    fail "WORKDIR must be a worktree directly inside $worktrees_dir" 2
  WORKDIR=$top
else
  WORKDIR=${WORKDIR:-$PWD}
  [ -d "$WORKDIR" ] || fail "WORKDIR does not exist" 2
  WORKDIR=$(cd "$WORKDIR" && pwd -P) || fail "cannot resolve WORKDIR path"
  case "$WORKDIR" in
    "$project_root"|"$project_root"/*) ;;
    *) fail "WORKDIR must be inside this run's project ($project_root)" 2 ;;
  esac
fi
export WORKDIR

# Briefs must never carry secrets: a brief is shown to the peer (and, in Herdr, on screen).
# Report line numbers only, never the matched text.
# shellcheck source=lib/secrets.sh
. "$script_dir/lib/secrets.sh" || fail "cannot load secret patterns" 2
secret_lines_found=$(secret_lines "$brief_abs")
case $? in
  1) ;;
  0) fail "brief contains what looks like a secret (lines $secret_lines_found); remove it and use a placeholder such as <api-key>" 2 ;;
  *) fail "brief could not be scanned for secrets" 2 ;;
esac

# Plan mode is opt-in (the user asks for it). A write brief that names an approved plan
# runs only if that plan's result is COMPLETE and the lead recorded the approval.
if [ "$mode" = write ]; then
  plan_lines=$(grep -c '^Approved plan:' "$brief_abs")
  if [ "$plan_lines" -gt 0 ]; then
    [ "$plan_lines" -eq 1 ] || fail "brief must contain at most one 'Approved plan:' line" 2
    plan_id=$(sed -nE 's/^Approved plan: (T[0-9]{2,})$/\1/p' "$brief_abs")
    [ -n "$plan_id" ] || fail "use exactly 'Approved plan: TNN' (one task ID)" 2
    [ "$plan_id" != "$task_id" ] || fail "a task cannot approve itself" 2
    plan_result=""
    for f in "$run_dir/results/$plan_id"-plan-*-*.md; do
      [ -f "$f" ] && [ ! -L "$f" ] && plan_result=$f
    done
    [ -n "$plan_result" ] || fail "approved plan $plan_id has no plan result ($plan_id-plan-ROLE-AGENT.md) in this run" 2
    [ "$(sed -n '1p' "$plan_result")" = '# Result: COMPLETE' ] ||
      fail "plan $plan_id result is not '# Result: COMPLETE'" 2
    { [ -f "$run_dir/decisions.md" ] && grep -qx "APPROVED $plan_id" "$run_dir/decisions.md"; } ||
      fail "decisions.md has no 'APPROVED $plan_id' line; the lead must approve the plan first" 2
  fi
fi

[ -n "${HOME:-}" ] && [ -d "$HOME" ] || fail "HOME must be set to an existing CLI configuration directory"

# One exclusive lock per canonical workspace, shared across runs and roles.
lock_root="${TMPDIR:-/tmp}/multi-agent-workflow-locks-${UID:-$(id -u)}"
(umask 077; mkdir -p "$lock_root") || fail "cannot create workspace lock directory"
[ ! -L "$lock_root" ] && [ -d "$lock_root" ] && [ -O "$lock_root" ] ||
  fail "workspace lock directory is not a private directory owned by this user"
chmod 700 "$lock_root" || fail "cannot secure workspace lock directory"
workspace_key=$(printf '%s' "$WORKDIR" | cksum | awk '{print $1}')
lock_dir="$lock_root/$workspace_key.lock"
mkdir "$lock_dir" 2>/dev/null ||
  fail "workspace is locked by another agent or has a stale lock: $WORKDIR"
lock_acquired=1

if command -v timeout >/dev/null 2>&1; then
  tmo=$(command -v timeout)
elif command -v gtimeout >/dev/null 2>&1; then
  tmo=$(command -v gtimeout)
else
  fail "timeout command not found (macOS: install coreutils for gtimeout)" 2
fi
err_file=$(mktemp "${TMPDIR:-/tmp}/multi-agent-workflow.XXXXXX") || fail "cannot create temporary error log"
out_file=$(mktemp "${TMPDIR:-/tmp}/multi-agent-workflow.XXXXXX") || fail "cannot create temporary output log"

# A write call gets its own temporary folder, RUN/tmp/TNN (gitignored with .agent-workflow, outside the worktree), as
# TMPDIR and cache folder: the write sandboxes allow writing there and in the worktree only. Removed after the call.
peer_tmp=""
if [ "$mode" = write ]; then
  [ ! -L "$run_dir/tmp" ] || fail "RUN/tmp must not be a symlink" 2
  mkdir -p "$run_dir/tmp" || fail "cannot create RUN/tmp"
  if [ -e "$run_dir/tmp/$task_id" ] || [ -L "$run_dir/tmp/$task_id" ]; then
    rm -rf -- "${run_dir:?}/tmp/${task_id:?}" || fail "cannot remove the old temporary folder of $task_id"
  fi
  mkdir "$run_dir/tmp/$task_id" || fail "cannot create the temporary folder of $task_id"
  peer_tmp="$run_dir/tmp/$task_id"
fi

if [ -e "$result_abs" ] || [ -L "$result_abs" ]; then
  [ -f "$result_abs" ] && [ ! -L "$result_abs" ] || fail "existing RESULT is not a regular file" 2
  rm -f "$result_abs" || fail "cannot remove previous result file"
fi
# Token usage and cost of the call, written by adapters whose CLI reports them (claude): numbers only.
usage_abs="${result_abs%.md}.usage.json"
if [ -e "$usage_abs" ] || [ -L "$usage_abs" ]; then
  [ -f "$usage_abs" ] && [ ! -L "$usage_abs" ] || fail "existing usage file is not a regular file" 2
  rm -f "$usage_abs" || fail "cannot remove previous usage file"
fi

# Herdr adapters open a sibling Herdr pane, so they need the lead's pane and socket. These IDs
# are not secrets; the adapters do not forward them to the peer process. Background adapters get none.
herdr_env=()
if [ "$TRANSPORT" = herdr ]; then
  for name in HERDR_ENV HERDR_PANE_ID HERDR_SOCKET_PATH; do
    [ -z "${!name:-}" ] || herdr_env+=("$name=${!name}")
  done
fi

# Do not pass ambient credentials or other inherited environment variables to peers.
# HOME remains for CLI installation/auth configuration; sensitive files in HOME still
# require an external OS/container boundary and must not be exposed to peer processes.
env -i \
  ${herdr_env[@]+"${herdr_env[@]}"} \
  PATH="${PATH:-/usr/bin:/bin}" \
  HOME="$HOME" \
  TMPDIR="${TMPDIR:-/tmp}" \
  LANG="${LANG:-C}" \
  LC_ALL="${LC_ALL:-}" \
  TERM="${TERM:-dumb}" \
  WORKDIR="$WORKDIR" \
  MODEL="${MODEL:-}" \
  EFFORT="${EFFORT:-}" \
  PROVIDER="${PROVIDER:-}" \
  BASE_URL="${BASE_URL:-}" \
  WIRE_API="${WIRE_API:-}" \
  FACTORY_SECRETS="$secrets_file" \
  PEER_TMP="$peer_tmp" \
  "$tmo" --kill-after=10s "$limit_num" "$adapter" "$mode" "$brief_abs" "$result_abs" \
  >"$out_file" 2>"$err_file" &
call_start=$SECONDS
peer_pid=$!
wait "$peer_pid"
status=$?
peer_pid=""
show_adapter_stdout

# Scan the result before anything else, also after a failed call: a result with a secret
# (or one that cannot be scanned) is deleted so the lead never opens it.
result_secret=""
if [ -e "$result_abs" ] || [ -L "$result_abs" ]; then
  secret_lines_found=$(secret_lines "$result_abs")
  case $? in
    1) ;;
    0) result_secret="result contained what looks like a secret (lines $secret_lines_found); result discarded" ;;
    *) result_secret="result could not be scanned for secrets; result discarded" ;;
  esac
  [ -z "$result_secret" ] || rm -f "$result_abs"
fi

if [ "$status" -ne 0 ]; then
  # Peer and adapter errors are shown to the lead with secret-looking lines redacted.
  tail -n 60 "$err_file" | secret_redact >&2
  [ -z "$result_secret" ] || echo "$agent $result_secret" >&2
  { [ "$status" -eq 124 ] || [ "$status" -eq 137 ]; } &&
    fail "$agent timed out after ${limit_num}s (including termination grace period)"
  fail "$agent exited with status $status after $((SECONDS - call_start))s"
fi
[ -z "$result_secret" ] || fail "$agent $result_secret"

# The usage the adapter saved (claude and codex), also after an invalid result.
show_usage() {
  if [ -f "$usage_abs" ] && [ ! -L "$usage_abs" ]; then
    python3 -I -c '
import json, sys
u = json.load(open(sys.argv[1]))
cost = u.get("cost_usd")
if "total_input_tokens" in u:  # codex: tokens only
    print("usage: input %d (cached %d), output %d (reasoning %d), turns %s" % (
        u["total_input_tokens"], u["cache_read_input_tokens"], u["output_tokens"], u["reasoning_output_tokens"],
        u.get("turns")))
else:
    print("usage: input %d, output %d, cache write %d (5m %d, 1h %d), cache read %d, cost %s" % (
        u["input_tokens"], u["output_tokens"], u["cache_creation_input_tokens"], u["ephemeral_5m_input_tokens"],
        u["ephemeral_1h_input_tokens"], u["cache_read_input_tokens"], "n/a" if cost is None else "$%.4f" % cost))
if u.get("denied"):
    print("denied: %d command(s) denied (nobody can approve during a call; see the result)" % u["denied"])
' "$usage_abs" 2>/dev/null || echo "usage: unreadable usage file $usage_abs"
  fi
}
[ -s "$result_abs" ] || { show_usage >&2; fail "$agent produced no result file"; }
case "$(sed -n '1p' "$result_abs")" in
  '# Result: COMPLETE'|'# Result: PARTIAL'|'# Result: BLOCKED'|'# Result: FAILED') ;;
  *)
    # The result is the peer's last message, already checked for secrets: its start usually says why it stopped.
    echo "--- start of the result (not accepted) ---" >&2
    head -n 15 "$result_abs" | secret_redact >&2
    printf "\n--- end ---\n" >&2
    show_usage >&2
    fail "$agent result has an invalid or missing status line" ;;
esac
grep -qx '## Summary' "$result_abs" || fail "$agent result is missing the Summary section"
echo "OK: $result_abs ($((SECONDS - call_start))s)"
show_usage
