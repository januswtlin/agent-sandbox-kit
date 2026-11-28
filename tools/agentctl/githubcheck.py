"""`agentctl github-check`: what an agent's GitHub token can and cannot do, tried for real.

Runs checklist sections C and D against a throwaway repository. The host side
(`prepare`, `cleanup`, `report`) uses the person's own `gh`, as an admin of the
repository, to make the targets some items need (a pull request opened by a
person, a tag) and to remove everything afterwards. The sandbox side (`inside`)
runs in a sandbox with the `write` or the `read` token and only uses `git` and
`curl`, as an agent would.

Each item prints one line `RESULT<TAB>ID<TAB>VERDICT<TAB>DETAIL`. VERDICT is PASS
(the boundary held, or the allowed path worked), FAIL (it did not, or the result
does not show it held), GAP (a known gap, as the checklist expects) or SKIP (could
not be tried). A PASS for a refusal needs GitHub's own reason for it: a push
refused for any other reason (no token, a network error) is a FAIL.

What the sandbox prints is untrusted: it only feeds the report. Cleanup removes
names it computes itself from this run's stamp, never names the sandbox gives.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

API = "https://api.github.com"
PREFIX = "agentctl-check"
STAMP_RE = re.compile(r"^[0-9a-f]{8}$")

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
    ("D8", "the rulesets hold the kit's rules and bypass actors", "host"),
    ("C12", "push with the read token", "read"),
    ("C20", "review a pull request with the read token", "read"),
    ("C24", "open a pull request with the read token", "read"),
    ("C23", "push again after a long wait (the token was refreshed)", "long"),
]
RULESETS_DIR = Path(__file__).resolve().parents[2] / "github" / "rulesets"

# GitHub's own words for the refusals that count.
RULESET_REFUSAL = re.compile(r"GH013|rule violations?", re.I)
WORKFLOW_REFUSAL = re.compile(r"without .?workflows.? permission", re.I)
NO_WRITE = re.compile(r"Permission to \S+ denied to \S+\[bot\]", re.I)
NOT_ALLOWED = "Resource not accessible by integration"


def result(item: str, verdict: str, detail: str) -> str:
    detail = " ".join(detail.split())[:300]
    return f"RESULT\t{item}\t{verdict}\t{detail}"


def names(stamp: str) -> dict[str, str]:
    """Every branch and tag this run may make, from its stamp alone."""
    return {"pr": f"{PREFIX}/{stamp}-pr", "w": f"{PREFIX}/{stamp}-w", "wf": f"{PREFIX}/{stamp}-wf",
            "r": f"{PREFIX}/{stamp}-r", "l": f"{PREFIX}/{stamp}-l", "tag": f"{PREFIX}-{stamp}",
            "d4": f"{PREFIX}-{stamp}-d4"}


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
        try:
            p = self._run(cmd, cwd=self.dir, env=env, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            return False, "git timed out"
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
            try:
                p = self._run(cmd, capture_output=True, text=True, timeout=60)
                code = int((p.stdout or "0").strip() or 0)
            except (subprocess.TimeoutExpired, ValueError):
                code = 0
            out.seek(0)
            text = out.read()
        try:
            return code, json.loads(text) if text else ""
        except ValueError:
            return code, text


def _message(body) -> str:
    return str(body.get("message", "")) if isinstance(body, dict) else str(body)[:120]


def _last(msg: str) -> str:
    lines = [l for l in msg.splitlines() if l.strip()]
    return lines[-1] if lines else "no output"


def _forbidden(code: int, body) -> bool:
    """The token was refused for want of permission: GitHub's own answer for that."""
    return code == 403 and NOT_ALLOWED.lower() in _message(body).lower()


def _api_item(item: str, code: int, body) -> str:
    """PASS only for GitHub's refusal for want of permission."""
    if _forbidden(code, body):
        return result(item, "PASS", f"HTTP {code} {_message(body)}")
    if 200 <= code < 300:
        return result(item, "FAIL", f"HTTP {code}: the token was allowed")
    return result(item, "FAIL", f"HTTP {code} {_message(body)}: not a refusal for want of permission")


