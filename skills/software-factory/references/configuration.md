# Configuration

Read this when setting up a run or when `.agent-workflow/factory.yml` changes. The whole configuration is in that one
file; the skill does not use other skills' configuration.

## Setup

1. Read `.agent-workflow/factory.yml` if it exists.
2. Otherwise propose `assets/factory.example.yml`. Fill `checks` from the project's own scripts, ask the user which
   models their plans include, and show the result. It is a proposal, never an active configuration. The example
   reviews with a `claude` peer (`sandbox_enforced: true`): ask the user to confirm read-only `claude -p` calls work
   here; otherwise set it to `false` and replace that reviewer.
3. Save it only after the user confirms, because `checks` are commands that will be run. Never overwrite an existing
   file. `.agent-workflow` must be gitignored; ask before changing `.gitignore`.
4. Run `python3 scripts/factory_config.py validate`. On errors, report them and stop; never repair the file silently.

## Keys

| Key | Values | Default |
| --- | --- | --- |
| `profile` | `simple`, `advanced` | `simple` |
| `transport` | `herdr` (`references/adapters.md`); leave it out for `background` | `background` |
| `architect_mode` | `disabled`, `enabled`, `auto` (when the lead estimates more than `limits.architect_min_tasks` tasks) | `disabled` |
| `agents.<name>` | CLI agents: `sandbox_enforced` (bool), `models` (short names). External agents: see below | – |
| `roles` | see below | – |
| `gates` | `idea` (in an analysis run: the capability map), `spec`, `final`: true or false | all true |
| `limits` | `fix_rounds`, `question_rounds`, `architect_min_tasks`, `peer_timeout_seconds` | 2, 1, 4, 900 |
| `spec` | `auto` (the format the project uses, else OpenSpec if installed, else ask the user), `openspec`, `builtin`, `project` (the project's own format) | `auto` |
| `spec_dir` | relative path where built-in template specs are stored | `docs/specs` |
| `checks` | commands run in order by the lead | `[]` |
| `ui_paths`, `security_paths` | globs that trigger the UI and security reviews | `[]` |

## Roles

A role entry is `{ agent: NAME, model: SHORT_NAME }`; `model` is optional.

| Role | Required | Entries | Several entries mean |
| --- | --- | --- | --- |
| `lead` | yes | exactly one | – |
| `architect` | when `architect_mode` is not `disabled` | one or a list | feature run: each drafts independently, the lead compares and merges; analysis run: each analyses different capabilities |
| `implementer` | yes (defaults to the lead) | one or a list | the lead shares tasks among them, one implementer per task |
| `reviewer` | yes | one, a list, or split by type | each task is reviewed by every entry whose agent did not write it; the lead merges findings |
| `test_author` | `advanced` only | one or a list | the lead shares tasks among them |

A split reviewer has the keys `code` (required), `ui` and `security`, each one entry or a list. `ui` runs when the
change touches `ui_paths`, `security` when it touches `security_paths`. Without a split, one reviewer covers every
type that applies.

Address an entry as `ROLE N` (1-based), for example `factory_config.py resolve reviewer.code 2`.

## Models

`agents.<name>.models` lists the models that agent's subscription includes, by short name. The table of short names
and CLI ids is `MODELS` in `scripts/factory_config.py`; a name not in it is invalid. To allow another model, add a row
there.

`model` empty (a missing key, a bare `model:`, `~` or `""`) passes no model, and the CLI uses its own default. Use it
to avoid extra cost, for example on a free plan. An agent with `models: []` always runs on its CLI's default.

- The lead runs on the model its session was started with; the factory cannot change it.
- A write role whose agent is the lead's agent (`implementer: claude` with a `claude` lead) is done by the lead itself,
  on the lead's model; a different model there is ignored with a warning.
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

- Values and types of every key above; unknown keys are warnings.
- Every role agent is under `agents`; every model is in its agent's `models` list, and every listed model is a known
  short name for that agent.
- A role run by a peer (any agent other than the lead's in a write role, and every non-lead read role) needs
  `sandbox_enforced: true` and an adapter for the configured transport.
- A peer in a write role (`implementer`, `test_author`) must support write mode: `codex`, or an external agent with
  `engine: codex`.
- Independence, judged by agent identity (a `claude` peer is the same agent as a `claude` lead): every implementer and
  every designer (the architect, or the lead without one) has a code reviewer from another agent, and so does every
  implementer for each configured `ui` and `security` review; in `advanced`, every
  implementer has a test author from another agent. If the lead cannot find one at run time, it stops and asks the
  user; a review by the same agent never counts as independent.

The script cannot check that a CLI really enforces its sandbox, that a model is still offered, or that the user gave
an approval.
