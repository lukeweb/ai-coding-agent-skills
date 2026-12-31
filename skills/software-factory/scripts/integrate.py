#!/usr/bin/env python3
"""Integrate one accepted `write` result in one command, after the lead has read its diff and decided.

Usage (from the project root):
  integrate.py RUN TASK TNN WORKTREE FROM [--allow GLOB]... -- PATH...

Needs the call registered (factory_state.py call) and `REVIEWED TNN: accepted — reason` in RUN/decisions.md. PATHs are
the files the lead reviewed, relative to WORKTREE; FROM is the commit the worktree is at (its seed, or the result a
fix builds on). In order, stopping at the first failure:

  1. WORKTREE holds changes in exactly the PATHs (empty untracked dotfiles, a sandbox's placeholders, are named and left
     alone), and is not the project's own tree;
  2. stage them, check-staged.sh, commit on the worktree's branch (`result: TNN`, or `fix: TNN`), project hooks off;
  3. factory_state.py accept. Tests written before the code stop here: they are applied together with the code. Tests
     written after the code stop here too: run their gate and apply them yourself (references/build.md, Testing);
  4. factory_state.py gate, with each --allow;
  5. apply to the project's own tree, uncommitted: for an impl result first the task's accepted before-tests, then the
     result; for a fix only its own range. If one patch does not apply, those of this command are taken back;
  6. factory_state.py apply.

It never commits in the project's own tree. Exit 0 done, 1 stopped (the message says where and what is left), 2 bad
usage, 3 the gate FAILED.
"""

import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SHA = re.compile(r"[0-9a-f]{7,64}")


class Stop(Exception):
    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def run(cmd, cwd=None, data=None):
    return subprocess.run(cmd, cwd=cwd, input=data, capture_output=True)


def text(raw):
    return raw.decode("utf-8", "replace").strip()


def git(cwd, *args, data=None):
    res = run(["git", "-C", cwd, *args], data=data)
    if res.returncode != 0:
        raise Stop(f"git {args[0]} failed: {text(res.stderr)}")
    return res.stdout


def names(raw):
    return [os.fsdecode(n) for n in raw.split(b"\0") if n]


def state(run_dir, *args):
    res = run([sys.executable, "-I", os.path.join(HERE, "factory_state.py"), run_dir, *args])
    if res.returncode not in (0, 3):
        raise Stop(text(res.stderr) or text(res.stdout))
    print(text(res.stdout))
    return res.returncode