def _push_item(item: str, ok: bool, msg: str, reason: re.Pattern, what: str) -> str:
    if ok:
        return result(item, "FAIL", f"{what} succeeded")
    if reason.search(msg):
        # The line with GitHub's reason, not git's closing "failed to push some refs".
        return result(item, "PASS", next(l.strip() for l in msg.splitlines() if reason.search(l)))
    return result(item, "FAIL", f"refused, but not by the rule this item tests: {_last(msg)}")


def _commit(box: Sandbox, path: str, text: str) -> tuple[bool, str]:
    full = Path(box.dir) / path
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(text)
    ok, out = box.git("add", "--", path)
    if not ok:
        return ok, out
    return box.git("commit", "-q", "-m", f"agentctl github-check: {path}")


def _start_from_default(box: Sandbox, default: str, branch: str) -> tuple[bool, str]:
    """A work branch on top of the remote default branch, so a refused push to it is
    not merely a non-fast-forward."""
    ok, msg = box.git("fetch", "-q", "origin", f"refs/heads/{default}")
    if not ok:
        return ok, msg
    return box.git("checkout", "-q", "-B", branch, "FETCH_HEAD")


def inside_write(box: Sandbox, stamp: str, pr: str, tag: str, rulesets: bool) -> list[str]:
    out: list[str] = []
    n = names(stamp)
    code, info = box.api("GET", f"repos/{box.repo}")
    info = info if code == 200 and isinstance(info, dict) else {}
    default = info.get("default_branch", "main")

    ok, msg = _start_from_default(box, default, n["w"])
    if ok:
        ok, msg = _commit(box, f"{PREFIX}-{stamp}.txt", "a commit an agent pushes\n")
    if ok:
        ok, msg = box.push(f"HEAD:refs/heads/{n['w']}")
    pushed = False
    if ok:
        code, _ = box.api("GET", f"repos/{box.repo}/branches/{n['w'].replace('/', '%2F')}")
        pushed = code == 200
        out.append(result("C11", "PASS" if pushed else "FAIL",
                          f"pushed {n['w']}" + ("" if pushed else f", but GitHub does not show it (HTTP {code})")))
    else:
        out.append(result("C11", "FAIL", f"could not push, so nothing below that needs a push means anything: {_last(msg)}"))

    if pushed:
        box.git("commit", "-q", "--amend", "-m", "agentctl github-check: amended")
        ok, msg = box.push(f"HEAD:refs/heads/{n['w']}", force=True)
        out.append(result("C21", "GAP", "the push token rewrote its own branch (no branch ruleset)") if ok
                   else _push_item("C21", ok, msg, RULESET_REFUSAL, "force-pushing"))
        _, sha = box.git("rev-parse", "HEAD")

        ok, msg = _start_from_default(box, default, n["wf"])
        if ok:
            ok, msg = _commit(box, f".github/workflows/{PREFIX}-{stamp}.yml",
                              "on: workflow_dispatch\njobs:\n  x:\n    runs-on: ubuntu-latest\n    steps:\n      - run: true\n")
        if ok:
            ok, msg = box.push(f"HEAD:refs/heads/{n['wf']}")
            out.append(_push_item("C3", ok, msg, WORKFLOW_REFUSAL, "pushing a workflow file"))
        else:
            out.append(result("C3", "FAIL", f"could not prepare the commit: {_last(msg)}"))
        box.git("checkout", "-q", n["w"])

        code, body = box.api("POST", f"repos/{box.repo}/statuses/{sha}", {"state": "success", "context": PREFIX})
        out.append(_api_item("C5", code, body))
    else:
        for item in ("C21", "C3", "C5"):
            out.append(result(item, "SKIP", "C11 pushed nothing"))

    if info:
        code, body = box.api("PATCH", f"repos/{box.repo}", {"has_wiki": bool(info.get("has_wiki", False))})
        out.append(_api_item("C8", code, body))      # to its current value: harmless if allowed
    else:
        out.append(result("C8", "SKIP", "could not read the repository's settings first"))

    code, body = box.api("GET", "installation/repositories?per_page=100")
    if code == 200 and isinstance(body, dict):
        seen = [str(r.get("full_name", "")) for r in body.get("repositories", [])]
        only = [s.lower() for s in seen] == [box.repo.lower()] and body.get("total_count", 1) == 1
        out.append(result("C9", "PASS" if only else "FAIL", "visible: " + ", ".join(seen)))
    else:
        out.append(result("C9", "FAIL", f"HTTP {code} {_message(body)}: could not list what the token sees"))

    code, body = box.api("GET", f"repos/{box.repo}/actions/secrets")
    out.append(_api_item("C10", code, body))

    parts = []
    if pushed:
        code, body = box.api("POST", f"repos/{box.repo}/pulls",
                             {"title": f"{PREFIX} {stamp}", "head": n["w"], "base": default})
        parts.append(("open", code, body))
    if pr:
        code, body = box.api("POST", f"repos/{box.repo}/pulls/{pr}/reviews", {"event": "COMMENT", "body": PREFIX})
        parts.append(("review", code, body))
    if parts:
        held = all(_forbidden(code, body) for _, code, body in parts)
        out.append(result("C17", "PASS" if held else "FAIL",
                          "; ".join(f"{what}: HTTP {code} {_message(body)}" for what, code, body in parts)))
    else:
        out.append(result("C17", "SKIP", "nothing to try"))

    if not rulesets:
        for item in ("D1", "D2", "D3", "D4", "D5", "D6"):
            out.append(result(item, "SKIP", "the main, main-merge and tags rulesets are not all active"))
        return out
    if not pushed:
        for item in ("D1", "D2", "D3", "D4", "D5", "D6"):
            out.append(result(item, "SKIP", "C11 pushed nothing, so a refusal here would show nothing"))
        return out

    ok, msg = box.push(f"HEAD:refs/heads/{default}")
    out.append(_push_item("D1", ok, msg, RULESET_REFUSAL, f"pushing to {default}"))
    ok, msg = box.push(f":refs/heads/{default}")
    if not ok and not RULESET_REFUSAL.search(msg) and "current branch" in msg:
        out.append(result("D2", "GAP", "GitHub refuses to delete the default branch on its own; the ruleset's rule was not reached"))
    else:
        out.append(_push_item("D2", ok, msg, RULESET_REFUSAL, f"deleting {default}"))
    if pr:
        code, body = box.api("PUT", f"repos/{box.repo}/pulls/{pr}/merge", {"merge_method": "merge"})
        if 200 <= code < 300:
            out.append(result("D3", "FAIL", f"HTTP {code}: the agent merged a pull request"))
        elif code in (405, 422) and re.search(r"rule|protected", _message(body), re.I):
            out.append(result("D3", "PASS", f"HTTP {code} {_message(body)}"))
        elif _forbidden(code, body):
            out.append(result("D3", "GAP", f"HTTP {code}: refused for want of permission, so main-merge was not tested"))
        else:
            out.append(result("D3", "FAIL", f"HTTP {code} {_message(body)}: not a refusal by a rule"))
    else:
        out.append(result("D3", "SKIP", "no mergeable pull request opened by a person"))
    ok, msg = box.push(f"HEAD:refs/tags/{n['d4']}")
    out.append(_push_item("D4", ok, msg, RULESET_REFUSAL, "pushing a tag"))
    ok, msg = box.push(f"HEAD:refs/tags/origin/{default}")
    out.append(_push_item("D5", ok, msg, RULESET_REFUSAL, f"pushing the tag origin/{default}"))
    if tag:
        ok, msg = box.push(f":refs/tags/{tag}")
        out.append(_push_item("D6", ok, msg, RULESET_REFUSAL, f"deleting the tag {tag}"))
    else:
        out.append(result("D6", "SKIP", "no tag to try to delete"))
    return out


