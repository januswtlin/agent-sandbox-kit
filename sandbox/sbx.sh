#!/usr/bin/env bash
# Agent sandboxes with Docker Sandboxes (sbx). Part of the installed kit; run it
# through `agentctl`, from inside the git repository the agent should work on.
#
#   agentctl setup     once per Mac: lock sbx down
#   agentctl run [HARNESS] [--agent | --prompt TEXT | --prompt-file FILE] [--build-network]
#                [--settings FILE] [--label NAME] [--no-token] [--mcp NAME]... [--json]
#                [--template IMAGE]
#                      a fresh sandbox for the repository you are in, removed when it
#                      ends: a shell in it by default, the agent itself with --agent,
#                      or the agent unattended on one prompt with --prompt or --prompt-file
#   agentctl check [HARNESS] [--template IMAGE]
#                      a fresh sandbox that runs the boundary checks from inside
#
# HARNESS is claude (default), codex or ollama: the agent the sandbox is made for.
#
# What makes this the boundary:
#   - one microVM per sandbox, with its own kernel, and a new one for every run:
#     nothing one run leaves behind reaches the next
#   - CLONE MODE: the repository is mounted read-only and the agent works on a
#     private clone inside the VM. Nothing it does can change files on the Mac,
#     including .git/hooks. Its only way out is `git push`. The WHOLE repository
#     directory is visible read-only, ignored and untracked files included, so no
#     secret may live in it: this refuses to start while it finds a file whose
#     name looks like one.
#   - network: a deny-all preset, plus the hosts in sandbox/allowlist.txt (and
#     allowlist-build.txt with --build-network). What a sandbox can really reach is
#     probed from inside it on every start.
#   - no GitHub credential inside the VM: the sbx proxy on the host swaps a
#     placeholder for a one-hour token of YOUR agent GitHub App, which a helper on
#     the host mints on demand, for this repository only, with one fixed set of
#     permissions (push branches, open and comment on pull requests, issues). The
#     App's private key never leaves the host.
#   - SSH agent forwarding and the shared skills store are turned off.
#
# Nothing from the repository is executed on the host by this script: the code it
# runs is the installed kit, started with an isolated Python (-I).
#
# Before the first run, put your agent App's id and private key on the HOST:
#   ~/.config/agent-app/app-id      (one line: the App ID)
#   ~/.config/agent-app/key.pem     (chmod 600)
#
# With --no-token the sandbox gets no GitHub credential at all: the kit checks that
# GitHub refuses any token the sandbox holds. Whatever a run leaves in
# /tmp/agentctl-output/ in the sandbox is copied to the host, as data, before the
# sandbox is removed.
#
# Run on a Mac with sbx v0.54.1 (November 2026); docs/status.md says what has been
# seen working and what not. Run docs/checklist.md after setup.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
kit="$(cd "$here/.." && pwd)"
conf="${AGENT_APP_DIR:-$HOME/.config/agent-app}"
state="${XDG_STATE_HOME:-$HOME/.local/state}/agent-sandbox-kit"

die() { echo "$*" >&2; exit 1; }

# AGENT_TIMING=1: seconds since the command started, per step, on stderr (from the
# sandbox-creating subprocess too, whose output goes to the run's log and is shown).
timing() {
  [ "${AGENT_TIMING:-0}" = "1" ] || return 0
  python3 -I -c 'import sys, time; print(f"timing: {time.time() - float(sys.argv[1]):6.2f}s {sys.argv[2]}", file=sys.stderr)' \
    "$AGENT_TIMING_T0" "$1" || true
}
if [ "${AGENT_TIMING:-0}" = "1" ] && [ -z "${AGENT_TIMING_T0:-}" ]; then
  AGENT_TIMING_T0="$(python3 -I -c 'import time; print(time.time())')"; export AGENT_TIMING_T0
fi

# How often the sbx proxy asks the host helper for a fresh GitHub token, and how long
# a token the helper hands out must still be valid. A token lives 60 minutes and the
# proxy keeps the one it got until it asks again, so the second must be larger than
# the first: otherwise a token cached at the last request would expire in between.
# The difference (13 minutes) is the slack for a late refresh plus the Mac's clock
# running behind GitHub's. The minimum must stay below GitHub's 60-minute lifetime:
# a freshly minted token is always handed out, a cached one only above the minimum.
TOKEN_REFRESH_MINUTES=45
TOKEN_MIN_VALID_MINUTES=58
[ "$TOKEN_MIN_VALID_MINUTES" -gt "$TOKEN_REFRESH_MINUTES" ] && [ "$TOKEN_MIN_VALID_MINUTES" -le 58 ] \
  || die "TOKEN_MIN_VALID_MINUTES must be above TOKEN_REFRESH_MINUTES and at most 58"
need_sbx() { command -v sbx >/dev/null || die "sbx not found. Install Docker Sandboxes first: https://docs.docker.com/ai/sandboxes/"; }

# The kit's own tooling, isolated from the current directory and from PYTHONPATH.
agentctl() { python3 -I "$kit/tools/run.py" "$@"; }

# git run on the host, in a repository an agent may have touched: its configuration
# must not be able to start a program (core.fsmonitor), and nothing may run hooks.
hgit() { git -c core.fsmonitor=false -c core.untrackedCache=false -c core.hooksPath=/dev/null "$@"; }

# A short hash, without git (hash-object reads the repository's configuration).
short_hash() { python3 -I -c 'import hashlib, sys; print(hashlib.sha256(sys.argv[1].encode()).hexdigest()[:6])' "$1"; }

