"""Tests for lib/provider_key.py and lib/api_call.py, with a fake key and a local mock provider."""

import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest

LIB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib")
FAKE = "fake-test-key-123"


def write_secrets(directory, body=None, mode=0o600):
    path = os.path.join(directory, "factory.secrets.yml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(body if body is not None else f'providers:\n  openrouter:\n    api_key: "{FAKE}"\n')
    os.chmod(path, mode)
    return path


def run(*args):
    return subprocess.run([sys.executable, "-I", *args], capture_output=True, text=True, timeout=30)


class ProviderKey(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def check(self, path, provider="openrouter"):
        return run(os.path.join(LIB, "provider_key.py"), "check", path, provider)

    def test_private_file_with_key_passes(self):
        r = self.check(write_secrets(self.dir.name))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(FAKE, r.stdout + r.stderr)

    def test_rejections_never_show_the_key(self):
        cases = {
            "readable by others": write_secrets(self.dir.name, mode=0o644),
            "missing provider": write_secrets(self.dir.name, f'providers:\n  other:\n    api_key: "{FAKE}"\n'),
            "placeholder": write_secrets(self.dir.name, 'providers:\n  openrouter:\n    api_key: "<your-key>"\n'),
            "broken YAML": write_secrets(self.dir.name, f'providers: [\n  api_key: "{FAKE}"\n'),
        }
        for name, path in cases.items():
            r = self.check(path)
            self.assertEqual(r.returncode, 3, name)
            self.assertNotIn(FAKE, r.stdout + r.stderr, name)
        self.assertEqual(self.check(os.path.join(self.dir.name, "missing.yml")).returncode, 3)

    def test_symlink_is_rejected(self):
        target = write_secrets(self.dir.name)
        link = os.path.join(self.dir.name, "link.yml")
        os.symlink(target, link)
        self.assertEqual(self.check(link).returncode, 3)

    def test_exec_passes_key_only_in_the_environment(self):
        path = write_secrets(self.dir.name)
        probe = ("import os,sys; print('KEY_OK' if os.environ.get('FACTORY_PROVIDER_API_KEY') == %r else 'KEY_BAD');"
                 "print(sys.argv)") % FAKE
        r = run(os.path.join(LIB, "provider_key.py"), "exec", path, "openrouter", "FACTORY_PROVIDER_API_KEY", "--",
                sys.executable, "-c", probe)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("KEY_OK", r.stdout)
        self.assertNotIn(FAKE, r.stdout + r.stderr)  # not in argv and not printed

    def test_exec_rejects_bad_names(self):
        path = write_secrets(self.dir.name)
        r = run(os.path.join(LIB, "provider_key.py"), "exec", path, "Open Router", "KEY", "--", "true")
        self.assertEqual(r.returncode, 3)
        r = run(os.path.join(LIB, "provider_key.py"), "exec", path, "openrouter", "bad-name", "--", "true")
        self.assertEqual(r.returncode, 3)


class MockProvider(http.server.BaseHTTPRequestHandler):
    reply = (200, {"choices": [{"message": {"content": "# Result: COMPLETE\n\n## Summary\nok"}}]})
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        MockProvider.seen.append((self.path, self.headers.get("Authorization") == f"Bearer {FAKE}", body.get("model")))
        status, payload = MockProvider.reply
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class ApiCall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), MockProvider)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/api/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.secrets = write_secrets(self.dir.name)
        self.brief = os.path.join(self.dir.name, "brief.md")
        with open(self.brief, "w") as f:
            f.write("# Task\nreply\n")
        self.result = os.path.join(self.dir.name, "result.md")
        MockProvider.seen = []

    def call(self):
        return run(os.path.join(LIB, "api_call.py"), self.secrets, "openrouter", self.base, "qwen/qwen3-coder",
                   self.brief, self.result)

    def test_success_writes_result_and_sends_key_in_header(self):
        MockProvider.reply = (200, {"choices": [{"message": {"content": "# Result: COMPLETE\n\n## Summary\nok"}}]})
        r = self.call()
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.result) as f:
            self.assertTrue(f.read().startswith("# Result: COMPLETE"))
        self.assertEqual(MockProvider.seen, [("/api/v1/chat/completions", True, "qwen/qwen3-coder")])
        self.assertNotIn(FAKE, r.stdout + r.stderr)

    def test_answer_echoing_the_key_is_redacted(self):
        MockProvider.reply = (200, {"choices": [{"message": {"content": f"# Result: COMPLETE\n\n## Summary\n{FAKE}"}}]})
        r = self.call()
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.result) as f:
            text = f.read()
        self.assertNotIn(FAKE, text + r.stdout + r.stderr)
        self.assertIn("[secret]", text)

    def test_errors_write_no_result_and_hide_the_key(self):
        for reply in ((401, {"error": {"message": "bad key"}}), (401, {"error": {"message": f"invalid key {FAKE}"}}),
                      (200, {"choices": []}),
                      (200, {"choices": [{"message": {"content": "  "}}]})):
            MockProvider.reply = reply
            r = self.call()
            self.assertEqual(r.returncode, 1, reply)
            self.assertFalse(os.path.exists(self.result), reply)
            self.assertNotIn(FAKE, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
