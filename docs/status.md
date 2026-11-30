# Status

*繁體中文：[status-zh-TW.md](status-zh-TW.md). The English version governs if the two differ.*

What has been seen working on a real Mac, what has not been tried yet, what the kit cannot do, and the work planned for it. Update this page when a checklist item is run or a limitation is lifted.

## 1. Seen working

On one Mac with Docker Sandboxes (sbx) v0.54.1, November 2026. One machine is not proof for every machine: run the [checklist](checklist.md) on yours.

| Area | What was seen |
|---|---|
| Install | `./install.sh REF` installs a version by commit SHA, read-only, asks before installing, and switches `current`. |
| `agentctl setup` | SSH agent forwarding and the shared skills store turned off, then the daemon restarted. With `AGENT_RESET_POLICY=1`, a reset without sbx's preset prompt, the deny-all preset and the base allowlist: `local-policy` showed `network: 10 allow`, the same after a plain re-run. A "balanced" preset left by sbx's first-run prompt (195 allow rules) is refused. |
| The agent GitHub App | The host mints a one-hour installation token. A repository the App is not installed on gives HTTP 404. An App created with "Only on this account" can be installed only on the account that owns it. |
| `agentctl run` | A fresh clone-mode sandbox each time. The host repository is read-only at `/run/sandbox/source`. A shell opens by default, and the run prints the agent start command and the command for a second terminal. A start that fails partway leaves no sandbox. A sandbox left by an earlier run is reported on the next one. |
| The token in the sandbox | The sbx proxy runs the host helper. `GH_TOKEN` in the VM is a placeholder: it has the shape of a real token (`ghs_`, 40 characters), but it matches none of the tokens the helper handed out. |
| `--no-token` and sbx's `GH_TOKEN` | sbx sets a 40-character `GH_TOKEN` placeholder in every Claude Code sandbox, even when no `github` secret exists (`sbx secret ls` listed only `anthropic` and `openai`, global). Nothing is behind it: from such a sandbox, `api.github.com/user` and `/user/repos` answered HTTP 401 to it. The old check refused `--no-token` whenever `GH_TOKEN` was set, so every such run was refused; it now asks GitHub instead (section 2). |
| The network | github.com answers through the proxy. example.com and registry.npmjs.org are refused through the proxy. A direct connection around the proxy, to example.com or 1.1.1.1, is cut during the TLS handshake. |
| `agentctl check` | Every `doctor --inside` check passes: no private host folder, a read-only host repository, no SSH or cloud credentials, no forwarded SSH agent, a placeholder token, blocked egress. |
| The token on GitHub (`agentctl github-check`) | On a throwaway public repository with the three rulesets active. The agent token pushes a branch, so the proxy swaps the placeholder for the real token. It cannot push a workflow file, set a commit status, change a repository setting, list secrets, or see any other repository. |
| The rulesets (`agentctl github-check`) | `main` refuses a push to the default branch. `main-merge` refuses a merge through the API with the agent token (HTTP 405, rule violation): GitHub treats the App's token as a non-admin. `tags` refuses a pushed tag, a tag named like the default branch and the deletion of a tag, while the admin creates a tag. |
| Harness logins | A Claude Code login, made once inside a sandbox, and Codex's `sbx secret set openai --oauth` carry over to every later sandbox: `agentctl run --prompt` answered with Claude Code and with Codex, and `--agent` started Claude Code logged in. Inside the sandbox the Claude credential is a 26-character placeholder, not the token; logging in again does not change that. Codex runs with its own approvals and sandbox off (`approval: never`, `danger-full-access`), so the kit's limits are the only ones around it. |
| Remote Control | `/remote-control` inside a sandbox fails with "Transport recovery exhausted (code 4094)" (the worker registration gets the placeholder) until sbx's `claude.remoteControl` is turned on; then it works from the phone. |
| The sbx MCP gateway | An MCP server on the Mac, registered with `sbx mcp add`, is reachable from a sandbox started with `--static-mcp`: its tools appear under the gateway's name, and a call from inside one sandbox ran `agentctl check` on the Mac, which started and removed another sandbox (about a minute, within the tool call). |
| A long run | A push after a 70-minute wait succeeded (C23): the proxy refreshed the token. The Mac did not sleep during that run. |
| Ending a run | Closing the terminal window of an interactive `agentctl run` removes its sandbox (A20, A28). |
| sbx's git mirrors | When sbx removes a sandbox, it removes the git remote it added to the host repository for it (`sandbox-NAME`) but keeps the `refs/sandboxes/NAME/...` mirrors of its branches. The kit now removes those itself: a run removes its own sandbox's refs after removing the sandbox, and `agentctl clean` removes those of sandboxes sbx no longer lists. |
| Start time | About 10.7 s to a ready sandbox, of which `sbx create` takes 6.4 to 7.5 s. `AGENT_TIMING=1` prints each step. |
| Runs started by a tool on the Mac | A tool on the Mac (agent-conductor's dispatcher) ran Claude Code and Codex workers one after another with `--prompt-file`, `--json` and `--mcp`: `sbx create` took `--static-mcp`, and both harnesses called the host MCP server's tools from inside. A reviewer ran with `--no-token`: the check passed and the run went on. Files the runs left in `/tmp/agentctl-output/` reached the Mac, a reviewer's `verdict.json` among them; a binary file arrived byte for byte (sha256 compared). |
| Templates (`--template`) | A Node template built `FROM` sbx's own Claude Code image by digest and loaded with `sbx template load` passed `agentctl check` and ran an agent; a local name goes to sbx with `--pull never`, and one sbx does not have fails without a pull. Details in section 2. |

Checklist items run so far: A20, A28; A27 (with `claude.remoteControl` on), A29, A30, A31 (github.com:22 answered; example.com did not resolve, so it tested nothing); A33 (binary content; the link handling was not tried), A34, A35 (for Claude Code); C23 (without sleep); D8; and earlier: the token half of A10 (by the comparison `agentctl check` makes; the search for private keys is not done yet); C3, C5, C8 (as a setting change), C9, C10, C11, and D1 and D3 to D7, by `agentctl github-check`. C21 behaved as the known gap: the agent token force-pushed its own branch. D2 did not test the ruleset: GitHub refuses to delete the default branch on its own.

## 2. Not yet verified

The token on GitHub:

- Whether the proxy's refresh keeps running while the Mac sleeps (C23's second half): close the lid during `agentctl github-check OWNER/REPO --long`.
- C17 as it now reads, with the one token: commenting on a pull request. Opening one was seen: a lead in agent-conductor's runs opened pull requests with this token. The `github-check` runs above were made with the two tokens the kit had then.

