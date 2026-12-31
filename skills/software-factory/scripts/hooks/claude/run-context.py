"""Claude Code SessionStart hook (startup, resume, clear, compact) for the lead: when a factory run is open in this
project, add its status and the top of its state.md to the session's context, so a new session resumes it at once;
after a compaction, also what to re-read."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common  # noqa: E402


def main():
    data = common.read_input()
    summary = common.run_summary(data.get("cwd") or os.getcwd(), source=data.get("source"))
    if summary:
        common.emit({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": summary}})
    return 0


if __name__ == "__main__":
    common.run_hook(main)
