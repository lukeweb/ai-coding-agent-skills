#!/usr/bin/env bash
# Background adapter for an external agent run by the Codex CLI with a custom model provider
# (for example OpenRouter). Usage: external-codex.sh MODE BRIEF RESULT; WORKDIR is required.
# Needs PROVIDER, BASE_URL, MODEL, FACTORY_SECRETS and optionally WIRE_API (responses|chat) from run-agent.sh.
set -u

[ "$#" -eq 3 ] || { echo "usage: external-codex.sh MODE BRIEF RESULT" >&2; exit 2; }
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
for name in PROVIDER BASE_URL MODEL FACTORY_SECRETS; do
  [ -n "${!name:-}" ] || { echo "$name is required for an external agent" >&2; exit 2; }
done
case "${WIRE_API:-responses}" in responses|chat) ;; *) echo "WIRE_API must be responses or chat" >&2; exit 2 ;; esac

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
# is writable (not /tmp or HOME). Both deny secret files, agent credentials and /proc.
command -v python3 >/dev/null 2>&1 || { echo "python3 is required" >&2; exit 3; }
profile=()
while IFS= read -r line; do profile+=(-c "$line"); done < <(python3 -I "$(cd "$(dirname "$0")" && pwd -P)/../../lib/secret_paths.py" codex-config "$mode" "$WORKDIR")
[ "${#profile[@]}" -eq 4 ] || { echo "cannot build the Codex permission profile" >&2; exit 3; }
# The provider: a Codex custom model provider whose key Codex reads from FACTORY_PROVIDER_API_KEY.
# provider_key.py sets that variable for the Codex process only, from the secrets file; commands
# Codex runs get only core variables (shell_environment_policy), so they never see the key.
lib_dir="$(cd "$(dirname "$0")" && pwd -P)/../../lib"
provider_args=(
  -c 'model_provider="factory-external"'
  -c "model_providers.factory-external={ name = \"$PROVIDER\", base_url = \"$BASE_URL\", env_key = \"FACTORY_PROVIDER_API_KEY\", wire_api = \"${WIRE_API:-responses}\" }"
  -c 'shell_environment_policy.inherit="core"'
  -m "$MODEL"
)
key_cmd=(python3 -I "$lib_dir/provider_key.py" exec "$FACTORY_SECRETS" "$PROVIDER" FACTORY_PROVIDER_API_KEY --)
exec "${key_cmd[@]}" codex exec \
  "${provider_args[@]}" \
  "${profile[@]}" \
  --skip-git-repo-check \
  -C "$WORKDIR" \
  -o "$result" \
  - < "$brief"
