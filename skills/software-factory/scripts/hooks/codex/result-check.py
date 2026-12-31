"""Codex Stop hook for codex peers (acts only when FACTORY_PEER=1): a peer that tries to end without the result format
is sent back once to write it (`decision: block` starts a continuation; stop_hook_active guards against a loop)."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import common  # noqa: E402


def main():
    if common.needs_result_format(common.read_input()):
        common.emit({"decision": "block", "reason": common.RESULT_REASON})
    return 0


if __name__ == "__main__":
    common.run_hook(main)
