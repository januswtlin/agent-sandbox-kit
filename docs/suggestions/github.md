# Suggested GitHub settings

*繁體中文：[github-zh-TW.md](github-zh-TW.md). The English version governs if the two differ.*

The kit's token and the repository's rulesets are what GitHub itself enforces, so they matter more than anything written in a prompt. This page covers the agent App's permissions, how to install it, the three rulesets and a few repository settings. None of it has been run against real GitHub yet.

## The agent App

Each developer creates one GitHub App of their own for their agents, for example `alice-agent`. Why an App and not a personal token is explained in [guideline.md](guideline.md). Its id and private key stay on the Mac, in `~/.config/agent-app/`. [setup.md](setup.md) has the steps.

Grant the App these repository permissions and nothing else:

| Permission | Level | Why |
|---|---|---|
| Contents | Read and write | Read the code; push branches. |
| Pull requests | Read and write | Open pull requests and comment on them. |
| Issues | Read and write | Comment and label. |
| Metadata | Read | Required by GitHub. |

Each run's token asks for exactly these: contents write, pull requests write, issues write (metadata read comes with it). There is one such set for every run; [setup.md](setup.md), section 5, says why there is no narrower one. The token is limited to one repository and lasts one hour.

Do not grant:

| Permission | Why not |
|---|---|
| Workflows | Lets a pushed change edit `.github/workflows/`, which runs with the repository's secrets and permissions. |
| Administration | Lets the token change rulesets, collaborators and settings, including the controls on this page. |
| Secrets (and Actions secrets or variables) | Lets the token read or replace secrets. |
| Commit statuses (and Checks) | Lets an agent mark its own work as passing. |

Leave webhooks off and the callback URL empty. Make the App private ("Only on this account"), so nobody else can install it.

## Install it on single repositories

When you install the App, choose "Only select repositories" and pick the repositories you want agents to work on, one by one. Never "All repositories". A repository the App is not installed on is a repository `agentctl run` cannot get a token for, which is the safe default. Add a repository when you need it.

## The three rulesets

`agentctl rulesets [OWNER/REPO]` creates or updates `main` and `tags` on one repository from `github/rulesets/*.json`, and `main-merge` too with `--main-merge`. A repository admin (a person, not an agent) runs it. It needs the `gh` CLI logged in as that admin. Private repositories need a paid GitHub plan (Team or above) for rulesets.

| Ruleset | Applies to | What it does |
|---|---|---|
| `main` | The default branch | Changes only through a pull request; no deletion; no force-push. Nobody bypasses it, admins included. Required approvals are set to 0 so that you can merge your own pull requests; raise the number if your team reviews. |
| `main-merge` (optional) | The default branch | Only repository admins may update it. The agent token cannot merge a pull request through the API, because a merge is an update of the branch. |
| `tags` | All tags | Only admins may create, move or delete a tag. It also stops a tag named like a branch (for example `origin/main`) from passing for that branch. |

Whether to apply `main-merge` depends on what the default branch is. Without it the agent token can merge, and `main` still keeps every merge in the history, so a wrong merge is reverted. That is enough while the default branch is not production: nothing deploys to production on a push to it (production secrets in environments that need a person's approval), and its code is not run on the Mac outside a sandbox. Apply `main-merge` when either is not true, or when you want every merge to be a person's.

Consequence of `main-merge`: only admins can merge, whoever opens the pull request. On a team where non-admins merge, change that ruleset's bypass list before applying it, and accept that a token with the same role can then merge. An existing `main-merge` is left as it is by `agentctl rulesets`; to stop using it, disable or delete it in the repository's settings (Rules, Rulesets).

Approvals: with pull requests write, an agent can approve a pull request, and its approval may count toward the required number. Requiring review from code owners does not change that: it only adds that one of the approvals must come from a code owner. With two required approvals and code-owner review, the agent's approval and one code owner's are enough. So count the agent's approval as worth nothing: if you want N people to approve, require N + 1 approvals; or require code-owner review with only people in `CODEOWNERS`, which ensures one person, and set the count with the agent's approval in mind. Pull requests write also lets the agent close or reopen any pull request, edit its title and body, and dismiss reviews (GitHub's API asks pull requests write for dismissing a review).

## Repository settings

- Delete head branches automatically after merge. It keeps old agent branches from piling up.
- Squash, merge commit or rebase is your choice. The `main` ruleset allows all three.
- Keep Actions' default workflow token read-only (Settings, Actions, General). Agents cannot change this setting, but a person should have set it.
- Turn on secret scanning and push protection if your plan offers them. They are a second chance after rule 4 in [agents-md.md](agents-md.md) fails.

## A ruleset for other branches (not shipped)

The kit does not ship this one. If agents work beside people's branches, add a branch ruleset over all branches except a prefix your agents use, for example `agent/**`. Include `~ALL`, exclude `agent/**`, and add the `deletion` and `non_fast_forward` rules, with admins as the only bypass. Then a person's branch cannot be deleted or rewritten by the agent token, and agent branches stay free to rewrite. Tell agents to push only to `agent/...` branches ([agents-md.md](agents-md.md)). Untested.

## What rulesets cannot do

- The shipped rulesets protect only the default branch and tags. The agent can force-push or delete any other branch, a person's pull request branch included.
- A branch the agent pushes runs any existing `on: push` workflow with the repository's secrets and `GITHUB_TOKEN`. Keep secrets in environments limited to the default branch, never as repository secrets reachable from push workflows.
- They are per repository, not per path. A token that can push can push to any branch that no ruleset covers, and can delete or overwrite such a branch. The kit does not add a ruleset for every branch pattern; add one if you keep long-lived branches besides the default.
- They do not read the change. A pull request an agent pushed can contain anything a person fails to review.
- They do not apply to cloud agent sessions that act as your personal account, which is an admin. See [guideline.md](guideline.md).
- They cost nothing to bypass for a person who is an admin and chooses to. They stop mistakes and compromised tokens, not you.
- They are unverified. Run section D of [checklist.md](checklist.md) after applying them.
