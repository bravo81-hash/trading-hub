"""The sync cycle: every few minutes build the phone copy, push it when it changed, and import the phone's notes.

Settings (`phone:` in settings.local.yaml / settings.ui.yaml): enabled, repo (owner/name, a PRIVATE repository),
every_min, app_url. Secrets: the GitHub token and the encryption key (crypt.secret_get)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import threading
import time
from datetime import UTC, datetime

from trading_hub import state
from trading_hub.core import db

from . import crypt, payload
from .github import GitHubError, Repo

log = logging.getLogger(__name__)

db.migration("phone:1", """
CREATE TABLE IF NOT EXISTS phone_inbox (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  text TEXT,
  ref TEXT,
  tag TEXT,
  created TEXT,
  received TEXT NOT NULL,
  done_at TEXT
)
""")

db.migration("phone:2", """
CREATE TABLE IF NOT EXISTS phone_kept (
  path TEXT PRIMARY KEY,
  at TEXT NOT NULL,
  body TEXT NOT NULL
)
""")

KINDS = {"note", "watch", "flag"}
DEFAULT_APP = "https://bravo81-hash.github.io/trading-hub/phone/"
status: dict = {"last_push": None, "last_try": None, "last_error": None, "last_hash": None, "bytes": None,
                "imported": 0, "last_inbox": None, "missing": {}}
_LOCK = threading.Lock()
_SLOW: dict = {"at": 0.0, "raw": {}}


def cfg(settings: dict | None = None) -> dict:
    s = (settings if settings is not None else state.get().settings).get("phone") or {}
    return {"enabled": bool(s.get("enabled", False)), "repo": s.get("repo") or "", "every_min": float(s.get("every_min") or 10),
            "app_url": s.get("app_url") or DEFAULT_APP}


def configured() -> dict:
    c = cfg()
    return {**c, "token": bool(crypt.secret_get("phone_github")), "key": bool(crypt.secret_get("phone_key"))}


_READY: set = set()


def _db():
    st = state.get()
    if id(st.con) not in _READY:  # this package may be imported after the file was opened
        with st.lock:
            db.migrate(st.con)
        _READY.add(id(st.con))
    return st


# ------------------------------------------------------------------ inbox (phone -> hub)
def inbox(limit: int = 50, open_only: bool = False) -> list[dict]:
    st = _db()
    q = "SELECT id, kind, text, ref, tag, created, received, done_at FROM phone_inbox"
    if open_only:
        q += " WHERE done_at IS NULL"
    with st.lock:
        rows = st.con.execute(q + " ORDER BY created DESC LIMIT ?", (limit,)).fetchall()
    return [dict(zip(("id", "kind", "text", "ref", "tag", "created", "received", "done_at"), r)) for r in rows]


def mark_done(note_id: str, done: bool = True) -> bool:
    st = _db()
    with st.lock:
        cur = st.con.execute("UPDATE phone_inbox SET done_at=? WHERE id=?",
                             (datetime.now(UTC).isoformat(timespec="seconds") if done else None, note_id))
        st.con.commit()
    return cur.rowcount > 0


def store_note(n: dict) -> bool:
    """One decrypted phone note into the table. Unknown kinds and over-long text are refused (the phone is untrusted
    input: it can only leave notes, never change anything else)."""
    kind = str(n.get("kind") or "")
    if kind not in KINDS or not n.get("id"):
        return False
    row = (str(n["id"])[:64], kind, str(n.get("text") or "")[:2000], str(n.get("ref") or "")[:80] or None,
           str(n.get("tag") or "")[:40] or None, str(n.get("created") or "")[:40] or None,
           datetime.now(UTC).isoformat(timespec="seconds"))
    st = _db()
    with st.lock:
        st.con.execute("INSERT OR IGNORE INTO phone_inbox (id, kind, text, ref, tag, created, received) VALUES (?,?,?,?,?,?,?)", row)
        st.con.commit()
    return True


def pull_inbox(repo: Repo, key: str) -> int:
    """Imports phone notes. A file is removed only once its note is stored, or when it can never be read (wrong key,
    damaged). A network or database error leaves it in place for the next sync."""
    from cryptography.exceptions import InvalidTag
    n = 0
    for f in repo.list_inbox()[:100]:
        try:
            text = repo.read(f["path"])
        except Exception:  # noqa: BLE001 - GitHub/network blip: keep the note for next time
            log.warning("phone: could not fetch %s, will retry", f["name"], exc_info=True)
            continue
        try:
            note = crypt.decrypt(json.loads(text), key)
        except (InvalidTag, ValueError, KeyError, TypeError):  # old key or damaged file: it will never read
            log.warning("phone: %s can't be decrypted (old key or damaged), removing it", f["name"], exc_info=True)
            repo.delete(f["path"], f["sha"])
            continue
        try:
            if store_note(note):
                n += 1
        except Exception:  # noqa: BLE001 - database error: keep the file, try again next sync
            log.warning("phone: could not store %s, will retry", f["name"], exc_info=True)
            continue
        repo.delete(f["path"], f["sha"])
    return n


# ------------------------------------------------------------------ snapshot (hub -> phone)
def _get(paths: list[str]) -> dict:
    """GET each route from the running hub over HTTP, so the calls share its event loop. In-process TestClient calls
    run on a second loop and fail on the response cache's shared semaphore/futures ("Task ... attached to a different
    loop", 22 Dec: breadth, cross-asset, index pick, desk positions went missing). Falls back to in-process calls when
    no server is listening (tests, scripts)."""
    import httpx

    from trading_hub.app import app
    from trading_hub.system import share
    port = int(((state.get().settings or {}).get("app") or {}).get("port", 8800))
    out: dict = {}
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=120.0, trust_env=False) as c:  # never via a proxy
            c.get("/api/health", timeout=3.0)
            for p in paths:
                try:
                    r = c.get(f"/api/{p}")
                    out[p] = r.json() if r.status_code == 200 else {"missing": f"HTTP {r.status_code}: {r.text[:160]}"}
                except Exception as e:  # noqa: BLE001 - one broken view must not stop the copy; it says so
                    out[p] = {"missing": f"{type(e).__name__}: {e}"[:200]}
        return out
    except httpx.TransportError:
        return share.collect(app, paths)


def _data_time(v: dict) -> str | None:
    """When a view's figures were read from TWS (its own time, not the time of this copy), in UTC."""
    for x in (v.get("as_of"), v.get("captured_at"), (v.get("result") or {}).get("captured_at")):
        try:
            t = datetime.fromisoformat(str(x))
        except ValueError:
            continue
        if t.tzinfo:
            return t.astimezone(UTC).isoformat(timespec="seconds")
    return None


