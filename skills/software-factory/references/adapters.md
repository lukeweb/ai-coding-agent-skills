# Agent Adapters

Read this before the first peer call. Always call `scripts/run-agent.sh`, never an adapter directly. How each adapter
works, the full secret layers and adding an agent: `adapter-internals.md` (not needed during a run).

## Transports

`transport` in `factory.yml` selects the adapter set: `background` when the key is missing, `herdr` when it is set.
Pass it to the runner as `TRANSPORT`.

| Transport | Adapters | The peer runs | Requirements |
| --- | --- | --- | --- |
| `background` | `scripts/adapters/background/` | as a background process; the lead sees only the result | the agent CLIs, `python3`, GNU `timeout` (macOS: `gtimeout`) |
| `herdr` | `scripts/adapters/herdr/` | in a new Herdr pane next to the lead, live | as above, plus the lead inside Herdr (`HERDR_ENV=1`, `HERDR_PANE_ID`), the `herdr` CLI, `ps`/`pkill` |

With `herdr` outside Herdr, the runner fails; it never falls back to `background` silently.

## What each agent can do

| Agent | `read` | `write` |
| --- | --- | --- |
| `codex`, external with `engine: codex` | yes, permission profile | yes, in its own worktree only |
| `claude` | yes, `Read`/`Grep`/`Glob` only | yes, in its own worktree only: edits allowed only there, shell commands in Claude's sandbox without network; refuses to start if the sandbox cannot run (Linux: `bubblewrap` and `socat`) |
| `antigravity` | yes, needs the deny rules in its settings | no |
| external with `engine: api` | text only: it cannot read files, so put the code or diff in the brief | no |

A writing peer does not commit in its worktree; the lead commits an accepted result there (`result: TNN`, on the
worktree's own branch). Each call is a separate instance; for the design reviewer, a `claude` peer on the lead's model
counts as the lead (`configuration.md`, *Validation*). Claude write mode uses `--restricted` (user and project
settings ignored), `--permission-mode dontAsk` and the settings from `scripts/lib/secret_paths.py claude-settings
write WORKDIR`: its shell commands cannot read the primary tree, only the worktree and the repository's `.git`.
Both Claude adapters set `FORCE_PROMPT_CACHING_5M=1`: a peer lives minutes, so the 5-minute prompt cache (1.25× the
input price to write) replaces the default 1-hour one (2×). They read Claude's JSON output through
`scripts/lib/claude-stream.py`, which saves the answer as the result and the call's token usage and cost as
`RESULT.usage.json` (with the number of denied commands); the runner prints them after the call, also after an
invalid result. The Codex adapters run `codex exec --json` through `scripts/lib/codex-stream.py`, which prints a
readable log and saves the summed `turn.completed` tokens (input, cached, output, reasoning; no cost) the same way.
They pass `-c skills.include_instructions=false`: Codex otherwise lists the user's installed skills in every turn's
prompt (about 1.5k tokens); peers get the skills they need from the brief (`peer_skills`).

**Peer hooks (`claude`, `codex`).** The adapters start every `claude` and `codex` peer with `FACTORY_PEER=1`. Two
hooks, fixed scripts of this skill in `scripts/hooks/claude/` and `scripts/hooks/codex/` (never the project's own
hooks; hooks run outside the peer's sandbox), act only then: `result-check.py` (Stop) sends a peer that tries to end
without the result format back once to write it, and, in write mode, `trim-output.py peer` (PostToolUse, Bash) cuts a
command's output above 200 lines to its failure lines and the last 40, keeping the full text in `$FACTORY_TMP`. Both do
nothing on any error. Claude gets them in the settings `secret_paths.py claude-settings` builds. Codex runs only hooks
the user trusted, so they work for `codex` peers once the user installs them in `~/.codex/hooks.json` and trusts them
(README, *Optional hooks*); the adapters never bypass hook trust. Each Codex call also gets `secret_paths.py
codex-untrusted`: the workspace and its project are marked untrusted for that call, so Codex skips their own `.codex/`
config, hooks and rules (their `AGENTS.md` files still load).

A subagent (`subagent: true`) does not go through the runner or an adapter: the lead's tool starts it, with the
lead's permissions (`roles/lead.md`, *Running a subagent*).

## Secrets

Peers start with no inherited environment, are denied secret files, provider keys and `/proc`, and cannot write outside
their workspace. The runner refuses briefs and discards results that look like they hold a secret. The lead is not
sandboxed by this skill: it keeps the rules in `roles/lead.md` itself, and a program it runs (for example a test that
loads `.env`) can still read secrets, so keep real secrets out of the project for factory runs.

## Workspace

- `read`: `WORKDIR` is the project root or a directory inside it.
- `write`: `WORKDIR` must be a registered Git worktree directly inside `<project>/.agent-workflow/worktrees/`, never
  the primary working tree. `.agent-workflow` must be gitignored.
- One call at a time per workspace. A stale lock after a crash blocks calls until the lead checks that no process
  runs and removes it.

### Worktrees

```sh
git check-ignore -q .agent-workflow   # must succeed first; otherwise ask the user to add it to .gitignore
git worktree add .agent-workflow/worktrees/NAME -b BRANCH BASE_COMMIT
```

`NAME` is the branch with `/` replaced by `-`. Worktrees see committed files only. Record each worktree and branch in
`state.md`. Before the final report, check it with `git -C WORKTREE status --short` and remove it with `git worktree
remove`. The lead's cleanup deletes the run's worktree branches (`references/build.md`, *Helper subagents*); delete any
other branch only when the user asks, after checking it is merged.

## Herdr panes

1. The adapter checks the Herdr server and the lead's pane, then splits the lead's pane (right if both halves keep
   80 columns, else down if both keep 12 rows, else it refuses). The pane is named `AGENT · MODE · TASK`; focus stays
   with the lead.
2. The peer runs in that pane under the same environment allowlist; `HERDR_*` variables never reach the peer.
3. On failure, timeout or interrupt, the last 40 pane lines are shown to the lead with secrets redacted.
4. The runner prints `herdr pane: ID` at the end. The pane stays open; the lead closes it with
   `herdr pane close ID` after reading the result, before the final report.

Rules: never type into a peer's pane; use only the pane commands above; never run `herdr server stop`, close
workspaces or tabs, or use `--machine`. Pane output may stay in Herdr's scrollback, so treat it as visible on screen.

