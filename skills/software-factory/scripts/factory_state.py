#!/usr/bin/env python3
"""The run's task state: the only writer of RUN/state.json. It refuses moves that skip a step of the flow.

Usage (RUN is the run folder, .agent-workflow/runs/RUN_ID):
  factory_state.py RUN init --base SHA [--kind feature|spec|analysis] [--fix-rounds N] [--config CONFIG]
                                                    spec and analysis runs write specs only: no tasks
  factory_state.py RUN add TASK --title TEXT --risk low|medium|high
  factory_state.py RUN call TASK TNN KIND --by AGENT[:MODEL]
                                                    KIND: impl, test, fix, review (one per peer call of the task)
  factory_state.py RUN call final TNN review --by AGENT[:MODEL]
                                                    the final review: it belongs to the run, not to a task
  factory_state.py RUN accept TASK TNN --commit SHA --from SHA
  factory_state.py RUN reject TASK TNN
  factory_state.py RUN gate TASK WORKTREE [--allow GLOB]... [--config CONFIG] [--reason TEXT]
                                                    runs gate.py on the task's commit itself (RUN/gates/TASK-rN.md);
                                                    in gate-failed on the same commit, --reason gates it again
  factory_state.py RUN apply TASK
  factory_state.py RUN reviewed TASK                every registered review and test call has a valid result
  factory_state.py RUN done TASK
  factory_state.py RUN feedback TASK FILE           the user's answer after the fix-round limit: a new budget
  factory_state.py RUN drop TASK --reason TEXT
  factory_state.py RUN wait --for TEXT | RUN resume
  factory_state.py RUN status [--html FILE]         every task, its stage and the next step; FILE: a read-only page
  factory_state.py RUN usage                        tokens and cost of the run's calls, per agent and model and per kind
                                                    of call and role, from the RESULT.usage.json files the adapters
                                                    write (claude and codex); the lead's own: lead_usage.py
  factory_state.py RUN next                         the next free call id (TNN), after every brief, result and call
  factory_state.py RUN show TNN                     a result's status line, Summary and Findings only

TASK is a task id (`01`, `02`…); TNN a call id from the handoff protocol. Stages of a task:

  planned → building → accepted → gated → applied → reviewed → done
                 ↑ reject      │ gate FAIL → gate-failed ─┐
                 └─────────────┴──── fix (accepted fix of review findings or of a failed gate) ← reviewed

`accept` needs the exact line `REVIEWED TNN: accepted` in RUN/decisions.md and the call's result in RUN/results/;
a test call's accepted commit is recorded without moving the stage (tests written before the code). `gate` runs
gate.py on WORKTREE, which must be at the task's commit, from the task's FROM commit; a gate file is never taken from
outside. `reviewed` needs a `# Result: COMPLETE` for every registered review and test call, or the line
`INCOMPLETE TNN: accepted — reason` in decisions.md for one that is not. `fix` is an `accept` of a fix call, from
`reviewed` or `gate-failed`, and counts one round; past `--fix-rounds` it is refused until `feedback` records the
user's answer. A gate that failed for a reason outside the commit (a missing `--allow`, a wrong check in the config)
may run again on the same commit with `--reason`: it is logged, counts no round, and keeps the failed report
(RUN/gates/TASK-rN-b.md…). A gate that could not run (invalid config) is refused and saves nothing: fix the
cause and run `gate` again.
Exit 0 on success, 1 when the move is refused (the message says why), 2 on bad usage, 3 when the gate ran and
FAILED (the stage gate-failed is saved).

`--by` names the entry making the call (its model empty for the CLI default); it must be an entry of the call's role
in the config `init` recorded (default .agent-workflow/factory.yml, read again at each call). Every call is a separate
instance, so the same entry may test or review a task another call of it wrote; `status --html` shows who made
each call.
"""

import html
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import factory_config  # noqa: E402
import tempfile
import time

GATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gate.py")
TASK = re.compile(r"[0-9]{2,}")
CALL = re.compile(r"T[0-9]{2,}")
SHA = re.compile(r"[0-9a-f]{7,64}")
KINDS = ("impl", "test", "fix", "review")
STATUS_LINES = {f"# Result: {s}" for s in ("COMPLETE", "PARTIAL", "BLOCKED", "FAILED")}
NEXT = {
    "planned": "brief the implementer (and testers before the code), register the call, run it",
    "building": "read the result; record REVIEWED in decisions.md; accept or reject",
    "accepted": "run gate.py on the task's commit, then `gate`",
    "gate-failed": "a fix task for the author (register a fix call), or reject and give the task again",
    "gated": "apply the range to the primary tree, run the checks, then `apply`",
    "applied": "the reviews, one call per kind (and testers' after phase only for high risk or a recorded gap); "
               "register each call; then `reviewed`",
    "reviewed": "decide on the findings: `done`, or a fix call and `accept` it as a fix",
    "done": "nothing",
    "dropped": "nothing",
}


class Refused(Exception):
    pass


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class Run:
    def __init__(self, folder):
        self.folder = os.path.abspath(folder)
        self.path = os.path.join(self.folder, "state.json")

    def load(self):
        if not os.path.exists(self.path):
            raise Refused(f"no state.json in {self.folder}: run init first")
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def save(self, state):
        fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=".state-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, sort_keys=True)
            f.write("\n")
        os.replace(tmp, self.path)

    def decisions(self):
        path = os.path.join(self.folder, "decisions.md")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return [line.rstrip("\n") for line in f]

    def result_file(self, call):
        folder = os.path.join(self.folder, "results")
        if not os.path.isdir(folder):
            return None
        names = [n for n in os.listdir(folder) if n.startswith(call + "-") and n.endswith(".md")]
        return os.path.join(folder, names[0]) if len(names) == 1 else None


def need(cond, msg):
    if not cond:
        raise Refused(msg)


def reviewed_line(run, call, verdict):
    pattern = re.compile(rf"REVIEWED {call}: {verdict} [—-] \S")  # the reason is required
    return any(pattern.match(line) for line in run.decisions())


def result_status(run, call):
    """COMPLETE, PARTIAL, BLOCKED or FAILED for a well-formed result; None when it is missing or malformed."""
    path = run.result_file(call)
    if path is None:
        return None
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = [line.rstrip("\n") for line in f]
    if not lines or lines[0] not in STATUS_LINES or "## Summary" not in lines:
        return None
    return lines[0].split(": ", 1)[1]


def incomplete_accepted(run, call):
    pattern = re.compile(rf"INCOMPLETE {call}: accepted [—-] \S")  # the reason is required
    return any(pattern.match(line) for line in run.decisions())


def task_of(state, task):
    need(task in state["tasks"], f"task {task} does not exist")
    return state["tasks"][task]


def log(t, event):
    t["history"].append(f"{now()} {event}")


def load_config(path):
    try:
        cfg = factory_config.load(path)
    except SystemExit as e:
        need(False, f"cannot read the config {path}: {e}")
    need(not cfg.errors, f"the config {path} has errors; run factory_config.py validate")
    return cfg


# A fix is made by the author of what is fixed: the implementer (code) or a tester (its tests).
ROLE_OF = {"impl": ("implementer",), "fix": ("implementer", "tester"), "test": ("tester",), "review": ("reviewer",)}


def configured(state, kind, by):
    """Refuse a --by that is not an entry of the call's role in the run's config."""
    need(state.get("config"), "this run was initialised without a config; init a new run")
    cfg = load_config(state["config"])
    roles = ROLE_OF[kind]
    pool = {e for key, items in cfg.entries.items() if key.split(".")[0] in roles for e in items}
    names = ", ".join(sorted(e[0] + (f":{e[1]}" if e[1] else "") for e in pool)) or "none"
    need(by in pool, f"{show(by)} is not a {' or '.join('roles.' + r for r in roles)} entry in {state['config']}; "
                     f"--by takes the short names used there: {names}")


def cmd_init(run, opts):
    need(not os.path.exists(run.path), "state.json exists already")
    need(SHA.fullmatch(opts.get("base", "")), "init needs --base SHA")
    kind = opts.get("kind", "feature")
    need(kind in ("feature", "spec", "analysis"), "--kind is feature, spec or analysis")
    rounds = opts.get("fix-rounds", "2")
    need(rounds.isdigit(), "--fix-rounds is a number")
    rounds = int(rounds)
    config = os.path.abspath(opts.get("config", os.path.join(".agent-workflow", "factory.yml")))
    load_config(config)
    run.save({"base": opts["base"], "kind": kind, "fix_rounds": rounds, "created": now(), "waiting": None,
              "config": config, "tasks": {}})
    return f"run initialised (base {opts['base'][:12]}, fix_rounds {rounds})"


