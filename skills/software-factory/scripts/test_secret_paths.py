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
