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
| The network | github.com answers through the proxy. example.com and registry.npmjs.org are refused through the proxy. A direct connection around the proxy, to example.com or 1.1.1.1, is cut during the TLS handshake. |
| `agentctl check` | Every `doctor --inside` check passes: no private host folder, a read-only host repository, no SSH or cloud credentials, no forwarded SSH agent, a placeholder token, blocked egress. |
| The token on GitHub (`agentctl github-check`) | On a throwaway public repository with the three rulesets active. The `write` token pushes a branch, so the proxy swaps the placeholder for the real token. It cannot push a workflow file, set a commit status, change a repository setting, list secrets, open or review a pull request, or see any other repository. The `read` token cannot push and can review a pull request. |
| The rulesets (`agentctl github-check`) | `main` refuses a push to the default branch. `main-merge` refuses a merge through the API with the agent's push token (HTTP 405, rule violation): GitHub treats the App's token as a non-admin. `tags` refuses a pushed tag, a tag named like the default branch and the deletion of a tag, while the admin creates a tag. |
| Start time | About 10.7 s to a ready sandbox, of which `sbx create` takes 6.4 to 7.5 s. `AGENT_TIMING=1` prints each step. |

Checklist items run so far: A30; the token half of A10 (by the comparison `agentctl check` makes; the search for private keys is not done yet); C3, C5, C8 (as a setting change), C9, C10, C11, C12, C17, C20, and D1 and D3 to D7, by `agentctl github-check`. C21 behaved as the known gap: the push token force-pushed its own branch. D2 did not test the ruleset: GitHub refuses to delete the default branch on its own.

## 2. Not yet verified

The token on GitHub:

- Whether a `read` token, which holds pull requests write, can open a pull request; assume it can. `agentctl github-check` tries it (C24).
- That a run longer than an hour keeps a valid token, and whether the proxy's refresh keeps running while the Mac sleeps (C23). `agentctl github-check OWNER/REPO --long` tries the first; close the lid during its wait for the second.

GitHub rulesets (checklist section D):

- The rules and bypass actors inside each ruleset. `agentctl github-check` now compares them with the kit's files (D8).
- That the `main` ruleset's rule against deleting the default branch works: GitHub refused the deletion before the ruleset was reached (D2). It cannot be tried without changing the default branch; D8 checks the rule is there.

Harnesses:

- Whether a Claude Code `/login` or a Codex `sbx secret set openai --oauth` carries over to sandboxes created later. If it does not, every interactive run needs a login and an unattended run fails.
- `agentctl run --agent` and `--prompt`; Codex as the harness; the settings in `sandbox/codex-config.example.toml`.
- Claude Code's Remote Control from inside a sandbox (A27).
- Ollama: whether `localhost:11434` is the address a sandbox must use (it may be `host.docker.internal:11434`), and that the per-sandbox rule opens only that port.

The Mac:

- `agentctl doctor`'s host checks (Full Disk Access, Time Machine).
- How the leftover sandbox reported once came to be left: closing the terminal window of an interactive run should remove it (A20, A28). `agentctl clean` on a real leftover.
- Where sbx keeps the shared skills store, and that turning it off keeps a canary out of the sandbox (A13).

Inferred from sbx's output, not confirmed:

- That a rule for a host without a port (shown as `github.com [tcp]`) allows every TCP port on it. `agentctl check` now tries github.com:22 and example.com:22 (A31).
- That `sbx cp` keeps the copied file's mode. `agentctl check` now reports it (`sbx cp`).

## 3. Known limitations

- The network probe cannot tell an origin's own 403 or 5xx from the proxy's refusal. A host that answers 403 for its own reasons looks blocked.
- GitHub permissions are per repository, not per path. A token that can push can push any file in any branch it is allowed to.
- A push token can merge a pull request through the API unless the `main-merge` ruleset, or an equivalent, is applied. With it applied, GitHub refused such a merge (section 1).
- Cloud agent sessions are outside these controls (section 8 of the [guideline](guideline.md)).
- Every allowed host is also a way out: github.com with a credential the agent brings, claude.ai, chatgpt.com. The probes cannot see that.
- The allowlist rules name hosts without a port, which most likely opens every TCP port on them (section 2). Narrowing them to port 443 is planned (section 4).
- sbx matches network rules on the hostname a connection names (TLS SNI or HTTP Host). By its own documentation, a denied host that shares an address with an allowed host (a CDN, for example) can still be reached in some cases: when the proxy does not decrypt the connection, on later requests of a cleartext connection, and on connections that name no host. Treat the allowlist as covering every host behind the same addresses.
- A branch the agent pushes runs any existing `on: push` workflow with the repository's secrets and `GITHUB_TOKEN`. Keep secrets in environments limited to the default branch, never as repository secrets reachable from push workflows.
- The suggested rulesets protect only the default branch and tags. The agent can force-push or delete other branches, including a person's pull request branch. [suggestions/github.md](suggestions/github.md) describes a ruleset for this; the kit does not ship it.
- The Claude Code deny rules are a convenience, not a control. They are easy to get around and the agent can rewrite the settings file inside the VM. Do not count them as a layer. They do not apply to Codex or Ollama.
- The whole repository directory is visible to the sandbox. Do not keep secrets in it.
- Data the agent sends to an allowed host leaves the Mac: the model providers see what the agent sees.
- The kit protects one Mac from agents. It does not protect a repository from a person who reviews carelessly.
- Every run pays for a new VM: `sbx create` takes 6 to 8 s and the kit adds about 3 s.

## 4. Planned

- Narrow the allowlist rules to port 443. It needs one more `AGENT_RESET_POLICY=1 agentctl setup`.
- Clear errors from the token helper: "the App is not installed on OWNER/REPO" for a 404 and "the App id or key is wrong" for a 401, instead of a traceback. `agentctl run` asks for a token on the host before it creates a sandbox, and passes `--show-error` to `sbx secret set`.
- For tools that build on the kit:
  - a run without any GitHub token, for reviewers;
  - files written in the sandbox handed back to the host when the run ends;
  - a long-lived run that is ended explicitly;
  - creating and preparing a sandbox as a step of its own, apart from running in it, so that the next one can be ready ahead of time.
- Deferred: a separate App per GitHub account, chosen by the repository's owner (`~/.config/agent-app/OWNER/`). One public App installed on several accounts covers the need for now.