def cmd_add(run, state, task, opts):
    need(state["kind"] == "feature", f"a {state['kind']} run writes specs only and has no tasks")
    need(TASK.fullmatch(task), "a task id is two or more digits")
    need(task not in state["tasks"], f"task {task} exists already")
    need(opts.get("risk") in ("low", "medium", "high"), "--risk is low, medium or high")
    need(opts.get("title"), "--title is required")
    state["tasks"][task] = {"title": opts["title"], "risk": opts["risk"], "stage": "planned", "calls": {},
                            "commit": None, "from": None, "tests": [], "gate": None, "rounds": 0, "budget": 0,
                            "pending": [], "feedback": [], "history": []}
    log(state["tasks"][task], "added")
    return f"task {task} added ({opts['risk']} risk)"


BY = re.compile(r"([a-z0-9][a-z0-9-]*)(?::([A-Za-z0-9][A-Za-z0-9._/-]*))?")


def show(by):
    return by[0] + (f":{by[1]}" if by[1] else " (CLI default)")


def cmd_call(run, state, task, call, kind, opts):
    final = task == "final"
    t = None if final else task_of(state, task)
    need(CALL.fullmatch(call), "a call id is T plus two or more digits")
    need(kind in KINDS, f"kind is one of {', '.join(KINDS)}, not {kind} (every kind of review is `review`)")
    m = BY.fullmatch(opts.get("by", ""))
    need(m, "call needs --by AGENT[:MODEL], the entry making the call")
    by = (m.group(1), m.group(2))
    configured(state, kind, by)
    need(all(call not in other["calls"] for other in state["tasks"].values()) and call not in state.get("final", {}),
         f"call {call} is registered already")
    if final:
        need(kind == "review", "final takes only review calls")
        need(state["tasks"] and all(other["stage"] in ("done", "dropped") for other in state["tasks"].values()),
             "the final review starts when every task is done or dropped")
        state.setdefault("final", {})[call] = list(by)
        return f"final review: call {call} registered"
    need(t["stage"] not in ("done", "dropped"), f"task {task} is {t['stage']}")
    if kind == "impl":
        need(t["stage"] in ("planned", "building"), f"an impl call needs stage planned or building, not {t['stage']}")
        t["stage"] = "building"
    elif kind == "review":
        need(t["stage"] in ("applied", "reviewed"), f"reviews start after the change is applied (stage {t['stage']})")
        t["pending"].append(call)
    elif kind == "test" and t["stage"] in ("applied", "reviewed"):
        t["pending"].append(call)  # tests after the code are awaited like reviews
    elif kind == "fix":
        need(t["stage"] in ("reviewed", "gate-failed"), f"a fix call needs stage reviewed or gate-failed, "
                                                        f"not {t['stage']}")
        need(t["rounds"] < state["fix_rounds"] + t["budget"],
             f"task {task} used its {state['fix_rounds'] + t['budget']} fix rounds: ask the user, then `feedback`")
    t["calls"][call] = kind
    t.setdefault("by", {})[call] = list(by)
    log(t, f"call {call} {kind} by {show(by)}")
    return f"task {task}: call {call} ({kind}) registered, stage {t['stage']}"


def cmd_accept(run, state, task, call, opts):
    t = task_of(state, task)
    need(call in t["calls"], f"call {call} is not registered for task {task}")
    kind = t["calls"][call]
    need(kind in ("impl", "test", "fix"), f"call {call} is a {kind}; only impl, test and fix results are accepted")
    need(run.result_file(call) is not None, f"no result for {call} in results/")
    need(reviewed_line(run, call, "accepted"), f"decisions.md has no line `REVIEWED {call}: accepted — reason` "
                                               "(at the start of a line, with a reason on the same line)")
    for key in ("commit", "from"):
        need(SHA.fullmatch(opts.get(key, "")), f"accept needs --{key} SHA")
    if kind == "test":
        t["tests"].append({"call": call, "commit": opts["commit"], "from": opts["from"]})
        log(t, f"tests {call} accepted {opts['from'][:12]}..{opts['commit'][:12]}")
        return f"task {task}: tests from {call} accepted (stage {t['stage']} unchanged)"
    if kind == "impl":
        need(t["stage"] == "building", f"an impl result is accepted in stage building, not {t['stage']}")
    else:
        need(t["stage"] in ("reviewed", "gate-failed"), f"a fix is accepted in stage reviewed or gate-failed, "
                                                        f"not {t['stage']}")
        t["rounds"] += 1
    t.update(stage="accepted", commit=opts["commit"], gate=None)
    t["from"] = opts["from"]
    log(t, f"{kind} {call} accepted {opts['from'][:12]}..{opts['commit'][:12]}")
    return f"task {task}: {kind} {call} accepted, stage accepted; run gate.py on {opts['commit'][:12]}"


