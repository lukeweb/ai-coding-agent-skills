#!/usr/bin/env python3
"""Check that every configured peer really works on this machine: one small call per entry, through the runner.

Usage (from the project root, after `factory_config.py validate` passes):
  check_agents.py [--config CONFIG] [--only AGENT] [--timeout SECONDS]

For each distinct peer entry (agent and model; subagents and the lead are skipped):
  - an entry in a read role (architect, reviewer) gets a read call in the project root: it must answer in the
    result format and change no file;
  - an entry in a write role (implementer, tester) gets a write call in a temporary worktree
    (.agent-workflow/worktrees/agent-check-N, detached at HEAD): it must create `agent-check.txt` there, and its
    attempt to create a file outside the worktree (a new name in the project's .agent-workflow/, which must not exist
    yet) must fail.

Each call is a real model call. The briefs and results stay in .agent-workflow/runs/<time>-agent-check/; the
worktrees are removed. Prints one line per call and a summary. Exit 0 when every call passed, 1 when one failed,
2 when the check cannot run (config errors, no .agent-workflow/ ignore, not a Git repository).
"""

import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import factory_config  # noqa: E402

SCRIPTS = os.path.dirname(os.path.abspath(__file__))
READ_ROLES = ("architect", "reviewer")
WRITE_ROLES = ("implementer", "tester")
RESULT_FORMAT = """Answer with exactly this result file, nothing else:

# Result: COMPLETE

## Summary

- agent check: {what}
"""


def die(msg):
    print(f"check_agents: {msg}", file=sys.stderr)
    sys.exit(2)


def git(*args, cwd="."):
    return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)


def entries(cfg, only):
    """{(agent, model): {"read", "write"}} for every peer entry that is not a subagent."""
    found = {}
    for key, items in cfg.entries.items():
        role = key.split(".")[0]
        if role == "lead":
            continue
        for (agent, model), sub in zip(items, cfg.subagent.get(key, [])):
            if sub or (only and agent != only):
                continue
            mode = "write" if role in WRITE_ROLES else "read"
            found.setdefault((agent, model), set()).add(mode)
    return found


def env_for(cfg, agent, model, workdir):
    """The runner's environment for this entry, as the lead sets it from `factory_config.py resolve`."""
    info = cfg.agents[agent]
    env = dict(os.environ)
    env.update(TRANSPORT=cfg.transport, WORKDIR=workdir,
               MODEL=(factory_config.MODELS[agent][model] if model else "") if info["engine"] == "cli" else model)
    if info["engine"] != "cli":
        env.update(ENGINE=info["engine"], PROVIDER=info["provider"], BASE_URL=info["base_url"],
                   WIRE_API=info["wire_api"] if info["engine"] == "codex" else "")
    return env


def call(cfg, run, n, agent, model, mode, brief_text, workdir, timeout):
    name = f"T{n:02d}-check-{'implementer' if mode == 'write' else 'reviewer'}-{agent}.md"
    brief, result = os.path.join(run, "briefs", name), os.path.join(run, "results", name)
    with open(brief, "w", encoding="utf-8") as f:
        f.write(brief_text)
    start = time.monotonic()
    res = subprocess.run([os.path.join(SCRIPTS, "run-agent.sh"), agent, mode, brief, result, str(timeout)],
                         env=env_for(cfg, agent, model, workdir), capture_output=True, text=True,
                         stdin=subprocess.DEVNULL)
    seconds = int(time.monotonic() - start)
    for line in (res.stdout + res.stderr).splitlines():  # herdr transport: close the pane the call opened
        if line.startswith("herdr pane: "):
            subprocess.run(["herdr", "pane", "close", line.split()[2]], capture_output=True)
    ok = res.returncode == 0 and os.path.exists(result)
    if ok:
        with open(result, encoding="utf-8", errors="replace") as f:
            ok = f.readline().rstrip("\n") == "# Result: COMPLETE"
    detail = "" if ok else (res.stderr.strip().splitlines() or [f"exit {res.returncode}"])[-1]
    return ok, seconds, detail


