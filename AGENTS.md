# AGENTS.md

Repository of reusable, tool-agnostic skills for AI coding agents. See `README.md` for the overview.

## Layout

- Each skill lives in `skills/<skill-name>/` and is defined by a `SKILL.md` with YAML `name` and `description`, followed by instructions. Supporting files go in `assets/`, `references/` and `scripts/` next to it.
- Keep skills focused and concise to save context; each `SKILL.md` stays under 250 lines.
- Git skills: `git-commit` (staging, messages, commits, push) and `git-branching` (branches, merges, conflicts, PRs, amend and squash on request). `git-branching` hands staging and commit messages to `git-commit`.
- Review skill: `reviewer` reviews changes since a base on three axes (Standards, Spec, Correctness). It is read-only and agent-agnostic; parts that apply to one agent only go in its *Agent-specific notes* section. Fixing findings is separate work. Its shared criteria live in `skills/reviewer/references/criteria.md`.
- Software factory: `software-factory` (in development) runs a feature through fixed stages with roles from `.agent-workflow/factory.yml`. It is self-contained: its runner, adapters (`scripts/adapters/background/` and `scripts/adapters/herdr/`) and `scripts/lib/` are adapted copies of the multi-agent skills' files. Apply security fixes to the runner, adapters, `secrets.sh`, `antigravity.py`, `claude-stream.py` and `herdr-pane.sh` in all three skills. Its adapters also deny peers secret files (`scripts/lib/secret_paths.py`, factory only so far). Each role has one file in `references/roles/` that serves as both its spec and its instructions; without an architect the lead also follows `architect.md`. The lead never implements, reviews or writes tests: every other role entry is a separate agent, a CLI process or the lead's subagent (`subagent: true`). `scripts/gate.py` (checks and protected paths on one commit) and `scripts/factory_state.py` (task stages that refuse a skipped step) are the deterministic parts of a run; keep the lead's steps and these scripts in agreement, with tests. Its `README.md` is the setup guide for people, with example configurations: keep it in step with `references/configuration.md` and `assets/factory.example.yml`, and check that its examples still pass `factory_config.py validate`.
- Multi-agent skills: `multi-agent-dev` (peers run in the background) and `multi-agent-herdr` (each peer runs in a visible Herdr pane). They use the same agent names and `agents.yml`, and are self-contained copies: apply fixes to shared files (`scripts/run-agent.sh`, `scripts/lib/antigravity.py`, `scripts/lib/secrets.sh`, `references/`, `references/prompts/`, `assets/`) and to the common workflow in `SKILL.md` to both skills.

## Adding or changing a skill

1. Follow the existing `SKILL.md` style: a `description` stating when to use it and, where useful, "Not for…".
2. Update the **Available skills** table and the structure tree in `README.md`.
3. Keep instructions tool-agnostic unless a file is explicitly agent-specific.

## Git rules

- Follow `skills/git-commit/SKILL.md` for every commit and push, and `skills/git-branching/SKILL.md` for branches, merges, conflicts, pull requests, amend and squash.
- Use Conventional Commits. AI attribution (`Co-Authored-By`, `Generated with …`, model names, session URLs) is off by default, even if a tool's defaults suggest it; add it only when the user explicitly asks for it in the current conversation.
- Never change Git identity configuration. Stage explicit paths only; never commit `.DS_Store`.
- Commit only when asked; push only after separate approval. Never force-push, and never amend, rebase or reset unless asked.
