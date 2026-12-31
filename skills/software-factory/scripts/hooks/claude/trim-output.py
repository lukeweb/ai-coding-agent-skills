"""Claude Code PostToolUse hook (matcher Bash): `trim-output.py lead|peer` cuts long command output before the model
sees it and keeps the full text in a file (common.trim). Claude Code takes the new output as updatedToolOutput, with
every other field of the Bash result kept."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common  # noqa: E402


def main():
    mode = sys.argv[1] if len(sys.argv) == 2 else None
    data = common.read_input()
    response = data.get("tool_response")
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    if not isinstance(response, dict):
        return 0
    cut = common.trim(mode, data.get("cwd") or os.getcwd(), data.get("tool_use_id"), tool_input.get("command"),
                      {"stdout": response.get("stdout"), "stderr": response.get("stderr")})
    if cut:
        common.emit({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                            "updatedToolOutput": dict(response, **cut)}})
    return 0


if __name__ == "__main__":
    common.run_hook(main)
