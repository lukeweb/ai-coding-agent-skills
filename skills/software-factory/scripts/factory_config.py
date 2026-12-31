#!/usr/bin/env python3
"""Validate .agent-workflow/factory.yml and resolve roles to agents, models and transport.

Usage:
  factory_config.py validate [CONFIG]
      Exit 0 and print a role summary when valid; exit 1 with every error otherwise.
      Warnings (unknown keys, ignored models) go to stderr and do not fail.
  factory_config.py resolve ROLE [N] [CONFIG]
      Print `agent=A model=M subagent=B transport=T timeout=S engine=E provider=P base_url=U wire_api=W effort=F short=M` for
      entry N (1-based, default 1) of ROLE. engine is cli for claude/codex/antigravity; codex or api for an external
      agent, whose key the runner reads from factory.secrets.yml next to CONFIG.
      ROLE is lead, architect, implementer, reviewer, reviewer.KIND (design, spec, code, ui, ux, security, fix, final:
      design and spec resolve to reviewer.design, ui, ux and security to their own entries if split, every other kind
      to reviewer.code), tester, or
      tester.general / .security / .regression / .performance / .e2e. A tester type without its own entries resolves
      to tester.general, and with an unsplit tester to tester.
      model is the CLI model id, or empty: then pass no MODEL and the CLI uses its own default.
      subagent is false (a separate CLI process started with run-agent.sh) or true (the lead's own subagent on
      that model). The lead never takes a role entry itself.
      timeout is limits.peer_timeout_seconds, or its default. effort is the entry's reasoning effort, or empty.
      short is the model's name in factory.yml (for `factory_state.py call --by agent:short`), or empty.
  factory_config.py peer-skills ROLE [CONFIG]
      Print the files peer_skills lists for ROLE (architect, implementer, reviewer, tester), one per line.

CONFIG defaults to .agent-workflow/factory.yml in the current directory. Needs PyYAML.
"""

import importlib.util
import os
import re
import shutil
import sys

# Short model names per agent, mapped to the id passed to the CLI. Only models the
# maintainer's subscriptions include; add a row here to allow another model.
MODELS = {
    "claude": {
        "opus-5.6": "claude-opus-5-6",
        "sonnet-5.6": "claude-sonnet-5-6",
        "sonnet-5.5": "claude-sonnet-5-5",
        "haiku-5.5": "claude-haiku-5-5",
    },
    # codex: the models `codex debug models` lists for a ChatGPT plan (free tier included); empty = the CLI default.
    "codex": {
        "luna-6": "gpt-6-luna",
        "luna-5.6": "gpt-5.6-luna",
    },
    "antigravity": {
        "helium-low": "gemini-helium-low",
        "helium-medium": "gemini-helium-medium",
        "helium-high": "gemini-helium-high",
        "helium-xhigh": "gemini-helium-xhigh",
        "hydrogen-low": "gemini-4-hydrogen-low",
        "hydrogen-medium": "gemini-4-hydrogen-medium",
        "hydrogen-high": "gemini-4-hydrogen-high",
        "hydrogen-xhigh": "gemini-4-hydrogen-xhigh",
    },
}
# Peers whose adapter supports write mode in an isolated worktree (external agents: engine codex).
WRITE_CAPABLE = {"codex", "claude"}
# Programs the Claude sandbox needs on Linux; without them a claude write call refuses to start.
CLAUDE_SANDBOX_LINUX = ("bwrap", "socat")
ROLES_WITH_SUBAGENT = {"architect", "implementer", "reviewer", "tester"}
# Reasoning effort per role entry: `codex exec -c model_reasoning_effort=E`, `claude --effort E`.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
EFFORT_AGENTS = {"codex", "claude"}
MODEL_ID = re.compile(r"[A-Za-z0-9._:/-]+")
PROVIDER = re.compile(r"[a-z0-9-]+")
BASE_URL = re.compile(r"(https://[A-Za-z0-9.-]+|http://(127\.0\.0\.1|localhost))(:[0-9]+)?(/[A-Za-z0-9._~/-]*)?")

TOP_KEYS = {"profile", "transport", "agents", "roles", "gates", "limits", "spec", "spec_dir", "checks", "ui_paths",
            "security_paths", "protected_paths", "review_routing", "always_ask", "delivery", "project", "dev_ports",
            "peer_skills"}
LIMIT_DEFAULTS = {"fix_rounds": 2, "question_rounds": 1, "peer_timeout_seconds": 900, "check_timeout_seconds": 1800,
                  "parallel_tasks": 1, "design_rounds": 3, "context_warn": 120000, "context_compact": 170000}