def keep_last(raw: dict) -> dict:
    """The TWS-fed views live in the hub's memory: after a restart with TWS closed they are empty until it opens, and the
    phone, which is for when the PC is off, lost its positions (22 Dec 2026). So the last good reading of each is kept in
    the database and stands in while the hub has none. `_kept` gives each one's own time; the phone shows the oldest."""
    st = _db()
    kept: dict = {}
    for p in payload.TWS_FED:
        v = raw.get(p)
        if p == "pnl":  # the history is on disk; only today's reading is lost
            if not isinstance(v, dict) or payload.gone(v):
                continue
            v = v.get("today")
        if payload.has_data(v):
            body = json.dumps({k: x for k, x in v.items() if k != "freshness"}, sort_keys=True, default=str)
            at = _data_time(v) or datetime.now(UTC).isoformat(timespec="seconds")
            with st.lock:
                st.con.execute("INSERT INTO phone_kept(path, at, body) VALUES(?,?,?) ON CONFLICT(path) DO UPDATE SET "
                               "at=excluded.at, body=excluded.body WHERE body <> excluded.body", (p, at, body))
                st.con.commit()
            continue
        with st.lock:
            row = st.con.execute("SELECT at, body FROM phone_kept WHERE path=?", (p,)).fetchone()
        if row:
            old = json.loads(row[1])
            if "tws_connected" in old:  # the Desk page must not read an old reading as a live feed
                old.update(tws_connected=False, spot_live=False)
            raw[p] = {**raw["pnl"], "today": old} if p == "pnl" else old
            kept[p] = row[0]
    raw["_kept"] = kept
    return raw


def collect() -> dict:
    fast = [p for p in payload.PATHS if p not in payload.SLOW]
    raw = keep_last(_get(fast))
    if time.monotonic() - _SLOW["at"] > 3600 or not _SLOW["raw"]:
        _SLOW["raw"] = _get(sorted(payload.SLOW) + payload.desk_paths(raw))
        _SLOW["at"] = time.monotonic()
    else:  # an hourly view that was missing (still building after a restart) is tried again every cycle
        again = [p for p, v in _SLOW["raw"].items() if payload.gone(v)]
        if again:
            _SLOW["raw"].update(_get(again))
    raw.update(_SLOW["raw"])
    return raw


