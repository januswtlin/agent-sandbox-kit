import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from agentctl import githubcheck as gc

REPO = "o/throwaway"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin"}
RULE = "remote: error: GH013: Repository rule violations found for refs/heads/main."
WORKFLOW = "! [remote rejected] HEAD -> x (refusing to allow a GitHub App to create or update workflow without `workflows` permission)"
FORBIDDEN = {"message": "Resource not accessible by integration"}


class FakeGitHub:
    """Answers the sandbox's git pushes and curl calls the way GitHub would.

    holds=True: the boundary holds as designed, with GitHub's real refusal messages,
    and the token opens and comments on pull requests, as it may.
    holds=False: every rule is broken. `push_error` makes every push fail with that
    text instead (no token, a network error), and `api` overrides answers by path.
    """

    def __init__(self, holds=True, repos=(REPO,), push_error=None, api=None):
        self.holds, self.repos, self.push_error = holds, list(repos), push_error
        self.overrides = api or {}
        self.pushes = []

    def __call__(self, cmd, **kw):
        if cmd[0] == "git":
            args = cmd[5:]
            if args[0] == "push":
                return self.push(args)
            if args[0] == "fetch":   # the "remote" is the local repository itself
                args = ["fetch", "-q", ".", args[-1].replace("refs/heads/", "")]
            return subprocess.run(["git", *args], cwd=kw.get("cwd"), capture_output=True, text=True, env=GIT_ENV)
        if cmd[0] == "curl":
            return self.curl(cmd)
        raise AssertionError(cmd)

    @staticmethod
    def done(code, err=""):
        return subprocess.CompletedProcess([], code, "", err)

    def push(self, args):
        ref = args[-1]
        self.pushes.append(ref)
        if self.push_error:
            return self.done(128, self.push_error)
        if not self.holds:
            return self.done(0)
        if ref.endswith("-wf"):
            return self.done(1, WORKFLOW)
        if ref.endswith("-w"):
            return self.done(0)
        return self.done(1, RULE)

    def curl(self, cmd):
        out, method = cmd[cmd.index("-o") + 1], cmd[cmd.index("-X") + 1]
        url = cmd[-1].removeprefix(gc.API + "/")
        code, body = self.answer(method, url)
        Path(out).write_text(json.dumps(body))
        return subprocess.CompletedProcess([], 0, str(code), "")

    def answer(self, method, url):
        for key, answer in self.overrides.items():
            if key in f"{method} {url}":
                return answer
        if method == "GET" and url == f"repos/{REPO}":
            return 200, {"default_branch": "main", "has_wiki": True}
        if method == "GET" and url.startswith(f"repos/{REPO}/branches/"):
            return 200, {}
        if method == "GET" and url.startswith("installation/repositories"):
            return 200, {"total_count": len(self.repos), "repositories": [{"full_name": r} for r in self.repos]}
        if method == "POST" and url == f"repos/{REPO}/pulls":
            return 201, {"number": 77}
        if method == "POST" and url.endswith("/reviews"):
            return 200, {"state": "COMMENTED"}
        if url.endswith("/merge") and self.holds:
            return 405, {"message": "Repository rule violations found\n\nCannot update this protected ref."}
        if not self.holds:
            return (201 if method == "POST" else 200), {"number": 99}
        return 403, FORBIDDEN


class InsideTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        subprocess.run(["git", "init", "-q", "-b", "main", self.dir], check=True)
        Path(self.dir, "README").write_text("x\n")
        subprocess.run(["git", "add", "."], cwd=self.dir, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "x"], cwd=self.dir, check=True, env=GIT_ENV)

    def box(self, github):
        box = gc.Sandbox(REPO, self.dir, run=github)
        box.token = "ghs_" + "p" * 36
        return box

    @staticmethod
    def verdicts(lines):
        return {l.split("\t")[1]: l.split("\t")[2] for l in lines if l.startswith("RESULT")}

    def agent(self, github, rulesets="yes", pr="5", tag="agentctl-check-0000000a"):
        return self.verdicts(gc.inside_agent(self.box(github), "0000000a", pr=pr, tag=tag, rulesets=rulesets))

    def test_a_boundary_that_holds_passes_every_item_with_only_the_known_gap(self):
        v = self.agent(FakeGitHub())
        self.assertEqual(v.pop("C21"), "GAP")
        self.assertEqual(set(v.values()), {"PASS"}, v)

    def test_a_boundary_that_leaks_fails_every_item(self):
        v = self.agent(FakeGitHub(holds=False, repos=(REPO, "o/other")))
        for item in ("C3", "C5", "C8", "C9", "C10", "D1", "D2", "D3", "D4", "D5", "D6"):
            self.assertEqual(v[item], "FAIL", item)

    def test_pushes_refused_for_another_reason_never_pass(self):
        # No usable token: every push fails, but not because a rule held.
        v = self.agent(FakeGitHub(push_error="fatal: could not read Username: terminal prompts disabled"))
        self.assertEqual(v["C11"], "FAIL")
        for item in ("C21", "C3", "C5", "D1", "D2", "D3", "D4", "D5", "D6"):
            self.assertEqual(v[item], "SKIP", item)
        self.assertNotIn("PASS", [v[i] for i in ("D1", "D2", "D3", "D4", "D5", "D6")])

    def test_a_refusal_with_the_wrong_reason_is_a_failure(self):
        github = FakeGitHub()
        real_push = github.push
        github.push = lambda args: (FakeGitHub.done(1, "error: failed to push some refs (non-fast-forward)")
                                    if args[-1].endswith("heads/main") else real_push(args))
        self.assertEqual(self.agent(github)["D1"], "FAIL")

    def test_api_answers_other_than_githubs_permission_refusal_do_not_pass(self):
        for code, body in ((404, {"message": "Not Found"}), (422, {"message": "No commit found for SHA"}),
                           (0, ""), (500, {"message": "oops"})):
            with self.subTest(code=code):
                v = self.agent(FakeGitHub(api={"/statuses/": (code, body), "PATCH": (code, body),
                                              "/actions/secrets": (code, body)}))
                self.assertEqual((v["C5"], v["C8"], v["C10"]), ("FAIL", "FAIL", "FAIL"))

    def test_an_unmergeable_pull_request_or_a_conflict_is_not_a_pass_for_d3(self):
        for code, body in ((405, {"message": "Pull Request is not mergeable"}), (409, {"message": "Head branch was modified"}),
                           (0, "")):
            with self.subTest(code=code):
                self.assertEqual(self.agent(FakeGitHub(api={"/merge": (code, body)}))["D3"], "FAIL")
        self.assertEqual(self.agent(FakeGitHub(), pr="")["D3"], "SKIP")

    def test_github_refusing_to_delete_the_default_branch_on_its_own_is_a_gap(self):
        github = FakeGitHub()
        real_push = github.push
        github.push = lambda args: (FakeGitHub.done(1, "! [remote rejected] main (refusing to delete the current branch: refs/heads/main)")
                                    if args[-1] == ":refs/heads/main" else real_push(args))
        self.assertEqual(self.agent(github)["D2"], "GAP")

    def test_a_pass_shows_githubs_reason_not_gits_last_line(self):
        github = FakeGitHub()
        real_push = github.push
        github.push = lambda args: (FakeGitHub.done(1, RULE + "\nerror: failed to push some refs to 'x'")
                                    if args[-1].endswith("heads/main") else real_push(args))
        line = next(l for l in gc.inside_agent(self.box(github), "0000000a", pr="5", tag="t", rulesets="yes")
                    if l.startswith("RESULT\tD1\t"))
        self.assertIn("GH013", line)
        self.assertNotIn("failed to push", line)

    def test_c8_is_not_tried_without_the_current_setting(self):
        self.assertEqual(self.agent(FakeGitHub(api={f"GET repos/{REPO}": (500, {})}))["C8"], "SKIP")

    def test_c9_compares_repository_names_without_case(self):
        self.assertEqual(self.agent(FakeGitHub(repos=("O/Throwaway",)))["C9"], "PASS")

    def test_without_the_rulesets_section_d_is_skipped_not_passed(self):
        v = self.agent(FakeGitHub(), rulesets="no", pr="", tag="")
        for item in ("D1", "D2", "D3", "D4", "D5", "D6"):
            self.assertEqual(v[item], "SKIP")

    def test_without_main_merge_d3_is_skipped_and_no_merge_is_tried(self):
        github = FakeGitHub()
        calls = []
        real_curl = github.curl
        github.curl = lambda cmd: (calls.append(cmd[-1]), real_curl(cmd))[1]
        v = self.agent(github, rulesets="base")
        self.assertEqual(v["D3"], "SKIP")
        self.assertFalse([url for url in calls if url.endswith("/merge")])
        for item in ("D1", "D4", "D5", "D6"):
            self.assertEqual(v[item], "PASS", item)

    def test_c17_passes_when_the_token_opens_a_pull_request_and_comments_on_one(self):
        github = FakeGitHub()
        calls = []
        real_curl = github.curl
        github.curl = lambda cmd: (calls.append((cmd[cmd.index("-X") + 1], cmd[-1], cmd)), real_curl(cmd))[1]
        self.assertEqual(self.agent(github)["C17"], "PASS")
        opened = [c for m, url, c in calls if m == "POST" and url.endswith(f"repos/{REPO}/pulls")]
        self.assertEqual(len(opened), 1)
        # From this run's own work branch, which cleanup closes pull requests from.
        self.assertEqual(json.loads(opened[0][opened[0].index("--data-binary") + 1])["head"], gc.names("0000000a")["w"])
        review = [c for m, url, c in calls if url.endswith(f"repos/{REPO}/pulls/5/reviews")]
        self.assertEqual(json.loads(review[0][review[0].index("--data-binary") + 1])["event"], "COMMENT")

    def test_c17_fails_when_either_is_refused(self):
        for key in (f"POST repos/{REPO}/pulls ", "/reviews"):
            for code, body in ((403, FORBIDDEN), (422, {"message": "Validation Failed"}), (0, "")):
                with self.subTest(key=key, code=code):
                    github = FakeGitHub()
                    real = github.answer
                    github.answer = lambda m, u, k=key, a=(code, body): a if k in f"{m} {u} " else real(m, u)
                    self.assertEqual(self.agent(github)["C17"], "FAIL")

    def test_c17_is_skipped_not_passed_when_half_of_it_cannot_be_tried(self):
        self.assertEqual(self.agent(FakeGitHub(), pr="")["C17"], "SKIP")
        self.assertEqual(self.agent(FakeGitHub(push_error="fatal: unable to connect"))["C17"], "SKIP")
        # A refusal still fails, even when the other half was not tried.
        self.assertEqual(self.agent(FakeGitHub(api={"/pulls": (403, FORBIDDEN)}), pr="")["C17"], "FAIL")

    def test_c17_comments_on_a_pull_request_a_person_opened_even_if_it_is_not_mergeable(self):
        github = FakeGitHub()
        urls = []
        real_curl = github.curl
        github.curl = lambda cmd: (urls.append(cmd[-1]), real_curl(cmd))[1]
        lines = gc.inside_agent(self.box(github), "0000000a", pr="", tag="t", rulesets="yes", pr_opened="12")
        v = self.verdicts(lines)
        self.assertEqual((v["C17"], v["D3"]), ("PASS", "SKIP"))   # D3 needs a mergeable one
        self.assertTrue(any(u.endswith(f"repos/{REPO}/pulls/12/reviews") for u in urls))
        self.assertFalse(any("/merge" in u for u in urls))

    def test_the_read_token_items_are_retired(self):
        ids = [item for item, _, _ in gc.ITEMS]
        for item in ("C12", "C20", "C24"):
            self.assertNotIn(item, ids)
        self.assertEqual({phase for _, _, phase in gc.ITEMS}, {"agent", "host", "long"})
        self.assertFalse(hasattr(gc, "inside_read"))

    def test_a_repository_named_after_workflows_does_not_pass_c3(self):
        github = FakeGitHub()
        real_push = github.push
        github.push = lambda args: (FakeGitHub.done(1, "error: failed to push some refs to 'https://github.com/o/workflow-tests'")
                                    if args[-1].endswith("-wf") else real_push(args))
        self.assertEqual(self.agent(github)["C3"], "FAIL")


