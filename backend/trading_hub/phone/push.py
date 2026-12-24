"""Web Push to the phone app (N16, 24 Dec 2026): one short message, encrypted for the phone (RFC 8291, aes128gcm) and signed with the hub's own
key (RFC 8292, VAPID). It goes through the phone browser's push service, which can't read it and needs no account.

Only the message itself lives here. What is worth an alert, and when, is in alerts.py."""
from __future__ import annotations

import base64
import json
import os
import time
from urllib.parse import urlsplit

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import crypt

SECRET = "phone_push"
RECORD, MOST = 4096, 3000               # one record; a message is far shorter
KEEP_S = 4 * 3600                       # the push service drops an alert the phone couldn't get within this
TIMEOUT = 15
# Where browsers keep their mailboxes. The address comes from the phone, and the hub posts to nothing else.
HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com", ".notify.windows.com", ".push.apple.com")


class Gone(RuntimeError):
    """The phone took its permission back, or the app was removed: forget this address."""


def b64(x: bytes) -> str:
    return base64.urlsafe_b64encode(x).decode().rstrip("=")


def unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _raw(pub: ec.EllipticCurvePublicKey) -> bytes:
    return pub.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _private(raw: bytes) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(raw, "big"), ec.SECP256R1())


def own_key() -> ec.EllipticCurvePrivateKey:
    """The hub's signing key, made once and kept with the other phone secrets."""
    kept = crypt.secret_get(SECRET)
    if not kept:
        kept = b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, "big"))
        crypt.secret_set(SECRET, kept)
    return _private(unb64(kept))


def public_key() -> str:
    """What the phone needs to accept messages from this hub and nobody else."""
    return b64(_raw(own_key().public_key()))


def clean(sub: object) -> dict:
    """{endpoint, p256dh, auth} of a phone's subscription. Raises ValueError for anything that isn't a browser's own mailbox."""
    sub = sub if isinstance(sub, dict) else {}
    keys, end = sub.get("keys") if isinstance(sub.get("keys"), dict) else {}, str(sub.get("endpoint") or "")
    u = urlsplit(end)
    host = u.hostname or ""
    if u.scheme != "https" or u.port not in (None, 443) or u.username or not any(host == h or (h[0] == "." and host.endswith(h)) for h in HOSTS) or len(end) > 1000:
        raise ValueError("not a push address the hub knows")
    p256dh, auth = str(keys.get("p256dh") or ""), str(keys.get("auth") or "")
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(p256dh))         # raises ValueError when it is no key
    if len(unb64(auth)) != 16:
        raise ValueError("the push secret has the wrong length")
    return {"endpoint": end, "p256dh": p256dh, "auth": auth}


def _hkdf(salt: bytes, key: bytes, info: bytes, n: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=n, salt=salt, info=info).derive(key)


def seal(text: bytes, p256dh: str, auth: str, *, once: ec.EllipticCurvePrivateKey | None = None, salt: bytes | None = None) -> bytes:
    """The encrypted body. `once` (a key used for this message only) and `salt` are given by the test of the RFC's own example."""
    if len(text) > MOST:
        raise ValueError("the message is too long")
    once, salt, phone = once or ec.generate_private_key(ec.SECP256R1()), salt or os.urandom(16), unb64(p256dh)
    mine = _raw(once.public_key())
    shared = once.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), phone))
    ikm = _hkdf(unb64(auth), shared, b"WebPush: info\0" + phone + mine, 32)
    key, nonce = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\0", 16), _hkdf(salt, ikm, b"Content-Encoding: nonce\0", 12)
    return salt + RECORD.to_bytes(4, "big") + bytes([len(mine)]) + mine + AESGCM(key).encrypt(nonce, text + b"\x02", None)


def signed(endpoint: str, contact: str, now: float | None = None) -> str:
    """The Authorization header: who sends, for which push service, valid for twelve hours."""
    u, key = urlsplit(endpoint), own_key()
    part = lambda d: b64(json.dumps(d, separators=(",", ":")).encode())  # noqa: E731
    head = f"{part({'typ': 'JWT', 'alg': 'ES256'})}.{part({'aud': f'{u.scheme}://{u.netloc}', 'exp': int((now or time.time()) + 12 * 3600), 'sub': contact})}"
    r, s = decode_dss_signature(key.sign(head.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={head}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={b64(_raw(key.public_key()))}"


def send(sub: dict, message: dict, contact: str, post=requests.post) -> None:
    """One message to one phone. Raises Gone when the address no longer exists, RuntimeError for any other refusal."""
    body = seal(json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode(), sub["p256dh"], sub["auth"])
    r = post(sub["endpoint"], data=body, timeout=TIMEOUT, allow_redirects=False, headers={
        "Authorization": signed(sub["endpoint"], contact), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(KEEP_S), "Urgency": "high"})
    if r.status_code in (404, 410):
        raise Gone("the phone no longer takes alerts")
    if not 200 <= r.status_code < 300:
        raise RuntimeError(f"the push service answered {r.status_code}")
