# shellcheck shell=bash
# Best-effort secret detection for briefs, results and peer output. Sourced by run-agent.sh
# (and herdr-pane.sh in multi-agent-herdr). Pattern matching cannot catch every secret, for
# example an unlabelled password; the "never put secrets in briefs" rule still applies.
#
# A line is flagged when it contains either:
# - a well-known token format at a word boundary: OpenAI-style sk-..., Stripe sk_live_/sk_test_,
#   GitHub gh?_..., GitLab glpat-..., Google AIza..., AWS AKIA..., Slack xox?-..., a private key header, a Bearer token,
#   an Authorization: Basic header, a JWT,
#   or credentials in a URL (scheme://user:pass@host); or
# - an assignment or CLI flag for a secret-like name (api key, secret, token, password, *_pass,
#   *_pwd, access key, private key, client secret) whose literal value has 8+ characters and contains both a
#   letter and a digit. Bare values end at a space, comma, semicolon or end of line; a value
#   that continues with `.`, `(`, `[`, `:` or `$` is code or a URL/ID, not a secret
#   (os.environ[...], settings.TOKEN, get_token(), http://..., arn:...). Quoted values that
#   start with `$` are interpolations. Placeholders such as <api-key> or your-api-key-here pass.
# Known trade-off: identifiers and paths that contain a digit (token: OAuth2Token,
# token_endpoint: oauth2/v1/token) and quoted test fixtures ("password": "test-password-123")
# are still flagged, because base64 keys look the same; reword or shorten them in briefs.
# Scanning is byte-based with the system grep (LC_ALL=C). Files containing NUL bytes (binary
# or UTF-16) and any scan error fail closed.

_q="[\"']"
_nq="[^\"'[:space:]<>]"
_nq0="[^\"'[:space:]<>\$]"
_nb="[^\"'[:space:]<>(),;.:\$[]"
_name='(api[-_]?key|secret|token|passw(or)?d|[a-z0-9]_(pass|pwd)|access[-_]?key|private[-_]?key|client[-_]?secret)'
_lead="(${_name}[a-z0-9_-]*${_q}?[[:space:]]*(=>|:=|=|:)[[:space:]]*|--(api[-_]?key|secret|token|passw(or)?d)([[:space:]]+|=))"
_end='([[:space:],;]|$)'

secret_token_pattern="(^|[^a-z0-9_-])sk-[a-z0-9_-]{20,}|(^|[^a-z0-9_])sk_(live|test)_[a-z0-9]{16,}|(^|[^a-z0-9_])gh[pousr]_[a-z0-9]{30,}|(^|[^a-z0-9_-])glpat-[a-z0-9_-]{20,}|(^|[^a-z0-9_-])aiza[a-z0-9_-]{35}|(^|[^a-z0-9])akia[0-9a-z]{16}([^a-z0-9]|\$)|(^|[^a-z0-9_])xox[abprs]-[a-z0-9-]{10,}|-----begin [a-z ]*private key-----|bearer[[:space:]]+[a-z0-9._~+/=-]{20,}|authorization[\"']?[[:space:]]*[:=][[:space:]]*[\"']?basic[[:space:]]+[a-z0-9+/=]{8,}|(^|[^a-z0-9_-])eyj[a-z0-9_-]{10,}\\.[a-z0-9_-]{10,}\\.|[a-z][a-z0-9+.-]*://[^/[:space:]:@<>]*:[^/[:space:]@<>]{6,}@"
secret_assign_long="${_lead}(${_q}${_nq0}${_nq}{7,}${_q}|${_nb}{8,}${_end})"
secret_assign_digit="${_lead}(${_q}${_nq0}${_nq}*[0-9]${_nq}*${_q}|${_q}[0-9]${_nq}*${_q}|${_nb}*[0-9]${_nb}*${_end})"
secret_assign_letter="${_lead}(${_q}${_nq}*[a-z]${_nq}*${_q}|${_nb}*[a-z]${_nb}*${_end})"

# Use the system grep, not a shell alias or a replacement such as ugrep on PATH.
if [ -x /usr/bin/grep ]; then _secret_grep_bin=/usr/bin/grep; else _secret_grep_bin=$(command -p -v grep); fi

# _secret_grep PATTERN FILE: print matching line numbers; exit 0 match, 1 none, 2+ error.
_secret_grep() {
  LC_ALL=C "$_secret_grep_bin" -a -n -i -E -- "$1" "$2" | LC_ALL=C cut -d: -f1
  return "${PIPESTATUS[0]}"
}

# secret_lines FILE: print the comma-separated line numbers that look like secrets.
# Exit 0 if any were found, 1 if none, 2 if the file could not be scanned (fail closed).
secret_lines() {
  local file=$1 tokens long digit letter both rc size
  [ -f "$file" ] && [ -r "$file" ] || return 2
  # NUL bytes mean binary or UTF-16 text, which the patterns cannot scan reliably: fail closed.
  size=$(LC_ALL=C wc -c < "$file") || return 2
  [ "$size" -eq "$(LC_ALL=C tr -d '\000' < "$file" | LC_ALL=C wc -c)" ] || return 2
  tokens=$(_secret_grep "$secret_token_pattern" "$file"); rc=$?; [ "$rc" -le 1 ] || return 2
  long=$(_secret_grep "$secret_assign_long" "$file"); rc=$?; [ "$rc" -le 1 ] || return 2
  digit=$(_secret_grep "$secret_assign_digit" "$file"); rc=$?; [ "$rc" -le 1 ] || return 2
  letter=$(_secret_grep "$secret_assign_letter" "$file"); rc=$?; [ "$rc" -le 1 ] || return 2
  both=""
  if [ -n "$long" ] && [ -n "$digit" ] && [ -n "$letter" ]; then
    both=$(printf '%s\n' "$long" | LC_ALL=C "$_secret_grep_bin" -Fx -f <(printf '%s\n' "$digit") |
      LC_ALL=C "$_secret_grep_bin" -Fx -f <(printf '%s\n' "$letter"))
  fi
  local lines
  lines=$(printf '%s\n%s\n' "$tokens" "$both" | LC_ALL=C "$_secret_grep_bin" -E '^[0-9]+$' | sort -n -u | paste -sd, -)
  [ -n "$lines" ] || return 1
  printf '%s\n' "$lines"
}

# secret_redact: copy stdin to stdout, replacing every line that looks like a secret.
# If the input cannot be scanned, nothing is passed through.
secret_redact() {
  local tmp lines rc
  tmp=$(mktemp "${TMPDIR:-/tmp}/multi-agent-redact.XXXXXX") || {
    echo '[REDACTED: output could not be scanned for secrets]'
    return 0
  }
  cat > "$tmp"
  lines=$(secret_lines "$tmp"); rc=$?
  case "$rc" in
    1) LC_ALL=C cat "$tmp" ;;
    0) LC_ALL=C awk -v l=",$lines," '{ if (index(l, "," NR ",")) print "[REDACTED: line looked like a secret]"; else print }' "$tmp" ;;
    *) echo '[REDACTED: output could not be scanned for secrets]' ;;
  esac
  rm -f "$tmp"
}
