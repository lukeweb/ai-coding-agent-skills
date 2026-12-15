#!/usr/bin/env python3
"""Block AI coding agents from reading or leaking secrets.

Reads one pre-tool-use hook event (JSON) on stdin.
Exit 0: no objection. Exit 2: blocked, with the reason on stderr.
Anything unexpected (bad input, internal error) also exits 2, so the guard fails closed.

This is a guardrail against accidents, not a sandbox: it cannot see what a program opens
by itself. See README.md for the limits. Standard library only, Python 3.8+.
"""

import fnmatch
import glob
import json
import os
import re
import shlex
import signal
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))

# ---- What counts as a secret. Project exceptions go in the `allow` file, not here. ----

SECRET_NAMES = [
    ".env", ".env.*", "[!.]*.env", ".envrc",
    "[!.]*.pem", "[!.]*.key", "*.p12", "*.pfx", "*.jks", "*.keystore",
    "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*",
    ".netrc", ".npmrc", ".pypirc", ".pgpass", ".git-credentials", ".htpasswd",
    "credentials.json", ".credentials.json", "service-account*.json", "secrets.y*ml",
]
SECRET_DIRS = {".ssh", ".aws", ".kube", ".gnupg"}
SECRET_PATH_PARTS = [
    "/.config/gh/", "/.config/gcloud/", "/.docker/config.json", "/.codex/auth.json",
    "/.gemini/oauth_creds.json",
]
# Templates and public keys stay readable. `process.env` is code, not a file.
SAFE_NAMES = ["*.example", "*.sample", "*.template", "*.dist", "*.pub",
              "example.env", "sample.env", "process.env", "import.meta.env"]

# Well-known token formats only: an ordinary password cannot be recognised by its shape.
TOKENS = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"sk-[A-Za-z0-9_-]{20,}|sk_(?:live|test)_[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{30,}"
    r"|github_pat_[A-Za-z0-9_]{30,}|glpat-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}"
    r"|AIza[A-Za-z0-9_-]{35}|xox[abprs]-[A-Za-z0-9-]{10,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.)"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----")

SECRET_VAR = re.compile(
    r"\$(?:\{(?P<a>\w+)\}|(?P<b>\w+))")
SECRET_VAR_NAME = re.compile(
    r"TOKEN|SECRET|PASSW|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY|CREDENTIAL", re.I)

# Names such as MAX_TOKENS or TOKEN_URL describe a secret but do not hold one.
HARMLESS_VAR_NAME = re.compile(r"MAX|COUNT|LIMIT|LENGTH|EXPIR|_(URL|PATH|FILE|DIR|NAME|TYPE)$", re.I)

# Commands that print credentials or a whole environment (matched on their first words).
PRINTERS = [
    "gh auth token", "gcloud auth print-access-token", "gcloud auth print-identity-token",
    "aws configure get", "aws configure export-credentials", "aws secretsmanager get-secret-value",
    "git credential fill", "kubectl get secret", "kubectl get secrets", "op read", "pass show",
    "vault read", "vault kv get", "heroku config", "security find-generic-password",
]

# These may name a secret file because they do not show its contents.
NAME_ONLY = {"ls", "test", "[", "[[", "stat", "echo", "printf", "chmod", "cd", "basename",
             "dirname", "realpath", "readlink", "which", "type"}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "fish"}
INTERPRETERS = re.compile(r"^(python[\d.]*|node|ruby|perl|php|deno|bun)$")
WRAPPERS = {"sudo", "command", "exec", "time", "nohup", "nice", "builtin", "xargs", "then",
            "do", "else", "if", "while", "until", "!", "{"}
MODIFIERS = {"rm", "mv", "cp", "sed", "tee", "truncate", "ln", "touch", "dd", "install", "chmod"}
PATH_KEYS = ("file_path", "filePath", "path", "notebook_path", "absolute_path", "glob")
COMMAND_KEYS = ("command", "cmd", "script")

# Stop before the agent's own hook timeout (60 s in the examples): some agents run the command
# anyway when a hook times out.
TIME_LIMIT = 40
MAX_COMMAND = 1000000

