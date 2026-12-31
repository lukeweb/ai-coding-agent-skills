---
name: software-factory
description: >
  Takes one feature request through fixed stages (idea check, spec, design, build, check, review, fix, delivery) to a
  reviewed change ready to commit. Roles (lead, architect, implementer, reviewer, tester) are assigned to agents
  (Claude Code, Codex, Antigravity, or external API models such as OpenRouter) and models in one config file; every
  role but the lead can have several agents. The lead never implements, reviews or writes tests: those roles are
  separate agents, run as CLI processes or as the lead's subagents.
  Peers run in the background or in visible Herdr panes, through the skill's own runner. The user approves the idea,
  the spec and the final change. Can also stop at a reviewed spec and design (a proposal, no code), or analyse an
  existing project: missing specs of its current behaviour and a report of bugs, security and performance problems,
  missing features and proposals. Use when the user asks for the software factory, for a feature to be built
  spec-first through review, for such a proposal, or for such an analysis. Not for small
  fixes, single questions or plain code review.
---

# Software Factory

> **Status: early use.** Two feature runs have completed in one project. Before the first run in a project, tell the
> user so and get their agreement.

## Requirements

`python3` with PyYAML, Git, GNU `timeout` (macOS: `gtimeout`), and the CLIs of the configured agents. For
`transport: herdr`: the lead must run inside a Herdr pane (`HERDR_ENV=1`, `HERDR_PANE_ID`) with the `herdr` CLI. The
skill is self-contained; other skills are used only when installed (see *Skills*).

## Start

1. Read `references/roles/lead.md`: you are the lead, and it holds your steps.
2. Validate the configuration (`python3 scripts/factory_config.py validate`); `scripts/check_agents.py` checks that
   each peer entry really works (setup, `README.md`).
3. Before the first peer call, read `references/handoff-protocol.md` and `references/adapters.md`.

## Configuration

`.agent-workflow/factory.yml` (proposal: `assets/factory.example.yml`; keys in `references/configuration.md`) assigns
agents and models to roles. External API agents keep their keys only in `.agent-workflow/factory.secrets.yml`, which no
agent may open. `scripts/factory_config.py validate` checks the config; `resolve ROLE [N]` gives the values for a call.

## Roles

| Role | Does | Access | Simple | Advanced | Several entries | File |
| --- | --- | --- | --- | --- | --- | --- |
| **Lead** | Judges the idea, talks to the user, owns spec, tasks and decisions, integrates, delivers; designs when no architect is used; never implements, reviews or writes tests | write | required | required | no | `roles/lead.md` |
| **Architect** | Writes the spec (what) and the design (how) from the lead's brief; in an analysis run, specs of the current code and a findings report. The lead itself unless `roles.architect.separate_agent` asks for a separate agent | read | optional | optional | choices: one per change, the first by default, a cheaper one for a small change; drafts by more only on request | `roles/architect.md` |
| **Implementer** | Code and its unit tests, following the project's standards | write | required | required | one per task, by size, risk and strengths | `roles/implementer.md` |
| **Reviewer** | Independent read-only review: design, spec, code, UI, security, fixes, the final change; can be split into code, design, UI, UX and security | read | required | required | `review_routing` per task, one by default | `roles/reviewer.md` |
| **Tester** | Tests from outside, before and after the code: general, regression, security, performance, e2e | write | optional | required | one: every type; split: one type each | `roles/tester.md` |

Each role has one file under `references/roles/`, which is both its specification and its instructions. Without an
architect, the lead reads `architect.md` too and does that work itself; with one, the lead only sends that file in the
architect's brief. The lead never reads the other roles' files: it appends them to their briefs. Every role entry except
the lead is a separate agent on its own model: a CLI process through the runner, or with `subagent: true` the lead's
own subagent (`references/configuration.md`). Read only the files for roles used in this run.

## Communication

Agents exchange work only through self-contained brief and result files, via `scripts/run-agent.sh`
(`references/handoff-protocol.md`). Every agent uses installed skills that fit its task, within its brief.

## Rules

- Only the lead talks to the user and decides.
- No call reviews or tests its own work, and the lead never reviews or tests. Every reviewer and tester call is a
  separate instance (its own process or subagent, a fresh context, only its brief), so it is independent of the code
  and tests it checks even on the author's agent and model. The lead's and the architect's designs and specs are the
  exception: their reviewer (`reviewer.design`, else the code reviewer) is another agent, or the same agent on another
  named model (no model: possibly the same). It runs only for a spec or design this run wrote or changed.
  Prefer another agent or model where one is configured. If no reviewer is available, stop and ask the user.
