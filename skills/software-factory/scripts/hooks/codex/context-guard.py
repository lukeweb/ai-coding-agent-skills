"""Codex PreToolUse hook (matcher Bash) for the lead: above limits.context_warn tokens of session context, add a note
before `factory_state.py RUN init` (one line to the user about the cost) and before `resume` and `next` (keep the run
files current for an automatic compaction). It never refuses a command. The size is the last `token_count` event's last_token_usage.input_tokens in the Codex
transcript (cached tokens included); unknown: nothing."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common  # noqa: E402


def context_tokens(transcript_path):
    try:
        for raw in common.reverse_lines(transcript_path):
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            payload = entry.get("payload") if isinstance(entry, dict) else None
            if entry.get("type") != "event_msg" or not isinstance(payload, dict):
                continue
            if payload.get("type") != "token_count":
                continue
            info = payload.get("info")
            last = info.get("last_token_usage") if isinstance(info, dict) else None
            if not isinstance(last, dict):
                continue  # a token_count event without usage (rate limits only)
            value = last.get("input_tokens")
            return value if isinstance(value, int) and not isinstance(value, bool) else None
    except (OSError, TypeError, ValueError):
        return None
    return None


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