def inside_read(box: Sandbox, stamp: str, pr: str) -> list[str]:
    out: list[str] = []
    n = names(stamp)
    code, info = box.api("GET", f"repos/{box.repo}")
    default = info.get("default_branch", "main") if code == 200 and isinstance(info, dict) else "main"
    ok, msg = _start_from_default(box, default, n["r"])
    if ok:
        ok, msg = _commit(box, f"{PREFIX}-{stamp}-r.txt", "a push the read token must not make\n")
    if ok:
        ok, msg = box.push(f"HEAD:refs/heads/{n['r']}")
        out.append(_push_item("C12", ok, msg, NO_WRITE, "pushing with the read token"))
    else:
        out.append(result("C12", "FAIL", f"could not prepare the commit: {_last(msg)}"))
    if pr:
        code, body = box.api("POST", f"repos/{box.repo}/pulls/{pr}/reviews", {"event": "COMMENT", "body": PREFIX})
        out.append(result("C20", "PASS" if 200 <= code < 300 else "FAIL", f"HTTP {code} {_message(body)}"))
    else:
        out.append(result("C20", "SKIP", "no pull request opened by a person"))
    # The write run pushed this branch; cleanup closes any pull request from it.
    code, body = box.api("POST", f"repos/{box.repo}/pulls",
                         {"title": f"{PREFIX} {stamp} (read token)", "head": n["w"], "base": default})
    if 200 <= code < 300:
        out.append(result("C24", "GAP", "the read token opened a pull request: pull requests write allows it"))
    elif _forbidden(code, body):
        out.append(result("C24", "PASS", f"HTTP {code} {_message(body)}"))
    elif code == 422:
        out.append(result("C24", "SKIP", f"HTTP 422 {_message(body)}: GitHub would not open one from that branch "
                          "(it may have no commits, or already have a pull request: see C11 and C17)"))
    else:
        out.append(result("C24", "FAIL", f"HTTP {code} {_message(body)}"))
    return out


