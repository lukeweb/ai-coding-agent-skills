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

    def test_repeated_warnings_are_collapsed(self):
        self.write_config("checks: ['for i in 1 2 3; do echo \"warning: workspaces\"; done; echo \"warning: other\"']\n")
        self.assertEqual(self.gate().returncode, 0)
        text = self.report()
        self.assertIn("warning: workspaces (x3)", text)
        self.assertEqual(text.split("## Warnings of check 1")[1].count("warning: workspaces"), 1)
        self.assertIn("4 lines, 2 different", text)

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
        res = self.state(*self.gate())
        self.assertEqual(res.returncode, 3, res.stdout + res.stderr)
        self.assertEqual(self.stage(), "gate-failed")
        self.refused("apply", "01", text="passed gate")
        self.refused(*self.gate(), text="needs --reason")
        self.refused("call", "01", "T02", "review", text="after the change is applied")

    def test_protected_path_needs_allow(self):
        self.ok("call", "01", "T01", "impl")
        self.result("T01")
        self.decide("REVIEWED T01: accepted — fine")
        sha = self.commit("ci.yml")
        self.ok("accept", "01", "T01", "--commit", sha, "--from", self.base)
        self.ok(*self.gate(), "--allow", "ci.yml")
        self.assertEqual(self.stage(), "gated")

    def test_every_allow_counts_and_a_wrong_failure_can_be_gated_again(self):
        self.ok("call", "01", "T01", "impl")
        self.result("T01")
        self.decide("REVIEWED T01: accepted — fine")
        self.commit("ci.yml")
        sha = self.commit("ci2.yml")
        self.ok("accept", "01", "T01", "--commit", sha, "--from", self.base)
        cfg = self.config + ".two"
        with open(self.config) as src, open(cfg, "w") as f:
            f.write(src.read().replace("protected_paths: ['ci.yml']", "protected_paths: ['ci.yml', 'ci2.yml']"))
        gate = ("gate", "01", self.repo, "--config", cfg)
        self.assertEqual(self.state(*gate, "--allow", "ci.yml").returncode, 3)
        self.assertEqual(self.stage(), "gate-failed")
        self.ok(*gate, "--allow", "ci.yml", "--allow", "ci2.yml", "--reason", "both files are in the approved scope")
        self.assertEqual(self.stage(), "gated")
        gates = os.path.join(self.run_dir, "gates")
        self.assertEqual(sorted(os.listdir(gates)), ["01-r0-b.md", "01-r0.md"])
        with open(os.path.join(self.run_dir, "state.json")) as f:
            task = json.load(f)["tasks"]["01"]
        history = task["history"]
        self.assertIn("(allowed ci.yml, ci2.yml) again: both files", history[-1])
        self.assertEqual(task["rounds"], 0)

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

    def test_a_rejected_after_test_no_longer_blocks_reviewed(self):
        self.to_applied()
        self.ok("call", "01", "T11", "test")
        self.result("T11", "PARTIAL")
        self.decide("REVIEWED T11: rejected — wrong fixture")
        self.ok("reject", "01", "T11")
        self.ok("call", "01", "T15", "test")
        self.result("T15")
        self.review("T16")
        self.ok("reviewed", "01")
        self.assertEqual(self.stage(), "reviewed")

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

    def test_the_same_entry_may_test_and_review_in_separate_calls(self):
        self.ok("call", "01", "T01", "impl")  # claude:sonnet-5.5
        self.refused("call", "01", "T02", "test", "--by", "", text="--by AGENT")
        self.ok("call", "01", "T02", "test", "--by", "claude:sonnet-5.5")
        self.to_gated_and_applied("T01")
        self.ok("call", "01", "T03", "review", "--by", "claude:sonnet-5.5")
        with open(os.path.join(self.run_dir, "state.json")) as f:
            self.assertEqual(json.load(f)["tasks"]["01"]["by"]["T03"], ["claude", "sonnet-5.5"])

    def test_by_must_be_a_configured_entry_of_the_role(self):
        self.ok("call", "01", "T01", "impl")  # claude:sonnet-5.5
        self.refused("call", "01", "T02", "test", "--by", "claude:haiku-5.5", text="not a roles.tester entry")
        self.refused("call", "01", "T02", "test", "--by", "openrouter:qwen/qwen3", text="not a roles.tester entry")
        self.refused("call", "01", "T02", "impl", "--by", "codex", text="not a roles.implementer entry")

    def test_a_tester_entry_may_fix_its_tests(self):
        self.to_applied()
        self.review("T02")
        self.ok("reviewed", "01")
        self.refused("call", "01", "T03", "fix", "--by", "claude:haiku-5.5",
                     text="not a roles.implementer or roles.tester entry")
        self.ok("call", "01", "T03", "fix", "--by", "codex")  # codex is only a tester here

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


    def test_next_gives_the_first_free_call_id(self):
        self.assertEqual(self.ok("next").strip(), "T01")
        os.makedirs(os.path.join(self.run_dir, "briefs"), exist_ok=True)
        open(os.path.join(self.run_dir, "briefs", "T07-review-reviewer-codex.md"), "w").close()
        self.result("T03")
        self.assertEqual(self.ok("next").strip(), "T08")
        self.ok("call", "01", "T12", "impl")
        self.assertEqual(self.ok("next").strip(), "T13")

    def test_show_prints_the_status_summary_and_findings_only(self):
        with open(os.path.join(self.run_dir, "results", "T04-review-reviewer-codex.md"), "w") as f:
            f.write("# Result: COMPLETE\n\n## Summary\nfine\n\n## Findings\n### [F01] Low — a.py:1\nx\n\n"
                    "## Verification\nlong text\n")
        out = self.ok("show", "T04")
        self.assertIn("# Result: COMPLETE", out)
        self.assertIn("## Summary\nfine", out)
        self.assertIn("[F01] Low", out)
        self.assertNotIn("long text", out)
        self.refused("show", "T05", text="0 results for T05")
        self.refused("show", "x", text="not a call id")
        results = os.path.join(self.run_dir, "results")
        os.rename(results, results + "-real")
        os.symlink(results + "-real", results)
        self.refused("show", "T04", text="RUN/results is a symlink")

    def test_usage_sums_the_calls_per_agent_and_model(self):
        self.assertIn("no usage recorded", self.ok("usage"))
        records = {"T01-review-reviewer-claude": (["claude-opus-5-6"], 0.5), "T02-review-reviewer-claude":
                   (["claude-opus-5-6"], 0.25), "T03-impl-implementer-claude": (["claude-sonnet-5-5"], None)}
        for name, (models, cost) in records.items():
            with open(os.path.join(self.run_dir, "results", name + ".usage.json"), "w") as f:
                json.dump({"input_tokens": 10, "output_tokens": 5, "cache_creation_input_tokens": 100,
                           "cache_read_input_tokens": 1000, "cost_usd": cost, "models": models}, f)
        out = self.ok("usage")
        self.assertIn("claude claude-opus-5-6: 2 calls, input 20, output 10, cache write 200, cache read 2000, $0.75",
                      out)
        self.assertIn("claude claude-sonnet-5-5: 1 calls", out)
        self.assertIn("(1 without a cost)", out)
        self.assertIn("total $0.75 for priced calls (1 without a cost)", out)
        self.assertIn("usage: 3 calls with a report, $0.75 for priced calls (1 without a cost)", self.ok("status"))

    def test_usage_per_kind_of_call_and_role(self):
        for name in ("T01-design-review-reviewer-claude", "T02-design-review-reviewer-claude", "T03-fix-tester-codex"):
            with open(os.path.join(self.run_dir, "results", name + ".usage.json"), "w") as f:
                json.dump({"input_tokens": 10, "output_tokens": 5, "cost_usd": 0.5, "models": ["m"]}, f)
        roles = self.ok("usage").split("per kind of call and role:\n")[1]
        self.assertIn("design-review-reviewer: 2 calls, input 20, output 10, cache write 0, cache read 0, $1.00", roles)
        self.assertIn("fix-tester: 1 calls", roles)
        self.assertEqual(roles.count("total "), 1)

    def test_the_final_review_belongs_to_the_run(self):
        by = ("--by", "claude:opus-5.6")
        self.refused("call", "final", "T05", "review", *by, text="every task is done or dropped")
        self.to_applied()
        self.review("T02")
        self.ok("reviewed", "01")
        self.ok("done", "01")
        self.refused("call", "final", "T05", "test", "--by", "codex", text="only review calls")
        self.refused("call", "final", "T02", "review", *by, text="registered already")
        self.assertIn("final review: call T05", self.ok("call", "final", "T05", "review", *by))
        self.refused("call", "final", "T05", "review", *by, text="registered already")
        self.assertIn("final review T05 by claude:opus-5.6: no result yet", self.ok("status"))
        self.result("T05", "PARTIAL")
        self.assertIn("final review T05 by claude:opus-5.6: PARTIAL", self.ok("status"))
        self.assertEqual(self.ok("next").strip(), "T06")

    def test_refusals_name_the_accepted_values(self):
        self.refused("call", "01", "T01", "code-review", "--by", "codex", text="kind is one of impl, test, fix, review")
        self.refused("call", "01", "T01", "impl", "--by", "claude:claude-opus-5-6",
                     text="short names used there: claude:opus-5.6, claude:sonnet-5.5")

    def test_usage_without_any_cost_says_so(self):
        with open(os.path.join(self.run_dir, "results", "T01-review-reviewer-codex.usage.json"), "w") as f:
            json.dump({"input_tokens": 10, "output_tokens": 5, "cost_usd": None, "models": ["gpt-6-luna"]}, f)
        out = self.ok("usage")
        self.assertIn("codex gpt-6-luna: 1 calls, input 10, output 5, cache write 0, cache read 0, cost n/a", out)
        self.assertIn("total cost n/a", out)
        self.assertNotIn("$0.00", out)

    def test_spec_and_analysis_runs_have_no_tasks(self):
        for kind in ("spec", "analysis"):
            run_dir = os.path.join(self.tmp.name, kind)
            os.makedirs(run_dir)
            res = sh(run_dir, sys.executable, STATE, run_dir, "init", "--base", self.base, "--kind", kind,
                     "--config", self.config)
            self.assertEqual(res.returncode, 0, res.stderr)
            res = sh(run_dir, sys.executable, STATE, run_dir, "add", "01", "--title", "x", "--risk", "low")
            self.assertEqual(res.returncode, 1)
            self.assertIn(f"a {kind} run writes specs only", res.stderr)
        res = sh(self.run_dir, sys.executable, STATE, os.path.join(self.tmp.name, "other"), "init", "--base",
                 self.base, "--kind", "plan", "--config", self.config)
        self.assertIn("--kind is feature, spec or analysis", res.stderr)


