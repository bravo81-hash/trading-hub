"""The shared place: the private GitHub repository of the phone copy. Three things are kept there, all encrypted with a key only
the two computers hold (`twin_key`):

- `hub-owner.json` in the default branch says which computer has the hub, with a number that goes up at every change. GitHub
  refuses a write based on an older version of a file, so two computers can never both take it.
- One release per computer (`hub-computer-<name>`). Its text is that computer's note: when it was last there, and which copy
  is the newest. Only that computer writes it.
- The copies themselves are that release's files. A release keeps no history, so old copies are really gone when deleted.

Times are GitHub's own (the Date of its answers), so a computer with a wrong clock can't look silent or alive."""
from __future__ import annotations

import base64
import json
import os
import time
from email.utils import parsedate_to_datetime

import requests

from trading_hub.phone import crypt, github
from trading_hub.phone.github import GitHubError, Repo

OWNER = "hub-owner.json"
TAG = "hub-computer-"
UPLOADS = "https://uploads.github.com"
FILE_TIMEOUT = 180


class Taken(RuntimeError):
    """The other computer changed the owner first."""


def seal(raw: bytes, key: str, about: str) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    iv = os.urandom(12)
    return iv + AESGCM(crypt._key_bytes(key)).encrypt(iv, raw, f"hub-twin/1:{about}".encode())


def unseal(raw: bytes, key: str, about: str) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        return AESGCM(crypt._key_bytes(key)).decrypt(raw[:12], raw[12:], f"hub-twin/1:{about}".encode())
    except InvalidTag:
        raise ValueError(f"{about}: damaged, or locked with another key") from None


class Store:
    def __init__(self, repo: str, token: str, key: str, session: requests.Session | None = None):
        self.repo, self.key = Repo(repo, token, session), key
        self._clock: tuple[float, float] | None = None      # (GitHub's time, monotonic) at its last answer
        self._ids: dict[str, int] = {}
        self._branch: str | None = None

    # ---- time
    def _seen(self, r) -> None:
        try:
            self._clock = (parsedate_to_datetime(r.headers["Date"]).timestamp(), time.monotonic())
        except (KeyError, TypeError, ValueError):
            pass

    def now(self) -> float:
        """GitHub's clock. Asks nothing: call it after a request."""
        if self._clock is None:
            raise GitHubError("GitHub has not answered yet")
        return self._clock[0] + time.monotonic() - self._clock[1]

    def _req(self, method: str, path: str, ok=(200, 201), **kw):
        r = self.repo._req(method, path, ok=ok, **kw)
        self._seen(r)
        return r

    def ready(self) -> None:
        """Refuses a repository that isn't private, every time a hub starts or joins: it holds everything he has."""
        info = self.repo.ensure_ready()
        if info.get("private") is not True:
            raise GitHubError(f"{self.repo.repo} is not private: the copy is only sent to a private repository")
        self._branch = info["default_branch"]

    # ---- who has the hub
    def owner(self) -> tuple[dict | None, str | None]:
        """({"id", "name", "n", "want"}, the version to base a change on), or (None, None) when nobody ever had it."""
        r = self._req("GET", f"/contents/{OWNER}", ok=(200, 404))
        if r.status_code == 404:
            return None, None
        d = r.json()
        return json.loads(unseal(base64.b64decode(base64.b64decode(d["content"])), self.key, "owner")), d["sha"]

    def set_owner(self, d: dict, sha: str | None) -> str:
        text = base64.b64encode(seal(json.dumps(d).encode(), self.key, "owner"))
        body = {"message": "hub", "content": base64.b64encode(text).decode(), **({"sha": sha} if sha else {})}
        r = self._req("PUT", f"/contents/{OWNER}", ok=(200, 201, 409, 422), json=body)
        if r.status_code in (409, 422):
            raise Taken("the other computer changed this first")
        return r.json()["content"]["sha"]

    # ---- each computer's note
    def note(self, cid: str) -> dict | None:
        r = self._req("GET", f"/releases/tags/{TAG}{cid}", ok=(200, 404))
        if r.status_code == 404:
            return None
        d = r.json()
        self._ids[cid] = d["id"]
        if not (d.get("body") or "").strip():
            return {}
        return json.loads(unseal(base64.b64decode(d["body"]), self.key, f"note:{cid}"))

    def _release(self, cid: str) -> int:
        if cid not in self._ids and self.note(cid) is None:
            r = self._req("POST", "/releases", json={"tag_name": f"{TAG}{cid}", "name": f"Hub: {cid}", "body": "", "prerelease": True})
            self._ids[cid] = r.json()["id"]
        return self._ids[cid]

    def set_note(self, cid: str, d: dict) -> None:
        body = base64.b64encode(seal(json.dumps(d).encode(), self.key, f"note:{cid}")).decode()
        self._req("PATCH", f"/releases/{self._release(cid)}", json={"body": body})

    # ---- files
    def put(self, cid: str, name: str, raw: bytes) -> None:
        r = self.repo.s.request("POST", f"{UPLOADS}/repos/{self.repo.repo}/releases/{self._release(cid)}/assets", params={"name": name},
                                data=seal(raw, self.key, f"file:{name}"), headers={"Content-Type": "application/octet-stream"}, timeout=FILE_TIMEOUT)
        if r.status_code != 201:
            raise GitHubError(f"GitHub upload of {name}: HTTP {r.status_code}")
        self._seen(r)

    def files(self, cid: str) -> dict[str, int]:
        out, page = {}, 1
        while True:
            got = self._req("GET", f"/releases/{self._release(cid)}/assets?per_page=100&page={page}").json()
            out.update({a["name"]: a["id"] for a in got})
            if len(got) < 100:
                return out
            page += 1

    def get(self, cid: str, name: str) -> bytes:
        fid = self.files(cid).get(name)
        if fid is None:
            raise GitHubError(f"{name} is not there any more")
        r = self.repo.s.request("GET", f"{github.API}/repos/{self.repo.repo}/releases/assets/{fid}",
                                headers={"Accept": "application/octet-stream"}, timeout=FILE_TIMEOUT)
        if r.status_code != 200:
            raise GitHubError(f"GitHub download of {name}: HTTP {r.status_code}")
        return unseal(r.content, self.key, f"file:{name}")

    def keep_only(self, cid: str, names: set[str]) -> None:
        for name, fid in self.files(cid).items():
            if name not in names:
                self._req("DELETE", f"/releases/assets/{fid}", ok=(204, 404))
