# Agent Adapters

Adapters connect the workflow runner to agent CLI processes. The executable runner is `scripts/run-agent.sh`; invoke it rather than calling adapters directly.

## Adapter contract

Every adapter accepts exactly `MODE BRIEF RESULT`, handles supported modes independently of role, uses the absolute `WORKDIR` supplied by the runner, reads the brief as data and writes the response to the result file. It exits non-zero on any CLI failure or unsupported mode and never infers permissions from role.

The runner validates the brief and intended result location against one run directory, creates `results/` only beneath that validated run root, removes only a prior regular result file there, applies a timeout, and uses an exclusive lock per workspace. The brief and result must have identical names and live in sibling `briefs/` and `results/` directories.

## Permission and isolation model

| Mode | Required behavior |
| --- | --- |
| `read` | The CLI is configured to prevent file modifications. This does not make other readable host files or credentials inaccessible. |
| `write` | The agent uses an isolated Git worktree and an enforced CLI filesystem sandbox. The runner rejects the primary worktree. |

The configuration field `sandbox_enforced` is a declaration, not evidence that the host or CLI actually enforces isolation. CLI permission controls and OS/container isolation are different boundaries. Do not use peer agents where host credentials or other sensitive files are readable by the peer process. Use a separate OS account or isolated container with no host secret mounts for sensitive work.

**`read` mode limits writes, not reads.** Codex with `--sandbox read-only` can read any file the user can, including `.env` and files in `HOME`; `claude --restricted` is confined to the working directories but can read a `.env` there. Project protections do not reliably reach peers: checked with Codex 0.172.0 and Claude Code 2.1.347, `--sandbox` overrides a Codex permission profile that denies `.env`, Codex skips project hooks that are not trusted, and `claude --restricted` ignores project settings and hooks. The "do not inspect credential files" line in the prompts is therefore an instruction, not a boundary. Keep real secrets out of the project and account that peers run in.

The runner passes only `PATH`, `HOME`, `TMPDIR`, locale, terminal and `WORKDIR` to the peer process. It does not pass ambient API keys or other inherited environment variables. CLI authentication must be available through the CLI's own setup. Files in `HOME` remain readable according to the active sandbox and therefore need external isolation.

## Workspace

- `WORKDIR` is canonicalized by the runner.
- In `write` mode it must be the root of a registered, non-primary Git worktree **directly inside this project's `.agent-workflow/worktrees/`**, and that worktree's primary working tree must be the project that owns the run folder. Paths are canonical, so a symlink cannot point a worktree outside the project.
- In `read` mode it must be the project root or a directory inside it (for example a worktree in `.agent-workflow/worktrees/`). The project is the directory that contains the run's `.agent-workflow/`.
- The runner takes an exclusive lock per canonical workspace. Concurrent calls in that workspace fail; a stale lock left after a crash fails closed and requires manual inspection.
- `BRIEF` and `RESULT` are absolute paths by the time an adapter receives them. The runner restricts them to the matching run's `briefs/` and `results/` directories and rejects symlink files.
- The runner requires GNU `timeout` or `gtimeout`, accepts a timeout from 1 through 86400 seconds, sends TERM at the limit and escalates to KILL after a 10-second grace period.

## CLI mappings

### Codex CLI

| Mode | Sandbox |
| --- | --- |
| `read` | `read-only` |
| `write` | `workspace-write`, with `sandbox_workspace_write.writable_roots=[]` |

The adapter invokes `codex exec`, uses `-C` for `WORKDIR`, `-o` for `RESULT`, and passes the brief on stdin. `workspace-write` is a CLI sandbox setting, not a general OS/container boundary. The adapter clears additional configured writable roots, but the effective behavior depends on the installed Codex version and platform sandbox support. If the CLI rejects the explicit setting or cannot establish its sandbox, the call fails. Verify the installed CLI version and sandbox behavior before relying on peer writes, especially for sensitive repositories.

