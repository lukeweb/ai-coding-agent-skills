"""Render `codex exec --json` events as a readable log and save the call's token usage.

Usage: codex exec --json -o RESULT ... | python3 -I codex-stream.py RESULT [MODEL]
Codex itself writes the final answer to RESULT (-o). This filter prints agent messages and commands, and writes the
summed `turn.completed` usage to RESULT without .md plus .usage.json (numbers and the model name only), also when the
call failed. Field names follow claude-stream.py: input_tokens is the uncached part, cache_read_input_tokens the cached
part; Codex reports no cost. Exits 0: the call's own exit status decides success.
"""

import json
import sys
import time


def short(value, limit=160):
    text = " ".join(str(value).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def show(event):
    kind = event.get("type")
    item = event.get("item") if isinstance(event.get("item"), dict) else {}
    if kind == "thread.started":
        print("[session] codex")
    elif kind == "item.started" and item.get("type") == "command_execution":
        print(f"→ {short(item.get('command'))}")
    elif kind == "item.completed":
        if item.get("type") == "agent_message" and str(item.get("text", "")).strip():
            print(str(item["text"]).rstrip() + "\n")
        elif item.get("type") == "command_execution":
            print(f"  ← exit {item.get('exit_code')}")
        elif item.get("type") == "file_change":
            print(f"→ file change {short(item.get('changes'), 120)}")
        elif item.get("type") == "error":
            print(f"[note] {short(item.get('message'), 200)}")
    elif kind in ("turn.failed", "error"):
        detail = event.get("error") or event.get("message")
        print(f"[error] {short(detail.get('message') if isinstance(detail, dict) else detail, 300)}", file=sys.stderr)


def save_usage(result_path, totals, turns, model, seconds):
    """Write the summed numbers; never any text from the call."""
    record = {
        "input_tokens": max(totals["input_tokens"] - totals["cached_input_tokens"], 0),
        "output_tokens": totals["output_tokens"],
        "cache_creation_input_tokens": totals["cache_write_input_tokens"],
        "cache_read_input_tokens": totals["cached_input_tokens"],
        "total_input_tokens": totals["input_tokens"],
        "reasoning_output_tokens": totals["reasoning_output_tokens"],
        "cost_usd": None,
        "models": [model or "default"],
        "seconds": seconds,
        "turns": turns,
    }
    base = result_path[:-3] if result_path.endswith(".md") else result_path
    try:
        with open(base + ".usage.json", "w", encoding="utf-8") as out:
            json.dump(record, out)
            out.write("\n")
    except OSError as e:
        print(f"[warning] usage not saved: {e}", file=sys.stderr)


KEYS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens")


def main():
    if len(sys.argv) not in (2, 3):
        print("usage: codex-stream.py RESULT [MODEL]", file=sys.stderr)
        return 2
    start = time.monotonic()
    totals = {k: 0 for k in KEYS}
    turns = 0
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            print(line)
            continue
        if not isinstance(event, dict):
            print(line)
            continue
        if event.get("type") == "turn.completed":
            turns += 1
            usage = event.get("usage") if isinstance(event.get("usage"), dict) else {}
            for k in KEYS:
                value = usage.get(k)
                totals[k] += int(value) if isinstance(value, (int, float)) else 0
        else:
            show(event)
        sys.stdout.flush()
    model = sys.argv[2] if len(sys.argv) == 3 else ""
    save_usage(sys.argv[1], totals, turns, model, round(time.monotonic() - start))
    print(f"[done] turns={turns} input={totals['input_tokens']} (cached {totals['cached_input_tokens']}) "
          f"output={totals['output_tokens']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
