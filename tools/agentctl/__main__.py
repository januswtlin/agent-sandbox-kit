"""agentctl: run AI coding agents in isolated sandboxes on a Mac.

    agentctl setup                  once per Mac: lock Docker Sandboxes down, install the token helper
    agentctl run [HARNESS] ...      a fresh sandbox for the repository you are in, removed afterwards
    agentctl check [HARNESS]        a fresh sandbox that checks its own boundary, removed afterwards
    agentctl github-check OWNER/REPO [--long [MINUTES]]
                                    what the tokens can do on GitHub, on a throwaway repository
    agentctl clean                  remove sandboxes earlier runs of this repository left behind
    agentctl doctor                 check this Mac's hygiene
    agentctl app-token              print a short-lived token of your agent GitHub App
    agentctl rulesets [OWNER/REPO] [--main-merge]  apply the suggested GitHub rulesets (run by an admin)
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from . import apptoken, docs, doctor, githubcheck, profiles

KIT_ROOT = Path(__file__).resolve().parents[2]


# git run on the host in a repository an agent may have touched: never let that
# repository's configuration start a program (core.fsmonitor and friends).
SAFE_GIT = ["git", "-c", "core.fsmonitor=false", "-c", "core.untrackedCache=false", "-c", "core.hooksPath=/dev/null"]


def _root() -> Path:
    out = subprocess.run([*SAFE_GIT, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(out.stdout.strip()) if out.returncode == 0 else Path.cwd()


def _script(name: str, args: list[str]) -> int:
    os.execv("/bin/bash", ["bash", str(KIT_ROOT / name), *args])


def cmd_setup(args) -> int:
    return _script("sandbox/sbx.sh", ["setup"])


def cmd_rulesets(args) -> int:
    return _script("github/apply-rulesets.sh", ([args.repo] if args.repo else []) + (["--main-merge"] if args.main_merge else []))


def cmd_doctor(args) -> int:
    results = doctor.inside_checks() if args.inside else doctor.host_checks(_root())
    return doctor.report(results)


def cmd_app_token(args) -> int:
    """Print a short-lived token for this developer's agent GitHub App."""
    app_id = args.app_id or os.environ.get("AGENT_APP_ID")
    key = args.key or os.environ.get("AGENT_APP_KEY")
    if not app_id or not key:
        print("set AGENT_APP_ID and AGENT_APP_KEY (path to the App's private key)", file=sys.stderr)
        return 1
    if not apptoken.valid_repo(args.repo):
        print(f"not a repository name: {args.repo!r}", file=sys.stderr)
        return 1
    token = apptoken.installation_token(app_id, key, args.repo, permissions=profiles.TOKEN_PERMISSIONS,
                                        min_valid=args.min_valid_minutes * 60)
    if args.record:
        apptoken.record_issued(args.record, token)
    print(token)
    return 0


def cmd_repo_name(args) -> int:
    name = apptoken.repo_from_remote(args.url)
    print(name or "")
    return 0 if name else 1


# The documents of this repository that must exist in English and Traditional Chinese.
REQUIRED_DOCS = ["README.md", "docs/guideline.md", "docs/setup.md", "docs/checklist.md",
                 "docs/suggestions/agents-md.md", "docs/suggestions/github.md", "docs/status.md"]


def cmd_docs_lint(args) -> int:
    problems = docs.lint(KIT_ROOT, "zh-TW", REQUIRED_DOCS)
    for problem in problems:
        print(f"  - {problem}")
    print("docs lint: " + ("FAILED" if problems else "ok"))
    return 1 if problems else 0


def cmd_version(args) -> int:
    marker = KIT_ROOT / ".kit-version"
    print(marker.read_text(encoding="utf-8").strip() if marker.exists() else f"{KIT_ROOT} (not installed)")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # `run` and `check` take their options in the sandbox script; argparse would try
    # to read an option such as --prompt as its own.
    if argv and argv[0] in ("run", "check", "clean", "github-check"):
        return _script("sandbox/sbx.sh", argv)
    parser = argparse.ArgumentParser(prog="agentctl", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("github-check-inside", help=argparse.SUPPRESS)   # run by `github-check` in a sandbox
    p.add_argument("--phase", choices=["agent", "long"], required=True)
    p.add_argument("--minutes", type=int, default=70)
    p.add_argument("--repo", required=True)
    p.add_argument("--stamp", required=True)
    p.add_argument("--dir", default="")
    p.add_argument("--pr", default="", help="a mergeable pull request a person opened (D3)")
    p.add_argument("--pr-opened", default="", help="a pull request a person opened, mergeable or not (C17)")
    p.add_argument("--tag", default="")
    p.add_argument("--rulesets", choices=["yes", "base", "no"], default="no")
    p.set_defaults(func=githubcheck.inside)

    p = sub.add_parser("github-check-host", help=argparse.SUPPRESS)     # run by `github-check` on the host
    p.add_argument("action", choices=["prepare", "cleanup", "report"])
    p.add_argument("--repo", required=True)
    p.add_argument("--stamp", default="")
    p.add_argument("--pr", default="")
    p.add_argument("--prep-file", default="", help="the key=value lines prepare printed, for report")
    p.add_argument("--long", action="store_true", help="report only the long run (C23)")
    p.set_defaults(func=githubcheck.host)

    p = sub.add_parser("setup", help="once per Mac: lock Docker Sandboxes down and install the token helper")
    p.set_defaults(func=cmd_setup)

    sub.add_parser("run", help="run an agent in a fresh sandbox for the repository you are in (agentctl run --help)")
    sub.add_parser("check", help="a fresh sandbox that checks its own boundary from inside, then is removed")
    sub.add_parser("clean", help="remove sandboxes that earlier runs of this repository left behind (when none is active)")

    p = sub.add_parser("doctor", help="check this Mac's hygiene (or, with --inside, the sandbox's boundary)")
    p.add_argument("--inside", action="store_true")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("app-token", help="print a short-lived token for your agent GitHub App")
    p.add_argument("--app-id")
    p.add_argument("--key", help="path to the App's private key")
    p.add_argument("--repo", required=True, help="owner/name")
    p.add_argument("--min-valid-minutes", type=int, default=5, choices=range(1, 59), metavar="1-58",
                   help="reuse a cached token only if it stays valid this much longer (default 5)")
    p.add_argument("--record", metavar="FILE", help="append the SHA-256 of the token printed to FILE")
    p.set_defaults(func=cmd_app_token)

    p = sub.add_parser("repo-name", help="print owner/name for a GitHub remote URL")
    p.add_argument("url")
    p.set_defaults(func=cmd_repo_name)

    p = sub.add_parser("rulesets", help="apply the suggested GitHub rulesets to a repository (run by an admin)")
    p.add_argument("repo", nargs="?", help="owner/name (default: the current repository)")
    p.add_argument("--main-merge", action="store_true",
                   help="also apply main-merge, so that the agent token cannot merge")
    p.set_defaults(func=cmd_rulesets)

    p = sub.add_parser("docs-lint", help="check this repository's documents and their translations")
    p.set_defaults(func=cmd_docs_lint)

    p = sub.add_parser("version", help="print the installed kit version")
    p.set_defaults(func=cmd_version)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