HINT = ("Do not look for another way to read it. Use the variable names or a template such as "
        ".env.example, or ask the user to handle the value.")


class Blocked(Exception):
    pass


def block(what, hint=HINT):
    raise Blocked("%s. %s" % (what, hint))


# ---- Paths ----

def load_allow():
    try:
        with open(os.path.join(HERE, "allow"), encoding="utf-8") as f:
            return [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    except FileNotFoundError:
        return []


ALLOW = load_allow()


def allowed(path):
    folder = os.path.realpath(os.path.dirname(path))
    rel = os.path.relpath(os.path.join(folder, os.path.basename(path)), os.path.dirname(HERE))
    return any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(os.path.basename(path), g) for g in ALLOW)


def absolute(path, cwd):
    path = re.sub(r"^\$(HOME\b|\{HOME\})", "~", path)
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(path)))


def looks_secret(path):
    name = os.path.basename(path).lower()
    if any(fnmatch.fnmatchcase(name, p) for p in SAFE_NAMES):
        return False
    low = path.lower()
    return (any(fnmatch.fnmatchcase(name, p) for p in SECRET_NAMES)
            or bool(SECRET_DIRS & set(low.split("/")))
            or any(p in low + "/" or low.endswith(p) for p in SECRET_PATH_PARTS)
            or re.match(r"^/proc/[^/]+/environ$", low) is not None)


def is_secret(path, cwd):
    if not path or "\0" in path or len(path) > 4096:
        return False
    full = absolute(path, cwd)
    if allowed(full):
        return False
    return looks_secret(full) or looks_secret(os.path.realpath(full))


def braces(word, depth=0):
    m = re.search(r"\{([^{}]*,[^{}]*)\}", word)
    if not m or depth > 4:
        return [word]
    return [w for part in m.group(1).split(",")
            for w in braces(word[:m.start()] + part + word[m.end():], depth + 1)]


def secret_in_word(word, cwd):
    """Return the secret path a shell word refers to, or None. Handles --opt=path, globs, braces."""
    candidates = [word]
    if "=" in word:
        candidates.append(word.split("=", 1)[1])
    if word.startswith("@"):  # curl -d @file
        candidates.append(word[1:])
    if "=@" in word:  # curl -F f=@file
        candidates.append(word.split("=@", 1)[1])
    for cand in candidates:
        for w in braces(cand):
            if is_secret(w, cwd):
                return w
            if re.search(r"[*?\[]", w):
                for hit in glob.glob(absolute(w, cwd))[:2000]:
                    if is_secret(hit, cwd):
                        return os.path.relpath(hit, cwd)
    return None


def in_guard(path, cwd):
    full = os.path.realpath(absolute(path, cwd))
    return full == HERE or full.startswith(HERE + os.sep)


# ---- Git ----

def git(args, cwd):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    p = subprocess.run(["git", "-c", "core.quotePath=false"] + args, cwd=cwd, env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       timeout=15)
    return p.returncode, p.stdout.decode("utf-8", "replace")


def git_names(args, cwd):
    """File names printed by a git command, as absolute paths; None if git failed."""
    rc, top = git(["rev-parse", "--show-toplevel"], cwd)
    if rc:
        return None
    rc, out = git(args, cwd)
    return None if rc else [os.path.join(top.strip(), n) for n in out.split("\n") if n]


def secrets_of(names, cwd):
    return sorted({os.path.relpath(n, cwd) for n in names if is_secret(n, cwd)})


def tracked_secrets(cwd):
    return secrets_of(git_names(["ls-files", "--full-name", ":/"], cwd) or [], cwd)


def is_exclude(arg):
    return re.match(r"^:(/?[!^]|\([^)]*\bexclude\b)", arg) is not None


def scan_text(label, numbered_lines):
    for number, line in numbered_lines:
        if TOKENS.search(line):
            block("%s:%d contains what looks like a token or private key" % (label, number),
                  "Remove it (and tell the user, it may need rotating) before staging or committing. "
                  "For a fake test value, the user can add the file to .secret-guard/allow.")