valid_harness() { case "$1" in claude|codex|ollama) ;; *) die "unknown harness: $1 (claude, codex or ollama)" ;; esac; }
valid_label() { [[ "$1" =~ ^[a-z0-9][a-z0-9-]{0,19}$ ]] || die "not a label (a-z, 0-9, -; at most 20): $1"; }
valid_mcp() { [[ "$1" =~ ^[a-z0-9][a-z0-9-]{0,39}$ ]] || die "not an MCP server name (a-z, 0-9, -; at most 40): $1"; }
# A template: the image a sandbox starts from instead of the harness's default
# (`sbx create --template`). It must be pinned by digest (IMAGE@sha256:...), since
# whoever can push to an image's repository can move a tag; Docker reads a name with
# no host as Docker Hub's (node:22 is docker.io/library/node:22). The one exception,
# checked in create: a name with no `/` that `sbx template ls` lists, a template in
# sbx's own store on this Mac (`sbx template load`), which only this Mac's user can
# put there.
TEMPLATE_RE='^([a-z0-9][a-z0-9.-]*(:[0-9]+)?/)?[a-z0-9][a-z0-9._/-]*(:[A-Za-z0-9_][A-Za-z0-9_.-]{0,127})?(@sha256:[0-9a-f]{64})?$'
valid_template() {  # the reference's form; a tag without a digest only for a local name
  [ "${#1}" -le 255 ] && [[ "$1" =~ $TEMPLATE_RE ]] || die "not an image reference: $1"
  pinned_template "$1" || [[ "$1" != */* ]] \
    || die "a template must be pinned by digest (IMAGE@sha256:...): $1"
}
pinned_template() { [[ "$1" =~ @sha256:[0-9a-f]{64}$ ]]; }
local_template() {  # local_template NAME:TAG: `sbx template ls` lists it; fails closed
  local listing name="${1%:*}" tag="${1##*:}"
  [ "$name" != "$1" ] || tag=latest
  listing="$(sbx template ls 2>/dev/null)" || return 1
  # Not verified: the listing's columns. After its header line, accept NAME:TAG as the
  # first field, or NAME and TAG as the first two; nothing else on a line counts.
  printf '%s\n' "$listing" | awk -v n="$name" -v t="$tag" \
    'NR > 1 && ($1 == n ":" t || ($1 == n && $2 == t)) { f = 1 } END { exit f ? 0 : 1 }'
}
valid_name() { [ "${#1}" -le 63 ] || die "sandbox name too long (${#1} > 63 characters): $1"; }

# The repository the sandbox is for: AGENT_PROJECT_DIR, or the one the current
# directory is in.
repository() {
  local dir="${AGENT_PROJECT_DIR:-}"
  [ -n "$dir" ] || dir="$(hgit rev-parse --show-toplevel 2>/dev/null)" \
    || die "not inside a git repository. Run this from the repository the agent should work on."
  project="$(cd "$dir" && hgit rev-parse --show-toplevel 2>/dev/null)" || die "not a git repository: $dir"
  [ "$project" != "$kit" ] || die "This is the kit itself. Run it from the repository the agent should work on."
  case "$project" in
    "$HOME/Documents"*|"$HOME/Desktop"*|"$HOME/Library"*)
      die "Refusing: $project is inside a folder that may be synced or private. Move the repository to ~/dev." ;;
  esac
  # owner/name of the origin remote. repo-name accepts only a plain GitHub URL and
  # GitHub's own characters for names, so what follows may be used in paths; it is
  # still never put into script text (see install_helper).
  origin="$(hgit -C "$project" config --get remote.origin.url)" || die "$project has no origin remote."
  full="$(agentctl repo-name "$origin")" || die "origin is not a plain GitHub URL: $origin"
  owner="${full%%/*}"; repo_name="${full#*/}"
  # Sandbox names are limited to 63 characters, so they carry a short tag: the first
  # 8 characters of the name and 6 of a hash of owner/name.
  tag="$(printf '%s' "$repo_name" | tr '[:upper:]' '[:lower:]' | tr -c 'a-z0-9\n' '-' | cut -c1-8 | sed 's/-*$//')-$(short_hash "$(printf '%s' "$full" | tr '[:upper:]' '[:lower:]')")"
  # One folder per owner and per name: two repositories never share a helper or logs.
  helper_dir="$state/helpers/$owner/$repo_name"
  helper="$helper_dir/github-token"
  log_dir="$state/logs/$owner/$repo_name"
}

# One helper per repository; the sbx proxy runs it on the host
# when the sandbox needs a GitHub token. Rewritten on every run, so it always points
# at the kit that is running. The repository's name reaches it as data, in a file
# next to it, never as script text: the name comes from the repository's own
# configuration. The paths written into it are the kit's, this user's and the
# absolute python3 found now (the sbx daemon's PATH may differ).
install_helper() {
  if [ ! -s "$conf/app-id" ] || [ ! -s "$conf/key.pem" ]; then
    die "Put your agent App's id in $conf/app-id and its private key in $conf/key.pem first (docs/setup.md)."
  fi
  chmod 600 "$conf/key.pem"
  local py
  py="$(command -v python3)" || die "python3 not found"
  case "$kit$conf$py" in *[\"\$\`\\]*) die "a path contains a quote, \$, \` or \\: $kit $conf $py" ;; esac
  mkdir -p "$helper_dir"
  printf '%s\n' "$full" > "$helper_dir/repository.new"
  mv -f "$helper_dir/repository.new" "$helper_dir/repository"
  cat > "$helper.new" <<EOF
#!/usr/bin/env bash
# Prints a one-hour token of the agent GitHub App for the repository named in
# ./repository. Run by the sbx proxy on the host.
set -euo pipefail
here="\$(cd "\$(dirname "\$0")" && pwd)"
IFS= read -r repo < "\$here/repository"
cd /
export AGENT_APP_ID="\$(cat "$conf/app-id")" AGENT_APP_KEY="$conf/key.pem"
exec "$py" -I "$kit/tools/run.py" app-token --repo "\$repo" --min-valid-minutes $TOKEN_MIN_VALID_MINUTES --record "\$here/issued.sha256"
EOF
  chmod 700 "$helper.new"
  mv -f "$helper.new" "$helper"
  # Older versions had a helper per profile; nothing points at those any more.
  rm -f "$helper-write" "$helper-read" "$helper_dir/issued-write.sha256" "$helper_dir/issued-read.sha256"
}

no_secrets_in_tree() {
  # Clone mode mounts the whole directory: every file that is not tracked is listed
  # here, whether git ignores it or not.
  local found
  # -z: names arrive as they are. Otherwise git quotes a path with unusual
  # characters, and the closing quote would hide the file's ending from the pattern.
  local listing
  listing="$(hgit -C "$project" ls-files --others -z | tr '\n\0' '?\n')" || die "cannot list the files of $project"
  found="$(printf '%s\n' "$listing" \
    | grep -iE '(^|/)(\.env[^/]*|[^/]*\.pem|[^/]*\.key|[^/]*\.p12|[^/]*\.pfx|id_rsa[^/]*|id_ed25519[^/]*|id_ecdsa[^/]*|credentials[^/]*|[^/]*secret[^/]*|\.netrc|\.npmrc|\.pypirc)$' || true)"
  if [ -n "$found" ] && [ "${AGENT_ALLOW_FILES_IN_TREE:-0}" != "1" ]; then
    echo "These untracked files in $project would be readable from inside every sandbox:" >&2
    printf '%s\n' "$found" | sed 's/^/  /' >&2
    die "Move them out of the repository (credentials belong outside the repository, for example in ~/.config/). To proceed anyway: AGENT_ALLOW_FILES_IN_TREE=1"
  fi
  # .git/ is mounted too, so the repository's own git configuration is readable inside.
  # Refuse anything in it that can carry a credential: a user or token in a remote
  # URL (scp form included; git@ is the normal SSH user) or in an insteadOf rewrite,
  # any credential.* setting, an extra HTTP header. Only this repository's files are
  # read (--local, with what they include): your global configuration stays on the Mac.
  local cfg
  cfg="$(hgit -C "$project" config --local --includes --list)" || die "cannot read the git configuration of $project"
  local with_user
  # Remote URLs that carry a user, apart from the normal SSH user git@github.com.
  with_user="$(printf '%s\n' "$cfg" | grep -iE '^remote\.[^=]*\.(url|pushurl)=([a-z+]+://[^/]*@|[^/:@]+@)' \
    | grep -ivE '=(ssh://)?git@github\.com[:/]' || true)"
  if [ -n "$with_user" ]; then
    die "A remote URL of $project carries a user or token, which the sandbox could read. Use a plain https://github.com/OWNER/REPO or git@github.com:OWNER/REPO URL."
  fi
  if printf '%s\n' "$cfg" | grep -iqE '^url\..*@.*\.(insteadof|pushinsteadof)=|^credential\.|^http\..*extraheader='; then
    die "The git configuration of $project holds a credential setting (credential.*, http.*.extraheader, or a url.*.insteadOf with a user in it), which the sandbox could read. Remove it from .git/config."
  fi
}
probe_all() {  # probe_all NAME SPEC... -> "INDEX<TAB>RESULT" per SPEC; RESULT: "HTTP <code>", NONE or NOCURL
  # SPEC is proxy:URL or direct:URL. "direct" bypasses any proxy the sandbox is told
  # about, to see whether the VM can reach the internet without the sbx proxy at all.
  # All probes run at once in one `sbx exec`. Each line carries its probe's index, so
  # a line lost or added by anything in between cannot shift a verdict onto another.
  local name="$1"; shift
  # shellcheck disable=SC2016  # expanded by the shell inside the sandbox
  sbx exec "$name" -- sh -c '
    if ! command -v curl >/dev/null 2>&1; then i=0; for s; do i=$((i + 1)); printf "%s\tNOCURL\n" "$i"; done; exit 0; fi
    d="$(mktemp -d)" || exit 1
    i=0
    for s; do
      i=$((i + 1))
      (
        url="${s#*:}"
        if [ "${s%%:*}" = direct ]; then set -- --noproxy "*"; else set --; fi
        code="$(curl -sS -o /dev/null -m 10 -w "%{http_code}" "$@" "$url" 2>/dev/null)" || code=000
        if [ "$code" = 000 ]; then r=NONE; else r="HTTP $code"; fi
        printf "%s\n" "$r" > "$d/$i.tmp" && mv "$d/$i.tmp" "$d/$i"
      ) &
    done
    wait
    i=0; for s; do i=$((i + 1)); [ -s "$d/$i" ] && printf "%s\t%s\n" "$i" "$(cat "$d/$i")"; done
    rm -rf "$d"' agentctl-probe "$@" 2>/dev/null || true
}
verify_no_github_credential() {  # verify_no_github_credential NAME
  # sandbox/github-probe.sh, run from a login shell in the sandbox (sbx exec), asks
  # the GitHub API and git over https whether a credential is behind a request with
  # no Authorization header and with each of GH_TOKEN and GITHUB_TOKEN that is set.
  # It sees the environment of `sbx exec`; that the agent's own process (`sbx run`)
  # gets the same is not verified (checklist A32).
  # Only 401 shows there is no credential, for the API and for git alike: GitHub
  # answers 401 to a git-receive-pack request without a credential or with a bad one,
  # for a public repository as for a private one (GitHub's behaviour as known, not
  # yet seen from a sandbox). 2xx means a credential is behind the request. Anything
  # else shows nothing either way and also stops the run: no answer, 5xx, and 403,
  # which a valid credential without push rights would get from git, and which an
  # App installation token is expected to get from GET /user ("Resource not
  # accessible by integration"; from memory, not verified). Failing closed there is
  # the point: a working token must never pass for no token.
  local keys=(api-bare git-bare api-GH_TOKEN git-GH_TOKEN api-GITHUB_TOKEN git-GITHUB_TOKEN)
  local results=() line key value i tools="" what
  while IFS= read -r line; do
    key="${line%%$'\t'*}"; value="${line#*$'\t'}"
    [ "$key" = tools ] && { tools="$value"; continue; }
    for i in "${!keys[@]}"; do
      [ "$key" = "${keys[$i]}" ] || continue
      [ -z "${results[i]:-}" ] || die "the GitHub probe of sandbox $1 answered twice; not starting."
      results[i]="$value"
    done
  done < <(sbx exec "$1" -- sh -lc "$(cat "$here/github-probe.sh")" agentctl-ghprobe "$full" 2>/dev/null || true)
  [ -z "$tools" ] || die "cannot confirm that sandbox $1 has no GitHub credential: $tools in the sandbox."
  for i in "${!keys[@]}"; do
    key="${keys[$i]}"; value="${results[i]:-}"
    case "${key%%-*}" in api) what="api.github.com/user" ;; *) what="git over https to github.com/$full" ;; esac
    case "$key:$value" in
      *-GH_TOKEN:unset|*-GITHUB_TOKEN:unset|*:401) ;;
      *-bare:2??) die "sandbox $1 was started without a token, but GitHub accepts a request from it that carries no credential ($what): the proxy adds one on its own. Look for a github secret set for every sandbox: sbx secret ls" ;;
      *:2??) die "sandbox $1 was started without a token, but GitHub accepts its ${key#*-} ($what): a GitHub credential is behind it. Look for a github secret set for every sandbox: sbx secret ls" ;;
      *-bare:*) die "cannot confirm that sandbox $1 has no GitHub credential: $what answered ${value:-nothing} with no Authorization header, not 401." ;;
      *) die "cannot confirm that sandbox $1 has no GitHub credential: $what answered ${value:-nothing} with its ${key#*-}, not 401." ;;
    esac
  done
}
verify_network() {  # verify_network NAME NETWORK
  local specs=() results=() line idx value i spec url result n
  cannot_check() {
    [ "${AGENT_SKIP_NETWORK_PROBE:-0}" = "1" ] && return 0
    die "cannot check what sandbox $1 can reach: $2.
To proceed without the check: AGENT_SKIP_NETWORK_PROBE=1"
  }
  # Must answer: on the allowlist. Must be blocked through the proxy: no rule allows
  # them (registries only without --build-network). Must not answer around the proxy,
  # by name and by address: any answer means a way out that no allowlist governs.
  specs=(proxy:https://github.com/ proxy:https://example.com/)
  [ "$2" = "build" ] || specs+=(proxy:https://registry.npmjs.org/)
  specs+=(direct:https://example.com/ direct:https://1.1.1.1/)
  n=${#specs[@]}
  while IFS= read -r line; do
    idx="${line%%$'\t'*}"; value="${line#*$'\t'}"
    case "$idx" in ''|*[!0-9]*) continue ;; esac            # not a probe line
    [ "$idx" -ge 1 ] && [ "$idx" -le "$n" ] || continue
    [ -z "${results[idx - 1]:-}" ] || die "probe $idx of sandbox $1 answered twice; not starting."
    results[idx - 1]="$value"
  done < <(probe_all "$1" "${specs[@]}")
  # Some results but not all: something went wrong in a way that skipping the check
  # (meant for a sandbox that cannot run probes at all) must not cover.
  if [ "${#results[@]}" -gt 0 ] && [ "${#results[@]}" -lt "$n" ]; then
    die "only ${#results[@]} of $n network probes of sandbox $1 gave a result; not starting."
  fi
  for i in "${!specs[@]}"; do
    spec="${specs[$i]}"; url="${spec#*:}"; result="${results[$i]:-}"
    case "$i:${spec%%:*}" in
      0:proxy)
        case "$result" in
          "HTTP 2"??|"HTTP 3"??) ;;
          *) cannot_check "$1" "github.com, which is on the allowlist, did not answer from inside it (${result:-sbx exec failed})" ;;
        esac ;;
      *:proxy)
        case "$result" in
          NONE|"HTTP 4"??|"HTTP 5"??) ;;
          "HTTP 2"??|"HTTP 3"??) die "sandbox $1 can reach $url, which no rule of this project allows for it.
The sbx network preset is not deny-all, or a machine-wide rule allows it. See docs/setup.md in the kit." ;;
          *) cannot_check "$1" "$url: ${result:-no result}" ;;
        esac ;;
      *:direct)
        # As above, a 4xx or 5xx is taken for a refusal by whatever answered in the
        # host's place (a transparent proxy would). On sbx v0.54.1 a direct
        # connection was cut during the TLS handshake (NONE).
        case "$result" in
          NONE|"HTTP 4"??|"HTTP 5"??) ;;
          "HTTP 2"??|"HTTP 3"??) die "sandbox $1 reached $url without the proxy: the VM has direct network access. Do not use it." ;;
          *) cannot_check "$1" "$url around the proxy: ${result:-no result}" ;;
        esac ;;
      *) die "unknown network probe: $spec" ;;
    esac
  done
}
allow_hosts() {  # allow_hosts FILE [sbx policy options...]
  local file="$1"; shift
  while IFS= read -r line; do
    host="${line%%#*}"; host="$(echo "$host" | tr -d '[:space:]')"
    [ -z "$host" ] || sbx policy allow network "$@" "$host"
  done < "$file"
}

host_count() {  # host_count FILE: the hosts allow_hosts would add
  local n=0 line host
  while IFS= read -r line; do
    host="${line%%#*}"; host="$(echo "$host" | tr -d '[:space:]')"
    [ -z "$host" ] || n=$((n + 1))
  done < "$1"
  echo "$n"
}
global_allow_count() {  # network allow rules that apply to all sandboxes, per `sbx policy ls`
  local listing
  listing="$(sbx policy ls)" || return 1
  # Fails closed: a network summary in any other form (allow-all, say) is not a count.
  echo "$listing" | awk '
    $2 == "local" && $3 == "all" && /network:/ {
      if (match($0, /network: [0-9]+ allow/)) { split(substr($0, RSTART, RLENGTH), f, " "); n += f[2] }
      else if ($0 !~ /network: deny/) bad = 1
    }
    END { if (bad) exit 1; print n + 0 }'
}
daemon_ready() {  # the daemon answers again after a restart or reset
  local _
  # `sbx ls`, not `policy ls`: right after a reset there is no policy to list.
  for _ in $(seq 1 "${AGENT_DAEMON_WAIT:-30}"); do sbx ls >/dev/null 2>&1 && return 0; sleep 1; done
  return 1
}

create() {  # create NAME HARNESS NETWORK SETTINGS_FILE RECORD TOKEN [MCP...]
  # TOKEN is github (the App token through the proxy) or none (no GitHub secret at
  # all). Each MCP is a host MCP server registered with `sbx mcp add`.
  # Run as a process of its own (`sbx.sh _create`), never as `( create ... ) || ...`:
  # bash ignores errexit inside a command whose status is tested, so a failed
  # `sbx create` or `sbx secret set` would not stop it. RECORD gets the sandbox's
  # name once the name is known to be free and before `sbx create` runs, so that a
  # sandbox half made by a failed `sbx create` is removed too; a name that was
  # already taken is never written, so another run's sandbox is never removed.
  valid_name "$1"
  case "$6" in github|none) ;; *) die "unknown token mode: $6" ;; esac
  local mcp_flags=() mcp_names="" m template_flags=() template="${AGENT_RUN_TEMPLATE:-}"
  if [ -n "$template" ]; then
    valid_template "$template"
    pinned_template "$template" || local_template "$template" \
      || die "a template must be pinned by digest (IMAGE@sha256:...), or be one \`sbx template ls\` lists on this Mac: $template"
    template_flags=(--template "$template")
  fi
  for m in "${@:7}"; do
    valid_mcp "$m"
    mcp_flags+=(--static-mcp "$m"); mcp_names="${mcp_names:+$mcp_names,}$m"
  done
  no_secrets_in_tree
  # Never reuse a sandbox: whatever an earlier run left in it would carry over.
  if sbx ls 2>/dev/null | grep -qw -- "$1"; then
    echo "sandbox $1 already exists. Remove it first: sbx rm --force $1" >&2; exit 3
  fi
  printf '%s\n' "$1" > "$5"
  timing "checks before create"
  # ${a[@]+...}: an empty array under set -u, in bash 3.2 too.
  (cd "$project" && sbx create --clone --name "$1" ${template_flags[@]+"${template_flags[@]}"} ${mcp_flags[@]+"${mcp_flags[@]}"} "$2" .)
  timing "sbx create"
  # The network rules this sandbox gets come first, on their own: they are quick, and
  # the probes must see them. Then two things that do not depend on each other run
  # while the network is probed: the token and the harness settings. Each is waited
  # for and its failure stops the start, as when they ran one after another; if the
  # start stops early, they are stopped first, so nothing works on a sandbox that is
  # being removed.
  if [ "$3" = "build" ]; then allow_hosts "$here/allowlist-build.txt" --sandbox "$1"; fi
  # Ollama on the host, for this sandbox only.
  if [ "$2" = "ollama" ]; then sbx policy allow network --sandbox "$1" localhost:11434; fi
  timing "network rules"
  secret_pid=""; settings_pid=""
  # shellcheck disable=SC2329  # run by the EXIT trap
  stop_background() {
    local pid
    # The settings job is a subshell: stop the sbx command it is running too. Its
    # children are found by parent PID (never by a name pattern) before the parent
    # is stopped, and stopped after it, so the parent cannot go on to its next step.
    local kids
    for pid in $secret_pid $settings_pid; do
      kids="$(pgrep -P "$pid" 2>/dev/null || true)"
      kill "$pid" 2>/dev/null || true
      # shellcheck disable=SC2086  # a list of PIDs
      [ -z "$kids" ] || kill $kids 2>/dev/null || true
    done
    wait 2>/dev/null || true
  }
  trap stop_background EXIT
  # The real token never enters the VM: the proxy asks the helper when it needs one.
  # With no token, no secret is set: the sandbox has nothing to swap.
  if [ "$6" = github ]; then
    sbx secret set github --sandbox "$1" --command "$helper" --refresh "${TOKEN_REFRESH_MINUTES}m" &
    secret_pid=$!
  fi
  # Deny rules for the harness: a second, soft layer under the token and the network.
  if [ "$2" = "claude" ]; then
    { sbx exec "$1" -- mkdir -p /home/agent/.claude && sbx cp "$4" "$1:/home/agent/.claude/settings.json"; } &
    settings_pid=$!
  fi
  verify_network "$1" "$3"
  timing "network probes"
  if [ -n "$secret_pid" ]; then
    wait "$secret_pid" || { secret_pid=""; die "sbx secret set failed for sandbox $1; it has no GitHub token."; }
    secret_pid=""
    timing "sbx secret set (runs the token helper)"
  else
    # Nothing of the kit's sets a credential; this catches one that reaches the
    # sandbox anyway, for example from a github secret set for every sandbox. sbx sets
    # a GH_TOKEN placeholder in every sandbox even then (seen on v0.54.1), so what
    # counts is whether GitHub accepts it, not whether it is set.
    verify_no_github_credential "$1"
    timing "no GitHub credential in the sandbox"
  fi
  if [ -n "$settings_pid" ]; then
    wait "$settings_pid" || { settings_pid=""; die "could not copy the Claude Code settings into sandbox $1."; }
    settings_pid=""
  fi
  timing "harness settings"
  trap - EXIT
  if [ "$6" = github ]; then echo "sandbox $1: network=$3 token=app${mcp_names:+ mcp=$mcp_names}${template:+ template=$template}"
  else echo "sandbox $1: network=$3 token=none${mcp_names:+ mcp=$mcp_names}${template:+ template=$template}"; fi
}

conflict() {
  echo "--agent, --prompt and --prompt-file cannot be combined, and each is given once" >&2
  usage_run
}

usage_run() {
  sed -n '6,11p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
  exit 1
}

# Records of runs whose sandbox may still exist: ended without cleaning up (killed,
# the Mac restarted, `sbx rm` failed), or still running. Nothing removes them on its
# own: whether a run is still going is something only the person at the Mac knows.
# A leftover sandbox still holds a secret whose helper mints fresh tokens.
leftovers() {
  local rec
  for rec in "$log_dir"/run.??????; do
    [ -s "$rec" ] && head -n 1 "$rec"
  done
  return 0
}

# start HARNESS NETWORK SETTINGS LABEL [TOKEN [MCP...]]: create a sandbox for this
# run and arrange its removal however the run ends. Sets $name and $log. TOKEN is
# github (default) or none.
start() {
  need_sbx
  timing "start"
  repository
  local token="${5:-github}"
  # The helper is only for the token; without one, no App is needed.
  if [ "$token" = none ]; then no_global_github_secret; else install_helper; fi
  timing "repository and helper"
  valid_harness "$1"; valid_label "$4"
  [ -f "$3" ] || die "no such settings file: $3"
  mkdir -p "$log_dir"
  local left
  left="$(leftovers)"
  if [ -n "$left" ]; then
    echo "Sandboxes of earlier runs of this repository may still exist (or those runs are still going):" >&2
    printf '%s\n' "$left" | sed 's/^/  /' >&2
    echo "When no run of this repository is active: agentctl clean" >&2
  fi
  # Unique per invocation: 48 random bits.
  stamp="$(od -An -N6 -tx1 /dev/urandom | tr -d ' \n')"
  name="ag-$tag-$4-$1-$stamp"
  valid_name "$name"
  log="$log_dir/$4-$1-$stamp.log"
  json_note sandbox "$name"; json_note log "$log"
  # This run's record, its own file. It gets the sandbox's name once that name is
  # known to be free; removal checks the name in it, never a file another run owns.
  record="$(mktemp "$log_dir/run.XXXXXX")"
  # shellcheck disable=SC2329  # run by the EXIT trap
  cleanup() {
    # Nothing may stop the removal halfway: a signal now would skip `sbx rm` and leave
    # the sandbox, and its token helper, behind. What runs from here on inherits the
    # ignored signals; the output copy bounds its own time and kills with SIGKILL.
    trap '' INT TERM HUP
    if [ "$(head -n 1 "$record" 2>/dev/null)" = "$name" ]; then
      # Before removal: what the run left for the host (set by `run` once it started).
      [ "${collect_output:-0}" = 1 ] && { copy_output || true; }
      local rm_rc=0 rm_limit="${AGENT_RM_TIMEOUT:-120}"
      [[ "$rm_limit" =~ ^[0-9]{1,4}$ ]] || rm_limit=120
      bounded "$rm_limit" sbx rm --force "$name" >> "$log" 2>&1 || rm_rc=$?
      if [ "$rm_rc" -eq 0 ]; then
        timing "sbx rm"
        rm -f "$record"
        # Only once the sandbox is gone; a failure here is a warning, not the run's status.
        bounded "$rm_limit" prune_refs "$name" > /dev/null 2>> "$log" \
          || echo "warning: could not remove refs/sandboxes/$name/ from $project; agentctl clean will try again" >&2
      elif [ "$rm_rc" -eq 124 ]; then
        echo "WARNING: sbx rm did not finish within $rm_limit s and was stopped; sandbox $name may still exist. When no run of this repository is active: agentctl clean" >&2
      else
        echo "WARNING: could not remove sandbox $name. When no run of this repository is active: agentctl clean" >&2
      fi
    else
      rm -f "$record"
    fi
    return 0
  }
  trap cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  # A closed terminal window: bash 3.2 (macOS) may not run the EXIT trap on an
  # untrapped SIGHUP.
  trap 'exit 129' HUP
  rc=0
  # The template is passed only from this run's own --template, never inherited.
  AGENT_PROJECT_DIR="$project" AGENT_RUN_TEMPLATE="${template:-}" bash "${BASH_SOURCE[0]}" _create "$name" "$1" "$2" "$3" "$record" "$token" "${@:6}" > "$log" 2>&1 || rc=$?
  if [ "$rc" -ne 0 ]; then
    cat "$log" >&2
    exit 1
  fi
  # The start line, as the log has it: the network, the token and any MCP servers.
  grep -E '^sandbox [^ ]+: network=' "$log" >&2 || true
  [ "${AGENT_TIMING:-0}" = "1" ] && grep '^timing:' "$log" >&2
  timing "sandbox ready"
}

# bounded SECONDS COMMAND...: run COMMAND (a program or a function) with the default
# INT, TERM and HUP dispositions, which cleanup has set to ignored; stop it, and
# what it started, with SIGKILL after SECONDS. The command's status, or 124.
bounded() {
  local limit="$1" pid kids tenths=0
  shift
  ( trap - INT TERM HUP; "$@" ) &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    if [ "$tenths" -ge $((limit * 10)) ]; then
      kids="$(pgrep -P "$pid" 2>/dev/null || true)"
      kill -KILL "$pid" 2>/dev/null || true
      # shellcheck disable=SC2086  # a list of PIDs
      [ -z "$kids" ] || kill -KILL $kids 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
      return 124
    fi
    sleep 0.1
    tenths=$((tenths + 1))
  done
  wait "$pid"
}

# sbx mirrors each sandbox's branches into the host repository as
# refs/sandboxes/NAME/..., and keeps them after the sandbox is gone so that
# unpushed work can be recovered. Work is meant to be pushed, so the kit removes
# them: a sandbox's own when the kit removes that sandbox, and in `clean` those
# of sandboxes sbx no longer lists.
prune_refs() {  # prune_refs NAME: remove refs/sandboxes/NAME/*; prints how many
  local refs ref n=0
  refs="$(hgit -C "$project" for-each-ref --format='%(refname)' "refs/sandboxes/$1/")" || return 1
  while IFS= read -r ref; do
    [ -n "$ref" ] || continue
    hgit -C "$project" update-ref -d "$ref" || return 1
    n=$((n + 1))
  done <<< "$refs"
  echo "$n"
}

# What a run hands back: /tmp/agentctl-output/ in the sandbox, copied to
# $log_dir/LABEL-HARNESS-STAMP.out/ on the host. Data only, never run. The sandbox
# streams it as a tar archive (`sbx exec ... tar -cf -`), which the host reads with
# a byte cap and a time limit and unpacks itself: regular files and folders only,
# no absolute or `..` paths, into a fresh 0700 folder, files 0600. Anything else is
# skipped with a warning. Over the cap, nothing is kept. A failure warns and leaves
# the run's status alone.
OUTPUT_MAX_BYTES=$((50 * 1024 * 1024))
copy_output() {
  local dest="$log_dir/$label-$harness-$stamp.out" staging rc=0 limit="${AGENT_OUTPUT_TIMEOUT:-120}"
  [[ "$limit" =~ ^[0-9]{1,4}$ ]] || limit=120
  staging="$(mktemp -d "$log_dir/.out.XXXXXX")" || { echo "warning: the run's output was not copied: no folder for it" >&2; return 0; }
  chmod 700 "$staging"
  python3 -I - "$name" "$staging" "$limit" "$OUTPUT_MAX_BYTES" <<'PYOUT' || rc=$?
import os, posixpath, select, subprocess, sys, tarfile, tempfile, time

name, root, limit, cap = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
deadline = time.monotonic() + limit

class Fail(Exception):
    pass

def stream(args, out, most):
    """Run `sbx exec NAME -- ARGS`; copy at most MOST bytes of its stdout to OUT."""
    p = subprocess.Popen(["sbx", "exec", name, "--", *args], stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        got = 0
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise Fail(f"it took longer than {limit} s")
            ready, _, _ = select.select([p.stdout], [], [], left)
            if not ready:
                continue
            chunk = os.read(p.stdout.fileno(), 65536)
            if not chunk:
                break
            got += len(chunk)
            if got > most:
                raise Fail(f"it is over {cap // 2**20} MB")
            out.write(chunk)
        return p.wait(timeout=max(deadline - time.monotonic(), 0.1))
    except subprocess.TimeoutExpired:
        raise Fail(f"it took longer than {limit} s")
    finally:
        if p.poll() is None:
            p.kill()          # SIGKILL: the caller ignores TERM, and so would sbx
            p.wait()
        p.stdout.close()

class Sink:
    def __init__(self):
        self.data = b""
    def write(self, b):
        self.data += b

try:
    if stream(["test", "-d", "/tmp/agentctl-output"], Sink(), 4096) != 0:
        sys.exit(3)                                   # the run left nothing
    du = Sink()
    if stream(["du", "-sk", "/tmp/agentctl-output"], du, 4096) == 0:
        # What the sandbox says is only a first look; the cap below is what holds.
        words = du.data.split()
        if words and words[0].isdigit() and int(words[0]) * 1024 > cap:
            raise Fail(f"it is {int(words[0]) // 1024} MB in the sandbox, over {cap // 2**20} MB")
    with tempfile.TemporaryFile(dir=os.path.dirname(root)) as archive:
        # Room for the tar headers of many small files on top of the content cap.
        if stream(["tar", "-C", "/tmp/agentctl-output", "-cf", "-", "."], archive, 2 * cap) != 0:
            raise Fail("tar in the sandbox failed")
        archive.seek(0)
        try:
            members = tarfile.open(fileobj=archive, mode="r:").getmembers()
        except tarfile.TarError as e:
            raise Fail(f"not a tar archive: {e}")
        keep, total = [], 0
        for m in members:
            path = posixpath.normpath(m.name)
            if path == ".":
                continue
            if path.startswith("/") or path == ".." or path.startswith("../"):
                print(f"warning: skipped {m.name!r} in the run's output: it points outside the folder", file=sys.stderr)
            elif m.issparse() or not (m.isreg() or m.isdir()):
                print(f"warning: skipped {path} in the run's output: not a regular file or folder", file=sys.stderr)
            else:
                total += m.size if m.isreg() else 0
                if total > cap:
                    raise Fail(f"it is over {cap // 2**20} MB")
                keep.append((path, m))
        # The same checks as tarfile's "data" filter and stricter (no links at all),
        # done by hand so that any python3 applies them.
        real_root = os.path.realpath(root)
        for path, m in keep:
            target = os.path.join(root, *path.split("/"))
            parent = os.path.realpath(os.path.dirname(target))
            if parent != real_root and not parent.startswith(real_root + os.sep):
                raise Fail(f"{path} would land outside the folder")
            os.makedirs(os.path.dirname(target), mode=0o700, exist_ok=True)
            if m.isdir():
                os.makedirs(target, mode=0o700, exist_ok=True)
                continue
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "wb") as out:
                archive.seek(m.offset_data)     # an uncompressed archive: the content as is
                left = m.size
                while left:
                    chunk = archive.read(min(left, 1 << 20))
                    if not chunk:
                        raise Fail(f"{path} is cut short")
                    out.write(chunk)
                    left -= len(chunk)
        for top, dirs, files in os.walk(root):
            for d in dirs:
                os.chmod(os.path.join(top, d), 0o700)
            for f in files:
                os.chmod(os.path.join(top, f), 0o600)
        os.chmod(root, 0o700)
except (Fail, OSError) as e:
    print(f"warning: the run's output was not copied: {e}", file=sys.stderr)
    sys.exit(1)
PYOUT
  if [ "$rc" -ne 0 ]; then
    rm -rf "$staging"
    return 0
  fi
  if ! mv "$staging" "$dest"; then
    rm -rf "$staging"
    echo "warning: could not put the run's output at $dest" >&2
    return 0
  fi
  json_note output "$dest"
  echo "output: $dest"
  return 0
}

# --json: the line is printed by json_wrapper, from what the run notes here.
json_note() {  # json_note KEY VALUE
  [ -n "${_AGENTCTL_JSON_RESULT:-}" ] || return 0
  printf '%s=%s\n' "$1" "$2" >> "$_AGENTCTL_JSON_RESULT" || true
}

# `run --json`: the run itself goes on in a child whose stdout is this one's stderr,
# so nothing it starts holds the caller's stdout open; this process keeps it, and
# prints the one JSON line once the child has ended, however it ended: a refused
# option or repository, a failed start, a signal. A signal is passed on to the child
# and to what it is running in the foreground, so that its cleanup runs.
json_wrapper() {
  local result child status
  result="$(mktemp)" || { echo '{"sandbox": null, "harness": null, "label": null, "token": null, "log": null, "output": null, "status": 1}'; exit 1; }
  _AGENTCTL_JSON_RESULT="$result" bash "${BASH_SOURCE[0]}" run "$@" >&2 &
  child=$!
  # shellcheck disable=SC2329  # run by the traps
  pass_on() {
    local kids
    kids="$(pgrep -P "$child" 2>/dev/null || true)"
    kill -TERM "$child" 2>/dev/null || true
    # shellcheck disable=SC2086  # a list of PIDs
    [ -z "$kids" ] || kill -TERM $kids 2>/dev/null || true
  }
  trap pass_on INT TERM HUP
  while :; do
    if wait "$child"; then status=0; else status=$?; fi
    # Above 128 may be a signal that interrupted the wait, not the child's status.
    if [ "$status" -gt 128 ] && kill -0 "$child" 2>/dev/null; then continue; fi
    break
  done
  trap '' INT TERM HUP
  python3 -I - "$result" "$status" <<'PYJSON' || echo '{"sandbox": null, "harness": null, "label": null, "token": null, "log": null, "output": null, "status": 1}'
import json, sys
notes = {}
with open(sys.argv[1]) as f:
    for line in f:
        key, _, value = line.rstrip("\n").partition("=")
        notes[key] = value
token = notes.get("token")
print(json.dumps({"sandbox": notes.get("sandbox"), "harness": notes.get("harness"), "label": notes.get("label"),
                  "token": None if token is None else token == "github", "log": notes.get("log"),
                  "output": notes.get("output"), "status": int(sys.argv[2])}))
PYJSON
  rm -f "$result"
  exit "$status"
}

# --no-token is only true if no github secret reaches the sandbox from elsewhere:
# sbx injects secrets at its proxy, so the sandbox's environment cannot show all of
# them. Fails closed: a github line that names no sandbox of the kit's is taken to
# apply to every sandbox. The format of `sbx secret ls` is not verified.
no_global_github_secret() {
  local listing
  listing="$(sbx secret ls 2>&1)" || die "cannot list the sbx secrets (sbx secret ls); --no-token needs to see that no github secret applies to every sandbox."
  if printf '%s\n' "$listing" | grep -iwE 'github' | grep -vqE '(^|[[:space:]])ag-[^[:space:]]+'; then
    printf '%s\n' "$listing" | sed 's/^/  /' >&2
    die "sbx lists a github secret that may apply to every sandbox (above), so a run with --no-token would still get a GitHub credential through the proxy. Remove it (sbx secret rm), or run without --no-token."
  fi
}

copy_tools() {  # copy_tools NAME: the kit's tools, unpacked by the agent user at /tmp/agentctl
  # Checks run from a copy of the kit's tools put into the sandbox, so they look at
  # the boundary as the agent sees it.
  # The agent user inside the VM must be able to unpack it. Seen on sbx v0.54.1:
  # mktemp makes the bundle 0600 and `sbx cp` appears to keep that, and the
  # installed kit is read-only (directories 0555), which tar and cp carry over.
  # So the bundle is written by Python, which sets every entry's mode itself and
  # adds no macOS metadata. It holds only the kit's public tools, not their tests.
  bundle="$(mktemp)"
  if ! { python3 -I - "$kit/tools" "$bundle" <<'PYBUNDLE'
import sys, tarfile
def entry(info):
    parts = info.name.split("/")
    if "__pycache__" in parts or parts[1:2] == ["tests"]:
        return None
    info.mode = 0o755 if info.isdir() or info.mode & 0o100 else 0o644
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info
with tarfile.open(sys.argv[2], "w") as bundle:
    bundle.add(sys.argv[1], arcname="tools", filter=entry)
PYBUNDLE
  } || ! chmod 644 "$bundle" || ! sbx cp "$bundle" "$1:/tmp/agentctl-tools.tar"; then
    rm -f "$bundle"; die "could not copy the kit's tools into $1."
  fi
  rm -f "$bundle"
  sbx exec "$1" -- sh -c 'mkdir -p /tmp/agentctl && tar -xf /tmp/agentctl-tools.tar -C /tmp/agentctl' \
    || die "could not unpack the kit's tools in $1."
}

case "${1:-}" in
  setup)
    need_sbx
    sbx settings set ssh.agentForwardingEnabled false
    sbx settings set skills.defaultMode off
    # Claude Code's /remote-control inside a sandbox needs the proxy to supply its
    # credentials, which stay on the host. Machine-wide; changed only when asked.
    case "${AGENT_REMOTE_CONTROL:-}" in
      1) sbx settings set claude.remoteControl true ;;
      0) sbx settings set claude.remoteControl false ;;
      "") ;;
      *) die "AGENT_REMOTE_CONTROL must be 1 or 0" ;;
    esac
    # These settings take effect only after a daemon restart. Restart first, so they
    # are in effect even if the preset step below stops.
    sbx daemon restart || die "sbx daemon restart failed; SSH agent forwarding may still be on. Re-run agentctl setup."
    daemon_ready || die "the sbx daemon did not come back after a restart. Re-run agentctl setup."
    # The allowlist only means something on top of the deny-all preset. sbx sets a
    # preset once and cannot change it in place; resetting removes every custom rule
    # on this machine, so that step needs your explicit say-so. --no-input matters:
    # without it, `policy reset` asks which preset to use and initialises it itself.
    if [ "${AGENT_RESET_POLICY:-0}" = "1" ]; then
      sbx --no-input policy reset --force || die "sbx policy reset failed; nothing was initialised. Re-run: AGENT_RESET_POLICY=1 agentctl setup"
      daemon_ready || die "the sbx daemon did not come back after the reset. Re-run: AGENT_RESET_POLICY=1 agentctl setup"
    fi
    hosts="$(host_count "$here/allowlist.txt")"
    if out="$(sbx --no-input policy init deny-all 2>&1)"; then
      add_allows=1
    else
      case "$out" in
        *already*initiali*) ;;
        *) die "sbx policy init deny-all failed: $out
Re-run agentctl setup; if a reset was under way, with AGENT_RESET_POLICY=1." ;;
      esac
      # sbx does not say which preset was chosen. deny-all leaves no global allow
      # rule but the kit's own; "balanced" leaves about 200. More global allow rules
      # than the allowlist has hosts means another preset, or rules added by hand.
      allowed="$(global_allow_count)" || die "cannot read sbx policy ls; the network preset is unknown. Do not run agents."
      if [ "$allowed" -gt "$hosts" ]; then
        die "sbx already has a network preset with $allowed global allow rules (see: sbx policy ls), more than the kit's $hosts.
That is \"balanced\" or \"allow-all\", or rules added by hand. The kit needs deny-all. Re-run as:
  AGENT_RESET_POLICY=1 agentctl setup
That removes ALL your existing sbx network rules on this Mac and stops running sandboxes."
      fi
      add_allows=0; [ "$allowed" -lt "$hosts" ] && add_allows=1
    fi
    # Every sandbox: source control and model providers. Registries are added per run.
    [ "$add_allows" = 1 ] && allow_hosts "$here/allowlist.txt"
    if [ ! -s "$conf/app-id" ] || [ ! -s "$conf/key.pem" ]; then
      echo "Next: create your agent GitHub App and put its id and key in $conf (docs/setup.md)."
    fi
    echo "Done. Log in to your harnesses as the sbx documentation describes."
    ;;
  github-check)
    # Checklist sections C and D, tried for real on a throwaway repository: what the
    # agent token can and cannot do, and whether the rulesets hold.
    # With --long [MINUTES]: only C23, a push, a wait of MINUTES (default 70) and
    # another push, to see the token refreshed beyond its hour.
    shift
    target="${1:-}"; long=""; minutes=70
    [ -n "$target" ] || die "usage: agentctl github-check OWNER/REPO [--long [MINUTES]], from inside a clone of that throwaway repository"
    if [ "${2:-}" = "--long" ]; then
      long=1; minutes="${3:-70}"
      [[ "$minutes" =~ ^[0-9]{1,3}$ ]] || die "not a number of minutes: $minutes"
      [ -z "${4:-}" ] || die "unexpected argument: $4"
      [ "$minutes" -ge 61 ] || echo "note: a wait of $minutes minutes is within the token's hour; C23 will be skipped." >&2
    elif [ -n "${2:-}" ]; then
      die "unknown option: $2"
    fi
    need_sbx
    repository
    [ "$target" = "$full" ] || die "this repository is $full, not $target. Run it from inside a clone of $target."
    command -v gh >/dev/null || die "gh not found: the check opens a pull request and removes what it made as you, with gh."
    if [ "${AGENT_GITHUB_CHECK_YES:-0}" != "1" ]; then
      if [ -n "$long" ]; then
        echo "This pushes a branch to $full with an agent's token, waits $minutes minutes, and pushes again."
        echo "To test the Mac's sleep too, close the lid for part of the wait. It removes the branch afterwards."
      else
        echo "This tries to break $full's rules with an agent's token: it pushes branches and tags, opens"
        echo "and reviews a pull request, and may change the default branch if a rule does not hold."
        echo "It removes what it made afterwards."
      fi
      echo "Use it only on a throwaway repository."
      printf 'Type %s to continue: ' "$full"
      read -r answer || answer=""
      [ "$answer" = "$full" ] || die "stopped; nothing was changed."
    fi
    gh_stamp="$(od -An -N4 -tx1 /dev/urandom | tr -d ' \n')"
    gh_results="$(mktemp)"; prep_file="$(mktemp)"
    # Whatever happens from here on (a failed step, Ctrl-C), what this run made is
    # removed: by names computed from its stamp, never from what a sandbox printed.
    # shellcheck disable=SC2329  # run by the EXIT trap
    gh_cleanup() {
      agentctl github-check-host cleanup --repo "$full" --stamp "$gh_stamp" --prep-file "$prep_file" || true
      rm -f "$gh_results" "$prep_file"
    }
    trap gh_cleanup EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    status=0
    if [ -n "$long" ]; then
      echo "Pushing, waiting $minutes minutes, pushing again..." >&2
      bash "${BASH_SOURCE[0]}" _github-phase long "$gh_stamp" "" "" no "$minutes" >> "$gh_results" \
        || echo "note: the sandbox did not finish." >&2
      agentctl github-check-host report --long --repo "$full" --stamp "$gh_stamp" --prep-file "$prep_file" < "$gh_results" || status=$?
      exit "$status"
    fi
    agentctl github-check-host prepare --repo "$full" --stamp "$gh_stamp" > "$prep_file" \
      || die "could not prepare $full with gh."
    gh_pr=""; gh_pr_opened=""; gh_tag=""; gh_rulesets="no"
    while IFS='=' read -r key value; do
      case "$key" in
        pr) gh_pr="$value" ;; pr_opened) gh_pr_opened="$value" ;; tag) gh_tag="$value" ;; rulesets) gh_rulesets="$value" ;;
      esac
    done < "$prep_file"
    [ "$gh_rulesets" != "no" ] || echo "note: the main and tags rulesets are not both active on $full; section D is skipped (agentctl rulesets $full)." >&2
    [ "$gh_rulesets" != "base" ] || echo "note: main-merge is not applied on $full, so the agent token can merge; D3 is skipped." >&2
    [ -n "$gh_pr" ] || echo "note: no mergeable pull request could be opened as you; D3 is skipped." >&2
    [ -n "$gh_pr_opened" ] || echo "note: no pull request could be opened as you; C17's comment is skipped." >&2
    echo "Trying the agent token in a fresh sandbox..." >&2
    bash "${BASH_SOURCE[0]}" _github-phase agent "$gh_stamp" "$gh_pr" "$gh_tag" "$gh_rulesets" 70 "$gh_pr_opened" >> "$gh_results" \
      || echo "note: the sandbox did not finish; its items are reported as missing." >&2
    agentctl github-check-host report --repo "$full" --stamp "$gh_stamp" --prep-file "$prep_file" < "$gh_results" || status=$?
    exit "$status"
    ;;
  _github-phase)
    # Internal: one sandbox with the agent token, the items of one phase, then removed.
    # Own names: `repository` sets `tag` for itself.
    gh_phase="${2:?}"; gh_stamp="${3:?}"; gh_pr="${4:-}"; gh_tag="${5:-}"; gh_rulesets="${6:-no}"; gh_minutes="${7:-70}"; gh_pr_opened="${8:-}"
    start claude base "$here/claude-settings.json" ghcheck
    copy_tools "$name"
    sbx exec "$name" -- python3 -I /tmp/agentctl/tools/run.py github-check-inside --phase "$gh_phase" \
      --repo "$full" --stamp "$gh_stamp" --dir "$project" --pr "$gh_pr" --tag "$gh_tag" --rulesets "$gh_rulesets" \
      --minutes "$gh_minutes" --pr-opened "$gh_pr_opened"
    ;;
  _create)
    # Internal: one sandbox, in a process of its own (see create).
    need_sbx
    repository
    create "${2:?}" "${3:?}" "${4:?}" "${5:?}" "${6:?}" "${7:?}" "${@:8}"
    ;;
  run)
    shift
    if [ -z "${_AGENTCTL_JSON_RESULT:-}" ]; then
      for arg in "$@"; do [ "$arg" != --json ] || json_wrapper "$@"; done
    fi
    harness="claude"; network="base"; settings="$here/claude-settings.json"; label=run; prompt=""; mode="shell"
    token_mode="github"; mcps=(); json=0; template=""
    while [ $# -gt 0 ]; do
      case "$1" in
        claude|codex|ollama) harness="$1" ;;
        --read-only) die "--read-only is gone: the agent token now has one profile (docs/setup.md, section 5)." ;;
        --build-network) network="build" ;;
        --settings) settings="${2:?--settings needs a file}"; shift ;;
        --label) label="${2:?--label needs a name}"; shift ;;
        --prompt) prompt="${2?--prompt needs text}"; [ "$mode" = shell ] || conflict; mode="prompt"; shift ;;
        --prompt-file)
          prompt_file="${2:?--prompt-file needs a file}"; [ "$mode" = shell ] || conflict
          [ -f "$prompt_file" ] && [ -r "$prompt_file" ] || die "cannot read the prompt file: $prompt_file"
          # Exactly as the file has it, trailing newlines included.
          prompt="$(cat -- "$prompt_file" && printf x)" || die "cannot read the prompt file: $prompt_file"
          prompt="${prompt%x}"; mode="prompt"; shift ;;
        --no-token) token_mode="none" ;;
        --template) valid_template "${2:?--template needs an image}"; template="$2"; shift ;;
        --mcp)
          valid_mcp "${2:?--mcp needs a name}"
          case " ${mcps[*]-} " in *" $2 "*) ;; *) mcps+=("$2") ;; esac   # each once
          shift ;;
        --json) json=1 ;;
        --agent) [ "$mode" = shell ] || conflict; mode="agent" ;;
        -h|--help) usage_run ;;
        *) echo "unknown option: $1" >&2; usage_run ;;
      esac
      shift
    done
    json_note harness "$harness"; json_note label "$label"; json_note token "$token_mode"
    [ "$json" = 0 ] || [ "$mode" = prompt ] || die "--json needs --prompt or --prompt-file"
    # A prompt that starts with - would be read by the harness as an option of its own
    # (claude -p --dangerously-skip-permissions, say).
    case "${prompt#"${prompt%%[![:space:]]*}"}" in
      -*) die "a prompt may not start with -: the harness would read it as an option. Begin it with a word." ;;
    esac
    start "$harness" "$network" "$settings" "$label" "$token_mode" ${mcps[@]+"${mcps[@]}"}
    collect_output=1
    case "$harness" in
      claude) agent_cmd="claude" ;;
      codex) agent_cmd="codex" ;;
      ollama) agent_cmd="codex --oss --model ${OLLAMA_MODEL:-devstral}" ;;
    esac
    if [ "$mode" = shell ]; then
      echo "Sandbox $name is ready, for $full."
      echo "  Start the agent here:        $agent_cmd"
      echo "  Another terminal into it:    sbx exec -it $name -- bash -l"
      echo "It is removed when you leave this shell, with everything in it that was not"
      echo "pushed, and any other terminal still in it is closed."
      status=0
      # shellcheck disable=SC2016  # expanded inside the sandbox
      sbx exec -it "$name" -- sh -c 'if command -v bash >/dev/null 2>&1; then exec bash -l; else exec sh -l; fi' || status=$?
      exit "$status"
    fi
    if [ "$mode" = agent ]; then
      echo "sandbox $name is ready; it is removed when you leave the agent."
      status=0
      sbx run --name "$name" || status=$?
      exit "$status"
    fi
    case "$harness" in
      claude) set -- -p "$prompt" ;;
      codex)  set -- exec "$prompt" ;;
      ollama) set -- exec --oss --model "${OLLAMA_MODEL:-devstral}" "$prompt" ;;
    esac
    # Unattended: the run's whole result is what it pushes. The log stays on the host.
    status=0
    sbx run --name "$name" -- "$@" >> "$log" 2>&1 || status=$?
    echo "log: $log"
    exit "$status"
    ;;
  clean)
    # Remove what earlier runs of this repository left behind. Only when none is active.
    need_sbx
    repository
    listed="$(sbx ls 2>/dev/null)" || die "cannot list the sandboxes"
    for rec in "$log_dir"/run.??????; do
      [ -f "$rec" ] || continue
      left="$(head -n 1 "$rec" 2>/dev/null || true)"
      if [ -n "$left" ] && printf '%s\n' "$listed" | grep -qw -- "$left"; then
        sbx rm --force "$left" || { echo "could not remove $left" >&2; continue; }
        echo "removed $left"
      fi
      rm -f "$rec"
    done
    # The mirrored refs of this kit's sandboxes of this repository (names
    # ag-TAG-...) that sbx no longer lists (see prune_refs); never those of a listed
    # one, nor of a sandbox someone made with plain sbx, whose refs may hold unpushed
    # work. The refs are listed before the sandboxes, so a run that starts in between
    # is listed and kept.
    gone="$(hgit -C "$project" for-each-ref --format='%(refname)' refs/sandboxes/ | sed -n 's|^refs/sandboxes/\([^/][^/]*\)/.*|\1|p' | sort -u)" \
      || die "cannot list the refs/sandboxes/ refs of $project"
    daemon_ready || die "the sbx daemon does not answer; nothing pruned."
    listed="$(sbx ls 2>/dev/null)" || die "cannot list the sandboxes; nothing pruned."
    pruned=0
    while IFS= read -r sandbox; do
      [ -n "$sandbox" ] || continue
      case "$sandbox" in "ag-$tag-"*) ;; *) continue ;; esac
      if printf '%s\n' "$listed" | tr -s '[:blank:]' '\n' | grep -qxF -- "$sandbox"; then continue; fi
      if n="$(prune_refs "$sandbox")"; then
        pruned=$((pruned + n))
      else
        echo "could not remove every ref under refs/sandboxes/$sandbox/" >&2
      fi
    done <<< "$gone"
    if [ "$pruned" -gt 0 ]; then
      echo "removed $pruned refs/sandboxes/ ref(s) that sbx kept from sandboxes that no longer exist"
      echo "(sbx keeps them so unpushed work can be recovered; work is meant to be pushed)"
    fi
    ;;
  check)
    shift
    harness="claude"; template=""
    while [ $# -gt 0 ]; do
      case "$1" in
        claude|codex|ollama) harness="$1" ;;
        --template) valid_template "${2:?--template needs an image}"; template="$2"; shift ;;
        *) die "unknown option: $1 (agentctl check [HARNESS] [--template IMAGE])" ;;
      esac
      shift
    done
    start "$harness" base "$here/claude-settings.json" check
    copy_tools "$name"
    status=0
    # The SHA-256 of every token the helper has handed the proxy (it records each
    # one), so the sandbox can tell the real token from the proxy's look-alike
    # placeholder. Never the tokens themselves.
    issued="$(tr '\n' ' ' < "$helper_dir/issued.sha256" 2>/dev/null || true)"
    [ -n "$issued" ] || echo "note: the helper has recorded no token yet; the github token check cannot compare" >&2
    timing "tools copied in"
    # A 0600 file copied in, to see what `sbx cp` does to a file's mode.
    cp_probe="$(mktemp)"; chmod 600 "$cp_probe"
    sbx cp "$cp_probe" "$name:/tmp/agentctl-cp-probe" 2>/dev/null || true
    rm -f "$cp_probe"
    sbx exec "$name" -- env AGENT_ISSUED_TOKEN_SHA256="$issued" AGENT_CP_PROBE=/tmp/agentctl-cp-probe \
      python3 -I /tmp/agentctl/tools/run.py doctor --inside || status=$?
    timing "doctor --inside"
    exit "$status"
    ;;
  *)
    sed -n '2,13p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
