# Configuration

Read this when setting up a run or when `.agent-workflow/factory.yml` changes. The whole configuration is in that one
file; the skill does not use other skills' configuration.

## Setup

1. Read `.agent-workflow/factory.yml` if it exists.
2. Otherwise propose `assets/factory.example.yml`. Fill `checks` from the project's own scripts, ask the user which
   models their plans include, and show the result. It is a proposal, never an active configuration. The example
   reviews and implements with `claude` peers (`sandbox_enforced: true`): ask the user to confirm `claude -p` calls
   work here, and on Linux that `bubblewrap` and `socat` are installed for the writing peer; otherwise set it to
   `false`, or use `subagent: true`, and replace those entries.
3. Save it only after the user confirms, because `checks` are commands that will be run. Never overwrite an existing
   file. `.agent-workflow` must be gitignored; ask before changing `.gitignore`.
4. Run `python3 scripts/factory_config.py validate`. On errors, report them and stop; never repair the file silently.

## Keys

| Key | Values | Default |
| --- | --- | --- |
| `profile` | `simple`, `advanced` | `simple` |
| `transport` | `herdr` (`references/adapters.md`); leave it out for `background` | `background` |
| `agents.<name>` | CLI agents: `sandbox_enforced` (bool), `models` (short names). External agents: see below. Both: `strengths` and `model_strengths` | – |
| `roles` | see below | – |
| `gates` | `idea` (in an analysis run: the capability map), `spec`, `final`: true (the lead waits for the user) or false (the lead decides, records it and tells the user; `roles/lead.md`, *Gates*) | all true |
| `limits` | `fix_rounds`, `question_rounds`, `peer_timeout_seconds`, `check_timeout_seconds` (per check command in the gate), `parallel_tasks` (peer calls running at once, of any role; more than 1 only in `advanced`), `design_rounds` (design-review rounds at most), `context_warn` (the lead's context in tokens above which it mentions that a fresh session is cheaper, and keeps the run files ready for a compaction; it never stops a run), `context_compact` (where the session compacts, about 30k below the window given to `claude --autocompact`: 200k; not below `context_warn`). `context_block` is no longer used and only gives a warning | 2, 1, 900, 1800, 1, 3, 120000, 170000 |
| `spec` | `auto` (the format the project uses, else OpenSpec if installed, else ask the user), `openspec`, `builtin`, `project` (the project's own format) | `auto` |
| `spec_dir` | relative path where built-in template specs are stored | `docs/specs` |
| `checks` | commands the gate (`scripts/gate.py`) runs in order in a fresh worktree, which has no installed dependencies and no gitignored local files (`.env`): start with the install command. Each must exit 0, be non-interactive and not change tracked files (no `--fix`, no snapshot or lockfile updates) or leave files Git does not ignore; the gate fails otherwise. With none, every gate fails: nothing would be verified | `[]` |
| `protected_paths` | globs (`*` also matches `/`) of files no task may change, add or delete unless its approved scope names them: the files that define the checks (`package.json`, `Makefile`, CI workflows, test and lint config). The gate fails a change to one | `[]` |
| `ui_paths`, `security_paths` | globs that trigger the UI (and UX) and security reviews, and the e2e and security testers | `[]` |
| `review_routing` | `low`, `medium`, `high`: how many eligible code reviewers a task of that risk gets, a number or `all` (in list order, so put the one you prefer first). The lead may suggest more for a task; the user decides | 1, 1, 1 |
| `always_ask` | kinds of change the user approves before a commit even with gates off | payments; auth and permissions; migrations; new or upgraded dependencies; CI, build and deploy config; spec assumptions that are product decisions |
| `delivery` | `commit` (a local commit), `pr` (after the push approval, push the run's branch and open a pull request; never merged by the factory) | `commit` |
| `project` | `purpose` (text), `users`, `security_hotspots`, `design_system` (lists of text or paths): passed into design, UI, UX and security review and tester briefs | – |
| `dev_ports` | `base`, `step`: a parallel task's dev server port is `base + step × task number` | 5100, 10 |
| `peer_skills` | `architect`, `implementer`, `reviewer`, `tester`: lists of files (relative to the project root) the lead appends to every brief of that role, for example an installed testing skill's `SKILL.md`. Peers cannot see installed skills, and a skill's own references are not appended, so list self-contained files. A file must stay in the project or, through a link, in an installed skill's folder (one with a `SKILL.md`); a secret file is an error | – |

## Roles

A role entry is `{ agent: NAME, model: SHORT_NAME, subagent: false, effort: LEVEL }`; `model`, `subagent` and
`effort` are optional. `effort` (`low`, `medium`, `high`, `xhigh`, `max`; `codex` and `claude` only, not the lead) sets
the reasoning effort: `codex exec -c model_reasoning_effort=…`, `claude --effort …`; empty keeps the CLI's default.
Lower effort spends fewer tokens per call, useful for routine reviews and corrections. The lead
is the agent running the skill; it never takes another role's entry (it does the architect's work only when no
architect is used). Every other entry is a separate agent on its own model, even with the lead's agent and model:

| `subagent` | How the agent runs |
| --- | --- |
| `false` (default) | a separate CLI process through the runner, with its sandbox, clean environment and secret checks; a writing role works in its own worktree |
| `true` | the lead's own subagent on the entry's model, started by the lead's tool with only the brief; it has the lead's permissions and none of the runner's protections (`roles/lead.md`, *Running a subagent*). Needs the lead's agent |

The same agent may appear several times with different models; the lead chooses an implementer entry per task by its
size, risk and strengths (`build.md`, *Assigning tasks*).

| Role | Required | Entries | Several entries mean |
| --- | --- | --- | --- |
| `lead` | yes | exactly one | – |
| `architect` | no: without it the lead is the architect | see *Architect* | choices: one per change, the first by default, a cheaper one for a small change; several drafting only when the user asks |
| `implementer` | yes | one or a list | choices: each task goes to one entry the lead picks; a second entry is not a second call |
| `reviewer` | yes | one, a list, or split by type | each task is reviewed by as many entries as `review_routing` gives (one by default), each a separate call; `design`: one design review per round; the lead prefers entries of another agent or model than the author; the lead merges findings (`roles/lead.md`, *Reviews*) |
| `tester` | `advanced` only; optional in `simple` | one, a list, or split by type | see *Tester* |

### Architect

`roles.architect` decides whether the spec and design come from the lead or from a separate agent:

```yaml
architect:
  separate_agent: auto   # false: the lead | true: always a separate agent | auto: only for larger runs
  auto_above_tasks: 4    # auto: separate when the lead estimates more tasks (analysis: chosen capabilities)
  agents:                # one entry or a list; not used when separate_agent is false
    - { agent: claude, model: opus-5.6 }
```

`separate_agent` defaults to `true`, `auto_above_tasks` to 4. With several entries the lead gives a change to one: the
first by default, or a cheaper listed entry for a small, well-understood change (size S, rated at the idea check), so
list the one you prefer first. It may suggest drafts by more of them at the `idea` gate, and runs them only when the
user agrees. A plain entry or list
(`architect: { agent: codex }`) means `separate_agent: true` with those agents; no `roles.architect` means the lead. The
old keys `architect_mode` and `limits.architect_min_tasks` are errors that name their new place.

### Reviewer

A split reviewer has the keys `code` (required), `design`, `ui`, `ux` and `security`, each one entry or a list.
`design` reviews what the architect, or the lead without one, writes: designs, specs and the analysis report (kinds
`design` and `spec`); without it, the `code` entries do. It runs only for a spec or design written or changed in the
run, never for one approved before it. Each goes through at most `limits.design_rounds` rounds: a review, the lead's
decision on each finding and a revision by its author; the next round, on the changes and the earlier findings, only
after a corrected High finding or a change of the approach or of a requirement's meaning.
`roles.design_reviewer` is an error that names `roles.reviewer.design`. `ui` (and `ux`,
when split) runs when the change touches `ui_paths`, `security` when it touches `security_paths` or the spec has
security requirements. Without a split, one reviewer covers every kind that applies, and the UI review covers the UX
too. Review kinds (`roles/reviewer.md`): `design`, `spec`, `code`, `ui`, `ux`, `security`, `fix`, `final`; `resolve
reviewer.KIND` gives `design` and `spec` the `design` entries, and `ui`, `ux` and `security` their own, when split
and configured; every other kind gets the `code` entries.
How many code reviewers a task gets follows its risk (`review_routing`), never fewer than one eligible reviewer per
part.

### Tester

`roles.tester` tests each task from outside, before and after the code (`roles/tester.md`). Test types: `general`,
`regression`, `security`, `performance`, `e2e`; the lead chooses the types per task (`build.md`, *Testing*).

```yaml
tester: { agent: codex }        # one entry or a list: these agents do every type

tester:                         # or split by type; each one entry or a list
  general: { agent: codex }     # required; takes every type without its own entries
  security: { agent: codex, model: ~ }
  e2e: { agent: claude, model: sonnet-5.6 }
```

A tester is a write role (own worktree). Each tester call is a separate instance, so any tester entry may test any
task, also one written by its own agent and model; a tester's tests are reviewed like code.
`roles.test_author` is an error that names `roles.tester`.

Address an entry as `ROLE N` (1-based), for example `factory_config.py resolve reviewer.code 2` or
`resolve tester.security 1` (a type without its own entries resolves to `general`).

## Strengths

Optional hints for choosing an entry; any short phrases. `strengths` is a list for the whole agent,
`model_strengths` maps each of its models to a list:

```yaml
claude:
  models: [opus-5.6, sonnet-5.6, haiku-5.5]
  strengths: [design, debugging]
  model_strengths:
    haiku-5.5: [simple tasks, boilerplate, docs]
```

## Models

`agents.<name>.models` lists the models that agent's subscription includes, by short name. The table of short names
and CLI ids is `MODELS` in `scripts/factory_config.py`; a name not in it is invalid. To allow another model, add a row
there.

Codex on a ChatGPT plan (the free tier included) accepts only the models `codex debug models` lists as visible; at
the time of writing `luna-6` (`gpt-6-luna`, the default) and `luna-5.6` (`gpt-5.6-luna`, legacy); others are refused
("not supported when using Codex with a ChatGPT account"). Codex's strength in the factory is focused code review and
general and regression tests at low cost per call; give it `effort: low` for corrections and fix reviews, `medium` for
reviews and tests. Claude's: Opus for security reviews and hard implementation, Sonnet for normal implementation, e2e
and security tests, Haiku for small fixes and the cleanup subagent.

`model` empty (a missing key, a bare `model:`, `~` or `""`) passes no model, and the CLI uses its own default. Use it
to avoid extra cost, for example on a free plan. An agent with `models: []` always runs on its CLI's default.

- The lead runs on the model its session was started with; the factory cannot change it.
- A role entry with the lead's agent is still a separate agent: a CLI process on the entry's model (empty: the CLI
  default), or with `subagent: true` the lead's subagent on that model (empty: the lead's model).
- `factory_config.py resolve` prints the CLI id to pass as `MODEL`. Record the resolved agent and model of each role in
  `state.md`.

## External agents

An external agent is a model from an API provider such as OpenRouter. Define it under `agents` with any name except
`claude`, `codex` and `antigravity`:

| Key | Values |
| --- | --- |
| `type` | `external` |
| `engine` | `codex`: the Codex CLI with this provider, an agent with tools that reads the repo itself, under the same permission profile as `codex`, and can write in a worktree. `api`: one text-only chat call (`/chat/completions`); it cannot read files, so the brief must contain the code or diff; read roles only |
| `provider` | a name; its key is `providers.<provider>.api_key` in the secrets file |
| `base_url` | the provider's API base, for example `https://openrouter.ai/api/v1`; `https://` only (`http://` only for localhost) |
| `wire_api` | `codex` engine only: `responses` (default) or `chat` |
| `models` | the provider's model ids, for example `qwen/qwen3-coder`; a role using the agent must name one |
| `sandbox_enforced` | `true` for the `codex` engine; not needed for `api` |

**API keys are read only from `.agent-workflow/factory.secrets.yml`** (example: `assets/factory.secrets.example.yml`),
never from environment variables and never from `factory.yml` (validation rejects an `api_key` there). The user
creates the file and puts the key in it; it must be owned by the user and private (`chmod 600`). Only the runner reads
it, when it starts an external agent, and sets the key for that agent's process only (`scripts/lib/provider_key.py`).
The Codex engine runs commands with core variables only, so they never see the key. All agents are denied the file,
the lead never opens or prints it, and `scripts/check-staged.sh` blocks committing it. `validate` reports a missing
key or wrong permissions without showing the value.

Tested with a local mock provider: the `api` engine end to end (background and Herdr), and the `codex` engine up to the
authenticated request to `/responses`. A real OpenRouter call and a full Codex-engine run are not tested.

## Validation

`factory_config.py validate` checks the following; the lead stops on any error.

- Values and types of every key above; unknown keys are warnings, and so is an empty `always_ask`.
- Every role agent is under `agents`; every model is in its agent's `models` list, and every listed model is a known
  short name for that agent.
- `roles.implementer` is required. A CLI entry (`subagent: false`) needs `sandbox_enforced: true` and an adapter for
  the configured transport.
- A peer in a write role (`implementer`, `tester`) must support write mode: `codex`, `claude`, or an external
  agent with `engine: codex`. A `claude` write peer on Linux without `bwrap` or `socat` is a warning: its calls fail.
- `subagent` is a boolean, not allowed on `lead`, and `true` only with the lead's agent; a subagent is a warning (it
  runs with the lead's permissions). `strengths` and `model_strengths` hold lists of strings, for the agent's own
  models.
- Independence: every reviewer and tester call is a separate instance (its own process or subagent, a fresh context,
  only its brief), so for code and tests any entry is independent, also on the author's agent and model; the lead never
  reviews or tests. Designs and specs are the exception: every designer (the architect entries, the lead without one,
  both with `auto`) needs a design reviewer (`reviewer.design`, else the `code` reviewer) that is another agent, or the
  same agent on another named model; an entry with no model (the CLI default) may be that model, and a subagent counts
  as the entry it names. At run time `factory_state.py call --by` records which entry made each call and refuses one
  that is not an entry of the call's role.

The script cannot check that a CLI really enforces its sandbox, that a model is still offered, or that the user gave
an approval.
