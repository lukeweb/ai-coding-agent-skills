"""Claude Code PreToolUse hook (matcher Bash) for the lead: above limits.context_warn tokens of session context, add a note
before `factory_state.py RUN init` (one line to the user about the cost) and before `resume` and `next` (keep the run
files current for an automatic compaction). It never refuses a command. The size is the last assistant message's usage in the transcript (input + cache read + cache
creation); unknown: nothing."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from transcript import context_tokens  # noqa: E402


def main():
    data = common.read_input()
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    step = common.run_step(tool_input.get("command"))
    if not step:
        return 0
    note = common.context_note(context_tokens(data.get("transcript_path")), data.get("cwd") or os.getcwd(), step)
    if note:
        common.emit({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": note}})
    return 0


if __name__ == "__main__":
    common.run_hook(main)
