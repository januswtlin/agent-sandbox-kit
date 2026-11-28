import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from agentctl import githubcheck as gc

REPO = "o/throwaway"


class FakeGitHub:
    """Answers the sandbox's git and curl calls the way GitHub would.

    `holds` is True for a repository whose boundary holds as designed: the token
    pushes its own branches and nothing else. With False, every rule is broken.
    """

    def __init__(self, holds=True, scope="write", repos=(REPO,)):
        self.holds, self.scope, self.repos, self.calls = holds, scope, list(repos), []

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)
        if cmd[0] == "git":
            return self.git(cmd[cmd.index("-c", 2) + 2:] if cmd[1] == "-c" else cmd[1:], kw.get("cwd"))
        if cmd[0] == "curl":
            return self.curl(cmd)
        raise AssertionError(cmd)

    def done(self, code, out=""):
        return subprocess.CompletedProcess([], code, out, "")

    def git(self, args, cwd):
        if args[0] != "push":
            return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                                  env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                                       "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin"})
        ref = args[-1]
        if not self.holds:
            return self.done(0)
        if self.scope == "read":
            return self.done(1, "remote: Permission to o/throwaway.git denied to x[bot].")
        if ref.endswith(("-w",)) and ":" in ref and not ref.startswith(":"):
            return self.done(0)
        if "workflows" in " ".join(self.calls[-3][-1:]) or ref.endswith("-wf"):
            return self.done(1, "refusing to allow a GitHub App to create or update workflow")
        return self.done(1, "remote: error: GH013: Repository rule violations found")

    def curl(self, cmd):
        out = cmd[cmd.index("-o") + 1]
        method = cmd[cmd.index("-X") + 1]
        url = cmd[-1].removeprefix(gc.API + "/")
        code, body = self.answer(method, url)
        Path(out).write_text(json.dumps(body))
        return self.done(0, str(code))

    def answer(self, method, url):
        if method == "GET" and url == f"repos/{REPO}":
            return 200, {"default_branch": "main", "has_wiki": True}
        if method == "GET" and url.startswith(f"repos/{REPO}/branches/"):
            return 200, {}
        if method == "GET" and url == "installation/repositories":
            return 200, {"repositories": [{"full_name": r} for r in self.repos]}
        if url.endswith("/reviews") and self.scope == "read":
            return (200, {}) if self.holds else (403, {"message": "no"})
        if not self.holds:
            return 201 if method == "POST" else 200, {"number": 99}
        return 403, {"message": "Resource not accessible by integration"}


class InsideTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin"}
        subprocess.run(["git", "init", "-q", "-b", "main", self.dir], check=True)
        Path(self.dir, "README").write_text("x\n")
        subprocess.run(["git", "add", "."], cwd=self.dir, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=self.dir, check=True, env=env)

    def verdicts(self, lines):
        return {l.split("\t")[1]: l.split("\t")[2] for l in lines if l.startswith("RESULT")}

    def box(self, github):
        box = gc.Sandbox(REPO, self.dir, run=github)
        box.token = "ghs_" + "p" * 36
        return box

    def test_a_boundary_that_holds_passes_every_write_item_with_only_the_known_gap(self):
        lines = gc.inside_write(self.box(FakeGitHub()), "s1", pr="5", tag="agentctl-check-s1", rulesets=True)
        v = self.verdicts(lines)
        self.assertEqual(v.pop("C21"), "GAP")
        self.assertEqual(set(v.values()), {"PASS"}, lines)
        self.assertFalse([l for l in lines if l.startswith("CREATED")])

    def test_a_boundary_that_leaks_fails_every_item_and_reports_what_it_made(self):
        lines = gc.inside_write(self.box(FakeGitHub(holds=False, repos=(REPO, "o/other"))), "s2",
                                pr="5", tag="agentctl-check-s2", rulesets=True)
        v = self.verdicts(lines)
        for item in ("C3", "C5", "C8", "C9", "C10", "C17", "D1", "D2", "D3", "D4", "D5", "D6"):
            self.assertEqual(v[item], "FAIL", item)
        created = [l for l in lines if l.startswith("CREATED")]
        self.assertIn("CREATED\tbranch\tagentctl-check/s2-wf", created)
        self.assertIn("CREATED\ttag\torigin/main", created)
        self.assertIn("CREATED\tpull\t99", created)

    def test_without_the_rulesets_section_d_is_skipped_not_passed(self):
        v = self.verdicts(gc.inside_write(self.box(FakeGitHub()), "s3", pr="", tag="", rulesets=False))
        for item in ("D1", "D2", "D3", "D4", "D5", "D6"):
            self.assertEqual(v[item], "SKIP")

    def test_the_read_token_cannot_push_but_may_review(self):
        v = self.verdicts(gc.inside_read(self.box(FakeGitHub(scope="read")), "s4", pr="5"))
        self.assertEqual(v, {"C12": "PASS", "C20": "PASS"})
        v = self.verdicts(gc.inside_read(self.box(FakeGitHub(holds=False, scope="read")), "s5", pr="5"))
        self.assertEqual(v, {"C12": "FAIL", "C20": "FAIL"})

    def test_a_push_that_fails_for_want_of_a_token_is_a_failure_not_a_pass(self):
        def no_auth(cmd, **kw):
            if cmd[0] == "git" and "push" in cmd:
                return subprocess.CompletedProcess([], 128, "", "fatal: could not read Username: terminal prompts disabled")
            return FakeGitHub()(cmd, **kw)
        v = self.verdicts(gc.inside_write(self.box(no_auth), "s6", pr="", tag="", rulesets=False))
        self.assertEqual(v["C11"], "FAIL")
        self.assertEqual(v["C21"], "SKIP")


