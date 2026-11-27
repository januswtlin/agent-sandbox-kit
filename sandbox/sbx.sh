#!/usr/bin/env bash
# Agent sandboxes with Docker Sandboxes (sbx). Part of the installed kit; run it
# through `agentctl`, from inside the git repository the agent should work on.
#
#   agentctl setup     once per Mac: lock sbx down
#   agentctl run [HARNESS] [--read-only] [--build-network] [--settings FILE] [--label NAME] [--prompt TEXT]
#                      a fresh sandbox for the repository you are in; interactive
#                      without --prompt, unattended with it; removed when it ends
#   agentctl check [HARNESS]
#                      a fresh sandbox that runs the boundary checks from inside
#
# HARNESS is claude (default), codex or ollama.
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
#     the host mints on demand, for this repository only, with the permissions of
#     --read-only or the default (push branches, no pull requests). The App's
#     private key never leaves the host.
#   - SSH agent forwarding and the shared skills store are turned off.
#
# Nothing from the repository is executed on the host by this script: the code it
# runs is the installed kit, started with an isolated Python (-I).
#
# Before the first run, put your agent App's id and private key on the HOST:
#   ~/.config/agent-app/app-id      (one line: the App ID)
#   ~/.config/agent-app/key.pem     (chmod 600)
#
# NOT YET RUN on a real machine. The sbx commands follow the Docker Sandboxes
# documentation as read in November 2026; run docs/checklist.md after setup.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
kit="$(cd "$here/.." && pwd)"
conf="${AGENT_APP_DIR:-$HOME/.config/agent-app}"
state="${XDG_STATE_HOME:-$HOME/.local/state}/agent-sandbox-kit"

die() { echo "$*" >&2; exit 1; }
need_sbx() { command -v sbx >/dev/null || die "sbx not found. Install Docker Sandboxes first: https://docs.docker.com/ai/sandboxes/"; }

# The kit's own tooling, isolated from the current directory and from PYTHONPATH.
agentctl() { python3 -I "$kit/tools/run.py" "$@"; }

valid_harness() { case "$1" in claude|codex|ollama) ;; *) die "unknown harness: $1 (claude, codex or ollama)" ;; esac; }
valid_label() { [[ "$1" =~ ^[a-z0-9][a-z0-9-]{0,19}$ ]] || die "not a label (a-z, 0-9, -; at most 20): $1"; }
valid_name() { [ "${#1}" -le 63 ] || die "sandbox name too long (${#1} > 63 characters): $1"; }

# The repository the sandbox is for: AGENT_PROJECT_DIR, or the one the current
# directory is in.
repository() {
  local dir="${AGENT_PROJECT_DIR:-}"
  [ -n "$dir" ] || dir="$(git rev-parse --show-toplevel 2>/dev/null)" \
    || die "not inside a git repository. Run this from the repository the agent should work on."
  project="$(cd "$dir" && git rev-parse --show-toplevel 2>/dev/null)" || die "not a git repository: $dir"
  [ "$project" != "$kit" ] || die "This is the kit itself. Run it from the repository the agent should work on."
  case "$project" in
    "$HOME/Documents"*|"$HOME/Desktop"*|"$HOME/Library"*)
      die "Refusing: $project is inside a folder that may be synced or private. Move the repository to ~/dev." ;;
  esac
  # owner-name of the origin remote: two repositories never share a helper.
  origin="$(git -C "$project" config --get remote.origin.url)" || die "$project has no origin remote."
  full="$(agentctl repo-name "$origin")" || die "origin is not a GitHub repository: $origin"
  slug="$(printf '%s' "$full" | tr '/' '-' | tr -c 'A-Za-z0-9._-' '-' | sed 's/-*$//')"
  # Sandbox names are limited to 63 characters, so they carry a short tag instead of
  # the full owner-name: its first 8 characters and 6 of a hash of owner/name.
  tag="$(printf '%s' "$slug" | tr '[:upper:]' '[:lower:]' | cut -c1-8 | sed 's/[^a-z0-9]*$//')-$(printf '%s' "$full" | tr '[:upper:]' '[:lower:]' | git hash-object --stdin | cut -c1-6)"
  helper="$state/helpers/$slug/github-token"   # followed by -write or -read
  log_dir="$state/logs/$slug"
}

# One helper per repository and permission set; the sbx proxy runs it on the host
# when the sandbox needs a GitHub token. Rewritten on every run, so it always points
# at the kit that is running.
install_helper() {
  if [ ! -s "$conf/app-id" ] || [ ! -s "$conf/key.pem" ]; then
    die "Put your agent App's id in $conf/app-id and its private key in $conf/key.pem first (docs/setup.md)."
  fi
  chmod 600 "$conf/key.pem"
  mkdir -p "$(dirname "$helper")"
  for scope in write read; do
    cat > "$helper-$scope.new" <<EOF
#!/usr/bin/env bash
# Prints a one-hour "$scope" token of the agent GitHub App for $full. Run by the sbx proxy on the host.
set -euo pipefail
cd /
export AGENT_APP_ID="\$(cat "$conf/app-id")" AGENT_APP_KEY="$conf/key.pem"
exec python3 -I "$kit/tools/run.py" app-token --repo "$full" --profile $scope
EOF
    chmod 700 "$helper-$scope.new"
    mv -f "$helper-$scope.new" "$helper-$scope"
  done
}

