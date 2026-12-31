"""Claude Code PreCompact hook for the lead: while a factory run is open, an automatic compaction waits as long as a
peer call runs (exit 2 skips it; Claude Code tries again later), up to 50000 tokens past limits.context_compact.
Otherwise it prints what the summary must keep (stdout becomes the summary's instructions). A manual /compact always
goes ahead. Outside a run, in a peer call, or on any doubt: nothing."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from transcript import context_tokens  # noqa: E402


def main():
    data = common.read_input()
    verdict = common.compact_verdict(data.get("trigger"), context_tokens(data.get("transcript_path")),
                                     data.get("cwd") or os.getcwd())
    if verdict and verdict[0] == "wait":
        print(verdict[1], file=sys.stderr)
        return 2
    if verdict:
        print(verdict[1])
    return 0


if __name__ == "__main__":
    common.run_hook(main)
