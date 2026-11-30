# Agent Sandbox Kit

*繁體中文：[README-zh-TW.md](README-zh-TW.md). The English version governs if the two differ.*

A guideline and a few small tools for running AI coding agents (Claude Code, Codex, later Ollama) on a Mac with two goals:

1. An agent cannot reach your private data.
2. An agent cannot do irreversible damage, on the Mac or on GitHub.

The kit does this with capability boundaries, not with instructions to the agent. The agent runs in a throwaway Docker Sandboxes microVM, with a deny-all network plus a short allowlist, and with a one-hour GitHub token that is limited to one repository. An agent that ignores every rule it was given still cannot cross these boundaries.

## What it is not

The kit knows one unit: a git repository on your Mac with a GitHub origin. It knows nothing about your project, your branches, how you plan work or how you review it. Tools that schedule or coordinate agents can be built on top of it; the kit does not need them.

It is also not a guarantee. See "Status" below.

## The four commands

All commands go through the `agentctl` launcher.

| Command | What it does |
|---|---|
| `agentctl setup` | Once per Mac. Locks Docker Sandboxes down: SSH agent forwarding off, shared skills off, a deny-all network preset, the base allowlist. |
| `agentctl run [claude\|codex\|ollama]` | Run from inside a repository. Starts a fresh sandbox for it and opens a shell in it; you start the agent there. `--agent` goes straight into the agent, `--prompt TEXT` or `--prompt-file FILE` runs it unattended. Files the run leaves in `/tmp/agentctl-output/` are copied to the Mac, and the sandbox is removed, when the run ends. |
| `agentctl check [HARNESS] [--template IMAGE]` | Starts a fresh sandbox, from a template of your own with `--template`, runs the boundary checks from inside it, removes it. |
| `agentctl github-check OWNER/REPO` | On a throwaway repository only: tries, with the agent token, what the checklist's sections C and D say an agent must and must not be able to do on GitHub, then removes what it made. |
| `agentctl doctor` | Checks this Mac's hygiene: repository location, Full Disk Access, backup, Docker Sandboxes installed, agent CLIs on the host. |

`agentctl run` refuses an origin that is not a plain GitHub URL, a URL with credentials in it, and a repository whose git config sets an `http.*extraheader`. Ollama is allowed per sandbox, only for `agentctl run ollama`.

`agentctl clean` removes sandboxes that runs of the current repository left behind (killed, or the Mac restarted), when none is active. Two more are for admins: `agentctl rulesets [OWNER/REPO] [--main-merge]` applies the suggested GitHub rulesets (`--main-merge` also stops the agent token from merging), and `agentctl version` prints the installed version.

Useful `run` options: `--agent` (start the agent instead of a shell), `--build-network` (also allow package registries), `--settings FILE` (Claude Code deny rules), `--label NAME`, `--prompt TEXT`, `--prompt-file FILE`, `--no-token` (no GitHub token in the sandbox at all), `--mcp NAME` (attach a host MCP server registered with `sbx mcp add`), `--json` (one JSON line on stdout at the end of an unattended run), `--template IMAGE` (start from your own image, pinned by digest, or a local template named without a `/`).

## Install

From a clone of this repository:

```bash
./install.sh
```

This installs a version by commit SHA under `~/.local/share/agent-sandbox-kit/versions/`, read-only, and puts the `agentctl` launcher in `~/.local/bin`. In a terminal it first shows the version and the branches that contain it, and asks before installing (`AGENT_SANDBOX_YES=1` skips the question). Then, once per Mac:

```bash
agentctl setup
```

Before this works you also need Docker Sandboxes and your own agent GitHub App. [docs/setup.md](docs/setup.md) has every step, in order.

## Where to read next

| Document | Read it to |
|---|---|
| [docs/guideline.md](docs/guideline.md) | Understand the design: principles, trust zones, what each control stops. |
| [docs/setup.md](docs/setup.md) | Set up one Mac, step by step. |
| [docs/checklist.md](docs/checklist.md) | Try to break the boundary yourself and record what happened. |
| [docs/suggestions/agents-md.md](docs/suggestions/agents-md.md) | Copy rules into your own project's `AGENTS.md`. |
| [docs/suggestions/github.md](docs/suggestions/github.md) | Set up the agent GitHub App's permissions and the repository rulesets. |
| [docs/status.md](docs/status.md) | See what has been seen working, what is not verified yet, the known limitations and the planned work. |

## Status

Install, `agentctl setup`, `agentctl run` and `agentctl check` have run on one Mac with Docker Sandboxes v0.54.1 (November 2026): the sandbox boundary, the network allowlist and the placeholder token behaved as designed. So were what the token can and cannot do on GitHub and the rulesets (by `agentctl github-check` on a throwaway repository), a push after a 70-minute run, Claude Code and Codex, templates, and runs started by a tool on the Mac. Some parts are not verified yet, among them the token's refresh while the Mac sleeps and `--build-network`. [docs/status.md](docs/status.md) has the details. Treat a control as unproven on your machine until you have run [docs/checklist.md](docs/checklist.md) there.

## Languages

Each document has an English source and a Traditional Chinese rendering next to it, `name-zh-TW.md`. If they differ, the English one governs.
