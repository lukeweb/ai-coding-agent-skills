"""Text-only external agent: send a brief to an OpenAI-compatible chat API and save the answer.

Usage:
  python3 -I api_call.py SECRETS PROVIDER BASE_URL MODEL BRIEF RESULT

POSTs BASE_URL/chat/completions (OpenRouter and other OpenAI-compatible providers) with the
brief as the user message. The key comes only from SECRETS (provider_key.py). The agent has no
tools: it cannot read files, so the brief must contain everything it needs. RESULT is written
only on success; the answer is also printed (the runner shows it redacted, or Herdr shows it).
"""

import importlib.util
import json
import os
import sys
import urllib.error
import urllib.request

SYSTEM = ("You are a peer agent in a software factory run. You have no tools and cannot read files or run "
          "commands; work only from the brief. Follow the brief's constraints and result format exactly. "
          "Never repeat secrets; write [secret] instead.")


def provider_key():
    here = os.path.dirname(os.path.abspath(__file__))
    spec = importlib.util.spec_from_file_location("provider_key", os.path.join(here, "provider_key.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv):
    if len(argv) != 7:
        print(__doc__, file=sys.stderr)
        return 2
    secrets, provider, base_url, model, brief, result = argv[1:]
    pk = provider_key()
    try:
        key = pk.load(secrets, provider)
    except pk.KeyError_ as e:
        print(f"provider key: {e}", file=sys.stderr)
        return 3
    with open(brief, encoding="utf-8") as f:
        text = f.read()
    body = json.dumps({"model": model, "messages": [{"role": "system", "content": SYSTEM},
                                                    {"role": "user", "content": text}]}).encode()
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "X-Title": "software-factory"})
    try:
        with urllib.request.urlopen(req, timeout=3600) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as e:
        detail = e.read(2000).decode("utf-8", "replace").replace("\n", " ")
        print(f"{provider} API error {e.code}: {detail.replace(key, '[secret]')}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError, ValueError) as e:
        print(f"{provider} API request failed: {str(getattr(e, 'reason', e)).replace(key, '[secret]')}", file=sys.stderr)
        return 1
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        print(f"{provider} API returned no message content", file=sys.stderr)
        return 1
    if not isinstance(content, str) or not content.strip():
        print(f"{provider} API returned an empty answer", file=sys.stderr)
        return 1
    content = content.replace(key, "[secret]")  # the model never gets the key, but never echo it either
    del key
    print(content)
    with open(result, "w", encoding="utf-8") as f:
        f.write(content.strip() + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