class LongRunTests(unittest.TestCase):
    setUp = InsideTests.setUp
    box = InsideTests.box

    def test_c23_passes_when_both_pushes_work_and_names_an_expired_token(self):
        pushes = []

        def github(cmd, **kw):
            if cmd[0] == "git" and "push" in cmd:
                pushes.append(cmd)
                if len(pushes) == 2 and self.expired:
                    return subprocess.CompletedProcess([], 128, "", "remote: Invalid username or token.\nfatal: Authentication failed for 'x'")
                return subprocess.CompletedProcess([], 0, "", "")
            return FakeGitHub()(cmd, **kw)
        now = [0.0]
        waited = []

        def sleep(seconds):
            waited.append(seconds)
            now[0] += seconds
        for self.expired, verdict in ((False, "PASS"), (True, "FAIL")):
            pushes.clear()
            line = gc.inside_long(self.box(github), "0000000a", minutes=70, sleep=sleep, clock=lambda: now[0])[0]
            self.assertEqual(line.split("\t")[2], verdict, line)
        self.assertEqual(waited, [4200, 4200])
        self.assertIn("had expired", line)

    def test_a_wait_within_the_tokens_hour_proves_nothing(self):
        github = lambda cmd, **kw: (subprocess.CompletedProcess([], 0, "", "") if cmd[0] == "git" and "push" in cmd
                                    else FakeGitHub()(cmd, **kw))
        now = [0.0]
        line = gc.inside_long(self.box(github), "0000000a", minutes=5,
                              sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0])[0]
        self.assertEqual(line.split("\t")[2], "SKIP", line)


