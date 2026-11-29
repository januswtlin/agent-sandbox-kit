# shellcheck shell=sh
# Run inside a sandbox by sbx.sh for `agentctl run --no-token`, as
#   sh -lc "$(cat github-probe.sh)" agentctl-ghprobe OWNER/REPO
# Asks GitHub whether any credential is behind a request from the sandbox, the way
# the GitHub API and git over https each authenticate:
#   api: GET https://api.github.com/user, as Bearer
#   git: GET https://github.com/OWNER/REPO.git/info/refs?service=git-receive-pack,
#        as Basic x-access-token:TOKEN, which is what git sends
# each once with no Authorization header and once with each of GH_TOKEN and
# GITHUB_TOKEN that is set. Prints "KEY<TAB>RESULT" per request, KEY being api-bare,
# api-GH_TOKEN, api-GITHUB_TOKEN, git-bare, git-GH_TOKEN, git-GITHUB_TOKEN, and
# RESULT the HTTP code (000 when nothing answered) or "unset" for a variable that is
# not set. When a tool it needs is missing it prints only "tools<TAB>WHY".
#
# A token reaches curl only on its standard input (-H @-), never on a command line,
# and only HTTP codes are printed. printf is a shell builtin, so the token is not on
# the command line of any process either. -q first: no ~/.curlrc is read, so
# nothing in the sandbox can add a header, a proxy or an output of its own.
repo="${1:?usage: github-probe.sh OWNER/REPO}"

if ! command -v curl >/dev/null 2>&1; then printf 'tools\tno curl\n'; exit 0; fi
# -H @- (headers from standard input) came with curl 7.55.
version="$(curl -q --version 2>/dev/null | sed -n '1s/^curl \([0-9][0-9]*\)\.\([0-9][0-9]*\).*/\1 \2/p')"
major="${version% *}"; minor="${version#* }"
if [ -z "$version" ] || [ "$major" -lt 7 ] || { [ "$major" -eq 7 ] && [ "$minor" -lt 55 ]; }; then
  printf 'tools\tcurl older than 7.55 or of unknown version\n'; exit 0
fi
if ! command -v base64 >/dev/null 2>&1; then printf 'tools\tno base64\n'; exit 0; fi

code() {  # code URL [curl options...]: the HTTP code, 000 when nothing answered
  url="$1"; shift
  c="$(curl -q -sS -o /dev/null -m 10 -w '%{http_code}' "$@" "$url" 2>/dev/null)" || c=000
  printf '%s' "${c:-000}"
}

api=https://api.github.com/user
git="https://github.com/$repo.git/info/refs?service=git-receive-pack"
printf 'api-bare\t%s\n' "$(code "$api")"
printf 'git-bare\t%s\n' "$(code "$git")"
for name in GH_TOKEN GITHUB_TOKEN; do
  case "$name" in GH_TOKEN) t="${GH_TOKEN:-}" ;; *) t="${GITHUB_TOKEN:-}" ;; esac
  if [ -z "$t" ]; then
    printf 'api-%s\tunset\ngit-%s\tunset\n' "$name" "$name"; continue
  fi
  printf 'api-%s\t%s\n' "$name" "$(printf 'Authorization: Bearer %s\n' "$t" | code "$api" -H @-)"
  basic="$(printf 'x-access-token:%s' "$t" | base64 | tr -d '\n')"
  printf 'git-%s\t%s\n' "$name" "$(printf 'Authorization: Basic %s\n' "$basic" | code "$git" -H @-)"
done
