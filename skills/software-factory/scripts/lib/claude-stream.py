"""Render Claude Code stream-json as a readable live log and save the final answer.

Usage: claude -p --output-format stream-json --verbose ... | python3 -I claude-stream.py RESULT
Exits non-zero when the stream has no successful final result; RESULT is then not written.
"""

import json
import sys


def short(value, limit=160):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def tool_result_text(content):
    if isinstance(content, list):
        return " ".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    return content


def show(event):
    kind = event.get("type")
    if kind == "system" and event.get("subtype") == "init":
        print(f"[session] model={event.get('model')} cwd={event.get('cwd')}")
    elif kind == "assistant":
        for block in event.get("message", {}).get("content", []):
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and block.get("text", "").strip():
                print(block["text"].rstrip() + "\n")
            elif block.get("type") == "tool_use":
                print(f"→ {block.get('name')} {short(block.get('input'))}")
            elif block.get("type") == "thinking":
                print("(thinking…)")
    elif kind == "user":
        content = event.get("message", {}).get("content", [])
        for block in content if isinstance(content, list) else []:
            if isinstance(block, dict) and block.get("type") == "tool_result":
                mark = "← error" if block.get("is_error") else "←"
                print(f"  {mark} {short(tool_result_text(block.get('content')), 120)}")


def main():
    if len(sys.argv) != 2:
        print("usage: claude-stream.py RESULT", file=sys.stderr)
        return 2
    final = None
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
        if event.get("type") == "result":
            final = event
        else:
            show(event)
        sys.stdout.flush()

    if final is None:
        print("[error] stream ended without a result", file=sys.stderr)
        return 1
    if final.get("is_error") or final.get("subtype") != "success":
        print(f"[error] claude finished with {final.get('subtype')}: {short(final.get('result', ''))}",
              file=sys.stderr)
        return 1
    with open(sys.argv[1], "w", encoding="utf-8") as out:
        out.write(final.get("result") or "")
    seconds = (final.get("duration_ms") or 0) / 1000
    print(f"[done] turns={final.get('num_turns')} duration={seconds:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
