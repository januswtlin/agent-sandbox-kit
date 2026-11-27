import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class InstallTests(unittest.TestCase):
    """install.sh puts a read-only version outside every repository; the launcher runs `current`."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.kit = self.tmp / "kit"
        for rel in ("install.sh", "libexec/agentctl", "tools/run.py"):
            (self.kit / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / rel, self.kit / rel)
        shutil.copytree(ROOT / "tools/agentctl", self.kit / "tools/agentctl", ignore=shutil.ignore_patterns("__pycache__"))
        git("init", "-q", cwd=self.kit)
        self.commit("first")
        self.env = dict(os.environ, AGENT_SANDBOX_HOME=str(self.tmp / "data"), AGENT_SANDBOX_BIN=str(self.tmp / "bin"))
        self.env.pop("AGENT_SANDBOX_KIT_VERSION", None)

    def tearDown(self):
        subprocess.run(["chmod", "-R", "u+w", str(self.tmp)], check=False)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def commit(self, message):
        (self.kit / "marker.txt").write_text(message)
        git("-c", "user.name=t", "-c", "user.email=t@t", "add", ".", cwd=self.kit)
        git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message, cwd=self.kit)
        return git("rev-parse", "HEAD", cwd=self.kit)

    def install(self, ref="HEAD"):
        return subprocess.run([str(self.kit / "install.sh"), ref], env=self.env, capture_output=True, text=True)

    def launcher(self, *args, cwd=None, **env):
        return subprocess.run([str(self.tmp / "bin/agentctl"), *args], cwd=cwd or self.tmp,
                              env=dict(self.env, **env), capture_output=True, text=True)

    def test_installs_read_only_by_sha_and_the_launcher_runs_current(self):
        first = git("rev-parse", "HEAD", cwd=self.kit)
        self.assertEqual(self.install().returncode, 0)
        dest = self.tmp / "data/versions" / first
        self.assertEqual((dest / "tools/run.py").stat().st_mode & 0o222, 0)  # mode bits: root ignores them
        run = self.launcher("version")
        self.assertEqual((run.returncode, run.stdout.strip()), (0, first), run.stderr)
        self.assertEqual(self.launcher("repo-name", "https://github.com/o/r.git").stdout.strip(), "o/r")

    def test_a_second_install_moves_current_and_keeps_the_first(self):
        first = git("rev-parse", "HEAD", cwd=self.kit)
        self.install()
        second = self.commit("second")
        self.install()
        self.assertEqual(self.launcher("version").stdout.strip(), second)
        self.assertEqual(self.launcher("version", AGENT_SANDBOX_KIT_VERSION=first).stdout.strip(), first)
        self.assertEqual(self.install(first).returncode, 0)  # going back is allowed and nothing to unpack
        self.assertEqual(self.launcher("version").stdout.strip(), first)

    def test_the_launcher_does_not_care_which_repository_it_is_run_from(self):
        self.install()
        repo = self.tmp / "some-repo"
        git("init", "-q", str(repo), cwd=self.tmp)
        (repo / "tools").mkdir()
        (repo / "tools/run.py").write_text("raise SystemExit('the repository ran its own code')\n")
        run = self.launcher("version", cwd=repo)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_a_version_that_is_not_installed_or_not_a_sha_is_refused(self):
        self.install()
        self.assertIn("full commit SHA", self.launcher("version", AGENT_SANDBOX_KIT_VERSION="main").stderr)
        self.assertIn("no kit installed", self.launcher("version", AGENT_SANDBOX_KIT_VERSION="1" * 40).stderr)


if __name__ == "__main__":
    unittest.main()
