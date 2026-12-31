"""Secret paths peers must not read, and the CLI settings that deny them.

Usage:
  python3 -I secret_paths.py claude-settings        JSON for `claude --settings` (read mode)
  python3 -I secret_paths.py claude-settings write WORKDIR [TMP]   the same for write mode, confined to WORKDIR
  python3 -I secret_paths.py codex-config MODE [WORKDIR [TMP]]  `-c` values for `codex exec` (one per line), MODE read|write
  python3 -I secret_paths.py codex-untrusted WORKDIR            `-c` values marking WORKDIR and its project untrusted
TMP (write mode only) is the call's own temporary folder (RUN/tmp/TNN), the one other place the peer may write.
  python3 -I secret_paths.py agy-deny               read_file(...) rules Antigravity settings must deny
  python3 -I secret_paths.py is-secret PATH         exit 0 if PATH (relative to the repo) is a secret file

The runner already gives peers a clean environment (env -i), so they inherit no secret
environment variables. These rules stop the peers' own file tools and commands from opening
secret files. Templates such as .env.example stay readable.
"""

import fnmatch
import json
import os
import shlex
import sys

# Relative to the workspace (gitignore-style globs).
PROJECT = [
    "**/.env",
    "**/.env.local",
    "**/.env.*.local",
    "**/.env.development",
    "**/.env.production",
    "**/.env.staging",
    "**/.env.test",
    "**/.envrc",
    "**/*.pem",
    "**/*.key",
    "**/*.p12",
    "**/*.pfx",
    "**/id_rsa",
    "**/id_ecdsa",
    "**/id_ed25519",
    "**/.netrc",
    "**/.npmrc",
    "**/.pypirc",
    "**/.git-credentials",
    "**/credentials.json",
    "**/factory.secrets.yml",
]

# Relative to the user's home directory.
HOME = [
    ".ssh",
    ".aws",
    ".azure",
    ".gnupg",
    ".kube",
    ".docker",
    ".config/gh",
    ".config/gcloud",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".git-credentials",
    ".codex/auth.json",
    ".claude/.credentials.json",
    ".gemini/antigravity-cli/antigravity-oauth-token",
]


def worktree_secrets(workdir):
    """Absolute paths of the files under workdir that match a PROJECT glob (.git skipped)."""
    found = []
    for root, dirs, files in os.walk(workdir):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            path = os.path.join(root, name)
            if is_secret(os.path.relpath(path, workdir)):
                found.append(path)
    return sorted(found)


def factory_project(workdir):
    """The project root if workdir is one of its worktrees (PROJECT/.agent-workflow/worktrees/NAME), else None."""
    parent = os.path.dirname(os.path.realpath(workdir))
    if os.path.basename(parent) == "worktrees" and os.path.basename(os.path.dirname(parent)) == ".agent-workflow":
        return os.path.dirname(os.path.dirname(parent))
    return None


def temp_folder(tmp, workdir):
    """The call's temporary folder: an existing directory inside the project's .agent-workflow/runs/, never the
    worktree itself or a folder that holds it."""
    tmp = os.path.realpath(tmp)
    project = factory_project(workdir)
    runs = os.path.join(project, ".agent-workflow", "runs") if project else None
    if not os.path.isdir(tmp) or not runs or os.path.commonpath([tmp, runs]) != runs:
        raise ValueError("TMP must be an existing folder in the project's .agent-workflow/runs/")
    return tmp


HOOKS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks", "claude")


def peer_hooks(write):
    """The factory's own hooks for claude peers (fixed scripts of this skill, never the project's): every peer must end
    with the result format; a writing peer's long command output is cut, the full text kept in $FACTORY_TMP."""
    def command(script, *args):
        return " ".join(shlex.quote(p) for p in ("python3", "-I", os.path.join(HOOKS, script), *args))
    hooks = {"Stop": [{"hooks": [{"type": "command", "command": command("result-check.py"), "timeout": 10}]}]}
    if write:
        hooks["PostToolUse"] = [{"matcher": "Bash", "hooks": [
            {"type": "command", "command": command("trim-output.py", "peer"), "timeout": 20}]}]
    return hooks


def claude_settings(workdir=None, tmp=None):
    """Read mode: deny rules only. Write mode (workdir given): edits allowed only under workdir, shell commands only
    in Claude's sandbox with no network and no way out of it, and refuse to start when the sandbox cannot run."""
    rules = [f"Read({p})" for p in PROJECT] + [f"Read(~/{h})" for h in HOME] + [f"Read(~/{h}/**)" for h in HOME]
    if workdir is None:
        return json.dumps({"permissions": {"deny": rules}, "hooks": peer_hooks(write=False)})
    workdir = os.path.realpath(workdir)
    if not os.path.isabs(workdir) or not os.path.isdir(workdir):
        raise ValueError("workdir must be an existing directory")
    # Shell commands could reach the primary tree (and its .env) through ../../..: hide the project, then let
    # them read this worktree and the repository's .git, which git needs.
    # Secret files already in the worktree (committed ones) are denied to shell commands by absolute path, as the
    # sandbox's allowRead covers the whole worktree.
    filesystem = {"denyRead": [f"~/{h}" for h in HOME] + worktree_secrets(workdir)}
    project = factory_project(workdir)
    if project:
        filesystem["denyRead"].append(project)
        filesystem["allowRead"] = [workdir, os.path.join(project, ".git")]
    edit = [f"Edit(/{workdir}/**)"]
    if tmp is not None:
        tmp = temp_folder(tmp, workdir)
        filesystem.setdefault("allowRead", []).append(tmp)
        filesystem["allowWrite"] = [tmp]
        edit.append(f"Edit(/{tmp}/**)")
    return json.dumps({
        # A Read deny rule also blocks Edit and Write on the same path.
        "permissions": {"allow": edit,
                        "deny": rules + ["WebFetch", "WebSearch"],
                        "denyInsteadOfPrompting": True},
        "sandbox": {"enabled": True, "failIfUnavailable": True, "autoAllowBashIfSandboxed": True,
                    "allowUnsandboxedCommands": False, "excludedCommands": [],
                    "network": {"allowedDomains": [], "strictAllowlist": True},
                    "filesystem": filesystem},
        "hooks": peer_hooks(write=True),
    })


