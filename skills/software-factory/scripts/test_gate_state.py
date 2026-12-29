"""Tests for gate.py and factory_state.py. Run: python3 -m unittest discover -s scripts -p 'test_*.py'"""

import json
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
GATE = os.path.join(SCRIPTS, "gate.py")
STATE = os.path.join(SCRIPTS, "factory_state.py")
CONFIG = """profile: simple
agents:
  claude: {sandbox_enforced: true, models: [opus-5.6]}
  codex: {sandbox_enforced: true, models: []}
roles:
  lead: {agent: claude, model: opus-5.6}
  implementer: {agent: claude, model: opus-5.6}
  reviewer: {agent: codex}
"""


def sh(cwd, *cmd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def git(cwd, *args):
    res = sh(cwd, "git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args)
    assert res.returncode == 0, res.stderr
    return res.stdout.strip()


# The run's entries: the --by of every call must be one of its role.
STATE_CONFIG = """profile: simple
agents:
  claude: {sandbox_enforced: true, models: [opus-5.6, sonnet-5.5, haiku-5.5]}
  codex: {sandbox_enforced: true, models: []}
roles:
  lead: {agent: claude, model: opus-5.6}
  implementer: [{agent: claude, model: sonnet-5.5}, {agent: claude, model: opus-5.6}]
  reviewer: [{agent: claude, model: opus-5.6}, {agent: codex}, {agent: claude, model: haiku-5.5},
             {agent: claude, model: sonnet-5.5}]
  tester: [{agent: codex}, {agent: claude, model: opus-5.6}, {agent: claude, model: sonnet-5.5}, {agent: claude}]
"""


class Gate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        git(self.root, "init", "-q")
        with open(os.path.join(self.root, "package.json"), "w") as f:
            f.write('{"scripts": {"test": "run-tests"}}\n')
        with open(os.path.join(self.root, "app.txt"), "w") as f:
            f.write("v1\n")
        with open(os.path.join(self.root, ".gitignore"), "w") as f:
            f.write(".agent-workflow/\n")
        git(self.root, "add", ".")
        git(self.root, "commit", "-qm", "base")
        self.base = git(self.root, "rev-parse", "HEAD")
        os.makedirs(os.path.join(self.root, ".agent-workflow"))
        self.config = os.path.join(self.root, ".agent-workflow", "factory.yml")
        self.out = os.path.join(self.root, ".agent-workflow", "gate.md")

    def tearDown(self):
        self.tmp.cleanup()

    def write_config(self, extra):
        with open(self.config, "w") as f:
            f.write(CONFIG + extra)

    def gate(self, *extra):
        return sh(self.root, sys.executable, GATE, self.root, self.base, self.out, "--config", self.config, *extra)

    def commit(self, path, text):
        with open(os.path.join(self.root, path), "w") as f:
            f.write(text)
        git(self.root, "add", path)
        git(self.root, "commit", "-qm", "change")

    def report(self):
        with open(self.out) as f:
            return f.read()

    def test_pass_binds_the_commit(self):
        self.write_config("checks: ['test -f app.txt', 'true']\nprotected_paths: ['package.json']\n")
        self.commit("app.txt", "v2\n")
        res = self.gate()
        self.assertEqual(res.returncode, 0, res.stderr)
        text = self.report()
        self.assertTrue(text.startswith("# Gate: PASS\nCOMMIT: " + git(self.root, "rev-parse", "HEAD")))
        self.assertIn("DIRTY: no", text)
        self.assertIn("2 checks: all passed", text)

    def test_failing_check_and_redacted_output(self):
        fake = "api_key = " + "Zx9" * 12  # a fake value shaped like a key
        self.write_config(f"checks: ['echo {fake}; echo plain; exit 3']\n")
        res = self.gate()
        self.assertEqual(res.returncode, 1)
        text = self.report()
        self.assertTrue(text.startswith("# Gate: FAIL"))
        self.assertIn("1 check: 1 failed", text)
        self.assertIn("plain", text)
        self.assertNotIn("Zx9Zx9", text)

    def test_protected_path_fails_unless_allowed(self):
        self.write_config("checks: ['true']\nprotected_paths: ['package.json', '.github/*']\n")
        self.commit("package.json", '{"scripts": {"test": "true"}}\n')
        res = self.gate()
        self.assertEqual(res.returncode, 1)
        self.assertIn("M package.json", self.report())
        self.assertEqual(self.gate("--allow", "package.json").returncode, 0)

    def test_added_protected_file_counts(self):
        self.write_config("checks: ['true']\nprotected_paths: ['.github/*']\n")
        os.makedirs(os.path.join(self.root, ".github", "workflows"))
        self.commit(".github/workflows/ci.yml", "on: push\n")
        self.assertEqual(self.gate().returncode, 1)
        self.assertIn("A .github/workflows/ci.yml", self.report())

    def test_uncommitted_changes_need_dirty(self):
        self.write_config("checks: ['true']\n")
        with open(os.path.join(self.root, "app.txt"), "w") as f:
            f.write("changed\n")
        res = self.gate()
        self.assertEqual(res.returncode, 2)
        self.assertIn("uncommitted", res.stderr)
        self.assertEqual(self.gate("--dirty").returncode, 0)
        self.assertIn("DIRTY: yes", self.report())

    def test_no_checks_fails(self):
        self.write_config("")
        self.assertEqual(self.gate().returncode, 1)
        self.assertIn("nothing verified, so the gate fails", self.report())


    def test_check_changing_tracked_files_fails_and_is_restored(self):
        self.write_config("checks: ['echo fixed > app.txt']\n")
        self.commit("app.txt", "v2\n")
        self.assertEqual(self.gate().returncode, 1)
        text = self.report()
        self.assertIn("Tracked files changed by the checks: app.txt (restored to the commit)", text)
        with open(os.path.join(self.root, "app.txt")) as f:
            self.assertEqual(f.read(), "v2\n")
        self.assertEqual(git(self.root, "status", "--porcelain"), "")

    def test_check_creating_unignored_files_fails(self):
        self.write_config("checks: ['mkdir -p coverage && echo x > coverage/out.txt']\n")
        self.assertEqual(self.gate().returncode, 1)
        self.assertIn("coverage/out.txt", self.report())
        self.assertTrue(os.path.exists(os.path.join(self.root, "coverage", "out.txt")))  # never deleted

    def test_warnings_of_passing_checks_are_shown(self):
        self.write_config("checks: ['echo \"src/a.ts: warning: unused variable\"; echo done']\n")
        self.commit("app.txt", "v2\n")
        self.assertEqual(self.gate().returncode, 0)
        text = self.report()
        self.assertIn("Warnings in passing checks: check 1", text)
        self.assertIn("unused variable", text)

    def test_baseline_has_no_protected_range(self):
        self.write_config("checks: ['true']\nprotected_paths: ['package.json']\n")
        res = sh(self.root, sys.executable, GATE, self.root, "HEAD", self.out, "--config", self.config)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("not checked: FROM is the commit itself (a baseline)", self.report())


class State(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = os.path.realpath(self.tmp.name)
        self.repo = os.path.join(root, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q")
        with open(os.path.join(self.repo, ".gitignore"), "w") as f:
            f.write(".agent-workflow/\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.config = os.path.join(root, "factory.yml")
        with open(self.config, "w") as f:
            f.write(STATE_CONFIG + "checks: ['test ! -f broken.txt']\nprotected_paths: ['ci.yml']\n")
        self.run_dir = os.path.join(root, "run")
        os.makedirs(os.path.join(self.run_dir, "results"))
        self.ok("init", "--base", self.base, "--fix-rounds", "1", "--config", self.config)
        self.ok("add", "01", "--title", "Export", "--risk", "low")

    def tearDown(self):
        self.tmp.cleanup()

    # who makes each kind of call unless a test says otherwise: code by claude sonnet, tests by codex, reviews by
    # claude opus (another model of the same agent is independent)
    BY = {"impl": "claude:sonnet-5.5", "fix": "claude:sonnet-5.5", "test": "codex", "review": "claude:opus-5.6"}

    def state(self, *args):
        if args[0] == "call" and "--by" not in args:
            args = args + ("--by", self.BY[args[3]])
        return sh(self.run_dir, sys.executable, STATE, self.run_dir, *args)

    def ok(self, *args):
        res = self.state(*args)
        self.assertEqual(res.returncode, 0, res.stderr)
        return res.stdout

    def refused(self, *args, text=""):
        res = self.state(*args)
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn(text, res.stderr)

    def commit(self, name="app.txt"):
        with open(os.path.join(self.repo, name), "a") as f:
            f.write("x\n")
        git(self.repo, "add", name)
        git(self.repo, "commit", "-qm", "work")
        return git(self.repo, "rev-parse", "HEAD")

    def result(self, call, status="COMPLETE"):
        with open(os.path.join(self.run_dir, "results", f"{call}-impl-implementer-claude.md"), "w") as f:
            f.write(f"# Result: {status}\n\n## Summary\n- Done.\n")

    def decide(self, line):
        with open(os.path.join(self.run_dir, "decisions.md"), "a") as f:
            f.write(line + "\n")

    def gate(self):
        return ("gate", "01", self.repo, "--config", self.config)

    def stage(self):
        with open(os.path.join(self.run_dir, "state.json")) as f:
            return json.load(f)["tasks"]["01"]["stage"]

    def accept(self, call, kind, frm):
        self.ok("call", "01", call, kind)
        self.result(call)
        self.decide(f"REVIEWED {call}: accepted — fine")
        commit = self.commit()
        self.ok("accept", "01", call, "--commit", commit, "--from", frm)
        return commit

    def to_applied(self):
        commit = self.accept("T01", "impl", self.base)
        self.ok(*self.gate())
        self.ok("apply", "01")
        return commit

    def review(self, call, status="COMPLETE"):
        self.ok("call", "01", call, "review")
        self.result(call, status)

    def test_happy_path(self):
        self.to_applied()
        self.ok("call", "01", "T02", "review")
        self.refused("reviewed", "01", text="T02")
        self.result("T02")
        self.ok("reviewed", "01")
        self.ok("done", "01")
        self.assertEqual(self.stage(), "done")
        self.assertTrue(os.path.exists(os.path.join(self.run_dir, "gates", "01-r0.md")))

    def test_accept_needs_reviewed_line_and_result(self):
        self.ok("call", "01", "T01", "impl")
        sha = self.commit()
        self.refused("accept", "01", "T01", "--commit", sha, "--from", self.base, text="no result")
        self.result("T01")
        self.refused("accept", "01", "T01", "--commit", sha, "--from", self.base, text="REVIEWED T01")
        self.decide("REVIEWED T01: accepted")
        self.refused("accept", "01", "T01", "--commit", sha, "--from", self.base, text="REVIEWED T01")
        self.decide("REVIEWED T01: accepted — fine")
        self.ok("accept", "01", "T01", "--commit", sha, "--from", self.base)

    def test_gate_runs_itself_on_the_task_commit(self):
        self.accept("T01", "impl", self.base)
        self.refused("apply", "01", text="passed gate")
        self.commit()  # the worktree moved past the accepted commit
        self.refused(*self.gate(), text="not the task's commit")

    def test_failing_gate_blocks_apply(self):
        self.ok("call", "01", "T01", "impl")
        self.result("T01")
        self.decide("REVIEWED T01: accepted — fine")
        sha = self.commit("broken.txt")
        self.ok("accept", "01", "T01", "--commit", sha, "--from", self.base)
        self.ok(*self.gate())
        self.assertEqual(self.stage(), "gate-failed")
        self.refused("apply", "01", text="passed gate")
        self.refused("call", "01", "T02", "review", text="after the change is applied")

    def test_protected_path_needs_allow(self):
        self.ok("call", "01", "T01", "impl")
        self.result("T01")
        self.decide("REVIEWED T01: accepted — fine")
        sha = self.commit("ci.yml")
        self.ok("accept", "01", "T01", "--commit", sha, "--from", self.base)
        self.ok(*self.gate(), "--allow", "ci.yml")
        self.assertEqual(self.stage(), "gated")

    def test_incomplete_results_need_a_decision(self):
        self.to_applied()
        self.review("T02", "PARTIAL")
        self.refused("reviewed", "01", text="not COMPLETE")
        self.decide("INCOMPLETE T02: accepted")
        self.refused("reviewed", "01", text="not COMPLETE")  # a decision without a reason does not count
        self.decide("INCOMPLETE T02: accepted — the UI part has no reviewer; reported as untested")
        self.ok("reviewed", "01")

    def test_fix_rounds_limit_and_feedback(self):
        first = self.to_applied()
        self.review("T02")
        self.ok("reviewed", "01")
        self.accept("T03", "fix", first)
        self.ok(*self.gate())
        self.ok("apply", "01")
        self.review("T04")
        self.ok("reviewed", "01")
        self.refused("call", "01", "T05", "fix", text="fix rounds")
        feedback = os.path.join(self.run_dir, "feedback-01-1.md")
        with open(feedback, "w") as f:
            f.write("Keep the old format.\n")
        self.ok("feedback", "01", feedback)
        self.ok("call", "01", "T05", "fix")

    def test_test_results_do_not_move_the_stage(self):
        self.accept("T01", "test", self.base)
        self.assertEqual(self.stage(), "planned")

    def test_wait_status_and_html_escaping(self):
        self.ok("add", "02", "--title", "<script>x</script>", "--risk", "high")
        self.ok("wait", "--for", "answer to question 2")
        out = self.ok("status", "--html", os.path.join(self.run_dir, "status.html"))
        self.assertIn("WAITING for the user", out)
        with open(os.path.join(self.run_dir, "status.html")) as f:
            page = f.read()
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.ok("resume")
        self.refused("resume", text="not waiting")

    def test_review_and_test_calls_must_be_independent(self):
        self.ok("call", "01", "T01", "impl")  # claude:sonnet-5.5
        self.refused("call", "01", "T02", "test", "--by", "claude:sonnet-5.5", text="may be the author")
        self.refused("call", "01", "T02", "test", "--by", "claude", text="may be the author")  # CLI default
        self.refused("call", "01", "T02", "test", "--by", "codex", "--of", "code", text="review calls only")
        self.refused("call", "01", "T02", "test", "--by", "", text="--by AGENT")
        self.ok("call", "01", "T02", "test", "--by", "claude:opus-5.6")
        self.ok("call", "01", "T03", "test", "--by", "codex")
        self.to_gated_and_applied("T01")
        self.refused("call", "01", "T04", "review", "--by", "codex", text="codex (CLI default)")  # wrote tests
        self.ok("call", "01", "T04", "review", "--by", "codex", "--of", "code")
        self.refused("call", "01", "T05", "review", "--by", "claude:opus-5.6", text="claude:opus-5.6")  # tests T02
        self.ok("call", "01", "T05", "review", "--by", "claude:haiku-5.5")

    def test_by_must_be_a_configured_entry_of_the_role(self):
        self.ok("call", "01", "T01", "impl")  # claude:sonnet-5.5
        self.refused("call", "01", "T02", "test", "--by", "claude:haiku-5.5", text="not a roles.tester entry")
        self.refused("call", "01", "T02", "test", "--by", "openrouter:qwen/qwen3", text="not a roles.tester entry")
        self.refused("call", "01", "T02", "impl", "--by", "codex", text="not a roles.implementer entry")

    def test_code_author_may_not_have_written_the_tests(self):
        self.ok("call", "01", "T01", "test", "--by", "claude:opus-5.6")  # tests before the code
        self.refused("call", "01", "T02", "impl", "--by", "claude:opus-5.6", text="tests this code")
        self.ok("call", "01", "T02", "impl", "--by", "claude:sonnet-5.5")

    def to_gated_and_applied(self, call):
        self.result(call)
        self.decide(f"REVIEWED {call}: accepted — fine")
        self.ok("accept", "01", call, "--commit", self.commit(), "--from", self.base)
        self.ok(*self.gate())
        self.ok("apply", "01")

    def test_drop_and_bad_usage(self):
        self.refused("drop", "01", text="--reason")
        self.ok("drop", "01", "--reason", "user dropped it")
        self.assertEqual(self.stage(), "dropped")
        self.assertEqual(self.state("add").returncode, 2)
        self.assertEqual(self.state("frobnicate").returncode, 2)
        self.refused("add", "1", "--title", "a", "--risk", "low", text="two or more digits")


if __name__ == "__main__":
    unittest.main()
