"""The private GitHub repository the PC and the phone share (only `contents` read/write is needed).

- Branch `snapshot`: one file, snapshot.json (encrypted). Every push is a new parent-less commit and a forced ref
  update, so the repository keeps no history of old snapshots and stays small.
- Folder `inbox/` on the default branch: one encrypted file per phone note. The hub reads and deletes them.
"""
from __future__ import annotations

import base64
import re

import requests

API = "https://api.github.com"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
TIMEOUT = 30


class GitHubError(RuntimeError):
    pass


class Repo:
    def __init__(self, repo: str, token: str, session: requests.Session | None = None):
        if not REPO_RE.match(repo or ""):
            raise ValueError("repo must look like owner/name")
        self.repo, self.s = repo, session or requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "trading-hub-phone-sync"})

    def _req(self, method: str, path: str, ok=(200, 201), **kw):
        r = self.s.request(method, f"{API}/repos/{self.repo}{path}", timeout=TIMEOUT, **kw)
        if r.status_code not in ok:
            msg = ""
            try:
                msg = r.json().get("message", "")
            except ValueError:
                msg = r.text[:120]
            raise GitHubError(f"GitHub {method} {path}: HTTP {r.status_code} {msg}".strip())
        return r

    def info(self) -> dict:
        d = self._req("GET", "").json()
        return {"private": d.get("private"), "default_branch": d.get("default_branch") or "main",
                "push": bool((d.get("permissions") or {}).get("push", True))}

    def ensure_ready(self) -> dict:
        """A brand-new repository has no commits, and the git data API refuses an empty one: add a README."""
        info = self.info()
        r = self._req("GET", f"/git/ref/heads/{info['default_branch']}", ok=(200, 404, 409))
        if r.status_code != 200:
            text = ("# Phone sync for trading-hub\n\nWritten by the hub. `snapshot` branch: the encrypted phone copy. "
                    "`inbox/`: encrypted notes from the phone. Keep this repository private.\n")
            self._req("PUT", "/contents/README.md", json={"message": "start phone sync",
                      "content": base64.b64encode(text.encode()).decode(), "branch": info["default_branch"]})
        return info

    def push_snapshot(self, text: str) -> str:
        blob = self._req("POST", "/git/blobs", json={"content": text, "encoding": "utf-8"}).json()["sha"]
        tree = self._req("POST", "/git/trees", json={"tree": [{"path": "snapshot.json", "mode": "100644", "type": "blob",
                                                              "sha": blob}]}).json()["sha"]
        commit = self._req("POST", "/git/commits", json={"message": "phone snapshot", "tree": tree, "parents": []}).json()["sha"]
        r = self._req("PATCH", "/git/refs/heads/snapshot", ok=(200, 422, 404), json={"sha": commit, "force": True})
        if r.status_code != 200:
            self._req("POST", "/git/refs", json={"ref": "refs/heads/snapshot", "sha": commit})
        return commit

    def list_inbox(self) -> list[dict]:
        r = self._req("GET", "/contents/inbox", ok=(200, 404))
        if r.status_code == 404:
            return []
        return [{"name": f["name"], "path": f["path"], "sha": f["sha"]} for f in r.json()
                if isinstance(f, dict) and f.get("type") == "file" and f.get("name", "").endswith(".json")]

    def read(self, path: str) -> str:
        return self._req("GET", f"/contents/{path}", headers={"Accept": "application/vnd.github.raw+json"}).text

    def delete(self, path: str, sha: str) -> None:
        self._req("DELETE", f"/contents/{path}", ok=(200, 404), json={"message": "hub imported phone note", "sha": sha})
