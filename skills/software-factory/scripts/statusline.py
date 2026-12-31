#!/usr/bin/env python3
"""Claude Code status line: the model, the context size and how much is left before the automatic compaction.

Usage (~/.claude/settings.json): "statusLine": {"type": "command", "command": "python3 -I /path/to/statusline.py"}

Reads Claude Code's status line JSON from stdin. `context_window.used_percentage` is relative to the auto-compact window
(Claude Code 2.1.336 and later), so the window is total_input_tokens * 100 / used_percentage. Claude Code compacts about
30k tokens before that window is full (RESERVE: measured 28k-38k, 33k in its docs), so the figure is approximate.
With auto-compact off it counts to the model's full context window instead. Missing values (a new session, just
after a compaction): only the model's name. Never fails."""

import json
import sys

RESERVE = 30000


def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def line(data):
    data = data if isinstance(data, dict) else {}
    model = data.get("model")
    name = model.get("display_name") if isinstance(model, dict) else None
    parts = [name if isinstance(name, str) and name else "Claude"]
    context = data.get("context_window")
    context = context if isinstance(context, dict) else {}
    tokens, used = number(context.get("total_input_tokens")), number(context.get("used_percentage"))
    if tokens > 0:
        parts.append(f"{tokens / 1000:.0f}k")
        if used > 0:
            point = tokens * 100 / used - RESERVE
            left = max(0, min(100, round(100 * (1 - tokens / point)))) if point > 0 else 0
            parts.append(f"~{left}% left before compact")
    return " | ".join(parts)


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = {}
    print(line(data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
