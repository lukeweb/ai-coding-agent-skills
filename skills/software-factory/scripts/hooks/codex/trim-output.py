"""Codex PostToolUse hook (matcher Bash): `trim-output.py lead|peer` cuts long command output before the model sees
it and keeps the full text in a file (common.trim). Codex cannot edit a tool's output: `decision: block` with a reason
replaces the result the model sees (the command has already run), so the reason carries the shortened output."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common  # noqa: E402


def main():
    mode = sys.argv[1] if len(sys.argv) == 2 else None
    data = common.read_input()
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cut = common.trim(mode, data.get("cwd") or os.getcwd(), data.get("tool_use_id"), tool_input.get("command"),
                      {"output": data.get("tool_response")})
    if cut:
        common.emit({"decision": "block", "reason": "The command ran; its long output was shortened:\n"
                                                    + cut["output"]})
    return 0


if __name__ == "__main__":
    common.run_hook(main)
