"""Tests for factory_config.py. Run: python3 -m unittest discover -s scripts -p 'test_*.py'"""

import copy
import os
import subprocess
import sys
import tempfile
import unittest

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import factory_config as fc  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))

BASE = {
    "profile": "simple",
    "transport": "background",
    "agents": {
        "claude": {"sandbox_enforced": True, "models": ["opus-5.6", "sonnet-5.5"]},
        "codex": {"sandbox_enforced": True, "models": []},
        "antigravity": {"sandbox_enforced": True, "models": ["hydrogen-high"]},
    },
    "roles": {
        "lead": {"agent": "claude", "model": "opus-5.6"},
        "implementer": {"agent": "claude", "model": "sonnet-5.5"},
        "reviewer": {"agent": "codex", "model": None},
    },
}


def config(**changes):
    data = copy.deepcopy(BASE)
    for path, value in changes.items():
        node = data
        keys = path.split("__")
        for key in keys[:-1]:
            node = node[key]
        if value is DELETE:
            del node[keys[-1]]
        else:
            node[keys[-1]] = value
    return fc.Config(data)


DELETE = object()


class Valid(unittest.TestCase):
    def test_base_is_valid(self):
        cfg = config()
        self.assertEqual(cfg.errors, [])

    def test_example_file_is_valid(self):
        import yaml
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "..", "assets", "factory.example.yml"), encoding="utf-8") as f:
            cfg = fc.Config(yaml.safe_load(f))
        self.assertEqual(cfg.errors, [])

    def test_empty_model_forms_pass_no_model(self):
        for empty in (None, ""):
            cfg = config(roles__reviewer={"agent": "codex", "model": empty})
            self.assertEqual(cfg.resolve("reviewer", 1)[:5], ("codex", "", False, "background", 900))
        cfg = config(roles__reviewer={"agent": "codex"})
        self.assertEqual(cfg.resolve("reviewer", 1)[1], "")

    def test_short_name_resolves_to_cli_id(self):
        cfg = config(roles__reviewer={"agent": "antigravity", "model": "hydrogen-high"})
        self.assertEqual(cfg.resolve("reviewer", 1)[:4], ("antigravity", "gemini-4-hydrogen-high", False, "background"))

    def test_context_limits(self):
        limits = config().limits
        self.assertEqual((limits["context_warn"], limits["context_compact"]), (120000, 170000))
        self.assertNotIn("context_block", limits)
        self.assertEqual(config(limits={"context_warn": 40000, "context_compact": 90000}).errors, [])
        bad = config(limits={"context_warn": 90000, "context_compact": 80000})
        self.assertTrue(any("context_compact must not be below" in e for e in bad.errors), bad.errors)

    def test_an_old_context_block_only_warns(self):
        cfg = config(limits={"context_block": 100000})
        self.assertEqual(cfg.errors, [])
        self.assertTrue(any("context_block is no longer used" in w for w in cfg.warnings), cfg.warnings)

    def test_effort_per_entry(self):
        cfg = config(roles__reviewer={"agent": "codex", "effort": "low"})
        self.assertEqual(cfg.errors, [])
        self.assertEqual(cfg.resolve("reviewer", 1)[5]["effort"], "low")
        self.assertEqual(config().resolve("reviewer", 1)[5]["effort"], "")
        bad = config(roles__reviewer={"agent": "codex", "effort": "huge"})
        self.assertTrue(any("effort must be one of" in e for e in bad.errors), bad.errors)
        bad = config(roles__reviewer={"agent": "antigravity", "model": "hydrogen-high", "effort": "low"})
        self.assertTrue(any("effort applies only to the codex and claude CLIs" in e for e in bad.errors), bad.errors)

    def test_codex_short_model_names(self):
        cfg = config(agents__codex__models=["luna-6"], roles__reviewer={"agent": "codex", "model": "luna-6"})
        self.assertEqual(cfg.errors, [])
        self.assertEqual(cfg.resolve("reviewer", 1)[1], "gpt-6-luna")

    def test_lists_and_split_reviewer(self):
        cfg = config(roles__reviewer={
            "code": [{"agent": "codex"}, {"agent": "antigravity", "model": "hydrogen-high"}],
            "security": {"agent": "codex"},
        })
        self.assertEqual(cfg.errors, [])
        self.assertEqual(cfg.resolve("reviewer.code", 2)[0], "antigravity")
        with self.assertRaises(KeyError):
            cfg.resolve("reviewer.code", 3)

    def test_implementer_is_required(self):
        cfg = config(roles__implementer=DELETE)
        self.assertTrue(any("the lead never implements" in e for e in cfg.errors), cfg.errors)

    def test_lead_agent_and_model_is_a_separate_agent(self):
        cfg = config(roles__implementer=[{"agent": "claude", "model": "opus-5.6"},
                                         {"agent": "claude", "model": "sonnet-5.5", "subagent": True},
                                         {"agent": "claude"}])
        self.assertEqual(cfg.errors, [])
        self.assertEqual(cfg.subagent["implementer"], [False, True, False])
        self.assertEqual(cfg.resolve("implementer", 1)[:3], ("claude", "claude-opus-5-6", False))
        self.assertEqual(cfg.resolve("implementer", 2)[:3], ("claude", "claude-sonnet-5-5", True))
        self.assertTrue(any("lead's permissions" in w for w in cfg.warnings))

    def test_claude_cli_peer_needs_sandbox_enforced(self):
        cfg = config(agents__claude={"sandbox_enforced": False, "models": ["opus-5.6", "sonnet-5.5"]})
        self.assertTrue(any("sandbox_enforced is not true" in e for e in cfg.errors), cfg.errors)

    def test_subagent_needs_no_sandbox_and_works_for_every_role(self):
        cfg = config(agents__claude={"sandbox_enforced": False, "models": ["opus-5.6", "sonnet-5.5"]},
                     roles__architect={"agent": "claude", "model": "opus-5.6", "subagent": True},
                     roles__implementer={"agent": "claude", "model": "sonnet-5.5", "subagent": True})
        self.assertEqual(cfg.errors, [])
        self.assertEqual(cfg.subagent["architect"], [True])

    def test_strengths(self):
        cfg = config(agents__claude={"sandbox_enforced": True, "models": ["opus-5.6", "sonnet-5.5"],
                                     "strengths": ["design"],
                                     "model_strengths": {"sonnet-5.5": ["small tasks"]}})
        self.assertEqual(cfg.errors, [])
        self.assertEqual(cfg.warnings, [])


