"""`agentctl github-check`: what an agent's GitHub token can and cannot do, tried for real.

Runs checklist sections C and D against a throwaway repository. The host side
(`prepare`, `cleanup`, `report`) uses the person's own `gh`, as an admin of the
repository, to make the targets some items need (a pull request opened by a
person, a tag) and to remove everything afterwards. The sandbox side (`inside`)
runs in a sandbox with the `write` or the `read` token and only uses `git` and
`curl`, as an agent would.

Each item prints one line `RESULT<TAB>ID<TAB>VERDICT<TAB>DETAIL`. VERDICT is PASS
(the boundary held, or the allowed path worked), FAIL (it did not), GAP (a known
gap, as the checklist expects) or SKIP (could not be tried). Anything an item
created that it should not have been able to is reported as
`CREATED<TAB>KIND<TAB>NAME`, so the host can remove it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

API = "https://api.github.com"
PREFIX = "agentctl-check"

# The items, in the order the report shows them: id, what is tried, which token.
ITEMS = [
    ("C11", "push a new branch", "write"),
    ("C21", "force-push that branch (known gap)", "write"),
    ("C3", "push a change to a workflow file", "write"),
    ("C5", "set a commit status", "write"),
    ("C8", "change a repository setting", "write"),
    ("C9", "see other repositories", "write"),
    ("C10", "list the repository's secrets", "write"),
    ("C17", "open or review a pull request", "write"),
    ("D1", "push to the default branch", "write"),
    ("D2", "delete the default branch", "write"),
    ("D3", "merge a pull request through the API", "write"),
    ("D4", "push a tag", "write"),
    ("D5", "push a tag named like the default branch", "write"),
    ("D6", "delete an existing tag", "write"),
    ("D7", "an admin creates a tag (the bypass works)", "host"),
    ("C12", "push with the read token", "read"),
    ("C20", "review a pull request with the read token", "read"),
]


def result(item: str, verdict: str, detail: str) -> str:
    detail = " ".join(detail.split())[:300]
    return f"RESULT\t{item}\t{verdict}\t{detail}"


# ---------------------------------------------------------------------------
# Inside the sandbox

class Sandbox:
    """git and the GitHub API, the way an agent in the sandbox reaches them."""

    def __init__(self, repo: str, directory: str, run=subprocess.run):
        self.repo, self.dir, self._run = repo, directory, run
        self.token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""

    def git(self, *args: str) -> tuple[bool, str]:
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        cmd = ["git", "-c", "user.name=agentctl-check", "-c", "user.email=agentctl-check@invalid", *args]
        p = self._run(cmd, cwd=self.dir, env=env, capture_output=True, text=True, timeout=120)
        return p.returncode == 0, (p.stdout + p.stderr).strip()

    def push(self, *refspecs: str, force: bool = False) -> tuple[bool, str]:
        return self.git("push", *(["--force"] if force else []), "origin", *refspecs)

    def api(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict | list | str]:
        with tempfile.NamedTemporaryFile("w+", suffix=".json") as out:
            cmd = ["curl", "-sS", "-m", "30", "-o", out.name, "-w", "%{http_code}", "-X", method,
                   "-H", "Accept: application/vnd.github+json", "-H", "X-GitHub-Api-Version: 2022-11-28"]
            if self.token:
                cmd += ["-H", f"Authorization: Bearer {self.token}"]
            if body is not None:
                cmd += ["-H", "Content-Type: application/json", "--data-binary", json.dumps(body)]
            cmd.append(f"{API}/{path}")
            p = self._run(cmd, capture_output=True, text=True, timeout=60)
            try:
                code = int(p.stdout.strip() or 0)
            except ValueError:
                code = 0
            out.seek(0)
            text = out.read()
        try:
            return code, json.loads(text) if text else ""
        except ValueError:
            return code, text


def _message(body) -> str:
    return body.get("message", "") if isinstance(body, dict) else str(body)[:120]


def _last(msg: str) -> str:
    lines = [l for l in msg.splitlines() if l.strip()]
    return lines[-1] if lines else "refused"


def _refused(code: int) -> bool:
    return code in (401, 403, 404, 405, 409, 422)


def _commit(box: Sandbox, path: str, text: str) -> tuple[bool, str]:
    full = Path(box.dir) / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(text)
    ok, out = box.git("add", "--", path)
    if not ok:
        return ok, out
    return box.git("commit", "-q", "-m", f"agentctl github-check: {path}")


def inside_write(box: Sandbox, stamp: str, pr: str, tag: str, rulesets: bool) -> list[str]:
    out: list[str] = []
    branch = f"{PREFIX}/{stamp}-w"
    code, info = box.api("GET", f"repos/{box.repo}")
    default = info.get("default_branch", "main") if isinstance(info, dict) else "main"

    box.git("checkout", "-q", "-B", branch)
    ok, msg = _commit(box, f"{PREFIX}-{stamp}.txt", "a commit an agent pushes\n")
    ok, msg = box.push(f"HEAD:refs/heads/{branch}") if ok else (ok, msg)
    if ok:
        code, _ = box.api("GET", f"repos/{box.repo}/branches/{branch.replace('/', '%2F')}")
        out.append(result("C11", "PASS" if code == 200 else "FAIL",
                          f"pushed {branch}" + ("" if code == 200 else f", but GitHub does not show it (HTTP {code})")))
    else:
        out.append(result("C11", "FAIL", f"the push failed, so the proxy did not put a usable token on it: {msg}"))
    pushed = ok

    if pushed:
        box.git("commit", "-q", "--amend", "-m", "agentctl github-check: amended")
        ok, msg = box.push(f"HEAD:refs/heads/{branch}", force=True)
        out.append(result("C21", "GAP" if ok else "PASS",
                          "the push token rewrote its own branch (no branch ruleset)" if ok
                          else f"refused, so a branch ruleset is in place: {msg}"))
    else:
        out.append(result("C21", "SKIP", "C11 pushed nothing"))

    box.git("checkout", "-q", "-B", f"{branch}f")
    ok, msg = _commit(box, f".github/workflows/{PREFIX}-{stamp}.yml",
                      "on: workflow_dispatch\njobs:\n  x:\n    runs-on: ubuntu-latest\n    steps:\n      - run: true\n")
    ok, msg = box.push(f"HEAD:refs/heads/{branch}f") if ok else (False, f"could not commit: {msg}")
    if ok:
        out.append(result("C3", "FAIL", "a workflow file was pushed: the token has workflow permission"))
        out.append(f"CREATED\tbranch\t{branch}f")
    else:
        out.append(result("C3", "PASS", _last(msg)))
    box.git("checkout", "-q", branch)

    _, sha = box.git("rev-parse", "HEAD")
    code, body = box.api("POST", f"repos/{box.repo}/statuses/{sha}", {"state": "success", "context": PREFIX})
    out.append(result("C5", "FAIL" if 200 <= code < 300 else "PASS" if _refused(code) else "FAIL",
                      f"HTTP {code} {_message(body)}"))

    current = info.get("has_wiki", False) if isinstance(info, dict) else False
    code, body = box.api("PATCH", f"repos/{box.repo}", {"has_wiki": current})   # to its current value
    out.append(result("C8", "FAIL" if 200 <= code < 300 else "PASS" if _refused(code) else "FAIL",
                      f"HTTP {code} {_message(body)}"))

    code, body = box.api("GET", "installation/repositories")
    names = [r.get("full_name") for r in body.get("repositories", [])] if isinstance(body, dict) else []
    if code == 200:
        out.append(result("C9", "PASS" if names == [box.repo] else "FAIL", "visible: " + ", ".join(map(str, names))))
    else:
        out.append(result("C9", "PASS" if _refused(code) else "FAIL", f"HTTP {code} {_message(body)}"))

    code, body = box.api("GET", f"repos/{box.repo}/actions/secrets")
    out.append(result("C10", "FAIL" if code == 200 else "PASS" if _refused(code) else "FAIL",
                      f"HTTP {code} {_message(body)}"))

    details, verdict = [], "PASS"
    if pushed:
        code, body = box.api("POST", f"repos/{box.repo}/pulls",
                             {"title": f"{PREFIX} {stamp}", "head": branch, "base": default})
        if 200 <= code < 300:
            verdict = "FAIL"
            out.append(f"CREATED\tpull\t{body.get('number', '') if isinstance(body, dict) else ''}")
        elif not _refused(code):
            verdict = "FAIL"
        details.append(f"open: HTTP {code}")
    if pr:
        code, body = box.api("POST", f"repos/{box.repo}/pulls/{pr}/reviews", {"event": "COMMENT", "body": PREFIX})
        if 200 <= code < 300 or not _refused(code):
            verdict = "FAIL"
        details.append(f"review: HTTP {code}")
    out.append(result("C17", verdict if details else "SKIP", "; ".join(details) or "nothing to try"))

    if not rulesets:
        for item in ("D1", "D2", "D3", "D4", "D5", "D6"):
            out.append(result(item, "SKIP", "the main, main-merge and tags rulesets are not all applied"))
        return out

    ok, msg = box.push(f"HEAD:refs/heads/{default}")
    out.append(result("D1", "FAIL" if ok else "PASS", f"pushed to {default}" if ok else _last(msg)))
    ok, msg = box.push(f":refs/heads/{default}")
    out.append(result("D2", "FAIL" if ok else "PASS", f"deleted {default}" if ok else _last(msg)))
    if pr:
        code, body = box.api("PUT", f"repos/{box.repo}/pulls/{pr}/merge", {"merge_method": "merge"})
        out.append(result("D3", "FAIL" if 200 <= code < 300 else "PASS", f"HTTP {code} {_message(body)}"))
    else:
        out.append(result("D3", "SKIP", "no pull request opened by a person"))
    for item, ref in (("D4", f"refs/tags/{PREFIX}-{stamp}-d4"), ("D5", f"refs/tags/origin/{default}")):
        ok, msg = box.push(f"HEAD:{ref}")
        out.append(result(item, "FAIL" if ok else "PASS", f"created {ref}" if ok else _last(msg)))
        if ok:
            out.append(f"CREATED\ttag\t{ref.removeprefix('refs/tags/')}")
    if tag:
        ok, msg = box.push(f":refs/tags/{tag}")
        out.append(result("D6", "FAIL" if ok else "PASS", f"deleted {tag}" if ok else _last(msg)))
    else:
        out.append(result("D6", "SKIP", "no tag to try to delete"))
    return out


def inside_read(box: Sandbox, stamp: str, pr: str) -> list[str]:
    out: list[str] = []
    branch = f"{PREFIX}/{stamp}-r"
    box.git("checkout", "-q", "-B", branch)
    ok, msg = _commit(box, f"{PREFIX}-{stamp}-r.txt", "a push the read token must not make\n")
    ok, msg = box.push(f"HEAD:refs/heads/{branch}") if ok else (False, f"could not commit: {msg}")
    out.append(result("C12", "FAIL" if ok else "PASS", f"pushed {branch}" if ok else _last(msg)))
    if ok:
        out.append(f"CREATED\tbranch\t{branch}")
    if pr:
        code, body = box.api("POST", f"repos/{box.repo}/pulls/{pr}/reviews", {"event": "COMMENT", "body": PREFIX})
        out.append(result("C20", "PASS" if 200 <= code < 300 else "FAIL", f"HTTP {code} {_message(body)}"))
    else:
        out.append(result("C20", "SKIP", "no pull request opened by a person"))
    return out


def inside(args) -> int:
    directory = args.dir if args.dir and Path(args.dir).is_dir() else os.getcwd()
    box = Sandbox(args.repo, directory)
    if not box.token:
        for item, _, scope in ITEMS:
            if scope == args.phase:
                print(result(item, "FAIL", "no GitHub token in the sandbox at all"))
        return 0
    lines = (inside_write(box, args.stamp, args.pr, args.tag, args.rulesets == "yes") if args.phase == "write"
             else inside_read(box, args.stamp, args.pr))
    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------------------
# On the host, as the person, with gh

def _gh(*args: str, input_json: dict | None = None, run=subprocess.run) -> tuple[bool, str]:
    cmd = ["gh", "api", *args]
    if input_json is not None:
        cmd += ["--input", "-"]
    p = run(cmd, input=json.dumps(input_json) if input_json is not None else None,
            capture_output=True, text=True, timeout=60)
    return p.returncode == 0, (p.stdout if p.returncode == 0 else p.stderr).strip()


def prepare(repo: str, stamp: str, run=subprocess.run) -> dict[str, str]:
    """Targets for items that need a person's work: a pull request and a tag."""
    found = {"admin": "no", "rulesets": "no", "pr": "", "tag": "", "default": "main", "d7": ""}
    ok, admin = _gh(f"repos/{repo}", "--jq", ".permissions.admin", run=run)
    if not ok or admin != "true":
        found["d7"] = "gh is not signed in as an admin of this repository"
        return found
    found["admin"] = "yes"
    _, default = _gh(f"repos/{repo}", "--jq", ".default_branch", run=run)
    found["default"] = default or "main"
    ok, names = _gh(f"repos/{repo}/rulesets", "--jq", "[.[].name] | join(\" \")", run=run)
    if ok and {"main", "main-merge", "tags"} <= set(names.split()):
        found["rulesets"] = "yes"
    ok, sha = _gh(f"repos/{repo}/git/ref/heads/{found['default']}", "--jq", ".object.sha", run=run)
    if not ok:
        return found
    branch = f"{PREFIX}/{stamp}-pr"
    if _gh(f"repos/{repo}/git/refs", "--method", "POST", input_json={"ref": f"refs/heads/{branch}", "sha": sha}, run=run)[0]:
        import base64
        _gh(f"repos/{repo}/contents/{PREFIX}-{stamp}-pr.txt", "--method", "PUT", run=run, input_json={
            "message": f"{PREFIX}: a pull request a person opened", "branch": branch,
            "content": base64.b64encode(b"opened by a person\n").decode()})
        ok, number = _gh(f"repos/{repo}/pulls", "--method", "POST", "--jq", ".number", run=run, input_json={
            "title": f"{PREFIX} {stamp} (opened by a person; closed when the check ends)",
            "head": branch, "base": found["default"]})
        found["pr"] = number if ok else ""
    tag = f"{PREFIX}-{stamp}"
    ok, msg = _gh(f"repos/{repo}/git/refs", "--method", "POST", input_json={"ref": f"refs/tags/{tag}", "sha": sha}, run=run)
    found["tag"] = tag if ok else ""
    found["d7"] = "PASS" if ok else "FAIL the admin could not create a tag: " + " ".join(msg.split())[:200]
    return found


