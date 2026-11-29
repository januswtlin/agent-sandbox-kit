import base64
import os
import shutil
import signal
import tarfile
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Logs every call; `ls` lists nothing; `exec` answers the network probes the way a
# deny-all sandbox would (SBX_DIRECT: the answer to a probe around the proxy,
# SBX_PROXIED: to a probe of a host no rule allows);
# SBX_FAIL names one subcommand that fails (or `reset`); SBX_POLICY: a file holding the policy state.
# SBX_OUTPUT: a host folder that stands for the sandbox's /tmp/agentctl-output/ (SBX_OUTPUT_FAIL=1:
# its tar fails; SBX_OUTPUT_HANG=N: its tar hangs N s; SBX_OUTPUT_TAR: a file sent in its place;
# SBX_DU: what du says); SBX_ENV_TOKEN: a GH_TOKEN the sandbox's environment shows, and
# the GitHub probe answers SBX_GH_PROBE / SBX_GH_GIT (API / git, default 401) for it and
# SBX_GH_BARE / SBX_GH_GIT_BARE for the requests with no Authorization header
# (SBX_GH_SILENT=1: the probe prints nothing; SBX_GH_TOOLS: it reports a missing tool);
# SBX_SECRETS: what `secret ls` prints; SBX_SLOW_RUN=N: `run` takes N s; SBX_RM_HANG=N: `rm` hangs N s.
FAKE_SBX = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$SBX_LOG"
[ "$1" = --no-input ] && shift
if [ "$1 $2" = "secret set" ] && [ -n "${SBX_SLOW_SECRET:-}" ]; then sleep "$SBX_SLOW_SECRET"; echo secret-done >> "$SBX_LOG"; fi
# Policy state: SBX_POLICY (a file) holds the preset and the global allow count.
if [ "$1" = policy ] && [ -n "${SBX_POLICY:-}" ]; then
  preset=""; count=0; [ -s "$SBX_POLICY" ] && read -r preset count < "$SBX_POLICY"
  case "$2" in
    reset) [ "${SBX_FAIL:-}" = reset ] && exit 1; : > "$SBX_POLICY"; exit 0 ;;
    init) if [ -n "$preset" ]; then echo "error: global network policy is already initialized; reset it first to change it" >&2; exit 1; fi
          c=0; [ "$3" = balanced ] && c=195; echo "$3 $c" > "$SBX_POLICY"; exit 0 ;;
    ls) [ "$preset" = allow-all ] && { printf 'POLICY SOURCE APPLIES TO SUMMARY\nlocal-policy local all network: allow all\n'; exit 0; }
        [ -n "$preset" ] && printf 'POLICY SOURCE APPLIES TO SUMMARY\ndefault-deny-all local all network: deny\nlocal-policy local all network: %s allow; filesystem read: 1 allow\n' "$count"; exit 0 ;;
    allow) case "$*" in *--sandbox*) ;; *) echo "$preset $((count + 1))" > "$SBX_POLICY" ;; esac; exit 0 ;;
  esac
fi
if [ "$1" = cp ] && [ -n "${SBX_CP_MODES:-}" ] && [ "${3##*:}" = /tmp/agentctl-tools.tar ]; then
  python3 -c 'import os,stat,sys; print(oct(stat.S_IMODE(os.stat(sys.argv[1]).st_mode)))' "$2" >> "$SBX_CP_MODES"
  cp "$2" "$SBX_CP_MODES.tar"
fi
# SBX_MIRROR: as sbx does, mirror the new sandbox's branch into the host repository.
if [ "$1" = create ] && [ -n "${SBX_MIRROR:-}" ]; then
  git -C "$SBX_MIRROR" update-ref "refs/sandboxes/$4/main" HEAD
  [ "${SBX_MIRROR_LOCK:-}" = 1 ] && : > "$SBX_MIRROR/.git/refs/sandboxes/$4/main.lock"
fi
if [ "$1 $2" = "secret ls" ]; then
  [ "${SBX_FAIL:-}" = secret ] && exit 1
  [ -n "${SBX_SECRETS:-}" ] && printf '%b\n' "$SBX_SECRETS"; exit 0
fi
if [ "$1 $2" = "template ls" ]; then
  [ "${SBX_FAIL:-}" = template ] && exit 1
  printf 'TEMPLATE TAG\n'; [ -n "${SBX_TEMPLATES:-}" ] && printf '%b\n' "$SBX_TEMPLATES"; exit 0
fi
if [ "$1" = run ] && [ -n "${SBX_SLOW_RUN:-}" ]; then exec sleep "$SBX_SLOW_RUN"; fi
if [ "$1" = rm ] && [ -n "${SBX_RM_HANG:-}" ]; then exec sleep "$SBX_RM_HANG"; fi
if [ "$1" = exec ] && [ "$3 $4 $5" = "-- du -sk" ]; then
  if [ -n "${SBX_DU:-}" ]; then printf '%s\t/tmp/agentctl-output\n' "$SBX_DU"; else du -sk "$SBX_OUTPUT"; fi; exit 0
fi
if [ "$1" = exec ] && [ "$3 $4 $5 $6" = "-- tar -C /tmp/agentctl-output" ]; then
  [ "${SBX_OUTPUT_FAIL:-}" = 1 ] && exit 1
  [ -n "${SBX_OUTPUT_HANG:-}" ] && exec sleep "$SBX_OUTPUT_HANG"
  [ -n "${SBX_OUTPUT_TAR:-}" ] && exec cat "$SBX_OUTPUT_TAR"
  exec tar -C "$SBX_OUTPUT" -cf - .
fi
if [ "$1" = exec ] && [ "$3" = -- ] && [ "$4" = test ] && [ "${6:-}" = /tmp/agentctl-output ]; then
  [ -n "${SBX_OUTPUT:-}" ]; exit $?
fi
if [ "$1" = exec ] && [ "${7:-}" = agentctl-ghprobe ]; then
  [ -n "${SBX_GH_SILENT:-}" ] && exit 1
  [ -n "${SBX_GH_TOOLS:-}" ] && { printf 'tools\t%s\n' "$SBX_GH_TOOLS"; exit 0; }
  printf 'api-bare\t%s\ngit-bare\t%s\n' "${SBX_GH_BARE:-401}" "${SBX_GH_GIT_BARE:-401}"
  if [ -n "${SBX_ENV_TOKEN:-}" ]; then
    printf 'api-GH_TOKEN\t%s\ngit-GH_TOKEN\t%s\n' "${SBX_GH_PROBE:-401}" "${SBX_GH_GIT:-401}"
  else printf 'api-GH_TOKEN\tunset\ngit-GH_TOKEN\tunset\n'; fi
  printf 'api-GITHUB_TOKEN\tunset\ngit-GITHUB_TOKEN\tunset\n'; exit 0
