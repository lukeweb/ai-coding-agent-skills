# Software Factory

> **Status: early use.** Two feature runs have completed in one project. Watch your first runs in a new project
> closely.

The software factory takes one feature request through fixed stages, from an idea to a reviewed change ready to
commit. It can also analyse an existing project: it writes specs of the current behaviour and a report of bugs,
security and performance problems, missing features and proposals.

The agent you talk to is the **lead**. It coordinates and decides, but never writes code, reviews code or writes tests
itself: every other role is a separate agent (Claude Code, Codex, Antigravity, or an external API model such as one on
OpenRouter) on the model you choose for it.

This file is for people setting the skill up. The agent's instructions are in [`SKILL.md`](SKILL.md) and
[`references/`](references/).

## How a run works

```text
idea check (you decide) → spec (you approve) → design + design review (new or changed specs only)
  → tests before the code → build (the implementer runs the tests) → gate (checks + protected files)
  → tests after the code (high risk, a gap, or a browser check) → reviews, reading the code only, one call per kind the task needs
  → fixes (then you decide) → base check, gate, final review
  → final approval (you) → commit or pull request (push only with your separate approval) → cleanup
```

A spec run stops after the reviewed spec and design (one review call covers both): a proposal you approve and commit,
with no code, tasks or gates. An analysis run writes specs of what the code does today and a report of findings.

| Role | What it does | Runs as |
| --- | --- | --- |
| **Lead** | talks to you, judges the idea, owns the spec, tasks and decisions, checks and integrates results | the agent you start the skill in |
| **Architect** | writes the spec and the design; optional, otherwise the lead does it | read-only peer |
| **Implementer** | writes the code and its unit tests, in its own Git worktree | writing peer |
| **Tester** | tests from outside, before and after the code: general, regression, security, performance, e2e; optional in `simple` | writing peer |
| **Reviewer** | independent, read-only review: design, spec, code, UI, security, fixes, the whole change; can be split by type, with `design` for the architect's work | read-only peer |

Nobody reviews or tests their own work. Every reviewer and tester call is a separate instance: its own process or
subagent, with a fresh context and only its brief. So code written by `claude` `sonnet-5.6` may be tested and reviewed
by another `claude` `sonnet-5.6` call, as well as by `claude` `opus-5.6` or `codex`. The lead never reviews or tests.
The exception is design: the lead's and the architect's designs and specs are reviewed by another agent, or the same
agent on another named model (an entry without a model uses the CLI's default, which may be the same model). The
config check refuses a setup without such a reviewer. A fresh instance of the same model shares its blind spots:
another model or agent catches more, so mix them where you can; the lead prefers them when configured.

One instance runs by default: one architect, one implementer per task, one code reviewer per task, and one peer call
at a time. Listing several entries under a role gives the lead choices, not more calls. The lead may suggest more (a
second reviewer for a risky task, drafts by two architects) in the call plan it shows at each gate; it runs them only
when you agree.

Each review kind and each test type is a dedicated call with its own brief. The design reviewer runs only
when the architect or the lead wrote or changed a spec or design in this run. The lead decides per task what else it
needs: a code review always, UI and UX reviews and e2e tests only when the change touches `ui_paths`, security reviews
and tests only for `security_paths` or security requirements. Testers run after the code only for a high-risk task,
when a gap shows, or for a browser check of layout, scrolling, focus or timing; otherwise the gate's run of the
before-tests is the check.

The run's worktrees and their branches are removed after delivery by a small subagent (Haiku when the lead is
Claude). The run's own branch stays until you merge it; at the start of a later run the lead offers to delete the
merged ones.

Every peer runs through the skill's runner, as a background process or in a visible Herdr pane. The runner gives it a
clean environment, denies it secret files (`.env`, keys, credentials, `factory.secrets.yml`), refuses briefs and
results that look like they contain secrets, and lets writing peers write only in their own worktree under
`.agent-workflow/worktrees/`. A role entry with `subagent: true` runs as the lead's own subagent instead: it is faster
to set up but has none of these protections.