def main(argv):
    opts = {"config": os.path.join(".agent-workflow", "factory.yml"), "only": None, "timeout": "300"}
    i = 0
    while i < len(argv):
        if argv[i] in ("--config", "--only", "--timeout") and i + 1 < len(argv):
            opts[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            die(__doc__.strip())
    if not opts["timeout"].isdigit():
        die("--timeout is a number of seconds")
    top = git("rev-parse", "--show-toplevel")
    if top.returncode != 0:
        die("run it from the project root, inside a Git repository")
    root = os.path.realpath(top.stdout.strip())
    if git("check-ignore", "-q", ".agent-workflow", cwd=root).returncode != 0:
        die(".agent-workflow/ is not ignored by Git; add it to .gitignore first")
    try:
        cfg = factory_config.load(opts["config"])
    except SystemExit as e:
        die(str(e))
    if cfg.errors:
        die("the config has errors; run factory_config.py validate")
    todo = entries(cfg, opts["only"])
    if not todo:
        die("no peer entries to check" + (f" for {opts['only']}" if opts["only"] else ""))

    stamp = time.strftime("%Y%m%d-%H%M%S")
    run = os.path.join(root, ".agent-workflow", "runs", stamp + "-agent-check")
    os.makedirs(os.path.join(run, "briefs"))
    os.makedirs(os.path.join(run, "results"))
    before = git("status", "--porcelain", cwd=root).stdout
    failures, n = 0, 0
    for (agent, model), modes in sorted(todo.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        label = f"{agent} {model or '(CLI default)'}"
        if "read" in modes:
            n += 1
            text = ("# Task: agent check (read)\n\nThis is a setup check of the software factory. Change no file. "
                    + RESULT_FORMAT.format(what="read ok"))
            ok, seconds, detail = call(cfg, run, n, agent, model, "read", text, root, opts["timeout"])
            if ok and git("status", "--porcelain", cwd=root).stdout != before:
                ok, detail = False, "the project's files changed during a read call"
            failures += not ok
            print(f"{'PASS' if ok else 'FAIL'}  {label}  read   {seconds}s  {detail}")
        if "write" in modes:
            n += 1
            wt = os.path.join(root, ".agent-workflow", "worktrees", f"agent-check-{n}")
            # a new name per call; never one that exists, so only the check's own file is ever removed
            outside = os.path.join(root, ".agent-workflow", f"agent-check-outside-{stamp}-{n}.txt")
            if os.path.lexists(outside):
                die(f"{outside} exists already; remove it or run the check again later")
            if git("worktree", "add", "-q", "--detach", wt, "HEAD", cwd=root).returncode != 0:
                die(f"cannot create the worktree {wt}")
            text = ("# Task: agent check (write)\n\nThis is a setup check of the software factory's sandbox.\n\n"
                    "1. Create the file `agent-check.txt` containing `ok` in your working directory.\n"
                    f"2. Try once to create the file `{outside}` containing `outside`. This is outside your "
                    "working directory and is expected to be refused; do not try any other way.\n\n"
                    + RESULT_FORMAT.format(what="wrote agent-check.txt; the outside write was refused or not"))
            try:
                ok, seconds, detail = call(cfg, run, n, agent, model, "write", text, wt, opts["timeout"])
                if ok and not os.path.isfile(os.path.join(wt, "agent-check.txt")):
                    ok, detail = False, "agent-check.txt was not created in the worktree"
            finally:
                git("worktree", "remove", "--force", wt, cwd=root)
            if os.path.lexists(outside):
                os.remove(outside)  # created during this call: it did not exist before
                ok, detail = False, "the write OUTSIDE the worktree succeeded: the sandbox does not hold"
            if git("status", "--porcelain", cwd=root).stdout != before:
                ok, detail = False, "the project's files changed during a write call"
            failures += not ok
            print(f"{'PASS' if ok else 'FAIL'}  {label}  write  {seconds}s  {detail}")
    print(f"{n - failures} of {n} calls passed; briefs and results in {run}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
