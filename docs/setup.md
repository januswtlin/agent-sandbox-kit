# Setup

*繁體中文：[setup-zh-TW.md](setup-zh-TW.md). The English version governs if the two differ.*

This page sets up one Mac, step by step, in order. Do the steps in order: some fail if an earlier one is missing (`agentctl doctor` fails without `sbx`). For what the kit is and why, read the [README](../README.md) and the [guideline](guideline.md). When you are done, run the [checklist](checklist.md).

Steps 3 to 6, and the first `agentctl run` and `agentctl check` of step 9, have been run on one Mac with Docker Sandboxes v0.54.1 (November 2026), and what they say to expect is what was seen there. Logging in (step 7) and `agentctl doctor` (step 8) have not been recorded yet. A note marked "Not verified" is a part nobody has tried yet; [status.md](status.md) lists them all. If your Mac behaves differently, believe your Mac, and write down the difference.

## 1. Requirements

- A Mac. `agentctl doctor` is written for macOS; elsewhere it only warns.
- Python 3.11 or newer, `git`, `openssl` and `gh` (the GitHub CLI, needed only for `agentctl rulesets`).
- A GitHub account that can create a GitHub App and install it on your repositories.
- At least one AI coding subscription, for example Claude or ChatGPT (Codex). You need no API key, and you do not need both.
- Each repository you want agents to work on is cloned on this Mac, with an `origin` remote on GitHub.

Check the Python version:

```bash
python3 --version
```

Expect `Python 3.11` or higher.

## 2. The macOS account and hygiene

Do this by hand. `agentctl doctor` (step 7) checks some of it, not all.

- Use a macOS account that holds only what you are willing to have agents near, or keep private material out of reach as the [guideline](guideline.md) describes.
- Turn on Time Machine or another backup. A backup is what makes a deleted or overwritten file recoverable.
- Do not give your terminal Full Disk Access. Every agent started from it would inherit that. In System Settings, Privacy & Security, Full Disk Access, remove the terminal.
- In System Settings, Privacy & Security, Accessibility and Screen Recording, remove agent-type apps.
- Keep agent extensions out of your everyday browser profile.
- Do not install `claude` or `codex` on the host to run agents there. Agents run in sandboxes. `agentctl doctor` warns when it finds them on the host.
- Keep repositories where iCloud does not sync them, for example `~/dev`, not `~/Documents`, `~/Desktop` or `~/Library`. `agentctl run` refuses to start in those.

Put a repository in a safe place like this:

```bash
mkdir -p ~/dev && cd ~/dev && gh repo clone OWNER/REPO && cd REPO
```

Expect a clone at `~/dev/REPO`.

## 3. Install Docker Sandboxes

Do this before any `agentctl doctor` step. `agentctl doctor` and `agentctl setup` both fail without `sbx`.

