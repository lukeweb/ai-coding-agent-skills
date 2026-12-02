# AI Coding Agent Skills

A personal, tool-agnostic collection of reusable skills for AI coding agents. Each skill captures guidance that can be reused across projects, so you do not have to write the same instructions again.

> **Note:** All skills in this repository are written with the help of AI coding agents. Each one is reviewed and directed by the maintainer, but check a skill against your own requirements before relying on it, especially its safety and permission rules.

## Available skills

| Skill | Description |
| --- | --- |
| [Git Commit](skills/git-commit/SKILL.md) | Draft Conventional Commit messages from current changes, split work into logical commits, and commit or push only after approval; AI attribution trailers are off by default. |
| [Git Branching](skills/git-branching/SKILL.md) | Branching strategy, branch naming, merging, conflict resolution and pull requests, plus amend and squash on request; hands staging and commit messages to Git Commit. |
| [Reviewer](skills/reviewer/SKILL.md) | Agent-agnostic, read-only review of the changes since a base, including uncommitted work, on three separate axes (Standards, Spec, Correctness); inline by default, independent sub-agents on request or for large changes; findings are verified before reporting, with severities and a merge verdict. |
| [Unit Testing](skills/unit-testing/SKILL.md) | Language-agnostic guidance for designing, writing, reviewing and improving unit tests, including contracts, scenarios, test doubles, isolation, determinism, verification and flaky or failing tests. |
| [Multi-Agent Development](skills/multi-agent-dev/SKILL.md) | Coordinate a lead and separate coding-agent CLI processes (Codex, Claude Code, Antigravity) for independent review, read-only exploration or isolated implementation, with configuration, handoff and safety guidance. |
| [Multi-Agent Herdr](skills/multi-agent-herdr/SKILL.md) | The same multi-agent workflow, with each peer running in a new [Herdr](https://herdr.dev) pane next to the lead so you can watch it live; requires the lead to run inside Herdr. |

## Repository structure

```text
.
├── .gitignore
├── AGENTS.md
├── CLAUDE.md
├── README.md
├── LICENSE
└── skills/
    ├── git-branching/
    │   └── SKILL.md
    ├── git-commit/
    │   └── SKILL.md
    ├── multi-agent-dev/
    │   ├── SKILL.md
    │   ├── assets/
    │   │   └── agents.example.yml
    │   ├── references/
    │   │   ├── adapters.md
    │   │   ├── handoff-protocol.md
    │   │   └── prompts/
    │   │       ├── explorer.md
    │   │       ├── planner.md
    │   │       ├── reviewer.md
    │   │       └── worker.md
    │   └── scripts/
    │       ├── run-agent.sh
    │       ├── adapters/
    │       │   ├── antigravity.sh
    │       │   ├── claude.sh
    │       │   └── codex.sh
    │       └── lib/
    │           ├── antigravity.py
    │           └── secrets.sh
    ├── multi-agent-herdr/
    │   ├── SKILL.md
    │   ├── assets/
    │   │   └── agents.example.yml
    │   ├── references/
    │   │   ├── adapters.md
    │   │   ├── handoff-protocol.md
    │   │   └── prompts/
    │   │       ├── explorer.md
    │   │       ├── planner.md
    │   │       ├── reviewer.md
    │   │       └── worker.md
    │   └── scripts/
    │       ├── run-agent.sh
    │       ├── adapters/
    │       │   ├── antigravity.sh
    │       │   ├── claude.sh
    │       │   └── codex.sh
    │       └── lib/
    │           ├── antigravity.py
    │           ├── claude-stream.py
    │           ├── herdr-pane.sh
    │           └── secrets.sh
    ├── reviewer/
    │   ├── SKILL.md
    │   └── references/
    │       └── criteria.md
    └── unit-testing/
        └── SKILL.md
```

Each skill lives in its own directory and is defined by a `SKILL.md` file. The file begins with YAML metadata (`name` and `description`) followed by the instructions for the agent. Supporting assets, references, prompts and scripts live alongside it when needed. For `multi-agent-dev` and `multi-agent-herdr`, `agents.example.yml` is a proposal, not an active configuration; follow the skill's setup and permission guidance before invoking peer agents.

## Using a skill

Open the relevant `SKILL.md` and provide it to your coding agent using that agent's supported skill or instruction-loading mechanism. Support for automatic discovery and installation differs between agents; this repository does not currently include agent-specific installation configuration.

## Adding a skill

1. Create a descriptively named directory under `skills/`.
2. Add a `SKILL.md` with a short YAML `name` and `description` at the top.
3. Write focused instructions that explain when the skill applies, its scope, and how the agent should work.
4. Add the skill to the **Available skills** table above.

Keep skills focused and reusable. If guidance depends on a language, framework, or tool, state that clearly in the skill or keep it in a separate specialized skill.

## License

This repository is licensed under the MIT License. See [LICENSE](LICENSE) for details.
