"""What a sandbox is allowed to hold. Least privilege, enforced outside the agent.

Two dimensions, chosen per run:

  token    what the sandbox's GitHub token may do. Enforced by GitHub: an App
           installation token is minted with a subset of the App's permissions,
           for one repository, for one hour.
             write  push branches; comment and label on issues. Cannot open,
                    review or merge a pull request: a person opens it.
             read   read the repository; comment and label on issues; review a
                    pull request. Cannot push.
  network  which hosts the sandbox may reach.
             base   source control and the model providers (sandbox/allowlist.txt)
             build  base plus the package registries (sandbox/allowlist-build.txt)

These are constants in the installed kit on purpose: nothing in a repository an
agent works in can widen them.

What this cannot express: GitHub permissions are per repository, not per path,
and a token that can push can also merge a pull request through the API. Stopping
that is GitHub's job: see docs/suggestions/github.md (rulesets).
"""

from __future__ import annotations

TOKEN_PERMISSIONS = {
    "write": {"contents": "write", "pull_requests": "read", "issues": "write"},
    "read": {"contents": "read", "pull_requests": "write", "issues": "write"},
}

NETWORKS = ("base", "build")
