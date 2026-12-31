"""Tests for statusline.py."""

import json
import os
import subprocess
import sys
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "statusline.py")


def show(data):
    text = data if isinstance(data, str) else json.dumps(data)
    res = subprocess.run([sys.executable, "-I", SCRIPT], input=text, capture_output=True, text=True)
    assert res.returncode == 0 and not res.stderr, res.stderr
    return res.stdout.strip()


def session(tokens, used):
    return {"model": {"display_name": "Opus 5.6"}, "context_window": {
        "total_input_tokens": tokens, "used_percentage": used, "context_window_size": 1000000}}


class StatusLine(unittest.TestCase):
    def test_percent_left_before_the_compaction_point(self):
        self.assertEqual(show(session(96000, 48)), "Opus 5.6 | 96k | ~44% left before compact")  # 200k: at 170k
        self.assertEqual(show(session(170000, 85)), "Opus 5.6 | 170k | ~0% left before compact")
        self.assertEqual(show(session(195000, 97.5)), "Opus 5.6 | 195k | ~0% left before compact")

    def test_missing_values(self):
        self.assertEqual(show(session(None, None)), "Opus 5.6")
        self.assertEqual(show(session(0, 0)), "Opus 5.6")
        self.assertEqual(show(session(500, 0)), "Opus 5.6 | 0k")
        self.assertEqual(show({"model": {"display_name": "Opus 5.6"}}), "Opus 5.6")
        for broken in ("", "[]", "null", '{"model": 3, "context_window": []}'):
            self.assertEqual(show(broken), "Claude")


if __name__ == "__main__":
    unittest.main()
