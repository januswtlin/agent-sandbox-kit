"""What a sandbox is allowed to hold. Least privilege, enforced outside the agent.

Two dimensions:

  token    what the sandbox's GitHub token may do. Enforced by GitHub: an App
           installation token is minted with a subset of the App's permissions,
           for one repository, for one hour. One set for every run: push
           branches, open and comment on pull requests, comment and label on
           issues. A second, narrower set protected little (it could still open
           pull requests), and what stops a merge or a tag change is the
           rulesets, not the token.
  network  which hosts the sandbox may reach, chosen per run.
             base   source control and the model providers (sandbox/allowlist.txt)
             build  base plus the package registries (sandbox/allowlist-build.txt)

These are constants in the installed kit on purpose: nothing in a repository an
agent works in can widen them.

What this cannot express: GitHub permissions are per repository, not per path,
and as far as the token goes it can approve a pull request and merge one through
the API. Stopping that is GitHub's job: see docs/suggestions/github.md
(rulesets, code-owner review).
"""

from __future__ import annotations

TOKEN_PERMISSIONS = {"contents": "write", "pull_requests": "write", "issues": "write"}

NETWORKS = ("base", "build")