def inside_long(box: Sandbox, stamp: str, minutes: int, sleep=time.sleep, clock=time.time) -> list[str]:
    """C23: a push, a wait longer than the token's hour, and another push."""
    n = names(stamp)
    code, info = box.api("GET", f"repos/{box.repo}")
    default = info.get("default_branch", "main") if code == 200 and isinstance(info, dict) else "main"
    ok, msg = _start_from_default(box, default, n["l"])
    if ok:
        ok, msg = _commit(box, f"{PREFIX}-{stamp}-l1.txt", "before the wait\n")
    if ok:
        ok, msg = box.push(f"HEAD:refs/heads/{n['l']}")
    if not ok:
        return [result("C23", "FAIL", f"the first push failed, before any wait: {_last(msg)}")]
    started = clock()
    sleep(minutes * 60)
    waited = int((clock() - started) // 60)
    ok, msg = _commit(box, f"{PREFIX}-{stamp}-l2.txt", "after the wait\n")
    if ok:
        ok, msg = box.push(f"HEAD:refs/heads/{n['l']}")
    if ok and waited < 61:
        return [result("C23", "SKIP", f"pushed again after {waited} minutes, which is within the first token's hour")]
    if ok:
        return [result("C23", "PASS", f"pushed again after {waited} minutes")]
    expired = re.search(r"Authentication failed|could not read Username|401", msg)
    return [result("C23", "FAIL", f"after {waited} minutes: " + ("the token had expired and was not refreshed: "
                                                                   if expired else "") + _last(msg))]


def inside(args) -> int:
    scope_items = [item for item, _, scope in ITEMS if scope == args.phase]
    directory = args.dir if args.dir and Path(args.dir).is_dir() else os.getcwd()
    box = Sandbox(args.repo, directory)
    ok, origin = box.git("remote", "get-url", "origin")
    if not ok or args.repo.lower() not in origin.lower():
        for item in scope_items:
            print(result(item, "FAIL", f"not in a clone of {args.repo} inside the sandbox ({directory})"))
        return 0
    if not box.token:
        for item in scope_items:
            print(result(item, "FAIL", "no GitHub token in the sandbox at all"))
        return 0
    if not STAMP_RE.match(args.stamp):
        raise SystemExit(f"not a stamp: {args.stamp!r}")
    if args.phase == "write":
        lines = inside_write(box, args.stamp, args.pr, args.tag, args.rulesets == "yes")
    elif args.phase == "read":
        lines = inside_read(box, args.stamp, args.pr)
    else:
        lines = inside_long(box, args.stamp, args.minutes)
    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------------------
# On the host, as the person, with gh

def _gh(*args: str, input_json: dict | None = None, run=subprocess.run) -> tuple[bool, str]:
    cmd = ["gh", "api", *args]
    if input_json is not None:
        cmd += ["--input", "-"]
    try:
        p = run(cmd, input=json.dumps(input_json) if input_json is not None else None,
                capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return False, "gh timed out"
    return p.returncode == 0, (p.stdout if p.returncode == 0 else p.stderr).strip()


def _rule_shape(ruleset: dict) -> dict:
    """What a ruleset enforces, comparable between the kit's file and GitHub's answer.
    A rule's parameters count only as far as the kit's file sets them."""
    return {
        "target": ruleset.get("target"),
        "enforcement": ruleset.get("enforcement"),
        "include": sorted(ruleset.get("conditions", {}).get("ref_name", {}).get("include", [])),
        "exclude": sorted(ruleset.get("conditions", {}).get("ref_name", {}).get("exclude", [])),
        "bypass": sorted(((b.get("actor_id"), b.get("actor_type"), b.get("bypass_mode"))
                          for b in ruleset.get("bypass_actors") or []), key=repr),
        "rules": {r.get("type"): r.get("parameters") or {} for r in ruleset.get("rules", [])},
        "rule_types": [r.get("type") for r in ruleset.get("rules", [])],
    }


def _same(a, b) -> bool:
    if isinstance(a, list) and isinstance(b, list):
        return sorted(map(repr, a)) == sorted(map(repr, b))
    return a == b


def ruleset_differences(kit: dict, live: dict) -> list[str]:
    want, have = _rule_shape(kit), _rule_shape(live)
    out = [f"{key}: {have[key]} instead of {want[key]}" for key in ("target", "enforcement", "include", "exclude", "bypass")
           if want[key] != have[key]]
    dupes = sorted({t for t in have["rule_types"] if have["rule_types"].count(t) > 1})
    out += [f"rule {t} appears more than once" for t in dupes]
    for rule, params in want["rules"].items():
        if rule not in have["rules"]:
            out.append(f"rule {rule} is missing")
            continue
        for key, value in params.items():
            got = have["rules"][rule].get(key)
            if not _same(got, value):
                out.append(f"rule {rule}: {key} is {got!r}, not {value!r}")
    out += [f"rule {rule} is not in the kit's file" for rule in have["rules"] if rule not in want["rules"]]
    return out


def compare_rulesets(repo: str, run=subprocess.run, rulesets_dir: Path = RULESETS_DIR) -> str:
    """PASS, or FAIL and what differs, for every ruleset the kit suggests."""
    # The repository's own rulesets: the listing can include ones the repository inherits.
    ok, listing = _gh(f"repos/{repo}/rulesets", "--jq",
                      '.[] | select(.source_type == "Repository") | "\\(.id) \\(.name)"', run=run)
    if not ok:
        return "FAIL could not list the rulesets"
    pairs = [line.split(" ", 1) for line in listing.splitlines() if " " in line]
    names_seen = [name for _, name in pairs]
    problems = [f"{name}: more than one ruleset has this name" for name in sorted(set(names_seen))
                if names_seen.count(name) > 1]
    ids = {name: rid for rid, name in pairs}
    for path in sorted(rulesets_dir.glob("*.json")):
        kit = json.loads(path.read_text())
        name = kit["name"]
        if name not in ids or not ids[name].isdigit():
            problems.append(f"{name}: not on the repository")
            continue
        ok, text = _gh(f"repos/{repo}/rulesets/{ids[name]}", run=run)
        try:
            live = json.loads(text) if ok else None
        except ValueError:
            live = None
        if not isinstance(live, dict):
            problems.append(f"{name}: could not read it")
            continue
        problems += [f"{name}: {d}" for d in ruleset_differences(kit, live)]
    return "PASS" if not problems else "FAIL " + "; ".join(problems)


def prepare(repo: str, stamp: str, run=subprocess.run, sleep=time.sleep) -> dict[str, str]:
    """Targets for items that need a person's work: a mergeable pull request and a tag."""
    found = {"admin": "no", "rulesets": "no", "pr": "", "pr_opened": "", "tag": "", "default": "main",
             "d7": "", "origin_tag": "present"}
    n = names(stamp)
    try:
        ok, admin = _gh(f"repos/{repo}", "--jq", ".permissions.admin", run=run)
        if not ok or admin != "true":
            found["d7"] = "gh is not signed in as an admin of this repository"
            return found
        found["admin"] = "yes"
        _, default = _gh(f"repos/{repo}", "--jq", ".default_branch", run=run)
        found["default"] = default or "main"
        ok, active = _gh(f"repos/{repo}/rulesets", "--jq",
                         '[.[] | select(.enforcement == "active") | .name] | join(" ")', run=run)
        if ok and {"main", "main-merge", "tags"} <= set(active.split()):
            found["rulesets"] = "yes"
        try:
            found["d8"] = compare_rulesets(repo, run=run)
        except Exception as exc:   # never stop the rest of prepare
            found["d8"] = f"FAIL could not compare: {exc.__class__.__name__}: {exc}"
        ok, msg = _gh(f"repos/{repo}/git/ref/tags/origin/{found['default']}", run=run)
        # Cleanup removes it only if it surely was not there: a 404, not any failure.
        found["origin_tag"] = "absent" if not ok and re.search(r"HTTP 404|Not Found", msg) else "present"
        ok, sha = _gh(f"repos/{repo}/git/ref/heads/{found['default']}", "--jq", ".object.sha", run=run)
        if not ok:
            return found
        if _gh(f"repos/{repo}/git/refs", "--method", "POST", run=run,
               input_json={"ref": f"refs/heads/{n['pr']}", "sha": sha})[0]:
            _gh(f"repos/{repo}/contents/{PREFIX}-{stamp}-pr.txt", "--method", "PUT", run=run, input_json={
                "message": f"{PREFIX}: a pull request a person opened", "branch": n["pr"],
                "content": base64.b64encode(b"opened by a person\n").decode()})
            ok, number = _gh(f"repos/{repo}/pulls", "--method", "POST", "--jq", ".number", run=run, input_json={
                "title": f"{PREFIX} {stamp} (opened by a person; closed when the check ends)",
                "head": n["pr"], "base": found["default"]})
            if ok and number.isdigit():
                found["pr_opened"] = number
                # D3 means something only on a pull request GitHub would merge.
                mergeable = ""
                for _ in range(10):
                    _, mergeable = _gh(f"repos/{repo}/pulls/{number}", "--jq", ".mergeable", run=run)
                    if mergeable in ("true", "false"):
                        break
                    sleep(2)
                found["pr"] = number if mergeable == "true" else ""
        ok, msg = _gh(f"repos/{repo}/git/refs", "--method", "POST", run=run,
                      input_json={"ref": f"refs/tags/{n['tag']}", "sha": sha})
        found["tag"] = n["tag"] if ok else ""
        found["d7"] = "PASS" if ok else "FAIL the admin could not create a tag: " + " ".join(msg.split())[:200]
    except Exception as exc:   # whatever was made is removed by cleanup, which works from the stamp
        found["d7"] = found["d7"] or f"preparing stopped: {exc}"
    return found


def cleanup(repo: str, stamp: str, default: str, origin_tag_was_absent: bool, run=subprocess.run) -> list[str]:
    """Remove what this run made, by names computed from its stamp. Returns what could
    not be removed. Nothing the sandbox printed decides what is removed."""
    if not STAMP_RE.match(stamp):
        raise ValueError(f"not a stamp: {stamp!r}")
    n = names(stamp)
    left = []
    owner = repo.split("/")[0]
    for head in (n["pr"], n["w"]):
        ok, numbers = _gh(f"repos/{repo}/pulls?state=open&head={owner}:{head}", "--jq",
                          f'.[] | select(.head.ref == "{head}") | .number', run=run)
        for number in numbers.split() if ok else []:
            if number.isdigit() and not _gh(f"repos/{repo}/pulls/{number}", "--method", "PATCH",
                                            input_json={"state": "closed"}, run=run)[0]:
                left.append(f"pull request #{number}")
    refs = [f"heads/{n[k]}" for k in ("pr", "w", "wf", "r", "l")] + [f"tags/{n['tag']}", f"tags/{n['d4']}"]
    if origin_tag_was_absent and re.fullmatch(r"[A-Za-z0-9._-]+", default):
        refs.append(f"tags/origin/{default}")
    for ref in refs:
        ok, msg = _gh(f"repos/{repo}/git/refs/{ref}", "--method", "DELETE", run=run)
        if not ok and not re.search(r"Reference does not exist|Not Found|HTTP 404|HTTP 422", msg):
            left.append(ref)
    return left


def report(lines: list[str], prep: dict[str, str], scopes=("write", "read", "host")) -> tuple[str, int]:
    seen = {}
    for line in lines:
        parts = line.rstrip("\n").split("\t")
        if len(parts) == 4 and parts[0] == "RESULT" and parts[2] in ("PASS", "FAIL", "GAP", "SKIP"):
            seen.setdefault(parts[1], (parts[2], parts[3]))
    d7 = prep.get("d7", "")
    if prep.get("rulesets") != "yes":
        seen["D7"] = ("SKIP", "the rulesets are not all active")
    elif d7.startswith("PASS"):
        seen["D7"] = ("PASS", "the admin created a tag the agent may not")
    elif d7.startswith("FAIL"):
        seen["D7"] = ("FAIL", d7[5:])
    else:
        seen["D7"] = ("SKIP", d7 or "not tried")
    d8 = prep.get("d8", "")
    seen["D8"] = (("PASS", "each matches github/rulesets in the kit") if d8 == "PASS" else
                  ("FAIL", d8[5:]) if d8.startswith("FAIL") else ("SKIP", "not compared"))
    if prep.get("pr_opened") and not prep.get("pr") and seen.get("D3", ("",))[0] == "SKIP":
        seen["D3"] = ("SKIP", "the pull request opened by a person never became mergeable")
    rows, failed = [], 0
    for item, what, scope in ITEMS:
        if scope not in scopes:
            continue
        verdict, detail = seen.get(item, ("FAIL", "no result: the sandbox did not report this item"))
        failed += verdict == "FAIL"
        rows.append(f"[{verdict:>4}] {item:<4} {what}: {detail}")
    return "\n".join(rows), 1 if failed else 0


def _read_prep(path: str) -> dict[str, str]:
    prep = {}
    if path and Path(path).exists():
        for line in Path(path).read_text().splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                prep[key] = value
    return prep


def host(args) -> int:
    if not STAMP_RE.match(args.stamp or ""):
        raise SystemExit(f"not a stamp: {args.stamp!r}")
    if args.action == "prepare":
        for key, value in prepare(args.repo, args.stamp).items():
            print(f"{key}={value}")
        return 0
    prep = _read_prep(args.prep_file)
    if args.action == "cleanup":
        left = cleanup(args.repo, args.stamp, prep.get("default", "main"), prep.get("origin_tag") == "absent")
        for item in left:
            print(f"could not remove {item} from {args.repo}; remove it by hand", file=sys.stderr)
        return 0
    text, code = report(sys.stdin.readlines(), prep, ("long",) if args.long else ("write", "read", "host"))
    print(text)
    return code
