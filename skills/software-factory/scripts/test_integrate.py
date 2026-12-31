"""Tests for integrate.py and spec_text.py, in temporary repositories."""

import json
import os
import subprocess
import sys
import tempfile
import unittest

from test_gate_state import STATE, STATE_CONFIG, git, sh

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
INTEGRATE = os.path.join(SCRIPTS, "integrate.py")


class Integrate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(os.path.realpath(self.tmp.name), "repo")
        os.makedirs(self.root)
        git(self.root, "init", "-q")
        git(self.root, "config", "user.name", "t")
        git(self.root, "config", "user.email", "t@example.invalid")
        self.write(self.root, ".gitignore", ".agent-workflow/\n")
        self.write(self.root, "app.txt", "v1\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "base")
        self.base = git(self.root, "rev-parse", "HEAD")
        self.run_dir = os.path.join(self.root, ".agent-workflow", "runs", "R")
        os.makedirs(os.path.join(self.run_dir, "results"))
        self.write(self.root, ".agent-workflow/factory.yml",
                   STATE_CONFIG + "checks: ['test ! -f broken.txt']\nprotected_paths: ['ci.yml']\n")
        self.tree = os.path.join(self.root, ".agent-workflow", "worktrees", "w")
        git(self.root, "worktree", "add", "-q", self.tree, "-b", "w", self.base)
        self.state("init", "--base", self.base)
        self.state("add", "01", "--title", "Export", "--risk", "low")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, root, path, text):
        full = os.path.join(root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)

    def read(self, path):
        with open(os.path.join(self.root, path)) as f:
            return f.read()

    def state(self, *args):
        res = sh(self.root, sys.executable, STATE, self.run_dir, *args)
        self.assertEqual(res.returncode, 0, res.stderr)

    def call(self, call, kind, by="claude:sonnet-5.5", decide=True):
        self.state("call", "01", call, kind, "--by", by)
        self.write(self.run_dir, f"results/{call}-{kind}-x-claude.md", "# Result: COMPLETE\n\n## Summary\n- ok\n")
        if decide:
            with open(os.path.join(self.run_dir, "decisions.md"), "a") as f:
                f.write(f"REVIEWED {call}: accepted — fine\n")

    def integrate(self, call, *paths, frm=None, allow=()):
        extra = [x for glob in allow for x in ("--allow", glob)]
        return sh(self.root, sys.executable, INTEGRATE, self.run_dir, "01", call, self.tree,
                  frm or git(self.tree, "rev-parse", "HEAD"), *extra, "--", *paths)

    def stage(self):
        with open(os.path.join(self.run_dir, "state.json")) as f:
            return json.load(f)["tasks"]["01"]["stage"]

    def test_before_tests_wait_and_are_applied_with_the_code(self):
        self.call("T01", "test", by="codex")
        self.write(self.tree, "tests/a.txt", "test\n")
        res = self.integrate("T01", "tests/a.txt")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("applied together with the code", res.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.root, "tests/a.txt")))
        self.call("T02", "impl")
        self.write(self.tree, "app.txt", "v2\n")
        self.write(self.tree, "new file.txt", "n\n")
        res = self.integrate("T02", "app.txt", "new file.txt")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertLessEqual(len(res.stdout.splitlines()), 10)
        self.assertEqual((self.read("app.txt"), self.read("tests/a.txt"), self.read("new file.txt")),
                         ("v2\n", "test\n", "n\n"))
        self.assertEqual(self.stage(), "applied")
        self.assertEqual(git(self.root, "rev-parse", "HEAD"), self.base)  # nothing is committed in the project's tree
        self.assertEqual(git(self.root, "diff", "--cached", "--name-only"), "")
        self.assertEqual(git(self.tree, "log", "-1", "--format=%s"), "result: T02")
        # a fix after the review: only its own range
        self.call("T03", "review", by="codex")
        self.state("reviewed", "01")
        self.call("T04", "fix")
        self.write(self.tree, "app.txt", "v3\n")
        res = self.integrate("T04", "app.txt")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.read("app.txt"), "v3\n")
        self.assertEqual(git(self.tree, "log", "-1", "--format=%s"), "fix: T04")

    def test_a_failed_gate_applies_nothing(self):
        self.call("T01", "impl")
        self.write(self.tree, "broken.txt", "x\n")
        res = self.integrate("T01", "broken.txt")
        self.assertEqual(res.returncode, 3, res.stderr)
        self.assertEqual(self.stage(), "gate-failed")
        self.assertFalse(os.path.exists(os.path.join(self.root, "broken.txt")))
        self.call("T02", "fix")
        os.remove(os.path.join(self.tree, "broken.txt"))
        res = self.integrate("T02", "broken.txt")
        self.assertEqual(res.returncode, 1)
        self.assertIn("never applied", res.stderr)
        self.assertEqual(self.stage(), "gated")

    def test_allow_reaches_the_gate(self):
        self.call("T01", "impl")
        self.write(self.tree, "ci.yml", "x\n")
        self.assertEqual(self.integrate("T01", "ci.yml", allow=["ci.yml"]).returncode, 0)

    def test_stops_before_a_commit(self):
        self.call("T01", "impl", decide=False)
        self.write(self.tree, "app.txt", "v2\n")
        self.write(self.tree, "other.txt", "x\n")
        self.write(self.tree, ".bashrc", "")
        self.assertIn("no line `REVIEWED T01", self.integrate("T01", "app.txt", "other.txt").stderr)
        self.write(self.run_dir, "decisions.md", "REVIEWED T01: accepted — fine\n")
        res = self.integrate("T01", "app.txt")
        self.assertEqual(res.returncode, 1)
        self.assertIn("not in PATHS (review them, or reject the result): other.txt", res.stderr)
        self.assertNotIn(".bashrc", res.stderr)
        self.assertIn("without a change: no.txt", self.integrate("T01", "app.txt", "other.txt", "no.txt").stderr)
        self.assertIn("not at FROM", self.integrate("T01", "app.txt", "other.txt", frm="abcdef1").stderr)
        self.assertEqual(git(self.tree, "rev-parse", "HEAD"), self.base)
        self.assertEqual(self.integrate("T01").returncode, 2)

    def test_a_secret_is_not_committed(self):
        self.call("T01", "impl")
        self.write(self.tree, "app.txt", "api_key = " + "Zx9" * 12 + "\n")  # a fake value shaped like a key
        res = self.integrate("T01", "app.txt")
        self.assertEqual(res.returncode, 1)
        self.assertIn("check-staged.sh", res.stderr)
        self.assertNotIn("Zx9Zx9", res.stdout + res.stderr)
        self.assertEqual(git(self.tree, "rev-parse", "HEAD"), self.base)

    def test_a_patch_that_does_not_apply_takes_back_the_tests(self):
        self.call("T01", "test", by="codex")
        self.write(self.tree, "tests/a.txt", "test\n")
        self.assertEqual(self.integrate("T01", "tests/a.txt").returncode, 0)
        self.call("T02", "impl")
        self.write(self.tree, "app.txt", "v2\n")
        self.write(self.root, "app.txt", "the user's own edit\n")
        res = self.integrate("T02", "app.txt")
        self.assertEqual(res.returncode, 1)
        self.assertIn("nothing was changed there", res.stderr)
        self.assertEqual(self.read("app.txt"), "the user's own edit\n")
        self.assertFalse(os.path.exists(os.path.join(self.root, "tests/a.txt")))
        self.assertEqual(self.stage(), "gated")

    def test_never_works_on_the_projects_own_tree(self):
        self.call("T01", "impl")
        self.tree = self.root
        self.write(self.root, "app.txt", "v2\n")
        self.assertIn("another worktree", self.integrate("T01", "app.txt").stderr)


