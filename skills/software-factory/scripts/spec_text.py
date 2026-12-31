#!/usr/bin/env python3
"""Print requirements and design decisions of an OpenSpec change, to put their text into a brief.

Usage: spec_text.py CHANGE_DIR ITEM...
  ITEM is CAPABILITY:Requirement name   from CHANGE_DIR/specs/CAPABILITY/spec.md (`### Requirement: NAME`)
       or dec:N                         from CHANGE_DIR/design.md (`### N. …`)
       or CAPABILITY: or dec:           lists the names there instead

Prints the text as it is, without interpreting it. Exit 1 when an item is not found (the message lists the names)."""

import os
import re
import sys

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def blocks(path, heading):
    """Heading name -> its block: from a `### ` heading that matches to the next heading of level 1 to 3."""
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    found, name, fenced = {}, None, False
    for line in lines:
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if not fenced and re.match(r"#{1,3} ", line):
            m = re.fullmatch(heading, line.rstrip())
            name = m.group(1) if m else None
            if name is not None:
                found[name] = []
        if name is not None:
            found[name].append(line)
    return {k: "\n".join(v).strip() for k, v in found.items()}


def item(change, spec):
    where, _, name = spec.partition(":")
    if not NAME.fullmatch(where):
        raise ValueError(f"{spec}: use CAPABILITY:NAME or dec:N")
    if where == "dec":
        found = blocks(os.path.join(change, "design.md"), r"### (\d+)\. .*")
    else:
        found = blocks(os.path.join(change, "specs", where, "spec.md"), r"### Requirement: (.*\S)")
    if not name:
        return "\n".join(found)
    if name not in found:
        raise ValueError(f"{spec}: not found; {where} has: {', '.join(found) or 'nothing'}")
    return found[name]


def main(argv):
    if len(argv) < 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        print("\n\n".join(item(argv[1], spec) for spec in argv[2:]))
    except (OSError, ValueError) as e:
        print(f"spec_text: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
