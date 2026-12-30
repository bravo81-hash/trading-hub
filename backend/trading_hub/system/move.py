"""Move the whole hub to another computer (24 Dec 2026: from the trading PC to the Mac Mini): one encrypted file with the
database, the private settings, the readings kept in data/, ONE's newest reports and the secrets from the OS keyring. Nothing on the old computer
is changed. The file is AES-256-GCM under a passphrase (PBKDF2-SHA256, 600k rounds, as system/share.py) and is safe to carry
over any drive; delete it afterwards.

  python -m trading_hub move out FILE     on the old computer (the hub may keep running)
  python -m trading_hub move in FILE      on the new one, before its hub has ever run
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import struct
import tarfile
import tempfile
from contextlib import closing
from pathlib import Path

import yaml

from trading_hub import config
from trading_hub.core import db
from trading_hub.phone import crypt

from .share import ITER

MAGIC = b"TRADING-HUB-MOVE-1\n"
CHUNK = 8 * 1024 * 1024
SETTINGS = ("settings.local.yaml", config.UI_FILE)
SKIP = re.compile(r"(\.log(\.\d+)?|\.lock|\.part|\.db|\.db-(wal|shm|journal)|\.bak.*|phone_secrets\.json)$", re.I)
SECRETS = (*crypt.NAMES, "smtp", "tv_webhook")
QUERY = "flex_query_id"      # not a secret by itself, but it travels with the token
WIN_PATH = re.compile(r"^[A-Za-z]:[\\/]|\\\\")


class MoveError(RuntimeError):
    pass


def passphrase() -> str:
    """One nobody can guess (about 120 bits), without letters and digits that look alike."""
    return "-".join("".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(5)) for _ in range(5))


def _key(passphrase: str, salt: bytes) -> bytes:
    if len(passphrase or "") < 12:
        raise MoveError("Use a passphrase of at least 12 characters.")
    return hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, ITER, 32)


def _seal(src, out, passphrase: str) -> None:
    """Chunks, each with its number and whether it is the last in what is authenticated: none can be cut off, swapped or added."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, base = os.urandom(16), os.urandom(8)
    aes = AESGCM(_key(passphrase, salt))
    out.write(MAGIC + salt + base)
    n, part = 0, src.read(CHUNK)
    while True:
        nxt = src.read(CHUNK)
        ct = aes.encrypt(base + struct.pack(">I", n), part, b"last" if not nxt else b"more")
        out.write(struct.pack(">I", len(ct)) + ct)
        if not nxt:
            return
        n, part = n + 1, nxt


def _open(src, out, passphrase: str) -> None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if src.read(len(MAGIC)) != MAGIC:
        raise MoveError("This is not a file made by `move out`.")
    salt, base = src.read(16), src.read(8)
    aes, n, size = AESGCM(_key(passphrase, salt)), 0, src.read(4)
    while True:
        ct = src.read(struct.unpack(">I", size)[0]) if len(size) == 4 else b""
        size = src.read(4)
        try:
            out.write(aes.decrypt(base + struct.pack(">I", n), ct, b"last" if not size else b"more"))
        except InvalidTag:
            raise MoveError("Wrong passphrase, or the file is damaged or incomplete.") from None
        if not size:
            return
        n += 1


def _secret(name: str) -> str | None:
    if name in crypt.NAMES:
        return crypt.secret_get(name)
    try:
        import keyring
        return keyring.get_password(crypt.SERVICE, name)
    except Exception:  # noqa: BLE001 - no keyring here
        return None


def pack(path: Path, passphrase: str) -> dict:
    """Write the file. Returns counts, never values."""
    path = Path(path)
    if path.exists():
        raise MoveError(f"{path.name} is already there: choose another name.")
    root, settings = config.root(), config.load_settings()
    source = db.db_path(settings)
    if not source.exists():
        raise MoveError("No database here to move.")
    _key(passphrase, b"0" * 16)      # a short passphrase is refused before the work
    with tempfile.TemporaryDirectory(prefix="hub-move-") as tmp:
        copy = Path(tmp) / "hub.db"
        with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True, timeout=30)) as a, closing(sqlite3.connect(copy)) as b:
            a.backup(b)              # a consistent copy, also while the hub writes
        _check(copy)
        files = [p for p in sorted((root / "data").rglob("*")) if p.is_file() and not p.is_symlink() and not SKIP.search(p.name)]
        reports = [p for p in _reports(settings) if root / "data" not in p.parents]     # one in data/ goes along already
        kept = {n: v for n in SECRETS if (v := _secret(n))}
        if key := _flex_elsewhere(settings):
            kept = {"flex_token": key["token"], **kept, QUERY: key["query_id"]}
        bundle = Path(tmp) / "hub.tar"
        with tarfile.open(bundle, "w:gz", compresslevel=6) as tar:
            tar.add(copy, "hub.db")
            for name in SETTINGS:
                if (root / name).exists():
                    tar.add(root / name, name)
            for p in files:
                tar.add(p, p.relative_to(root).as_posix(), recursive=False)
            for p in reports:
                tar.add(p, f"data/one-reports/{p.name}", recursive=False)
            raw = json.dumps(kept).encode()
            info = tarfile.TarInfo("secrets.json")
            info.size = len(raw)
            tar.addfile(info, io.BytesIO(raw))
        part = path.with_name(path.name + ".part")
        try:
            with open(bundle, "rb") as src, open(part, "wb") as out:
                _seal(src, out, passphrase)
            os.replace(part, path)
        finally:
            part.unlink(missing_ok=True)
    other = ((settings.get("pnl") or {}).get("flex") or {}).get("key_file")
    lost = ["the key of IBKR's statements (its file can't be read here): enter it again under System"] if other and "flex_token" not in kept and not ((settings.get("pnl") or {}).get("flex") or {}).get("token") else []
    return {"file": str(path), **({"not_packed": lost} if lost else {}), "mb": round(path.stat().st_size / 1e6, 1), "files": len(files), "one_reports": len(reports), "secrets": sorted(kept),
            "settings": [n for n in SETTINGS if (root / n).exists()]}