class BackupCheck(unittest.TestCase):
    def test_a_backup_is_deletable_only_when_all_its_commits_are_in_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            def commit(**files):
                for name, text in files.items():
                    with open(os.path.join(tmp, name.replace("_", " ")), "w") as f:
                        f.write(text)
                git(tmp, "add", ".")
                git(tmp, "commit", "-qm", "c")

            def check(branch="bk"):
                return sh(tmp, "bash", os.path.join(SCRIPTS, "backup-check.sh"), branch).returncode
            git(tmp, "init", "-q", "-b", "main")
            commit(a="1", my_file="1")
            git(tmp, "switch", "-qc", "bk")
            commit(my_file="2")
            commit(a="2")
            git(tmp, "switch", "-q", "main")
            self.assertEqual(check(), 1)
            commit(a="2")  # the last commit of the backup is in, the file with a space is not
            self.assertEqual(check(), 1)
            commit(my_file="2", other="x")
            self.assertEqual(check(), 0)
            self.assertEqual(check("none"), 2)
            git(tmp, "branch", "merged")
            self.assertEqual(check("merged"), 0)


class SpecText(unittest.TestCase):
    def test_prints_requirements_and_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "specs", "ui"))
            with open(os.path.join(tmp, "specs", "ui", "spec.md"), "w") as f:
                f.write("## MODIFIED Requirements\n\n### Requirement: Scroll (list)\nIt SHALL scroll.\n\n"
                        "#### Scenario: End\n- THEN end\n\n### Requirement: Send\nIt SHALL send.\n")
            with open(os.path.join(tmp, "design.md"), "w") as f:
                f.write("## Decisions\n### 1. One\na\n```\n# not a heading\n```\nb\n### 2. Two\nc\n## Risks\nd\n")

            def show(*items):
                return subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "spec_text.py"), tmp, *items],
                                      capture_output=True, text=True)
            out = show("ui:Scroll (list)", "dec:1").stdout
            self.assertEqual(out, "### Requirement: Scroll (list)\nIt SHALL scroll.\n\n#### Scenario: End\n- THEN end\n\n"
                                  "### 1. One\na\n```\n# not a heading\n```\nb\n")
            self.assertEqual(show("ui:").stdout, "Scroll (list)\nSend\n")
            self.assertNotIn("Risks", show("dec:2").stdout)
            res = show("ui:Nope")
            self.assertEqual(res.returncode, 1)
            self.assertIn("ui has: Scroll (list), Send", res.stderr)
            self.assertEqual(show("../x:Send").returncode, 1)


if __name__ == "__main__":
    unittest.main()