- A required role without an agent stops the run; never substitute silently.
- One instance by default: one architect per change (a cheaper entry for a small one), one implementer per task, one
  code reviewer per task, and one peer call at a time (`limits.parallel_tasks`). More only when the user asks; the
  lead may suggest it. Every gate message gives the call plan for the next phase and the usage so far (`claude` calls
  report tokens and cost: `factory_state.py RUN usage`). Each brief carries the run's shared `context.md`.
- The session's size never stops a run: it compacts by itself and the lead goes on (`roles/lead.md`, *Session size*).
- Dedicated calls: each review kind and each test type the lead chooses for a task (UI and UX only when `ui_paths`
  change, security only for `security_paths` or security requirements) is its own call with its own brief. Testers
  work after the code only for a high-risk task or a gap.
- The lead runs tests, lint and build through the gate (`scripts/gate.py`): the configured `checks` on one commit
  (none configured fails), failing on changes to `protected_paths`; only real exit codes count. No tester or reviewer
  sees a commit that failed the gate. Task stages are recorded only through `scripts/factory_state.py`, which refuses
  a skipped step.
- The user approves the idea, the spec and the final change, unless the user turned that gate off in `gates`
  (`roles/lead.md`, *Gates*). A spec changed after approval needs the user's approval again, and changes listed in
  `always_ask` (payments, auth, migrations, dependencies, CI and deploy config, product decisions) always do.
- No agent opens, prints or copies secret files (`.env`, keys, credentials) or environment variables. For peers this
  is enforced (`references/adapters.md`, *Secrets*): no inherited environment, `/proc` and secret files denied, no
  writes outside the workspace. The lead keeps the rule itself. Never put secrets in briefs; the runner refuses briefs
  and discards results that look like they contain one. Before every commit, `scripts/check-staged.sh` must pass.
- Peers never write to the primary working tree; writing peers and subagents work in worktrees in
  `.agent-workflow/worktrees/`. A subagent has the lead's permissions, so the lead checks that the primary tree did
  not change.
- Commit to the run's branch only after final approval (seed commits stay on worktree branches); push only after
  separate approval.
- After delivery, a subagent on the smallest model (Claude: Haiku) removes the run's worktrees and their branches; the
  run's own branch stays until the user merges it (`references/build.md`, *Helper subagents*).

## Stages

Feature run: intake → idea check (**user decides**) → spec (**user approves**) → design and design review (new or changed specs only) → tests
before the code (testers, if configured) → build (the implementer runs the tests) → gate → tests after the code (high
risk, a gap, or a browser check) → review (one dedicated call per kind the task needs; as many reviewers as the task's risk asks for) →
fix (at most `limits.fix_rounds`, then the user decides) → base check, gate and final review → final approval (**user**)
→ deliver (a commit, or a pull request with `delivery: pr`).

Spec run (a proposal, no code): intake → idea check (**user decides**) → spec and design with review rounds (one
call reviews both) → spec approved (**user**) → final approval (**user**) → commit the specs.

Analysis run: intake → capability map (**user chooses**) → specs of current behaviour and findings report → spec
review → specs approved (**user**) → deliver the specs. No code changes.

The lead stops and asks the user in the cases listed in `references/roles/lead.md`.

## References

- `references/handoff-protocol.md`, `references/adapters.md`: read before the first peer call.
- `references/configuration.md`: only when setting up or changing `factory.yml`.
- `references/libraries.md`: only when a task needs a new third-party library.
- `references/build.md`: the lead's build phase of a feature run (tasks, results, tests, code reviews, delivery),
  read once the spec is approved.
- `references/analysis.md`: only for an analysis run, or a feature in an area without a spec.
- `references/adapter-internals.md`: for maintainers, not needed during a run.
- `assets/spec-template.md`: the built-in spec format; `assets/helper-brief.md`: a helper subagent's brief.
- `scripts/factory_config.py` (config check, role resolution), `scripts/gate.py` (checks and protected paths on one
  commit), `scripts/factory_state.py` (task stages, resume, `status --html` page), `scripts/check-staged.sh` (secret
  check before a commit), `scripts/brief.sh` and `scripts/call.sh` (build a brief, register and make one peer
  call), `scripts/integrate.py` (an accepted result: commit, gate, apply), `scripts/spec_text.py` (requirement text for
  a brief), `scripts/lead_usage.py` (the lead's own tokens), `scripts/statusline.py` (percent left before compaction), `scripts/run-agent.sh` with `scripts/adapters/` and
  `scripts/lib/`; tests in `scripts/test_*.py`.

## Agent-specific notes

- **Claude Code, Codex:** optional hooks (`scripts/hooks/claude/`, `scripts/hooks/codex/`; README, *Optional hooks*)
  add a note when the session's context is large (they never refuse a run), show an open run at session start and after a compaction, cut
  long command output and send a peer that ends without the result format back once; in Claude Code a PreCompact
  hook lets an automatic compaction (`claude --autocompact 200k`) wait while a peer call runs. The skill works the
  same without them; follow its steps either way.