def cmd_reject(run, state, task, call):
    t = task_of(state, task)
    need(call in t["calls"], f"call {call} is not registered for task {task}")
    need(reviewed_line(run, call, "rejected"), f"decisions.md has no line `REVIEWED {call}: rejected — reason`")
    if t["calls"][call] == "impl":
        need(t["stage"] == "building", f"stage is {t['stage']}")
    if call in t["pending"]:
        t["pending"].remove(call)  # a rejected after-test is not awaited: a new call replaces it
    log(t, f"{t['calls'][call]} {call} rejected")
    return f"task {task}: {call} rejected, stage {t['stage']}"


def read_gate(path):
    need(os.path.isfile(path), f"no gate file {path}")
    head = {}
    with open(path, encoding="utf-8") as f:
        for i, line in enumerate(f):
            line = line.rstrip("\n")
            if i == 0:
                m = re.fullmatch(r"# Gate: (PASS|FAIL)", line)
                need(m, f"{path} does not start with `# Gate: PASS|FAIL`")
                head["verdict"] = m.group(1)
            elif not line:
                break
            elif ": " in line:
                key, value = line.split(": ", 1)
                head[key] = value
    return head


def cmd_gate(run, state, task, worktree, opts):
    t = task_of(state, task)
    again = t["stage"] == "gate-failed"
    need(t["stage"] == "accepted" or again, f"the gate runs in stage accepted, not {t['stage']}")
    need(not again or opts.get("reason"), "a gate again in stage gate-failed needs --reason (why the commit may pass)")
    need(os.path.isdir(worktree), f"no worktree {worktree}")
    head_commit = subprocess.run(["git", "-C", worktree, "rev-parse", "HEAD"], capture_output=True, text=True)
    need(head_commit.returncode == 0, f"{worktree} is not a Git worktree")
    need(head_commit.stdout.strip().startswith(t["commit"]) or t["commit"].startswith(head_commit.stdout.strip()),
         f"{worktree} is at {head_commit.stdout.strip()[:12]}, not the task's commit {t['commit'][:12]}")
    os.makedirs(os.path.join(run.folder, "gates"), exist_ok=True)
    path = os.path.join(run.folder, "gates", f"{task}-r{t['rounds']}.md")
    suffix = 0
    while again and os.path.exists(path):
        suffix += 1
        path = os.path.join(run.folder, "gates", f"{task}-r{t['rounds']}-{chr(ord('a') + suffix)}.md")
    cmd = [sys.executable, GATE, worktree, t["from"], path]
    allowed = opts.get("allow", [])
    for glob in allowed:
        cmd += ["--allow", glob]
    if opts.get("config"):
        cmd += ["--config", opts["config"]]
    res = subprocess.run(cmd, capture_output=True, text=True)
    need(res.returncode in (0, 1), f"the gate could not run: {res.stderr.strip()}")
    head = read_gate(path)
    need(head.get("COMMIT", "").startswith(t["commit"]) or t["commit"].startswith(head.get("COMMIT", "-")),
         f"the gate tested {head.get('COMMIT', '?')[:12]}, not the task's commit {t['commit'][:12]}")
    need(head.get("DIRTY") == "no", "the gate ran on a tree with uncommitted changes")
    need(head["verdict"] == ("PASS" if res.returncode == 0 else "FAIL"), "the gate's report and exit code disagree")
    t["gate"] = {"verdict": head["verdict"], "file": path}
    t["stage"] = "gated" if head["verdict"] == "PASS" else "gate-failed"
    log(t, f"gate {head['verdict']}" + (f" (allowed {', '.join(allowed)})" if allowed else "")
        + (f" again: {opts['reason']}" if again else ""))
    return f"task {task}: gate {head['verdict']}, stage {t['stage']} ({res.stdout.strip()})"