def toml_str(s):
    return json.dumps(s)  # a JSON string is a valid TOML basic string here


def codex_config(mode, workdir=None, tmp=None):
    """The permission profile. The workspace globs cover only the workspace, so with workdir given, secret files are
    also denied by absolute path: those in the worktree and, for a factory worktree, those of the project around it
    (its .env, .agent-workflow/factory.secrets.yml, even if missing now). Denying the whole project is not possible:
    Codex then fails to load the AGENTS.md files of the parent folders."""
    access = {"read": "read", "write": "write"}[mode]
    workspace = ", ".join([f'"." = "{access}"'] + [f"{toml_str(p)} = \"deny\"" for p in PROJECT])
    entries = ['":root" = "read"', '"/proc" = "deny"'] + [f"{toml_str('~/' + h)} = \"deny\"" for h in HOME]
    if workdir is not None:
        workdir = os.path.realpath(workdir)
        if not os.path.isdir(workdir):
            raise ValueError("workdir must be an existing directory")
        project = factory_project(workdir)
        paths = worktree_secrets(workdir)
        if project:
            paths += worktree_secrets(project)  # other worktrees included
            paths.append(os.path.join(project, ".agent-workflow", "factory.secrets.yml"))
        entries += [f'{toml_str(p)} = "deny"' for p in sorted(set(paths))]
        if tmp is not None and mode == "write":
            entries.append(f'{toml_str(temp_folder(tmp, workdir))} = "write"')
    root = ", ".join(entries)
    table = (f'{{ factory = {{ filesystem = {{ glob_scan_max_depth = 6, {root}, '
             f'":workspace_roots" = {{ {workspace} }} }} }} }}')
    return ['default_permissions="factory"', f"permissions={table}"]


def codex_untrusted(workdir):
    """`-c` values marking the workspace and, for a factory worktree, its project untrusted for one codex call: Codex
    then skips their own .codex/ layers (config, hooks, rules), so no hook the repository ships can run in a peer
    call. AGENTS.md files still load."""
    workdir = os.path.realpath(workdir)
    if not os.path.isdir(workdir):
        raise ValueError("workdir must be an existing directory")
    return [f"projects.{toml_str(path)}.trust_level=\"untrusted\""
            for path in dict.fromkeys(p for p in (workdir, factory_project(workdir)) if p)]


def agy_deny():
    # Absolute home paths, the form Antigravity settings use; the patterns are not verified with agy yet.
    home = os.path.expanduser("~")
    return ([f"read_file({p})" for p in PROJECT] +
            [f"read_file({home}/{h})" for h in HOME] + [f"read_file({home}/{h}/**)" for h in HOME])


def is_secret(path):
    """True if a repository-relative path matches a PROJECT glob (templates such as .env.example do not)."""
    path = path.replace(os.sep, "/")
    while path.startswith("./"):
        path = path[2:]
    name = path.rsplit("/", 1)[-1]
    for glob in PROJECT:
        pattern = glob[3:] if glob.startswith("**/") else glob
        if fnmatch.fnmatchcase(name, pattern) or fnmatch.fnmatchcase(path, pattern):
            return True
    return False


def main(argv):
    if argv[1:] == ["claude-settings"]:
        print(claude_settings())
    elif argv[1:3] == ["claude-settings", "write"] and len(argv) in (4, 5):
        try:
            print(claude_settings(argv[3], argv[4] if len(argv) == 5 and argv[4] else None))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
    elif argv[1:2] == ["codex-config"] and argv[2:3] in (["read"], ["write"]) and len(argv) in (3, 4, 5):
        try:
            tmp = argv[4] if len(argv) == 5 and argv[4] else None
            print("\n".join(codex_config(argv[2], argv[3] if len(argv) >= 4 else None, tmp)))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
    elif argv[1:2] == ["codex-untrusted"] and len(argv) == 3:
        try:
            print("\n".join(codex_untrusted(argv[2])))
        except ValueError as e:
            print(e, file=sys.stderr)
            return 2
    elif argv[1:2] == ["is-secret"] and len(argv) == 3:
        return 0 if is_secret(argv[2]) else 1
    elif argv[1:2] == ["agy-deny"]:
        print("\n".join(agy_deny()))
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