def _reports(settings: dict) -> list[Path]:
    """ONE's newest report of each kind: without one the hub can't tell which legs belong together (BUG-195)."""
    from trading_hub.review import one_report
    found = {p for p in (one_report.report_path(settings), one_report.detail_path(settings)) if p}
    return [p for p in sorted(Path(f).resolve() for f in found) if p.is_file()]


def _flex_elsewhere(settings: dict) -> dict | None:
    """The key of IBKR's statements when it sits in another app's file, which stays behind on the old computer (BUG-195)."""
    from trading_hub.pnl import flex
    f = (settings.get("pnl") or {}).get("flex") or {}
    return flex.key(settings) if f.get("key_file") and not (f.get("token") and f.get("query_id")) else None


def _keep_query(root: Path, query_id: str) -> None:
    """In settings.ui.yaml, which wins, and the file it came from is no longer asked for."""
    p = root / config.UI_FILE
    ui = (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}
    ui.setdefault("pnl", {}).setdefault("flex", {}).update(query_id=str(query_id), key_file="")
    part = p.with_name(p.name + ".part")       # broken off half way, the settings he had are still there
    part.write_text(yaml.safe_dump(ui, sort_keys=True), encoding="utf-8")
    os.chmod(part, 0o600)
    os.replace(part, p)


def _check(path: Path) -> None:
    with closing(sqlite3.connect(path)) as con:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise MoveError("The database copy failed its check.")


def unpack(path: Path, passphrase: str) -> dict:
    """Put everything in place. Refused when this computer already has a hub's database or settings: nothing is overwritten."""
    root = config.root()
    there = [n for n in SETTINGS if (root / n).exists()] + (["data/trading_hub.db"] if (root / "data" / "trading_hub.db").exists() else [])
    if there:
        raise MoveError(f"This computer already has {', '.join(there)}. Move them away first: nothing was changed.")
    with tempfile.TemporaryDirectory(prefix="hub-move-") as tmp:
        bundle, out = Path(tmp) / "hub.tar", Path(tmp) / "out"
        with open(path, "rb") as src, open(bundle, "wb") as dst:
            _open(src, dst, passphrase)
        with tarfile.open(bundle, "r:gz") as tar:
            tar.extractall(out, filter="data")
        _check(out / "hub.db")
        handed = json.loads((out / "secrets.json").read_text(encoding="utf-8"))
        mine = yaml.safe_load((out / SETTINGS[0]).read_text(encoding="utf-8")) if (out / SETTINGS[0]).exists() else None
        target = db.db_path(mine or {})
        if WIN_PATH.search(str(target)):     # a folder of the old computer: the usual place instead
            raise MoveError("data.db_path in settings.local.yaml is a folder of the Windows PC. Take that line out there and pack again.")
        if target.exists():
            raise MoveError(f"There is a database at {target} already. Nothing was changed.")
        (root / "data").mkdir(parents=True, exist_ok=True)
        os.chmod(root / "data", 0o700)       # his trades: not for another user of this computer
        n = 0
        for p in sorted((out / "data").rglob("*")) if (out / "data").exists() else []:
            if p.is_file():
                to = root / p.relative_to(out)
                to.parent.mkdir(parents=True, exist_ok=True)
                _put(p, to)
                n += 1
        for name in SETTINGS:
            if (out / name).exists():
                _put(out / name, root / name)
                os.chmod(root / name, 0o600)
        target.parent.mkdir(parents=True, exist_ok=True)
        _put(out / "hub.db", target)
    if query := handed.pop(QUERY, None):
        _keep_query(root, query)
    kept = {name: _keep(name, v) for name, v in handed.items()}
    return {"files": n, "secrets": kept, "check": windows_paths(config.load_settings(root))}


def _put(src: Path, to: Path) -> None:
    part = to.with_name(to.name + ".part")
    part.write_bytes(src.read_bytes())
    os.utime(part, (src.stat().st_mtime, src.stat().st_mtime))
    os.replace(part, to)


def _keep(name: str, value: str) -> str:
    if name in crypt.NAMES:
        return crypt.secret_set(name, value)
    try:
        import keyring
        keyring.set_password(crypt.SERVICE, name, value)
        return "keyring"
    except Exception:  # noqa: BLE001
        return "not kept: no keyring here, add it by hand"


def windows_paths(settings: dict, at: str = "") -> list[str]:
    """Settings that still name a folder of a Windows PC (the names of the settings, not their values)."""
    out = []
    for k, v in settings.items():
        name = f"{at}{k}"
        if isinstance(v, dict):
            out += windows_paths(v, name + ".")
        elif any(isinstance(x, str) and WIN_PATH.search(x) for x in (v if isinstance(v, list) else [v])):
            out.append(name)
    return out