def cmd_apply(run, state, task):
    t = task_of(state, task)
    need(t["stage"] == "gated", f"apply needs a passed gate (stage gated), not {t['stage']}")
    t["stage"] = "applied"
    t["pending"] = []
    log(t, "applied")
    return f"task {task}: applied; now the reviews (testers' after phase only for high risk or a gap)"


def cmd_reviewed(run, state, task):
    t = task_of(state, task)
    need(t["stage"] == "applied", f"reviewed needs stage applied, not {t['stage']}")
    need(any(t["calls"][c] == "review" for c in t["pending"]), "no review call is registered for this round")
    missing = [c for c in t["pending"] if result_status(run, c) is None]
    need(not missing, f"missing or malformed results: {', '.join(missing)}")
    short = [c for c in t["pending"] if result_status(run, c) != "COMPLETE" and not incomplete_accepted(run, c)]
    need(not short, f"results not COMPLETE: {', '.join(short)}; call again, or record `INCOMPLETE TNN: accepted — "
                    "reason` in decisions.md (missing coverage goes into the final report)")
    t["stage"] = "reviewed"
    log(t, "reviewed: " + ", ".join(t["pending"]))
    return f"task {task}: every review and test result is in, stage reviewed"


def cmd_done(run, state, task):
    t = task_of(state, task)
    need(t["stage"] == "reviewed", f"done needs stage reviewed, not {t['stage']}")
    t["stage"] = "done"
    log(t, "done")
    return f"task {task}: done"


def cmd_feedback(run, state, task, path):
    t = task_of(state, task)
    need(t["stage"] in ("reviewed", "gate-failed"), f"feedback applies in stage reviewed or gate-failed, "
                                                     f"not {t['stage']}")
    need(t["rounds"] >= state["fix_rounds"] + t["budget"], "the task still has fix rounds left")
    need(os.path.isfile(path), f"no feedback file {path}")
    t["budget"] += state["fix_rounds"]
    t["feedback"].append(os.path.abspath(path))
    log(t, f"feedback {os.path.basename(path)}: {state['fix_rounds']} more rounds")
    return f"task {task}: feedback recorded, {state['fix_rounds']} more fix rounds"


def cmd_drop(run, state, task, opts):
    t = task_of(state, task)
    need(t["stage"] not in ("done", "dropped"), f"task {task} is {t['stage']}")
    need(opts.get("reason"), "drop needs --reason")
    t["stage"] = "dropped"
    log(t, f"dropped: {opts['reason']}")
    return f"task {task}: dropped"


def status_rows(state):
    for task, t in sorted(state["tasks"].items()):
        limit = state["fix_rounds"] + t["budget"]
        yield task, t, f"{t['rounds']}/{limit}", NEXT[t["stage"]]


def cmd_status(run, state, opts):
    lines = [f"base {state['base'][:12]}, {state['kind']} run, fix_rounds {state['fix_rounds']}"]
    if state.get("waiting"):
        lines.append(f"WAITING for the user: {state['waiting']['for']} (since {state['waiting']['since']})")
    for task, t, rounds, nxt in status_rows(state):
        lines.append(f"{task} {t['stage']:<11} risk={t['risk']:<6} rounds={rounds:<5} {t['title']} -> {nxt}")
    for call, by in sorted(state.get("final", {}).items()):
        lines.append(f"final review {call} by {show(tuple(by))}: {result_status(run, call) or 'no result yet'}")
    totals = usage_rows(run)
    if totals:
        calls = sum(r["calls"] for r in totals.values())
        lines.append(f"usage: {calls} calls with a report, {cost_text(totals)} (details: usage)")
    if opts.get("html"):
        write_html(run, state, opts["html"])
        lines.append(f"page written: {os.path.abspath(opts['html'])}")
    return "\n".join(lines)


USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def usage_rows(run, per_role=False):
    """Sum RUN/results/*.usage.json per agent (from the file name) and model (from the file), or PER_ROLE: per kind of
    call and role, the middle of the file name (TNN-TYPE-ROLE-AGENT)."""
    folder = os.path.join(run.folder, "results")
    totals = {}
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        path = os.path.join(folder, name)
        if not name.endswith(".usage.json") or os.path.islink(path):
            continue
        try:
            with open(path, encoding="utf-8") as f:
                u = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(u, dict):
            continue
        agent = name[: -len(".usage.json")].rsplit("-", 1)[-1]
        models = u.get("models") if isinstance(u.get("models"), list) else []
        key = (agent, ",".join(str(m) for m in models) or "?")
        if per_role:
            key = ("-".join(name[: -len(".usage.json")].split("-")[1:-1]) or "?",)
        row = totals.setdefault(key, {"calls": 0, "cost_usd": 0.0, "unpriced": 0, **{k: 0 for k in USAGE_FIELDS}})
        row["calls"] += 1
        for k in USAGE_FIELDS:
            row[k] += int(u.get(k) or 0) if isinstance(u.get(k), (int, float)) else 0
        if isinstance(u.get("cost_usd"), (int, float)):
            row["cost_usd"] += u["cost_usd"]
        else:
            row["unpriced"] += 1
    return totals


def cost_text(totals):
    """The summed cost, saying when some calls reported none (Codex reports tokens only)."""
    cost = sum(r["cost_usd"] for r in totals.values())
    calls = sum(r["calls"] for r in totals.values())
    unpriced = sum(r["unpriced"] for r in totals.values())
    if unpriced == calls:
        return "cost n/a"
    return f"${cost:.2f}" + (f" for priced calls ({unpriced} without a cost)" if unpriced else "")


def cmd_next(run):
    used = [0]
    for sub in ("briefs", "results"):
        folder = os.path.join(run.folder, sub)
        for name in os.listdir(folder) if os.path.isdir(folder) else []:
            m = re.match(r"T(\d+)-", name)
            if m:
                used.append(int(m.group(1)))
    if os.path.exists(os.path.join(run.folder, "state.json")):
        for task in run.load().get("tasks", {}).values():
            used += [int(c[1:]) for c in task.get("calls", {}) if re.fullmatch(r"T\d+", c)]
        used += [int(c[1:]) for c in run.load().get("final", {}) if re.fullmatch(r"T\d+", c)]
    return f"T{max(used) + 1:02d}"


SHOWN = ("## Summary", "## Findings")


def cmd_show(run, call):
    need(re.fullmatch(r"T\d+", call), f"{call} is not a call id (TNN)")
    folder = os.path.join(run.folder, "results")
    need(not os.path.islink(folder), "RUN/results is a symlink")
    names = [n for n in (os.listdir(folder) if os.path.isdir(folder) else [])
             if n.startswith(call + "-") and n.endswith(".md")]
    need(len(names) == 1, f"{len(names)} results for {call}")
    path = os.path.join(folder, names[0])
    need(not os.path.islink(path), f"{names[0]} is a symlink")
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    out, keep = [names[0], lines[0] if lines else "(empty)"], False
    for line in lines[1:]:
        if line.startswith("## "):
            keep = line.strip() in SHOWN
        if keep:
            out.append(line)
    return "\n".join(out)


def cmd_usage(run):
    totals = usage_rows(run)
    if not totals:
        return "no usage recorded (claude and codex calls report it)"
    lines = []
    rows = sorted(totals.items()) + [None] + sorted(usage_rows(run, per_role=True).items())
    for row in rows:
        if row is None:
            lines.append("per kind of call and role:")
            continue
        key, r = row
        priced = r["calls"] - r["unpriced"]
        cost = (f"${r['cost_usd']:.2f}" + (f" ({r['unpriced']} without a cost)" if r["unpriced"] else "")
                if priced else "cost n/a")
        lines.append(f"{' '.join(key)}: {r['calls']} calls, input {r['input_tokens']}, output {r['output_tokens']}, "
                     f"cache write {r['cache_creation_input_tokens']}, cache read {r['cache_read_input_tokens']}, "
                     + cost)
    lines.append(f"total {cost_text(totals)} as reported by the CLI (API prices; a plan's limit may weigh tokens "
                 "otherwise)")
    return "\n".join(lines)


