"""Tests for lead_usage.py."""

import calendar
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lead_usage.py")


def assistant(mid, when, tokens, tools=()):
    return {"type": "assistant", "timestamp": when, "message": {"id": mid, "usage": {
        "input_tokens": 1, "cache_read_input_tokens": tokens, "cache_creation_input_tokens": 10, "output_tokens": 5},
        "content": [{"type": "tool_use", "name": n, "input": i} for n, i in tools]}}


class LeadUsage(unittest.TestCase):
    def test_counts_messages_once_compactions_and_rereads(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.jsonl")
            entries = [
                assistant("m0", "2027-01-01T09:00:00.000Z", 999_999),
                assistant("m1", "2027-01-01T10:00:00.000Z", 1000, [("Read", {"file_path": "/p/a.md"})]),
                assistant("m1", "2027-01-01T10:00:01.000Z", 1000,
                          [("Bash", {"command": "cd /p; cat a.md b.md 2>/dev/null"})]),
                {"type": "system", "subtype": "compact_boundary", "timestamp": "2027-01-01T10:30:00.000Z",
                 "compactMetadata": {"trigger": "auto", "preTokens": 131000}},
                assistant("m2", "2027-01-01T11:00:00.000Z", 5000, [("Read", {"file_path": "/p/a.md"})]),
                "not json",
            ]
            with open(path, "w") as f:
                for e in entries:
                    f.write((json.dumps(e) if isinstance(e, dict) else e) + "\n")
            run = os.path.join(tmp, "run")
            os.makedirs(run)
            utc = calendar.timegm(time.strptime("2027-01-01T09:30:00", "%Y-%m-%dT%H:%M:%S"))
            local = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(utc))  # state.json keeps local time
            with open(os.path.join(run, "state.json"), "w") as f:
                json.dump({"created": local}, f)
            res = subprocess.run([sys.executable, SCRIPT, path], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("lead: 3 assistant messages", res.stdout)
            self.assertIn("largest context: 1000010", res.stdout)
            res = subprocess.run([sys.executable, SCRIPT, path, "--run", run], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            out = res.stdout
            self.assertIn("lead: 2 assistant messages", out)
            self.assertIn("tokens: input 2, cache read 6000, cache write 20, output 10", out)
            self.assertIn("largest context: 131000", out)  # the compaction's size before it
            self.assertIn("compactions: 1\n  2027-01-01T10:30:00 auto, 131000 tokens before", out)
            self.assertIn("2x /p/a.md", out)
            self.assertIn("files read more than once: 1", out)
            self.assertEqual(subprocess.run([sys.executable, SCRIPT], capture_output=True).returncode, 2)


if __name__ == "__main__":
    unittest.main()
