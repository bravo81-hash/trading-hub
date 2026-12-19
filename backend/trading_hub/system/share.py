"""Sharing (C9): L4 encrypted offline file and L3 public market-only page. Ported from OD desk/snapshot.py and
cloud/build.py, PV scanner/snapshot.py (one self-contained HTML file for the locked-down work PC).

Both are built from the hub's own GET routes, rendered in-process (no TWS calls), then scrubbed (system/scrub.py).
- Encrypted file: every private view, gzipped, AES-256-GCM under a key from your passphrase (PBKDF2-SHA256, 600k
  rounds). The passphrase is used once and never stored. The file opens in any browser, offline, and decrypts there.
- Public page: market data only (no positions, P&L, plans, journal or held names) and must pass the leak check
  (no account ID, no e-mail address) or it is not written. Publishing it (GitHub Pages) is a separate manual step.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import os
from datetime import UTC, datetime

from .scrub import leaks, scrubber

ITER = 600_000
PRIVATE = ["freshness", "positions", "risk", "pnl", "risk/trades", "risk/book", "risk/gap", "risk/plans", "risk/capital",
           "risk/limits", "review/journal", "review/evidence", "review/scoreboard", "desk/heads", "desk/rules",
           "desk/tws-text", "index/a14", "index/f49", "index/pick", "index/fly/overview", "market/regime",
           "market/vix-conditions", "market/readiness", "market/term", "market/calendar"]
PUBLIC = ["market/regime", "market/vix-conditions", "market/readiness", "market/breadth", "market/volatility",
          "market/sectors", "market/cross-asset", "market/term", "market/calendar", "market/seasonality"]


def collect(app, paths: list[str]) -> dict:
    """{path: payload or {"missing": reason}} from in-process GETs. A failing view is recorded as missing."""
    from fastapi.testclient import TestClient
    # Not used as a context manager on purpose: that would run the app's start-up (loops, TWS) a second time.
    c = TestClient(app, base_url="http://localhost:8800")
    out = {}
    try:
        for p in paths:
            try:
                r = c.get(f"/api/{p}")
                out[p] = r.json() if r.status_code == 200 else {"missing": f"HTTP {r.status_code}: {r.text[:160]}"}
            except Exception as e:  # noqa: BLE001 - one broken view must not stop the export; it says so
                out[p] = {"missing": f"{type(e).__name__}: {e}"[:200]}
    finally:
        c.close()
    return out


def encrypt(payload: dict, passphrase: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not isinstance(passphrase, str) or len(passphrase) < 12:
        raise ValueError("Use a passphrase of at least 12 characters (four or more unrelated words is best).")
    salt, iv = os.urandom(16), os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, ITER, 32)
    raw = gzip.compress(json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8"), 9)
    ct = AESGCM(key).encrypt(iv, raw, None)
    b = lambda x: base64.b64encode(x).decode()  # noqa: E731
    return {"v": 1, "built": datetime.now(UTC).isoformat(timespec="seconds"), "kdf": "PBKDF2-SHA256", "iter": ITER,
            "salt": b(salt), "iv": b(iv), "ct": b(ct)}


def decrypt(blob: dict, passphrase: str) -> dict:
    """For tests and the command line; the browser does the same with WebCrypto."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    d = lambda x: base64.b64decode(x)  # noqa: E731
    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), d(blob["salt"]), blob["iter"], 32)
    return json.loads(gzip.decompress(AESGCM(key).decrypt(d(blob["iv"]), d(blob["ct"]), None)))


VIEWER_CSS = ("body{font:14px -apple-system,Segoe UI,sans-serif;background:#0f1115;color:#e6e6e6;margin:16px;max-width:1200px}"
              "input,button{font:inherit;padding:6px 10px;background:#171a21;color:#e6e6e6;border:1px solid #2a2f3a;border-radius:6px}"
              "details{border:1px solid #2a2f3a;border-radius:8px;margin:6px 0;padding:6px 10px;background:#171a21}"
              "summary{cursor:pointer;font-weight:600}pre{white-space:pre-wrap;font:12px ui-monospace,monospace;color:#c9ccd1}"
              ".m{color:#9aa0a6}.r{color:#ef5350}")