# How many eligible code reviewers a task gets, by the risk the lead rates it: a number or "all". One by default;
# the lead may suggest more and the user decides.
ROUTING_DEFAULTS = {"low": 1, "medium": 1, "high": 1}
# Changes the user always approves before a commit, even with gates turned off.
ALWAYS_ASK_DEFAULTS = ["payments and billing", "authentication, authorization and permissions",
                       "database schema or data migrations", "new or upgraded dependencies",
                       "CI, build and deploy configuration", "spec assumptions that are product or business decisions"]
PROJECT_KEYS = {"purpose": str, "users": list, "security_hotspots": list, "design_system": list}
DEV_PORT_DEFAULTS = {"base": 5100, "step": 10}
ARCHITECT_KEYS = {"separate_agent", "auto_above_tasks", "agents"}
MOVED = {"architect_mode": "roles.architect.separate_agent",
         "limits.architect_min_tasks": "roles.architect.auto_above_tasks",
         "roles.test_author": "roles.tester", "roles.design_reviewer": "roles.reviewer.design"}
PEER_SKILL_ROLES = ("architect", "implementer", "reviewer", "tester")
ROLE_KEYS = {"lead", "architect", "implementer", "reviewer", "tester"}
REVIEW_TYPES = ("code", "design", "ui", "ux", "security")  # config keys of a split reviewer
REVIEW_KINDS = ("design", "spec", "code", "ui", "ux", "security", "fix", "final")  # what the lead asks for
OWN_REVIEWERS = ("ui", "ux", "security")  # kinds that use their own entries when the reviewer is split
DESIGN_KINDS = ("design", "spec")  # kinds that go to roles.reviewer.design when it is configured
TEST_TYPES = ("general", "security", "regression", "performance", "e2e")
WRITE_ROLES = {"implementer", "tester"}
SCRIPTS = os.path.dirname(os.path.abspath(__file__))


