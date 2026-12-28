"""API keys for external providers, read only from .agent-workflow/factory.secrets.yml.

Usage:
  python3 -I provider_key.py check SECRETS PROVIDER
      Exit 0 if SECRETS is a private file with providers.PROVIDER.api_key set. Never prints the key.
  python3 -I provider_key.py exec SECRETS PROVIDER ENV_NAME -- COMMAND [ARGS...]
      Run COMMAND with the key in environment variable ENV_NAME, for that process only.

The key is never taken from the caller's environment, never written to another file and never
put on a command line. Format of SECRETS:

  providers:
    openrouter:
      api_key: "..."
"""

import os
import re
import stat
import sys

NAME = re.compile(r"[a-z0-9-]+")
ENV_NAME = re.compile(r"[A-Z][A-Z0-9_]*")


class KeyError_(Exception):
    pass


def load(path, provider):
    """Return the API key for PROVIDER, or raise KeyError_ with a message that never contains it."""
    if not NAME.fullmatch(provider or ""):
        raise KeyError_("invalid provider name")
    try:
        st = os.lstat(path)
    except OSError:
        raise KeyError_(f"secrets file not found: {path}")
    if not stat.S_ISREG(st.st_mode):
        raise KeyError_(f"secrets file is not a regular file: {path}")
    if st.st_uid != os.getuid():
        raise KeyError_(f"secrets file is not owned by this user: {path}")
    if st.st_mode & 0o077:
        raise KeyError_(f"secrets file must be private: chmod 600 {path}")
    try:
        import yaml
    except ImportError:
        raise KeyError_("PyYAML is required to read the secrets file")
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except (OSError, yaml.YAMLError):
        raise KeyError_(f"cannot parse secrets file: {path}")  # no details: they could quote the key
    providers = data.get("providers") if isinstance(data, dict) else None
    entry = providers.get(provider) if isinstance(providers, dict) else None
    key = entry.get("api_key") if isinstance(entry, dict) else None
    if not isinstance(key, str) or not key.strip() or key.strip().startswith("<"):
        raise KeyError_(f"no api_key for provider {provider} in {path}")
    return key.strip()


def main(argv):
    try:
        if len(argv) == 4 and argv[1] == "check":
            load(argv[2], argv[3])
            return 0
        if len(argv) >= 7 and argv[1] == "exec" and argv[5] == "--":
            if not ENV_NAME.fullmatch(argv[4]):
                raise KeyError_("invalid environment variable name")
            key = load(argv[2], argv[3])
            env = dict(os.environ)
            env[argv[4]] = key
            os.execvpe(argv[6], argv[6:], env)
    except KeyError_ as e:
        print(f"provider key: {e}", file=sys.stderr)
        return 3
    except OSError as e:
        print(f"cannot start {argv[6] if len(argv) > 6 else 'command'}: {e.strerror}", file=sys.stderr)
        return 3
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
