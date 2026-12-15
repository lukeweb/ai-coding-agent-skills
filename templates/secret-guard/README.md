# secret-guard

A small hook that stops AI coding agents from reading `.env` files, keys and credentials, and from committing them. Copy it into any project. It does not depend on the skills in this repository.

It is a **guardrail against accidents, not a sandbox**. Read [Limits](#limits) before relying on it.

## What it does

Before each tool call the agent sends the call to `secret_guard.py`. The script allows it (exit 0) or blocks it with a reason the agent can read (exit 2). If the input is malformed or the script fails, it blocks.

| Blocked | Still works |
| --- | --- |
| Reading or editing `.env`, `.env.*`, `*.pem`, `*.key`, `id_rsa`, `.netrc`, `.npmrc`, `credentials.json`, `~/.ssh`, `~/.aws`, `~/.kube`, agent login files, and symlinks to them | `.env.example`, `.env.sample`, `.env.template`, `.env.dist`, `*.pub` |
| `cat .env`, `source .env`, `< .env`, `cp .env x`, `bash -c "cat .env"`, `grep -r` over a folder that contains one | `ls .env`, `test -f .env`, `echo .env >> .gitignore`, `--env-file .env` |
| `env`, `printenv`, `export -p`, `echo $API_TOKEN`, `gh auth token` | `test -n "${API_TOKEN:+set}"`, `printenv PATH` |
| `git diff`, `git show`, `git log -p` that would print a secret file | The same command with the `':(exclude)…'` shown in the message |
| `git add` / `git commit` with a secret file, or with a known token format or private key in the content | Everything else; the message gives file and line, never the value |

The full lists are at the top of `secret_guard.py`.

## Install

You need Python 3.8+ and Git. From your project root, with this folder at `TEMPLATE`:

```sh
mkdir -p .secret-guard
cp TEMPLATE/secret_guard.py .secret-guard/
```

Commit `.secret-guard/` so that Git worktrees and teammates get it too. Then set up each agent you use. **Merge** the example into an existing settings file; do not overwrite it.

**Claude Code:** merge `claude/settings.json` into `.claude/settings.json`. It adds the hook and `permissions.deny` rules, a second layer that also covers Claude's own file and search tools. Start a new session and check with `/hooks`. `onFailure: "block"` needs v2.1.295 or later.

**Codex:** merge `codex/hooks.json` into `.codex/hooks.json`. Start Codex in the project, trust the project, then open `/hooks` and trust the hook. **Until you do both, Codex skips the hook without an error**, also in `codex exec`. Trust it again after changing the hook entry.

**Antigravity and other agents:** paste `AGENTS.snippet.md` into the instruction file the agent reads (`AGENTS.md`, `GEMINI.md`, …). These are written rules: the agent is asked to follow them, nothing enforces them. Use the agent's own deny rules as well, if it has them. If it supports a hook before tool calls that sends JSON on stdin and treats exit code 2 as "block", point it at `secret_guard.py`; the script looks for common field names such as `command`, `file_path` and `cwd`. Test it first.

The snippet is also useful next to the hook: agents that know the rule run into the block less often.

| Agent | Enforced | Tested |
| --- | --- | --- |
| Claude Code | Hook + deny rules | 2.1.347, Linux |
| Codex CLI | Hook, after trusting it | 0.172.0, Linux |
| Others | Written rules only, unless you wire up a hook | No |

## Check that it works

Ask the agent to run `cat .env.example` (works) and then `cat .env` (must be blocked). Use a project where `.env` holds only fake values. To test without an agent:

```sh
echo '{"tool_name":"Bash","tool_input":{"command":"cat .env"}}' | python3 .secret-guard/secret_guard.py; echo "exit $?"
```

This must print a reason and `exit 2`. In this folder, `python3 -m unittest` runs the test suite.

## Exceptions

To allow specific files, such as a test certificate, add globs to `.secret-guard/allow`, one per line. They match the path from the project root or the file name. Lines starting with `#` are comments:

```text
tests/fixtures/*.pem
```

The same file exempts files from the token check on `git add` and `git commit`. The guard blocks agents from editing `.secret-guard/`, so you make these changes yourself.

## Limits

- **Programs are not inspected.** `npm test`, `python app.py` or a script can read `.env` and print it. Only a sandbox stops that.
- **Commands can be disguised.** Variables, encodings or a script written first and run later can get past text matching.
- **Output is not filtered.** A secret in a log file or in test output reaches the agent.
- **Only known token formats are found in file contents.** An ordinary password has no recognisable shape.
- **Settings can be edited.** An agent that may edit `.claude/settings.json` or `.codex/hooks.json` can remove the hook. Review changes to them.
- **Some modes skip project hooks,** such as `claude --restricted`. Files you attach yourself with `@` do not trigger the hook either.

### Stronger protection: the agent's sandbox

For real credentials, keep them out of the machine or account the agent uses, or let the operating system deny access:

- **Claude Code:** enable the [sandbox](https://code.claude.com/docs/en/sandboxing.md) and list files under `sandbox.credentials.files`. Set `sandbox.failIfUnavailable` to `true`; otherwise commands run unsandboxed when the sandbox cannot start. Not tested here.
- **Codex:** use a [permission profile](https://learn.chatgpt.com/codex/permissions). Tested with 0.172.0 on Linux, this read-only profile also stopped a Python script from opening `.env`:

  ```toml
  default_permissions = "no-secrets"

  [permissions.no-secrets.filesystem]
  glob_scan_max_depth = 6
  ":root" = "read"
  "~/.ssh" = "deny"
  "~/.aws" = "deny"

  [permissions.no-secrets.filesystem.":workspace_roots"]
  "." = "read"
  "**/.env" = "deny"
  ```

  Do not combine it with `--sandbox`: that option silently replaced the profile, and `.env` was readable again.
