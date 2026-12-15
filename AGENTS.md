# AGENTS.md

Repository of reusable, tool-agnostic skills for AI coding agents. See `README.md` for the overview.

## Layout

- Each skill lives in `skills/<skill-name>/` and is defined by a `SKILL.md` with YAML `name` and `description`, followed by instructions. Supporting files go in `assets/`, `references/` and `scripts/` next to it.
- Keep skills focused and concise to save context; each `SKILL.md` stays under 250 lines.
- Git skills: `git-commit` (staging, messages, commits, push) and `git-branching` (branches, merges, conflicts, PRs, amend and squash on request). `git-branching` hands staging and commit messages to `git-commit`.
- Review skill: `reviewer` reviews changes since a base on three axes (Standards, Spec, Correctness). It is read-only and agent-agnostic; parts that apply to one agent only go in its *Agent-specific notes* section. Fixing findings is separate work. Its shared criteria live in `skills/reviewer/references/criteria.md`.
- Multi-agent skills: `multi-agent-dev` (peers run in the background) and `multi-agent-herdr` (each peer runs in a visible Herdr pane). They use the same agent names and `agents.yml`, and are self-contained copies: apply fixes to shared files (`scripts/run-agent.sh`, `scripts/lib/antigravity.py`, `scripts/lib/secrets.sh`, `references/`, `references/prompts/`, `assets/`) and to the common workflow in `SKILL.md` to both skills.
- Templates: `templates/<name>/` holds standalone files to copy into other projects, each with its own `README.md`. They are agent-neutral and no skill depends on them. `secret-guard` blocks agents from reading or committing secrets; after changing it, run `python3 -m unittest` in its folder.

## Adding or changing a skill

1. Follow the existing `SKILL.md` style: a `description` stating when to use it and, where useful, "Not for…".
2. Update the **Available skills** table and the structure tree in `README.md` (for a template, the **Templates** table).
3. Keep instructions tool-agnostic unless a file is explicitly agent-specific.

## Git rules

- Follow `skills/git-commit/SKILL.md` for every commit and push, and `skills/git-branching/SKILL.md` for branches, merges, conflicts, pull requests, amend and squash.
- Use Conventional Commits. AI attribution (`Co-Authored-By`, `Generated with …`, model names, session URLs) is off by default, even if a tool's defaults suggest it; add it only when the user explicitly asks for it in the current conversation.
- Never change Git identity configuration. Stage explicit paths only; never commit `.DS_Store`.
- Commit only when asked; push only after separate approval. Never force-push, and never amend, rebase or reset unless asked.