## Requirements

- Git, `python3` with PyYAML, GNU `timeout` (macOS: `brew install coreutils` for `gtimeout`).
- The CLI of every agent you configure, logged in: `claude`, `codex`, `agy` (Antigravity).
- A `claude` peer that writes code (implementer or tester) needs Claude's sandbox: on Linux `bubblewrap` and `socat`.
  Without them the call refuses to start.
- For visible panes (`transport: herdr`): [Herdr](https://herdr.dev), with the lead started inside a Herdr pane.

## Setup

1. **Install the skill.** Make the folder `skills/software-factory/` available to your agent as a skill, for example
   for Claude Code in a project, as a copy (fixed until you copy again) or a link (follows whatever the clone has
   checked out: keep that clone on the branch or tag you want):

   ```sh
   mkdir -p .claude/skills
   cp -R /path/to/ai-coding-agent-skills/skills/software-factory .claude/skills/       # a copy, or
   ln -s /path/to/ai-coding-agent-skills/skills/software-factory .claude/skills/software-factory   # a link
   ```

   A link holds an absolute path to your machine, so do not commit it: keep it out of Git locally with
   `echo ".claude/skills/software-factory" >> .git/info/exclude` (the lead reports untracked files at the start of a
   run). To share the skill with your team, commit a copy instead. Other agents: use their own skill or
   instruction-loading mechanism with `SKILL.md`.

2. **Ignore the run folder.** Runs, briefs, results and worktrees live in `.agent-workflow/` in your project:

   ```sh
   git check-ignore -q .agent-workflow || echo ".agent-workflow/" >> .gitignore
   ```

   Task worktrees are full checkouts under `.agent-workflow/worktrees/`. A test runner, linter or type checker that
   does not read `.gitignore` scans them too when you run it in your project folder (the gate itself runs inside a
   worktree, which has no nested worktrees, so its results are not affected). Exclude `.agent-workflow/` in its
   config: `ignores: [".agent-workflow/**"]` in an ESLint flat config (`eslint.config.js`, which does not read
   `.gitignore`), `testPathIgnorePatterns` in Jest, `norecursedirs` in pytest, `exclude` in `tsconfig.json`. A
   folder that already holds runs from the multi-agent skills is fine: each run has its own dated folder.

3. **Create the config.** Copy the example and edit it (see *Example configurations* below):

   ```sh
   mkdir -p .agent-workflow
   cp /path/to/software-factory/assets/factory.example.yml .agent-workflow/factory.yml
   ```

   At least set `roles`, the `models` your plans include, `checks` and `protected_paths`. If you skip this step, the
   lead proposes a config on the first run and saves it only after you confirm.

   - `checks` are the commands the gate runs in a fresh worktree of each task's commit, so review them (with none,
     every gate fails). A worktree starts as a bare checkout: no installed dependencies and none of your gitignored
     local files (such as `.env`, which is never copied there). Start with the install command (`npm ci`,
     `yarn install --frozen-lockfile`, `pip install -r requirements.txt`) and make the checks work without local
     files. A check must be non-interactive and must not change tracked files (no `--fix`, no snapshot or lockfile
     updates); build output and caches are fine when Git ignores them. The gate fails a check that changes tracked
     files or leaves files Git does not ignore.
   - `protected_paths` are the files that define those checks (`package.json`, lockfiles, the `Makefile`, CI
     workflows, test and lint config), so no task can weaken them unless its approved scope names them.

