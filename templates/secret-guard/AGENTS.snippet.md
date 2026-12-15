## Secrets

- Never open, print, search or copy secret files: `.env` and `.env.*`, private keys, `credentials.json`, `.netrc`,
  `.npmrc`, `~/.ssh`, `~/.aws` and similar. Templates such as `.env.example` are fine.
- Never print environment variables (`env`, `printenv`, `echo $API_KEY`) or commands that show credentials
  (`gh auth token`). To check that a variable exists, use `test -n "${NAME:+set}"`.
- Before a `git diff`, `git show` or `git log -p`, list the files with `--name-only` and exclude secret files:
  `git diff -- ':/' ':(exclude).env'`.
- If a task needs a secret value, ask the user to set it. Do not ask them to paste it into the chat.
- If a secret appears in any output, do not repeat it. Write `[secret]`, say where it appeared, and tell the user it may
  need to be rotated.
- Never put secrets in commits, PR text, reports, test data or prompts for other agents.
- If a safeguard blocks a command, do not look for a way around it. Tell the user what was blocked.
