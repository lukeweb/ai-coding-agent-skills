"""The lead's context size from a Claude Code transcript, shared by the Claude hooks."""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common  # noqa: E402


def context_tokens(transcript_path):
    """The context size of the last assistant message in a Claude Code transcript (input + cache read + cache
    creation), or None when it cannot be read: then the hooks fail open."""
    try:
        for raw in common.reverse_lines(transcript_path):
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            message = entry.get("message") if isinstance(entry, dict) else None
            usage = message.get("usage") if isinstance(message, dict) else None
            if entry.get("type") == "assistant" and isinstance(usage, dict):
                keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
                values = [usage.get(k) or 0 for k in keys]
                if not all(isinstance(v, int) and not isinstance(v, bool) for v in values):
                    return None
                return sum(values)
    except (OSError, TypeError, ValueError):
        return None
    return None