class Config:
    def __init__(self, data, secrets=None):
        """secrets: path of factory.secrets.yml to check external keys against; None skips that check."""
        self.errors, self.warnings = [], []
        self.secrets = secrets
        self.data = data if isinstance(data, dict) else {}
        if not isinstance(data, dict):
            self.errors.append("the file must be a YAML mapping")
            return
        self.entries = {}  # role key -> list of (agent, short model or None)
        self.subagent = {}  # role key -> list of bools, aligned with entries: True = the lead's own subagent
        self.effort = {}  # role key -> list of effort levels or None, aligned with entries
        self._check()

    def err(self, msg):
        self.errors.append(msg)

    def _choice(self, key, allowed, default):
        value = self.data.get(key, default)
        if value not in allowed:
            self.err(f"{key} must be one of {', '.join(allowed)} (got {value!r})")
        return value

    def _check(self):
        d = self.data
        for key in sorted(set(d) - TOP_KEYS):
            if key in MOVED:
                self.err(f"{key} moved to {MOVED[key]}")
            else:
                self.warnings.append(f"unknown top-level key: {key}")
        if isinstance(d.get("limits"), dict) and "architect_min_tasks" in d["limits"]:
            self.err(f"limits.architect_min_tasks moved to {MOVED['limits.architect_min_tasks']}")
        self.profile = self._choice("profile", ("simple", "advanced"), "simple")
        self.transport = self._choice("transport", ("background", "herdr"), "background")
        self.architect_separate, self.architect_above = False, 4
        self._check_agents(d.get("agents"))
        self._check_roles(d.get("roles"))
        for key in ("gates", "limits"):
            value = d.get(key, {})
            if not isinstance(value, dict):
                self.err(f"{key} must be a mapping")
        for name, value in (d.get("gates") or {}).items() if isinstance(d.get("gates"), dict) else ():
            if name not in ("idea", "spec", "final"):
                self.warnings.append(f"unknown gate: {name}")
            elif not isinstance(value, bool):
                self.err(f"gates.{name} must be true or false")
        self.limits = dict(LIMIT_DEFAULTS)
        for name, value in (d.get("limits") or {}).items() if isinstance(d.get("limits"), dict) else ():
            if name == "architect_min_tasks":
                continue
            if name == "context_block":
                self.warnings.append("limits.context_block is no longer used (a run starts at any session size): "
                                     "remove it")
            elif name not in LIMIT_DEFAULTS:
                self.warnings.append(f"unknown limit: {name}")
            elif not isinstance(value, int) or isinstance(value, bool) or value < 0:
                self.err(f"limits.{name} must be a non-negative integer")
            else:
                self.limits[name] = value
        if not 1 <= self.limits["peer_timeout_seconds"] <= 86400:
            self.err("limits.peer_timeout_seconds must be from 1 to 86400")
        if not 1 <= self.limits["check_timeout_seconds"] <= 86400:
            self.err("limits.check_timeout_seconds must be from 1 to 86400")
        for name in ("parallel_tasks", "design_rounds"):
            if self.limits[name] < 1:
                self.err(f"limits.{name} must be at least 1")
        if self.limits["context_compact"] < self.limits["context_warn"]:
            self.err("limits.context_compact must not be below limits.context_warn")
        if self.limits["parallel_tasks"] > 1 and self.profile != "advanced":
            self.warnings.append(f"limits.parallel_tasks is {self.limits['parallel_tasks']}, but the {self.profile} "
                                 "profile runs one peer call at a time; set it to 1")
        for key in ("checks", "ui_paths", "security_paths", "protected_paths", "always_ask"):
            value = d.get(key, [])
            if value is not None and not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
                self.err(f"{key} must be a list of strings")
        self.checks = [c for c in d.get("checks") or [] if isinstance(c, str)]
        self.protected_paths = [p for p in d.get("protected_paths") or [] if isinstance(p, str)]
        self.always_ask = d["always_ask"] if isinstance(d.get("always_ask"), list) else list(ALWAYS_ASK_DEFAULTS)
        if d.get("always_ask") == []:
            self.warnings.append("always_ask is empty: with gates off, nothing is shown to the user before a commit")
        self._check_routing(d.get("review_routing"))
        self.delivery = self._choice("delivery", ("commit", "pr"), "commit")
        self._check_project(d.get("project"))
        self._check_ports(d.get("dev_ports"))
        self._check_peer_skills(d.get("peer_skills"))
        if d.get("spec", "auto") not in ("auto", "openspec", "builtin", "project"):
            self.err("spec must be auto, openspec, builtin or project")
        spec_dir = d.get("spec_dir", "docs/specs")
        if (not isinstance(spec_dir, str) or not spec_dir or spec_dir.startswith(("/", "~"))
                or ".." in spec_dir.split("/")):
            self.err("spec_dir must be a relative path inside the project")

    def _check_routing(self, value):
        self.routing = dict(ROUTING_DEFAULTS)
        if value is None:
            return
        if not isinstance(value, dict):
            self.err("review_routing must be a mapping of low, medium, high")
            return
        for risk, n in value.items():
            if risk not in ROUTING_DEFAULTS:
                self.err(f"unknown risk review_routing.{risk}; use low, medium, high")
            elif n != "all" and (not isinstance(n, int) or isinstance(n, bool) or n < 1):
                self.err(f"review_routing.{risk} must be a number of reviewers (at least 1) or all")
            else:
                self.routing[risk] = n

    def _check_project(self, value):
        if value is None:
            return
        if not isinstance(value, dict):
            self.err("project must be a mapping")
            return
        for key, item in value.items():
            kind = PROJECT_KEYS.get(key)
            if kind is None:
                self.warnings.append(f"unknown key project.{key}")
            elif kind is str and not isinstance(item, str):
                self.err(f"project.{key} must be a string")
            elif kind is list and not (isinstance(item, list) and all(isinstance(v, str) for v in item)):
                self.err(f"project.{key} must be a list of strings")

    def _check_peer_skills(self, value):
        """peer_skills: ROLE -> files (relative to the project root) the lead appends to every brief of that role."""
        self.peer_skills = {}
        if value is None:
            return
        if not isinstance(value, dict):
            self.err("peer_skills must be a mapping of role to a list of files")
            return
        for role, files in value.items():
            if role not in PEER_SKILL_ROLES:
                self.err(f"unknown role peer_skills.{role}; use {', '.join(PEER_SKILL_ROLES)}")
                continue
            if not (isinstance(files, list) and all(isinstance(f, str) and f for f in files)):
                self.err(f"peer_skills.{role} must be a list of file paths")
                continue
            for f in files:
                if f.startswith(("/", "~")) or ".." in f.split("/"):
                    self.err(f"peer_skills.{role}: {f} must be a relative path inside the project")
                elif secret_path(f):
                    self.err(f"peer_skills.{role}: {f} is a secret file")
                elif not os.path.isfile(f):
                    self.warnings.append(f"peer_skills.{role}: {f} not found (paths are relative to the project root)")
                else:
                    # A link may lead out of the project only into an installed skill (a folder with a SKILL.md, as
                    # skill installers link them); never to a secret file.
                    root, real = os.path.realpath("."), os.path.realpath(f)
                    inside = os.path.commonpath([root, real]) == root
                    if not inside and not skill_root(real):
                        self.err(f"peer_skills.{role}: {f} leads outside the project, and not into a skill folder")
                    elif secret_path(os.path.relpath(real, root) if inside else os.path.basename(real)):
                        self.err(f"peer_skills.{role}: {f} leads to a secret file")
            self.peer_skills[role] = list(files)

    def _check_ports(self, value):
        self.dev_ports = dict(DEV_PORT_DEFAULTS)
        if value is None:
            return
        if not isinstance(value, dict):
            self.err("dev_ports must be a mapping with base and step")
            return
        for key, item in value.items():
            if key not in DEV_PORT_DEFAULTS:
                self.warnings.append(f"unknown key dev_ports.{key}")
            elif not isinstance(item, int) or isinstance(item, bool) or item < 1:
                self.err(f"dev_ports.{key} must be a positive integer")
            else:
                self.dev_ports[key] = item
        if not 1024 <= self.dev_ports["base"] <= 65000:
            self.err("dev_ports.base must be from 1024 to 65000")

    def _check_agents(self, agents):
        self.agents = {}
        if not isinstance(agents, dict) or not agents:
            self.err("agents must be a non-empty mapping")
            return
        for name, conf in agents.items():
            if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9-]+", name):
                self.err(f"invalid agent name: {name!r}")
                continue
            conf = conf if conf is not None else {}
            if not isinstance(conf, dict):
                self.err(f"agents.{name} must be a mapping")
                continue
            kind = conf.get("type", "cli")
            if kind == "external":
                self._check_external(name, conf)
                continue
            if kind != "cli":
                self.err(f"agents.{name}.type must be cli or external")
                continue
            if name not in MODELS:
                self.err(f"agents.{name}: unknown CLI agent; use {', '.join(MODELS)}, or type: external")
                continue
            for key in sorted(set(conf) - {"type", "sandbox_enforced", "models", "strengths", "model_strengths"}):
                self.warnings.append(f"unknown key agents.{name}.{key}")
            sandbox = conf.get("sandbox_enforced", False)
            if not isinstance(sandbox, bool):
                self.err(f"agents.{name}.sandbox_enforced must be true or false")
            models = conf.get("models") or []
            if not isinstance(models, list):
                self.err(f"agents.{name}.models must be a list")
                models = []
            known = MODELS.get(name, {})
            for m in models:
                if not isinstance(m, str):
                    self.err(f"agents.{name}.models: {m!r} is not a model name")
                elif m not in known:
                    self.err(f"agents.{name}.models: unknown model {m!r}; known: {', '.join(known) or 'none'}")
            self.agents[name] = {"engine": "cli", "sandbox": sandbox is True,
                                 "models": [m for m in models if isinstance(m, str) and m in known]}
            self._check_strengths(name, conf)

    def _check_external(self, name, conf):
        """An external agent: a provider (for example OpenRouter) run by the Codex CLI or by a text-only API call."""
        for key in sorted(set(conf) - {"type", "engine", "provider", "base_url", "wire_api", "models",
                                       "sandbox_enforced", "api_key", "strengths", "model_strengths"}):
            self.warnings.append(f"unknown key agents.{name}.{key}")
        if "api_key" in conf:
            self.err(f"agents.{name}: never put api_key in factory.yml; it belongs in factory.secrets.yml")
        engine = conf.get("engine")
        if engine not in ("codex", "api"):
            self.err(f"agents.{name}.engine must be codex (agent with tools) or api (text only)")
        provider = conf.get("provider")
        if not isinstance(provider, str) or not PROVIDER.fullmatch(provider):
            self.err(f"agents.{name}.provider must use lowercase letters, digits and hyphens")
        base_url = conf.get("base_url")
        if not isinstance(base_url, str) or not BASE_URL.fullmatch(base_url):
            self.err(f"agents.{name}.base_url must be an https:// URL (http:// only for localhost)")
        wire_api = conf.get("wire_api", "responses")
        if wire_api not in ("responses", "chat"):
            self.err(f"agents.{name}.wire_api must be responses or chat")
        models = conf.get("models") or []
        if not isinstance(models, list) or not models:
            self.err(f"agents.{name}.models must list the provider's model ids")
            models = []
        for m in models:
            if not isinstance(m, str) or not MODEL_ID.fullmatch(m):
                self.err(f"agents.{name}.models: {m!r} is not a valid model id")
        sandbox = conf.get("sandbox_enforced", False)
        if not isinstance(sandbox, bool):
            self.err(f"agents.{name}.sandbox_enforced must be true or false")
        # A text-only API agent has no file or command access, so it needs no sandbox declaration.
        self.agents[name] = {"engine": engine, "provider": provider, "base_url": base_url, "wire_api": wire_api,
                             "sandbox": sandbox is True or engine == "api",
                             "models": [m for m in models if isinstance(m, str) and MODEL_ID.fullmatch(m)]}
        self._check_strengths(name, conf)

    def _check_strengths(self, name, conf):
        """strengths: what the agent is good at; model_strengths: the same per model. Hints for the lead only."""
        def is_list(v):
            return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)
        if conf.get("strengths") is not None and not is_list(conf["strengths"]):
            self.err(f"agents.{name}.strengths must be a list of strings")
        per_model = conf.get("model_strengths")
        if per_model is None:
            return
        if not isinstance(per_model, dict):
            self.err(f"agents.{name}.model_strengths must map model names to lists of strings")
            return
        for model, value in per_model.items():
            if model not in self.agents[name]["models"]:
                self.err(f"agents.{name}.model_strengths: {model!r} is not in agents.{name}.models")
            elif not is_list(value):
                self.err(f"agents.{name}.model_strengths.{model} must be a list of strings")

    def _entries(self, key, value, multiple=True):
        """Normalise one entry or a list of entries to [(agent, model)]; `subagent` goes to self.subagent[key]."""
        items = value if isinstance(value, list) else [value]
        if isinstance(value, list) and not multiple:
            self.err(f"roles.{key} must be a single entry, not a list")
            return []
        if not items:
            self.err(f"roles.{key} is an empty list")
        out, modes, efforts = [], [], []
        self.subagent[key] = modes
        self.effort[key] = efforts
        for i, item in enumerate(items, 1):
            where = f"roles.{key}" + (f"[{i}]" if isinstance(value, list) else "")
            if not isinstance(item, dict) or "agent" not in item:
                self.err(f"{where} must be a mapping with an agent")
                continue
            for extra in sorted(set(item) - {"agent", "model", "subagent", "effort"}):
                self.warnings.append(f"unknown key {where}.{extra}")
            agent, model, sub = item["agent"], item.get("model"), item.get("subagent", False)
            if model == "":
                model = None
            if not isinstance(agent, str):
                self.err(f"{where}: agent must be a name")
                continue
            if model is not None and not isinstance(model, str):
                self.err(f"{where}: model must be a short name or empty")
                continue
            if agent not in self.agents:
                self.err(f"{where}: agent {agent!r} is not defined under agents")
            elif model is not None and model not in self.agents[agent]["models"]:
                self.err(f"{where}: model {model!r} is not in agents.{agent}.models")
            elif model is None and self.agents[agent]["engine"] != "cli":
                self.err(f"{where}: external agent {agent} needs a model")
            if not isinstance(sub, bool):
                self.err(f"{where}: subagent must be true or false")
                sub = False
            elif sub and key.split(".")[0] not in ROLES_WITH_SUBAGENT:
                self.err(f"{where}: subagent applies only to architect, implementer, reviewer and tester")
                sub = False
            effort = item.get("effort")
            if effort is not None:
                if effort not in EFFORTS:
                    self.err(f"{where}: effort must be one of {', '.join(EFFORTS)}")
                    effort = None
                elif agent not in EFFORT_AGENTS or (agent in self.agents and self.agents[agent]["engine"] != "cli"):
                    self.err(f"{where}: effort applies only to the codex and claude CLIs")
                    effort = None
                elif key == "lead":
                    self.err(f"{where}: effort does not apply to the lead (set it in your own session)")
                    effort = None
            out.append((agent, model))
            modes.append(sub)
            efforts.append(effort)
        if len(set(zip(out, modes))) < len(out):
            self.warnings.append(f"roles.{key} lists the same entry twice")
        return out

    def _check_architect(self, value):
        """roles.architect: missing = the lead designs; one entry or a list = always a separate agent; or a mapping
        with separate_agent (false | true | auto), auto_above_tasks and agents."""
        if value is None:
            return
        if isinstance(value, dict) and "agent" not in value:
            for key in sorted(set(value) - ARCHITECT_KEYS):
                self.err(f"unknown key roles.architect.{key}; use {', '.join(sorted(ARCHITECT_KEYS))}")
            separate = value.get("separate_agent", True)
            if not (isinstance(separate, bool) or separate == "auto"):  # 1 and 0 would pass `in (True, False)`
                self.err("roles.architect.separate_agent must be false, true or auto")
                return
            above = value.get("auto_above_tasks", 4)
            if not isinstance(above, int) or isinstance(above, bool) or above < 0:
                self.err("roles.architect.auto_above_tasks must be a non-negative integer")
                above = 4
            self.architect_separate, self.architect_above = separate, above
            if separate is False:
                return
            if value.get("agents") is None:
                self.err(f"roles.architect.separate_agent is {str(separate).lower()} but roles.architect.agents is "
                         "missing")
                return
            self.entries["architect"] = self._entries("architect", value["agents"])
        else:
            self.architect_separate = True
            self.entries["architect"] = self._entries("architect", value)

    def architect_summary(self):
        if self.architect_separate == "auto":
            return f"auto (separate above {self.architect_above} tasks)"
        return "separate agent" if self.architect_separate else "lead"

    def _check_subagents(self):
        """A subagent is started by the lead's own tool, so it must be the lead's agent."""
        for key, entries in self.entries.items():
            for i, ((agent, _), sub) in enumerate(zip(entries, self.subagent.get(key, []))):
                if not sub:
                    continue
                where = f"roles.{key}" + (f"[{i + 1}]" if len(entries) > 1 else "")
                if agent != self.lead_agent:
                    self.err(f"{where}: a subagent must be the lead's agent ({self.lead_agent}), not {agent}")
                else:
                    self.warnings.append(f"{where}: a subagent runs with the lead's permissions, without the "
                                         "runner's sandbox, worktree check and secret protections")

    def _check_roles(self, roles):
        if not isinstance(roles, dict):
            self.err("roles must be a mapping")
            return
        for key in sorted(set(roles) - ROLE_KEYS):
            if f"roles.{key}" in MOVED:
                self.err(f"roles.{key} moved to {MOVED['roles.' + key]}")
            else:
                self.warnings.append(f"unknown role: {key}")
        if roles.get("lead") is None:
            self.err("roles.lead is required")
            return
        lead = self._entries("lead", roles["lead"], multiple=False)
        if not lead:
            return
        self.entries["lead"] = lead
        self.lead_agent, self.lead_model = lead[0]
        if self.agents.get(self.lead_agent, {}).get("engine", "cli") != "cli":
            self.err("roles.lead must be the CLI agent running this skill, not an external agent")
        if roles.get("implementer") is None:
            self.err("roles.implementer is required: the lead never implements")
        else:
            self.entries["implementer"] = self._entries("implementer", roles["implementer"])
        self._check_architect(roles.get("architect"))
        tester = roles.get("tester")
        if tester is None:
            if self.profile == "advanced":
                self.err("the advanced profile needs roles.tester")
        elif isinstance(tester, dict) and "agent" not in tester:
            for t in sorted(set(tester) - set(TEST_TYPES)):
                self.err(f"unknown test type roles.tester.{t}; use {', '.join(TEST_TYPES)}")
            if tester.get("general") is None:
                self.err("a split tester needs roles.tester.general (it takes every type without its own entries)")
            for t in TEST_TYPES:
                if tester.get(t) is not None:
                    self.entries[f"tester.{t}"] = self._entries(f"tester.{t}", tester[t])
        else:
            self.entries["tester"] = self._entries("tester", tester)
        reviewer = roles.get("reviewer")
        if reviewer is None:
            self.err("roles.reviewer is required")
        elif isinstance(reviewer, dict) and "agent" not in reviewer:
            for t in sorted(set(reviewer) - set(REVIEW_TYPES)):
                self.err(f"unknown review type roles.reviewer.{t}; use {', '.join(REVIEW_TYPES)}")
            if "code" not in reviewer:
                self.err("a split reviewer needs roles.reviewer.code")
            for t in REVIEW_TYPES:
                if reviewer.get(t) is not None:
                    self.entries[f"reviewer.{t}"] = self._entries(f"reviewer.{t}", reviewer[t])
        else:
            self.entries["reviewer"] = self._entries("reviewer", reviewer)
        if not self.errors:
            self._check_subagents()
        if not self.errors:
            self._check_peers()
            self._check_independence()

    def _check_peers(self):
        for key, entries in self.entries.items():
            if key == "lead":
                continue
            role = key.split(".")[0]
            for (agent, model), sub in zip(entries, self.subagent[key]):
                if sub:
                    continue
                info = self.agents[agent]
                if role in WRITE_ROLES and not (agent in WRITE_CAPABLE or info["engine"] == "codex"):
                    self.err(f"roles.{key}: {agent} cannot write as a peer; use "
                             f"{', '.join(sorted(WRITE_CAPABLE))}, or subagent: true")
                if role in WRITE_ROLES and agent == "claude" and sys.platform.startswith("linux"):
                    missing = [p for p in CLAUDE_SANDBOX_LINUX if shutil.which(p) is None]
                    if missing:
                        self.warnings.append(f"roles.{key}: a claude write peer needs {' and '.join(missing)} "
                                             "for its sandbox; its calls fail until installed")
                if not self.agents[agent]["sandbox"]:
                    self.err(f"roles.{key}: {agent} runs as a peer but agents.{agent}.sandbox_enforced is not true")
                adapter = f"{agent}.sh" if info["engine"] == "cli" else f"external-{info['engine']}.sh"
                if not os.access(os.path.join(SCRIPTS, "adapters", self.transport, adapter), os.X_OK):
                    self.err(f"roles.{key}: no {self.transport} adapter for {agent}")
                if info["engine"] != "cli" and self.secrets is not None:
                    self._check_key(agent, info["provider"])

    def _check_key(self, agent, provider):
        """Check that the secrets file holds a key for PROVIDER, without reading the key into any output."""
        if provider in getattr(self, "_keys_checked", set()):
            return
        self._keys_checked = getattr(self, "_keys_checked", set()) | {provider}
        here = os.path.join(SCRIPTS, "lib", "provider_key.py")
        spec = importlib.util.spec_from_file_location("provider_key", here)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        try:
            module.load(self.secrets, provider)
        except module.KeyError_ as e:
            self.err(f"agent {agent}: {e}")

    def _check_independence(self):
        """Code and tests: every separate call is independent (its own process or subagent, a fresh context), also on
        the same agent and model, so any configured reviewer or tester will do. Designs and specs, by the lead or an
        architect, need a design reviewer (roles.reviewer.design, else the code reviewer) that is not a possible
        author (same_author)."""
        key = self.reviewer_key("design")
        reviewers = self.entries.get(key, [])
        role = "roles.reviewer.design" if key == "reviewer.design" else "the code reviewer"
        designers = list(self.entries.get("architect", [])) or [(self.lead_agent, self.lead_model)]
        if self.architect_separate == "auto":
            designers.append((self.lead_agent, self.lead_model))
        for author in dict.fromkeys(designers):
            if not [e for e in reviewers if not same_author(e, author)]:
                who = author[0] + (f" {author[1]}" if author[1] else " (CLI default)")
                self.err(f"no independent design reviewer for {who} in {role}; the lead's and the architect's designs "
                         "need a reviewer of another agent, or of the same agent on another model")

    def reviewer_key(self, kind):
        """The entries that do review KIND: design and spec reviewer.design, ui, ux and security their own, when
        the reviewer is split and has them; every other kind the code reviewer."""
        own = (f"reviewer.{kind}",) if kind in OWN_REVIEWERS else ("reviewer.design",) if kind in DESIGN_KINDS else ()
        for key in own + ("reviewer.code", "reviewer"):
            if key in self.entries:
                return key
        return None

    def tester_key(self, kind):
        """The entries that do test type KIND: its own, else tester.general, else the unsplit tester."""
        for key in (f"tester.{kind}", "tester.general", "tester"):
            if key in self.entries:
                return key
        return None

    def resolve(self, key, n):
        if key == "tester" or key.startswith("tester."):
            kind = key.split(".", 1)[1] if "." in key else "general"
            if kind not in TEST_TYPES:
                raise KeyError(f"unknown test type {kind}; use {', '.join(TEST_TYPES)}")
            key = self.tester_key(kind) or key
        if key.startswith("reviewer."):
            kind = key.split(".", 1)[1]
            if kind not in REVIEW_KINDS:
                raise KeyError(f"unknown review kind {kind}; use {', '.join(REVIEW_KINDS)}")
            key = self.reviewer_key(kind) or key
        if key not in self.entries:
            raise KeyError(f"role {key} is not configured")
        entries = self.entries[key]
        if not 1 <= n <= len(entries):
            raise KeyError(f"role {key} has {len(entries)} entr{'y' if len(entries) == 1 else 'ies'}")
        agent, model = entries[n - 1]
        sub = self.subagent[key][n - 1]
        effort = self.effort.get(key, [None] * len(entries))[n - 1] or ""
        info = self.agents[agent]
        if info["engine"] == "cli":
            model_id = MODELS[agent][model] if model else ""
            extra = {"engine": "cli", "provider": "", "base_url": "", "wire_api": ""}
        else:
            model_id = model
            extra = {k: info[k] for k in ("engine", "provider", "base_url", "wire_api")}
            if info["engine"] == "api":
                extra["wire_api"] = ""
        extra["effort"] = effort
        return agent, model_id, sub, self.transport, self.limits["peer_timeout_seconds"], extra