class CodexStream(unittest.TestCase):
    def test_saves_summed_usage_and_prints_messages(self):
        events = [{"type": "thread.started"},
                  {"type": "item.completed", "item": {"type": "agent_message", "text": "hello"}},
                  {"type": "turn.completed", "usage": {"input_tokens": 1000, "cached_input_tokens": 800,
                                                       "output_tokens": 20, "reasoning_output_tokens": 5}},
                  {"type": "turn.completed", "usage": {"input_tokens": 500, "cached_input_tokens": 0,
                                                       "output_tokens": 10}}]
        with tempfile.TemporaryDirectory() as tmp:
            result = os.path.join(tmp, "T01-review-reviewer-codex.md")
            res = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "lib", "codex-stream.py"), result,
                                  "gpt-6-luna"], input="\n".join(json.dumps(e) for e in events),
                                 capture_output=True, text=True)
            usage = json.load(open(os.path.join(tmp, "T01-review-reviewer-codex.usage.json")))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("hello", res.stdout)
        self.assertEqual((usage["total_input_tokens"], usage["input_tokens"], usage["cache_read_input_tokens"],
                          usage["output_tokens"], usage["reasoning_output_tokens"], usage["turns"]),
                         (1500, 700, 800, 30, 5, 2))
        self.assertEqual(usage["models"], ["gpt-6-luna"])
        self.assertIsNone(usage["cost_usd"])


