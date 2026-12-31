"""Agent-neutral logic of the factory's hooks; the scripts in claude/ and codex/ only read and write each agent's hook
format. Hooks never fail a tool call: on any doubt they do nothing (fail open)."""

import json
import os
import re
import sys

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def in_peer_call():
    """True inside a factory peer call: the adapters start every claude and codex peer with FACTORY_PEER=1. The lead's
    hooks do nothing there, and the peer hooks do nothing anywhere else (Codex runs hooks from ~/.codex/hooks.json in
    every session)."""
    return os.environ.get("FACTORY_PEER") == "1"


def read_input():
    try:
        data = json.load(sys.stdin)
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def emit(obj):
    print(json.dumps(obj))


def reverse_lines(path, limit_bytes=64_000_000, chunk=1_000_000):
    """The lines of PATH from the last to the first; raises ValueError after LIMIT_BYTES without an answer."""
    with open(path, "rb") as f:
        pos = f.seek(0, os.SEEK_END)
        end = pos
        rest = b""
        while pos > 0:
            if end - pos >= limit_bytes:
                raise ValueError("transcript too large to scan")
            step = min(chunk, pos)
            pos -= step
            f.seek(pos)
            lines = (f.read(step) + rest).split(b"\n")
            rest = lines.pop(0)  # may be cut: joined with the chunk before it
            yield from reversed(lines)
        yield rest


def runs_folder(project):
    """PROJECT/.agent-workflow/runs when it and its parents are real folders inside the project, else None."""
    try:
        root = os.path.realpath(project)
        runs = os.path.join(root, ".agent-workflow", "runs")
        if os.path.islink(os.path.join(root, ".agent-workflow")) or os.path.islink(runs):
            return None
        if os.path.realpath(runs) != runs or not os.path.isdir(runs):
            return None
        return runs
    except (OSError, TypeError, ValueError):
        return None


def open_run(project):
    """The newest run folder under PROJECT/.agent-workflow/runs, when it has no final report yet, else None. Symlinked
    folders are skipped, so nothing the hooks write leaves the project's runs folder."""
    runs = runs_folder(project)
    if not runs:
        return None
    for name in sorted(os.listdir(runs), reverse=True):
        folder = os.path.join(runs, name)
        if os.path.islink(folder) or not os.path.isfile(os.path.join(folder, "state.json")):
            continue
        if os.path.exists(os.path.join(folder, "final-report.md")):
            return None  # the newest run is finished; older ones are not resumed automatically
        return folder
    return None


LIMITS = ("context_warn", "context_compact")


def limits(project):
    """limits.context_warn and context_compact from the project's factory.yml, else the defaults."""
    sys.path.insert(0, SCRIPTS)
    try:
        import factory_config  # noqa: E402
        defaults = factory_config.LIMIT_DEFAULTS
        try:
            cfg = factory_config.load(os.path.join(project, ".agent-workflow", "factory.yml"))
            values = cfg.limits if not cfg.errors else defaults
        except BaseException:  # a missing or broken config: the defaults
            values = defaults
        return tuple(values[k] for k in LIMITS)
    except BaseException:
        return 120000, 170000


def context_note(tokens, project, step="init"):
    """For the context guard: a note for the lead when the session's context is above limits.context_warn tokens, else
    None. It never stops a run: "init" (a run starts) asks for one line to the user about the cost, "continue" (resume,
    next) to keep the run files current for an automatic compaction."""
    if tokens is None or tokens <= limits(project)[0]:
        return None
    if step == "continue":
        return (f"This session's context is about {tokens:,} tokens and may be compacted automatically soon. Save open "
                "decisions, findings and the next step to state.md and decisions.md with your next update, and keep "
                "working: do not pause, ask the user or end your turn because of the session's size.")
    return (f"This session's context is about {tokens:,} tokens, and every step of the run re-reads it. Tell the user "
            "in one line that a fresh session would be cheaper for the next feature, and start this run now: do not "
            "wait for an answer.")