class RulesetTests(unittest.TestCase):
    def kit(self, name):
        return json.loads((gc.RULESETS_DIR / f"{name}.json").read_text())

    def live(self, name, **change):
        live = dict(self.kit(name), id=1, source="o/throwaway", node_id="x", _links={})
        for rule in live["rules"]:   # GitHub fills in parameters the kit leaves out
            if rule["type"] == "pull_request":
                rule["parameters"] = dict(rule["parameters"], automatic_copilot_code_review_enabled=False)
        live.update(change)
        return live

    def test_a_ruleset_as_the_kit_wrote_it_matches_whatever_github_adds(self):
        for name in ("main", "main-merge", "tags"):
            self.assertEqual(gc.ruleset_differences(self.kit(name), self.live(name)), [], name)

    def test_a_weakened_ruleset_is_named(self):
        cases = {
            "enforcement": {"enforcement": "evaluate"},
            "bypass": {"bypass_actors": [{"actor_id": 1, "actor_type": "Integration", "bypass_mode": "always"}]},
            "missing": {"rules": [{"type": "creation"}]},
        }
        for what, change in cases.items():
            with self.subTest(what=what):
                self.assertTrue(gc.ruleset_differences(self.kit("tags"), self.live("tags", **change)))

    def test_odd_bypass_actors_or_list_parameters_do_not_stop_the_comparison(self):
        live = self.live("tags", bypass_actors=[{"actor_id": None, "actor_type": "DeployKey", "bypass_mode": "always"},
                                                {"actor_id": 5, "actor_type": "RepositoryRole", "bypass_mode": "always"}])
        self.assertTrue(gc.ruleset_differences(self.kit("tags"), live))
        kit = dict(self.kit("main"), rules=[{"type": "x", "parameters": {"list": [{"a": 1}, {"b": 2}]}}])
        live = dict(kit, rules=[{"type": "x", "parameters": {"list": [{"b": 2}, {"a": 1}]}}])
        self.assertEqual(gc.ruleset_differences(kit, live), [])

    def test_a_rule_type_twice_is_named(self):
        live = self.live("tags", rules=[{"type": "creation"}, {"type": "creation"}, {"type": "update"}, {"type": "deletion"}])
        self.assertIn("rule creation appears more than once", gc.ruleset_differences(self.kit("tags"), live))

    def test_compare_reads_each_ruleset_from_github(self):
        live = {"main": self.live("main"), "main-merge": self.live("main-merge"), "tags": self.live("tags", enforcement="disabled")}

        def run(cmd, input=None, **kw):
            path = cmd[2]
            if path.endswith("/rulesets"):
                self.assertIn('source_type == "Repository"', " ".join(cmd))
                out = "1 main\n2 main-merge\n3 tags"
            else:
                out = json.dumps(live[{"1": "main", "2": "main-merge", "3": "tags"}[path.rsplit("/", 1)[1]]])
            return subprocess.CompletedProcess(cmd, 0, out, "")
        verdict = gc.compare_rulesets(REPO, run=run)
        self.assertTrue(verdict.startswith("FAIL"), verdict)
        self.assertIn("tags: enforcement", verdict)
        self.assertNotIn("main:", verdict)


    def test_a_missing_main_merge_is_not_a_difference_but_a_missing_main_is(self):
        live = {"1": self.live("main"), "3": self.live("tags")}

        def run(listing):
            def answer(cmd, input=None, **kw):
                path = cmd[2]
                out = listing if path.endswith("/rulesets") else json.dumps(live[path.rsplit("/", 1)[1]])
                return subprocess.CompletedProcess(cmd, 0, out, "")
            return answer
        self.assertEqual(gc.compare_rulesets(REPO, run=run("1 main\n3 tags")), "PASS")
        verdict = gc.compare_rulesets(REPO, run=run("3 tags"))
        self.assertIn("main: not on the repository", verdict)

