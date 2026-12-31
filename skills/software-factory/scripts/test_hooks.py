"""Tests for the factory's hooks (scripts/hooks/claude/, codex/) and the peer hooks in lib/secret_paths.py."""

import json
import os
import subprocess
import sys
import shutil
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
HOOKS = os.path.join(HERE, "hooks")


PEER = dict(os.environ, FACTORY_PEER="1")


def hook(script, data, *args, env=None, agent="claude"):
    res = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, agent, script), *args], input=json.dumps(data),
                         capture_output=True, text=True, env=env)
    assert res.returncode == 0, res.stderr
    return json.loads(res.stdout) if res.stdout.strip() else None


def transcript(folder, tokens):
    path = os.path.join(folder, "t.jsonl")
    with open(path, "w") as f:
        f.write(json.dumps({"type": "user", "message": {"content": "hi"}}) + "\n")
        f.write(json.dumps({"type": "assistant", "message": {"usage": {
            "input_tokens": 2, "cache_read_input_tokens": tokens - 1002, "cache_creation_input_tokens": 1000}}}) + "\n")
    return path


def project_with_run(root, stage="building", final=False):
    run = os.path.join(root, ".agent-workflow", "runs", "20270101-000000-x")
    os.makedirs(run)
    with open(os.path.join(run, "state.json"), "w") as f:
        json.dump({"kind": "feature", "tasks": {"01": {"stage": stage, "calls": {}}}}, f)
    with open(os.path.join(run, "state.md"), "w") as f:
        f.write("- summary line one\n- summary line two\n")
    if final:
        open(os.path.join(run, "final-report.md"), "w").close()
    return run


class ContextGuard(unittest.TestCase):
    INIT = "python3 scripts/factory_state.py .agent-workflow/runs/R init --base abc"

    def run_guard(self, tokens, command=INIT):
        with tempfile.TemporaryDirectory() as tmp:
            path = transcript(tmp, tokens) if tokens else os.path.join(tmp, "missing.jsonl")
            return hook("context-guard.py", {"tool_input": {"command": command}, "transcript_path": path,
                                             "cwd": tmp})

    def test_a_large_session_gets_a_note_and_is_never_refused(self):
        for tokens in (130_000, 250_000, 900_000):
            out = self.run_guard(tokens)["hookSpecificOutput"]
            self.assertNotIn("permissionDecision", out)
            self.assertIn("start this run now", out["additionalContext"])
            self.assertNotIn("/compact", out["additionalContext"])

    def test_silent_for_small_contexts_other_commands_and_unknown_sizes(self):
        self.assertIsNone(self.run_guard(110_000))
        self.assertIsNone(self.run_guard(500_000, command="python3 scripts/factory_state.py R status"))
        self.assertIsNone(self.run_guard(None))

    def test_resume_and_next_say_keep_working(self):
        for step in ("resume", "next"):
            command = f"cd /p; python3 scripts/factory_state.py .agent-workflow/runs/R {step}"
            out = self.run_guard(150_000, command=command)["hookSpecificOutput"]
            self.assertNotIn("permissionDecision", out)
            self.assertIn("keep working", out["additionalContext"])
            self.assertNotIn("/compact", out["additionalContext"])
            self.assertIsNone(self.run_guard(110_000, command=command))