def skill_root(path):
    """The nearest folder above PATH (a file) that holds a SKILL.md, or None. Stops at the home folder and /."""
    stop = {os.path.realpath(os.path.expanduser("~")), "/"}
    folder = os.path.dirname(path)
    while folder not in stop and os.path.dirname(folder) != folder:
        if os.path.isfile(os.path.join(folder, "SKILL.md")):
            return folder
        folder = os.path.dirname(folder)
    return None


def secret_path(path):
    """True when PATH (relative to the project) is a secret file by lib/secret_paths.py."""
    spec = importlib.util.spec_from_file_location("secret_paths", os.path.join(SCRIPTS, "lib", "secret_paths.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.is_secret(path)


def same_author(a, b):
    """True when entries a and b, (agent, model), may be the same author of a design: the same agent on the same
    model, or on a model that is not named (the CLI's default may be that model). Used only for the lead's and the
    architect's designs and specs; code and tests count every separate call as independent."""
    return a[0] == b[0] and (a[1] is None or b[1] is None or a[1] == b[1])


def load(path):
    try:
        import yaml
    except ImportError:
        sys.exit("PyYAML is required: pip install pyyaml")
    try:
        with open(path, encoding="utf-8") as f:
            return Config(yaml.safe_load(f), os.path.join(os.path.dirname(os.path.abspath(path)), "factory.secrets.yml"))
    except (OSError, yaml.YAMLError) as e:
        sys.exit(f"cannot read {path}: {e}")


def main(argv):
    if len(argv) < 2 or argv[1] not in ("validate", "resolve", "peer-skills"):
        sys.exit(__doc__)
    default = os.path.join(".agent-workflow", "factory.yml")
    if argv[1] == "peer-skills":
        if len(argv) not in (3, 4) or argv[2] not in PEER_SKILL_ROLES:
            sys.exit(__doc__)
        cfg = load(argv[3] if len(argv) == 4 else default)
        if cfg.errors:
            for e in cfg.errors:
                print(f"error: {e}", file=sys.stderr)
            return 1
        for path in cfg.peer_skills.get(argv[2], []):
            print(path)
        return 0
    if argv[1] == "validate":
        cfg = load(argv[2] if len(argv) > 2 else default)
    else:
        if len(argv) < 3:
            sys.exit(__doc__)
        n = int(argv[3]) if len(argv) > 3 and argv[3].isdigit() else 1
        rest = argv[4:] if len(argv) > 3 and argv[3].isdigit() else argv[3:]
        cfg = load(rest[0] if rest else default)
    for w in cfg.warnings:
        print(f"warning: {w}", file=sys.stderr)
    if cfg.errors:
        for e in cfg.errors:
            print(f"error: {e}", file=sys.stderr)
        return 1
    if argv[1] == "validate":
        print(f"OK: profile={cfg.profile} transport={cfg.transport} architect={cfg.architect_summary()}")
        print("  review_routing: " + ", ".join(f"{k}={v}" for k, v in cfg.routing.items())
              + f"; delivery={cfg.delivery}; checks={len(cfg.checks)}; protected_paths={len(cfg.protected_paths)}"
              + f"; always_ask={len(cfg.always_ask)}")
        print(f"  limits: parallel_tasks={cfg.limits['parallel_tasks']}, design_rounds={cfg.limits['design_rounds']}, "
              f"fix_rounds={cfg.limits['fix_rounds']}, context_warn={cfg.limits['context_warn']}, "
              f"context_compact={cfg.limits['context_compact']}")
        for role, files in cfg.peer_skills.items():
            print(f"  peer_skills {role}: {', '.join(files)}")
        for key, entries in cfg.entries.items():
            for i, ((agent, model), sub) in enumerate(zip(entries, cfg.subagent.get(key, [False])), 1):
                kind = "lead" if key == "lead" else "subagent" if sub else "cli"
                effort = (cfg.effort.get(key) or [None] * i)[i - 1]
                print(f"  {key} {i}: {agent} {model or '(CLI default)'} ({kind})"
                      + (f" effort={effort}" if effort else ""))
        return 0
    try:
        agent, model, sub, transport, timeout, extra = cfg.resolve(argv[2], n)
    except KeyError as e:
        print(f"error: {e.args[0]}", file=sys.stderr)
        return 1
    print(f"agent={agent} model={model} subagent={'true' if sub else 'false'} transport={transport} timeout={timeout} "
          + " ".join(f"{k}={v}" for k, v in extra.items())
          + f" short={next((s for s, m in MODELS.get(agent, {}).items() if m == model), model)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