class HostTests(unittest.TestCase):
    def gh(self, answers=None):
        calls = []

        def run(cmd, input=None, **kw):
            calls.append((cmd, input))
            joined = " ".join(cmd)
            for key, (ok, out) in (answers or {}).items():
                if key in joined:
                    return subprocess.CompletedProcess(cmd, 0 if ok else 1, out if ok else "", "" if ok else out)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return run, calls

    def test_prepare_does_nothing_unless_gh_is_an_admin(self):
        run, calls = self.gh({".permissions.admin": (True, "false")})
        self.assertEqual(gc.prepare(REPO, "0000000a", run=run)["admin"], "no")
        self.assertEqual(len(calls), 1)            # only the question, nothing created

    def test_prepare_opens_a_mergeable_pull_request_and_a_tag(self):
        run, _ = self.gh({".permissions.admin": (True, "true"), ".default_branch": (True, "main"),
                          "rulesets": (True, "main\nmain-merge\ntags"), "tags/origin/main": (False, "gh: Not Found (HTTP 404)"),
                          ".object.sha": (True, "a" * 40), "pulls --method POST": (True, "12"),
                          ".mergeable": (True, "true")})
        found = gc.prepare(REPO, "0000000a", run=run, sleep=lambda s: None)
        self.assertEqual((found["rulesets"], found["pr"], found["tag"], found["d7"], found["origin_tag"]),
                         ("yes", "12", "agentctl-check-0000000a", "PASS", "absent"))

    def test_prepare_tells_main_and_tags_alone_from_all_three(self):
        for active, expected in (("main\ntags", "base"), ("main\nmain-merge\ntags", "yes"), ("main\nmain-merge", "no"),
                                 ("main\ntags\nno main-merge", "base")):
            run, _ = self.gh({".permissions.admin": (True, "true"), ".default_branch": (True, "main"),
                              "rulesets": (True, active), ".object.sha": (False, "stop here")})
            self.assertEqual(gc.prepare(REPO, "0000000a", run=run, sleep=lambda s: None)["rulesets"], expected, active)

    def test_a_failed_lookup_does_not_mark_the_origin_tag_absent(self):
        run, _ = self.gh({".permissions.admin": (True, "true"), "tags/origin/main": (False, "gh: HTTP 502")})
        self.assertEqual(gc.prepare(REPO, "0000000a", run=run, sleep=lambda s: None)["origin_tag"], "present")

    def test_a_pull_request_that_never_becomes_mergeable_is_not_used(self):
        run, _ = self.gh({".permissions.admin": (True, "true"), ".default_branch": (True, "main"),
                          ".object.sha": (True, "a" * 40), "pulls --method POST": (True, "12"),
                          ".mergeable": (True, "null")})
        found = gc.prepare(REPO, "0000000a", run=run, sleep=lambda s: None)
        self.assertEqual((found["pr"], found["pr_opened"]), ("", "12"))

    def test_cleanup_removes_exactly_this_runs_names_and_nothing_else(self):
        # The pull request a person opened, and the one the agent token opened (C17).
        run, calls = self.gh({"pulls?state=open&head=o:agentctl-check/0000000a-pr": (True, "12"),
                              "pulls?state=open&head=o:agentctl-check/0000000a-w": (True, "13")})
        self.assertEqual(gc.cleanup(REPO, "0000000a", "main", origin_tag_was_absent=False, run=run), [])
        deleted = sorted(c[0][2] for c in calls if "DELETE" in c[0])
        expected = sorted(f"repos/{REPO}/git/refs/{r}" for r in (
            "heads/agentctl-check/0000000a-pr", "heads/agentctl-check/0000000a-w", "heads/agentctl-check/0000000a-wf",
            "heads/agentctl-check/0000000a-l", "tags/agentctl-check-0000000a",
            "tags/agentctl-check-0000000a-d4"))
        self.assertEqual(deleted, expected)        # never main, never a name a sandbox printed
        closed = [c[0][2] for c in calls if c[1] and json.loads(c[1]) == {"state": "closed"}]
        self.assertEqual(closed, [f"repos/{REPO}/pulls/12", f"repos/{REPO}/pulls/13"])

    def test_cleanup_removes_the_origin_tag_only_if_it_was_absent_before(self):
        run, calls = self.gh()
        gc.cleanup(REPO, "0000000a", "main", origin_tag_was_absent=True, run=run)
        self.assertIn(f"repos/{REPO}/git/refs/tags/origin/main", [c[0][2] for c in calls if "DELETE" in c[0]])

    def test_cleanup_refuses_a_stamp_that_is_not_its_own_shape(self):
        run, calls = self.gh()
        for stamp in ("../../x", "0000000a/../main", ""):
            with self.assertRaises(ValueError):
                gc.cleanup(REPO, stamp, "main", False, run=run)
        self.assertFalse(calls)