class Transcript(unittest.TestCase):
    def test_reads_the_last_usage_past_long_lines_and_chunks(self):
        sys.path.insert(0, HOOKS)
        import common  # noqa: F401
        sys.path.insert(0, os.path.join(HOOKS, "claude"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("claude_guard", os.path.join(HOOKS, "claude", "context-guard.py"))
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        with tempfile.TemporaryDirectory() as tmp:
            path = transcript(tmp, 70_000)
            with open(path, "a") as f:
                f.write(json.dumps({"type": "user", "message": {"content": "x" * 3_000_000}}) + "\n")
            self.assertEqual(guard.context_tokens(path), 70_000)
            small = transcript(tmp, 5_000)
            lines = [json.loads(line) for line in common.reverse_lines(small, chunk=7) if line]
            self.assertEqual([entry["type"] for entry in lines], ["assistant", "user"])
            self.assertIsNone(guard.context_tokens(os.path.join(tmp, "none.jsonl")))
            with open(path, "a") as f:  # the newest usage lies past the scan limit: unknown, not an older value
                f.write(json.dumps({"type": "user", "message": {"content": "y" * 200}}) + "\n")
            gen = common.reverse_lines(path, limit_bytes=100, chunk=50)
            with self.assertRaises(ValueError):
                list(gen)


class RunContext(unittest.TestCase):
    def test_reports_an_open_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            project_with_run(tmp)
            out = hook("run-context.py", {"cwd": tmp})["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "SessionStart")
        self.assertIn("20270101-000000-x", out["additionalContext"])
        self.assertIn("summary line one", out["additionalContext"])

    def test_a_run_with_every_task_done_stays_open_until_its_final_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            project_with_run(tmp, stage="done")
            self.assertIsNotNone(hook("run-context.py", {"cwd": tmp}))

    def test_silent_for_finished_runs_no_runs_and_linked_runs_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(hook("run-context.py", {"cwd": tmp}))
        with tempfile.TemporaryDirectory() as outside, tempfile.TemporaryDirectory() as tmp:
            project_with_run(outside)
            os.symlink(os.path.join(outside, ".agent-workflow"), os.path.join(tmp, ".agent-workflow"))
            self.assertIsNone(hook("run-context.py", {"cwd": tmp}))
            out = hook("trim-output.py", {"cwd": tmp, "tool_use_id": "t", "tool_input": {"command": "yarn test"},
                                          "tool_response": {"stdout": "x\n" * 400, "stderr": ""}}, "lead")
            self.assertIsNone(out)
            self.assertFalse(os.path.exists(os.path.join(outside, ".agent-workflow", "runs", "20270101-000000-x",
                                                         "tmp")))
        with tempfile.TemporaryDirectory() as tmp:
            project_with_run(tmp, final=True)
            self.assertIsNone(hook("run-context.py", {"cwd": tmp}))


class TrimOutput(unittest.TestCase):
    def response(self, n):
        return {"stdout": "\n".join(f"line {i}" for i in range(1, n + 1)), "stderr": "", "interrupted": False,
                "isImage": False}

    def test_lead_cuts_long_output_and_keeps_the_full_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = project_with_run(tmp)
            out = hook("trim-output.py", {"cwd": tmp, "tool_use_id": "toolu_1", "tool_input": {"command": "yarn test"},
                                          "tool_response": self.response(400)}, "lead")
            new = out["hookSpecificOutput"]["updatedToolOutput"]
            self.assertIn("line 1\n", new["stdout"])
            self.assertIn("line 400", new["stdout"])
            self.assertNotIn("line 200\n", new["stdout"])
            self.assertFalse(new["interrupted"])
            with open(os.path.join(run, "tmp", "out-toolu_1.txt")) as f:
                self.assertIn("line 200\n", f.read())

    def test_never_cuts_reading_commands_short_output_or_without_a_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            project_with_run(tmp)
            for command in ("git diff abc def", "git -C wt show HEAD", "cat README.md", "sed -n 1,400p x",
                            "python3 scripts/factory_state.py R show T04", "cd /p; cat src/a.ts src/b.ts",
                            "cd /p && sed -n 1,300p x | nl", "cd /p; python3 x.py .claude/skills/software-factory/y",
                            "awk 'NR<400' f"):
                self.assertIsNone(hook("trim-output.py", {"cwd": tmp, "tool_input": {"command": command},
                                                          "tool_response": self.response(400)}, "lead"), command)
            self.assertIsNone(hook("trim-output.py", {"cwd": tmp, "tool_input": {"command": "yarn test"},
                                                      "tool_response": self.response(100)}, "lead"))
            self.assertIsNotNone(hook("trim-output.py", {"cwd": tmp, "tool_input": {"command": "cd /p && yarn test"},
                                                         "tool_response": self.response(400)}, "lead"))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(hook("trim-output.py", {"cwd": tmp, "tool_input": {"command": "yarn test"},
                                                      "tool_response": self.response(400)}, "lead"))

    def test_peer_keeps_failures_and_the_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, ".agent-workflow", "runs", "R", "tmp", "T03")
            os.makedirs(folder)
            response = self.response(400)
            response["stdout"] = response["stdout"].replace("line 100", "FAIL src/a.test.ts")
            env = dict(PEER, FACTORY_TMP=folder)
            out = hook("trim-output.py", {"cwd": tmp, "tool_use_id": "t", "tool_input": {"command": "yarn jest"},
                                          "tool_response": response}, "peer", env=env)
            text = out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]
            self.assertIn("FAIL src/a.test.ts", text)
            self.assertIn("line 400", text)
            self.assertNotIn("line 50\n", text)
            self.assertTrue(os.path.exists(os.path.join(folder, "out-t.txt")))
            env["FACTORY_TMP"] = tmp  # not a run's temporary folder: nothing is cut
            self.assertIsNone(hook("trim-output.py", {"cwd": tmp, "tool_input": {"command": "yarn jest"},
                                                      "tool_response": response}, "peer", env=env))


class ResultCheck(unittest.TestCase):
    def test_blocks_once_without_the_result_format(self):
        self.assertIsNone(hook("result-check.py", {"last_assistant_message": "Which?"}))  # not a peer call
        out = hook("result-check.py", {"last_assistant_message": "Which do you prefer?"}, env=PEER)
        self.assertEqual(out["decision"], "block")
        self.assertIsNone(hook("result-check.py", {"last_assistant_message": "Which?", "stop_hook_active": True},
                               env=PEER))
        self.assertIsNone(hook("result-check.py", {"last_assistant_message": "# Result: PARTIAL\n\n## Summary\nx"},
                               env=PEER))


class PeerSettings(unittest.TestCase):
    def test_claude_settings_carry_the_peer_hooks(self):
        sys.path.insert(0, os.path.join(HERE, "lib"))
        import secret_paths as sp
        read = json.loads(sp.claude_settings())
        self.assertIn("result-check.py", read["hooks"]["Stop"][0]["hooks"][0]["command"])
        self.assertNotIn("PostToolUse", read["hooks"])
        with tempfile.TemporaryDirectory() as tmp:
            write = json.loads(sp.claude_settings(tmp))
        self.assertTrue(write["hooks"]["PostToolUse"][0]["hooks"][0]["command"].endswith("trim-output.py peer"))
        for script in ("result-check.py", "trim-output.py"):
            self.assertTrue(os.path.isfile(os.path.join(HOOKS, "claude", script)))

    def test_codex_untrusted_marks_the_worktree_and_its_project(self):
        import tomllib
        sys.path.insert(0, os.path.join(HERE, "lib"))
        import secret_paths as sp
        with tempfile.TemporaryDirectory() as root:
            wt = os.path.join(root, ".agent-workflow", "worktrees", "a")
            os.makedirs(wt)
            projects = tomllib.loads("\n".join(sp.codex_untrusted(wt)))["projects"]
            self.assertEqual(projects, {os.path.realpath(wt): {"trust_level": "untrusted"},
                                        os.path.realpath(root): {"trust_level": "untrusted"}})
            self.assertEqual(len(sp.codex_untrusted(root)), 1)
        with self.assertRaises(ValueError):
            sp.codex_untrusted("/nonexistent/factory-test")

    def test_lead_hooks_do_nothing_in_a_peer_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            project_with_run(tmp)
            for agent in ("claude", "codex"):
                self.assertIsNone(hook("run-context.py", {"cwd": tmp}, env=PEER, agent=agent))
                self.assertIsNone(hook("trim-output.py", {"cwd": tmp, "tool_input": {"command": "yarn test"},
                                                          "tool_response": "x\n" * 400}, "lead", env=PEER,
                                       agent=agent))
            path = transcript(tmp, 500_000)
            self.assertIsNone(hook("context-guard.py", {"tool_input": {"command": "python3 f/factory_state.py R init"},
                                                        "transcript_path": path, "cwd": tmp}, env=PEER))


class CodexHooks(unittest.TestCase):
    def test_context_guard_reads_the_codex_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "rollout.jsonl")
            with open(path, "w") as f:
                for n in (50_000, 220_000):
                    f.write(json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": {
                        "last_token_usage": {"input_tokens": n, "cached_input_tokens": n - 10}}}}) + "\n")
                f.write(json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": None}}) + "\n")
            data = {"tool_input": {"command": "python3 x/factory_state.py R init"}, "transcript_path": path,
                    "cwd": tmp}
            out = hook("context-guard.py", data, agent="codex")["hookSpecificOutput"]
            self.assertNotIn("permissionDecision", out)
            self.assertIn("220,000", out["additionalContext"])
            data["transcript_path"] = os.path.join(tmp, "missing.jsonl")
            self.assertIsNone(hook("context-guard.py", data, agent="codex"))

    def test_trim_replaces_the_result_through_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, ".agent-workflow", "runs", "R", "tmp", "T03")
            os.makedirs(folder)
            env = dict(PEER, FACTORY_TMP=folder)
            text = "\n".join(f"line {i}" for i in range(1, 401))
            out = hook("trim-output.py", {"cwd": tmp, "tool_use_id": "c1", "tool_input": {"command": "seq 1 400"},
                                          "tool_response": text}, "peer", env=env, agent="codex")
            self.assertEqual(out["decision"], "block")
            self.assertIn("line 400", out["reason"])
            self.assertNotIn("line 50\n", out["reason"])
            self.assertTrue(os.path.exists(os.path.join(folder, "out-c1.txt")))
            self.assertIsNone(hook("trim-output.py", {"cwd": tmp, "tool_input": {"command": "git diff"},
                                                      "tool_response": text}, "peer", env=env, agent="codex"))

    def test_session_start_and_result_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            project_with_run(tmp)
            out = hook("run-context.py", {"cwd": tmp}, agent="codex")["hookSpecificOutput"]
            self.assertIn("20270101-000000-x", out["additionalContext"])
        self.assertEqual(hook("result-check.py", {"last_assistant_message": "done"}, env=PEER,
                              agent="codex")["decision"], "block")
        self.assertIsNone(hook("result-check.py", {"last_assistant_message": "done"}, agent="codex"))
        self.assertIsNone(hook("result-check.py", {"last_assistant_message": "done", "stop_hook_active": True},
                               env=PEER, agent="codex"))


