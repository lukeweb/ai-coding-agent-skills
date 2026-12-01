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

# shellcheck source=secrets.sh
. "$(dirname "${BASH_SOURCE[0]}")/secrets.sh"

herdr_fail() {
  echo "$1" >&2
  exit "${2:-1}"
}

# herdr prints errors as JSON on stderr (exit 1: server error, 2: syntax). Keep its own
# message and error code instead of replacing them with a generic one.
herdr_error() {
  local what=$1 errfile=$2 detail=""
  [ -s "$errfile" ] && detail=$(head -c 2000 "$errfile" | tr '\n' ' ')
  echo "$what${detail:+: $detail}"
}

herdr_require_env() {
  [ "${HERDR_ENV:-}" = 1 ] && [ -n "${HERDR_PANE_ID:-}" ] ||
    herdr_fail "not running inside a Herdr pane (HERDR_ENV/HERDR_PANE_ID missing); use the multi-agent-workflow skill (directory multi-agent-dev) instead" 3
  command -v herdr >/dev/null 2>&1 || herdr_fail "herdr CLI not found in PATH" 3
  command -v python3 >/dev/null 2>&1 || herdr_fail "python3 is required to parse herdr JSON" 3
  local errfile
  errfile=$(mktemp "${TMPDIR:-/tmp}/multi-agent-herdr-err.XXXXXX") || herdr_fail "cannot create temporary file" 3
  # Check the server before relying on it: `herdr status` exits 0 even when no server runs,
  # so parse --json. Never stop, restart or upgrade the server from this skill.
  local status_json problem
  status_json=$(herdr status --json 2>"$errfile") ||
    herdr_fail "$(herdr_error "herdr status failed" "$errfile"; rm -f "$errfile")" 3
  problem=$(printf '%s' "$status_json" | python3 -I -c '
import json, sys
try:
    st = json.load(sys.stdin)
    srv, cli = st["server"], st.get("client") or {}
except Exception:
    print("cannot parse herdr status --json"); sys.exit()
if srv.get("running") is not True:
    print("the Herdr server is not running (status: %s)" % srv.get("status"))
elif srv.get("compatible") is False or srv.get("endpoint_compatible") is False:
    print("client %s is not compatible with server %s; ask the user to restart Herdr (never do it yourself)"
          % (cli.get("version"), srv.get("version")))
elif srv.get("restart_needed") or (st.get("update") or {}).get("restart_needed"):
    print("RESTART_NEEDED")
' 2>/dev/null) || problem="cannot parse herdr status --json"
  case "$problem" in
    '') ;;
    RESTART_NEEDED) echo "herdr: the server reports restart_needed after an update; continuing, tell the user" ;;
    *) rm -f "$errfile"; herdr_fail "herdr: $problem" 3 ;;
  esac
  if ! herdr pane get "$HERDR_PANE_ID" >/dev/null 2>"$errfile"; then
    herdr_fail "$(herdr_error "cannot reach the lead's Herdr pane $HERDR_PANE_ID" "$errfile"; rm -f "$errfile")" 3
  fi
  rm -f "$errfile"
}

# Avoid unusably narrow or short panes. Split right only if both halves keep >= 80 columns,
# otherwise down if both halves keep >= 12 rows; otherwise print "none" (no room).
# If the layout cannot be read, print "unknown": the caller refuses instead of guessing.
HERDR_MIN_COLS=80
HERDR_MIN_ROWS=12
herdr_split_direction() {
  herdr pane layout --pane "$HERDR_PANE_ID" 2>/dev/null | python3 -I -c '
import json, sys
lay = json.load(sys.stdin)["result"]["layout"]
rect = next(p["rect"] for p in lay["panes"] if p["pane_id"] == sys.argv[1])
cols, rows = int(sys.argv[2]), int(sys.argv[3])
if rect["width"] >= 2 * cols:
    print("right")
elif rect["height"] >= 2 * rows:
    print("down")
else:
    print("none")
' "$HERDR_PANE_ID" "$HERDR_MIN_COLS" "$HERDR_MIN_ROWS" 2>/dev/null || echo unknown
}

# Show the end of the peer's pane to the lead (stderr), secrets redacted. The peer's own
# errors went to the pane, not to the runner.
herdr_dump_pane() {
  [ -n "${herdr_pane:-}" ] || return 0
  echo "--- last lines of pane $herdr_pane (secrets redacted) ---" >&2
  herdr pane read "$herdr_pane" --source recent-unwrapped --lines 40 2>/dev/null | secret_redact >&2
  echo "--- end of pane $herdr_pane ---" >&2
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
    sleep 1
    herdr_dump_pane
  fi
  [ -z "${herdr_dir:-}" ] || rm -rf "$herdr_dir"
}

herdr_run_visible() {
  local label=$1 brief=$2 stdin_file=${3:-$2} direction split_json launcher started=0 waited=0 missing=0 st
  local env_prefix=(env -i "PATH=$PATH" "HOME=$HOME" "TMPDIR=${TMPDIR:-/tmp}" "LANG=${LANG:-C}"
    "LC_ALL=${LC_ALL:-}" "TERM=${TERM:-xterm-256color}" "WORKDIR=$WORKDIR")

  herdr_dir=$(mktemp -d "${TMPDIR:-/tmp}/multi-agent-herdr.XXXXXX") ||
    herdr_fail "cannot create temporary directory"
  herdr_pane=""
  trap 'herdr_abort; exit 143' TERM
  trap 'herdr_abort; exit 130' INT
  trap 'herdr_abort; exit 129' HUP

  direction=$(herdr_split_direction)
  if [ "$direction" != right ] && [ "$direction" != down ] && [ "$direction" != none ]; then
    herdr_abort
    herdr_fail "cannot read the layout of the lead's pane $HERDR_PANE_ID (herdr pane layout); not splitting without a size check" 3
  fi
  if [ "$direction" = none ]; then
    herdr_abort
    herdr_fail "the lead's pane is too small for another peer pane (needs ${HERDR_MIN_COLS}x2 columns or ${HERDR_MIN_ROWS}x2 rows); close finished peer panes or enlarge the lead's pane" 3
  fi
  split_json=$(herdr pane split --pane "$HERDR_PANE_ID" --direction "$direction" \
    --cwd "$WORKDIR" --no-focus 2>"$herdr_dir/err") ||
    { herdr_fail "$(herdr_error "herdr pane split failed" "$herdr_dir/err"; herdr_abort)"; }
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
  herdr pane run "$herdr_pane" "bash '$launcher'" >/dev/null 2>"$herdr_dir/err" ||
    { herdr_fail "$(herdr_error "herdr pane run failed for $herdr_pane" "$herdr_dir/err"; herdr_abort)"; }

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
  case "$st" in ''|*[!0-9]*) st=1 ;; esac
  # The peer's errors went to the pane, not to the runner. Show the end of the pane to
  # the lead, with lines that look like secrets redacted.
  [ "$st" -eq 0 ] || herdr_dump_pane
  return "$st"
}