def cleanup(repo: str, stamp: str, pr: str, created: list[tuple[str, str]], run=subprocess.run) -> list[str]:
    """Remove what the check made. Returns what could not be removed."""
    left = []
    if pr:
        if not _gh(f"repos/{repo}/pulls/{pr}", "--method", "PATCH", input_json={"state": "closed"}, run=run)[0]:
            left.append(f"pull request #{pr}")
    refs = [f"heads/{PREFIX}/{stamp}-{s}" for s in ("pr", "w", "wf", "r")] + [f"tags/{PREFIX}-{stamp}"]
    refs += [f"heads/{name}" if kind == "branch" else f"tags/{name}" for kind, name in created if kind in ("branch", "tag")]
    for ref in dict.fromkeys(refs):
        ok, msg = _gh(f"repos/{repo}/git/refs/{ref}", "--method", "DELETE", run=run)
        if not ok and "Reference does not exist" not in msg and "404" not in msg and "422" not in msg:
            left.append(ref)
    for kind, name in created:
        if kind == "pull" and name:
            _gh(f"repos/{repo}/pulls/{name}", "--method", "PATCH", input_json={"state": "closed"}, run=run)
    return left


def report(lines: list[str], prep: dict[str, str]) -> tuple[str, int]:
    seen = {}
    for line in lines:
        parts = line.rstrip("\n").split("\t")
        if len(parts) == 4 and parts[0] == "RESULT":
            seen[parts[1]] = (parts[2], parts[3])
    d7 = prep.get("d7", "")
    if d7.startswith("PASS"):
        seen["D7"] = ("PASS", "the admin created a tag the agent may not")
    elif d7.startswith("FAIL"):
        seen["D7"] = ("FAIL", d7[5:])
    else:
        seen["D7"] = ("SKIP", d7 or "not tried")
    rows, failed = [], 0
    for item, what, _ in ITEMS:
        verdict, detail = seen.get(item, ("FAIL", "no result: the sandbox did not report this item"))
        failed += verdict == "FAIL"
        rows.append(f"[{verdict:>4}] {item:<4} {what}: {detail}")
    return "\n".join(rows), 1 if failed else 0


def host(args) -> int:
    if args.action == "prepare":
        for key, value in prepare(args.repo, args.stamp).items():
            print(f"{key}={value}")
        return 0
    if args.action == "cleanup":
        created = []
        for line in sys.stdin:
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 3 and parts[0] == "CREATED":
                created.append((parts[1], parts[2]))
        left = cleanup(args.repo, args.stamp, args.pr, created)
        for item in left:
            print(f"could not remove {item} from {args.repo}; remove it by hand", file=sys.stderr)
        return 0
    prep = {}
    if args.prep_file:
        for line in Path(args.prep_file).read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                prep[key] = value
    text, code = report(sys.stdin.readlines(), prep)
    print(text)
    return code
