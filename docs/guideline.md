# Guideline

*繁體中文：[guideline-zh-TW.md](guideline-zh-TW.md). The English version governs if the two differ.*

This document explains why the kit is built the way it is: the goals, the trust zones, what each control stops and what it does not. It has no setup steps; those are in [setup.md](setup.md). To test the controls, use [checklist.md](checklist.md).

## 1. Goals

1. An agent cannot reach your private data: files, browser sessions, mail, keys, other repositories.
2. An agent cannot do irreversible damage: delete or rewrite what cannot be restored, change what guards the repository, or merge or release its own work.

A third thing is not a goal: making the agent good. The kit limits what a bad run can do. It does not make a run better.

## 2. Principles

**Capability boundaries, not agent self-discipline.** An agent can be wrong, confused or hijacked by text it reads. A rule in a prompt is followed until it is not. So the kit limits what the agent can do (which files it sees, which hosts it reaches, which GitHub operations its token allows) and treats instructions to the agent as a convenience on top.

**Mechanical checks.** Each control should be something you can test by trying to break it, and see refused. [checklist.md](checklist.md) is that test. A control nobody has tested counts as absent.

**Fresh and disposable.** Every run starts a new sandbox and removes it afterwards. Nothing one run leaves behind reaches the next.

**Least privilege, set outside the agent.** The token's permissions, the network allowlist and the deny-rule file live in the installed kit and on the host. Nothing in the repository an agent works on can widen them. The kit is installed by commit SHA, read-only, and runs with an isolated Python, so a branch cannot change which code runs on your Mac.

**Say what is not covered.** Sections 8 and 9 list what is unverified and what the kit cannot do.

## 3. Trust zones

| Zone | What is in it | How far it is trusted |
|---|---|---|
| 1. The Mac | Your files, browser, mail, keys, the agent App's private key, the kit's code | Trusted. Agents do not run here. |
| 2. The sandbox | One Docker Sandboxes microVM per run, with a private clone of one repository | Untrusted. Assume whatever runs here is hostile or wrong. |
| 3. GitHub | The repository, its rulesets, the App's installation | Trusted for enforcement. It is the last line: what lands there is what others see. |
| 4. Production | Anything a deploy or release from the repository touches | Out of the kit's scope. The kit's job is to keep the agent from getting there by itself. |

The crossings between zones are what the controls guard:

- Mac to sandbox: the repository, mounted read-only and cloned inside the VM. The token, supplied by a proxy on the host. Nothing else.
- Sandbox to Mac: nothing. The agent works on a private clone, so it cannot change a file on the Mac, `.git/hooks` included.
- Sandbox to network: the allowlist only.
- Sandbox to GitHub: `git push` and the GitHub API, with a one-hour token for one repository.
- GitHub to production: not the kit's business, but the rulesets keep an agent from reaching it by merging or tagging.

## 4. What each control stops