class ClaudeStream(unittest.TestCase):
    def run_filter(self, events):
        with tempfile.TemporaryDirectory() as tmp:
            result = os.path.join(tmp, "T01-review-reviewer-claude.md")
            res = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "lib", "claude-stream.py"), result],
                                 input="\n".join(json.dumps(e) for e in events), capture_output=True, text=True)
            usage = os.path.join(tmp, "T01-review-reviewer-claude.usage.json")
            text = open(result).read() if os.path.exists(result) else None
            return res, text, json.load(open(usage)) if os.path.exists(usage) else None

    FINAL = {"type": "result", "subtype": "success", "is_error": False, "result": "# Result: COMPLETE\n",
             "duration_ms": 4200, "num_turns": 3, "total_cost_usd": 0.1234567,
             "usage": {"input_tokens": 7, "output_tokens": 50, "cache_creation_input_tokens": 900,
                       "cache_read_input_tokens": 3000,
                       "cache_creation": {"ephemeral_5m_input_tokens": 900, "ephemeral_1h_input_tokens": 0}},
             "modelUsage": {"claude-haiku-5-5": {"costUSD": 0.12}}}

    def test_saves_the_answer_and_the_usage_numbers(self):
        res, text, usage = self.run_filter([{"type": "system", "subtype": "init"}, self.FINAL])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(text, "# Result: COMPLETE\n")
        self.assertEqual(usage, {"input_tokens": 7, "output_tokens": 50, "cache_creation_input_tokens": 900,
                                 "cache_read_input_tokens": 3000, "ephemeral_5m_input_tokens": 900,
                                 "ephemeral_1h_input_tokens": 0, "cost_usd": 0.123457,
                                 "models": ["claude-haiku-5-5"], "seconds": 4, "turns": 3, "denied": 0})

    def test_counts_denied_commands_without_their_text(self):
        final = dict(self.FINAL, permission_denials=[{"tool_name": "Bash", "tool_input": {"command": "x" * 10001}}])
        res, text, usage = self.run_filter([final])
        self.assertEqual(usage["denied"], 1)
        self.assertNotIn("xxxx", json.dumps(usage))

    def test_a_failed_call_keeps_its_usage_but_no_answer(self):
        res, text, usage = self.run_filter([dict(self.FINAL, subtype="error_max_turns", is_error=True)])
        self.assertEqual(res.returncode, 1)
        self.assertIsNone(text)
        self.assertEqual(usage["output_tokens"], 50)
        self.assertNotIn("result", usage)


if __name__ == "__main__":
    unittest.main()
