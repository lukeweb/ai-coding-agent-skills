# Adapter Internals

How the adapters work, for maintainers and for debugging an adapter. The lead does not need this file during a run;
it reads `adapters.md`. The scripts are adapted from the `multi-agent-dev` and `multi-agent-herdr` skills and do not
need them installed.

## Contract

Every adapter accepts `MODE BRIEF RESULT`, uses the absolute `WORKDIR` from the runner, reads the brief as data and
writes the response to `RESULT`. It exits non-zero on a CLI failure or an unsupported mode and never infers
permissions from the role. `MODEL` is optional: when set, the adapter passes it to the CLI; when empty, no model flag
is passed and the CLI uses its own default.

The runner validates the brief and result paths against one run folder, scans the brief and the result for secrets
(`scripts/lib/secrets.sh`), applies the timeout (1–86400 s; TERM, then KILL after 10 s), takes an exclusive lock per
workspace, and passes the peer only `PATH`, `HOME`, `TMPDIR`, locale, `TERM`, `WORKDIR` and `MODEL`.

## CLI mappings

| Agent | `read` | `write` | Model flag |
| --- | --- | --- | --- |
| `codex` | `codex exec` with a permission profile: workspace read-only | the same profile with the workspace writable, worktree only | `-m` |
| `claude` | `claude -p --permission-mode plan --restricted --tools Read,Grep,Glob`, MCP denied, deny rules via `--settings` | `--restricted --strict-mcp-config --permission-mode dontAsk --tools Read,Grep,Glob,Edit,Write,Bash`, MCP and web denied, settings from `secret_paths.py claude-settings write WORKDIR` | `--model` |
| `antigravity` | `agy -p … --mode plan --output-format json`, from `WORKDIR` | disabled | `--model` |
| external, `ENGINE=codex` (`external-codex.sh`) | `codex exec` with a custom model provider and the same permission profile | the same, worktree only | `-m` (required) |
| external, `ENGINE=api` (`external-api.sh`) | one `POST BASE_URL/chat/completions` (`lib/api_call.py`), no tools | disabled | `model` field (required) |

- **Codex:** the adapter passes a permission profile built by `scripts/lib/secret_paths.py` (`-c default_permissions`
  and `-c permissions=…`) instead of `--sandbox`, because `--sandbox` silently replaces a profile. Everything is
  readable except secret files, agent credentials and `/proc`. The secret-file globs cover only the workspace, so the
  profile also denies by absolute path the secret files found in the worktree and, for a factory worktree, those of the
  project around it and `.agent-workflow/factory.secrets.yml` (checked live: `../../../.env` is denied). Denying the
  whole project fails: Codex then cannot load the parents' `AGENTS.md`. In `write` mode only the workspace and the
  call's temporary folder (below) are writable, so `/tmp` and `HOME` are not. Inside the sandbox, denied files are
  hidden, so `git status` there shows them as modified; the files on disk are unchanged. A Codex peer cannot commit from
  a worktree, because the worktree's Git directory is outside the workspace.
- **Claude:** `--settings` adds `Read(…)` deny rules for the same paths; they also stop `Grep` and `Glob`, and `Edit`
  and `Write` on them. Write mode allows `Edit` only under `WORKDIR` (anything else that would ask is denied by
  `dontAsk`) and runs `Bash` only in Claude's sandbox (`failIfUnavailable`, no unsandboxed retry, no excluded
  commands, no network). The sandbox hides the home credential paths and the primary tree, lets commands read only
  the worktree and the repository's `.git`, and denies secret files already in the worktree by absolute path.
  `--restricted` ignores user and project settings files.
- **Temporary folder (write mode).** The runner creates `RUN/tmp/TNN` (inside the gitignored `.agent-workflow/`,
  outside the worktree) and removes it after the call; `secret_paths.py` accepts only a folder in the project's
  `.agent-workflow/runs/`. Codex gets it as an extra writable path and as `TMPDIR`; Claude as `allowWrite` in its
  sandbox (its `TMPDIR` stays its own, where the sandbox puts its sockets). Both get it as `XDG_CACHE_HOME`,
  `YARN_CACHE_FOLDER` and `npm_config_cache`, so test runners and package managers work (checked live: both write
  there, `/tmp` stays read-only).
- **Antigravity:** `agy` has no per-run read-only flag, so the adapter fails closed. Before the call,
  `~/.gemini/antigravity-cli/settings.json` must deny `command(*)`, `write_file(*)`, `mcp(*)` and the `read_file(…)`
  rules printed by `python3 -I scripts/lib/secret_paths.py agy-deny`; the adapter never edits that file. After the
  call it compares the Git state of `WORKDIR` and discards the result (exit 4) if anything changed. Authentication
  uses the OS keyring after one interactive `agy` login. `agy models` lists the models the account offers. The
  `read_file` patterns are not verified with `agy` yet.

## Secrets

Peers can neither read secrets nor inherit them:

| Layer | Enforced by | Covers |
| --- | --- | --- |
| Environment | the runner starts peers with `env -i` and an allowlist (`PATH`, `HOME`, `TMPDIR`, locale, `TERM`, `WORKDIR`, `MODEL`) | no secret environment variables reach a peer; the Claude adapters add `FORCE_PROMPT_CACHING_5M=1`, and a write call gets its temporary and cache folders (`PEER_TMP` from the runner) |
| Other processes | `/proc` denied (Codex); `--restricted` (Claude) | no reading another process's environment |
| Secret files | the deny lists in `scripts/lib/secret_paths.py`, applied by each adapter | `.env` and its variants, `.envrc`, keys and certificates, `.netrc`, `.npmrc`, `.pypirc`, `.git-credentials`, `credentials.json`; in `HOME`: `.ssh`, `.aws`, `.azure`, `.gnupg`, `.kube`, `.docker`, `gh` and `gcloud` config, agent credential files |
| Persistent environment changes | no write access outside the workspace; `.env` and `.envrc` are denied in the workspace too | a peer cannot change shell profiles or direnv files |
| Briefs and results | the runner refuses a brief, and discards a result, that looks like it contains a secret | secrets passed between agents |
| Commits | `scripts/check-staged.sh`, run by the lead before every commit | staged secret files and secret-looking lines |
| Provider keys | `.agent-workflow/factory.secrets.yml`, private, read only by `lib/provider_key.py` when an external agent starts; denied to all agents | the key reaches only the external agent's own process, never a command line, a file or the commands it runs |

Templates such as `.env.example` stay readable. The lead itself is not sandboxed by this skill: it follows the rules in
`roles/lead.md`, and the user can add the agent's own deny rules or hooks for the lead's session. A program run by the lead
(for example a test that loads `.env`) can still read secrets; keep real secrets out of the project for factory runs.

## Adding an agent

1. Add `scripts/adapters/background/AGENT.sh` and `scripts/adapters/herdr/AGENT.sh`, executable, named after the agent.
2. Implement the contract, including `MODEL` and the secret deny list from `scripts/lib/secret_paths.py`, and fail
   closed when a permission boundary cannot be established.
3. Add its short model names to `MODELS` in `scripts/factory_config.py`, and to `WRITE_CAPABLE` only if write mode is
   verified to stay inside the worktree.
4. Test with fake values that a secret file is denied and `.env.example` is readable, a write-denial in `read` mode,
   CLI errors, timeouts and malformed results before using it. `sandbox_enforced: true` is a declaration, not proof.
