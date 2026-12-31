#!/usr/bin/env bash
# Usage: call.sh RUN ROLE N read|write WORKDIR NAME [--task TASK KIND < TASK_TEXT]   (run from the project root)
# One peer call with the settings of entry N of ROLE in .agent-workflow/factory.yml (factory_config.py resolve):
# runs run-agent.sh with RUN/briefs/NAME.md and RUN/results/NAME.md, closes its Herdr pane, prints the result's key
# sections (factory_state.py show) and appends one line with the call's duration and usage to RUN/state.md. While it
# runs, RUN/tmp/running/NAME marks it for the optional PreCompact hook.
# With --task, it first builds the brief from the task text on stdin (brief.sh) and registers the call for TASK
# (`final` for the final review, `none` for a call that belongs to no task: architect, design and spec reviews) as
# KIND (impl, test, fix, review), so one command does all three. Without it, build the brief and register the call
# first (factory_state.py RUN call ...). A subagent entry is refused: the lead runs those itself.
set -uo pipefail
task="" kind=""
if [ "$#" -eq 9 ] && [ "$7" = --task ]; then task=$8 kind=$9; set -- "${@:1:6}"; fi
[ "$#" -eq 6 ] || { echo "usage: call.sh RUN ROLE N read|write WORKDIR NAME [--task TASK KIND < task]" >&2; exit 2; }
run=$1 role=$2 n=$3 mode=$4 workdir=$5 name=$6
here="$(cd "$(dirname "$0")" && pwd -P)"
[[ "$name" =~ ^T[0-9]+-[a-z0-9]+(-[a-z0-9]+)*$ ]] || { echo "NAME must be TNN-TYPE-ROLE-AGENT" >&2; exit 2; }
[[ "$n" =~ ^[1-9][0-9]*$ ]] || { echo "N must be a positive number" >&2; exit 2; }
resolved=$(python3 -I "$here/factory_config.py" resolve "$role" "$n") || exit 2
declare -A c=()
for pair in $resolved; do
  key=${pair%%=*} value=${pair#*=}
  [[ "$value" =~ ^[A-Za-z0-9._:/+-]*$ ]] || { echo "unexpected value for $key" >&2; exit 2; }
  c[$key]=$value
done
[ "${c[subagent]:-}" = false ] || { echo "entry $role $n is a subagent: run it yourself (lead.md, Running a subagent)" >&2; exit 2; }
if [ -n "$task" ]; then
  by=${c[agent]}${c[short]:+:${c[short]}}
  "$here/brief.sh" "$run" "$name" "${role%%.*}" || exit 2
  if [ "$task" != none ] &&
     ! python3 -I "$here/factory_state.py" "$run" call "$task" "${name%%-*}" "$kind" --by "$by"; then
    rm -f "$run/briefs/$name.md"  # written just now for a call that was refused
    exit 2
  fi
fi
extra=()
if [ "${c[engine]:-cli}" != cli ]; then
  extra=(ENGINE="${c[engine]}" PROVIDER="${c[provider]}" BASE_URL="${c[base_url]}" WIRE_API="${c[wire_api]}")
fi
# While the call runs, RUN/tmp/running/NAME tells the PreCompact hook to let an automatic compaction wait.
marks="$run/tmp/running"
if mkdir -p "$marks" 2>/dev/null && [ ! -L "$run/tmp" ] && [ ! -L "$marks" ] && : > "$marks/$name"; then
  trap 'rm -f "$marks/$name"' EXIT
  trap 'exit 130' INT TERM
fi
out=$(env ${extra[@]+"${extra[@]}"} TRANSPORT="${c[transport]}" MODEL="${c[model]}" EFFORT="${c[effort]:-}" \
  WORKDIR="$workdir" "$here/run-agent.sh" "${c[agent]}" "$mode" "$run/briefs/$name.md" "$run/results/$name.md" \
  "${c[timeout]}" 2>&1)
status=$?
printf '%s\n' "$out" | tail -n 15
pane=$(printf '%s\n' "$out" | grep -oE 'herdr pane: [^ ]+' | head -n 1 | cut -d' ' -f3)
[ -z "$pane" ] || herdr pane close "$pane" >/dev/null 2>&1 || true
seconds=$(printf '%s\n' "$out" | grep -oE '^OK: .* \(([0-9]+)s\)$' | grep -oE '[0-9]+s\)$' | tr -d ')')
usage=$(printf '%s\n' "$out" | grep -E '^usage: ' | head -n 1)
printf -- '- %s %s %s %s: exit %s, %s, %s\n' "${name%%-*}" "$role" "${c[agent]}" "${c[model]:-default}" "$status" \
  "${seconds:-?}" "${usage:-usage: n/a}" >> "$run/state.md"
[ "$status" -ne 0 ] || python3 -I "$here/factory_state.py" "$run" show "${name%%-*}"
exit "$status"