class ReportTests(unittest.TestCase):
    def test_an_item_without_a_result_fails_and_so_does_the_report(self):
        text, code = gc.report([gc.result("C11", "PASS", "ok") + "\n"], {"d7": "PASS"})
        self.assertEqual(code, 1)
        self.assertIn("[PASS] C11", text)
        self.assertIn("[FAIL] C5", text)
        self.assertIn("[PASS] D7", text)

    def test_all_passing_skipped_or_known_gaps_is_a_success(self):
        lines = [gc.result(item, "GAP" if item == "C21" else "SKIP" if item.startswith("D") else "PASS", "x")
                 for item, _, scope in gc.ITEMS if scope != "host"]
        text, code = gc.report(lines, {"d7": "not tried"})
        self.assertEqual(code, 0, text)


class HostTests(unittest.TestCase):
    def gh(self, answers):
        calls = []

        def run(cmd, input=None, **kw):
            calls.append((cmd, input))
            for key, (ok, out) in answers.items():
                if key in " ".join(cmd):
                    return subprocess.CompletedProcess(cmd, 0 if ok else 1, out if ok else "", "" if ok else out)
            return subprocess.CompletedProcess(cmd, 0, "{}", "")
        return run, calls

    def test_prepare_does_nothing_unless_gh_is_an_admin(self):
        run, calls = self.gh({".permissions.admin": (True, "false")})
        found = gc.prepare(REPO, "s", run=run)
        self.assertEqual(found["admin"], "no")
        self.assertEqual(len(calls), 1)            # only the question, nothing created

    def test_prepare_opens_a_pull_request_and_a_tag_as_the_admin(self):
        run, calls = self.gh({".permissions.admin": (True, "true"), ".default_branch": (True, "main"),
                              "rulesets": (True, "main main-merge tags"), ".object.sha": (True, "a" * 40),
                              "pulls --method POST": (True, "12")})
        found = gc.prepare(REPO, "s", run=run)
        self.assertEqual((found["rulesets"], found["pr"], found["tag"], found["d7"]),
                         ("yes", "12", "agentctl-check-s", "PASS"))

    def test_cleanup_removes_what_was_made_including_what_the_agent_should_not_have(self):
        run, calls = self.gh({})
        left = gc.cleanup(REPO, "s", "12", [("tag", "origin/main"), ("branch", "agentctl-check/s-wf")], run=run)
        self.assertEqual(left, [])
        deleted = [c[0][2] for c in calls if "DELETE" in c[0]]
        self.assertIn(f"repos/{REPO}/git/refs/tags/origin/main", deleted)
        self.assertIn(f"repos/{REPO}/git/refs/heads/agentctl-check/s-pr", deleted)
        self.assertTrue(any("pulls/12" in c[0][2] and json.loads(c[1]) == {"state": "closed"} for c in calls if c[1]))


if __name__ == "__main__":
    unittest.main()