def check_staged(args, cwd):
    # -a / -am also commits unstaged changes to tracked files.
    every = any(a == "--all" or re.match(r"^-[a-zA-Z]*a", a) for a in args)
    base = ["diff", "HEAD" if every else "--cached", "--no-ext-diff", "--no-textconv"]
    found = secrets_of(git_names(base + ["--name-only", "--diff-filter=d"], cwd) or [], cwd)
    if found:
        block("this commit would include secret files: " + ", ".join(found[:5]),
              "Unstage them with `git restore --staged <file>` and tell the user.")
    rc, out = git(base + ["-U0", "--no-color", "--no-prefix"], cwd)
    if rc:
        return  # not a repository, or no commit yet with -a: git add was already checked
    name, number, lines = "", 0, {}
    for ln in out.split("\n"):
        if ln.startswith("+++ "):
            name = ln[4:].rstrip("\t")
        elif ln.startswith("@@"):
            m = re.search(r"\+(\d+)", ln)
            number = int(m.group(1)) if m else 0
        elif ln.startswith("+"):
            lines.setdefault(name, []).append((number, ln[1:]))
            number += 1
    _, top = git(["rev-parse", "--show-toplevel"], cwd)
    for name, numbered in lines.items():
        if not allowed(os.path.join(top.strip(), name)):
            scan_text(name, numbered)


def check_add(args, cwd):
    paths = [a for a in args if not a.startswith("-")]
    if not paths and not {"-A", "--all", "-u", "--update"} & set(args):
        return
    spec = paths or [":/"]
    names = git_names(["ls-files", "-m", "-o", "--exclude-standard", "--full-name", "--"] + spec, cwd)
    found = secrets_of(names or [], cwd)
    if found:
        block("git add would stage secret files: " + ", ".join(found[:5]),
              "Stage explicit paths without them, and suggest adding them to .gitignore.")
    for full in names or []:
        if allowed(full) or not os.path.isfile(full) or os.path.getsize(full) > 2000000:
            continue
        with open(full, encoding="utf-8", errors="replace") as f:
            scan_text(os.path.relpath(full, cwd), enumerate(f, 1))


NO_CONTENT = re.compile(r"^--(name-only|name-status|stat|shortstat|numstat|dirstat|summary|quiet|raw|check)\b")
DROP = re.compile(r"^(-p|-u|-s|-W|-U\d*|--patch.*|--unified.*|--output.*|--ext-diff|--textconv|--color.*|"
                  r"--word-diff.*|--function-context|--no-patch|--cc|-c|--oneline|--format.*|--pretty.*|--graph)$")


def check_content_diff(sub, args, cwd):
    """Block diff/show/log -p when a secret file is among the files it would print."""
    if any(NO_CONTENT.match(a) for a in args) and not {"-p", "--patch"} & set(args):
        return
    if sub == "log" and not any(re.match(r"^(-p|-u|--patch|-U\d|-L|--cc$)", a) for a in args):
        return
    if sub == "show" and {"-s", "--no-patch"} & set(args):
        return
    revs = args[:args.index("--")] if "--" in args else args
    if sub == "show" and any(":" in a and not a.startswith((":", "-")) for a in revs):
        return  # REV:path, already checked as a path
    names = None
    if not any("$" in a or "`" in a for a in args):
        extra = [] if sub == "diff" else ["--format="]
        names = git_names([sub, "--name-only"] + extra + [a for a in args if not DROP.match(a)], cwd)
    if names is None:  # e.g. a shell variable in the arguments: judge by the tracked files
        if any(is_exclude(a) for a in args):
            return
        found = tracked_secrets(cwd)
    else:
        found = secrets_of(names, cwd)
    if found:
        spec = " ".join("':(exclude)%s'" % f for f in found[:5])
        block("git %s would print secret files: %s" % (sub, ", ".join(found[:5])),
              "List files with --name-only, or exclude them: git %s ... -- ':/' %s"
              % (sub, spec))


