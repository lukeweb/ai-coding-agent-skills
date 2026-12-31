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
| [Software Factory](skills/software-factory/SKILL.md) | *Early use.* Takes one feature request through fixed stages (idea check, spec, design, tests before the code, build, tests after the code, review, fixes, final review, delivery) with roles assigned to agents and models in one config file: the lead coordinates; the architect, implementers, testers (general, regression, security, performance, e2e) and reviewers are separate agents, run as CLI processes or as the lead's subagents, and never check their own agent's work. Peers run in the background or in visible Herdr panes, and the user approves the idea, the spec and the final change. Also analyses an existing project: specs of its current behaviour and a report of bugs, security and performance problems, missing features and proposals. **Setup and example configurations: [skills/software-factory/README.md](skills/software-factory/README.md).** |

## Repository structure

```text
.
├── AGENTS.md              # rules for agents working in this repo (CLAUDE.md imports it)
├── README.md
└── skills/
    ├── git-branching/     # SKILL.md
    ├── git-commit/        # SKILL.md
    ├── multi-agent-dev/   # SKILL.md, assets/, references/ (prompts/), scripts/ (adapters/, lib/)
    ├── multi-agent-herdr/ # same layout as multi-agent-dev, plus Herdr pane scripts
    ├── reviewer/          # SKILL.md, references/criteria.md
    ├── software-factory/  # README.md (setup), SKILL.md, assets/, references/ (roles/), scripts/ (adapters/, hooks/, lib/)
    └── unit-testing/      # SKILL.md
```

Each skill lives in its own directory and is defined by a `SKILL.md` file. The file begins with YAML metadata (`name` and `description`) followed by the instructions for the agent. Supporting assets, references, prompts and scripts live alongside it when needed; open a skill's directory for the full file list. For `multi-agent-dev` and `multi-agent-herdr`, `agents.example.yml` is a proposal, not an active configuration; follow the skill's setup and permission guidance before invoking peer agents. A skill that needs setup has its own `README.md` for people (the software factory: [setup guide](skills/software-factory/README.md)).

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
