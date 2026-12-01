# shellcheck shell=bash
# Shared helpers for the visible Herdr adapters (every scripts/adapters/*.sh in this skill).
# Sourced, never executed and never an adapter itself.
#
# The adapter sets two arrays and calls herdr_run_visible LABEL BRIEF [STDIN]:
#   peer_cmd    - the peer CLI command; it reads STDIN (default: the brief) on stdin
#   peer_filter - optional command that peer stdout is piped into (may be empty)
# The command runs in a new Herdr pane split from the lead's pane, so the user
# can watch it live. The adapter blocks until it finishes and returns its exit status.
# The pane is left open afterwards; the lead closes it after reading the result.

herdr_fail() {
  echo "$1" >&2
  exit "${2:-1}"
}

herdr_require_env() {
  [ "${HERDR_ENV:-}" = 1 ] && [ -n "${HERDR_PANE_ID:-}" ] ||
    herdr_fail "not running inside a Herdr pane (HERDR_ENV/HERDR_PANE_ID missing); use the multi-agent-workflow skill (directory multi-agent-dev) instead" 3
  command -v herdr >/dev/null 2>&1 || herdr_fail "herdr CLI not found in PATH" 3
  command -v python3 >/dev/null 2>&1 || herdr_fail "python3 is required to parse herdr JSON" 3
  herdr pane get "$HERDR_PANE_ID" >/dev/null 2>&1 ||
    herdr_fail "cannot reach the lead's Herdr pane $HERDR_PANE_ID" 3
}

# Split right when the lead pane is wide, down when it is tall (cells are ~2:1).
herdr_split_direction() {
  herdr pane layout --pane "$HERDR_PANE_ID" 2>/dev/null | python3 -I -c '
import json, sys
lay = json.load(sys.stdin)["result"]["layout"]
rect = next(p["rect"] for p in lay["panes"] if p["pane_id"] == sys.argv[1])
print("right" if rect["width"] > 2 * rect["height"] else "down")
' "$HERDR_PANE_ID" 2>/dev/null || echo down
}

herdr_abort() {
  local pid pgid
  if [ -n "${herdr_dir:-}" ] && [ -s "$herdr_dir/pid" ]; then
    pid=$(cat "$herdr_dir/pid")
    pgid=$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ')
    if [ -n "$pgid" ] && [ "$pgid" = "$pid" ]; then
      kill -TERM -- "-$pgid" 2>/dev/null
    else
      pkill -TERM -P "$pid" 2>/dev/null
      kill -TERM "$pid" 2>/dev/null
    fi
    echo "herdr: stopped the agent in pane ${herdr_pane:-?}" >&2
  fi
  [ -z "${herdr_dir:-}" ] || rm -rf "$herdr_dir"
}

herdr_run_visible() {
  local label=$1 brief=$2 stdin_file=${3:-$2} direction split_json launcher started=0 waited=0 missing=0 st
  local env_prefix=(env -i "PATH=$PATH" "HOME=$HOME" "TMPDIR=${TMPDIR:-/tmp}" "LANG=${LANG:-C}"
    "LC_ALL=${LC_ALL:-}" "TERM=${TERM:-xterm-256color}" "WORKDIR=$WORKDIR")

  herdr_dir=$(mktemp -d "${TMPDIR:-/tmp}/multi-agent-herdr.XXXXXX") ||
    herdr_fail "cannot create temporary directory"
  trap 'herdr_abort; exit 143' TERM
  trap 'herdr_abort; exit 130' INT
  trap 'herdr_abort; exit 129' HUP

  direction=$(herdr_split_direction)
  split_json=$(herdr pane split --pane "$HERDR_PANE_ID" --direction "$direction" \
    --cwd "$WORKDIR" --no-focus) || { herdr_abort; herdr_fail "herdr pane split failed"; }
  herdr_pane=$(printf '%s' "$split_json" |
    python3 -I -c 'import json,sys; print(json.load(sys.stdin)["result"]["pane"]["pane_id"])') ||
    { herdr_abort; herdr_fail "cannot read the new pane id from herdr"; }
  herdr pane rename "$herdr_pane" "$label" >/dev/null 2>&1 || true
  echo "herdr pane: $herdr_pane ($label)"

  launcher="$herdr_dir/launch.sh"
  {
    echo '#!/usr/bin/env bash'
    echo 'set -u; set -o pipefail'
    # The pane shell's umask is not the runner's; keep result and peer files private.
    echo 'umask 077'
    printf 'echo $$ > %q\n' "$herdr_dir/pid"
    printf 'clear; printf %q %q %q %q\n' '== %s ==\nworkdir: %s\nbrief:   %s\n\n' \
      "$label" "$WORKDIR" "$brief"
    printf 'cd %q || exit 2\n' "$WORKDIR"
    printf '%s' "$(printf '%q ' "${env_prefix[@]}" "${peer_cmd[@]}")"
    printf '< %q' "$stdin_file"
    if [ "${#peer_filter[@]}" -gt 0 ]; then
      printf ' | %s' "$(printf '%q ' "${env_prefix[@]}" "${peer_filter[@]}")"
    fi
    echo
    echo 'st=$?'
    printf 'printf "%%s\\n" "$st" > %q && mv -f %q %q\n' \
      "$herdr_dir/status.tmp" "$herdr_dir/status.tmp" "$herdr_dir/status"
    echo 'printf "\n== finished with exit status %s. The lead closes this pane after reading the result. ==\n" "$st"'
  } > "$launcher" || { herdr_abort; herdr_fail "cannot write the pane launcher"; }

  # The pane shell may be fish, zsh or bash: run one quoted bash command only.
  herdr pane run "$herdr_pane" "bash '$launcher'" >/dev/null ||
    { herdr_abort; herdr_fail "herdr pane run failed for $herdr_pane"; }

  while [ ! -s "$herdr_dir/status" ]; do
    sleep 1
    waited=$((waited + 1))
    if [ "$started" -eq 0 ] && [ -s "$herdr_dir/pid" ]; then
      started=1
    fi
    if [ "$started" -eq 0 ] && [ "$waited" -ge 30 ]; then
      herdr_abort
      herdr_fail "agent did not start in pane $herdr_pane within 30s (shell not ready?)"
    fi
    # One failed check can be transient; give up only after two in a row.
    if [ $((waited % 5)) -eq 0 ]; then
      if herdr pane get "$herdr_pane" >/dev/null 2>&1; then
        missing=0
      else
        missing=$((missing + 1))
        if [ "$missing" -ge 2 ]; then
          herdr_abort
          herdr_fail "pane $herdr_pane was closed before the agent finished"
        fi
      fi
    fi
  done

  st=$(cat "$herdr_dir/status")
  rm -rf "$herdr_dir"
  herdr_dir=""
  trap - TERM INT HUP
  case "$st" in ''|*[!0-9]*) return 1 ;; esac
  return "$st"
}