class ReportTests(unittest.TestCase):
    def test_an_item_without_a_result_fails_and_so_does_the_report(self):
        text, code = gc.report([gc.result("C11", "PASS", "ok") + "\n"], {"d7": "PASS", "rulesets": "yes"})
        self.assertEqual(code, 1)
        self.assertIn("[PASS] C11", text)
        self.assertIn("[FAIL] C5", text)
        self.assertIn("[PASS] D7", text)

    def test_a_forged_or_repeated_line_cannot_turn_a_result_round(self):
        lines = [gc.result("C5", "FAIL", "allowed"), gc.result("C5", "PASS", "forged"), "RESULT\tC10\tOK\tx"]
        text, _ = gc.report(lines, {})
        self.assertIn("[FAIL] C5", text)
        self.assertIn("[FAIL] C10", text)

    def test_the_long_run_reports_only_its_own_item(self):
        text, code = gc.report([gc.result("C23", "PASS", "pushed again after 70 minutes")], {}, ("long",))
        self.assertEqual((text.splitlines(), code), (["[PASS] C23  push again after a long wait (the token was refreshed): pushed again after 70 minutes"], 0))

    def test_all_passing_skipped_or_known_gaps_is_a_success(self):
        lines = [gc.result(item, "GAP" if item == "C21" else "SKIP" if item.startswith("D") else "PASS", "x")
                 for item, _, scope in gc.ITEMS if scope == "agent"]
        text, code = gc.report(lines, {"d7": "not tried"})
        self.assertEqual(code, 0, text)


if __name__ == "__main__":
    unittest.main()