def check_git(args, cwd):
    while args and args[0].startswith("-"):
        if args[0] == "-C" and len(args) > 1:
            cwd = absolute(args[1], cwd)
        args = args[2:] if args[0] in ("-C", "-c", "--git-dir", "--work-tree") else args[1:]
    if not args or not os.path.isdir(cwd):
        return
    sub, args = args[0], args[1:]
    if sub in ("add", "stage"):
        check_add(args, cwd)
    elif sub == "commit":
        check_staged(args, cwd)
    if sub not in ("show", "diff", "log", "blame", "annotate", "cat-file", "grep", "archive", "add",
                   "stage", "stash", "difftool", "format-patch", "hash-object"):
        return
    pattern_pending = sub == "grep" and not any(re.match(r"^-(e|f)", a) for a in args)
    for a in args:
        if a.startswith("-") or is_exclude(a):
            continue
        if pattern_pending:
            pattern_pending = False
            continue
        hit = secret_in_word(a, cwd) or (":" in a and secret_in_word(a.rsplit(":", 1)[1], cwd))
        if hit and sub != "log":
            block("git %s would expose the secret file %s" % (sub, hit))
    if sub in ("diff", "show", "log"):
        check_content_diff(sub, args, cwd)
    elif sub == "stash" and args[:1] == ["show"] and {"-p", "--patch", "-u"} & set(args):
        stash = [a for a in args[1:] if not a.startswith("-")]
        found = secrets_of(git_names(["stash", "show", "--name-only", "--include-untracked"] + stash, cwd)
                           or [], cwd)
        if found:
            block("git stash show would print secret files: " + ", ".join(found[:5]))
    elif sub == "grep" and not any(is_exclude(a) for a in args):
        found = tracked_secrets(cwd)
        if found:
            block("git grep would search tracked secret files: " + ", ".join(found[:5]),
                  "Exclude them with a pathspec: -- ':/' ':(exclude)%s'" % found[0])


# ---- Shell commands ----

def walk_secrets(roots, cwd):
    """Yield (path from its root, name) of secret files. Stops after 50,000 files."""
    seen = 0
    for root in roots:
        for folder, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in (".git", "node_modules", ".venv", "target")]
            for f in files:
                seen += 1
                if seen > 50000:
                    return
                if is_secret(os.path.join(folder, f), cwd):
                    yield os.path.relpath(os.path.join(folder, f), root), f


def option_values(args, names, short=None):
    """Values of --name=value, --name value, -x value and -xvalue."""
    out = []
    for a, following in zip(args, args[1:] + [""]):
        if a in names or a == short:
            out.append(following)
        elif a.startswith("--") and a.split("=", 1)[0] in names:
            out.append(a.split("=", 1)[1])
        elif short and a.startswith(short):
            out.append(a[len(short):].lstrip("="))
    return out


def matches(path, name, globs):
    return any(fnmatch.fnmatch(x, g[3:] if g.startswith("**/") else g) for g in globs for x in (path, name))


def check_recursive_search(name, args, cwd):
    """grep -r, or rg told to include hidden files, over a directory that holds a secret file."""
    short = "".join(a[1:] for a in args if re.match(r"^-[A-Za-z]+$", a))
    if name in ("grep", "egrep", "fgrep"):
        if not (set("rR") & set(short) or {"--recursive", "--dereference-recursive"} & set(args)):
            return
        only = option_values(args, ("--include",))
        skip = option_values(args, ("--exclude",))
    else:
        globs = option_values(args, ("--glob", "--iglob"), "-g")
        only = [g for g in globs if not g.startswith("!")]
        skip = [g[1:] for g in globs if g.startswith("!")]
        # An including glob also selects files that rg would otherwise skip as hidden or ignored.
        if not (only or {"--hidden", "--no-ignore", "--unrestricted", "-."} & set(args) or "u" in short):
            return
    if {"-l", "--files-with-matches", "--files"} & set(args) or "l" in short:
        return
    words = [a for a in args if not a.startswith("-")]
    roots = [absolute(w, cwd) for w in words if os.path.isdir(absolute(w, cwd))]
    if not roots and any(os.path.isfile(absolute(w, cwd)) for w in words[1:]):
        return  # only named files, which are checked as arguments
    for path, f in walk_secrets(roots or [cwd], cwd):
        if not matches(path, f, skip) and (not only or matches(path, f, only)):
            block("this search would read the secret file " + path,
                  "Exclude it (grep --exclude='%s', rg -g '!%s') or use `git grep`." % (f, f))


