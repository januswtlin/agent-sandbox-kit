"""Short-lived GitHub token for an agent, minted from a GitHub App.

Each developer has their own GitHub App for their agents ("alice-agent"). An App
is a better agent identity than a personal token or an extra user account:

  - its permissions are exactly what it was granted (no Workflows, no
    Administration, no Commit statuses), whatever the developer's own role is
  - its tokens expire after an hour
  - commits and comments show which developer's agent made them
  - it does not take a seat

The private key signs a JWT; GitHub exchanges the JWT for an installation token.
Signing uses the `openssl` command so this stays free of dependencies.

Configuration, from the environment:
    AGENT_APP_ID    the App's id (or client id)
    AGENT_APP_KEY   path to the App's private key (.pem)
"""

from __future__ import annotations

import base64
import calendar
import fcntl
import hashlib
import json
import os
import re
import subprocess
import time
import urllib.request
from pathlib import Path

API = "https://api.github.com"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "agentctl"


def cache_path(repo: str, app_id: str, permissions: dict[str, str] | None) -> Path:
    """One cache file per repository, App and exact permission set: a token is never handed
    out for another repository or with permissions that have since been narrowed."""
    key = json.dumps([repo, str(app_id), sorted((permissions or {}).items())])
    return CACHE_DIR / f"app-token-{hashlib.sha256(key.encode()).hexdigest()[:24]}.json"


def request_body(repo: str, permissions: dict[str, str] | None) -> dict:
    """Ask for a token limited to this one repository and, when given, to fewer permissions."""
    body: dict = {"repositories": [repo.split("/", 1)[1]]}
    if permissions:
        body["permissions"] = permissions
    return body


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_jwt(app_id: str, key_path: str | Path, now: float | None = None) -> str:
    """A JWT identifying the App, valid for nine minutes (GitHub allows at most ten)."""
    now = int(now if now is not None else time.time())
    header = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps({"iat": now - 60, "exp": now + 540, "iss": str(app_id)}, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}".encode()
    signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key_path)],
                               input=signing_input, capture_output=True, check=True).stdout
    return f"{header}.{payload}.{_b64(signature)}"


# GitHub's own rules for names, and nothing else: the result ends up in API URLs and
# in files the host reads, so anything outside them is refused rather than escaped.
OWNER = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})"
NAME = r"[A-Za-z0-9._-]{1,100}"
REPO_RE = re.compile(rf"^{OWNER}/{NAME}$")
REMOTE_RE = re.compile(rf"^(?:https://github\.com/|ssh://git@github\.com/|git@github\.com:)({OWNER})/({NAME}?)(?:\.git)?/?$")


def valid_repo(repo: str) -> bool:
    return bool(REPO_RE.match(repo or "")) and repo.split("/", 1)[1] not in (".", "..")


def repo_from_remote(url: str) -> str | None:
    """owner/name from a plain HTTPS or SSH GitHub remote URL. Anything else, a URL with
    credentials, another host or an unusual character included, gives None."""
    m = REMOTE_RE.match(url.strip())
    if not m:
        return None
    repo = f"{m.group(1)}/{m.group(2)}"
    return repo if valid_repo(repo) else None


def _call(method: str, url: str, bearer: str, body: dict | None = None) -> dict:
    request = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None, headers={
        "Authorization": f"Bearer {bearer}", "Accept": "application/vnd.github+json", "Content-Type": "application/json",
        "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "agentctl"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read())


def _fresh(cached: dict, repo: str, app_id: str, now: float, margin: float = 300) -> bool:
    return (cached.get("repo") == repo and str(cached.get("app_id")) == str(app_id)
            and float(cached.get("expires", 0)) - now > margin)


def installation_token(app_id: str, key_path: str | Path, repo: str, now: float | None = None,
                       profile: str = "write", permissions: dict[str, str] | None = None,
                       min_valid: float = 300) -> str:
    """Return a token for the App's installation on `repo`, reusing a cached one only while it
    stays valid for at least `min_valid` seconds more.

    `permissions` narrows the token below what the App itself holds; `profile`
    names that set. A caller that holds on to the token until it next asks (the sbx
    proxy, which asks every --refresh interval) must set `min_valid` above that
    interval: a cached token with less left would expire before the next request.
    It must also stay below GitHub's 60-minute token lifetime, or a cached token is
    never reused (a freshly minted one is always returned).
    """
    if not valid_repo(repo):
        raise ValueError(f"not a repository name: {repo!r}")
    now = now if now is not None else time.time()
    CACHE = cache_path(repo, app_id, permissions)
    try:
        cached = json.loads(CACHE.read_text(encoding="utf-8"))
        if _fresh(cached, repo, app_id, now, margin=min_valid):
            return cached["token"]
    except (OSError, ValueError, KeyError):
        pass
    jwt = make_jwt(app_id, key_path, now)
    installation = _call("GET", f"{API}/repos/{repo}/installation", jwt)
    granted = _call("POST", f"{API}/app/installations/{installation['id']}/access_tokens", jwt,
                    request_body(repo, permissions))
    expires = calendar.timegm(time.strptime(granted["expires_at"], "%Y-%m-%dT%H:%M:%SZ"))
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.touch(mode=0o600, exist_ok=True)
    os.chmod(CACHE, 0o600)
    tmp = CACHE.with_suffix(f".{os.getpid()}.tmp")
    tmp.touch(mode=0o600)
    tmp.write_text(json.dumps({"repo": repo, "app_id": str(app_id), "token": granted["token"], "expires": expires}),
                   encoding="utf-8")
    os.replace(tmp, CACHE)
    return granted["token"]


def record_issued(path: str | Path, token: str, keep: int = 500) -> None:
    """Append the SHA-256 of a token handed to the proxy, so a check can later tell
    whether a token seen inside a sandbox is one of them. A hash of a random token
    reveals nothing about it. Keeps the last `keep` distinct hashes."""
    path = Path(path)
    digest = hashlib.sha256(token.encode()).hexdigest()
    # Two helpers of one repository can run at once; a lost update would drop a hash,
    # and a dropped hash is a possible false "placeholder". So read-modify-write
    # under an exclusive lock.
    lock = os.open(path.with_name(path.name + ".lock"), os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = path.read_text().split() if path.exists() else []
        if digest in old:
            return
        lines = (old + [digest])[-keep:]
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as out:
            out.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
    finally:
        os.close(lock)


def issued_hashes(path: str | Path) -> list[str]:
    path = Path(path)
    return path.read_text().split() if path.exists() else []