### Claude Code CLI

| Mode | Permission mode | Tools |
| --- | --- | --- |
| `read` | `plan` + `--restricted` | `Read`, `Grep`, `Glob`; MCP tools denied |
| `write` | Disabled | — |

The adapter invokes print mode (`-p`) and uses `--restricted` to constrain built-in file tools to the working directories, allows only `Read`, `Grep` and `Glob`, and denies MCP tools. `--restricted` requires Claude Code v2.1.248 or later; unsupported CLIs must fail. The CLI documentation states that `--tools` alone does not affect MCP tools, so the adapter explicitly denies them. Claude write mode is disabled because `acceptEdits` does not guarantee writes are confined to `WORKDIR`. Do not enable it by changing the permission mode; add and verify an OS-level sandbox before implementing a write adapter. The adapter sets `FORCE_PROMPT_CACHING_5M=1`: a peer lives minutes, so the 5-minute prompt cache (1.25× the input price to write) replaces the default 1-hour one (2×).

The local Claude CLI was not available during this audit, so its installed version and runtime behavior could not be checked. The current official CLI reference documents `--restricted`, the `--tools` allowlist, MCP exclusions, and `--permission-mode`; verify installed version and behavior before use. The `sandbox_enforced` configuration value does not replace that check.

### Antigravity CLI (`agy`)

| Mode | Permission mode | Boundary |
| --- | --- | --- |
| `read` | `--mode plan` | Required deny rules in the user's settings, plus a Git-state check of `WORKDIR` after the call |
| `write` | Disabled | — |

The adapter runs `agy -p BRIEF_TEXT --mode plan --output-format json` from `WORKDIR` with stdin closed, and writes the `response` field to `RESULT` only when `status` is `SUCCESS` (`scripts/lib/antigravity.py`). Unlike Codex and Claude, `agy` has no per-run read-only flag or tool allowlist, and a denied action is soft-denied: the run still exits 0. `--sandbox` covers terminal commands only and silently does nothing where the OS sandbox is unavailable. The adapter therefore fails closed:

- Before the call, `~/.gemini/antigravity-cli/settings.json` must contain `"permissions": {"deny": ["command(*)", "write_file(*)", "mcp(*)"]}` (deny rules apply in every mode). The adapter never edits that file; the user adds the rules. They apply to every `agy` session of that user, not only peer calls.
- After the call, the adapter compares a fingerprint of `HEAD`, `git status`, the diff and untracked file contents in `WORKDIR`. Any change discards the result and exits 4. Ignored files are not covered, and the lead must not edit `WORKDIR` while the call runs.

Write mode is disabled because `agy` cannot confine file edits to `WORKDIR`. Headless `plan` mode may return a plan rather than an answer in some versions; the result then fails validation. `agy` was not installed during this audit; verify the installed version, the settings format and that the deny rules block writes before setting `sandbox_enforced: true`. Authentication uses the OS keyring after one interactive `agy` login.

### Herdr panes (all adapters in this skill)