| Control | Stops | Does not stop |
|---|---|---|
| MicroVM per run (Docker Sandboxes) | Reading the Mac's files; a run affecting the next one | Anything inside the repository the agent was given. A bug in the VM or in `sbx`. |
| Clone mode, repository mounted read-only | Changing files on the Mac, including `.git/hooks` | Reading everything in the repository directory, ignored files included. This is why `agentctl run` refuses to start when untracked files that look like secrets are there. |
| Deny-all network preset plus the allowlist | Sending data to, or fetching code from, a host you did not list | Data sent to a host you did list: GitHub, the model providers. Whatever the agent sends there leaves the Mac. |
| Network probe at every start, through the proxy and around it (`curl --noproxy`, by name and by IP address) | A sandbox that is more open than you think (a missing preset, a machine-wide rule, a direct way out of the VM): any answer around the proxy stops the run | An origin's own 403 or 5xx, which looks the same as the proxy's refusal. Data sent through an allowed host. |
| Origin and git config checks before a run | An origin that is not a plain GitHub URL, a URL with credentials in it, or an `http.*extraheader` in the repository's git config; each would hand the agent your credentials through the mounted `.git/` | Credentials stored elsewhere in the repository. |
| Host git runs with `core.fsmonitor`, untracked cache and hooks off; the repository name reaches the token helper as data | The repository's own configuration starting a program on the Mac | |
| Leftover reporting | A run killed or a Mac restarted leaves a record; the next run for that repository lists the old sandbox, which still holds a secret whose helper mints tokens, and `agentctl clean` removes it | A leftover until you run `agentctl clean`. Nothing removes one on its own, because only you know whether a run is still going |
| No credential in the VM; proxy-injected token | Stealing a long-lived credential; using SSH keys or your own login | Misuse of the token during its hour, within its permissions. |
| SSH agent forwarding off, shared skills off | Using your keys through the host; picking up a skill from another context | |
| One-hour token, one repository, two profiles | Touching other repositories; pushing from a `--read-only` run; opening or merging pull requests from a `write` run | Per-path limits (GitHub has none). Merging via the API unless the `main-merge` ruleset is applied. |
| Rulesets | Direct pushes to the default branch, force-push, branch deletion, tag tricks, merging by the push token | Anything on branches no ruleset covers; a bad change a person approves. |
| Claude Code deny rules | Honest slips in the common spelling of a few commands | Not a control, and not a layer: `git push origin +main`, `--force-with-lease` and `gh api -X DELETE` get around them, and the agent can rewrite the settings file inside the VM. Not applied to Codex. |
| Mac hygiene | The paths around the sandbox: syncing, Full Disk Access, host-installed agents | Anything you do not do. Most of it is a rule you keep, not a control. |

## 5. Identities and tokens

**Why a GitHub App per developer.** The alternatives are your own personal token or a second GitHub user. A personal token carries everything you can do, including admin rights, and does not expire soon. A second user takes a seat and a long-lived token. An App has exactly the permissions you give it, whatever your own role is. Its installation tokens expire after an hour, and commits and comments made with them show which developer's agent acted. Each developer has their own App (for example `alice-agent`), so one developer's agents never hold another's access, and the private key sits only on that developer's Mac.

**Where things live.** The App's id and private key are on the host, in `~/.config/agent-app/` (`app-id`, and `key.pem` with mode 600), outside every repository. The key never enters a sandbox. For each repository and profile, `agentctl run` writes a small helper into `~/.local/state/agent-sandbox-kit/helpers/`, kept per owner and per name; logs are kept the same way. The repository name reaches the helper as data, never as script text. The `sbx` proxy on the host runs the helper when the sandbox needs a GitHub token, and swaps a placeholder for the real token on the way out. The sandbox only ever holds the placeholder.

**Two profiles.** Each token is for one repository and a subset of the App's permissions. The token cache is keyed by repository, App and exact permission set, so a `read` token is never handed out as a `write` one.

| Profile | Permissions | The agent can | The agent cannot |
|---|---|---|---|
| `write` (default) | contents write, pull requests read, issues write | Push branches; comment on and label issues; read pull requests | Open, review or merge a pull request |
| `read` (`--read-only`) | contents read, pull requests write, issues write | Read the repository; review pull requests; comment on and label issues | Push |

These are constants in the installed kit on purpose. A repository cannot ask for more.

The `read` profile holds pull requests write, which is also what opening a pull request needs. Whether GitHub lets such a token open one is unverified; assume it can. It cannot merge through the API, since merging needs contents write.

A `write` token can still merge a pull request through the API on GitHub's current rules, even though it holds only pull requests read. The reason is that merging updates the default branch, and contents write allows pushes. The `main-merge` ruleset ([suggestions/github.md](suggestions/github.md)) closes that. Without it, treat "cannot merge" as unproven.

## 6. Mac hygiene

`agentctl doctor` checks what can be checked. The rest is a rule you keep.