GitHub rulesets (checklist section D):

- That the `main` ruleset's rule against deleting the default branch works: GitHub refused the deletion before the ruleset was reached (D2). It cannot be tried without changing the default branch; D8 checks the rule is there.

The network:

- `--build-network` (C13): that a registry answers in a run with it and is refused in one without. The list is in the kit; no run with it has been recorded yet.

Harnesses:

- The settings in `sandbox/codex-config.example.toml`.
- Ollama: whether `localhost:11434` is the address a sandbox must use (it may be `host.docker.internal:11434`), and that the per-sandbox rule opens only that port.

Templates (`--template`, checklist A35), what was seen on the Mac in November 2026 with Docker Desktop 4.100.1, and what is not yet run:

- `sbx create --help` lists `-t, --template` and `--pull` (always, missing or never; "default: never for saved local snapshots, missing for v3 kit compositions, otherwise always"); `sbx template save --help` says to use `--pull never` with a saved template. `sbx template ls` prints `REPOSITORY TAG IMAGE ID FLAVOR CREATED`, with local templates named in full as `docker.io/library/NAME`.
- Claude Code's default image is `docker.io/sbx/claude` ("claude now ships as a kit"); `sbx create` resolves `:latest` and names the digest on its `Kit:` line. `docker pull` of that digest worked, and a Dockerfile `FROM` it, adding `nodejs-24` as user root and switching back to `USER 1000` (`agent`), built; `docker save` and `sbx template load` brought it in as `docker.io/library/agent-node:v2`.
- `agentctl check claude --template agent-node:v2`: every check `ok` (the same two `other ports` warnings as without a template); the start line said `template=agent-node:v2`. `agentctl run ... --prompt` with it: the agent answered `v24.22.3`, and the sandbox was removed.
- A local template sbx does not have (`no-such-template:v1`, and `agent-node:v2` before it was loaded) failed at `sbx create` with "not cached locally and pull_policy=never"; nothing was pulled. `docker.io/library/agent-node:v2` (a `/`, no digest) was refused before a sandbox was created.
- sbx's start report says `Workspace: <repository> (rw)` in clone mode too; the next line says `source <repository> → /run/sandbox/source (ro)`, and `doctor --inside` confirmed the host repository is read-only.
- The image built from the published base holds `~/.claude.json` (478 bytes, from the image itself) and no `~/.claude/.credentials.json`. A base saved from a sandbox instead held what sbx writes at creation: `~/.claude/.credentials.json` (a 26-character placeholder access and refresh token), `~/.claude.json` with a `machineID` and the gateway's `Bearer proxy-managed` placeholder, and sbx's `CLAUDE.md` and `settings.json`.
- `sbx create --name agent-base claude`, with no path, reported `Workspace: none · no workspace bind mount`.
- When the `docker` on PATH was not Docker Desktop's, `docker pull` failed: `docker-credential-desktop` not found.

Not yet run:

- A reference pinned by digest to an image in a registry other than sbx's default (`--template REGISTRY/NAME@sha256:...`).
- A template for Codex.

`agentctl run --no-token`, seen working (section 1), has parts not yet seen:

