#!/usr/bin/env python3
"""The factory's gate: do a commit's checks pass, and did it leave the protected paths alone?

Usage (from the project root):
  gate.py WORKTREE FROM OUT [--allow GLOB]... [--dirty] [--config CONFIG]

Runs every command in `checks` (factory.yml, read from the project, never from the worktree) with WORKTREE as the
working directory, and fails when the commits FROM..HEAD of WORKTREE change, add, delete or rename a path matching
`protected_paths`. `--allow GLOB` lets one protected path through for this call (a task whose approved scope includes
it). WORKTREE must have no uncommitted changes, so the verdict belongs to one commit; `--dirty` allows them (the
baseline in the primary tree) and says so in OUT; protected paths are checked on the commits only.

Writes OUT (markdown: `# Gate: PASS|FAIL`, COMMIT, FROM, a Summary, each check's exit code and time, the protected
paths changed, and the end of each failing check's output; secret-looking lines are redacted everywhere). Prints one line.
No configured checks is a FAIL: nothing was verified. Exit 0 PASS, 1 FAIL, 2 when it cannot run (bad arguments, not a Git worktree, uncommitted changes, unreadable config).
Patterns are fnmatch globs on repository paths, where `*` also matches `/`.
"""

import fnmatch
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import factory_config  # noqa: E402

SECRETS_SH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib", "secrets.sh")
TAIL = 60


def die(msg):
    print(f"gate: {msg}", file=sys.stderr)
    sys.exit(2)


def git(worktree, *args):
    res = subprocess.run(["git", "-C", worktree, *args], capture_output=True, text=True)
    if res.returncode != 0:
        die(f"git {' '.join(args)} failed: {res.stderr.strip()}")
    return res.stdout


def redact(text):
    """Replace secret-looking lines (lib/secrets.sh); if that cannot run, keep nothing."""
    res = subprocess.run(["bash", "-c", f'. "{SECRETS_SH}" && secret_redact'], input=text, capture_output=True,
                         text=True)
    return res.stdout if res.returncode == 0 else "[REDACTED: output could not be scanned for secrets]\n"


def protected_changes(worktree, base, patterns, allowed):
    """Paths in base..HEAD that match a protected pattern and no --allow pattern, as `STATUS path` lines."""
    hits = []
    for line in git(worktree, "diff", "--name-status", "-M", f"{base}..HEAD").splitlines():
        status, *paths = line.split("\t")
        for path in paths:  # a rename or copy lists the old and the new path
            if (any(fnmatch.fnmatchcase(path, p) for p in patterns)
                    and not any(fnmatch.fnmatchcase(path, a) for a in allowed)):
                hits.append(f"{status[0]} {path}")
    return sorted(set(hits))


def run_check(worktree, command, timeout):
    start = time.monotonic()
    try:
        res = subprocess.run(["bash", "-c", command], cwd=worktree, capture_output=True, text=True,
                             timeout=timeout, stdin=subprocess.DEVNULL)
        code, output = res.returncode, res.stdout + res.stderr
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"") + (e.stderr or b"")
        code, output = 124, (out.decode(errors="replace") if isinstance(out, bytes) else out) + "\n[timed out]\n"
    return code, output, int(time.monotonic() - start)


def parse(argv):
    args = {"allow": [], "dirty": False, "config": os.path.join(".agent-workflow", "factory.yml")}
    rest = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--allow", "--config"):
            if i + 1 >= len(argv):
                die(f"{a} needs a value")
            if a == "--allow":
                args["allow"].append(argv[i + 1])
            else:
                args["config"] = argv[i + 1]
            i += 2
        elif a == "--dirty":
            args["dirty"] = True
            i += 1
        elif a.startswith("-"):
            die(f"unknown option {a}\n{__doc__.strip()}")
        else:
            rest.append(a)
            i += 1
    if len(rest) != 3:
        die(__doc__.strip())
    args["worktree"], args["base"], args["out"] = rest
    return args


def main(argv):
    args = parse(argv)
    worktree = os.path.realpath(args["worktree"])
    if not os.path.isdir(worktree):
        die(f"not a directory: {worktree}")
    try:
        cfg = factory_config.load(args["config"])
    except SystemExit as e:
        die(str(e))
    if cfg.errors:
        die("the config has errors; run factory_config.py validate")
    commit = git(worktree, "rev-parse", "HEAD").strip()
    base = git(worktree, "rev-parse", "--verify", args["base"] + "^{commit}").strip()
    dirty = git(worktree, "status", "--porcelain").strip()
    if dirty and not args["dirty"]:
        die("the worktree has uncommitted changes; commit the result first (or pass --dirty for a baseline)")
    protected = protected_changes(worktree, base, cfg.protected_paths, args["allow"])
    results = []
    for command in cfg.checks:
        code, output, seconds = run_check(worktree, command, cfg.limits["check_timeout_seconds"])
        results.append((command, code, output, seconds))
    failed = [r for r in results if r[1] != 0]
    verdict = "PASS" if results and not failed and not protected else "FAIL"  # no checks: nothing verified

    summary = [
        f"{len(results)} check{'s' if len(results) != 1 else ''}: "
        + (f"{len(failed)} failed" if failed else "all passed" if results
           else "none configured: nothing verified, so the gate fails; add checks to factory.yml"),
        "Protected paths: " + (", ".join(protected) if protected else "none changed")
        + (f" (allowed for this call: {', '.join(args['allow'])})" if args["allow"] else ""),
        f"Commit {commit[:12]}, changes since {base[:12]}" + (" plus uncommitted changes (--dirty)" if dirty else ""),
    ]
    lines = [f"# Gate: {verdict}", f"COMMIT: {commit}", f"FROM: {base}", f"WORKTREE: {worktree}",
             f"DIRTY: {'yes' if dirty else 'no'}", "", "## Summary", *[f"- {s}" for s in summary], "",
             "## Checks", "", "| # | Command | Exit | Seconds |", "| --- | --- | --- | --- |"]
    for i, (command, code, _, seconds) in enumerate(results, 1):
        shown = command.replace("|", "\\|")
        lines.append(f"| {i} | `{shown}` | {code} | {seconds} |")
    if not results:
        lines.append("| – | none configured | – | – |")
    lines += ["", "## Protected paths", "", *([f"- {p}" for p in protected] or ["None changed."])]
    for i, (command, code, output, _) in enumerate(results, 1):
        if code != 0:
            tail = "\n".join(output.rstrip().splitlines()[-TAIL:])
            lines += ["", f"## Output of check {i} (last {TAIL} lines)", "", "```text", tail, "```"]
    out = os.path.abspath(args["out"])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(redact("\n".join(lines) + "\n"))  # commands and output may hold secrets
    print(f"GATE: {verdict} ({commit[:12]}; {summary[0]}; protected: {', '.join(protected) or 'none'}) -> {out}")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