fi
case "$1" in
  ls) [ "${SBX_FAIL:-}" = ls ] && exit 1; [ -n "${SBX_LIST:-}" ] && printf '%s\n' $SBX_LIST; exit 0 ;;
  exec)
    probing=0; i=0
    for arg in "$@"; do
      if [ "$probing" = 1 ]; then
        i=$((i + 1))
        case "$arg" in
          direct:https://1.1.1.1/) r="${SBX_DIRECT_ADDR:-${SBX_DIRECT:-NONE}}" ;;
          direct:*) r="${SBX_DIRECT:-NONE}" ;;
          proxy:https://github.com/) r="${SBX_GITHUB:-HTTP 200}" ;;
          proxy:*) r="${SBX_PROXIED:-NONE}" ;;
        esac
        [ "${SBX_PROBE_DROP:-}" = "$i" ] || [ -n "${SBX_PROBE_EMPTY:-}" ] || printf '%s\t%s\n' "$i" "$r"
      fi
      [ "$arg" = agentctl-probe ] && probing=1
    done
    if [ "$probing" = 1 ]; then
      [ -n "${SBX_PROBE_NOISE:-}" ] && printf '%s\n' "$SBX_PROBE_NOISE"
      exit 0
    fi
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
        return [c.split()[0] for c in calls if c.strip()]

    @staticmethod
    def helpers(calls):
        """The helper each `sbx secret set` points the proxy at."""
        return [c.split("--command ")[1].split()[0] for c in calls if c.startswith("secret")]

    def test_an_unattended_run_gets_a_fresh_sandbox_that_is_removed_afterwards(self):
        run, calls = self.agentctl("run", "--prompt", "do it")
        self.assertEqual(run.returncode, 0, run.stderr)
        verbs = self.verbs(calls)
        self.assertLess(verbs.index("create"), verbs.index("run"))
        self.assertEqual(verbs[-1], "rm")
        # Between the agent and the removal only the look for output the run left.
        self.assertEqual(calls[verbs.index("run") + 1:-1], [f"exec {self.name(calls)} -- test -d /tmp/agentctl-output"])
        self.assertIn("--clone", next(c for c in calls if c.startswith("create")))
        self.assertEqual([Path(h).name for h in self.helpers(calls)], ["github-token"])
        self.assertTrue(any(c.endswith("-- -p do it") for c in calls if c.startswith("run")))
        self.assertFalse(list((self.tmp / "state").rglob("*.created")))

    @staticmethod
    def name(calls):
        return next(c for c in calls if c.startswith("create")).split("--name ")[1].split()[0]

    def test_the_helper_asks_for_a_token_that_outlasts_the_proxys_refresh_interval(self):
        _, calls = self.agentctl("run", "--prompt", "x")
        secret = next(c for c in calls if c.startswith("secret"))
        refresh = int(secret.split("--refresh ")[1].split()[0].rstrip("m"))
        helper = Path(secret.split("--command ")[1].split()[0]).read_text()
        min_valid = int(helper.split("--min-valid-minutes ")[1].split()[0])
        self.assertGreater(min_valid, refresh)
        self.assertLess(min_valid, 60)

    def test_two_runs_never_share_a_sandbox(self):
        self.agentctl("run", "--prompt", "one")
        _, calls = self.agentctl("run", "--prompt", "two")
        names = [c.split("--name ")[1].split()[0] for c in calls if c.startswith("create")]
        self.assertEqual(len(set(names)), 2)

    def test_read_only_is_refused_before_anything_is_created(self):
        run, calls = self.agentctl("run", "--read-only", "--prompt", "look")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("one profile", run.stderr)
        self.assertEqual(len(run.stderr.strip().splitlines()), 1, run.stderr)
        self.assertNotIn("create", self.verbs(calls))

    def test_only_one_helper_is_written_and_it_names_no_profile(self):
        _, calls = self.agentctl("run", "--prompt", "x")
        helper_dir = Path(self.helpers(calls)[0]).parent
        self.assertEqual(sorted(p.name for p in helper_dir.glob("github-token*")), ["github-token"])
        text = (helper_dir / "github-token").read_text()
        self.assertNotIn("--profile", text)
        self.assertIn('--record "$here/issued.sha256"', text)

    def test_the_helpers_of_older_versions_are_removed(self):
        helper_dir = self.tmp / "state/agent-sandbox-kit/helpers/o/r"
        helper_dir.mkdir(parents=True)
        old = ["github-token-write", "github-token-read", "issued-write.sha256", "issued-read.sha256"]
        for name in old:
            (helper_dir / name).write_text("old\n")
        run, _ = self.agentctl("run", "--prompt", "x")
        self.assertEqual(run.returncode, 0, run.stderr)
        for name in old:
            self.assertFalse((helper_dir / name).exists(), name)
        self.assertTrue((helper_dir / "github-token").exists())

    def git(self, *a):
        return subprocess.run(["git", "-C", str(self.repo), *a], check=True, capture_output=True, text=True,
                              env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")).stdout

    def test_a_run_removes_its_own_sandboxs_mirrored_refs_and_no_others(self):
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        self.git("update-ref", "refs/sandboxes/ag-other/main", "HEAD")
        for args in (("run", "--prompt", "x"), ("check",)):
            with self.subTest(args=args):
                self.log.unlink(missing_ok=True)
                run, calls = self.agentctl(*args, SBX_MIRROR=str(self.repo))
                self.assertEqual(run.returncode, 0, run.stderr)
                name = next(c for c in calls if c.startswith("create")).split("--name ")[1].split()[0]
                left = self.git("for-each-ref", "--format=%(refname)").split()
                self.assertNotIn(f"refs/sandboxes/{name}/main", left)
                self.assertIn("refs/sandboxes/ag-other/main", left)

    def test_refs_stay_when_the_sandbox_could_not_be_removed(self):
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        run, calls = self.agentctl("run", "--prompt", "x", SBX_MIRROR=str(self.repo), SBX_FAIL="rm")
        name = next(c for c in calls if c.startswith("create")).split("--name ")[1].split()[0]
        self.assertIn(f"refs/sandboxes/{name}/main", self.git("for-each-ref", "--format=%(refname)").split())

    def test_a_failure_to_remove_the_refs_warns_without_changing_the_runs_status(self):
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        run, _ = self.agentctl("run", "--prompt", "x", SBX_MIRROR=str(self.repo), SBX_MIRROR_LOCK="1")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("could not remove refs/sandboxes/", run.stderr)

    def test_clean_prunes_the_refs_sbx_kept_of_sandboxes_it_no_longer_lists(self):
        git = self.git
        git("commit", "-q", "--allow-empty", "-m", "x")
        # The kit names this repository's sandboxes ag-TAG-...; learn TAG from a run.
        _, calls = self.agentctl("run", "--prompt", "x")
        name = next(c.split("--name ")[1].split()[0] for c in calls if c.startswith("create"))
        kit = name.split("-run-")[0] + "-"                      # "ag-TAG-"
        self.log.unlink()
        for ref in (f"refs/sandboxes/{kit}gone/main", f"refs/sandboxes/{kit}gone/agent/x", f"refs/sandboxes/{kit}gone-too/main",
                    f"refs/sandboxes/{kit}alive/main", "refs/sandboxes/my-own/main", "refs/heads/keep", "refs/tags/keep"):
            git("update-ref", ref, "HEAD")
        # {kit}gone is a prefix of a listed name; only an exact name counts as listed.
        run, _ = self.agentctl("clean", SBX_LIST=f"{kit}alive {kit}gone-x")
        self.assertEqual(run.returncode, 0, run.stderr)
        left = git("for-each-ref", "--format=%(refname)").split()
        self.assertIn(f"refs/sandboxes/{kit}alive/main", left)
        self.assertIn("refs/sandboxes/my-own/main", left)        # made with plain sbx: never the kit's to prune
        self.assertIn("refs/heads/keep", left)
        self.assertIn("refs/tags/keep", left)
        self.assertFalse([r for r in left if r.startswith((f"refs/sandboxes/{kit}gone/", f"refs/sandboxes/{kit}gone-too/"))], left)
        self.assertIn("removed 3 refs/sandboxes/", run.stdout)
        self.assertIn("meant to be pushed", run.stdout)
        # Nothing left to prune: nothing is said.
        run, _ = self.agentctl("clean", SBX_LIST=f"{kit}alive")
        self.assertNotIn("refs/sandboxes/", run.stdout)

    def test_clean_prunes_nothing_when_the_sandboxes_cannot_be_listed(self):
        git = self.git
        git("commit", "-q", "--allow-empty", "-m", "x")
        _, calls = self.agentctl("run", "--prompt", "x")
        name = next(c.split("--name ")[1].split()[0] for c in calls if c.startswith("create"))
        git("update-ref", f"refs/sandboxes/{name}x/main", "HEAD")
        run, _ = self.agentctl("clean", SBX_FAIL="ls", AGENT_DAEMON_WAIT="1")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn(f"refs/sandboxes/{name}x/main", git("for-each-ref", "--format=%(refname)").split())

    def test_build_network_adds_the_registries(self):
        _, calls = self.agentctl("run", "codex", "--build-network", "--prompt", "look")
        self.assertEqual([Path(h).name for h in self.helpers(calls)], ["github-token"])
        self.assertTrue(any("registry.npmjs.org" in c and "--sandbox" in c for c in calls if c.startswith("policy")))
        self.assertTrue(any(c.endswith("-- exec look") for c in calls if c.startswith("run")))
        self.assertFalse(any(c.startswith("cp") for c in calls))  # deny rules are for Claude Code only

    def test_all_network_probes_run_in_one_exec(self):
        run, calls = self.agentctl("run", "--prompt", "x")
        self.assertEqual(run.returncode, 0, run.stderr)
        # The logged call spans lines (its script does); the probe list is on its last.
        probes = [c for c in calls if "agentctl-probe" in c]
        self.assertEqual(len(probes), 1)
        self.assertEqual(sum(c.startswith("exec ") and "sh -c" in c for c in calls), 1)  # only the probe exec
        for spec in ("proxy:https://github.com/", "proxy:https://example.com/", "proxy:https://registry.npmjs.org/",
                     "direct:https://example.com/", "direct:https://1.1.1.1/"):
            self.assertIn(spec, probes[0])

    def test_a_host_no_rule_allows_that_answers_stops_the_run(self):
        run, calls = self.agentctl("run", "--prompt", "x", SBX_PROXIED="HTTP 200")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("which no rule of this project allows", run.stderr)
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_each_probe_verdict_that_must_stop_a_run_does(self):
        cases = [
            ({"SBX_GITHUB": "NONE"}, "did not answer"),              # the allowlist does not work
            ({"SBX_DIRECT_ADDR": "HTTP 200"}, "without the proxy"),  # only the address escapes
            ({"SBX_PROBE_DROP": "5"}, "network probes"),             # a result went missing
            ({"SBX_PROBE_EMPTY": "1"}, "did not answer"),            # the probe exec printed nothing
        ]
        for env, message in cases:
            with self.subTest(env=env):
                run, calls = self.agentctl("run", "--prompt", "x", **env)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(message, run.stderr)
                self.assertEqual(self.verbs(calls)[-1], "rm")
                self.log.unlink()

    def test_noise_from_sbx_cannot_shift_a_verdict(self):
        # An extra line that looks like a result for github.com must not be taken for one.
        run, _ = self.agentctl("run", "--prompt", "x", SBX_PROBE_NOISE="HTTP 200", SBX_DIRECT_ADDR="HTTP 200")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("without the proxy", run.stderr)
        run, _ = self.agentctl("run", "--prompt", "x", SBX_PROBE_NOISE="warning: something")
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_skipping_the_probe_never_covers_an_escape_or_a_missing_result(self):
        # Skipping covers a sandbox that cannot run probes at all, nothing else.
        for env, message in (({"SBX_DIRECT_ADDR": "HTTP 200"}, "without the proxy"),
                             ({"SBX_PROBE_DROP": "5"}, "network probes")):
            with self.subTest(env=env):
                run, _ = self.agentctl("run", "--prompt", "x", AGENT_SKIP_NETWORK_PROBE="1", **env)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(message, run.stderr)

    def test_a_failed_token_or_settings_step_still_stops_the_start(self):
        for verb, message in (("secret", "no GitHub token"), ("cp", "Claude Code settings")):
            with self.subTest(verb=verb):
                run, calls = self.agentctl("run", "--prompt", "x", SBX_FAIL=verb)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(message, run.stderr)
                self.assertNotIn("run", self.verbs(calls))   # the agent never started
                self.assertEqual(self.verbs(calls)[-1], "rm")
                self.log.unlink()

    def test_a_start_stopped_by_the_probes_stops_the_token_step_before_removal(self):
        # A slow `secret set` must not outlive a start the probes stopped.
        run, _ = self.agentctl("run", "--prompt", "x", SBX_DIRECT="HTTP 200", SBX_SLOW_SECRET="2")
        self.assertNotEqual(run.returncode, 0)
        time.sleep(3)   # long enough for a step left running to finish
        calls = self.log.read_text().splitlines()
        self.assertNotIn("secret-done", calls)
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_build_rules_are_in_place_before_the_token_and_settings_start(self):
        _, calls = self.agentctl("run", "--build-network", "--prompt", "x")
        last_rule = max(i for i, c in enumerate(calls) if c.startswith("policy allow network") and "--sandbox" in c)
        self.assertLess(last_rule, next(i for i, c in enumerate(calls) if c.startswith("secret")))

    def test_with_build_network_the_registry_is_not_expected_to_be_blocked(self):
        _, calls = self.agentctl("run", "--build-network", "--prompt", "x")
        probe = next(c for c in calls if "agentctl-probe" in c)
        self.assertNotIn("registry.npmjs.org", probe)

    def test_timing_is_reported_only_when_asked(self):
        run, _ = self.agentctl("run", "--prompt", "x")
        self.assertNotIn("timing:", run.stderr)
        run, _ = self.agentctl("run", "--prompt", "x", AGENT_TIMING="1")
        self.assertEqual(run.returncode, 0, run.stderr)
        for step in ("sbx create", "network probes", "secret set", "sandbox ready"):
            self.assertIn(step, run.stderr)

    def test_by_default_a_run_opens_a_shell_in_the_sandbox_and_removes_it_afterwards(self):
        run, calls = self.agentctl("run", "codex")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("run", self.verbs(calls))  # the agent is not started for you
        shell = [c for c in calls if c.startswith("exec -it")]
        self.assertEqual(len(shell), 1)
        self.assertIn("exec bash -l", shell[0])
        self.assertIn("codex", run.stdout)            # how to start the agent
        self.assertIn("-- bash -l", run.stdout)       # how to get a second terminal in, as the run does it
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_with_agent_the_run_starts_the_agent_interactively_and_still_removes_it(self):
        run, calls = self.agentctl("run", "--agent")
        self.assertEqual(run.returncode, 0, run.stderr)
        interactive = [c for c in calls if c.startswith("run")]
        self.assertEqual(len(interactive), 1)
        self.assertNotIn(" -- ", interactive[0])
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_agent_and_prompt_together_are_refused(self):
        run, calls = self.agentctl("run", "--agent", "--prompt", "x")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("create", self.verbs(calls))

    def test_a_failed_secret_stops_before_the_agent_runs_and_the_sandbox_is_removed(self):
        run, calls = self.agentctl("run", "--prompt", "x", SBX_FAIL="secret")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("run", self.verbs(calls))
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_a_failed_create_removes_what_it_may_have_half_made_and_nothing_else(self):
        run, calls = self.agentctl("run", "--prompt", "x", SBX_FAIL="create")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("run", self.verbs(calls))
        created = next(c for c in calls if c.startswith("create")).split("--name ")[1].split()[0]
        self.assertEqual([c for c in calls if c.startswith("rm")], [f"rm --force {created}"])

    def test_leftovers_are_reported_not_removed_and_clean_removes_only_those_that_exist(self):
        logs = self.tmp / "state/agent-sandbox-kit/logs/o/r"
        logs.mkdir(parents=True)
        (logs / "run.aaaaaa").write_text("ag-left-behind\n")
        (logs / "run.bbbbbb").write_text("ag-already-gone\n")
        (logs / "run.cccccc").write_text("")  # a run that never got a name
        run, calls = self.agentctl("run", "--prompt", "x")
        self.assertIn("ag-left-behind", run.stderr)
        self.assertIn("agentctl clean", run.stderr)
        self.assertNotIn("rm --force ag-left-behind", calls)  # a run never removes another's sandbox
        self.log.unlink()
        run, calls = self.agentctl("clean", SBX_LIST="ag-left-behind other")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual([c for c in calls if c.startswith("rm")], ["rm --force ag-left-behind"])
        self.assertEqual(sorted(p.name for p in logs.glob("run.*")), [])

    def test_repositories_whose_names_differ_only_around_a_dash_get_different_helpers(self):
        subprocess.run(["git", "-C", str(self.repo), "remote", "set-url", "origin", "https://github.com/acme-web/app.git"], check=True)
        self.agentctl("run", "--prompt", "x")
        subprocess.run(["git", "-C", str(self.repo), "remote", "set-url", "origin", "https://github.com/acme/web-app.git"], check=True)
        _, calls = self.agentctl("run", "--prompt", "x")
        helpers = {c.split("--command ")[1].split()[0] for c in calls if c.startswith("secret")}
        self.assertEqual(len(helpers), 2)
        for helper in helpers:
            repository = (Path(helper).parent / "repository").read_text().strip()
            self.assertIn(repository, ("acme-web/app", "acme/web-app"))
            self.assertNotIn(repository, Path(helper).read_text())  # the name is data, never script text

    def test_a_repository_cannot_run_code_on_the_host_through_its_git_configuration(self):
        marker = self.tmp / "ran"
        hook = self.tmp / "fsmonitor.sh"
        hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
        hook.chmod(0o755)
        subprocess.run(["git", "-C", str(self.repo), "config", "core.fsmonitor", str(hook)], check=True)
        self.agentctl("run", "--prompt", "x")
        self.assertFalse(marker.exists())

    def test_an_origin_that_is_not_a_plain_github_url_is_refused_before_anything_runs(self):
        for url in ["https://github.com/o/`touch${IFS}/tmp/pwned`", "https://user:ghp_x@github.com/o/r.git"]:
            subprocess.run(["git", "-C", str(self.repo), "remote", "set-url", "origin", url], check=True)
            run, calls = self.agentctl("run", "--prompt", "x")
            self.assertNotEqual(run.returncode, 0, url)
            self.assertNotIn("create", self.verbs(calls), url)

    def test_credentials_in_the_git_configuration_stop_the_run(self):
        for key, value in [("http.https://github.com/.extraheader", "AUTHORIZATION: x"),
                           ("url.https://ghp_x@github.com/.insteadOf", "https://github.com/"),
                           ("credential.helper", "!f() { echo password=ghp_x; }; f"),
                           ("remote.origin.pushurl", "ghp_x@github.com:o/r.git")]:
            subprocess.run(["git", "-C", str(self.repo), "config", key, value], check=True)
            run, calls = self.agentctl("run", "--prompt", "x")
            self.assertNotEqual(run.returncode, 0, key)
            self.assertNotIn("run", self.verbs(calls), key)
            subprocess.run(["git", "-C", str(self.repo), "config", "--unset", key], check=True)

    def test_an_ssh_origin_beside_another_remote_is_fine(self):
        subprocess.run(["git", "-C", str(self.repo), "remote", "set-url", "origin", "git@github.com:o/r.git"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "mirror", "https://example.org/o/r.git"], check=True)
        run, _ = self.agentctl("run", "--prompt", "x")
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_your_global_git_configuration_is_not_held_against_the_repository(self):
        (self.tmp / ".gitconfig").write_text('[http "https://github.com/"]\n\textraheader = AUTHORIZATION: x\n')
        run, _ = self.agentctl("run", "--prompt", "x")
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_a_refusal_from_whatever_answers_in_the_proxys_place_is_not_an_escape(self):
        run, _ = self.agentctl("run", "--prompt", "x", SBX_DIRECT="HTTP 403")
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_a_vm_that_reaches_the_internet_around_the_proxy_is_not_used(self):
        run, calls = self.agentctl("run", "--prompt", "x", SBX_DIRECT="HTTP 200")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("run", self.verbs(calls))
        self.assertEqual(self.verbs(calls)[-1], "rm")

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
        # The same token as a run: there is only one.
        self.assertEqual([Path(h).name for h in self.helpers(calls)], ["github-token"])
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_bad_options_are_refused_before_anything_is_created(self):
        for args in (["run", "gpt"], ["run", "--label", "Bad Label"], ["run", "--settings", "/nonexistent"], ["run", "--what"]):
            run, calls = self.agentctl(*args)
            self.assertNotEqual(run.returncode, 0, args)
            self.assertNotIn("create", self.verbs(calls), args)



class RunOptionTests(unittest.TestCase):
    """`agentctl run` options: a prompt from a file, no token, MCP servers, output handed back, JSON."""

    setUp = SbxTests.setUp
    agentctl = SbxTests.agentctl
    verbs = SbxTests.verbs
    name = staticmethod(SbxTests.name)

    def run_line(self, calls):
        return next(c for c in calls if c.startswith("run "))

    def test_a_prompt_file_reaches_the_harness_as_the_prompt_text_does(self):
        prompt = self.tmp / "prompt.txt"
        prompt.write_text("do it\nand then stop\n")
        run, calls = self.agentctl("run", "--prompt-file", str(prompt))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(calls[calls.index(next(c for c in calls if c.startswith("run "))) + 1], "and then stop")
        self.assertTrue(self.run_line(calls).endswith("-- -p do it"))
        self.assertEqual(self.verbs(calls)[-1], "rm")
        _, calls2 = self.agentctl("run", "codex", "--prompt-file", str(prompt))
        self.assertIn("-- exec do it", [c for c in calls2 if c.startswith("run ")][-1])

    def test_a_prompt_file_is_one_argument(self):
        # The fake logs "$*"; a prompt split into words would look the same, so count them.
        bin_sbx = self.tmp / "bin" / "sbx"
        bin_sbx.write_text(bin_sbx.read_text().replace(
            'printf \'%s\\n\' "$*" >> "$SBX_LOG"',
            'printf \'%s\\n\' "$*" >> "$SBX_LOG"; [ "$1" = run ] && echo "argc=$#" >> "$SBX_LOG"', 1))
        prompt = self.tmp / "prompt.txt"
        prompt.write_text("three words here")
        run, calls = self.agentctl("run", "--prompt-file", str(prompt))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("argc=6", calls)     # run --name NAME -- -p PROMPT

    def test_prompt_file_is_refused_with_prompt_or_agent_and_when_unreadable(self):
        prompt = self.tmp / "prompt.txt"
        prompt.write_text("x")
        unreadable = self.tmp / "secret-prompt.txt"
        unreadable.write_text("x")
        unreadable.chmod(0)
        cases = [["--prompt-file", str(prompt), "--prompt", "x"], ["--prompt", "x", "--prompt-file", str(prompt)],
                 ["--agent", "--prompt-file", str(prompt)], ["--prompt-file", str(prompt), "--agent"],
                 ["--prompt-file", str(self.tmp / "missing.txt")], ["--prompt-file", str(self.tmp)],
                 ["--prompt-file"]]
        if os.geteuid() != 0:   # root reads any file
            cases.append(["--prompt-file", str(unreadable)])
        for args in cases:
            with self.subTest(args=args):
                run, calls = self.agentctl("run", *args)
                self.assertNotEqual(run.returncode, 0)
                self.assertNotIn("create", self.verbs(calls))

    def test_no_token_sets_no_secret_writes_no_helper_and_says_token_none(self):
        app = Path(self.env["AGENT_APP_DIR"])
        shutil.rmtree(app)    # no App is needed without a token
        run, calls = self.agentctl("run", "--no-token", "--prompt", "x")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(any(c.startswith("secret set") for c in calls))
        self.assertFalse(list((self.tmp / "state").rglob("github-token")))
        self.assertIn("token=none", run.stderr)
        log = Path(run.stdout.split("log: ")[1].split()[0])
        self.assertIn("token=none", log.read_text())
        self.assertTrue(any(c.startswith(f"exec {self.name(calls)} -- sh -lc ") for c in calls))
        self.assertTrue(any(c.endswith(" agentctl-ghprobe o/r") for c in calls))    # the GitHub probe, for the repository
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_with_a_token_the_start_line_says_so(self):
        run, calls = self.agentctl("run", "--prompt", "x")
        self.assertIn("token=app", run.stderr)
        self.assertIn("secret", self.verbs(calls))

    def test_no_token_runs_with_a_placeholder_github_refuses(self):
        # sbx sets a GH_TOKEN placeholder in every sandbox; being set is no reason to stop.
        run, calls = self.agentctl("run", "--no-token", "--prompt", "x", SBX_ENV_TOKEN="p" * 40, SBX_GH_PROBE="401")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("run", self.verbs(calls))
        self.assertNotIn("p" * 40, run.stderr + run.stdout)

    def test_no_token_stops_when_github_accepts_the_sandboxs_token(self):
        run, calls = self.agentctl("run", "--no-token", "--prompt", "x", SBX_ENV_TOKEN="ghs_x", SBX_GH_PROBE="200")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("GitHub accepts its GH_TOKEN", run.stderr)
        self.assertIn("sbx secret ls", run.stderr)
        self.assertNotIn("ghs_x", run.stderr)
        self.assertNotIn("run", self.verbs(calls))
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_no_token_stops_when_it_cannot_confirm_there_is_no_credential(self):
        for env in ({"SBX_ENV_TOKEN": "p", "SBX_GH_PROBE": "000"}, {"SBX_ENV_TOKEN": "p", "SBX_GH_PROBE": "503"},
                    {"SBX_ENV_TOKEN": "p", "SBX_GH_PROBE": "403"}, {"SBX_ENV_TOKEN": "p", "SBX_GH_GIT": "403"},
                    {"SBX_GH_BARE": "000"}, {"SBX_GH_GIT_BARE": "302"}, {"SBX_GH_TOOLS": "curl older than 7.55"},
                    {"SBX_ENV_TOKEN": "p", "SBX_GH_SILENT": "1"}):
            with self.subTest(env=env):
                self.log.unlink(missing_ok=True)
                run, calls = self.agentctl("run", "--no-token", "--prompt", "x", **env)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("cannot confirm that sandbox", run.stderr)
                self.assertNotIn("run", self.verbs(calls))
                self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_no_token_stops_when_a_request_without_a_token_is_accepted(self):
        for env in ({"SBX_GH_BARE": "200"}, {"SBX_GH_GIT_BARE": "200"}):
            with self.subTest(env=env):
                self.log.unlink(missing_ok=True)
                run, calls = self.agentctl("run", "--no-token", "--prompt", "x", SBX_ENV_TOKEN="p", **env)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("the proxy adds one on its own", run.stderr)
                self.assertNotIn("run", self.verbs(calls))
                self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_no_token_stops_when_git_accepts_the_sandboxs_token(self):
        run, calls = self.agentctl("run", "--no-token", "--prompt", "x", SBX_ENV_TOKEN="p", SBX_GH_GIT="200")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("accepts its GH_TOKEN (git over https to github.com/o/r)", run.stderr)
        self.assertNotIn("run", self.verbs(calls))

    def test_check_keeps_the_token(self):
        run, calls = self.agentctl("check")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("secret", self.verbs(calls))

    def test_mcp_servers_reach_create_as_static_mcp(self):
        run, calls = self.agentctl("run", "--mcp", "host-tools", "--mcp", "a1", "--prompt", "x")
        self.assertEqual(run.returncode, 0, run.stderr)
        create = next(c for c in calls if c.startswith("create"))
        self.assertIn("--static-mcp host-tools --static-mcp a1 claude .", create)
        self.assertIn("mcp=host-tools,a1", run.stderr)
        _, calls = self.agentctl("run", "--prompt", "x")
        self.assertNotIn("--static-mcp", [c for c in calls if c.startswith("create")][-1])

    DIGEST = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

    def test_a_template_reaches_create_and_the_start_line(self):
        for ref in ("docker.io/acme/agent-node@" + self.DIGEST, "acme/agent-node@" + self.DIGEST,
                    "localhost:5000/n:v2@" + self.DIGEST, "agent-node:v1"):
            with self.subTest(ref=ref):
                self.log.unlink(missing_ok=True)
                run, calls = self.agentctl("run", "--template", ref, "--mcp", "a1", "--prompt", "x",
                                           SBX_TEMPLATES="agent-node v1")
                self.assertEqual(run.returncode, 0, run.stderr)
                create = next(c for c in calls if c.startswith("create"))
                self.assertIn(f"--template {ref} --static-mcp a1 claude .", create)
                self.assertIn(f"template={ref}", run.stderr)

    def test_a_local_template_is_one_sbx_lists_in_either_form(self):
        for listing in ("agent-node v1", "agent-node:v1 2026-11-29"):
            with self.subTest(listing=listing):
                run, _ = self.agentctl("run", "--template", "agent-node:v1", "--prompt", "x", SBX_TEMPLATES=listing)
                self.assertEqual(run.returncode, 0, run.stderr)

    def test_without_a_template_create_uses_the_harness_default(self):
        for cmd in (("run", "--prompt", "x"), ("check",)):
            with self.subTest(cmd=cmd):
                self.log.unlink(missing_ok=True)
                run, calls = self.agentctl(*cmd, AGENT_RUN_TEMPLATE="agent-node:v1", SBX_TEMPLATES="agent-node v1")
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertNotIn("--template", next(c for c in calls if c.startswith("create")))
                self.assertNotIn("template=", run.stderr)

    def test_a_template_must_be_pinned_by_digest(self):
        # Docker reads a name with no host as Docker Hub's: those need a digest too.
        for bad in ("docker.io/acme/agent-node:v1", "ghcr.io/acme/n", "localhost:5000/n:latest",
                    "acme/x:v1", "library/ubuntu", "docker/sandbox-templates:claude-code"):
            with self.subTest(bad=bad):
                self.log.unlink(missing_ok=True)
                run, calls = self.agentctl("run", "--template", bad, "--prompt", "x")
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("pinned by digest", run.stderr)
                self.assertNotIn("create", self.verbs(calls))

    def test_a_short_name_sbx_does_not_list_needs_a_digest(self):
        for env in ({}, {"SBX_TEMPLATES": "other v1\nagent-node v2"}, {"SBX_FAIL": "template"},
                    {"SBX_TEMPLATES": "base agent-node:v1"}):
            with self.subTest(env=env):
                self.log.unlink(missing_ok=True)
                run, calls = self.agentctl("run", "--template", "agent-node:v1", "--prompt", "x", **env)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("sbx template ls", run.stderr)
                self.assertNotIn("create", self.verbs(calls))
        # Only NAME:TAG, or NAME and TAG, count: not a tag, a date or a name without its tag.
        for ref, listing in (("agent-node", "agent-node v1"), ("v1", "agent-node v1"),
                             ("2026-11-29", "agent-node:v1 2026-11-29"), ("template", "")):
            with self.subTest(ref=ref, listing=listing):
                self.log.unlink(missing_ok=True)
                run, calls = self.agentctl("run", "--template", ref, "--prompt", "x", SBX_TEMPLATES=listing)
                self.assertNotEqual(run.returncode, 0)
                self.assertNotIn("create", self.verbs(calls))
        run, _ = self.agentctl("run", "--template", "agent-node", "--prompt", "x", SBX_TEMPLATES="agent-node latest")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.log.unlink(missing_ok=True)
        run, calls = self.agentctl("run", "--template", "node:22", "--prompt", "x")
        self.assertIn("pinned by digest", run.stderr)
        self.assertNotIn("create", self.verbs(calls))

    def test_bad_template_references_are_refused_before_anything_is_created(self):
        for bad in ("-x", "Agent", "a b", "a;rm", "a$(id)", "x" * 256, "docker.io/acme/n@sha256:abc",
                    f"docker.io/x@{self.DIGEST}@{self.DIGEST}", "a::b"):
            with self.subTest(bad=bad):
                self.log.unlink(missing_ok=True)
                run, calls = self.agentctl("run", "--template", bad, "--prompt", "x")
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("not an image reference", run.stderr)
                self.assertNotIn("create", self.verbs(calls))
        self.log.unlink(missing_ok=True)
        run, calls = self.agentctl("run", "--template", "", "--prompt", "x")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("create", self.verbs(calls))

    def test_check_runs_the_boundary_checks_in_a_template(self):
        run, calls = self.agentctl("check", "codex", "--template", "agent-node:v1", SBX_TEMPLATES="agent-node v1")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--template agent-node:v1 codex .", next(c for c in calls if c.startswith("create")))
        self.log.unlink(missing_ok=True)
        run, calls = self.agentctl("check", "--template", "docker.io/acme/n:v1")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("pinned by digest", run.stderr)
        self.assertNotIn("create", self.verbs(calls))

    def test_bad_mcp_names_are_refused_before_anything_is_created(self):
        for bad in ("Host", "-x", "a b", "a/b", "x" * 41, "a;rm", ""):
            with self.subTest(bad=bad):
                run, calls = self.agentctl("run", "--mcp", bad, "--prompt", "x")
                self.assertNotEqual(run.returncode, 0)
                self.assertNotIn("create", self.verbs(calls))

    def output_dir(self, **files):
        src = self.tmp / "sandbox-output"
        src.mkdir()
        for rel, text in files.items():
            (src / rel).parent.mkdir(parents=True, exist_ok=True)
            (src / rel).write_text(text)
        return src

    def test_output_is_copied_to_the_log_folder_before_removal_in_every_mode(self):
        for args in (["--prompt", "x"], ["--agent"], []):
            with self.subTest(args=args):
                src = self.output_dir(**{"result.txt": "done\n", "sub/more.json": "{}"})
                run, calls = self.agentctl("run", "--label", "job", *args, SBX_OUTPUT=str(src))
                self.assertEqual(run.returncode, 0, run.stderr)
                name = self.name(calls)
                stamp = name.rsplit("-", 1)[1]
                dest = self.tmp / f"state/agent-sandbox-kit/logs/o/r/job-claude-{stamp}.out"
                self.assertIn(f"output: {dest}", run.stdout)
                self.assertEqual((dest / "result.txt").read_text(), "done\n")
                self.assertEqual((dest / "sub/more.json").read_text(), "{}")
                self.assertEqual(oct(dest.stat().st_mode & 0o777), "0o700")
                self.assertFalse((dest / "result.txt").stat().st_mode & 0o111)
                copy = calls.index(f"exec {name} -- tar -C /tmp/agentctl-output -cf - .")
                self.assertLess(copy, calls.index(f"rm --force {name}"))
                self.assertFalse(list(dest.parent.glob(".out.*")))
                shutil.rmtree(src)
                self.log.unlink()

    def test_no_output_folder_means_no_copy_and_no_output_line(self):
        run, calls = self.agentctl("run", "--prompt", "x")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(any("tar -C /tmp/agentctl-output" in c for c in calls))
        self.assertNotIn("output:", run.stdout)

    def test_a_failed_copy_warns_and_keeps_the_runs_status(self):
        src = self.output_dir(**{"a.txt": "x"})
        run, calls = self.agentctl("run", "--prompt", "x", SBX_OUTPUT=str(src), SBX_OUTPUT_FAIL="1")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("output was not copied", run.stderr)
        self.assertEqual(self.verbs(calls)[-1], "rm")
        self.assertFalse(list((self.tmp / "state").rglob("*.out")))
        self.assertFalse(list((self.tmp / "state").rglob(".out.*")))
        # A failing agent keeps its own status too.
        run, _ = self.agentctl("run", "--prompt", "x", SBX_OUTPUT=str(src), SBX_OUTPUT_FAIL="1", SBX_FAIL="run")
        self.assertEqual(run.returncode, 1, run.stderr)

    def test_links_and_other_special_files_in_the_output_are_removed_with_a_warning(self):
        src = self.output_dir(**{"keep.txt": "x"})
        outside = self.tmp / "outside"
        outside.mkdir()
        (src / "to-file").symlink_to(self.tmp / "app" / "key.pem")
        (src / "to-dir").symlink_to(outside)
        os.mkfifo(src / "pipe")
        run, calls = self.agentctl("run", "--prompt", "x", SBX_OUTPUT=str(src))
        self.assertEqual(run.returncode, 0, run.stderr)
        dest = Path(run.stdout.split("output: ")[1].split()[0])
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ["keep.txt"])
        for entry in ("to-file", "to-dir", "pipe"):
            self.assertIn(f"skipped {entry}", run.stderr)

    def test_output_over_50_mb_is_not_kept(self):
        src = self.output_dir()
        with open(src / "big.bin", "wb") as f:
            f.truncate(51 * 1024 * 1024)     # sparse: du in the sandbox sees little, the stream does not
        run, calls = self.agentctl("run", "--prompt", "x", SBX_OUTPUT=str(src))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("over 50 MB", run.stderr)
        self.assertNotIn("output:", run.stdout)
        self.assertFalse(list((self.tmp / "state").rglob("*.out")))
        self.assertFalse(list((self.tmp / "state").rglob(".out.*")))
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_output_the_sandbox_says_is_too_big_is_not_even_streamed(self):
        src = self.output_dir(**{"a.txt": "x"})
        run, calls = self.agentctl("run", "--prompt", "x", SBX_OUTPUT=str(src), SBX_DU="60000")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("in the sandbox, over 50 MB", run.stderr)
        self.assertFalse(any("tar -C" in c for c in calls))
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_a_crafted_archive_cannot_place_anything_outside_or_anything_but_files(self):
        import io
        crafted = self.tmp / "crafted.tar"
        with tarfile.open(crafted, "w", format=tarfile.GNU_FORMAT) as t:
            def add(name, data=b"x", **kw):
                info = tarfile.TarInfo(name)
                for k, v in kw.items():
                    setattr(info, k, v)
                info.size = len(data) if info.isreg() else 0
                t.addfile(info, io.BytesIO(data) if info.isreg() else None)
            add("./ok.txt", b"fine")
            add("../escape.txt")
            add("/abs.txt")
            add("./sub/../../up.txt")
            add("./hard", type=tarfile.LNKTYPE, linkname="/etc/passwd")
            add("./sym", type=tarfile.SYMTYPE, linkname="/etc")
            add("./dev", type=tarfile.CHRTYPE, devmajor=1, devminor=3)
            add("./exe.sh", b"#!/bin/sh\n", mode=0o4755)
            add("./sparse", type=tarfile.GNUTYPE_SPARSE)
        src = self.output_dir()
        run, _ = self.agentctl("run", "--prompt", "x", SBX_OUTPUT=str(src), SBX_OUTPUT_TAR=str(crafted))
        self.assertEqual(run.returncode, 0, run.stderr)
        dest = Path(run.stdout.split("output: ")[1].split()[0])
        self.assertEqual(sorted(p.name for p in dest.rglob("*")), ["exe.sh", "ok.txt"])
        self.assertEqual((dest / "ok.txt").read_text(), "fine")
        self.assertEqual(oct((dest / "exe.sh").stat().st_mode & 0o7777), "0o600")
        for name in ("escape.txt", "abs.txt", "up.txt"):
            self.assertFalse(list(self.tmp.rglob(name)), name)
        self.assertIn("skipped sparse", run.stderr)
        self.assertEqual(run.stderr.count("skipped"), 7, run.stderr)

    def test_a_copy_that_hangs_is_cut_off_and_the_sandbox_still_removed(self):
        src = self.output_dir(**{"a.txt": "x"})
        began = time.monotonic()
        run, calls = self.agentctl("run", "--prompt", "x", SBX_OUTPUT=str(src), SBX_OUTPUT_HANG="30",
                                   AGENT_OUTPUT_TIMEOUT="2")
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("longer than 2 s", run.stderr)
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_a_removal_that_hangs_is_stopped_with_a_warning_that_names_clean(self):
        began = time.monotonic()
        run, _ = self.agentctl("run", "--prompt", "x", SBX_RM_HANG="30", AGENT_RM_TIMEOUT="2")
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual(run.returncode, 0, run.stderr)      # the run's own status
        self.assertIn("did not finish within 2 s", run.stderr)
        self.assertIn("agentctl clean", run.stderr)
        # Its record stays, so that the next run lists it and clean removes it.
        self.assertTrue(list((self.tmp / "state").rglob("run.??????")))

    def test_sbx_rm_runs_with_the_default_signal_dispositions(self):
        # cleanup ignores TERM; the removal it starts must not inherit that.
        probe = self.tmp / "sigign"
        bin_sbx = self.tmp / "bin" / "sbx"
        bin_sbx.write_text(bin_sbx.read_text().replace(
            "case \"$1\" in\n  ls)",
            "[ \"$1\" = rm ] && grep SigIgn /proc/$$/status > \"$SBX_SIGIGN\"\ncase \"$1\" in\n  ls)", 1))
        if not Path("/proc/self/status").exists():
            self.skipTest("needs /proc")
        run, _ = self.agentctl("run", "--prompt", "x", SBX_SIGIGN=str(probe))
        self.assertEqual(run.returncode, 0, run.stderr)
        ignored = int(probe.read_text().split()[1], 16)
        for sig in (signal.SIGTERM, signal.SIGHUP):
            self.assertFalse(ignored & (1 << (sig - 1)), sig)

    def popen(self, *args, **env):
        return subprocess.Popen(["python3", "-I", str(ROOT / "tools/run.py"), *args], cwd=self.repo,
                                env=dict(self.env, **env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def wait_for_call(self, text, seconds=20):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.log.exists() and text in self.log.read_text():
                return
            time.sleep(0.1)
        self.fail(f"no call with {text!r}")

    def test_a_signal_during_the_copy_does_not_stop_the_removal(self):
        src = self.output_dir(**{"a.txt": "x"})
        proc = self.popen("run", "--prompt", "x", SBX_OUTPUT=str(src), SBX_OUTPUT_HANG="30", AGENT_OUTPUT_TIMEOUT="3")
        self.wait_for_call("tar -C /tmp/agentctl-output")
        proc.send_signal(signal.SIGTERM)
        proc.send_signal(signal.SIGHUP)
        proc.communicate(timeout=30)
        self.assertEqual(self.verbs(self.log.read_text().splitlines())[-1], "rm")

    def test_json_prints_one_line_on_stdout_after_removal(self):
        import json
        src = self.output_dir(**{"a.txt": "x"})
        run, calls = self.agentctl("run", "--json", "--no-token", "--label", "j1", "--prompt", "x", SBX_OUTPUT=str(src))
        self.assertEqual(run.returncode, 0, run.stderr)
        lines = run.stdout.splitlines()
        self.assertEqual(len(lines), 1, run.stdout)
        data = json.loads(lines[0])
        self.assertEqual(list(data), ["sandbox", "harness", "label", "token", "log", "output", "status"])
        self.assertEqual(data["sandbox"], self.name(calls))
        self.assertEqual((data["harness"], data["label"], data["token"], data["status"]), ("claude", "j1", False, 0))
        self.assertTrue(Path(data["log"]).is_file())
        self.assertTrue((Path(data["output"]) / "a.txt").is_file())
        self.assertIn("log: ", run.stderr)           # the rest went to stderr
        self.assertIn("output: ", run.stderr)

    def test_json_keeps_the_exit_status_and_reports_it_with_no_output(self):
        import json
        prompt = self.tmp / "p.txt"
        prompt.write_text("x")
        run, _ = self.agentctl("run", "codex", "--json", "--prompt-file", str(prompt), SBX_FAIL="run")
        self.assertEqual(run.returncode, 1)
        data = json.loads(run.stdout)
        self.assertEqual((data["status"], data["output"], data["token"], data["harness"]), (1, None, True, "codex"))

    def null_json(self, run, status=1):
        import json
        lines = run.stdout.splitlines()
        self.assertEqual(len(lines), 1, run.stdout + run.stderr)
        data = json.loads(lines[0])
        self.assertEqual(data["status"], status)
        self.assertEqual(run.returncode, status)
        return data

    def test_json_is_printed_for_a_run_refused_before_a_sandbox_is_named(self):
        cases = [(["--json"], "needs --prompt"), (["--json", "--agent"], "needs --prompt"),
                 (["--json", "--prompt", "x", "--what"], "unknown option"),
                 (["--json", "--prompt", "x", "--mcp", "Bad"], "not an MCP server name")]
        for args, message in cases:
            with self.subTest(args=args):
                run, calls = self.agentctl("run", *args)
                data = self.null_json(run)
                self.assertIsNone(data["sandbox"])
                self.assertIn(message, run.stderr)
                self.assertNotIn("create", self.verbs(calls))
        # A refused repository, and a missing App.
        # (The tree is checked once the sandbox is named, just before it is created.)
        (self.repo / ".env").write_text("x\n")
        self.log.unlink(missing_ok=True)
        run, calls = self.agentctl("run", "--json", "--prompt", "x")
        self.null_json(run)
        self.assertNotIn("create", self.verbs(calls))
        (self.repo / ".env").unlink()
        shutil.rmtree(self.env["AGENT_APP_DIR"])
        run, _ = self.agentctl("run", "--json", "--prompt", "x")
        data = self.null_json(run)
        self.assertEqual((data["sandbox"], data["harness"], data["token"]), (None, "claude", True))

    def test_json_is_printed_when_the_start_fails(self):
        run, calls = self.agentctl("run", "--json", "--prompt", "x", SBX_FAIL="create")
        data = self.null_json(run)
        self.assertEqual(data["sandbox"], self.name(calls))
        self.assertEqual(self.verbs(calls)[-1], "rm")

    def test_json_is_printed_when_the_run_is_terminated_and_the_sandbox_is_removed(self):
        import json
        proc = self.popen("run", "--json", "--prompt", "x", SBX_SLOW_RUN="60")
        self.wait_for_call("run --name")
        began = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=30)
        self.assertLess(time.monotonic() - began, 20)
        data = json.loads(out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertEqual(data["status"], 143, err)
        self.assertEqual(proc.returncode, 143)
        self.assertTrue(data["sandbox"].startswith("ag-"))
        self.assertEqual(self.verbs(self.log.read_text().splitlines())[-1], "rm")

    def test_json_stdout_is_not_held_open_by_anything_the_run_started(self):
        # A child left running would keep the pipe open and communicate() waiting.
        proc = self.popen("run", "--json", "--prompt", "x")
        began = time.monotonic()
        out, _ = proc.communicate(timeout=30)
        self.assertLess(time.monotonic() - began, 20)
        self.assertEqual(len(out.splitlines()), 1)

    def test_a_prompt_that_starts_with_a_dash_is_refused(self):
        prompt = self.tmp / "p.txt"
        prompt.write_text("\n  --dangerously-skip-permissions\n")
        for args in (["--prompt", "--dangerously-skip-permissions"], ["--prompt", "  -x"], ["--prompt-file", str(prompt)]):
            with self.subTest(args=args):
                run, calls = self.agentctl("run", *args)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("may not start with -", run.stderr)
                self.assertNotIn("create", self.verbs(calls))
        run, _ = self.agentctl("run", "--prompt", "fix a-b and --flags")
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_no_token_is_refused_while_a_github_secret_applies_to_every_sandbox(self):
        for secrets in ("NAME     SCOPE\ngithub   global", "GitHub (all sandboxes)"):
            with self.subTest(secrets=secrets):
                run, calls = self.agentctl("run", "--no-token", "--prompt", "x", SBX_SECRETS=secrets)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("every sandbox", run.stderr)
                self.assertNotIn("create", self.verbs(calls))
                self.log.unlink()
        run, calls = self.agentctl("run", "--no-token", "--prompt", "x", SBX_FAIL="secret")
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("create", self.verbs(calls))
        self.log.unlink()
        # A secret of another run's sandbox, or another service's, is no obstacle.
        run, calls = self.agentctl("run", "--no-token", "--prompt", "x",
                                   SBX_SECRETS="NAME SCOPE\ngithub ag-r-123456-run-claude-abc\nopenai global")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("secret ls", calls)
        self.assertFalse(any(c.startswith("secret set") for c in calls))

    def test_a_repeated_mcp_name_is_passed_once(self):
        run, calls = self.agentctl("run", "--mcp", "a1", "--mcp", "b2", "--mcp", "a1", "--prompt", "x")
        self.assertEqual(run.returncode, 0, run.stderr)
        create = next(c for c in calls if c.startswith("create"))
        self.assertEqual(create.count("--static-mcp"), 2)
        self.assertIn("--static-mcp a1 --static-mcp b2 claude", create)



# Stands for curl inside the sandbox: records each call's arguments (one per line, a
# "--" line after each call) and standard input, and answers with the HTTP code that
# STUB_API / STUB_GIT give for a request with an Authorization header and STUB_API_BARE
# / STUB_GIT_BARE for one without (default 401). STUB_VERSION: what --version says.
STUB_CURL = r"""#!/bin/sh
printf '%s\n' "$@" -- >> "$STUB_DIR/argv"
for a; do [ "$a" = --version ] && { printf 'curl %s (x86_64-pc-linux-gnu)\n' "${STUB_VERSION:-8.5.0}"; exit 0; }; done
input="$(cat)"; printf '%s\n--\n' "$input" >> "$STUB_DIR/stdin"
url=""; for a; do url="$a"; done
case "$url" in *info/refs*) kind=GIT ;; *) kind=API ;; esac
case "$input" in Authorization:*) ;; *) kind="${kind}_BARE" ;; esac
eval "printf '%s' \"\${STUB_$kind:-401}\""
"""


class GithubProbeScriptTests(unittest.TestCase):
    """sandbox/github-probe.sh itself, with a stub curl: what it asks and what it reveals."""

    TOKEN = "ghs_" + "Z" * 36
    OTHER = "github_pat_" + "Y" * 30

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        (self.tmp / "curl").write_text(STUB_CURL)
        (self.tmp / "curl").chmod(0o755)

    def probe(self, **env):
        base = {k: v for k, v in os.environ.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
        run = subprocess.run(["sh", "-c", (ROOT / "sandbox/github-probe.sh").read_text(), "agentctl-ghprobe", "o/r"],
                             env=dict(base, PATH=f"{self.tmp}:{os.environ['PATH']}", STUB_DIR=str(self.tmp), **env),
                             stdin=subprocess.DEVNULL, capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        result = dict(line.split("\t", 1) for line in run.stdout.splitlines())
        argv = (self.tmp / "argv").read_text() if (self.tmp / "argv").exists() else ""
        stdin = (self.tmp / "stdin").read_text() if (self.tmp / "stdin").exists() else ""
        return run, result, argv, stdin

    def calls(self, argv):
        return [c.strip("\n").split("\n") for c in argv.split("--\n") if c.strip()]

    def test_with_both_variables_set_each_is_asked_of_the_api_and_of_git_and_never_shown(self):
        run, result, argv, stdin = self.probe(GH_TOKEN=self.TOKEN, GITHUB_TOKEN=self.OTHER)
        self.assertEqual(result, {k: "401" for k in ("api-bare", "git-bare", "api-GH_TOKEN", "git-GH_TOKEN",
                                                     "api-GITHUB_TOKEN", "git-GITHUB_TOKEN")})
        for secret in (self.TOKEN, self.OTHER):
            basic = base64.b64encode(f"x-access-token:{secret}".encode()).decode()
            self.assertNotIn(secret, argv + run.stdout + run.stderr)
            self.assertNotIn(basic, argv + run.stdout + run.stderr)
            self.assertIn(f"Authorization: Bearer {secret}\n", stdin)
            self.assertIn(f"Authorization: Basic {basic}\n", stdin)

    def test_every_curl_call_starts_with_q_and_git_asks_for_receive_pack_of_the_repository(self):
        _, _, argv, _ = self.probe(GH_TOKEN=self.TOKEN)
        calls = self.calls(argv)
        self.assertTrue(calls)
        for call in calls:
            self.assertEqual(call[0], "-q", call)
        urls = [c[-1] for c in calls if "--version" not in c]
        git = "https://github.com/o/r.git/info/refs?service=git-receive-pack"
        self.assertEqual(sorted(urls), sorted(["https://api.github.com/user"] * 2 + [git] * 2))
        self.assertEqual(sum("@-" in c for c in calls), 2)    # the token requests, and only they, read stdin

    def test_unset_variables_are_reported_not_asked(self):
        _, result, argv, _ = self.probe()
        self.assertEqual(result["api-GH_TOKEN"], "unset")
        self.assertEqual(result["git-GITHUB_TOKEN"], "unset")
        self.assertEqual(len([c for c in self.calls(argv) if "--version" not in c]), 2)

    def test_the_answers_are_reported_as_given(self):
        _, result, _, _ = self.probe(GITHUB_TOKEN=self.OTHER, STUB_API="200", STUB_GIT="403", STUB_GIT_BARE="000")
        self.assertEqual((result["api-GITHUB_TOKEN"], result["git-GITHUB_TOKEN"], result["git-bare"]),
                         ("200", "403", "000"))

    def test_a_curl_older_than_7_55_is_reported_and_nothing_is_asked(self):
        for version, refused in (("7.54.1", True), ("7.55.0", False), ("6.99.0", True), ("8.0.1", False)):
            with self.subTest(version=version):
                (self.tmp / "argv").unlink(missing_ok=True)
                _, result, argv, _ = self.probe(GH_TOKEN=self.TOKEN, STUB_VERSION=version)
                if refused:
                    self.assertEqual(list(result), ["tools"])
                    self.assertEqual(len(self.calls(argv)), 1)    # only --version
                else:
                    self.assertNotIn("tools", result)


class CheckTests(unittest.TestCase):
    """`agentctl check` hands the sandbox a tools bundle the agent user can read."""

    setUp = SbxTests.setUp
    agentctl = SbxTests.agentctl

    def test_the_tools_bundle_is_readable_by_others_when_copied_in(self):
        modes = self.tmp / "modes"
        run, calls = self.agentctl("check", SBX_CP_MODES=str(modes))
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertTrue(any(c.startswith("cp ") and "agentctl-tools.tar" in c for c in calls))
        mode = int(modes.read_text().split()[-1], 8)
        self.assertTrue(mode & 0o004, oct(mode))

    def test_check_hands_the_sandbox_the_recorded_hashes_never_a_token(self):
        # What the helper would have recorded when the proxy asked it for tokens.
        self.agentctl("check")   # writes the helper and its directory
        record = next((self.tmp / "state").rglob("github-token")).parent / "issued.sha256"
        hashes = ["a" * 64, "b" * 64]
        record.write_text("\n".join(hashes) + "\n")
        self.log.unlink()
        run, calls = self.agentctl("check")
        self.assertEqual(run.returncode, 0, run.stderr)
        doctor = next(c for c in calls if c.startswith("exec ") and "doctor --inside" in c)
        self.assertIn("env AGENT_ISSUED_TOKEN_SHA256=" + " ".join(hashes), doctor)
        self.assertIn("AGENT_CP_PROBE=/tmp/agentctl-cp-probe", doctor)
        self.assertTrue(any(c.startswith("cp ") and c.endswith(":/tmp/agentctl-cp-probe") for c in calls))

    def test_the_helper_records_each_token_it_hands_out(self):
        self.agentctl("check")
        helper = next((self.tmp / "state").rglob("github-token")).read_text()
        self.assertIn('--record "$here/issued.sha256"', helper)

    def test_a_read_only_installed_kit_still_gives_a_bundle_the_agent_can_unpack(self):
        # As install.sh leaves it: directories 0555, files 0444.
        kit = self.tmp / "kit"
        shutil.copytree(ROOT, kit, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        for path in sorted(kit.rglob("*"), reverse=True):
            if not path.is_symlink():
                path.chmod(0o555 if path.is_dir() or os.access(path, os.X_OK) else 0o444)
        kit.chmod(0o555)
        modes = self.tmp / "modes"
        try:
            run = subprocess.run(["python3", "-I", str(kit / "tools/run.py"), "check"], cwd=self.repo,
                                 env=dict(self.env, SBX_CP_MODES=str(modes)), capture_output=True, text=True)
        finally:
            for path in [kit, *kit.rglob("*")]:
                if not path.is_symlink():
                    path.chmod(0o755)
        self.assertEqual(run.returncode, 0, run.stderr)
        with tarfile.open(f"{modes}.tar") as bundle:
            members = bundle.getmembers()
        self.assertIn("tools/run.py", [m.name for m in members])
        for m in members:
            self.assertTrue(m.mode & 0o200, f"{m.name} {oct(m.mode)}")   # the owner can write
            self.assertTrue(m.mode & 0o004, f"{m.name} {oct(m.mode)}")   # anyone can read
        self.assertFalse([m.name for m in members if "/tests/" in m.name or "__pycache__" in m.name])


FAKE_GH = r"""#!/usr/bin/env bash
printf '%s\n' "$*" >> "$GH_LOG"
case "$*" in
  *.permissions.admin*) echo "${GH_ADMIN:-true}" ;;
  *.default_branch*) echo main ;;
  *rulesets*) printf '%s\n' ${GH_RULESETS:-main main-merge tags} ;;
  *.object.sha*) echo aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa ;;
  *"pulls --method POST"*) echo 12 ;;
  *.mergeable*) echo "${GH_MERGEABLE:-true}" ;;
  *"state=open&head="*"-pr "*) echo 12 ;;
  *git/ref/tags/*) echo "HTTP 404" >&2; exit 1 ;;
  *) echo "{}" ;;
esac
"""


class GithubCheckTests(unittest.TestCase):
    """`agentctl github-check` against a fake sbx and a fake gh."""

    agentctl = SbxTests.agentctl
    verbs = SbxTests.verbs

    def setUp(self):
        SbxTests.setUp(self)
        self.with_gh()   # always: the tests must never reach a real gh

    def with_gh(self):
        gh = self.tmp / "bin" / "gh"
        gh.write_text(FAKE_GH)
        gh.chmod(0o755)
        self.gh_log = self.tmp / "gh.log"
        self.env["GH_LOG"] = str(self.gh_log)

    def gh_calls(self):
        return self.gh_log.read_text().splitlines() if self.gh_log.exists() else []

    def test_it_refuses_a_repository_other_than_the_one_named(self):
        run, calls = self.agentctl("github-check", "o/other", AGENT_GITHUB_CHECK_YES="1")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("not o/other", run.stderr)
        self.assertFalse(calls)
        self.assertFalse(self.gh_calls())

    def test_without_the_repository_typed_back_nothing_is_changed(self):
        run = subprocess.run(["python3", "-I", str(ROOT / "tools/run.py"), "github-check", "o/r"], cwd=self.repo,
                             env=self.env, input="yes\n", capture_output=True, text=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("nothing was changed", run.stderr)
        self.assertFalse(self.gh_calls())
        self.assertFalse(self.log.exists())

    def test_it_tries_the_agent_token_in_one_sandbox_and_cleans_up(self):
        run, calls = self.agentctl("github-check", "o/r", AGENT_GITHUB_CHECK_YES="1")
        self.assertEqual([Path(h).name for h in SbxTests.helpers(calls)], ["github-token"])
        inside = [c for c in calls if "github-check-inside" in c]
        self.assertEqual(len(inside), 1)
        self.assertIn("--phase agent", inside[0])
        self.assertIn("--pr 12", inside[0])
        self.assertIn("--pr-opened 12", inside[0])
        self.assertIn("--rulesets yes", inside[0])
        self.assertEqual(sum(c.startswith("rm --force") for c in calls), 1)   # the sandbox removed
        gh = self.gh_calls()
        self.assertTrue(any("pulls/12 --method PATCH" in c for c in gh))   # the pull request closed
        self.assertTrue(any("--method DELETE" in c for c in gh))
        # The fake sandbox reports nothing, so every item is missing: a failure.
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("no result", run.stdout)

    def test_without_main_merge_the_sandbox_is_told_base_and_d3_is_skipped(self):
        run, calls = self.agentctl("github-check", "o/r", AGENT_GITHUB_CHECK_YES="1", GH_RULESETS="main tags")
        inside = [c for c in calls if "github-check-inside" in c]
        self.assertEqual(len(inside), 1)
        self.assertIn("--rulesets base", inside[0])
        self.assertIn("D3 is skipped", run.stderr)
        self.assertNotIn("section D is skipped", run.stderr)


class GithubCheckUnmergeableTests(GithubCheckTests):
    def test_a_pull_request_that_is_not_mergeable_still_serves_c17_but_not_d3(self):
        _, calls = self.agentctl("github-check", "o/r", AGENT_GITHUB_CHECK_YES="1", GH_MERGEABLE="false")
        inside = next(c for c in calls if "github-check-inside" in c)
        self.assertIn("--pr  --tag", inside)          # nothing for D3
        self.assertIn("--pr-opened 12", inside)       # but C17 can comment on it

    test_it_refuses_a_repository_other_than_the_one_named = None
    test_without_the_repository_typed_back_nothing_is_changed = None
    test_it_tries_the_agent_token_in_one_sandbox_and_cleans_up = None


class GithubCheckLongTests(GithubCheckTests):
    def test_the_long_run_uses_one_sandbox_and_prepares_nothing(self):
        run, calls = self.agentctl("github-check", "o/r", "--long", "1", AGENT_GITHUB_CHECK_YES="1")
        self.assertEqual([Path(h).name for h in SbxTests.helpers(calls)], ["github-token"])
        inside = [c for c in calls if "github-check-inside" in c]
        self.assertEqual(len(inside), 1)
        self.assertIn("--phase long", inside[0])
        self.assertIn("--minutes 1", inside[0])
        gh = self.gh_calls()
        self.assertFalse(any("--method POST" in c for c in gh))       # no pull request, no tag
        self.assertTrue(any("agentctl-check/" in c and "-l" in c and "DELETE" in c for c in gh))
        self.assertIn("C23", run.stdout)
        self.assertNotIn("C11", run.stdout)

    def test_a_bad_number_of_minutes_or_an_extra_argument_is_refused_before_anything_happens(self):
        for args in (("--long", "soon"), ("--long", "70", "junk"), ("--longer",)):
            with self.subTest(args=args):
                run, calls = self.agentctl("github-check", "o/r", *args, AGENT_GITHUB_CHECK_YES="1")
                self.assertNotEqual(run.returncode, 0)
                self.assertFalse(calls)
                self.assertFalse(self.gh_calls())

    test_it_refuses_a_repository_other_than_the_one_named = None
    test_without_the_repository_typed_back_nothing_is_changed = None
    test_it_tries_the_agent_token_in_one_sandbox_and_cleans_up = None


class GithubCheckCleanupTests(GithubCheckTests):
    def test_what_was_made_is_removed_even_when_a_sandbox_cannot_start(self):
        run, calls = self.agentctl("github-check", "o/r", AGENT_GITHUB_CHECK_YES="1", SBX_FAIL="create")
        self.assertNotEqual(run.returncode, 0)
        gh = self.gh_calls()
        self.assertTrue(any("refs/heads/agentctl-check/" in c and "--method DELETE" in c for c in gh))
        self.assertTrue(any("pulls/12 --method PATCH" in c for c in gh))
        self.assertFalse(any("heads/main" in c and "DELETE" in c for c in gh))

    # The inherited tests run once in the parent class.
    test_it_refuses_a_repository_other_than_the_one_named = None
    test_without_the_repository_typed_back_nothing_is_changed = None
    test_it_tries_the_agent_token_in_one_sandbox_and_cleans_up = None


class SetupTests(unittest.TestCase):
    """`agentctl setup` against a fake sbx: deny-all without a prompt, never a preset sbx picked."""

    def setUp(self):
        SbxTests.setUp(self)
        self.policy = self.tmp / "policy"
        self.policy.write_text("")
        self.env["SBX_POLICY"] = str(self.policy)
        self.hosts = sum(1 for l in (ROOT / "sandbox/allowlist.txt").read_text().splitlines()
                         if l.split("#")[0].strip())

    agentctl = SbxTests.agentctl

    def preset(self, name, count):
        self.policy.write_text(f"{name} {count}\n")

    def global_allows(self, calls):
        return [c for c in calls if c.startswith("policy allow network") and "--sandbox" not in c]

    def test_setup_restarts_the_daemon_then_initialises_deny_all_without_prompting_then_allows(self):
        run, calls = self.agentctl("setup")
        self.assertEqual(run.returncode, 0, run.stderr)
        settings = max(i for i, c in enumerate(calls) if c.startswith("settings"))
        restart = calls.index("daemon restart")
        init = calls.index("--no-input policy init deny-all")
        first_allow = calls.index(self.global_allows(calls)[0])
        self.assertLess(settings, restart)
        self.assertLess(restart, init)
        self.assertLess(init, first_allow)
        self.assertEqual(len(self.global_allows(calls)), self.hosts)

    def test_an_existing_balanced_preset_stops_setup_before_any_rule_is_added(self):
        self.preset("balanced", 195)
        run, calls = self.agentctl("setup")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("AGENT_RESET_POLICY=1", run.stderr)
        self.assertFalse(self.global_allows(calls))
        self.assertFalse(any("reset" in c for c in calls))

    def test_a_reset_never_lets_sbx_ask_for_a_preset_and_ends_on_deny_all(self):
        self.preset("balanced", 195)
        run, calls = self.agentctl("setup", AGENT_RESET_POLICY="1")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertLess(calls.index("--no-input policy reset --force"), calls.index("--no-input policy init deny-all"))
        self.assertEqual(self.policy.read_text().split(), ["deny-all", str(self.hosts)])

    def test_a_failed_reset_stops_setup_before_init_and_rules(self):
        self.preset("balanced", 195)
        run, calls = self.agentctl("setup", AGENT_RESET_POLICY="1", SBX_FAIL="reset")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("AGENT_RESET_POLICY=1", run.stderr)
        self.assertFalse(any("policy init" in c for c in calls))
        self.assertFalse(self.global_allows(calls))

    def test_a_second_setup_accepts_the_kits_own_deny_all_and_adds_nothing_twice(self):
        self.agentctl("setup")
        self.log.unlink()
        run, calls = self.agentctl("setup")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(self.global_allows(calls))
        self.assertIn("daemon restart", calls)

    def test_a_preset_changed_after_a_good_setup_is_caught_on_the_next(self):
        self.agentctl("setup")
        self.preset("balanced", 195)
        run, _ = self.agentctl("setup")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("195", run.stderr)

    def test_a_deny_all_chosen_at_sbxs_own_prompt_is_accepted(self):
        self.preset("deny-all", 0)
        run, calls = self.agentctl("setup")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(len(self.global_allows(calls)), self.hosts)


    def test_remote_control_is_changed_only_when_asked_and_before_the_restart(self):
        for value, expected in (("1", "settings set claude.remoteControl true"),
                                ("0", "settings set claude.remoteControl false")):
            with self.subTest(value=value):
                self.policy.write_text("")
                run, calls = self.agentctl("setup", AGENT_REMOTE_CONTROL=value)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertLess(calls.index(expected), calls.index("daemon restart"))
                self.log.unlink()
        _, calls = self.agentctl("setup")
        self.assertFalse(any("remoteControl" in c for c in calls))
        run, _ = self.agentctl("setup", AGENT_REMOTE_CONTROL="yes")
        self.assertNotEqual(run.returncode, 0)

    def test_a_listing_the_kit_cannot_count_stops_setup(self):
        self.preset("allow-all", 0)
        run, calls = self.agentctl("setup")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("preset is unknown", run.stderr)
        self.assertFalse(self.global_allows(calls))


if __name__ == "__main__":
    unittest.main()
