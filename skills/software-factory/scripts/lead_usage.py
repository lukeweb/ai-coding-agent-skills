#!/usr/bin/env python3
"""The lead's own token use from a Claude Code session transcript, to compare runs (for example with and without
compaction or hooks). Peers are counted separately by `factory_state.py RUN usage`.

Usage:
  lead_usage.py TRANSCRIPT [--run RUN]

TRANSCRIPT is the session's .jsonl file (the newest in ~/.claude/projects/<project folder>/ for the current session;
`/clear` starts a new file). With --run, only messages from the run's start (RUN/state.json `created`) are counted.
Prints the assistant messages, the summed input, cache read, cache write and output tokens, the largest context
(input + cache read + cache write of one message, or a compaction's size before it), each compaction with its trigger and size, and the files read more
than once (Read tool and `cat`). Prices are not applied: tokens are counted as the CLI reports them.
"""

import collections
import json
import os
import re
import shlex
import sys
import time

FIELDS = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens")
CAT = re.compile(r"(?:^|[;&|]\s*)cat\s+([^;&|<>]+)")


def run_start(run):
    """The run's start in UTC, like the transcript's times (state.json keeps local time)."""
    with open(os.path.join(run, "state.json"), encoding="utf-8") as f:
        created = json.load(f).get("created", "")
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.mktime(time.strptime(created[:19],
                                                                                    "%Y-%m-%dT%H:%M:%S"))))


def stamp(value):
    """A comparable timestamp without fractions or zone: transcript times are UTC (Z), state.json times local."""
    return str(value or "")[:19]


def analyse(path, since=""):
    messages = {}  # message id -> usage of its last entry (one message is written once per content block)
    compactions, reads = [], collections.Counter()
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if not isinstance(entry, dict) or (since and stamp(entry.get("timestamp")) < since):
                continue
            if entry.get("type") == "system" and entry.get("subtype") == "compact_boundary":
                meta = entry.get("compactMetadata") or {}
                compactions.append((stamp(entry.get("timestamp")), meta.get("trigger", "?"), meta.get("preTokens")))
                continue
            message = entry.get("message")
            if entry.get("type") != "assistant" or not isinstance(message, dict):
                continue
            if isinstance(message.get("usage"), dict):
                messages[message.get("id") or id(entry)] = message["usage"]
            for block in message.get("content") or []:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                args = block.get("input") or {}
                if block.get("name") == "Read" and isinstance(args.get("file_path"), str):
                    reads[args["file_path"]] += 1
                elif block.get("name") == "Bash" and isinstance(args.get("command"), str):
                    for match in CAT.finditer(args["command"]):
                        try:
                            words = shlex.split(match.group(1))
                        except ValueError:
                            continue
                        for word in words:
                            if not word.startswith("-") and not word.isdigit():
                                reads[word] += 1
    totals = {k: 0 for k in FIELDS}
    largest = max([size for _, _, size in compactions if isinstance(size, int)], default=0)
    for usage in messages.values():
        values = {k: usage.get(k) if isinstance(usage.get(k), int) else 0 for k in FIELDS}
        for k in FIELDS:
            totals[k] += values[k]
        largest = max(largest, values["input_tokens"] + values["cache_read_input_tokens"]
                      + values["cache_creation_input_tokens"])
    return len(messages), totals, largest, compactions, {p: n for p, n in reads.items() if n > 1}


def report(path, since=""):
    count, totals, largest, compactions, reread = analyse(path, since)
    lines = [f"lead: {count} assistant messages" + (f" since {since}" if since else ""),
             "tokens: input {input_tokens}, cache read {cache_read_input_tokens}, cache write "
             "{cache_creation_input_tokens}, output {output_tokens}".format(**totals),
             f"largest context: {largest}",
             f"compactions: {len(compactions)}"]
    lines += [f"  {when} {trigger}, {size if size is not None else '?'} tokens before" for when, trigger, size
              in compactions]
    lines.append(f"files read more than once: {len(reread)}")
    lines += [f"  {n}x {p}" for p, n in sorted(reread.items(), key=lambda item: (-item[1], item[0]))[:20]]
    return "\n".join(lines)


def main(argv):
    if len(argv) not in (2, 4) or (len(argv) == 4 and argv[2] != "--run"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        since = run_start(argv[3]) if len(argv) == 4 else ""
        print(report(argv[1], since))
    except (OSError, ValueError) as e:
        print(f"lead_usage: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