def check_find(args, cwd):
    """The files found by `find` are about to be read (-exec, or a pipe into xargs)."""
    only, skip, roots = [], [], []
    for i, a in enumerate(args):
        if a in ("-name", "-iname", "-path", "-ipath", "-wholename") and i + 1 < len(args):
            negated = i > 0 and args[i - 1] in ("!", "-not")
            (skip if negated else only).append(re.sub(r"^\./", "", args[i + 1]))
    for a in args:
        if a.startswith(("-", "(", "!")):
            break
        roots.append(absolute(a, cwd))
    for path, f in walk_secrets(roots or [cwd], cwd):
        if not matches(path, f, skip) and (not only or matches(path, f, only)):
            block("this would read the secret file " + path, "Exclude it: find ... ! -name '%s'." % f)


def check_xargs(words, earlier, cwd):
    """xargs reads file names from the pipe: look at the commands that produced them."""
    rest = words[1:]
    while rest and rest[0].startswith("-"):
        rest = rest[2:] if rest[0] in ("-I", "-n", "-P", "-L", "-d", "-s", "-a") else rest[1:]
    if not rest or os.path.basename(rest[0]) in NAME_ONLY | {"rm"}:
        return
    for source in earlier:
        name = os.path.basename(source[0])
        if name == "find":
            check_find(source[1:], cwd)
        elif name == "git" and "ls-files" in source:
            found = [] if any(is_exclude(a) for a in source) else tracked_secrets(cwd)
            if found and len(source) == 2:
                block("this would read the secret file " + found[0], "Exclude it with a pathspec.")
        if name in ("ls", "echo", "printf", "fd", "fdfind", "git", "rg"):
            for a in source[1:]:
                hit = None if a.startswith("!") or is_exclude(a) else secret_in_word(a, cwd)
                if hit:
                    block("this would read the secret file " + hit)


def check_code(code, cwd):
    """Inline python/node/... code: look for secret file names and whole-environment dumps."""
    for w in re.findall(r"[\w./~-]+", code):
        if is_secret(w, cwd):
            block("inline code refers to the secret file " + w)
    if re.search(r"\bos\.environ\b(?!\s*(\[|\.get\b|\.setdefault\b))|\bprocess\.env\b(?!\s*(\[|\??\.))", code):
        block("inline code uses the whole environment, which may contain secrets")