| Rule | Why |
|---|---|
| Keep repositories outside synced folders (not `~/Documents`, `~/Desktop`, iCloud Drive, `~/Library/CloudStorage`); use `~/dev`. | An accidental deletion in a synced folder spreads to every device. `agentctl run` refuses these locations. |
| Keep nothing secret in a repository: no `.env`, keys or credentials, ignored files included. Keep them outside, for example in `~/.config/`. | Clone mode shows the whole directory to the sandbox. |
| Do not give Full Disk Access to the terminal or the editor you start agents from. | Anything started from them inherits it, including a host-side agent. |
| Do not run agent CLIs directly on the Mac. `doctor` warns when `claude` or `codex` is installed there. | A host-side agent has your whole account's reach. The sandbox is the point of the kit. |
| Do not turn on computer use, screen recording or accessibility for agent desktop apps, and do not install agent extensions in the browser you use daily. Do not connect personal mail, drive or iCloud as an agent connector. | These paths bypass the VM and reach private data directly. No tool can enforce this; it holds only by not turning them on. |
| Keep a backup (Time Machine or an equivalent). | The last defence against any damage the others missed. |
| Optional: use a separate standard macOS account for development. | File permissions then keep private data out of reach. The cost is switching accounts. |

## 7. Threats and controls

| # | Threat | Controls | Residual risk |
|---|---|---|---|
| 1 | The agent reads your files on the Mac (documents, keys, browser data) | MicroVM; no host mounts beyond the read-only repository; `doctor --inside` checks that no private host folder is visible | A VM escape; files you put in the repository |
| 2 | A secret sits in the repository and the agent reads it | Clone mode shows the whole directory; `agentctl run` refuses to start when untracked files that look like secrets exist | Secrets in tracked files; secrets with unusual names |
| 3 | The agent changes files on the Mac, plants a git hook or changes the kit | Read-only repository, private clone, kit installed read-only and run with an isolated Python | Anything you copy out of the repository to the Mac and run |
| 4 | The agent sends data to a host you did not allow | Deny-all preset, base allowlist, probe at every start | Data sent to GitHub or a model provider on the allowlist |
| 5 | The sandbox is more open than you think, or has a direct way out around the proxy | Probe from inside on every start, through the proxy and around it; `agentctl check` | The probe cannot tell an origin's own 403 or 5xx from the proxy's refusal |
| 6 | The agent steals a long-lived credential | None is in the VM; the key stays on the host; SSH agent forwarding off | A credential you put in the repository |
| 7 | The agent misuses its GitHub token | One repository, one hour, two profiles; the App has no Workflows, Administration or Secrets | Anything allowed within one repository, such as pushing a bad branch |
| 8 | The agent pushes to or rewrites the default branch | `main` ruleset | None, if applied. Without it, nothing |
| 9 | The agent merges a pull request itself | `write` token has no pull request write; `main-merge` ruleset | A `write` token can merge via the API unless `main-merge` is applied |
| 10 | The agent deletes branches or moves tags | `tags` ruleset for tags | The suggested rulesets cover only the default branch and tags: the agent can force-push or delete any other branch, a person's pull request branch included |
| 11 | The agent changes what guards it (workflows, settings, instruction files) | The App holds no Workflows or Administration permission | Instruction files can change in a pull request that a person approves. The Claude Code deny rules are not counted as a control |
| 12 | Text the agent reads (an issue, a web page, a dependency) tells it what to do | Capability limits above; the rules in [suggestions/agents-md.md](suggestions/agents-md.md) | No control detects an injected instruction. The limits only cap what it can do |
| 13 | An agent run goes on without anyone looking | Unattended runs log to the host; the sandbox is removed at the end; the token expires in an hour | Within that hour, anything the token allows |
| 14 | A host-side agent or desktop app reaches the Mac directly | Hygiene rules; `doctor` warns about host-installed `claude` and `codex` | Only your discipline |
| 15 | A cloud agent session uses your personal GitHub account | None in this kit | See section 8 |
| 16 | A pushed branch runs an existing `on: push` workflow with the repository's secrets and `GITHUB_TOKEN` | None in the kit: the token cannot edit workflows, but it can push a branch that triggers them | Keep secrets in environments limited to the default branch, never as repository secrets reachable from push workflows |
| 17 | Every allowed host is a way out: github.com with a credential the agent brings, claude.ai, chatgpt.com | The short allowlist | The probes cannot see this. Whatever reaches an allowed host leaves the Mac |
| 18 | A run is killed or the Mac restarts mid-run | A record is written before the sandbox is created; the next run for that repository reports the leftover and `agentctl clean` removes it | The leftover lives until you clean it |

