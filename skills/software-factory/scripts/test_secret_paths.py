"""Tests for lib/secret_paths.py and the Antigravity settings check."""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest

LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")
spec = importlib.util.spec_from_file_location("secret_paths", os.path.join(LIB, "secret_paths.py"))
sp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sp)


class SecretPaths(unittest.TestCase):
    def test_claude_settings_deny_project_and_home(self):
        deny = json.loads(sp.claude_settings())["permissions"]["deny"]
        self.assertIn("Read(**/.env)", deny)
        self.assertIn("Read(~/.ssh/**)", deny)
        self.assertNotIn("Read(**/.env.example)", deny)

    def test_claude_write_settings_confine_edits_and_shell(self):
        with tempfile.TemporaryDirectory() as project:
            wt = os.path.join(project, ".agent-workflow", "worktrees", "feat-x")
            os.makedirs(os.path.join(wt, "config"))
            for name in ("config/.env", "config/.env.example", "server.pem"):
                open(os.path.join(wt, name), "w").close()
            real = os.path.realpath(wt)
            s = json.loads(sp.claude_settings(wt))
            self.assertEqual(s["permissions"]["allow"], [f"Edit(/{real}/**)"])
            self.assertIn("Read(**/.env)", s["permissions"]["deny"])
            self.assertIn("WebFetch", s["permissions"]["deny"])
            box = s["sandbox"]
            self.assertTrue(box["enabled"] and box["failIfUnavailable"] and box["autoAllowBashIfSandboxed"])
            self.assertFalse(box["allowUnsandboxedCommands"])
            self.assertEqual(box["excludedCommands"], [])
            self.assertEqual(box["network"]["allowedDomains"], [])
            self.assertIn(os.path.realpath(project), box["filesystem"]["denyRead"])
            self.assertEqual(box["filesystem"]["allowRead"],
                             [real, os.path.join(os.path.realpath(project), ".git")])
            self.assertIn("~/.ssh", box["filesystem"]["denyRead"])
            self.assertIn(os.path.join(real, "config", ".env"), box["filesystem"]["denyRead"])
            self.assertIn(os.path.join(real, "server.pem"), box["filesystem"]["denyRead"])
            self.assertNotIn(os.path.join(real, "config", ".env.example"), box["filesystem"]["denyRead"])

    def test_a_write_call_may_also_write_its_temporary_folder(self):
        with tempfile.TemporaryDirectory() as project:
            wt = os.path.join(project, ".agent-workflow", "worktrees", "feat-x")
            tmp = os.path.join(project, ".agent-workflow", "runs", "20270101-000000-x", "tmp", "T03")
            os.makedirs(wt)
            os.makedirs(tmp)
            real, rtmp = os.path.realpath(wt), os.path.realpath(tmp)
            s = json.loads(sp.claude_settings(wt, tmp))
            self.assertEqual(s["permissions"]["allow"], [f"Edit(/{real}/**)", f"Edit(/{rtmp}/**)"])
            self.assertEqual(s["sandbox"]["filesystem"]["allowWrite"], [rtmp])
            self.assertIn(rtmp, s["sandbox"]["filesystem"]["allowRead"])
            table = tomllib.loads(sp.codex_config("write", wt, tmp)[1].split("=", 1)[1].join(["x=", ""]))
            fs = table["x"]["factory"]["filesystem"]
            self.assertEqual(fs[rtmp], "write")
            self.assertEqual(fs[":root"], "read")
            # read mode never gets a writable folder
            table = tomllib.loads(sp.codex_config("read", wt, tmp)[1].split("=", 1)[1].join(["x=", ""]))
            self.assertNotIn(rtmp, table["x"]["factory"]["filesystem"])
            # only a folder in the project's runs/ is accepted
            for bad in (project, wt, os.path.dirname(project)):
                with self.assertRaises(ValueError):
                    sp.claude_settings(wt, bad)
                with self.assertRaises(ValueError):
                    sp.codex_config("write", wt, bad)

    def test_claude_write_settings_need_a_directory(self):
        with self.assertRaises(ValueError):
            sp.claude_settings("/nonexistent/factory-test")

    def test_codex_config_is_toml_and_mode_specific(self):
        for mode in ("read", "write"):
            lines = sp.codex_config(mode)
            self.assertEqual(lines[0], 'default_permissions="factory"')
            fs = tomllib.loads("\n".join(lines))["permissions"]["factory"]["filesystem"]
            self.assertEqual(fs[":workspace_roots"]["."], mode)
            self.assertEqual(fs[":workspace_roots"]["**/.env"], "deny")
            self.assertEqual(fs["/proc"], "deny")
            self.assertEqual(fs["~/.codex/auth.json"], "deny")
        with self.assertRaises(KeyError):
            sp.codex_config("admin")

    def test_codex_config_denies_project_secrets_from_a_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = os.path.realpath(tmp)
            wt = os.path.join(project, ".agent-workflow", "worktrees", "feat-x")
            other = os.path.join(project, ".agent-workflow", "worktrees", "feat-y")
            for d in (wt, other, os.path.join(project, "app")):
                os.makedirs(d)
            for f in (".env", "app/.env.local", ".agent-workflow/worktrees/feat-x/deep/a/b/c/d/e/f/key.pem",
                      ".agent-workflow/worktrees/feat-y/.env", ".env.example"):
                path = os.path.join(project, f)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                open(path, "w").close()
            fs = tomllib.loads("\n".join(sp.codex_config("write", wt)))["permissions"]["factory"]["filesystem"]
            denied = {k for k, v in fs.items() if v == "deny" and k.startswith("/")}
            for f in (".env", "app/.env.local", ".agent-workflow/factory.secrets.yml",
                      ".agent-workflow/worktrees/feat-x/deep/a/b/c/d/e/f/key.pem", ".agent-workflow/worktrees/feat-y/.env"):
                self.assertIn(os.path.join(project, f), denied, f)
            self.assertNotIn(os.path.join(project, ".env.example"), denied)
            self.assertNotIn(project, denied)  # Codex must still read the parents' AGENTS.md
            self.assertEqual(fs[":workspace_roots"]["."], "write")
            plain = tomllib.loads("\n".join(sp.codex_config("read", os.path.join(project, "app"))))
            self.assertIn(os.path.join(project, "app", ".env.local"), plain["permissions"]["factory"]["filesystem"])
        with self.assertRaises(ValueError):
            sp.codex_config("read", "/nonexistent/factory-test")

    def test_is_secret(self):
        for path in (".env", "app/.env", ".env.local", "config/.env.production.local", "certs/server.pem",
                     "id_ed25519", ".envrc", "deploy/credentials.json"):
            self.assertTrue(sp.is_secret(path), path)
        for path in (".env.example", ".env.sample", "id_ed25519.pub", "src/env.ts", "README.md", "keys.md"):
            self.assertFalse(sp.is_secret(path), path)


class AntigravitySettings(unittest.TestCase):
    def check(self, deny):
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump({"permissions": {"deny": deny}}, f)
        try:
            return subprocess.run([sys.executable, "-I", os.path.join(LIB, "antigravity.py"), "check-settings", f.name],
                                  capture_output=True, text=True).returncode
        finally:
            os.unlink(f.name)

    def test_requires_write_and_secret_rules(self):
        base = ["command(*)", "write_file(*)", "mcp(*)"]
        self.assertEqual(self.check(base[:2]), 3)
        self.assertEqual(self.check(base), 3)
        self.assertEqual(self.check(base + sp.agy_deny()), 0)


if __name__ == "__main__":
    unittest.main()