no_secrets_in_tree() {
  # Clone mode mounts the whole directory: every file that is not tracked is listed
  # here, whether git ignores it or not.
  local found
  # -z: names arrive as they are. Otherwise git quotes a path with unusual
  # characters, and the closing quote would hide the file's ending from the pattern.
  found="$(git -C "$project" ls-files --others -z 2>/dev/null | tr '\n\0' '?\n' \
    | grep -iE '(^|/)(\.env[^/]*|[^/]*\.pem|[^/]*\.key|[^/]*\.p12|[^/]*\.pfx|id_rsa[^/]*|id_ed25519[^/]*|id_ecdsa[^/]*|credentials[^/]*|[^/]*secret[^/]*|\.netrc|\.npmrc|\.pypirc)$' || true)"
  if [ -n "$found" ] && [ "${AGENT_ALLOW_FILES_IN_TREE:-0}" != "1" ]; then
    echo "These untracked files in $project would be readable from inside every sandbox:" >&2
    printf '%s\n' "$found" | sed 's/^/  /' >&2
    die "Move them out of the repository (credentials belong outside the repository, for example in ~/.config/). To proceed anyway: AGENT_ALLOW_FILES_IN_TREE=1"
  fi
}
probe() {  # probe NAME URL -> prints "HTTP <code>", NONE or NOCURL; nothing if sbx exec failed
  # shellcheck disable=SC2016  # expanded by the shell inside the sandbox
  sbx exec "$1" -- sh -c 'command -v curl >/dev/null 2>&1 || { echo NOCURL; exit 0; }
    code="$(curl -sS -o /dev/null -m 10 -w "%{http_code}" "$1" 2>/dev/null)" || code=000
    if [ "$code" = "000" ]; then echo NONE; else echo "HTTP $code"; fi' sh "$2" 2>/dev/null | tail -n 1 || true
}
verify_network() {  # verify_network NAME NETWORK
  local result url
  cannot_check() {
    [ "${AGENT_SKIP_NETWORK_PROBE:-0}" = "1" ] && return 0
    die "cannot check what sandbox $1 can reach: $2.
To proceed without the check: AGENT_SKIP_NETWORK_PROBE=1"
  }
  result="$(probe "$1" https://github.com/)"
  case "$result" in
    "HTTP 2"??|"HTTP 3"??) ;;
    *) cannot_check "$1" "github.com, which is on the allowlist, did not answer from inside it (${result:-sbx exec failed})" ;;
  esac
  for url in https://example.com/ $([ "$2" = "build" ] || echo https://registry.npmjs.org/); do
    result="$(probe "$1" "$url")"
    case "$result" in
      NONE|"HTTP 4"??|"HTTP 5"??) ;;
      "HTTP 2"??|"HTTP 3"??) die "sandbox $1 can reach $url, which no rule of this project allows for it.
The sbx network preset is not deny-all, or a machine-wide rule allows it. See docs/setup.md in the kit." ;;
      *) cannot_check "$1" "${result:-sbx exec failed}" ;;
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

create() {  # create NAME HARNESS SCOPE NETWORK SETTINGS_FILE RECORD
  # Run as a process of its own (`sbx.sh _create`), never as `( create ... ) || ...`:
  # bash ignores errexit inside a command whose status is tested, so a failed
  # `sbx create` or `sbx secret set` would not stop it. RECORD is written the moment
  # `sbx create` has succeeded: only a sandbox this invocation created is removed.
  valid_name "$1"
  no_secrets_in_tree
  # Never reuse a sandbox: whatever an earlier run left in it would carry over.
  if sbx ls 2>/dev/null | grep -qw -- "$1"; then
    echo "sandbox $1 already exists. Remove it first: sbx rm --force $1" >&2; exit 3
  fi
  (cd "$project" && sbx create --clone --name "$1" "$2" .)
  : > "$6"
  # The real token never enters the VM: the proxy asks the helper when it needs one.
  sbx secret set github --sandbox "$1" --command "$helper-$3" --refresh 50m
  if [ "$4" = "build" ]; then allow_hosts "$here/allowlist-build.txt" --sandbox "$1"; fi
  # Deny rules for the harness: a second, soft layer under the token and the network.
  if [ "$2" = "claude" ]; then
    sbx exec "$1" -- mkdir -p /home/agent/.claude
    sbx cp "$5" "$1:/home/agent/.claude/settings.json"
  fi
  verify_network "$1" "$4"
  echo "sandbox $1: token=$3 network=$4"
}