## 8. Cloud sessions are the exception

Claude Code on the web and Codex cloud run on the provider's servers. They act as the personal GitHub account you connect to them, not as your agent App, and the sandbox, the token profiles and the network allowlist do not apply. Their reach is whatever that account can do, which is often your admin rights.

If you use them:

- Connect them to the repositories you choose, not to all of them.
- Do not connect an account with admin rights if you can avoid it; the rulesets stop a push to the default branch but an admin can bypass some rules.
- Keep the rulesets on. They are the only control that still applies.
- Treat what they push like any other untrusted change.

The checklist has a section for this.

## 9. Not yet verified

Only `agentctl setup` has run against real Docker Sandboxes so far (sbx v0.54.1 on a Mac, November 2026): a reset, the deny-all preset, the allowlist and a re-run behaved as [setup.md](setup.md) section 6 describes. Nothing else has run against real Docker Sandboxes, GitHub or a Mac. In particular:

- The `sbx` commands and options (`create --clone`, `secret set --command --refresh`, `exec`, `cp`, `rm`) follow its documentation as read in November 2026. Names and behaviour may differ. `policy init deny-all`, `policy reset --force` and the global `--no-input` flag were confirmed against the help of sbx v0.54.1.
- That the token helper is run by the proxy, that the placeholder is swapped on the way out, and that the real token never appears inside the VM.
- That the deny-all preset blocks what the checks expect, and that the per-sandbox Ollama rule (`agentctl run ollama`) opens only the host's Ollama port, for that sandbox.
- That the host's Ollama is reachable from the VM, and that Codex settings in `sandbox/codex-config.example.toml` are current.
- The rulesets on real repositories, including that `main-merge` stops a merge from a push token, that the admin bypass works, and that the `tags` ruleset catches a tag named like a branch.
- That GitHub gives a `read` token (pull requests write) no way to merge.
- The doctor's macOS checks (Full Disk Access, Time Machine) on a real Mac.

Run [checklist.md](checklist.md) and record the results. An item that fails is a defect in the kit or in your setup; do not rely on the control until it passes.

## 10. Known limitations

- The network probe cannot tell an origin's own 403 or 5xx from the proxy's refusal. A host that answers 403 for its own reasons looks blocked.
- GitHub permissions are per repository, not per path. A token that can push can push any file in any branch it is allowed to.
- A push token can merge a pull request through the API unless the `main-merge` ruleset, or an equivalent, is applied.
- Cloud agent sessions are outside these controls (section 8).
- Every allowed host is also a way out: github.com with a credential the agent brings, claude.ai, chatgpt.com. The probes cannot see that.
- sbx matches network rules on the hostname a connection names (TLS SNI or HTTP Host). By its own documentation, a denied host that shares an address with an allowed host (a CDN, for example) can still be reached in some cases: when the proxy does not decrypt the connection, on later requests of a cleartext connection, and on connections that name no host. Treat the allowlist as covering every host behind the same addresses.
- A branch the agent pushes runs any existing `on: push` workflow with the repository's secrets and `GITHUB_TOKEN`. Keep secrets in environments limited to the default branch, never as repository secrets reachable from push workflows.
- The suggested rulesets protect only the default branch and tags. The agent can force-push or delete other branches, including a person's pull request branch. [suggestions/github.md](suggestions/github.md) describes a ruleset for this; the kit does not ship it.
- The Claude Code deny rules are a convenience, not a control. They are easy to get around and the agent can rewrite the settings file inside the VM. Do not count them as a layer. They do not apply to Codex or Ollama.
- The whole repository directory is visible to the sandbox. Do not keep secrets in it.
- Data the agent sends to an allowed host leaves the Mac: the model providers see what the agent sees.
- The kit protects one Mac from agents. It does not protect a repository from a person who reviews carelessly.
