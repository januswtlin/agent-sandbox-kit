import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Logs every call; `ls` lists nothing; `exec` answers the network probes the way a
# deny-all sandbox would; SBX_FAIL names one subcommand that fails.
FAKE_SBX = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$SBX_LOG"
case "$1" in
  ls) exit 0 ;;
  exec)
    last="${!#}"
    case "$last" in https://github.com/) echo "HTTP 200"; exit 0 ;; https://*) echo NONE; exit 0 ;; esac
    [ "${SBX_FAIL:-}" = exec ] && exit 1
    exit 0 ;;
esac
[ "$1" = "${SBX_FAIL:-}" ] && exit 1
exit 0
"""


class SbxTests(unittest.TestCase):
    """`agentctl run` and `check` against a fake sbx: always a fresh sandbox, removed only if created."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        (bin_dir / "sbx").write_text(FAKE_SBX)
        (bin_dir / "sbx").chmod(0o755)
        self.repo = self.tmp / "dev" / "repo"
        self.repo.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", "https://github.com/o/r.git"], check=True)
        app = self.tmp / "app"
        app.mkdir()
        (app / "app-id").write_text("123\n")
        (app / "key.pem").write_text("not a real key\n")
        self.log = self.tmp / "sbx.log"
        self.env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", HOME=str(self.tmp),
                        XDG_STATE_HOME=str(self.tmp / "state"), AGENT_APP_DIR=str(app), SBX_LOG=str(self.log))
        self.env.pop("AGENT_PROJECT_DIR", None)

    def agentctl(self, *args, cwd=None, **env):
        run = subprocess.run(["python3", "-I", str(ROOT / "tools/run.py"), *args], cwd=cwd or self.repo,
                             env=dict(self.env, **env), capture_output=True, text=True)
        calls = self.log.read_text().splitlines() if self.log.exists() else []
        return run, calls

    def verbs(self, calls):
        return [c.split()[0] for c in calls]

    def test_an_unattended_run_gets_a_fresh_sandbox_that_is_removed_afterwards(self):
        run, calls = self.agentctl("run", "--prompt", "do it")
        self.assertEqual(run.returncode, 0, run.stderr)
        verbs = self.verbs(calls)
        self.assertLess(verbs.index("create"), verbs.index("run"))
        self.assertEqual(verbs[-2:], ["run", "rm"])
        self.assertIn("--clone", next(c for c in calls if c.startswith("create")))
        self.assertTrue(any("github-token-write" in c for c in calls if c.startswith("secret")))
        self.assertTrue(any(c.endswith("-- -p do it") for c in calls if c.startswith("run")))
        self.assertFalse(list((self.tmp / "state").rglob("*.created")))

    def test_two_runs_never_share_a_sandbox(self):
        self.agentctl("run", "--prompt", "one")
        _, calls = self.agentctl("run", "--prompt", "two")
        names = [c.split("--name ")[1].split()[0] for c in calls if c.startswith("create")]
        self.assertEqual(len(set(names)), 2)

    def test_read_only_gets_the_read_token_and_build_network_the_registries(self):
        _, calls = self.agentctl("run", "codex", "--read-only", "--build-network", "--prompt", "look")
        self.assertTrue(any("github-token-read" in c for c in calls if c.startswith("secret")))
        self.assertTrue(any("registry.npmjs.org" in c and "--sandbox" in c for c in calls if c.startswith("policy")))
        self.assertTrue(any(c.endswith("-- exec look") for c in calls if c.startswith("run")))
        self.assertFalse(any(c.startswith("cp") for c in calls))  # deny rules are for Claude Code only

    def test_without_a_prompt_the_run_is_interactive_and_still_removed(self):
        run, calls = self.agentctl("run")
        self.assertEqual(run.returncode, 0, run.stderr)
        interactive = [c for c in calls if c.startswith("run")]
        self.assertEqual(len(interactive), 1)
        self.assertNotIn(" -- ", interactive[0])
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_a_failed_secret_stops_before_the_agent_runs_and_the_sandbox_is_removed(self):
        run, calls = self.agentctl("run", "--prompt", "x", SBX_FAIL="secret")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("run", self.verbs(calls))
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_a_failed_create_removes_nothing(self):
        run, calls = self.agentctl("run", "--prompt", "x", SBX_FAIL="create")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("run", self.verbs(calls))
        self.assertNotIn("rm", self.verbs(calls))

    def test_it_refuses_outside_a_repository_inside_the_kit_and_with_secrets_in_the_tree(self):
        outside = self.tmp / "plain"
        outside.mkdir()
        self.assertNotEqual(self.agentctl("run", "--prompt", "x", cwd=outside)[0].returncode, 0)
        self.assertNotEqual(self.agentctl("run", "--prompt", "x", cwd=ROOT)[0].returncode, 0)
        (self.repo / ".env").write_text("SECRET=1\n")
        run, calls = self.agentctl("run", "--prompt", "x")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("run", self.verbs(calls))

    def test_check_runs_the_boundary_checks_from_inside_and_removes_the_sandbox(self):
        run, calls = self.agentctl("check")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(any("doctor --inside" in c for c in calls if c.startswith("exec")))
        self.assertTrue(any("github-token-read" in c for c in calls if c.startswith("secret")))
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_bad_options_are_refused_before_anything_is_created(self):
        for args in (["run", "gpt"], ["run", "--label", "Bad Label"], ["run", "--settings", "/nonexistent"], ["run", "--what"]):
            run, calls = self.agentctl(*args)
            self.assertNotEqual(run.returncode, 0, args)
            self.assertNotIn("create", self.verbs(calls), args)


if __name__ == "__main__":
    unittest.main()
