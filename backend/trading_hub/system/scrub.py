"""Privacy scrub for anything that leaves the laptop (L1 e-mail, L3 site, L4 file). Ported from OD desk/snapshot.py:
account IDs become their alias (unknown ones "acct-xN"), e-mail addresses "(e-mail)", the home folder "~"."""
from __future__ import annotations

import os
import re

ACCT = re.compile(r"\b(?:DU|U|F)\d{5,}\b")
MAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def scrubber(settings: dict):
    alias = {str(v): k for k, v in (settings.get("accounts") or {}).items() if v and str(v) != "U0000000"}
    home = os.path.expanduser("~")
    home_re = re.compile(re.escape(home), re.I) if len(home) > 1 else None

    def s(v: str) -> str:
        for a, b in alias.items():
            v = v.replace(a, b)
        v = ACCT.sub(lambda m: alias.setdefault(m.group(0), f"acct-x{len(alias) + 1}"), v)
        v = MAIL.sub("(e-mail)", v)
        return home_re.sub("~", v) if home_re else v

    def walk(o):
        if isinstance(o, str):
            return s(o)
        if isinstance(o, dict):
            return {walk(k) if isinstance(k, str) else k: walk(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [walk(v) for v in o]
        return o
    return walk


def leaks(text: str, settings: dict) -> list[str]:
    """What a scrubbed text still holds that it must not (the validation gate). Empty = clean."""
    out = []
    ids = [str(v) for v in (settings.get("accounts") or {}).values() if v and str(v) != "U0000000"]
    if any(i in text for i in ids) or ACCT.search(text):
        out.append("an account ID")
    if MAIL.search(text):
        out.append("an e-mail address")
    return out