def check_simple(words, redirects, cwd, earlier=()):
    """Check one simple command. Returns the working directory for the next one.

    `earlier` holds the words of the commands before it in the same pipeline."""
    for target in redirects:
        hit = secret_in_word(target, cwd)
        if hit:
            block("the command redirects from or to the secret file " + hit)
        if in_guard(target, cwd):
            block("agents may not change the secret guard", "Ask the user to do it.")

    while words:
        head = os.path.basename(words[0])
        if re.match(r"^\w+=", words[0]):
            hit = secret_in_word(words[0], cwd)
            if hit:
                block("the command uses the secret file " + hit)
            words = words[1:]
        elif head in WRAPPERS:
            if head == "xargs":
                check_xargs(words, earlier, cwd)
            words = words[1:]
            while words and words[0].startswith("-"):
                words = words[1:]
        elif head == "timeout":
            words = words[1:]
            while words and (words[0].startswith("-") or re.match(r"^[\d.]+[smhd]?$", words[0])):
                words = words[1:]
        elif head == "env":
            rest = words[1:]
            while rest and (rest[0].startswith("-") or re.match(r"^\w+=", rest[0])):
                rest = rest[2:] if rest[0] in ("-u", "-C", "--unset", "--chdir") else rest[1:]
            if not rest:
                block("`env` prints every environment variable", "Check a single name instead: "
                      "test -n \"${NAME:+set}\".")
            words = rest
        else:
            break
    if not words:
        return cwd
    name, args = os.path.basename(words[0]), words[1:]
    # Not a command name: the lexer splits at a quoted operator, as in `grep "|" .env`.
    if is_secret(words[0], cwd):
        block("the command uses the secret file " + words[0])

    line = " ".join([name] + [a for a in args if not a.startswith("-")])
    for p in PRINTERS:
        if line == p or line.startswith(p + " "):
            block("`%s` prints credentials" % p)
    if name in ("docker", "docker-compose", "podman") and "config" in args and (
            "compose" in args or name == "docker-compose"):
        block("`docker compose config` prints the values from .env")
    if name == "gh" and args[:2] == ["auth", "status"] and {"-t", "--show-token"} & set(args):
        block("`gh auth status --show-token` prints credentials")
    if ((name == "printenv" and (not args or any(SECRET_VAR_NAME.search(a) for a in args)))
            or (name in ("export", "set") and (not args or args == ["-p"]))
            or (name in ("declare", "typeset") and args and all(a.startswith("-") for a in args))):
        block("`%s` prints environment variables that may be secret" % name)

    if name == "cd":
        return absolute(args[0], cwd) if args else os.path.expanduser("~")
    if name == "git":
        check_git(args, cwd)
        return cwd
    if name in SHELLS or name == "eval":
        for i, a in enumerate(args):
            if name == "eval" or (i and re.match(r"^-[a-z]*c$", args[i - 1])):
                check_command(" ".join(args) if name == "eval" else a, cwd)
                break
    if INTERPRETERS.match(name):
        for flag, code in zip(args, args[1:]):
            if flag in ("-c", "-e", "-p", "-r", "--eval", "--print", "-pe", "-ne"):
                check_code(code, cwd)
    if name in ("echo", "printf"):
        for a in args:
            for m in SECRET_VAR.finditer(a):
                var = m.group("a") or m.group("b")
                if SECRET_VAR_NAME.search(var) and not HARMLESS_VAR_NAME.search(var):
                    block("this would print the variable " + var)
    if name in MODIFIERS and any(in_guard(a, cwd) for a in args if not a.startswith("-")):
        block("agents may not change the secret guard", "Ask the user to do it.")
    if name == "find":
        for i, a in enumerate(args):
            if a.startswith(("-exec", "-ok")) and os.path.basename((args[i + 1:] or [""])[0]) not in NAME_ONLY | {"rm"}:
                check_find(args[:i], cwd)
                for w in args[i + 1:]:
                    if secret_in_word(w, cwd):
                        block("the command uses the secret file " + w)
        return cwd
    if name in NAME_ONLY:
        return cwd

    if name in ("grep", "egrep", "fgrep", "rg", "ag"):
        check_recursive_search(name, args, cwd)
        if not any(re.match(r"^(-e|-f|--regexp|--file|--files)", a) for a in args):
            for i, a in enumerate(args):  # the first plain word is the pattern, not a file
                if not a.startswith("-"):
                    args = args[:i] + args[i + 1:]
                    break
    # `cp .env.example .env` is fine as long as it does not overwrite an existing file.
    if name == "cp" and len(args) > 1 and not os.path.lexists(absolute(args[-1], cwd)):
        args = args[:-1]
    skip_next = False
    for i, a in enumerate(args):
        if skip_next or a.startswith("--env-file="):  # handed to a program, not shown
            skip_next = False
            continue
        if a == "--env-file":
            skip_next = True
            continue
        # Search filters were handled in check_recursive_search.
        filters = ("--exclude", "--include", "--glob", "--iglob", "-g")
        if name in ("grep", "egrep", "fgrep", "rg", "ag") and (
                a.startswith(filters) or (i and args[i - 1] in filters)):
            continue
        hit = secret_in_word(a, cwd)
        if hit:
            block("the command uses the secret file " + hit)
    return cwd


HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(['\"\\]?)(\w+)")


def strip_heredocs(command, cwd, depth):
    """Remove here-document bodies. Text for `git commit -F -` or `cat > file` is data; text for a
    shell or an interpreter is code and is checked."""
    lines, out, i = command.split("\n"), [], 0
    ends = {}
    for n, text in enumerate(lines):
        ends.setdefault(text.strip(), []).append(n)
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        for m in HEREDOC.finditer(line):
            end = next((n for n in ends.get(m.group(2), []) if n >= i), None)
            if end is None:
                continue  # not a here-document, for example $((1<<n))
            body = "\n".join(lines[i:end])
            names = [os.path.basename(w) for w in re.findall(r"[^\s;|&()]+", line)]
            if any(n in SHELLS for n in names):
                check_command(body, cwd, depth + 1)
            elif any(INTERPRETERS.match(n) for n in names):
                check_code(body, cwd)
            elif not m.group(1):
                check_substitutions(body, cwd, depth)
            i = end + 1
    return "\n".join(out)


def check_substitutions(text, cwd, depth):
    for inner in re.findall(r"\$\(([^()]*)\)|`([^`]*)`", text):
        check_command(inner[0] or inner[1], cwd, depth + 1)


def check_command(command, cwd, depth=0):
    if depth > 6:
        block("the command is nested too deeply to check", "Split it into simpler commands.")

    if len(command) > MAX_COMMAND:
        block("the command is too long to check", "Write the content to a file with the edit tool instead.")
    command = strip_heredocs(command, cwd, depth).replace("\\\n", " ")
    check_substitutions(command, cwd, depth)

    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>\n")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError:  # unbalanced quotes: check every word instead of guessing the structure
        for w in re.split(r"[\s'\"`;&|()<>]+", command):
            if secret_in_word(w, cwd):
                block("the command could not be parsed and mentions the secret file " + w)
        return

    words, redirects, expect, earlier = [], [], False, []
    for t in tokens + [";"]:
        if t and set(t) <= set(";&|()<>\n"):
            if set(t) & set("<>") and "(" not in t:
                expect = t != "<<<"
            else:
                cwd = check_simple(words, redirects, cwd, earlier)
                earlier = earlier + [words] if words and t in ("|", "|&") else []
                words, redirects, expect = [], [], False
        elif expect:
            redirects.append(t)
            expect = False
        else:
            words.append(t)


# ---- Entry point ----

def check_event(event):
    if not isinstance(event, dict):
        block("unrecognised hook input", "The guard expects one JSON object.")
    tool = str(event.get("tool_name") or event.get("toolName") or "")
    data = next((event[k] for k in ("tool_input", "toolInput", "tool_args", "args", "input")
                 if isinstance(event.get(k), dict)), None)
    if data is None:
        if not any(k in event for k in COMMAND_KEYS + PATH_KEYS):
            block("unrecognised hook input", "No tool input found; check the hook configuration.")
        data = event
    cwd = event.get("cwd") or os.getcwd()

    keys = PATH_KEYS + (("pattern",) if tool.lower() == "glob" else ())
    for key in keys:
        value = data.get(key)
        if isinstance(value, str):
            hit = is_secret(value, cwd) and value
            if not hit and key in ("glob", "pattern"):
                hit = secret_in_word(value, cwd)
            if hit and tool.lower() != "glob":  # Glob only lists names
                block("%s is a secret file" % hit)
            if in_guard(value, cwd) and re.search(r"edit|write|patch|replace", tool, re.I):
                block("agents may not change the secret guard", "Ask the user to do it.")

    for key in COMMAND_KEYS:
        value = data.get(key)
        if isinstance(value, list):
            value = " ".join(shlex.quote(str(v)) for v in value)
        if not isinstance(value, str):
            continue
        patched = re.findall(r"^\*\*\* (?:(?:Add|Update|Delete) File|Move to): (.+)$", value, re.M)
        for path in patched:
            if is_secret(path.strip(), cwd):
                block("%s is a secret file" % path.strip())
            if in_guard(path.strip(), cwd):
                block("agents may not change the secret guard", "Ask the user to do it.")
        if not (tool == "apply_patch" or value.lstrip().startswith("*** Begin Patch")):
            check_command(value, cwd)


def out_of_time(signum, frame):
    block("the command took too long to check", "Split it into simpler commands.")


def main():
    try:
        if hasattr(signal, "SIGALRM"):
            signal.signal(signal.SIGALRM, out_of_time)
            signal.alarm(TIME_LIMIT)
        check_event(json.loads(sys.stdin.buffer.read().decode("utf-8")))
    except Blocked as e:
        print("secret-guard: blocked: %s" % e, file=sys.stderr)
        return 2
    except BaseException as e:  # fail closed; name the error type only, never the input
        print("secret-guard: blocked: the guard failed (%s). Tell the user." % type(e).__name__,
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