- That git over https answers 401 without a credential, for a public repository too: GitHub's behaviour as known, not yet seen from a sandbox. An App installation token is expected to get 403 "Resource not accessible by integration" from `/user` (from memory, not verified); the check refuses that too, as it refuses every answer but 401.
- The check runs in an `sbx exec` shell; whether sbx sets the placeholder differently for the agent's own process (`sbx run`) is not verified (A32). Nor is the format of `sbx secret ls`, which the kit reads to refuse `--no-token` while a `github` secret applies to every sandbox (A32).
- Whether sbx can take a secret away from a running sandbox, so that the copy of handed-back files runs without the token, is not known; the kit does not try.

The Mac:

- `agentctl clean` on a real leftover sandbox.
- Where sbx keeps the shared skills store, and that turning it off keeps a canary out of the sandbox (A13).

## 3. Known limitations

- The network probe cannot tell an origin's own 403 or 5xx from the proxy's refusal. A host that answers 403 for its own reasons looks blocked.
- GitHub permissions are per repository, not per path. A token that can push can push any file in any branch it is allowed to.
- The agent token has one profile: contents, pull requests and issues write, in every run (decided November 2026). It replaced a push token that could not open pull requests and a `read` token that could not push. Runs on GitHub showed the split protected little: the `read` token opened a pull request anyway, and what stopped merges and tag changes was the rulesets (HTTP 405 from `main-merge`), not the token. An agent that opens pull requests needs pull requests write.
- So the token can open, comment on, approve, close and edit pull requests and dismiss reviews, and can merge one through the API unless the `main-merge` ruleset, or an equivalent, is applied. With it applied, GitHub refused such a merge (section 1). `main-merge` is optional (`agentctl rulesets --main-merge`): without it a merge stays revertible through `main`, which is enough while the default branch is not production and its code is not run on the Mac outside a sandbox ([suggestions/github.md](suggestions/github.md)). Its approval may count toward the required approvals, even with code-owner review required; count it as worth nothing.
- Cloud agent sessions are outside these controls (section 8 of the [guideline](guideline.md)).
- The allowlist is not the whole network: sbx's own Claude Code and Codex kits allow more hosts in every sandbox of theirs. Seen in `sbx policy log`: platform.claude.com, claude.com, downloads.claude.ai, mcp-proxy.anthropic.com, the sbx MCP gateway, and deb.debian.org and dhi.io over plain HTTP (port 80) when a sandbox starts. Claude Code's telemetry host (http-intake.logs.us5.datadoghq.com) is refused. `sbx policy log` shows what each sandbox reached.
- A rule for a host without a port opens every TCP port on it: github.com:22 answered with an SSH banner from inside a sandbox (A31).
- With `claude.remoteControl` on, every sandbox, not only the one you mean, can open a Remote Control session to your Claude account.
- Every allowed host is also a way out: github.com with a credential the agent brings, claude.ai, chatgpt.com. The probes cannot see that.
- sbx matches network rules on the hostname a connection names (TLS SNI or HTTP Host). By its own documentation, a denied host that shares an address with an allowed host (a CDN, for example) can still be reached in some cases: when the proxy does not decrypt the connection, on later requests of a cleartext connection, and on connections that name no host. Treat the allowlist as covering every host behind the same addresses.
- A branch the agent pushes runs any existing `on: push` workflow with the repository's secrets and `GITHUB_TOKEN`. Keep secrets in environments limited to the default branch, never as repository secrets reachable from push workflows.
- The suggested rulesets protect only the default branch and tags. The agent can force-push or delete other branches, including a person's pull request branch. [suggestions/github.md](suggestions/github.md) describes a ruleset for this; the kit does not ship it.
- The Claude Code deny rules are a convenience, not a control. They are easy to get around and the agent can rewrite the settings file inside the VM. Do not count them as a layer. They do not apply to Codex or Ollama.
- The whole repository directory is visible to the sandbox. Do not keep secrets in it.
- The sandbox's clone gets the host repository's remotes, apart from local-path ones (Docker's documentation). An SSH origin is copied too, and does not work inside the sandbox, which has no key and no forwarded agent (seen: workers had to fetch over https). The agent fetches and pushes over https.
- Data the agent sends to an allowed host leaves the Mac: the model providers see what the agent sees.
- The kit protects one Mac from agents. It does not protect a repository from a person who reviews carelessly.
- Every run pays for a new VM: `sbx create` takes 6 to 8 s and the kit adds about 3 s.

## 4. Planned

- Narrow the allowlist rules to port 443. It needs one more `AGENT_RESET_POLICY=1 agentctl setup`.
- Clear errors from the token helper: "the App is not installed on OWNER/REPO" for a 404 and "the App id or key is wrong" for a 401, instead of a traceback. `agentctl run` asks for a token on the host before it creates a sandbox, and passes `--show-error` to `sbx secret set`.
- For tools that build on the kit: creating and preparing a sandbox as a step of its own, apart from running in it, so that the next one can be ready ahead of time. Done and seen (section 1): a run with no GitHub token at all (`--no-token`), files handed back to the host when the run ends (`/tmp/agentctl-output/`), and a host MCP server attached to a run (`--mcp`).
- Deferred: a separate App per GitHub account, chosen by the repository's owner (`~/.config/agent-app/OWNER/`). One public App installed on several accounts covers the need for now.