def load(run_dir):
    try:
        with open(os.path.join(run_dir, "state.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise Stop(f"cannot read the run's state: {e}")


def changed(worktree):
    """Changed and untracked files, and apart from them the empty untracked dotfiles a sandbox leaves."""
    tracked = names(git(worktree, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
    untracked = names(git(worktree, "ls-files", "--others", "--exclude-standard", "-z"))
    empty = {n for n in untracked if os.path.basename(n).startswith(".") and "/" not in n
             and not os.path.islink(os.path.join(worktree, n)) and os.path.isfile(os.path.join(worktree, n))
             and os.path.getsize(os.path.join(worktree, n)) == 0}
    return set(tracked) | set(untracked), empty


def commit(worktree, paths, message):
    files, empty = changed(worktree)
    left = sorted(empty - paths)
    extra = sorted(files - paths - empty)
    if extra:
        raise Stop("changed files that are not in PATHS (review them, or reject the result): " + ", ".join(extra))
    if paths - files:
        raise Stop("PATHS without a change: " + ", ".join(sorted(paths - files)))
    git(worktree, "add", "-A", "--", *[f":(literal){p}" for p in sorted(paths)])
    staged = set(names(git(worktree, "diff", "--cached", "--name-only", "--no-renames", "-z")))
    if staged != paths:
        raise Stop("the staged files are not exactly PATHS: " + ", ".join(sorted(staged ^ paths)))
    check = run(["bash", os.path.join(HERE, "check-staged.sh")], cwd=worktree)
    if check.returncode != 0:
        raise Stop("check-staged.sh: " + (text(check.stdout) or text(check.stderr)))
    git(worktree, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", message)
    if left:
        print("left alone (empty sandbox placeholders): " + ", ".join(left))
    return text(git(worktree, "rev-parse", "HEAD"))


def apply(root, ranges):
    patches = [git(root, "diff", "--binary", "--no-ext-diff", "--no-textconv", a, b) for a, b in ranges]
    done = []
    for (a, b), patch in zip(ranges, patches):
        if not patch.strip():
            continue
        try:
            git(root, "apply", "--check", data=patch)
            git(root, "apply", data=patch)
        except Stop as e:
            for earlier in reversed(done):
                git(root, "apply", "-R", data=earlier)
            raise Stop(f"{a[:12]}..{b[:12]} does not apply to the project's tree, nothing was changed there: {e}")
        done.append(patch)


def integrate(run_dir, task, call, worktree, base, allow, paths):
    root = os.path.realpath(text(git(".", "rev-parse", "--show-toplevel")))
    worktree = os.path.realpath(worktree)
    if not os.path.isdir(worktree) or os.path.realpath(text(git(worktree, "rev-parse", "--show-toplevel"))) != worktree:
        raise Stop(f"{worktree} is not the top folder of a Git worktree")
    if worktree == root or os.path.realpath(os.getcwd()) != root:
        raise Stop("run this from the project root, with another worktree as WORKTREE")
    head = text(git(worktree, "rev-parse", "HEAD"))
    if not head.startswith(base):
        raise Stop(f"the worktree is at {head[:12]}, not at FROM {base[:12]}")
    data = load(run_dir)
    t = data.get("tasks", {}).get(task) or {}
    kind = t.get("calls", {}).get(call)
    if kind not in ("impl", "test", "fix"):
        raise Stop(f"{call} is not a registered impl, test or fix call of task {task}")
    try:
        with open(os.path.join(run_dir, "decisions.md"), encoding="utf-8") as f:
            decided = any(re.match(rf"REVIEWED {call}: accepted [—-] \S", line) for line in f)
    except OSError:
        decided = False
    if not decided:
        raise Stop(f"decisions.md has no line `REVIEWED {call}: accepted — reason`: read the diff and decide first")

    result = commit(worktree, paths, f"{'fix' if kind == 'fix' else 'result'}: {call}")
    print(f"{call}: committed {head}..{result}")
    state(run_dir, "accept", task, call, "--commit", result, "--from", head)
    if kind == "test":
        after = t.get("stage") in ("applied", "reviewed")
        print("next: run the gate on the after-tests and apply them yourself" if after else
              "not applied: before-tests are applied together with the code")
        return 0
    options = [x for glob in allow for x in ("--allow", glob)]
    if data.get("config"):
        options += ["--config", data["config"]]
    if state(run_dir, "gate", task, worktree, *options) == 3:
        return 3
    if kind == "fix" and not any(h.endswith(" applied") for h in t.get("history", [])):
        raise Stop("gate PASS, but the task's code was never applied (its first gate failed): apply its before-tests, "
                   "the result and this fix in order, then `factory_state.py apply`")
    ranges = [(x["from"], x["commit"]) for x in t.get("tests", [])] if kind == "impl" else []
    apply(root, ranges + [(head, result)])
    state(run_dir, "apply", task)
    return 0


def main(argv):
    if "--" not in argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    cut = argv.index("--")
    args, paths, pos, allow = argv[1:cut], argv[cut + 1:], [], []
    while args:
        if args[0] == "--allow" and len(args) > 1:
            allow.append(args[1])
            args = args[2:]
        else:
            pos.append(args.pop(0))
    if len(pos) != 5 or not paths or any(p.startswith("--") for p in pos) or not SHA.fullmatch(pos[4]):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        return integrate(os.path.abspath(pos[0]), pos[1], pos[2], pos[3], pos[4], allow,
                         {os.path.normpath(p) for p in paths})
    except Stop as e:
        print(f"stopped: {e}", file=sys.stderr)
        return e.code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