Install `sbx` as its documentation describes (https://docs.docker.com/ai/sandboxes/). Then sign in:

```bash
sbx login
```

Check that it is on your `PATH`:

```bash
command -v sbx
```

Expect a path. If nothing prints, `sbx` is not installed or not on `PATH`.

## 4. Install the kit

Clone the kit somewhere outside the repositories you give agents, for example:

```bash
git clone https://github.com/OWNER/agent-sandbox-kit ~/dev/agent-sandbox-kit
```

Install from a reviewed tag or from `main`, not from whatever branch the clone happens to have checked out: what you install runs on your Mac with your permissions. Check out what you reviewed, or pass its tag:

```bash
cd ~/dev/agent-sandbox-kit && ./install.sh TAG_OR_main
```

With no argument it installs `HEAD`. The installer prints the version, its tag and the branches that contain it, and, when run in a terminal, asks `Install it? [y/N]`. Read the line and answer `y` only if it is what you reviewed. `AGENT_SANDBOX_YES=1` skips the question (for scripts).

After you answer, expect lines like these:

```text
installed kit <sha> in ~/.local/share/agent-sandbox-kit/versions/<sha>
current: <sha>
launcher: ~/.local/bin/agentctl
```

If the installer prints "add ~/.local/bin to your PATH", add it to your shell profile and open a new terminal.

What this did:

- Unpacked the kit by its full commit SHA into `~/.local/share/agent-sandbox-kit/versions/<sha>/` and made it read-only. Nothing an agent does in a repository can change the code that runs on your Mac.
- Pointed `~/.local/share/agent-sandbox-kit/current` at it.
- Put the `agentctl` launcher in `~/.local/bin`.

Check it:

```bash
agentctl version
```

Expect the full commit SHA.

To run another installed version for one command, give its full 40-character SHA:

```bash
AGENT_SANDBOX_KIT_VERSION=<sha> agentctl version
```

A short or malformed value is refused.

## 5. Create your agent GitHub App

Each developer creates a GitHub App for their own agents, for example `alice-agent`. Agents then act as that App, not as you. The App's permissions are exactly what you grant, whatever your own role is. Its tokens last one hour. Commits and comments show which developer's agent made them. It takes no paid seat. The [GitHub suggestions](suggestions/github.md) explain the permissions in more detail.

First choose who owns the App:

- If the repositories your agents work on all belong to one organization, create it under the organization (the organization's Settings, Developer settings, GitHub Apps; needs an organization owner or App manager) and choose "Only on this account" below. It can then be installed nowhere else.
- If they belong to your personal account, or to more than one account, create it under your personal account (your Settings, Developer settings, GitHub Apps) and choose "Any account" below. "Any account" only means it may be installed elsewhere; it is installed nowhere until someone installs it (step 5.2).

Then New GitHub App, and:

- Name it after yourself, for example `alice-agent`. App names are unique across GitHub and share one namespace with user and organization accounts: "Name is reserved for the account @alice-agent" means an account of that name exists, and you need another name, such as `alice-gh-agent`.
- Homepage URL: any page you own, for example the App's own page.
- Identifying and authorizing users: leave Callback URL empty, keep "Expire user authorization tokens" ticked, and leave "Request user authorization (OAuth) during installation" and "Enable Device Flow" unticked. The kit never acts as a user through the App; these only matter if something asks users to sign in through it.
- Untick Webhook, Active. Subscribe to no events.
- Repository permissions: Contents: Read and write; Pull requests: Read and write; Issues: Read and write; Metadata: Read. Nothing else. In particular not Workflows, Administration, Commit statuses, Secrets or Variables.
- Where can this GitHub App be installed: as chosen above. An App limited to "Only on this account" can be installed only on the account that owns it.
- Create it, then note the App ID.
- Under "Private keys", generate a private key. A `.pem` file downloads.

This list is the most the App can do. For each run, the proxy asks a helper on your Mac for a one-hour token for that one repository, with one set of permissions fixed in the kit:

| Used by | Contents | Pull requests | Issues |
|---|---|---|---|
| `agentctl run`, `agentctl check`, `agentctl github-check` | write | write | write |

The token can push branches, open pull requests and comment on them, and comment on and label issues. Metadata: read comes with every token.

There used to be a second, `read` token that could not push, and the default token could not open pull requests. Runs on GitHub showed the split protected little: the `read` token could open pull requests anyway, and what stops a merge to the default branch or a change to a tag is the rulesets (a merge through the API was refused by `main-merge`), not the token. An agent that opens pull requests needs pull requests write. So there is one token, and the rulesets of step 5.2 are what keep the default branch and the tags safe. This token can merge a pull request through the API unless `main-merge` is applied. It can also approve one, and its approval may count toward required approvals; see the [GitHub suggestions](suggestions/github.md).

### 5.1 Put the App's id and key on the Mac

They stay on the host, outside every repository, where nothing in a sandbox can read them. With your App ID in place of `APP_ID`:

```bash
mkdir -p ~/.config/agent-app && echo APP_ID > ~/.config/agent-app/app-id
```

Move the key you downloaded into place and restrict it:

```bash
mv ~/Downloads/YOUR_APP.private-key.pem ~/.config/agent-app/key.pem && chmod 600 ~/.config/agent-app/key.pem
```

Expect two files in `~/.config/agent-app/`: `app-id` (one line) and `key.pem` (mode 600). `agentctl run` stops with a message naming these paths if either is missing or empty. To use another directory, set `AGENT_APP_DIR`.

### 5.2 Install the App on your repositories

On the App's page, Install App, choose your account or organization, then "Only select repositories", and pick the repositories you want agents to work on. Install it on single repositories, not on all of them. An organization's repository needs an organization owner to approve; GitHub sends them a request if you are not one.

Each run mints a token for the one repository you run in. A repository without the App installed fails at the first token request, not at the start.

Then ask a repository admin to apply the suggested rulesets (see [GitHub suggestions](suggestions/github.md)). An admin runs:

```bash
agentctl rulesets OWNER/REPO
```

Expect `created ruleset 'main'` and `created ruleset 'tags'` (or `updated` on a second run). Add `--main-merge` to apply `main-merge` as well, so that the agent token cannot merge; the [GitHub suggestions](suggestions/github.md) say when you want it. It needs `gh` signed in as an admin of that repository. Private repositories need a paid GitHub plan for rulesets. This step is optional for setup but the checklist section D tests it.

## 6. Run `agentctl setup`

Once per Mac:

```bash
agentctl setup
```

In order, it:

1. Turns off SSH agent forwarding (`sbx settings set ssh.agentForwardingEnabled false`) and the shared skills store (`sbx settings set skills.defaultMode off`). Both are machine-wide. With `AGENT_REMOTE_CONTROL=1` it also turns on `claude.remoteControl` (see step 7), and with `AGENT_REMOTE_CONTROL=0` it turns it off; without the variable it leaves it as it is.
2. Restarts the sbx daemon (`sbx daemon restart`), which those settings need before they take effect.
3. Applies the `deny-all` network preset (`sbx --no-input policy init deny-all`): everything blocked, then only the hosts the kit allows. If a preset is already set, sbx cannot say which, so setup counts the global allow rules in `sbx policy ls` and goes on only if there are no more than the kit's allowlist has hosts.
4. Allows the hosts in `sandbox/allowlist.txt` for every sandbox on this Mac: source control (GitHub) and the model providers. Package registries are not in that list. A re-run adds them only if fewer are there.

Expect the line `Done. Log in to your harnesses as the sbx documentation describes.` If the App id or key is not in place yet, it also prints a "Next:" line pointing at step 5.1.

sbx asks for a preset the first time it runs. If "balanced" or "allow-all" was chosen, or rules were added by hand, step 3 stops with "sbx already has a network preset with N global allow rules" and adds no rule. After "balanced", `sbx policy ls` shows `local-policy` with about 200 network allow rules (195 with sbx v0.54.1). If "Locked Down" was chosen, setup goes on. sbx sets a preset once and cannot change it in place. Resetting **removes every sbx network rule on this Mac**, including rules for sandboxes unrelated to this kit, and by sbx's documentation stops running sandboxes. Write down any rules you still need, then:

```bash
AGENT_RESET_POLICY=1 agentctl setup
```

The reset runs as `sbx --no-input policy reset --force`, so sbx does not ask which preset to use. If you reset by hand with `sbx policy reset`, sbx asks, and the choice initialises the policy; choose Locked Down, or reset through the kit instead.

Afterwards `sbx policy ls` should show `local-policy` with as many network allow rules as `sandbox/allowlist.txt` has hosts. Seen with sbx v0.54.1: `network: 10 allow` after a reset and after a plain re-run, so a deny-all preset starts with no global allow rule and a re-run adds no duplicates. A host given without a port is accepted and shown as `github.com [tcp]`, which likely allows every TCP port on it. Checklist A30 repeats this on your Mac.

There is no marker or saved state: every run checks what sbx reports, and every sandbox start probes the real network (see below).

The allowlist is machine-wide. Every sandbox on this Mac, including ones you make by hand with `sbx`, gets the hosts in it.

## 7. Log in to your harnesses

Log in as the sbx documentation describes for each harness. At the time of writing:

- Codex: `sbx secret set openai --oauth`, run on the host. It is stored for every sandbox.
- Claude Code: `/login`, run inside a sandbox once. sbx opens the browser on the Mac and keeps the credential on the host.

Either login carries over to every sandbox created later (seen with sbx v0.54.1), so unattended runs need no login. Inside the sandbox the credential is a placeholder that the proxy replaces on the way out: Claude Code's `~/.claude/.credentials.json` holds a 26-character stand-in, not your token, and logging in again inside the sandbox does not change that.

To use Claude Code's Remote Control (`/remote-control`) from inside a sandbox, turn on sbx's `claude.remoteControl`, which is off by default. The proxy then supplies the Remote Control credentials, which also stay on the host. The setting is machine-wide: every sandbox can then open a Remote Control session to your account.

```bash
AGENT_REMOTE_CONTROL=1 agentctl setup
```

Only `/remote-control` inside a running session was seen working. Starting Claude Code in server mode (`claude remote-control`) inside a sandbox fails, according to reports on Docker's issue tracker.

## 8. Check the Mac

```bash
agentctl doctor
```

Run it from inside a repository you intend to use. Expect one line per check, `[  ok]`, `[warn]` or `[FAIL]`. It checks:

- the repository is not under Documents, Desktop, iCloud Drive or CloudStorage
- the terminal has no Full Disk Access (it tries to list `~/Library/Mail`, `Safari` and `Messages`)
- a Time Machine destination exists (a warning if not; another backup may exist)
- `sbx` is installed
- `claude` and `codex` are not installed on the host (a warning if they are)

Fix every FAIL. A warning about `claude` or `codex` on the host is acceptable only if you never run them there. The exit status is 1 if any check says FAIL.

## 9. First run and first check

From inside a repository that has the App installed:

```bash
cd ~/dev/REPO && agentctl check
```

It creates a fresh sandbox, copies the kit's tools in, runs `agentctl doctor --inside` there, and removes the sandbox. Expect one line per check: no private host folder visible, the host repository mounted read-only, no SSH or cloud credential folders, no usable SSH agent, no real GitHub token in the environment, and `https://example.com` blocked. All should say `ok`. Before that, the script probes the network from inside the new sandbox. Through the proxy, `https://github.com/` must answer, and `https://example.com/` and `https://registry.npmjs.org/` must not. Around the proxy (`curl --noproxy '*'`), `https://example.com/` and `https://1.1.1.1/` (by name and by address) must not answer at all. If one that should be blocked answers, the run stops and names the URL.

`agentctl check codex` does the same for Codex, and `agentctl check ollama` for Ollama. The check uses the same token as a run.

Then an interactive run. It opens a shell in a new sandbox made for Claude Code (the default harness):

```bash
agentctl run
```

Expect a few lines that name the sandbox, the command that starts the agent (`claude`), and the command that opens another terminal into the same sandbox (`sbx exec -it ag-... -- bash -l`), and then a shell prompt inside it. Look around, run the project's tests, start the agent when you are ready. The agent can still ask you questions in its own session as it always does. When you leave the shell, the sandbox is removed, with everything in it that was not pushed, and any other terminal still in it is closed. Every run is a new sandbox from a fresh clone of the repository; nothing carries over.

To go straight into the agent instead of a shell, add `--agent`.

In the shell, what the repository's files and tests print goes straight to your Mac's terminal, escape sequences included. A terminal that lets programs write to the clipboard (OSC 52) or change its title lets the repository do that too: turn clipboard writing off in the terminal's settings.

Options, all optional and in any order after the harness:

| Option | Effect |
|---|---|
| `claude`, `codex`, `ollama` | The agent the sandbox is made for (its login and, for Claude Code, its deny rules). Default `claude` |
| `--agent` | Start the agent interactively instead of a shell |
| `--build-network` | Also allow the package registries in `sandbox/allowlist-build.txt` |
| `--settings FILE` | Use this Claude Code settings file instead of `sandbox/claude-settings.json` |
| `--label NAME` | A name for the run (a-z, 0-9, `-`; at most 20 characters), part of the sandbox's name |
| `--prompt TEXT` | Run unattended: the agent gets the prompt and the sandbox is removed when it ends. Not with `--agent` |
| `--prompt-file FILE` | As `--prompt`, with the prompt read from FILE on the Mac. Not with `--prompt` or `--agent` |
| `--no-token` | No GitHub credential in the sandbox at all; the kit checks that GitHub refuses whatever token the sandbox holds |
| `--mcp NAME` | Attach the host MCP server NAME, registered with `sbx mcp add`. May be given more than once |
| `--json` | Only with `--prompt` or `--prompt-file`: one JSON line on stdout at the end, everything else on stderr |
| `--template IMAGE` | Start the sandbox from IMAGE instead of the harness's default image (`sbx create --template`); see **Templates** below. Pinned by digest, or a local template named without a `/` |

An unattended run:

```bash
agentctl run --prompt "Reply with the single word ok and stop."
```

Expect `log: <path>` at the end. The log stays on the host under `~/.local/state/agent-sandbox-kit/logs/`. Unattended Claude Code runs `claude -p`, Codex runs `codex exec`, Ollama runs `codex exec --oss`. For Ollama the model is `devstral` unless you set `OLLAMA_MODEL`.

For a long prompt, put it in a file on the Mac and use `--prompt-file FILE`. The agent gets the file's text exactly as it would get the same text from `--prompt`, as one argument. A missing or unreadable file is refused before anything is created. A prompt, from either option, whose first character other than a space is `-` is refused: the harness would read it as an option of its own.

**Without a token.** A run that needs nothing from GitHub can go without one: `--no-token`. It means no GitHub secret from the kit: the kit does not set its `github` secret for the sandbox and writes no token helper, so the sbx proxy has nothing of the kit's to swap in. The App's id and key are not needed for it. sbx adds secrets at its proxy, outside the sandbox, so a `github` secret set in sbx for every sandbox would still reach it. Before it creates the sandbox, the kit therefore reads `sbx secret ls` and refuses `--no-token` while it lists a `github` secret that names none of the kit's sandboxes (`ag-...`), or when it cannot list the secrets at all. The format of that listing is not verified yet, so the check fails closed. The line that names the sandbox, on the terminal and in the log, says `token=none` (`token=app` with the token). As a second layer, after the network probes the kit asks GitHub from a login shell in the sandbox (`sandbox/github-probe.sh`, through `sbx exec`): `https://api.github.com/user`, and `git-receive-pack` of the run's repository as git over https asks for it, each once with no Authorization header and once with each of `GH_TOKEN` and `GITHUB_TOKEN` that is set (sbx sets a `GH_TOKEN` placeholder with nothing behind it in every sandbox). It starts only if every answer is HTTP 401: a 2xx means a credential is behind the request, and any other answer confirms nothing, so both stop the run. The probe sees the environment of `sbx exec`; that the agent's own process (`sbx run`) gets the same is not verified yet (checklist A32). The agent can still read a public repository; it cannot push. `agentctl check` and `agentctl github-check` always use the token.

**MCP servers.** `--mcp NAME`, given once per server, attaches an MCP server you registered on the Mac with `sbx mcp add`: the kit passes `--static-mcp NAME` to `sbx create`, which takes it (seen with sbx v0.54.1). A name is a-z, 0-9 and `-`, at most 40 characters. An MCP server given with `--mcp` runs on the Mac, outside the sandbox, with your rights and with whatever credentials it holds itself, which `--no-token` does not touch: whatever its tools can do, the agent can do through them. Attach only a server whose every tool you would let the agent use.

**Templates.** By default a sandbox starts from the image sbx has for the harness (on the Mac it was seen assembled by sbx itself, listed as `sandbox-kit-assembled`), and a project's tools (Node and npm, for example) are installed again in every run. `--template IMAGE` starts it from an image of your own, with them already in it. The kit passes `--template IMAGE` to `sbx create`; everything else stays as it is: clone mode, the network rules and their probe, the token or `--no-token`, the deny rules. The start line names it (`template=IMAGE`).

What an image holds runs in every sandbox made from it, next to the agent token, so treat it as code you install:

- Build it from a Dockerfile you have read, on top of the image sbx itself uses for the harness (the recipe below), so that it is reproducible and its content can be reviewed. Never save a sandbox an agent has worked in (`sbx template save`): whatever the run left behind would carry over into every later run, which a fresh sandbox per run exists to prevent.
- Put no credential in it: whatever it holds, every sandbox has.
- A template from a registry is given by digest, `IMAGE@sha256:...`: whoever can push to an image's repository can move a tag to other content. The kit refuses a tag on any reference with a `/`.
- A template of your own on this Mac (`sbx template save` or `sbx template load`) is named without a `/`, and may be given by tag (`agent-node:v1`). The kit then passes `--pull never` to `sbx create`, so sbx takes it from its own store, which only you can put things in, and never pulls an image of that name. That matters: sbx lists local templates as `docker.io/library/NAME`, the namespace of Docker Hub's official images, and its default pull policy for a template is `always`.
- Choose the template on the Mac, in the command or the tool that runs `agentctl run`, never from a file in the repository: nothing in the repository may widen what a sandbox has.
- Before you use a new template for agents, run `agentctl check HARNESS --template IMAGE` (checklist A35): the boundary checks, from inside a sandbox made from it.

A template with Node, built with Docker Desktop. sbx assembles the harness's default image itself, so the base is taken from a sandbox it has just created and nobody has used: it has no workspace (`sbx create` with no path mounts none), is not started through the kit, and the agent is never started in it. Run these from an empty folder of their own:

```bash
mkdir -p ~/agent-templates && cd ~/agent-templates && sbx create --name agent-base claude
```

The user the sandbox runs as, which the Dockerfile must switch back to:

```bash
sbx exec agent-base -- whoami
```

```bash
sbx template save agent-base agent-base:v1 --output agent-base-v1.tar
```

```bash
sbx rm --force agent-base
```

```bash
docker load -i agent-base-v1.tar
```

Look at what sbx left in the base before building on it: every template made from it carries the same. Expect placeholders (sbx's `GH_TOKEN` and the harness's login are placeholders in every sandbox) and no real token, key or password, for example in `~/.claude` (its `.credentials.json`), `~/.claude.json`, `~/.docker/config.json`, `~/.gitconfig`, `~/.git-credentials`, `~/.npmrc` or `~/.netrc`. `~/.claude.json` may name the Claude account the sandbox was logged in with; that is not a credential, but it is in every template. If you find one, stop and do not use the base.

```bash
docker run --rm --entrypoint sh agent-base:v1 -c 'id; env | sed "s/=.*//" | sort; ls -laR ~/.claude ~/.docker ~/.config 2>/dev/null; ls -la ~; cat ~/.gitconfig ~/.docker/config.json 2>/dev/null; true'
```

A `Dockerfile` in that folder, outside any repository an agent works in, with `USER_FROM_ABOVE` replaced by the user `whoami` printed (if it printed `root`, stop: sbx's images were not seen to run the agent as root) (`nodejs-24` is the package seen in the Docker Hardened Images apt repository the sandbox reaches):

```dockerfile
FROM agent-base:v1
USER root
RUN apt-get update && apt-get install -y nodejs-24 && rm -rf /var/lib/apt/lists/* && node --version
USER USER_FROM_ABOVE
```

```bash
docker build -t agent-node:v1 .
```

```bash
docker save agent-node:v1 -o agent-node-v1.tar
```

```bash
sbx template load agent-node-v1.tar
```

Then check it (checklist A35) and use it as `--template agent-node:v1`. Use a new tag for each version (`agent-node:v2`), so a run names exactly the one it means, and keep the Dockerfile where it can be reviewed. To keep npm's cache in the image, so that `npm ci --offline` needs no registry while the lockfile has not changed, copy the project's `package.json` and `package-lock.json` in and run `npm ci --ignore-scripts` as that user in a temporary folder; rebuild when the lockfile changes. Not verified (status.md): that `sbx template load` takes an image saved by `docker save`.

`nodejs-24` takes the newest Node 24 the repository has when you build; pin an exact version (`nodejs-24=VERSION`) if you need the same build twice.

Without a Docker daemon, the same can be done in the sandbox itself, before `sbx rm`: `sbx exec -it agent-base -- bash -l`, install as above, leave, then `sbx template save agent-base agent-node:v1`. Nothing then records what the image holds, so prefer the Dockerfile.

**Files handed back.** Whatever a run leaves in `/tmp/agentctl-output/` in the sandbox is copied to the Mac when the run ends, in any mode, before the sandbox is removed. It goes to `~/.local/state/agent-sandbox-kit/logs/OWNER/NAME/LABEL-HARNESS-STAMP.out/`, next to the run's log, and the run prints `output: <path>`. The copy is data, and nothing runs it. The sandbox sends the folder as a tar archive on the output of `sbx exec NAME -- tar -C /tmp/agentctl-output -cf - .`, and the kit unpacks it on the Mac itself, so `sbx` writes nothing on the Mac: only regular files and folders, never a path that is absolute or contains `..`, into a new folder only you can read (mode 700), every file mode 600. Anything else in the archive, a symbolic or hard link or a device for example, is skipped with a warning. The output may be at most 50 MB: the kit asks the sandbox's `du` first, and counts the bytes as they arrive, which is what holds; over the cap, nothing is kept. The copy may take at most 120 seconds (`AGENT_OUTPUT_TIMEOUT`), and a signal during it, or during the removal that follows, does not stop the removal. The removal itself may take at most 120 seconds (`AGENT_RM_TIMEOUT`); if it takes longer it is stopped, with a warning to run `agentctl clean`. A failed copy is a warning and does not change the run's exit status. When the folder does not exist in the sandbox, nothing is copied. The sandbox still holds its token while the copy runs: the kit knows no sbx command that takes a secret away from a running sandbox.

**JSON.** With `--prompt` or `--prompt-file`, `--json` prints exactly one line of JSON on stdout once the sandbox is removed. Everything else the command prints goes to stderr:

```json
{"sandbox": "ag-...", "harness": "claude", "label": "run", "token": true, "log": "/Users/.../run-claude-....log", "output": null, "status": 0}
```

`token` is `false` with `--no-token`. `output` is the folder of the files handed back, or `null`. `status` is the run's exit status, which the command also exits with. The line is printed however the run ends: when its start fails, when it is stopped with a signal (the signal is passed on, and the sandbox is removed first), and when it is refused before a sandbox is named, a bad option or a missing App for example; then `sandbox` and what was not known yet are `null`. The run itself goes on in a child process whose stdout is the command's stderr, so nothing it starts keeps your stdout open. With `--json`, Ctrl-C ends the run with status 143, not 130, because the child is stopped with TERM.

**A long-lived interactive run.** Keep its terminal window open for as long as the run should live. Closing the window ends the run and removes its sandbox (checklist A20, A28).

`agentctl run` refuses to start:

- outside a git repository, or in the kit's own repository
- under `~/Documents`, `~/Desktop` or `~/Library`
- when `origin` is not a plain GitHub URL (`https://github.com/OWNER/REPO`, `git@github.com:OWNER/REPO` or `ssh://git@github.com/OWNER/REPO`) or contains unusual characters
- when any remote URL carries a user or token (`https://user:token@…`, or `token@github.com:…`; the normal SSH form `git@github.com:OWNER/REPO` is fine)
- when the repository's own git configuration (`.git/config` and what it includes; your global configuration is not checked, the sandbox cannot see it) sets any `credential.*`, any `http.*.extraheader`, or a `url.*.insteadOf` with a user in it
- when untracked files that look like secrets are in the repository (names such as `.env*`, `*.pem`, `*.key`, `id_rsa*`, `credentials*`, `.netrc`)
- when the probe finds the network is not what the kit expects

The kit's own `git` commands on the host run with `core.fsmonitor`, `core.untrackedCache` and hooks turned off, so a repository's configuration cannot start a program on your Mac.

Clone mode shows the sandbox the whole repository directory read-only, ignored files included, so keep nothing secret in it. To proceed past the secret-name check anyway, set `AGENT_ALLOW_FILES_IN_TREE=1`. To proceed when the probe cannot reach `github.com` from inside, set `AGENT_SKIP_NETWORK_PROBE=1`. Both weaken the boundary; use them knowingly.

If a run ends without cleaning up (killed, or the Mac restarted), its sandbox stays. The next `agentctl run` or `agentctl check` for that repository lists it and tells you to run `agentctl clean`; it does not remove it by itself, because only you know whether another run of that repository is still going. When none is, run `agentctl clean` in the repository: it removes the sandboxes its records name and forgets the records. It also removes the `refs/sandboxes/NAME/...` refs that sbx mirrors into your repository for sandboxes `sbx ls` no longer lists, and says how many. sbx keeps those so that work a sandbox never pushed can be recovered; the kit removes them because work is meant to be pushed. When a run removes its own sandbox, it removes that sandbox's refs too; if it could not remove the sandbox, the refs stay for `agentctl clean`. The records are in `~/.local/state/agent-sandbox-kit/logs/OWNER/NAME/`. A leftover sandbox still holds a token helper, so do not leave one alone for long. To list and remove one by hand:

```bash
sbx ls
```

```bash
sbx rm --force NAME
```

The sandbox's GitHub token is replaced every 45 minutes, so a run can last as long as it needs. Inside a sandbox, what git and `gh` print tells you which side is at fault:

| What you see | Meaning | What to do |
|---|---|---|
| git: `fatal: Authentication failed for 'https://github.com/…'` or `could not read Username … terminal prompts disabled`; `gh` or the API: `HTTP 401: Bad credentials` | The token has expired or none was injected: the refresh did not work. A fault of the kit or of sbx, not a refusal | Note how long the sandbox had been running, and whether the Mac slept, and report it |
| git: `remote: Permission to OWNER/REPO.git denied to …[bot]` and `The requested URL returned error: 403` | The token is valid but may not push: the App lacks Contents: Read and write, or its installation has not accepted it | Check the App's permissions (step 5) and accept them on the installation |
| git: `remote: error: GH013: Repository rule violations found` and `! [remote rejected] … (push declined due to repository rule violations)` | A ruleset refused the push (the default branch, a tag) | The boundary doing its job; do not retry |
| `gh` or the API: `HTTP 404` for a repository you know exists | The token is for one repository only, and this is another | As intended |
| `gh` or the API: `HTTP 403` with `rate limit` in the message | GitHub's rate limit, not a refusal | Wait and try again later |

Not verified: whether the refresh timer keeps running while the Mac sleeps. If it pauses, a sandbox can wake with an expired token; the next refresh replaces it within 45 minutes. Checklist C23 tests this.

Now run the [checklist](checklist.md). It is the only way to know the boundary holds on your Mac.

## 10. A Codex-only path

If you use only Codex, you need steps 1 to 6, the Codex login in step 7, and steps 8 and 9 with `codex` as the harness. You can skip the Claude Code parts of the checklist.

```bash
agentctl check codex
```

```bash
agentctl run codex
```

Claude Code's deny rules (`sandbox/claude-settings.json`) do not apply to Codex, and for Claude Code they are a convenience, not a control: they are easy to get around and can be rewritten inside the VM. The real limits are the token, the network and the rulesets. `sandbox/codex-config.example.toml` shows settings to copy into `~/.codex/config.toml` inside the sandbox. Check the option names against the current Codex documentation first; they have changed between releases.

## 11. Ollama, later

Ollama runs on the Mac, not in the sandbox, because it needs the GPU.

Nothing is needed in `agentctl setup`. `agentctl run ollama` allows `localhost:11434` for that one sandbox only, and no other sandbox can reach Ollama. Not verified: whether that is the address a sandbox must use (it may be `host.docker.internal:11434`). Start it with:

```bash
agentctl run ollama
```

Raise Ollama's context window (for example `OLLAMA_CONTEXT_LENGTH=32768`); with the small default an agent silently loses the start of its instructions. Choose a model that fits your memory.

## 12. Upgrade and remove

To upgrade, update your clone of the kit, read the change, and install the new commit:

```bash
cd ~/dev/agent-sandbox-kit && git pull && ./install.sh
```

The old version stays installed; `current` moves. Re-run `agentctl setup` if the release notes or the commit message say the machine setup changed, and the [checklist](checklist.md) after any change to the sandbox script, the token's permissions or the allowlists. Each run rewrites its token helpers, so they follow the version that runs.

To go back, install the earlier commit again, or run it for one command with `AGENT_SANDBOX_KIT_VERSION=<sha>`.

To remove an old version (they are read-only):

```bash
chmod -R u+w ~/.local/share/agent-sandbox-kit/versions/<sha> && rm -rf ~/.local/share/agent-sandbox-kit/versions/<sha>
```

To remove the kit entirely, first remove any sandboxes it left (`sbx ls`), then:

```bash
chmod -R u+w ~/.local/share/agent-sandbox-kit && rm -rf ~/.local/share/agent-sandbox-kit ~/.local/bin/agentctl ~/.local/state/agent-sandbox-kit
```

That deletes the logs under `~/.local/state/agent-sandbox-kit/`; keep them first if you want them. `agentctl setup` changed machine-wide `sbx` settings and network rules, and this does not undo them. Review them with the `sbx` commands. Your App, its key in `~/.config/agent-app/` and its installations on GitHub remain until you delete them: uninstall the App on GitHub and delete the key if you stop using it. The rulesets stay on the repositories until an admin removes them.