_RENDER = """
function show(d){const o=document.getElementById('out');o.innerHTML='';
 for(const [k,v] of Object.entries(d)){const e=document.createElement('details');const s=document.createElement('summary');
  s.textContent=k+(v&&v.missing?'  (missing: '+v.missing+')':'');e.appendChild(s);const p=document.createElement('pre');
  p.textContent=JSON.stringify(v,null,1);e.appendChild(p);o.appendChild(e);}}
"""

_DECRYPT = """
const B=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
async function open_(){const m=document.getElementById('msg');m.textContent='Decrypting…';
 try{const pw=new TextEncoder().encode(document.getElementById('pw').value);
  const base=await crypto.subtle.importKey('raw',pw,'PBKDF2',false,['deriveKey']);
  const key=await crypto.subtle.deriveKey({name:'PBKDF2',salt:B(BLOB.salt),iterations:BLOB.iter,hash:'SHA-256'},base,{name:'AES-GCM',length:256},false,['decrypt']);
  const gz=await crypto.subtle.decrypt({name:'AES-GCM',iv:B(BLOB.iv)},key,B(BLOB.ct));
  const txt=await new Response(new Blob([gz]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
  m.textContent='';show(JSON.parse(txt));}catch(e){m.innerHTML='<span class=r>Wrong passphrase or damaged file.</span>';}}
"""


def _js(o) -> str:
    """JSON safe inside a <script> block."""
    return json.dumps(o, default=str).replace("</", "<\\/").replace("<!--", "<\\!--")


def offline_html(blob: dict) -> str:
    """One self-contained file: no network, decrypts in the browser."""
    return ("<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>trading-hub offline copy</title><style>{VIEWER_CSS}</style></head><body>"
            f"<h1 style='font-size:18px'>trading-hub offline copy</h1><p class=m>Built {blob['built']} (UTC). Read-only, "
            "frozen at that time. Your passphrase never leaves this page.</p>"
            "<input id=pw type=password placeholder='Passphrase' autofocus> <button onclick='open_()'>Open</button> <span id=msg></span>"
            f"<div id=out></div><script>const BLOB={_js(blob)};{_RENDER}{_DECRYPT}"
            "document.getElementById('pw').addEventListener('keydown',e=>{if(e.key==='Enter')open_()});</script></body></html>")


def build_offline(app, settings: dict, passphrase: str) -> tuple[str, dict]:
    data = scrubber(settings)(collect(app, PRIVATE))
    blob = encrypt(data, passphrase)
    return offline_html(blob), {"views": len(data), "missing": sorted(k for k, v in data.items() if isinstance(v, dict) and "missing" in v)}


def build_public(app, settings: dict) -> tuple[str | None, dict]:
    """(html or None, report). None when the validation gate fails: nothing is written."""
    data = scrubber(settings)(collect(app, PUBLIC))
    text = json.dumps(data, default=str)
    bad = leaks(text, settings)
    have = [k for k, v in data.items() if not (isinstance(v, dict) and "missing" in v)]
    rep = {"views": len(have), "missing": sorted(set(data) - set(have)), "leaks": bad}
    if bad or not have:
        rep["error"] = f"Not built: holds {', '.join(bad)}" if bad else "Not built: every market view is missing"
        return None, rep
    built = datetime.now(UTC).isoformat(timespec="seconds")
    html = ("<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>Market snapshot</title><style>{VIEWER_CSS}</style></head><body><h1 style='font-size:18px'>Market snapshot</h1>"
            f"<p class=m>Built {built} (UTC). Market data only; heuristic studies are labelled in each view.</p><div id=out></div>"
            f"<script>{_RENDER}show({_js(data)});</script></body></html>")
    return html, rep
