"""Secret paths peers must not read, and the CLI settings that deny them.

Usage:
  python3 -I secret_paths.py claude-settings        JSON for `claude --settings`
  python3 -I secret_paths.py codex-config MODE      `-c` values for `codex exec` (one per line), MODE read|write
  python3 -I secret_paths.py agy-deny               read_file(...) rules Antigravity settings must deny
  python3 -I secret_paths.py is-secret PATH         exit 0 if PATH (relative to the repo) is a secret file

The runner already gives peers a clean environment (env -i), so they inherit no secret
environment variables. These rules stop the peers' own file tools and commands from opening
secret files. Templates such as .env.example stay readable.
"""

import fnmatch
import json
import os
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


def claude_settings():
    rules = [f"Read({p})" for p in PROJECT] + [f"Read(~/{h})" for h in HOME] + [f"Read(~/{h}/**)" for h in HOME]
    return json.dumps({"permissions": {"deny": rules}})


def toml_str(s):
    return json.dumps(s)  # a JSON string is a valid TOML basic string here


def codex_config(mode):
    access = {"read": "read", "write": "write"}[mode]
    workspace = ", ".join([f'"." = "{access}"'] + [f"{toml_str(p)} = \"deny\"" for p in PROJECT])
    root = ", ".join(['":root" = "read"', '"/proc" = "deny"'] +
                     [f"{toml_str('~/' + h)} = \"deny\"" for h in HOME])
    table = (f'{{ factory = {{ filesystem = {{ glob_scan_max_depth = 6, {root}, '
             f'":workspace_roots" = {{ {workspace} }} }} }} }}')
    return ['default_permissions="factory"', f"permissions={table}"]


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
    if argv[1:2] == ["claude-settings"]:
        print(claude_settings())
    elif argv[1:2] == ["codex-config"] and argv[2:3] in (["read"], ["write"]):
        print("\n".join(codex_config(argv[2])))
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