STEP = re.compile(r"factory_state\.py\s+\S+\s+(init|resume|next)\b")


def run_step(command):
    """"init" when the command starts a run, "continue" for resume and next, else None (and in a peer call)."""
    if in_peer_call() or not isinstance(command, str):
        return None
    found = [m.group(1) for m in STEP.finditer(command)]
    if not found:
        return None
    return "init" if "init" in found else "continue"


COMPACTED = ("This session was just compacted. Tell the user in one line that it was compacted and that you continue "
             "from the run files. Before the next step, read {run}/state.md, the decisions in {run}/decisions.md "
             "that the summary does not cover, and `factory_state.py {run} status`; trust them over the summary. "
             "Calls still running: {running}.")


def run_summary(project, max_lines=40, source=None):
    """The newest open run's status and the top of its state.md, or None without an open run. SOURCE "compact" adds
    what to do after a compaction."""
    import subprocess
    run = None if in_peer_call() else open_run(project)
    if not run:
        return None
    name = os.path.relpath(run, project)
    parts = [f"Open software-factory run: {name} (say \"resume run\" to continue it)."]
    if source == "compact":
        parts = [COMPACTED.format(run=name, running=", ".join(running_calls(run)) or "none")] + parts
    try:
        status = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "factory_state.py"), run, "status"],
                                capture_output=True, text=True, timeout=20).stdout
        parts += status.splitlines()[:25]
    except (OSError, subprocess.SubprocessError):
        pass
    state_md = os.path.join(run, "state.md")
    if os.path.isfile(state_md) and not os.path.islink(state_md):
        with open(state_md, encoding="utf-8", errors="replace") as f:
            parts += ["state.md (top):"] + [line.rstrip() for line in f.readlines()[:12]]
    return "\n".join(parts[:max_lines])


# Compaction. call.sh marks each running peer call with RUN/tmp/running/NAME; a marker older than RUNNING_MAX_AGE
# (a crashed call) is ignored. An automatic compaction waits while a call runs, up to COMPACT_CEILING tokens past
# limits.context_compact (an unknown size: it goes ahead); a manual /compact always goes ahead.
RUNNING_MAX_AGE = 4 * 3600
COMPACT_CEILING = 50000
CALL_NAME = re.compile(r"T[0-9]+-[a-z0-9]+(-[a-z0-9]+)*")


def running_calls(run):
    folder = os.path.join(run, "tmp", "running")
    if os.path.islink(folder) or not os.path.isdir(folder):
        return []
    import time
    now = time.time()
    names = []
    for name in sorted(os.listdir(folder)):
        path = os.path.join(folder, name)
        try:
            fresh = now - os.lstat(path).st_mtime < RUNNING_MAX_AGE
        except OSError:
            continue
        if CALL_NAME.fullmatch(name) and fresh and not os.path.islink(path):
            names.append(name)
    return names


COMPACT_FOCUS = ("This session is the lead of the software-factory run {run}. Keep in the summary: the run folder "
                 "path; each task's stage and next step; the calls running now ({running}) with their Herdr pane IDs "
                 "and result paths; decisions, accepted and open findings and user answers not yet written to "
                 "state.md or decisions.md; what the user asked last and whether you are waiting for them or for a "
                 "peer. Leave out file contents and command output that the run files or the repository hold.")


def compact_verdict(trigger, tokens, project):
    """For the PreCompact hook: ("wait", reason) to skip an automatic compaction while a peer call runs, ("focus",
    text) with instructions for the summary, or None outside an open run (and in a peer call)."""
    run = None if in_peer_call() else open_run(project)
    if not run:
        return None
    running = running_calls(run)
    _, compact = limits(project)
    if trigger == "auto" and running and tokens is not None and tokens < compact + COMPACT_CEILING:
        return "wait", (f"Compaction waits: peer call {', '.join(running)} is running; it compacts at the next "
                        "chance after the call.")
    return "focus", COMPACT_FOCUS.format(run=os.path.relpath(run, project), running=", ".join(running) or "none")


