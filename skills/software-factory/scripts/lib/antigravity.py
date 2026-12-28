"""Helpers for the Antigravity CLI (agy) adapter.

Usage:
  python3 -I antigravity.py check-settings SETTINGS_JSON
      Exit 0 only if permissions.deny contains every rule in REQUIRED_DENY and the
      read_file rules for secret files from secret_paths.py. agy has no per-run
      read-only switch; these deny rules apply in every mode and are the boundary
      the adapter relies on.
  agy -p ... --output-format json | python3 -I antigravity.py result RESULT
      Print the response, and write it to RESULT only when status is SUCCESS.
"""

import importlib.util
import json
import os
import sys

REQUIRED_DENY = ("command(*)", "write_file(*)", "mcp(*)")


def secret_rules():
    """read_file deny rules from secret_paths.py next to this file (-I drops the script dir from sys.path)."""
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location("secret_paths", os.path.join(here, "secret_paths.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.agy_deny()


def check_settings(path):
    try:
        with open(path, encoding="utf-8") as f:
            settings = json.load(f)
    except (OSError, ValueError) as e:
        print(f"cannot read Antigravity settings {path}: {e}", file=sys.stderr)
        return 3
    perms = settings.get("permissions") if isinstance(settings, dict) else None
    deny = perms.get("deny") if isinstance(perms, dict) else None
    deny = deny if isinstance(deny, list) else []
    missing = [rule for rule in REQUIRED_DENY if rule not in deny]
    if missing:
        print(f"{path} must deny {', '.join(missing)} under permissions.deny; "
              "without them agy can write files or run commands", file=sys.stderr)
        return 3
    missing = [rule for rule in secret_rules() if rule not in deny]
    if missing:
        print(f"{path} must also deny reading secret files under permissions.deny ({len(missing)} rules missing); "
              "print the full list with: python3 -I scripts/lib/secret_paths.py agy-deny", file=sys.stderr)
        return 3
    return 0


def result(path):
    raw = sys.stdin.read()
    try:
        data = json.loads(raw)
    except ValueError:
        print(raw)
        print("[error] agy did not return JSON", file=sys.stderr)
        return 1
    if not isinstance(data, dict):
        print("[error] agy returned an unexpected JSON value", file=sys.stderr)
        return 1
    status = data.get("status")
    response = data.get("response")
    if status != "SUCCESS" or not isinstance(response, str) or not response.strip():
        print(f"[error] agy finished with status {status}: {data.get('error')}", file=sys.stderr)
        return 1
    print(response)
    with open(path, "w", encoding="utf-8") as out:
        out.write(response)
    print(f"[done] turns={data.get('num_turns')} duration={data.get('duration_seconds')}s")
    return 0


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "check-settings":
        return check_settings(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == "result":
        return result(sys.argv[2])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