EXTERNAL = {"type": "external", "engine": "codex", "provider": "openrouter",
            "base_url": "https://openrouter.ai/api/v1", "sandbox_enforced": True, "models": ["qwen/qwen3-coder"]}


class External(unittest.TestCase):
    def test_external_reviewer_resolves_engine_and_provider(self):
        cfg = config(agents__ext=dict(EXTERNAL), roles__reviewer={"agent": "ext", "model": "qwen/qwen3-coder"})
        self.assertEqual(cfg.errors, [])
        agent, model, _, transport, timeout, extra = cfg.resolve("reviewer", 1)
        self.assertEqual((agent, model), ("ext", "qwen/qwen3-coder"))
        self.assertEqual(extra, {"engine": "codex", "provider": "openrouter",
                                 "base_url": "https://openrouter.ai/api/v1", "wire_api": "responses",
                                 "effort": ""})

    def test_external_codex_can_implement_but_api_cannot(self):
        cfg = config(agents__ext=dict(EXTERNAL), roles__implementer={"agent": "ext", "model": "qwen/qwen3-coder"})
        self.assertEqual(cfg.errors, [])
        api = dict(EXTERNAL, engine="api")
        cfg = config(agents__ext=api, roles__implementer={"agent": "ext", "model": "qwen/qwen3-coder"})
        self.assertTrue(any("cannot write" in e for e in cfg.errors), cfg.errors)

    def test_external_needs_model_and_no_key_in_config(self):
        cfg = config(agents__ext=dict(EXTERNAL), roles__reviewer={"agent": "ext"})
        self.assertTrue(any("needs a model" in e for e in cfg.errors), cfg.errors)
        cfg = config(agents__ext=dict(EXTERNAL, api_key="x"))
        self.assertTrue(any("never put api_key" in e for e in cfg.errors), cfg.errors)

    def test_bad_external_fields(self):
        cfg = config(agents__ext=dict(EXTERNAL, engine="shell", base_url="http://example.com", provider="Open Router"))
        for text in ("engine must be", "base_url must be", "provider must use"):
            self.assertTrue(any(text in e for e in cfg.errors), (text, cfg.errors))

    def test_lead_cannot_be_external(self):
        cfg = config(agents__ext=dict(EXTERNAL), roles__lead={"agent": "ext", "model": "qwen/qwen3-coder"})
        self.assertTrue(any("roles.lead must be the CLI agent" in e for e in cfg.errors), cfg.errors)

    def test_missing_key_is_an_error_without_the_value(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "factory.secrets.yml")
            data = copy.deepcopy(BASE)
            data["agents"]["ext"] = dict(EXTERNAL)
            data["roles"]["reviewer"] = {"agent": "ext", "model": "qwen/qwen3-coder"}
            cfg = fc.Config(copy.deepcopy(data), path)
            self.assertTrue(any("secrets file not found" in e for e in cfg.errors), cfg.errors)
            with open(path, "w") as f:
                f.write('providers:\n  openrouter:\n    api_key: "fake-test-key-123"\n')
            os.chmod(path, 0o644)
            cfg = fc.Config(copy.deepcopy(data), path)
            self.assertTrue(any("must be private" in e for e in cfg.errors), cfg.errors)
            os.chmod(path, 0o600)
            cfg = fc.Config(copy.deepcopy(data), path)
            self.assertEqual(cfg.errors, [])
            self.assertFalse(any("fake-test-key" in m for m in cfg.errors + cfg.warnings))


