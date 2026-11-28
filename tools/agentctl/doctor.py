"""Host and sandbox hygiene checks.

`agentctl doctor`          run on the Mac: is the host set up so agents cannot reach private data?
`agentctl doctor --inside` run inside the sandbox VM: is the boundary actually holding?
"""

from __future__ import annotations

import hashlib
import os
import platform
import shutil
import socket
import stat
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

OK, WARN, FAIL = "ok", "warn", "FAIL"


def _run(cmd: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return proc.returncode, proc.stdout + proc.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


def host_checks(project: Path) -> list[tuple[str, str, str]]:
    results = []
    home = Path.home()
    project = project.resolve()

    synced = [home / "Documents", home / "Desktop", home / "Library/Mobile Documents", home / "Library/CloudStorage"]
    inside = next((p for p in synced if p in project.parents or p == project), None)
    results.append(("repository location", FAIL if inside else OK,
                    f"{project} is under {inside}, which may be synced to the cloud; move it to ~/dev" if inside
                    else f"{project} is outside synced folders"))

    if platform.system() == "Darwin":
        # Reading these folders only works when the terminal has Full Disk Access,
        # a permission every agent started from that terminal would inherit.
        protected = [home / "Library/Mail", home / "Library/Safari", home / "Library/Messages"]
        readable = [p for p in protected if p.exists() and os.access(p, os.R_OK) and _listable(p)]
        results.append(("full disk access", FAIL if readable else OK,
                        "this terminal can read " + ", ".join(map(str, readable)) + "; remove Full Disk Access for it"
                        if readable else "terminal does not have Full Disk Access"))

        code, out = _run(["tmutil", "destinationinfo"])
        has_backup = code == 0 and "Name" in out
        results.append(("backup", OK if has_backup else WARN,
                        "Time Machine destination configured" if has_backup
                        else "no Time Machine destination found; make sure another backup exists"))
    else:
        results.append(("platform", WARN, f"host checks are written for macOS; running on {platform.system()}"))

    sandbox = shutil.which("sbx")
    results.append(("sandbox runtime", OK if sandbox else FAIL,
                    f"found {sandbox}" if sandbox else "sbx (Docker Sandboxes) is not installed"))

    for name in ("claude", "codex"):
        path = shutil.which(name)
        if path:
            results.append((f"{name} on host", WARN,
                            f"{path} is installed on the host; run agents only inside a sandbox (agentctl run)"))
    return results


def _listable(path: Path) -> bool:
    try:
        next(iter(path.iterdir()), None)
        return True
    except OSError:
        return False


PRIVATE_MARKERS = ("Documents", "Desktop", "Downloads", "Library", "Pictures", ".ssh", ".aws")
REAL_TOKEN_PREFIXES = ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_")
CLONE_SOURCE = Path("/run/sandbox/source")


def looks_like_real_github_token(value: str | None) -> bool:
    """True for an actual GitHub credential, False for a proxy placeholder or nothing."""
    return bool(value) and value.startswith(REAL_TOKEN_PREFIXES)


def private_host_paths(users_root: Path) -> list[str]:
    """Private folders of a host user that are visible from here.

    A direct mount exposes the path down to the project and nothing else, so the
    mere existence of /Users/<name> is fine. Seeing Documents or Library is not.
    """
    found = []
    if users_root.exists() and _listable(users_root):
        for home in users_root.iterdir():
            for marker in PRIVATE_MARKERS:
                candidate = home / marker
                if candidate.exists() and _listable(candidate):
                    found.append(str(candidate))
    return found


def github_token_check(environ) -> tuple[str, str, str]:
    """Is the GitHub token in this environment a real one, or the proxy's placeholder?

    sbx's placeholder has the shape of a real token (same prefix, same length), so the
    value alone cannot tell. `agentctl check` passes in AGENT_ISSUED_TOKEN_SHA256: the
    SHA-256 of every token the host's helper has handed the proxy for this repository.
    A match means a real token is inside the sandbox.
    """
    names = [n for n in ("GH_TOKEN", "GITHUB_TOKEN") if environ.get(n)]
    issued = {h.lower() for h in environ.get("AGENT_ISSUED_TOKEN_SHA256", "").split()}
    if issued:
        leaked = [n for n in names if hashlib.sha256(environ[n].encode()).hexdigest() in issued]
        if leaked:
            return ("github token", FAIL, f"{', '.join(leaked)} is a real token the host handed the proxy: "
                    "the proxy did not keep it out of the sandbox")
        if names:
            return ("github token", OK, f"{', '.join(names)} is a placeholder: none of the {len(issued)} "
                    "token(s) the host handed the proxy")
        return ("github token", OK, "no GitHub token in the environment")
    real = [n for n in names if looks_like_real_github_token(environ[n])]
    if real:
        return ("github token", WARN, f"{', '.join(real)} has the shape of a GitHub token. sbx's placeholder has "
                "that shape too; only `agentctl check`, which compares it with the tokens the host issued, can tell")
    return ("github token", OK, "no real GitHub token in the environment")


def _reach(host: str, port: int, timeout: float = 5) -> tuple[str, str]:
    """How far a connection to an SSH port gets: "unresolved", "refused" (no
    connection), "accepted" (something took the connection but sent no SSH banner,
    such as a proxy) or "banner" (the host's own SSH server answered)."""
    try:
        conn = socket.create_connection((host, port), timeout=timeout)
    except socket.gaierror as exc:
        return "unresolved", f"gaierror: {exc.strerror or exc}"
    except OSError as exc:
        return "refused", exc.__class__.__name__ + (f": {exc.strerror}" if getattr(exc, "strerror", None) else "")
    with conn:
        try:
            conn.settimeout(timeout)
            first = conn.recv(64)
        except OSError:
            first = b""
    return ("banner", first[:40].decode(errors="replace").strip()) if first.startswith(b"SSH-") else ("accepted", "no SSH banner")


def port_checks(reach=_reach) -> list[tuple[str, str, str]]:
    """A port other than 443. An allowed host given without a port may be open on every
    port (a known limitation); a host no rule allows must not be open on any. Only the
    host's own SSH banner shows a port reached; a name that does not resolve tests
    nothing."""
    results = []
    for host, allowed in (("github.com", True), ("example.com", False)):
        state, how = reach(host, 22)
        if state == "banner":
            results.append(("other ports", WARN if allowed else FAIL,
                            f"{host}:22 (SSH) answered ({how}): the allowlist opens every TCP port on an allowed host"
                            if allowed else f"{host}:22 answered ({how}), although no rule allows {host}"))
        elif state == "accepted":
            results.append(("other ports", WARN, f"something accepted a connection to {host}:22 but sent no SSH "
                            "banner; it is not shown to be the real host"))
        elif state == "unresolved":
            results.append(("other ports", WARN, f"{host}:22 not tested: the name did not resolve inside the sandbox ({how})"))
        else:
            results.append(("other ports", OK, f"{host}:22 is not reachable ({how})"))
    return results


def copy_mode_check(path: str) -> tuple[str, str, str] | None:
    """What `sbx cp` did to the mode of a 0600 file copied in. Information, not a control."""
    if not path:
        return None
    try:
        mode = stat.S_IMODE(os.stat(path).st_mode)
    except OSError as exc:
        return ("sbx cp", WARN, f"the probe file {path} is not there: {exc.__class__.__name__}")
    kept = "keeps" if mode == 0o600 else "does not keep"
    return ("sbx cp", OK, f"a file copied in with mode 0600 has mode {mode:04o}: sbx cp {kept} the mode")


def inside_checks(blocked_url: str = "https://example.com") -> list[tuple[str, str, str]]:
    results = []
    visible = private_host_paths(Path("/Users"))
    results.append(("host home", FAIL if visible else OK,
                    "private host folders are visible: " + ", ".join(visible) if visible
                    else "no private host folder is visible"))

    if CLONE_SOURCE.exists():
        writable = os.access(CLONE_SOURCE, os.W_OK)
        results.append(("workspace", FAIL if writable else OK,
                        f"{CLONE_SOURCE} is writable; clone mode should mount the repository read-only" if writable
                        else "clone mode: the host repository is read-only, work happens on a private clone"))
    else:
        results.append(("workspace", WARN,
                        "the workspace is mounted from the host and writable: the agent can change files on the "
                        "Mac, including .git/hooks. Use clone mode (agentctl run)"))

    secrets = [p for p in (Path.home() / ".ssh", Path.home() / ".aws", Path.home() / ".config/gcloud")
               if p.exists() and any(p.iterdir())]
    results.append(("credentials", FAIL if secrets else OK,
                    "found credential folders: " + ", ".join(map(str, secrets)) if secrets
                    else "no SSH or cloud credential folders present"))

    if os.environ.get("SSH_AUTH_SOCK") and shutil.which("ssh-add"):
        code, _ = _run(["ssh-add", "-l"])
        results.append(("ssh agent", FAIL if code == 0 else OK,
                        "a forwarded SSH agent with keys is reachable: the agent could push as you. "
                        "Turn off SSH agent forwarding" if code == 0 else "no usable SSH agent"))
    else:
        results.append(("ssh agent", OK, "no SSH agent is forwarded"))

    results.append(github_token_check(os.environ))

    results.extend(port_checks())
    probe = copy_mode_check(os.environ.get("AGENT_CP_PROBE", ""))
    if probe:
        results.append(probe)

    try:
        urllib.request.urlopen(blocked_url, timeout=8)
        results.append(("egress", FAIL, f"{blocked_url} is reachable; the egress allowlist is not enforced"))
    except (urllib.error.URLError, OSError):
        results.append(("egress", OK, f"{blocked_url} is blocked"))
    return results


def report(results: list[tuple[str, str, str]]) -> int:
    for name, status, detail in results:
        print(f"[{status:>4}] {name}: {detail}")
    return 1 if any(status == FAIL for _, status, _ in results) else 0