def build() -> dict:
    """The phone copy, scrubbed and checked for leaks. Raises ValueError when the leak gate fails."""
    from trading_hub.system.scrub import leaks, scrubber
    st = state.get()
    data = scrubber(st.settings)(payload.shape(collect(), inbox(30)))
    bad = leaks(json.dumps(data, default=str), st.settings)
    if bad:
        raise ValueError(f"phone copy not sent: it still holds {', '.join(bad)}")
    return data


def sync(force: bool = False) -> dict:
    """One cycle. Safe to call from a thread; at most one runs at a time."""
    if not _LOCK.acquire(blocking=False):
        return {"ok": False, "error": "a sync is already running"}
    try:
        c = configured()
        status["last_try"] = datetime.now(UTC).isoformat(timespec="seconds")
        if not (c["repo"] and c["token"] and c["key"]):
            status["last_error"] = "not set up: add the repository and token in System → Phone"
            return {"ok": False, "error": status["last_error"]}
        key, repo = crypt.secret_get("phone_key"), Repo(c["repo"], crypt.secret_get("phone_github"))
        info = repo.ensure_ready()
        if info.get("private") is not True:  # fail closed: unknown counts as public
            raise GitHubError(f"{c['repo']} is public: the phone copy is only sent to a private repository")
        status["imported"] += pull_inbox(repo, key)
        status["last_inbox"] = datetime.now(UTC).isoformat(timespec="seconds")
        data = build()
        status["missing"] = data.get("missing") or {}
        body = {k: v for k, v in data.items() if k not in ("built", "built_et")}
        h = hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]
        if h == status["last_hash"] and not force:
            status["last_error"] = None
            return {"ok": True, "pushed": False, "why": "nothing changed"}
        text = json.dumps(crypt.encrypt(data, key), separators=(",", ":"))
        repo.push_snapshot(text)
        status.update(last_push=datetime.now(UTC).isoformat(timespec="seconds"), last_hash=h, bytes=len(text), last_error=None)
        return {"ok": True, "pushed": True, "bytes": len(text)}
    except (GitHubError, ValueError, OSError) as e:
        status["last_error"] = str(e)[:300]
        log.warning("phone sync failed: %s", e)
        return {"ok": False, "error": status["last_error"]}
    except Exception as e:  # noqa: BLE001 - the loop must keep going
        status["last_error"] = f"{type(e).__name__}: {e}"[:300]
        log.exception("phone sync failed")
        return {"ok": False, "error": status["last_error"]}
    finally:
        _LOCK.release()


async def loop() -> None:
    await asyncio.sleep(90)  # let the first positions / risk cycle land
    while True:
        c = cfg()
        if c["enabled"]:
            await asyncio.to_thread(sync)
        await asyncio.sleep(max(2.0, c["every_min"]) * 60)


# ------------------------------------------------------------------ pairing
def setup(repo: str | None, token: str | None) -> dict:
    if repo is not None:
        Repo(repo, "x")  # validates owner/name
    out = {}
    if token:
        out["token_in"] = crypt.secret_set("phone_github", token.strip())
    if not crypt.secret_get("phone_key"):
        out["key_in"] = crypt.secret_set("phone_key", crypt.new_key())
    if repo is not None:
        from trading_hub.system import settings_ui
        st = state.get()
        new = settings_ui.save(st.settings, {"phone.repo": repo, "phone.enabled": True})
        st.settings.clear()
        st.settings.update(new)
    return out


def pair_link() -> dict:
    """The link the phone opens once (as a QR code). It carries the repository, token and key in the URL fragment,
    which browsers never send to a server."""
    c = configured()
    if not (c["repo"] and c["token"] and c["key"]):
        raise ValueError("Set the repository and token first.")
    blob = {"r": c["repo"], "t": crypt.secret_get("phone_github"), "k": crypt.secret_get("phone_key")}
    frag = base64.urlsafe_b64encode(json.dumps(blob, separators=(",", ":")).encode()).decode().rstrip("=")
    return {"url": f"{c['app_url'].rstrip('/')}/#pair={frag}", "app_url": c["app_url"]}


def rotate_key() -> None:
    """New key: the phone must be paired again (old notes it hasn't sent can't be read)."""
    crypt.secret_set("phone_key", crypt.new_key())
    status["last_hash"] = None