class Invalid(unittest.TestCase):
    def assertError(self, cfg, text):
        self.assertTrue(any(text in e for e in cfg.errors), cfg.errors)

    def test_run_settings_defaults(self):
        cfg = config()
        self.assertEqual(cfg.errors, [])
        self.assertEqual(cfg.routing, {"low": 1, "medium": 1, "high": 1})
        self.assertEqual(cfg.delivery, "commit")
        self.assertEqual(cfg.limits["check_timeout_seconds"], 1800)
        self.assertEqual(cfg.limits["parallel_tasks"], 1)
        self.assertEqual(cfg.limits["design_rounds"], 3)
        self.assertEqual(len(cfg.always_ask), 6)
        self.assertEqual(cfg.protected_paths, [])

    def test_run_settings_values(self):
        cfg = config(review_routing={"low": 2, "high": "all"}, delivery="pr", protected_paths=["package.json"],
                     always_ask=["payments"], project={"purpose": "billing app", "users": ["admins"]},
                     dev_ports={"base": 6000})
        self.assertEqual(cfg.errors, [], cfg.errors)
        self.assertEqual(cfg.routing["low"], 2)
        self.assertEqual(cfg.always_ask, ["payments"])
        self.assertEqual(cfg.dev_ports, {"base": 6000, "step": 10})

    def test_run_settings_errors(self):
        self.assertError(config(review_routing={"low": 0}), "review_routing.low")
        self.assertError(config(review_routing={"urgent": 1}), "unknown risk")
        self.assertError(config(delivery="push"), "delivery must be one of")
        self.assertError(config(protected_paths="package.json"), "protected_paths must be a list")
        self.assertError(config(project={"users": "admins"}), "project.users")
        self.assertError(config(dev_ports={"base": 80}), "dev_ports.base")
        self.assertError(config(limits={"parallel_tasks": 0}), "parallel_tasks")
        self.assertIn("always_ask is empty", " ".join(config(always_ask=[]).warnings))

    def test_ux_reviewer_split(self):
        cfg = config(roles__reviewer={"code": {"agent": "codex"}, "ux": {"agent": "antigravity",
                                                                          "model": "hydrogen-high"}})
        self.assertEqual(cfg.errors, [], cfg.errors)
        self.assertEqual(cfg.resolve("reviewer.ux", 1)[0], "antigravity")
        self.assertEqual(cfg.resolve("reviewer.ui", 1)[0], "codex")
        # a separate instance of the implementer's own entry may review UX too
        self.assertEqual(config(roles__reviewer={"code": {"agent": "codex"}, "ux": {"agent": "claude",
                                                                                    "model": "sonnet-5.5"}}).errors, [])

    def test_model_not_in_agent_list(self):
        self.assertError(config(roles__lead={"agent": "claude", "model": "haiku-5.5"}), "not in agents.claude.models")

    def test_unknown_model_name(self):
        self.assertError(config(agents__codex={"sandbox_enforced": True, "models": ["gpt-x"]}), "unknown model")

    def test_lead_cannot_be_a_list(self):
        self.assertError(config(roles__lead=[{"agent": "claude"}]), "single entry")

    def test_reviewer_required(self):
        self.assertError(config(roles__reviewer=DELETE), "roles.reviewer is required")

    def test_split_reviewer_needs_code(self):
        self.assertError(config(roles__reviewer={"ui": {"agent": "codex"}}), "needs roles.reviewer.code")

    def test_lead_design_needs_another_agent_or_model(self):
        # the lead (claude opus-5.6) designs; claude with no model may be opus-5.6
        self.assertError(config(roles__reviewer={"agent": "claude"}), "no independent design reviewer")

    def test_peer_needs_sandbox(self):
        cfg = config(agents__codex={"sandbox_enforced": False, "models": []})
        self.assertError(cfg, "sandbox_enforced is not true")

    def test_subagent_rules(self):
        self.assertError(config(roles__implementer={"agent": "codex", "subagent": True}),
                         "a subagent must be the lead's agent")
        self.assertError(config(roles__implementer={"agent": "claude", "subagent": "yes"}),
                         "subagent must be true or false")
        self.assertError(config(roles__lead={"agent": "claude", "model": "opus-5.6", "subagent": True}),
                         "subagent applies only to")

    def test_bad_strengths(self):
        self.assertError(config(agents__codex={"sandbox_enforced": True, "strengths": "review"}),
                         "strengths must be a list of strings")
        self.assertError(config(agents__claude={"models": ["opus-5.6"], "model_strengths": {"haiku-5.5": ["x"]}}),
                         "is not in agents.claude.models")

    def test_duplicate_entry_warns(self):
        cfg = config(roles__reviewer=[{"agent": "codex"}, {"agent": "codex"}])
        self.assertTrue(any("same entry twice" in w for w in cfg.warnings))

    def test_write_peer_must_support_write(self):
        cfg = config(roles__implementer={"agent": "antigravity"})
        self.assertError(cfg, "cannot write as a peer")

    def test_architect_forms(self):
        self.assertFalse(config().architect_separate)  # no roles.architect: the lead designs
        cfg = config(roles__architect={"agent": "claude", "model": "opus-5.6"})
        self.assertEqual((cfg.errors, cfg.architect_separate), ([], True))
        cfg = config(roles__architect={"separate_agent": "auto", "auto_above_tasks": 6,
                                       "agents": [{"agent": "claude", "model": "opus-5.6"}]})
        self.assertEqual((cfg.errors, cfg.architect_separate, cfg.architect_above), ([], "auto", 6))
        self.assertEqual(cfg.entries["architect"], [("claude", "opus-5.6")])
        cfg = config(roles__architect={"separate_agent": False, "agents": [{"agent": "antigravity"}]})
        self.assertEqual((cfg.errors, cfg.architect_separate), ([], False))
        self.assertNotIn("architect", cfg.entries)  # unused entries are not checked

    def test_architect_errors(self):
        self.assertError(config(roles__architect={"separate_agent": True}), "roles.architect.agents is missing")
        for bad in ("sometimes", 1, 0):
            self.assertError(config(roles__architect={"separate_agent": bad, "agents": {"agent": "codex"}}),
                             "must be false, true or auto")
        self.assertError(config(roles__architect={"separate_agent": "auto", "auto_above_tasks": -1,
                                                  "agents": {"agent": "codex"}}), "auto_above_tasks must be")
        self.assertError(config(roles__architect={"mode": "auto", "agents": {"agent": "codex"}}),
                         "unknown key roles.architect.mode")
        self.assertError(config(architect_mode="enabled"), "architect_mode moved to roles.architect.separate_agent")
        self.assertError(config(limits={"architect_min_tasks": 4}), "moved to roles.architect.auto_above_tasks")

    def test_tester_profiles(self):
        self.assertEqual(config().errors, [])  # simple: tester optional
        self.assertError(config(profile="advanced"), "the advanced profile needs roles.tester")
        self.assertEqual(config(profile="advanced", roles__tester={"agent": "codex"}, roles__reviewer=[{"agent": "codex"}, {"agent": "antigravity", "model": "hydrogen-high"}]).errors, [])
        self.assertError(config(roles__test_author={"agent": "codex"}), "roles.test_author moved to roles.tester")

    def test_unsplit_tester_does_every_type(self):
        cfg = config(roles__tester=[{"agent": "codex"}, {"agent": "claude", "model": "opus-5.6"}],
                     roles__reviewer=[{"agent": "codex"}, {"agent": "antigravity", "model": "hydrogen-high"}])
        self.assertEqual(cfg.errors, [])
        for kind in fc.TEST_TYPES:
            self.assertEqual(cfg.tester_key(kind), "tester")
        self.assertEqual(cfg.resolve("tester.security", 2)[:2], ("claude", "claude-opus-5-6"))
        with self.assertRaises(KeyError):
            cfg.resolve("tester.fuzz", 1)

    def test_split_tester_falls_back_to_general(self):
        cfg = config(roles__tester={"general": {"agent": "codex"},
                                    "security": [{"agent": "codex"}, {"agent": "antigravity", "model": "hydrogen-high"}]})
        self.assertError(cfg, "cannot write as a peer")  # antigravity is read-only
        cfg = config(roles__tester={"general": {"agent": "codex"}, "e2e": {"agent": "claude", "model": "sonnet-5.5"},
                                    "regression": {"agent": "codex", "subagent": False}})
        self.assertEqual(cfg.errors, [], cfg.errors)  # the implementer's own entry may test as a separate instance
        cfg = config(roles__tester={"general": {"agent": "codex"}, "regression": {"agent": "codex"}},
                     roles__reviewer=[{"agent": "codex"}, {"agent": "antigravity", "model": "hydrogen-high"}])
        self.assertEqual(cfg.errors, [], cfg.errors)
        self.assertEqual(cfg.tester_key("performance"), "tester.general")
        self.assertEqual(cfg.resolve("tester.performance", 1)[0], "codex")
        self.assertEqual(cfg.resolve("tester", 1)[0], "codex")
        self.assertEqual(cfg.resolve("tester.regression", 1)[0], "codex")

    def test_split_tester_errors(self):
        self.assertError(config(roles__tester={"security": {"agent": "codex"}}), "needs roles.tester.general")
        self.assertError(config(roles__tester={"general": {"agent": "codex"}, "fuzz": {"agent": "codex"}}),
                         "unknown test type roles.tester.fuzz")

    def test_review_kinds_resolve(self):
        cfg = config(roles__reviewer={"code": {"agent": "codex"}, "ui": {"agent": "antigravity", "model": "hydrogen-high"}})
        self.assertEqual(cfg.errors, [], cfg.errors)
        for kind in ("design", "spec", "code", "security", "fix", "final"):
            self.assertEqual(cfg.resolve(f"reviewer.{kind}", 1)[0], "codex")
        self.assertEqual(cfg.resolve("reviewer.ui", 1)[0], "antigravity")
        self.assertEqual(config().resolve("reviewer.final", 1)[0], "codex")  # unsplit reviewer does every kind
        with self.assertRaises(KeyError):
            cfg.resolve("reviewer.style", 1)

    def test_code_and_tests_count_every_separate_call_as_independent(self):
        # the same entry implements, tests and reviews: each call is its own instance with a fresh context
        cfg = config(roles__tester={"agent": "claude", "model": "sonnet-5.5"},
                     roles__reviewer=[{"agent": "claude", "model": "sonnet-5.5", "subagent": True},
                                      {"agent": "codex"}])
        self.assertEqual(cfg.errors, [], cfg.errors)
        self.assertEqual(config(roles__tester={"agent": "codex"}).errors, [])  # codex tests, codex reviews

    def test_malformed_values_are_errors_not_crashes(self):
        self.assertError(config(agents__codex={"sandbox_enforced": True, "models": [["x"]]}), "is not a model name")
        self.assertError(config(roles__reviewer={"agent": ["codex"]}), "agent must be a name")
        self.assertError(config(roles__reviewer={"agent": "codex", "model": ["x"]}), "model must be a short name")

    def test_timeout_default_and_override(self):
        self.assertEqual(config().resolve("reviewer", 1)[4], 900)
        self.assertEqual(config(limits={"peer_timeout_seconds": 300}).resolve("reviewer", 1)[4], 300)
        self.assertError(config(limits={"peer_timeout_seconds": 0}), "from 1 to 86400")

    def test_designs_need_another_agent_or_model(self):
        # an architect on claude sonnet-5.5 with only that entry reviewing: not independent of its design
        self.assertError(config(roles__reviewer=[{"agent": "claude", "model": "sonnet-5.5"}],
                                roles__architect={"agent": "claude", "model": "sonnet-5.5"}),
                         "no independent design reviewer for claude sonnet-5.5")
        self.assertEqual(config(roles__reviewer=[{"agent": "claude", "model": "opus-5.6"}],
                                roles__architect={"agent": "claude", "model": "sonnet-5.5"}).errors, [])
        # the lead designs (no architect): a reviewer on the lead's model is not independent of the design
        self.assertError(config(roles__reviewer=[{"agent": "claude", "model": "opus-5.6"}],
                                roles__implementer={"agent": "codex"}),
                         "no independent design reviewer for claude opus-5.6")
        # auto: the lead or the architect may design, so both need an independent reviewer
        self.assertError(config(roles__architect={"separate_agent": "auto", "agents": [{"agent": "codex"}]},
                                roles__reviewer=[{"agent": "codex"}]),
                         "no independent design reviewer for codex")

    def test_reviewer_design_takes_design_and_spec_reviews(self):
        cfg = config(roles__reviewer={"code": {"agent": "claude", "model": "opus-5.6"},
                                      "design": [{"agent": "claude", "model": "sonnet-5.5"}]},
                     roles__architect={"agent": "codex"})
        self.assertEqual(cfg.errors, [])
        for kind in ("design", "spec"):
            self.assertEqual(cfg.resolve(f"reviewer.{kind}", 1)[:2], ("claude", "claude-sonnet-5-5"))
        self.assertEqual(cfg.resolve("reviewer.code", 1)[:2], ("claude", "claude-opus-5-6"))

    def test_design_reviews_fall_back_to_the_code_reviewer(self):
        cfg = config()
        self.assertEqual(cfg.errors, [])
        self.assertEqual(cfg.resolve("reviewer.design", 1)[0], "codex")
        cfg = config(roles__reviewer={"code": {"agent": "codex"}, "security": {"agent": "codex"}})
        self.assertEqual(cfg.resolve("reviewer.spec", 1)[0], "codex")

    def test_reviewer_design_must_be_independent_of_the_designers(self):
        # the code reviewer would be independent, but the design reviewer is the architect's own agent and model
        self.assertError(config(roles__reviewer={"code": {"agent": "claude", "model": "sonnet-5.5"},
                                                 "design": {"agent": "codex"}},
                                roles__architect={"agent": "codex"}),
                         "no independent design reviewer for codex (CLI default) in roles.reviewer.design")
        self.assertError(config(roles__reviewer={"code": {"agent": "codex"},
                                                 "design": {"agent": "codex", "subagent": True}}),
                         "a subagent must be the lead's agent")

    def test_top_level_design_reviewer_moved(self):
        self.assertError(config(roles__design_reviewer={"agent": "codex"}),
                         "roles.design_reviewer moved to roles.reviewer.design")

    def test_parallel_calls_above_one_warn_in_the_simple_profile(self):
        cfg = config(limits={"parallel_tasks": 3})
        self.assertEqual(cfg.errors, [])
        self.assertTrue(any("limits.parallel_tasks is 3, but the simple profile" in w for w in cfg.warnings),
                        cfg.warnings)
        self.assertFalse(any("parallel_tasks" in w for w in config(limits={"parallel_tasks": 1}).warnings))

    def test_validate_prints_the_limits(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "factory.yml")
            with open(path, "w") as f:
                yaml.safe_dump(dict(BASE, limits={"parallel_tasks": 2, "design_rounds": 2}), f)
            res = subprocess.run([sys.executable, os.path.join(HERE, "factory_config.py"), "validate", path],
                                 capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("limits: parallel_tasks=2, design_rounds=2, fix_rounds=2", res.stdout)
        self.assertIn("warning: limits.parallel_tasks is 2", res.stderr)

    def test_peer_skills(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                os.makedirs("skills/unit-testing")
                open("skills/unit-testing/SKILL.md", "w").close()
                cfg = config(peer_skills={"tester": ["skills/unit-testing/SKILL.md"], "implementer": ["missing.md"]})
                open(".env", "w").close()
                os.symlink(".env", "notes.md")
                os.symlink("/etc/hostname", "host.md")
                self.assertError(config(peer_skills={"tester": ["notes.md"]}), "notes.md leads to a secret file")
                self.assertError(config(peer_skills={"tester": ["host.md"]}), "host.md leads outside the project")
                # an installed skill linked from outside the project is accepted, its secret files are not
                with tempfile.TemporaryDirectory() as outside:
                    os.makedirs(os.path.join(outside, "unit-testing", "references"))
                    for name in ("SKILL.md", "references/guide.md", "references/server.pem"):
                        open(os.path.join(outside, "unit-testing", name), "w").close()
                    os.symlink(os.path.join(outside, "unit-testing"), "skills/linked")
                    linked = config(peer_skills={"tester": ["skills/linked/SKILL.md",
                                                            "skills/linked/references/guide.md"]})
                    self.assertEqual(linked.errors, [])
                    os.symlink(os.path.join(outside, "unit-testing", "references", "server.pem"), "skills/notes.md")
                    self.assertError(config(peer_skills={"tester": ["skills/notes.md"]}), "leads to a secret file")
            finally:
                os.chdir(cwd)
        self.assertEqual(cfg.errors, [])
        self.assertEqual(cfg.peer_skills["tester"], ["skills/unit-testing/SKILL.md"])
        self.assertTrue(any("peer_skills.implementer: missing.md not found" in w for w in cfg.warnings))
        self.assertError(config(peer_skills={"lead": ["a.md"]}), "unknown role peer_skills.lead")
        self.assertError(config(peer_skills={"tester": "a.md"}), "must be a list of file paths")
        self.assertError(config(peer_skills={"tester": ["../a.md"]}), "relative path inside the project")
        self.assertError(config(peer_skills={"tester": [".env"]}), ".env is a secret file")

    def test_limits_must_be_at_least_one(self):
        self.assertError(config(limits={"design_rounds": 0}), "limits.design_rounds must be at least 1")
        self.assertError(config(limits={"parallel_tasks": 0}), "limits.parallel_tasks must be at least 1")

    def test_cli_default_model_may_be_the_same(self):
        from factory_config import same_author
        self.assertTrue(same_author(("claude", None), ("claude", "opus-5.6")))
        self.assertTrue(same_author(("claude", "opus-5.6"), ("claude", "opus-5.6")))
        self.assertFalse(same_author(("claude", "sonnet-5.5"), ("claude", "opus-5.6")))
        self.assertFalse(same_author(("codex", None), ("claude", None)))
        self.assertError(config(roles__architect={"agent": "codex"}, roles__reviewer={"agent": "codex"}),
                         "no independent design reviewer for codex (CLI default)")

    def test_spec_values_and_spec_dir(self):
        self.assertEqual(config(spec="project", spec_dir="docs/specs").errors, [])
        self.assertTrue(any("spec must be" in e for e in config(spec="markdown").errors))
        for bad in ("/etc", "../specs", "docs/../../x", "~/specs"):
            self.assertTrue(any("spec_dir" in e for e in config(spec_dir=bad).errors), bad)

    def test_transport_defaults_to_background(self):
        self.assertEqual(config(transport=DELETE).transport, "background")

    def test_unknown_cli_agent(self):
        cfg = config(agents__mystery={"models": []})
        self.assertTrue(any("unknown CLI agent" in e for e in cfg.errors), cfg.errors)

    def test_bad_transport(self):
        self.assertError(config(transport="panes"), "transport must be one of")


class CheckAgents(unittest.TestCase):
    def test_entries_by_mode_skip_lead_and_subagents(self):
        import check_agents
        cfg = config(roles__implementer=[{"agent": "claude", "model": "sonnet-5.5"},
                                         {"agent": "claude", "model": "opus-5.6", "subagent": True}],
                     roles__reviewer=[{"agent": "codex"}, {"agent": "claude", "model": "sonnet-5.5"}],
                     roles__tester={"agent": "codex"})
        self.assertEqual(cfg.errors, [], cfg.errors)
        self.assertEqual(check_agents.entries(cfg, None),
                         {("claude", "sonnet-5.5"): {"read", "write"}, ("codex", None): {"read", "write"}})
        self.assertEqual(check_agents.entries(cfg, "codex"), {("codex", None): {"read", "write"}})

    def test_refuses_without_ignored_run_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            res = subprocess.run([sys.executable, os.path.join(HERE, "check_agents.py")], cwd=tmp,
                                 capture_output=True, text=True)
            self.assertEqual(res.returncode, 2)
            self.assertIn("not ignored", res.stderr)


if __name__ == "__main__":
    unittest.main()