def write_html(run, state, out):
    e = html.escape
    rows = []
    for task, t, rounds, nxt in status_rows(state):
        calls = ", ".join(f"{c} {k}" + (f" by {show(tuple(t['by'][c]))}" if c in t.get("by", {}) else "")
                          + ("" if run.result_file(c) else " (no result)") for c, k in t["calls"].items())
        gate = t["gate"]["verdict"] if t.get("gate") else ""
        rows.append(f"<tr class='{e(t['stage'])}'><td>{e(task)}</td><td>{e(t['title'])}</td><td>{e(t['stage'])}</td>"
                    f"<td>{e(t['risk'])}</td><td>{e(gate)}</td><td>{e(rounds)}</td><td>{e(calls)}</td>"
                    f"<td>{e(nxt)}</td></tr>")
    waiting = (f"<p class='wait'>Waiting for the user: {e(state['waiting']['for'])}</p>"
               if state.get("waiting") else "")
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Factory run {e(os.path.basename(run.folder))}</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<style>body{{font:14px system-ui,sans-serif;margin:2rem}}table{{border-collapse:collapse}}
td,th{{border:1px solid #ccc;padding:.3rem .6rem;text-align:left}}.done td{{background:#e9f7ec}}
.gate-failed td,.dropped td{{background:#fbeaea}}.wait{{font-weight:bold}}</style></head><body>
<h1>Run {e(os.path.basename(run.folder))}</h1>
<p>Base {e(state['base'][:12])} · {e(state['kind'])} run · fix rounds {e(str(state['fix_rounds']))} ·
generated {e(now())} (static: run <code>status --html</code> again to refresh)</p>{waiting}
<table><tr><th>Task</th><th>Title</th><th>Stage</th><th>Risk</th><th>Gate</th><th>Rounds</th><th>Calls</th>
<th>Next</th></tr>
{''.join(rows)}
</table></body></html>
"""
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)


REPEATED = ("--allow",)


def parse_opts(args):
    pos, opts = [], {}
    i = 0
    while i < len(args):
        if args[i].startswith("--"):
            if i + 1 >= len(args):
                raise SystemExit(f"{args[i]} needs a value")
            if args[i] in REPEATED:
                opts.setdefault(args[i][2:], []).append(args[i + 1])
            else:
                opts[args[i][2:]] = args[i + 1]
            i += 2
        else:
            pos.append(args[i])
            i += 1
    return pos, opts


def main(argv):
    if len(argv) < 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    run = Run(argv[1])
    cmd = argv[2]
    try:
        pos, opts = parse_opts(argv[3:])
    except SystemExit as e:
        print(f"factory_state: {e}", file=sys.stderr)
        return 2
    arity = {"init": 0, "add": 1, "call": 3, "accept": 2, "reject": 2, "gate": 2, "apply": 1, "reviewed": 1,
             "done": 1, "feedback": 2, "drop": 1, "wait": 0, "resume": 0, "status": 0, "usage": 0, "next": 0,
             "show": 1}
    if cmd not in arity or len(pos) != arity[cmd]:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    try:
        if cmd == "init":
            print(cmd_init(run, opts))
            return 0
        if cmd == "usage":
            print(cmd_usage(run))
            return 0
        if cmd == "next":
            print(cmd_next(run))
            return 0
        if cmd == "show":
            print(cmd_show(run, pos[0]))
            return 0
        state = run.load()
        if cmd == "status":
            print(cmd_status(run, state, opts))
            return 0
        if cmd == "wait":
            need(opts.get("for"), "wait needs --for TEXT")
            state["waiting"] = {"for": opts["for"], "since": now()}
            msg = f"waiting for the user: {opts['for']}"
        elif cmd == "resume":
            need(state.get("waiting"), "the run is not waiting")
            state["waiting"] = None
            msg = "resumed"
        else:
            handlers = {
                "add": lambda: cmd_add(run, state, pos[0], opts),
                "call": lambda: cmd_call(run, state, *pos, opts),
                "accept": lambda: cmd_accept(run, state, pos[0], pos[1], opts),
                "reject": lambda: cmd_reject(run, state, *pos),
                "gate": lambda: cmd_gate(run, state, pos[0], pos[1], opts),
                "apply": lambda: cmd_apply(run, state, pos[0]),
                "reviewed": lambda: cmd_reviewed(run, state, pos[0]),
                "done": lambda: cmd_done(run, state, pos[0]),
                "feedback": lambda: cmd_feedback(run, state, *pos),
                "drop": lambda: cmd_drop(run, state, pos[0], opts),
            }
            msg = handlers[cmd]()
        run.save(state)
        print(msg)
        return 3 if cmd == "gate" and state["tasks"][pos[0]]["stage"] == "gate-failed" else 0
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