class BriefAndCall(unittest.TestCase):
    CONFIG = """profile: simple
agents:
  claude: {sandbox_enforced: true, models: [opus-5.6, sonnet-5.6]}
  codex: {sandbox_enforced: true, models: []}
roles:
  lead: {agent: claude, model: opus-5.6}
  implementer: {agent: claude, model: sonnet-5.6}
  reviewer: {agent: codex}
  tester: {agent: claude, model: sonnet-5.6, subagent: true}
peer_skills:
  tester: [skills/unit-testing/SKILL.md]
"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.run = os.path.join(self.root, ".agent-workflow", "runs", "20270101-000000-x")
        os.makedirs(os.path.join(self.run, "briefs"))
        with open(os.path.join(self.root, ".agent-workflow", "factory.yml"), "w") as f:
            f.write(self.CONFIG)
        os.makedirs(os.path.join(self.root, "skills", "unit-testing"))
        with open(os.path.join(self.root, "skills", "unit-testing", "SKILL.md"), "w") as f:
            f.write("---\nname: unit-testing\n---\n# Unit testing\nWrite small tests.\n")
        with open(os.path.join(self.run, "context.md"), "w") as f:
            f.write("# Context\nA web app.\n")

    def tearDown(self):
        self.tmp.cleanup()

    def sh(self, script, *args, stdin=""):
        return subprocess.run(["bash", os.path.join(HERE, script), *args], cwd=self.root, input=stdin,
                              capture_output=True, text=True)

    def test_brief_joins_context_task_role_and_peer_skills(self):
        res = self.sh("brief.sh", self.run, "T03-test-tester-claude", "tester", stdin="Write the tests for F1.")
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(os.path.join(self.run, "briefs", "T03-test-tester-claude.md")) as f:
            text = f.read()
        order = [text.index(part) for part in ("# Tester", "Write small tests.", "A web app.", "# Your task\n",
                                               "Write the tests for F1.")]
        self.assertEqual(order, sorted(order))  # what repeats between calls comes first, the task last
        self.assertIn('# Tester', text)  # the role file
        self.assertIn("Write small tests.", text)
        self.assertNotIn("name: unit-testing", text)
        again = self.sh("brief.sh", self.run, "T03-test-tester-claude", "tester", stdin="x")
        self.assertEqual(again.returncode, 2)
        self.assertIn("never overwritten", again.stderr)

    def test_brief_and_call_refuse_bad_arguments(self):
        self.assertEqual(self.sh("brief.sh", self.run, "bad name", "tester", stdin="x").returncode, 2)
        self.assertEqual(self.sh("brief.sh", self.run, "T04-review-reviewer-codex", "lead", stdin="x").returncode, 2)
        self.assertEqual(self.sh("brief.sh", self.run, "T04-review-reviewer-codex", "reviewer").returncode, 2)
        res = self.sh("call.sh", self.run, "tester", "1", "write", self.root, "T05-test-tester-claude")
        self.assertEqual(res.returncode, 2)
        self.assertIn("is a subagent", res.stderr)
        self.assertEqual(self.sh("call.sh", self.run, "reviewer", "x", "read", self.root, "T05-r-c").returncode, 2)
        self.assertEqual(self.sh("call.sh", self.run, "reviewer", "1", "read", self.root, "../x").returncode, 2)

    def fake_runner(self):
        scripts = os.path.join(self.root, "skill-scripts")
        shutil.copytree(HERE, scripts, ignore=shutil.ignore_patterns("__pycache__", "test_*"))
        with open(os.path.join(scripts, "run-agent.sh"), "w") as f:
            f.write('#!/usr/bin/env bash\nname=$(basename "$4" .md)\n'
                    'if [ -e "$(dirname "$(dirname "$4")")/tmp/running/$name" ]; then echo "marked: yes"; fi\n'
                    'printf "# Result: COMPLETE\\n\\n## Summary\\n- ok\\n" > "$4"\necho "OK: $4 (3s)"\n')
        os.chmod(os.path.join(scripts, "run-agent.sh"), 0o755)
        shutil.copytree(os.path.join(HERE, "..", "references"), os.path.join(self.root, "references"))
        os.makedirs(os.path.join(self.run, "results"))
        return scripts

    def test_one_command_builds_the_brief_registers_and_runs_the_call(self):
        scripts = self.fake_runner()
        state = [sys.executable, os.path.join(scripts, "factory_state.py"), self.run]
        for args in (["init", "--base", "abcdef1"], ["add", "01", "--title", "Export", "--risk", "low"]):
            self.assertEqual(subprocess.run(state + args, cwd=self.root, capture_output=True).returncode, 0)

        def call(name, *extra, role="implementer", stdin="Build the export."):
            return subprocess.run(["bash", os.path.join(scripts, "call.sh"), self.run, role, "1", "write", self.root,
                                   name, *extra], cwd=self.root, capture_output=True, text=True, input=stdin)
        res = call("T01-impl-implementer-claude", "--task", "01", "impl")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("call T01 (impl) registered", res.stdout)
        with open(os.path.join(self.run, "briefs", "T01-impl-implementer-claude.md")) as f:
            self.assertIn("Build the export.", f.read())
        with open(os.path.join(self.run, "state.json")) as f:
            self.assertEqual(json.load(f)["tasks"]["01"]["by"]["T01"], ["claude", "sonnet-5.6"])
        res = call("T02-review-reviewer-codex", "--task", "01", "review", role="reviewer")  # refused: not applied yet
        self.assertEqual(res.returncode, 2)
        self.assertIn("reviews start after the change is applied", res.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.run, "briefs", "T02-review-reviewer-codex.md")))
        self.assertFalse(os.path.exists(os.path.join(self.run, "results", "T02-review-reviewer-codex.md")))
        res = call("T02-design-review-reviewer-codex", "--task", "none", "review", role="reviewer.design")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(call("T03-impl-implementer-claude", "--task", "01", "impl", stdin="").returncode, 2)

    def test_call_marks_the_running_call(self):
        scripts = self.fake_runner()
        res = subprocess.run(["bash", os.path.join(scripts, "call.sh"), self.run, "reviewer", "1", "read", self.root,
                              "T06-review-reviewer-codex"], cwd=self.root, capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("marked: yes", res.stdout)
        self.assertEqual(os.listdir(os.path.join(self.run, "tmp", "running")), [])


def pre_compact(data, env=None):
    res = subprocess.run([sys.executable, "-I", os.path.join(HOOKS, "claude", "pre-compact.py")],
                         input=json.dumps(data), capture_output=True, text=True, env=env)
    return res.returncode, res.stdout, res.stderr


class PreCompact(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.run = project_with_run(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def data(self, trigger, tokens):
        return {"trigger": trigger, "cwd": self.root, "transcript_path": transcript(self.root, tokens)}

    def mark(self, name="T05-review-reviewer-codex", age=0):
        folder = os.path.join(self.run, "tmp", "running")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        open(path, "w").close()
        if age:
            os.utime(path, (time.time() - age, time.time() - age))

    def test_without_a_running_call_it_gives_the_summary_focus(self):
        code, out, _ = pre_compact(self.data("auto", 135_000))
        self.assertEqual(code, 0)
        self.assertIn("lead of the software-factory run .agent-workflow/runs/20270101-000000-x", out)
        self.assertIn("calls running now (none)", out)

    def test_an_automatic_compaction_waits_for_a_running_call_up_to_the_ceiling(self):
        self.mark()
        code, _, err = pre_compact(self.data("auto", 135_000))
        self.assertEqual(code, 2)
        self.assertIn("T05-review-reviewer-codex is running", err)
        code, out, _ = pre_compact(self.data("auto", 230_000))
        self.assertEqual(code, 0)
        self.assertIn("(T05-review-reviewer-codex)", out)
        self.assertEqual(pre_compact(self.data("manual", 135_000))[0], 0)

    def test_stale_markers_unknown_sizes_peers_and_no_run_never_wait(self):
        self.mark(age=5 * 3600)
        self.assertEqual(pre_compact(self.data("auto", 135_000))[0], 0)
        self.mark("T07-impl-implementer-claude")
        self.assertEqual(pre_compact({"trigger": "auto", "cwd": self.root})[0], 0)
        self.assertEqual(pre_compact(self.data("auto", 135_000), env=PEER), (0, "", ""))
        with tempfile.TemporaryDirectory() as other:
            self.assertEqual(pre_compact({"trigger": "auto", "cwd": other,
                                          "transcript_path": transcript(other, 135_000)}), (0, "", ""))

    def test_session_start_after_a_compaction_says_what_to_re_read(self):
        self.mark()
        text = hook("run-context.py", {"cwd": self.root, "source": "compact"})["hookSpecificOutput"][
            "additionalContext"]
        self.assertIn("just compacted", text)
        self.assertIn("Calls still running: T05-review-reviewer-codex", text)
        text = hook("run-context.py", {"cwd": self.root, "source": "clear"})["hookSpecificOutput"][
            "additionalContext"]
        self.assertNotIn("just compacted", text)


if __name__ == "__main__":
    unittest.main()