usage_run() {
  sed -n '6,10p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' >&2
  exit 1
}

# start HARNESS SCOPE NETWORK SETTINGS LABEL: create a sandbox for this run and
# arrange its removal however the run ends. Sets $name and $log.
start() {
  need_sbx
  repository
  install_helper
  valid_harness "$1"; valid_label "$5"
  [ -f "$4" ] || die "no such settings file: $4"
  # Unique per invocation: the second in hex, plus a random byte.
  stamp="$(printf '%x%02x' "$(date +%s)" "$((RANDOM % 256))")"
  name="ag-$tag-$5-$1-$stamp"
  valid_name "$name"
  mkdir -p "$log_dir"
  log="$log_dir/$5-$1-$stamp.log"
  record="$log_dir/$5-$1-$stamp.created"
  # shellcheck disable=SC2329  # run by the EXIT trap
  cleanup() {
    if [ -e "$record" ]; then
      sbx rm --force "$name" >> "$log" 2>&1 || echo "WARNING: could not remove sandbox $name" >&2
      rm -f "$record"
    fi
  }
  trap cleanup EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  rc=0
  AGENT_PROJECT_DIR="$project" bash "${BASH_SOURCE[0]}" _create "$name" "$1" "$2" "$3" "$4" "$record" > "$log" 2>&1 || rc=$?
  if [ "$rc" -ne 0 ]; then
    cat "$log" >&2
    exit 1
  fi
}

case "${1:-}" in
  setup)
    need_sbx
    sbx settings set ssh.agentForwardingEnabled false
    sbx settings set skills.defaultMode off
    # The allowlist only means something on top of a deny-all preset. sbx cannot change
    # a preset in place, and resetting removes every custom rule on this machine, so
    # that step needs your explicit say-so. Once set, a marker saves re-running it;
    # the marker is a convenience only: every sandbox start checks the real thing.
    preset_marker="$state/sbx-deny-all"
    if [ "${AGENT_RESET_POLICY:-0}" = "1" ]; then sbx policy reset --force; rm -f "$preset_marker"; fi
    if [ ! -e "$preset_marker" ]; then
      sbx policy init deny-all || die "sbx already has a network preset. Re-run as: AGENT_RESET_POLICY=1 agentctl setup
That removes ALL your existing sbx network rules and starts from deny-all."
      mkdir -p "$(dirname "$preset_marker")" && : > "$preset_marker"
    fi
    sbx daemon restart
    # Every sandbox: source control and model providers. Registries are added per run.
    allow_hosts "$here/allowlist.txt"
    if [ "${AGENT_OLLAMA:-0}" = "1" ]; then sbx policy allow network localhost:11434; fi
    if [ ! -s "$conf/app-id" ] || [ ! -s "$conf/key.pem" ]; then
      echo "Next: create your agent GitHub App and put its id and key in $conf (docs/setup.md)."
    fi
    echo "Done. Log in to your harnesses as the sbx documentation describes."
    ;;
  _create)
    # Internal: one sandbox, in a process of its own (see create).
    need_sbx
    repository
    create "${2:?}" "${3:?}" "${4:?}" "${5:?}" "${6:?}" "${7:?}"
    ;;
  run)
    shift
    harness="claude"; scope="write"; network="base"; settings="$here/claude-settings.json"; label=run; prompt=""; has_prompt=0
    while [ $# -gt 0 ]; do
      case "$1" in
        claude|codex|ollama) harness="$1" ;;
        --read-only) scope="read" ;;
        --build-network) network="build" ;;
        --settings) settings="${2:?--settings needs a file}"; shift ;;
        --label) label="${2:?--label needs a name}"; shift ;;
        --prompt) prompt="${2?--prompt needs text}"; has_prompt=1; shift ;;
        -h|--help) usage_run ;;
        *) echo "unknown option: $1" >&2; usage_run ;;
      esac
      shift
    done
    start "$harness" "$scope" "$network" "$settings" "$label"
    if [ "$has_prompt" = 0 ]; then
      echo "sandbox $name is ready; it is removed when you leave it."
      sbx run --name "$name"
      exit $?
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
  check)
    shift
    harness="${1:-claude}"
    start "$harness" read base "$here/claude-settings.json" check
    # The checks run from a copy of the kit's tools put into the sandbox, so they
    # look at the boundary as the agent sees it.
    bundle="$(mktemp)"
    tar -C "$kit" -cf "$bundle" tools
    sbx cp "$bundle" "$name:/tmp/agentctl-tools.tar"
    rm -f "$bundle"
    status=0
    sbx exec "$name" -- sh -c 'mkdir -p /tmp/agentctl && tar -xf /tmp/agentctl-tools.tar -C /tmp/agentctl && python3 -I /tmp/agentctl/tools/run.py doctor --inside' || status=$?
    exit "$status"
    ;;
  *)
    sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
    exit 1
    ;;
esac
