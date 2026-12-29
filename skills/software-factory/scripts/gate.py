#!/usr/bin/env python3
"""The factory's gate: do a commit's checks pass, and did it leave the protected paths alone?

Usage (from the project root):
  gate.py WORKTREE FROM OUT [--allow GLOB]... [--dirty] [--config CONFIG]

Runs every command in `checks` (factory.yml, read from the project, never from the worktree) with WORKTREE as the
working directory, and fails when the commits FROM..HEAD of WORKTREE change, add, delete or rename a path matching
`protected_paths`. `--allow GLOB` lets one protected path through for this call (a task whose approved scope includes
it). WORKTREE must have no uncommitted changes, so the verdict belongs to one commit; `--dirty` allows them and says
so in OUT; protected paths are checked on the commits only. FROM equal to HEAD (a baseline) has no changes to check.

A check must not change tracked files: when the tracked files differ after the checks, the gate fails, names them
and, in a clean worktree, restores them to the commit (with --dirty it leaves them). New files a check creates that
.gitignore does not cover also fail the gate; they are left in place. No configured checks is a FAIL:
nothing was verified.

Writes OUT (markdown: `# Gate: PASS|FAIL`, COMMIT, FROM, a Summary, each check's exit code, time and warnings, the
protected paths and tracked files changed, the end of each failing check's output and the warning lines of passing
ones; secret-looking lines are redacted everywhere). Prints one line. Exit 0 PASS, 1 FAIL, 2 when it cannot run (bad
arguments, not a Git worktree, uncommitted changes, unreadable config). Patterns are fnmatch globs on repository
paths, where `*` also matches `/`.
"""

import fnmatch
import hashlib
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import factory_config  # noqa: E402

SECRETS_SH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib", "secrets.sh")
TAIL = 60
WARN_LINES = 20
WARNING = re.compile(r"\bwarn(ing)?s?\b", re.IGNORECASE)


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


def tracked_state(worktree):
    """The tracked files that differ from HEAD, and a digest of those differences."""
    names = set(git(worktree, "diff", "--name-only", "HEAD").splitlines())
    digest = hashlib.sha256(git(worktree, "diff", "--binary", "HEAD").encode()).hexdigest()
    return names, digest


def untracked(worktree):
    return {line[3:] for line in git(worktree, "status", "--porcelain", "--untracked-files=all").splitlines()
            if line.startswith("?? ")}


def warnings_in(output):
    return [line for line in output.splitlines() if WARNING.search(line)]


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
    baseline = base == commit
    protected = [] if baseline else protected_changes(worktree, base, cfg.protected_paths, args["allow"])
    before, before_new = tracked_state(worktree), untracked(worktree)
    results = []
    for command in cfg.checks:
        code, output, seconds = run_check(worktree, command, cfg.limits["check_timeout_seconds"])
        results.append((command, code, output, seconds))
    after = tracked_state(worktree)
    created = sorted(untracked(worktree) - before_new)  # left in place: never delete files
    changed = sorted(after[0] ^ before[0] or after[0]) if after[1] != before[1] else []
    restored = False
    if changed and not dirty:
        git(worktree, "checkout", "--", *changed)
        restored = True
    failed = [r for r in results if r[1] != 0]
    warned = [i for i, r in enumerate(results, 1) if r[1] == 0 and warnings_in(r[2])]
    verdict = ("PASS" if results and not failed and not protected and not changed and not created
               else "FAIL")  # no checks: nothing verified

    summary = [
        f"{len(results)} check{'s' if len(results) != 1 else ''}: "
        + (f"{len(failed)} failed" if failed else "all passed" if results
           else "none configured: nothing verified, so the gate fails; add checks to factory.yml"),
        "Protected paths: " + ("not checked: FROM is the commit itself (a baseline)" if baseline
                               else ", ".join(protected) if protected else "none changed")
        + (f" (allowed for this call: {', '.join(args['allow'])})" if args["allow"] else ""),
        "Tracked files changed by the checks: " + (", ".join(changed) + (" (restored to the commit)" if restored
                                                                         else " (left as they are: --dirty)")
                                                   if changed else "none"),
        "Files created by the checks and not ignored: " + (", ".join(created) if created else "none"),
        "Warnings in passing checks: " + (", ".join(f"check {i}" for i in warned) if warned else "none found"),
        f"Commit {commit[:12]}, changes since {base[:12]}" + (" plus uncommitted changes (--dirty)" if dirty else ""),
    ]
    lines = [f"# Gate: {verdict}", f"COMMIT: {commit}", f"FROM: {base}", f"WORKTREE: {worktree}",
             f"DIRTY: {'yes' if dirty else 'no'}", "", "## Summary", *[f"- {s}" for s in summary], "",
             "## Checks", "", "| # | Command | Exit | Seconds | Warnings |", "| --- | --- | --- | --- | --- |"]
    for i, (command, code, output, seconds) in enumerate(results, 1):
        shown = command.replace("|", "\\|")
        lines.append(f"| {i} | `{shown}` | {code} | {seconds} | {len(warnings_in(output))} |")
    if not results:
        lines.append("| – | none configured | – | – | – |")
    lines += ["", "## Protected paths", "",
              *(["Not checked: a baseline has no changes."] if baseline
                else [f"- {p}" for p in protected] or ["None changed."])]
    if changed:
        lines += ["", "## Tracked files changed by the checks", "", *[f"- {p}" for p in changed], "",
                  "A check must not change tracked files (no `--fix`, no snapshot or lockfile updates)."
                  + (" They were restored to the commit." if restored else "")]
    if created:
        lines += ["", "## Files created by the checks and not ignored", "", *[f"- {p}" for p in created], "",
                  "Add them to .gitignore or change the check; they were left in place, so the worktree is not "
                  "clean for the next gate until they are removed."]
    for i, (command, code, output, _) in enumerate(results, 1):
        if code != 0:
            tail = "\n".join(output.rstrip().splitlines()[-TAIL:])
            lines += ["", f"## Output of check {i} (last {TAIL} lines)", "", "```text", tail, "```"]
        elif warnings_in(output):
            found = warnings_in(output)
            counts = {}
            for line in found:  # repeated lines once, with a count
                counts[line.strip()] = counts.get(line.strip(), 0) + 1
            unique = list(counts)
            shown = [f"{line} (x{counts[line]})" if counts[line] > 1 else line for line in unique[:WARN_LINES]]
            lines += ["", f"## Warnings of check {i} ({len(found)} lines, {len(unique)} different, first "
                          f"{WARN_LINES})", "", "```text", *shown, "```"]
    out = os.path.abspath(args["out"])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(redact("\n".join(lines) + "\n"))  # commands and output may hold secrets
    extra = (f"; tracked files changed: {', '.join(changed)}" if changed else "") + \
        (f"; files created: {', '.join(created)}" if created else "")
    print(f"GATE: {verdict} ({commit[:12]}; {summary[0]}; protected: {', '.join(protected) or 'none'}{extra}) -> {out}")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