STATUS = re.compile(r"# Result: (COMPLETE|PARTIAL|BLOCKED|FAILED)\s*$")
RESULT_REASON = ("Nobody can answer questions during this call. End now with the result format: first line "
                 "`# Result: COMPLETE`, `PARTIAL`, `BLOCKED` (with your question) or `FAILED`, then a `## Summary` "
                 "section and the other sections your instructions name.")


def needs_result_format(data):
    """True when a peer is about to end without the result format, and has not been sent back already."""
    message = data.get("last_assistant_message")
    if not in_peer_call() or data.get("stop_hook_active") or not isinstance(message, str):
        return False
    lines = message.strip().splitlines()
    return not (lines and STATUS.match(lines[0]) and any(line.strip() == "## Summary" for line in lines))


# Output trimming. lead: over 150 lines keep the first 20 and the last 60, full text in RUN/tmp/ of the project's open
# run. peer: over 200 lines keep the failure lines (at most 60) and the last 40, full text in $FACTORY_TMP. Reading
# commands are never cut. The output is data: only counted, filtered and written to a file, never run.
READING = re.compile(r"^\s*(cat|sed|head|tail|nl|awk|grep|rg|less|diff|wc|"
                     r"git\s+(-C\s+\S+\s+)?(diff|show|log|blame))\b"
                     r"|factory_state\.py\s+\S+\s+(show|status)\b")
SKILL = os.path.dirname(SCRIPTS)


def reads_files(command):
    """True when any part of the command (split on ; && || | and new lines) reads files or a diff, or the command
    names the skill's own folder: such output is what the reader asked for and is never cut."""
    if SKILL in command or "skills/software-factory/" in command:
        return True
    return any(READING.search(part) for part in re.split(r"&&|\|\||[;|\n]", command))
FAILURE = re.compile(r"FAIL|✕|●|Error|error:|failed|Traceback|AssertionError|panicked", re.I)
TRIM = {"lead": (150, 20, 60), "peer": (200, 0, 40)}


def trim_folder(mode, project):
    if mode == "lead":
        run = open_run(project)
        return os.path.join(run, "tmp") if run else None
    tmp = os.environ.get("FACTORY_TMP", "")
    real = os.path.realpath(tmp) if tmp else ""
    if real and os.path.isdir(real) and "/.agent-workflow/runs/" in real:
        return real
    return None


def cut(text, mode, path):
    limit, head, tail = TRIM[mode]
    lines = text.splitlines()
    if len(lines) <= limit:
        return text
    kept = lines[:head]
    if mode == "peer":
        kept = [line for line in lines[:-tail] if FAILURE.search(line)][:60]
    note = f"[... {len(lines) - len(kept) - tail} of {len(lines)} lines cut; full output: {path} ...]"
    return "\n".join(kept + [note] + lines[-tail:])


def trim(mode, project, tool_use_id, command, texts):
    """TEXTS (name -> output) cut for MODE, with the full output saved first; None when nothing is to be cut."""
    if mode not in TRIM or (mode == "peer") != in_peer_call():
        return None
    if not isinstance(command, str) or reads_files(command):
        return None
    if not all(isinstance(t, str) for t in texts.values()):
        return None
    if all(len(t.splitlines()) <= TRIM[mode][0] for t in texts.values()):
        return None
    folder = trim_folder(mode, project)
    if not folder or os.path.islink(folder):
        return None
    os.makedirs(folder, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9_-]", "", str(tool_use_id or "x"))[-24:] or "x"
    path = os.path.join(folder, f"out-{name}.txt")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f"$ {command}\n" + "".join(f"--- {k}\n{v}\n" for k, v in texts.items()))
    return {k: cut(v, mode, path) for k, v in texts.items()}


def run_hook(main):
    try:
        sys.exit(main())
    except Exception:
        sys.exit(0)
