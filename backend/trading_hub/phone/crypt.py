"""AES-256-GCM over gzipped JSON with a random 32-byte key (no passphrase: the key travels to the phone once, inside
the pairing QR code). Secrets live in the OS keyring (service "trading-hub"), or, where no keyring backend exists, in
data/phone_secrets.json (git-ignored)."""
from __future__ import annotations

import base64
import gzip
import json
import logging
import os
from datetime import UTC, datetime

from trading_hub import config

log = logging.getLogger(__name__)
SERVICE = "trading-hub"
NAMES = ("phone_key", "phone_github", "phone_push", "flex_token", "twin_key")   # twin_key: locks what the two computers share (twin/); phone_push: signs alerts (push.py); flex_token: the IBKR statement token (pnl/flex.py)


def _file():
    return config.root() / "data" / "phone_secrets.json"


def secret_get(name: str) -> str | None:
    env = os.environ.get(f"TRADING_HUB_{name.upper()}")
    if env:
        return env
    try:
        import keyring  # optional
        v = keyring.get_password(SERVICE, name)
        if v:
            return v
    except Exception:  # noqa: BLE001 - no keyring backend: fall back to the data file
        pass
    try:
        return json.loads(_file().read_text(encoding="utf-8")).get(name) or None
    except (OSError, ValueError):
        return None


def _forget_file(name: str) -> None:
    f = _file()
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.pop(name, None) is not None:
            f.write_text(json.dumps(d), encoding="utf-8")
    except (OSError, ValueError, AttributeError):
        pass


def secret_where(name: str) -> str | None:
    """Where secret_get finds it: "environment", "keyring", "file", or None."""
    if os.environ.get(f"TRADING_HUB_{name.upper()}"):
        return "environment"
    try:
        import keyring  # optional
        if keyring.get_password(SERVICE, name):
            return "keyring"
    except Exception:  # noqa: BLE001 - no keyring backend
        pass
    return "file" if secret_get(name) else None


def secret_set(name: str, value: str | None) -> str:
    """Store (or with None, forget) a secret. Returns where it went: "keyring" or "file"."""
    if name not in NAMES:
        raise ValueError(f"unknown secret {name!r}")
    try:
        import keyring
        if value is None:
            try:
                keyring.delete_password(SERVICE, name)
            except Exception:  # noqa: BLE001 - nothing stored
                pass
        else:
            keyring.set_password(SERVICE, name, value)
            if keyring.get_password(SERVICE, name) == value:
                _forget_file(name)      # a copy from before the keyring worked must not stay on disk
                return "keyring"
    except Exception:  # noqa: BLE001 - no usable keyring: the git-ignored data file
        log.info("no keyring backend, keeping %s in data/phone_secrets.json", name)
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    if value is None:
        d.pop(name, None)
    else:
        d[name] = value
    f.write_text(json.dumps(d), encoding="utf-8")
    try:
        os.chmod(f, 0o600)  # owner only (no effect on Windows, where the keyring is used anyway)
    except OSError:
        pass
    return "file"


def new_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")


def _key_bytes(key: str) -> bytes:
    raw = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
    if len(raw) != 32:
        raise ValueError("phone key must be 32 bytes")
    return raw


def encrypt(payload: dict, key: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    iv = os.urandom(12)
    raw = gzip.compress(json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8"), 9)
    ct = AESGCM(_key_bytes(key)).encrypt(iv, raw, b"hub-phone/1")
    b = lambda x: base64.b64encode(x).decode()  # noqa: E731
    return {"v": "hub-phone/1", "built": datetime.now(UTC).isoformat(timespec="seconds"), "iv": b(iv), "ct": b(ct)}


def decrypt(blob: dict, key: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    d = base64.b64decode
    raw = AESGCM(_key_bytes(key)).decrypt(d(blob["iv"]), d(blob["ct"]), b"hub-phone/1")
    return json.loads(gzip.decompress(raw))