These adapters run the CLI calls with the permission flags listed under *CLI mappings* above (the same flags as `codex.sh` and `claude.sh` in the `multi-agent-workflow` skill, directory `multi-agent-dev`), but in a new [Herdr](https://herdr.dev) pane next to the lead's pane, so the user can watch the peer work live. Briefs, results, the runner, timeouts and locks are unchanged. Agent names are the plain CLI names (`codex`, `claude`, `antigravity`), so the same `.agent-workflow/agents.yml` works with both skills; the skill you run decides whether peers are visible.

| Adapter | Pane shows | Result written by |
| --- | --- | --- |
| `codex` | `codex exec` output: reasoning, commands, final answer | `codex exec -o RESULT` |
| `claude` | `claude -p --output-format stream-json --verbose`, rendered by `scripts/lib/claude-stream.py` as text, tool calls and short tool results | `claude-stream.py` (final `result` only; non-success writes nothing) |
| `antigravity` | `agy` progress on stderr, then the final response | `antigravity.py result` (only when `status` is `SUCCESS`) |

How a call works (`scripts/lib/herdr-pane.sh`):

1. Requires `HERDR_ENV=1` and `HERDR_PANE_ID`, then checks the server with `herdr status --json` (plain `herdr status` exits 0 even without a server) and the lead's pane with `herdr pane get`. It exits 3 if the server is not running, the client and server are incompatible, or the pane cannot be reached, with Herdr's own error where there is one; `restart_needed` only produces a warning on stdout, which the runner shows after the call. The adapter never stops, restarts or upgrades the server. `run-agent.sh` passes `HERDR_ENV`, `HERDR_PANE_ID` and `HERDR_SOCKET_PATH` to the adapter (never to the peer process). Outside Herdr the adapter fails with exit 3; it never silently falls back to a background run; use the `multi-agent-workflow` skill (directory `multi-agent-dev`) outside Herdr.
2. Splits the lead's pane (`herdr pane split --pane $HERDR_PANE_ID --no-focus --cwd WORKDIR`): right only if both halves keep at least 80 columns, otherwise down if both keep at least 12 rows, otherwise it refuses (exit 3) instead of making unusable panes; close finished peer panes or enlarge the lead's pane. If the layout cannot be read, it also refuses rather than splitting without a size check. It names the new pane `AGENT · MODE · BRIEF-NAME`. Focus stays with the lead.
3. Writes a bash launcher to a private temporary directory and starts it with `herdr pane run`. The launcher wraps the peer in the same `env -i` allowlist as the runner, so the peer gets neither the pane shell's environment nor the `HERDR_*` variables.
4. Blocks until the launcher writes its exit status, and returns that status. It fails if the agent has not started within 30 s (it never re-sends the command) or if the pane is closed while it runs. On a non-zero status, and when it stops a running peer on timeout or interrupt, it prints the last 40 pane lines (`herdr pane read ID --source recent-unwrapped --lines 40`) to stderr with secret-looking lines redacted (`scripts/lib/secrets.sh`), because the peer's own errors went to the pane, not to the runner. The runner shows the last 60 lines of adapter stderr, so the whole dump reaches the lead.
   Herdr CLI errors (JSON on stderr) are passed through in the adapter's message, so codes such as `timeout` stay visible.
5. On timeout or interrupt it sends TERM to the launcher's process group in the pane, so the peer stops too.
6. It prints `herdr pane: ID (label)` on stdout (the runner shows it after the call, with all adapter output) and leaves the pane open with a "finished" footer. The lead closes it with `herdr pane close ID` after reading the result, and never closes panes it did not create.

Identity: a `claude` peer is the same agent as a `claude` lead; never let it review work the lead authored.

Requirements: the `herdr` CLI (tested with 0.9.5), `python3`, `ps`/`pkill`. The pane shell can be bash, zsh or fish.

Official `herdr` skill: Herdr ships its own agent skill (`herdr --skill`) that lets an agent fully control Herdr. It may be installed next to this one. A peer that loads it is still stopped by that skill's own `HERDR_ENV=1` gate, because the runner and the pane launcher strip all `HERDR_*` variables from peers. This is deliberate: never pass `HERDR_*` variables to a peer process.

Testing: try adapter changes in a separate, named Herdr test session, not in the user's working session.

## Adding an adapter

1. Create executable `scripts/adapters/AGENT.sh` with a filename matching the configured agent name.
2. Implement the adapter contract and strict argument/mode/path validation.
3. Define both mode mappings and fail closed when a permission boundary cannot be established.
4. Verify the installed CLI's behavior, including a write-denial check for `read` and an out-of-worktree write-denial check for `write`.
5. Test CLI errors, timeouts, malformed results and paths before adding the agent to `.agent-workflow/agents.yml`.