4. **Agent-specific steps** (only for the agents you use). `sandbox_enforced: true` is your statement that the
   agent's controls work on this machine; the factory cannot prove it, so check first:
   - **Claude Code:** `claude -p` works and you are logged in. For a writing Claude peer on Linux, `bubblewrap` and
     `socat` are installed: without them the call refuses to start (fail-closed). Read peers get only the `Read`,
     `Grep` and `Glob` tools and stay in their working folder.
   - **Codex:** `codex exec` works and you are logged in. The adapter passes its own permission profile (workspace
     read-only, or writable only in the peer's worktree; secret files denied), so check that your Codex version
     accepts `-c default_permissions` and that no host policy overrides it.
   - **Antigravity (`agy`, read-only):** log in once with `agy`, then add the deny rules listed in the example config
     to `~/.gemini/antigravity-cli/settings.json`. The secret-file rules are printed by
     `python3 -I /path/to/software-factory/scripts/lib/secret_paths.py agy-deny`. The adapter refuses to run without
     them.
   - **External API agents:** copy `/path/to/software-factory/assets/factory.secrets.example.yml` to
     `.agent-workflow/factory.secrets.yml`, put your key in it yourself and run `chmod 600` on it. Keys are read only
     from this file, never from environment variables, and no agent (the lead included) opens it. `validate` needs
     this file for every external agent you configure.

   The adapters set their permissions themselves; nothing in your user config is changed, except the Antigravity
   settings you edit yourself.

5. **Check the config, the agents and the checks**, from the project root:

   ```sh
   python3 /path/to/software-factory/scripts/factory_config.py validate
   python3 /path/to/software-factory/scripts/check_agents.py
   git worktree add --detach .agent-workflow/worktrees/baseline HEAD
   python3 /path/to/software-factory/scripts/gate.py .agent-workflow/worktrees/baseline HEAD /tmp/baseline.md
   git worktree remove --force .agent-workflow/worktrees/baseline
   ```

   `validate` prints each role with its agent, model and how it runs (`cli`, `subagent`), or the errors to fix; it
   never prints a key, and does not check logins or sandboxes. `check_agents.py` does: it makes one small real call
   per peer entry (a read, or for a writing role a write in a temporary worktree plus an attempt to write outside it,
   which must fail) and prints PASS or FAIL per call (`--only AGENT` to check one). The gate runs your `checks` where
   tasks will run them; its report says which failed and why. To try a changed config before you save it, give both
   scripts its path: `validate draft.yml`, `gate.py ... --config draft.yml`. The lead runs the same baseline at the
   start of every run.

## Example configurations

All examples pass `validate`. Short model names come from `MODELS` in `scripts/factory_config.py`; an empty `models`
list (as for `codex`) means the CLI's own default model.

### Minimal: Claude builds, Codex reviews

```yaml
profile: simple
agents:
  claude:
    sandbox_enforced: true
    models: [opus-5.6, sonnet-5.6]
  codex:
    sandbox_enforced: true
    models: []
roles:
  lead: { agent: claude, model: opus-5.6 }
  implementer: { agent: claude, model: sonnet-5.6 }
  reviewer: { agent: codex }
checks:
  - npm ci --prefer-offline
  - npm test
```

The lead designs the feature itself (no `architect`); Codex reviews both the design and the code. No testers.

### Mixed: tasks by size, testers on both sides

```yaml
profile: simple
agents:
  claude:
    sandbox_enforced: true
    models: [opus-5.6, sonnet-5.6, haiku-5.5]
    model_strengths:
      opus-5.6: [hard tasks, security-sensitive code]
      haiku-5.5: [simple tasks, docs, boilerplate]
  codex:
    sandbox_enforced: true
    models: []
roles:
  lead: { agent: claude, model: opus-5.6 }
  implementer:
    - { agent: claude, model: opus-5.6 }
    - { agent: claude, model: haiku-5.5, subagent: true }
    - { agent: codex }
  reviewer:
    - { agent: codex }
    - { agent: claude, model: sonnet-5.6 }
  tester:
    - { agent: codex }
    - { agent: claude, model: sonnet-5.6 }
checks: [npm ci --prefer-offline, npm test, npm run lint]
```

The lead gives simple tasks to Haiku (as its own subagent: quick, but without the runner's sandbox), hard ones to
Opus, and some to Codex. The lead prefers a tester and reviewers of another agent or model than the task's author:
Codex for Claude's code, Claude Sonnet for Codex's code and tests.

### Claude only: models review each other

```yaml
profile: simple
agents:
  claude:
    sandbox_enforced: true
    models: [opus-5.6, sonnet-5.6]
roles:
  lead: { agent: claude, model: opus-5.6 }
  implementer: { agent: claude, model: sonnet-5.6 }
  reviewer:
    - { agent: claude, model: opus-5.6 }   # reviews Sonnet's code
    - { agent: claude, model: sonnet-5.6 } # reviews the lead's design and Opus's tests
  tester: { agent: claude, model: opus-5.6 }
checks: [npm ci --prefer-offline, npm test]
```

Every entry is a separate Claude process. Sonnet writes the code, Opus tests and reviews it, and Sonnet reviews the
lead's design (an Opus design needs another model). One vendor: a second agent catches more.

### Advanced: separate architect, split testers and reviewers, Herdr panes

```yaml
profile: advanced
transport: herdr
agents:
  claude:
    sandbox_enforced: true
    models: [opus-5.6, sonnet-5.6]
  codex:
    sandbox_enforced: true
    models: []
roles:
  lead: { agent: claude, model: opus-5.6 }
  architect:
    separate_agent: auto # a separate architect only above 4 estimated tasks
    auto_above_tasks: 4
    agents:
      - { agent: claude, model: opus-5.6 }
      - { agent: codex }
  implementer:
    - { agent: claude, model: opus-5.6 }
    - { agent: claude, model: sonnet-5.6 }
  reviewer:
    code:
      - { agent: codex }
      - { agent: claude, model: sonnet-5.6 }
    design: # codex reviews claude's designs, claude sonnet-5.6 codex's
      - { agent: codex }
      - { agent: claude, model: sonnet-5.6 }
    ux: { agent: codex }
    security: { agent: codex }
  tester:
    general: { agent: codex }
    security: { agent: codex }
    e2e: { agent: codex }
limits: { fix_rounds: 2, question_rounds: 1, peer_timeout_seconds: 1200, parallel_tasks: 2, design_rounds: 3 }
checks: [npm ci --prefer-offline, npm run lint, npm test -- --run, npm run build]
protected_paths: [package.json, package-lock.json, .github/*, "*.config.*", tsconfig.json]
ui_paths: ["src/components/**", "src/pages/**"]
security_paths: ["src/auth/**", "src/api/**"]
review_routing: { low: 1, medium: 1, high: all }
delivery: pr
project:
  purpose: Invoicing for small businesses
  users: [signed-out visitor, customer, admin]
  security_hotspots: [src/auth/, src/api/webhooks/]
  design_system: [src/ui/tokens.ts, src/components/ui/]
```

`advanced` requires testers and allows parallel calls (here at most two at a time; the default is one). Low- and
medium-risk tasks get one independent code reviewer; high-risk ones get all, because this config asks for it (the
default is one). A pull request is opened after you approve the push. A change under
`security_paths` adds the security review and security tests; one under `ui_paths` adds the UI review (here done by
the code reviewers) and e2e tests.

### External models through OpenRouter

```yaml
profile: simple
agents:
  claude:
    sandbox_enforced: true
    models: [opus-5.6, sonnet-5.6]
  openrouter-coder: # Codex CLI with OpenRouter: can read and write files
    type: external
    engine: codex
    provider: openrouter
    base_url: https://openrouter.ai/api/v1
    wire_api: responses
    sandbox_enforced: true
    models: [qwen/qwen3-coder]
  openrouter-reviewer: # one text-only API call: review only, the diff is in its brief
    type: external
    engine: api
    provider: openrouter
    base_url: https://openrouter.ai/api/v1
    models: [google/gemini-2.5-pro]
roles:
  lead: { agent: claude, model: opus-5.6 }
  implementer: { agent: openrouter-coder, model: qwen/qwen3-coder }
  reviewer:
    - { agent: claude, model: sonnet-5.6 }
    - { agent: openrouter-reviewer, model: google/gemini-2.5-pro }
```

Needs `.agent-workflow/factory.secrets.yml` with `providers.openrouter.api_key` (setup step 4).

### Other keys

| Key | Default | Meaning |
| --- | --- | --- |
| `gates.idea`, `gates.spec`, `gates.final` | `true` | the lead waits for your decision; `false`: it decides, records why and tells you (a push always needs your approval) |
| `limits.fix_rounds` | `2` | fix rounds per task before the lead asks you |
| `limits.question_rounds` | `1` | extra rounds with a separate architect |
| `limits.peer_timeout_seconds` | `900` | time limit per peer call |
| `limits.check_timeout_seconds` | `1800` | time limit per check command |
| `limits.parallel_tasks` | `1` | peer calls of any role running at once; more than one only in `advanced` |
| `limits.design_rounds` | `3` | design-review rounds at most; a second one only after a High finding or a change of approach or meaning |
| `checks`, `protected_paths` | `[]` | what the gate runs, and the files no task may change unless its scope names them |
| `review_routing` | `low: 1, medium: 1, high: 1` | how many independent code reviewers a task gets by its risk; the lead may suggest more |
| `always_ask` | payments, auth, migrations, dependencies, CI/deploy config, product decisions | changes you approve before a commit, even with gates off |
| `delivery` | `commit` | or `pr`: after your push approval, push the branch and open a pull request (never merged by the factory) |
| `project` | – | purpose, kinds of users, security hot spots, design-system paths: given to reviewers and testers |
| `dev_ports` | `base: 5100, step: 10` | dev server port per parallel task |
| `peer_skills` | – | per role, files appended to its briefs (for example an installed testing skill's `SKILL.md`) |
| `effort` on a role entry | the CLI's default | `low` to `max` for `codex` and `claude` entries: lower spends fewer tokens per call |
| `roles.reviewer.ux` | – | a separate UX review (flows, states, copy) next to the UI review (visual consistency) |
| `spec` | `auto` | spec format: the project's own, else OpenSpec if installed, else the lead asks; or `openspec`, `builtin`, `project` |
| `spec_dir` | `docs/specs` | where built-in template specs go |
| `roles.architect.separate_agent` | – | `false` (the lead designs), `true`, or `auto` with `auto_above_tasks` |
| `roles.reviewer.design` | – | who reviews designs and specs written or changed in the run (split reviewer); without it, the code reviewer |

The full reference is [`references/configuration.md`](references/configuration.md).

### Saving usage

Each peer starts with an empty context and reads the project again, so the number of calls drives the cost. The defaults
keep it low: one instance per role, one call at a time, and a short shared `context.md` the lead writes once and puts in
every brief. To spend less of your Claude plan, make `codex` the first (or only) entry of `reviewer` (and of
`reviewer.design` when split), and consider `sonnet-5.6` as the architect for small changes. The lead is
the largest part (47% of one Claude-only run): see *Session size*.

On a free or small Codex plan, testers spend most of it: in one run they took about 3.2M of 3.6M Codex input tokens,
mostly the same context re-sent on every turn. The factory keeps that down: testers run after the code only for a
high-risk task or a gap, they run only their own test files with quiet output, and each entry can take a lower `effort`
(`effort: low` for corrections and fix reviews). A ChatGPT plan's Codex accepts only the models `codex debug models`
lists (`luna-6`, `luna-5.6` at the time of writing). `medium` is `luna-6`'s default effort, so only `low` saves tokens.
The adapters also leave the list of your installed skills out of Codex's prompt (`references/adapters.md`).

Every `claude` and `codex` call saves the tokens its CLI reports next to its result (`claude` also the cost); the
runner prints them after the call, the lead shows the total at each gate, and `factory_state.py RUN usage` lists them
per agent and model. Claude figures are at API prices, an estimate of what a call takes from a plan's limit.

## Starting a run

In your project, start the lead agent (inside a Herdr pane for `transport: herdr`) and ask, for example:

- "Use the software factory to add CSV export to the reports page."
- "Use the software factory to write a spec proposal for CSV export, without code."
- "Run a software factory analysis of this project."

The lead validates the config, records which files you have uncommitted (and asks what to do with them), and works
through the stages; before the first task of a feature run it runs the gate once as a baseline in a fresh worktree of
the base. It stops and asks you at each
gate, when work would leave the approved scope, when it needs a new library, when a peer fails without a replacement,
after a task's fix-round limit (continue with your guidance, accept it as it is, or drop it), before committing a
change listed in `always_ask`, and when the base branch moved during the run.

Everything a run does is recorded in its folder:

```text
.agent-workflow/runs/20270104-093000-csv-export/
├── state.md        summary, decisions, approvals, worktrees, open questions
├── state.json      task stages, calls, commits, gates, fix rounds (written only by factory_state.py)
├── status.html     read-only overview page, written on request
├── decisions.md    every accepted and rejected result and finding, with reasons
├── gates/          baseline.md, 01-r0.md, 01-r1.md, final.md: checks and protected files per commit
├── briefs/         T01-impl-implementer-claude.md, T02-review-reviewer-codex.md, ...
├── results/        the same names: each peer's answer, and T01-….usage.json for claude and codex calls
├── context.md      what every brief starts with: purpose, structure, key files, decisions
└── feedback-01-1.md  your answer after a task's fix-round limit
```

To see where a run stands, ask the lead, or run from the project root:

```sh
python3 /path/to/software-factory/scripts/factory_state.py .agent-workflow/runs/<run> status --html /tmp/run.html
```

A new session resumes a run from these files: ask the lead to continue the run. The final report lists, for each
requirement, the test that covers it and its result, missing coverage, the findings and the checks that were actually
run.

## Session size: compaction and new sessions

The lead's whole conversation is sent again on every step, so a long session costs more. It never stops a run: the
lead does not refuse to start, ask you to compact or wait because of the session's size.

- **Start the lead in Claude Code with**

  ```sh
  claude --autocompact 200k
  ```

  The number is the size of a window, not the point of compaction: Claude Code compacts about 30k tokens before the
  window is full (measured: 130k at 92k, 170k at about 140k; its docs: 400k at 367k), so 200k compacts at about 170k
  (`limits.context_compact`). Smaller is not cheaper: the lead starts at about 40k and is at about 60k just after a
  compaction, so with 130k it had only about 30k of work between two compactions, and each one writes about 35k tokens
  to the cache again. In a simulation on one run, windows of 170k and 200k cost about the same and the 400k default
  more.
- **What happens then.** Claude Code replaces the history with a summary and the session goes on. The lead says in one
  line that it was compacted and continues from the run files (`state.md`, `decisions.md`, `status`), where it keeps
  every decision and the next step. The flag applies to this session only; `/autocompact 200k` typed in a session
  also saves the size in your user settings for that model, for all projects.
- **One feature, one session** is still the cheapest: type `/clear` before you ask for the next feature. Above
  `limits.context_warn` (120000 tokens) the lead mentions this in one line and starts anyway.
- **See what is left.** `scripts/statusline.py` shows it below the prompt, for example `Opus 5.6 | 96k | ~44% left before
  compact`. Add to `~/.claude/settings.json` (Claude Code 2.1.336 or later):

  ```json
  "statusLine": { "type": "command", "command": "python3 -I /path/to/software-factory/scripts/statusline.py" }
  ```

- **With the optional hooks** (below): the PreCompact hook makes an automatic compaction wait while a peer call runs
  (Claude Code tries again later; past about 50k tokens above `context_compact` it no longer waits) and tells the
  summary what to keep; the session-start hook shows the run's status after a compaction or `/clear`; the context hook
  reminds the lead above `context_warn` to keep the run files up to date.

To compare runs, `python3 scripts/lead_usage.py TRANSCRIPT --run .agent-workflow/runs/<run>` prints the lead's tokens,
its largest context, each compaction and the files it read more than once. TRANSCRIPT is the session's `.jsonl` file,
the newest in `~/.claude/projects/<project folder>/`; peers are counted by `factory_state.py RUN usage`.

## Optional hooks (Claude Code, Codex)

Hooks make a run cheaper. They are optional; the skill works without them. Each agent has its own scripts
(`scripts/hooks/claude/`, `scripts/hooks/codex/`) on shared logic (`scripts/hooks/common.py`). The adapters start every
peer with `FACTORY_PEER=1`: the lead's hooks do nothing in a peer call, and the peer hooks act only there.

| Hook | For | Event | What it does |
| --- | --- | --- | --- |
| `context-guard.py` | lead | before a Bash command | above `limits.context_warn` tokens of session context (120000) adds a note for the lead: at `factory_state.py RUN init`, tell the user in one line that a fresh session is cheaper and start the run; at `resume` and `next`, save open decisions to the run files and keep working. Never refuses a command |
| `run-context.py` | lead | session start, resume, `/clear`, compaction | when a run is open in this project, shows its status and the top of its `state.md`, so a new session can resume it at once; after a compaction it also tells the lead to say so and re-read the run files |
| `pre-compact.py` (Claude Code only) | lead | before a compaction | while a run is open: an automatic compaction waits while a peer call runs (`call.sh` marks it in the run's `tmp/running/`), up to 50000 tokens past `limits.context_compact`; otherwise tells the summary what to keep (the run folder, task stages, running calls, decisions not yet in the files). A `/compact` you type always goes ahead |
| `trim-output.py lead` | lead | after a Bash command | output above 150 lines (an install, a build, a test run) is cut to the first 20 and last 60 lines; the full text is kept in the run's `tmp/` folder. Never cuts a command with any part that reads files or diffs (`git diff`/`show`/`log`, `cat`, `sed`, `head`, `tail`, `nl`, `awk`, `grep`, `factory_state show`, also after `cd …;`) or that names the skill's folder, and does nothing without an open run |
| `result-check.py` | peers | before the peer ends | a peer that tries to end without the result format is sent back once to write it |
| `trim-output.py peer` | writing peers | after a Bash command | output above 200 lines is cut to its failure lines and the last 40; the full text is kept in the call's temporary folder |

- **Claude Code.** `claude` peers get the peer hooks with no setup (the adapters pass them in `--settings`). For the
  lead, copy the `hooks` block of [`assets/hooks.claude.example.json`](assets/hooks.claude.example.json) into the
  project's `.claude/settings.json` (merge it with any hooks you already have); change the path if the skill is not in
  `.claude/skills/`.
- **Codex.** Codex runs a hook only after you trust it, so the factory never passes hooks to a call itself. Merge
  [`assets/hooks.codex.example.json`](assets/hooks.codex.example.json) into `~/.codex/hooks.json` (peers run in
  worktrees whose own `.codex/` folder is ignored, so a project file would not reach them), replace
  `/path/to/software-factory` with the skill's absolute path, then trust the hooks once with `/hooks` in Codex and check
  that it lists them. Without them, peers and the lead run as before. Codex cannot edit a command's output, so its
  trim hook replaces the result with the shortened text. Codex trusts each hook entry, not the script it runs: after
  updating the skill, the new scripts run without a new review.

Hooks run as your user, outside any sandbox: install only these fixed scripts.

## Troubleshooting

| Problem | Cause and fix |
| --- | --- |
| `validate` warns that `limits.parallel_tasks` is above 1 in the simple profile | a value copied from an older example file: set it to 1 (only `advanced` runs calls at once) |
| `validate` reports "no independent design reviewer" | the lead's or the architect's design needs a reviewer of another agent, or of the same agent on another named model: add one to `roles.reviewer.design` (or `roles.reviewer.code`, or the unsplit `roles.reviewer`) |
| `check_agents.py` reports FAIL | the line says why: not logged in, a missing sandbox tool, or a write outside the worktree that succeeded (then do not use that agent as a writing peer) |
| the baseline gate fails but the checks pass in your project folder | a check needs something a fresh worktree lacks: installed dependencies (add the install command first) or a gitignored local file such as `.env` (make the check work without it) |
| the gate reports "tracked files changed by the checks" or files it does not ignore | a check rewrites files (`--fix`, snapshot or lockfile updates) or writes output Git does not ignore: change the check or `.gitignore` |
| a `claude` writing peer refuses to start | Claude's sandbox is missing: on Linux install `bubblewrap` and `socat` |
| `transport: herdr` fails | the lead is not running inside a Herdr pane, or the `herdr` CLI is missing |
| the Antigravity adapter refuses to run | the deny rules in `~/.gemini/antigravity-cli/settings.json` are missing (setup step 4) |
| an external agent fails with a secrets error | create `.agent-workflow/factory.secrets.yml` with the key and `chmod 600` it |
| a gate fails on a protected path | the task changed a file in `protected_paths`; the lead asks for a fix, or allows that one file when the approved scope names it |
| checks report duplicate or unexpected tests | a tool scans `.agent-workflow/worktrees/`: exclude `.agent-workflow/` in its config (setup step 2) |
| the session compacts much earlier or later than about 170k | the lead was not started with `claude --autocompact 200k` (`/autocompact` without a value shows the window), or a peer call was running (the PreCompact hook makes it wait). A session left idle for about an hour above 200k tokens is compacted too (`idleCompaction`) |
| peers report tests as "not run" | the worktree's dependencies could not be installed, or a tool needs a browser or service the sandbox cannot start; the lead runs or reports them |

## Files

| Path | Contents |
| --- | --- |
| [`SKILL.md`](SKILL.md) | the agent's entry point |
| [`references/roles/`](references/roles/) | one file per role: its rules and instructions |
| [`references/build.md`](references/build.md) | the lead's build phase of a feature run: tasks, results, tests, code reviews, delivery |
| [`references/configuration.md`](references/configuration.md) | every config key and the validation rules |
| [`references/adapters.md`](references/adapters.md), [`references/adapter-internals.md`](references/adapter-internals.md) | how peers run and what each can access |
| [`assets/factory.example.yml`](assets/factory.example.yml) | the commented example config |
| [`assets/factory.secrets.example.yml`](assets/factory.secrets.example.yml) | the template for API keys |
| [`assets/helper-brief.md`](assets/helper-brief.md) | the brief template for the lead's helper subagent (set-up, final worktree, cleanup) |
| [`assets/hooks.claude.example.json`](assets/hooks.claude.example.json), [`assets/hooks.codex.example.json`](assets/hooks.codex.example.json) | the optional hooks: the lead's for Claude Code, all of them for Codex (`~/.codex/hooks.json`) |
| `scripts/factory_config.py` | `validate`, `resolve ROLE [N]` and `peer-skills ROLE` |
| `scripts/brief.sh`, `scripts/call.sh` | build a brief from the run's context, the task, the role file and `peer_skills`; register and make one peer call and record its usage |
| `scripts/integrate.py` | an accepted result in one command: commit in its worktree, gate, apply to your tree (never commits there) |
| `scripts/backup-check.sh` | says whether a backup branch's changes are all committed, before the lead deletes it |
| `scripts/spec_text.py` | prints requirements and design decisions of an OpenSpec change for a brief |
| `scripts/statusline.py` | Claude Code status line: context size and percent left before compaction (*Session size*) |
| `scripts/lead_usage.py` | the lead's own tokens, largest context, compactions and re-read files from a Claude Code transcript (*Session size*) |
| `scripts/hooks/` | the hooks: `claude/` and `codex/` (the lead's and the peers'), `common.py` (their shared logic) |
| `scripts/gate.py` | runs the checks on one commit and fails on protected paths |
| `scripts/factory_state.py` | the run's task stages and who made each call; refuses skipped steps; `status --html`; `usage` per model and per role; `next` call id; `show` a result's key sections |
| `scripts/check_agents.py` | one real call per peer entry: login, result format, write boundary |
| `scripts/run-agent.sh`, `scripts/adapters/`, `scripts/lib/` | the runner, the agent adapters and the secret checks |
| `scripts/test_*.py` | tests: `python3 -m unittest discover -s scripts -p 'test_*.py'` |
