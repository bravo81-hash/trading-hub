"""Held positions by ticker: structure names, direction, "Already held" badges.  (A12, G7c)

# from: pv_scanner_v2 scanner/positions.py. The structure detection, bias,
# aggregation and badge logic are unchanged. Dropped: PV's own TWS connection
# (client 78), its JSON cache and the manual held_tickers fallback. Rows now
# come from the one C1 IBKR snapshot (already aliased), so TWS is read once
# for every tab and no account ID is ever in a row.

Rough labels for a human: a heuristic, not a risk model.
"""

from __future__ import annotations

from collections import defaultdict

RIGHT_SIGN = {"C": 1, "P": -1}


def rows_from_legs(legs: list[dict]) -> list[dict]:
    """C1 canonical legs (account = alias) -> PV row shape. Flat and non-tradable lines dropped."""
    rows = []
    for leg in legs or []:
        sec = (leg.get("secType") or "STK").upper()
        qty = float(leg.get("qty") or 0)
        if qty == 0 or sec not in ("STK", "OPT", "FOP", "IND"):
            continue
        exp = str(leg.get("expiry") or "")
        if len(exp) == 8 and exp.isdigit():
            exp = f"{exp[:4]}-{exp[4:6]}-{exp[6:]}"
        rows.append({"symbol": str(leg.get("underlying") or "").upper().replace(" ", "-"), "secType": sec,
                     "right": (leg.get("right") or "")[:1].upper() or None,
                     "strike": float(leg.get("strike") or 0) or None, "expiry": exp or None, "qty": qty,
                     "account": leg.get("account") or "", "public": leg.get("account") or ""})
    return rows


def _leg_text(r: dict) -> str:
    q = r["qty"]
    if r["secType"] == "STK":
        return f"{q:+,.0f} shares"
    return f"{q:+.0f} {r['expiry']} {r['strike']:g}{r['right']}"


def detect_structures(rows: list[dict]) -> list[str]:
    """Rough structure names for one account's legs on one underlying (one entry per structure UNIT).

    v2.3: quantities are split into units so a -3/+2 put pair is one put spread plus one short put (v2.2 needed equal
    quantities, which left big SPX/RUT books as dozens of single legs); verticals pair the nearest strikes first."""
    stk = sum(r["qty"] for r in rows if r["secType"] == "STK")
    legs = []                                     # [right, expiry, strike, remaining signed qty]
    net = defaultdict(float)
    for r in rows:
        if r["secType"] != "STK" and r.get("right"):
            net[(r["right"], r["expiry"] or "", float(r["strike"] or 0))] += r["qty"]
    for (right, exp, k), q in sorted(net.items()):
        if q:
            legs.append([right, exp, k, q])
    out = []

    def take(a, b, n):
        a[3] -= n if a[3] > 0 else -n
        b[3] -= n if b[3] > 0 else -n

    # ZEBRA: +2 lower calls / -1 higher call, same expiry. BUG-40: only longs in excess of the shorts above them make a
    # ZEBRA, so +2/-2 is two bull call spreads (it read as a ZEBRA plus a naked short call).
    for L in legs:
        for Sh in legs:
            if L[0] == Sh[0] == "C" and L[1] == Sh[1] and L[3] >= 2 and Sh[3] <= -1 and Sh[2] > L[2]:
                above = sum(x[3] for x in legs if x[0] == "C" and x[1] == L[1] and x[2] > L[2] and x[3] < 0)
                n = int(min(L[3] // 2, -Sh[3], max(L[3] + above, 0)))
                for _ in range(n):
                    out.append("ZEBRA")
                L[3] -= 2 * n
                Sh[3] += n
    # verticals: same expiry + right, opposite signs, nearest strikes first, unit by unit
    pairs = sorted(((abs(L[2] - Sh[2]), i, j) for i, L in enumerate(legs) for j, Sh in enumerate(legs)
                    if L[0] == Sh[0] and L[1] == Sh[1] and L[3] > 0 > Sh[3] and L[2] != Sh[2]))
    for _, i, j in pairs:
        L, Sh = legs[i], legs[j]
        n = int(min(L[3], -Sh[3]))
        if n <= 0:
            continue
        bull = Sh[2] > L[2]
        name = {("C", True): "bull call spread", ("C", False): "bear call spread",
                ("P", True): "bull put spread", ("P", False): "bear put spread"}[(L[0], bull)]
        out += [name] * n
        take(L, Sh, n)
    # calendars / diagonals (same right, long leg later)
    for L in legs:
        for Sh in legs:
            if L is Sh or L[0] != Sh[0] or not (L[3] > 0 > Sh[3]) or not (L[1] > Sh[1]):
                continue
            n = int(min(L[3], -Sh[3]))
            kind = "calendar" if L[2] == Sh[2] else "diagonal"
            out += [f"{'call' if L[0] == 'C' else 'put'} {kind}"] * n
            take(L, Sh, n)
    short_calls = sum(-q for r_, e, k, q in legs if r_ == "C" and q < 0)
    for right, exp, k, q in legs:
        n = int(abs(q))
        if not n:
            continue
        if right == "P" and q < 0:
            out += ["cash-secured put" if stk <= 0 else "short put (with stock)"] * n
        elif right == "C" and q < 0:
            out += ["covered call" if stk >= 100 * short_calls else "short call"] * n
        elif right == "C":
            out += ["long call"] * n
        else:
            out += ["protective put" if stk > 0 else "long put"] * n
    if "covered call" in out and "short put (with stock)" in out:
        out.remove("covered call")
        out.remove("short put (with stock)")
        out.append("covered straddle (≈ 2 short puts)")
    if stk > 0 and not any(x.startswith(("covered", "short put")) for x in out):
        out.append("long stock")
    elif stk < 0:
        out.append("short stock")
    return out


def compact(names: list[str]) -> list[str]:
    """['long put', 'long put', 'bull put spread'] -> ['bull put spread', 'long put ×2'] (stable, most frequent first)."""
    from collections import Counter
    c = Counter(names)
    return [f"{k} ×{n}" if n > 1 else k for k, n in sorted(c.items(), key=lambda x: (-x[1], x[0]))]


def bias(rows: list[dict]) -> str:
    """Rough directional sign: shares/100 plus +1 per long call / short put contract, -1 per short call / long put."""
    score, signs = 0.0, set()
    for r in rows:
        if r["secType"] == "STK":
            v = r["qty"] / 100
        else:
            v = r["qty"] * RIGHT_SIGN.get(r["right"], 0)
        score += v
        if v:
            signs.add(v > 0)
    if len(signs) > 1 and abs(score) < 0.5:
        return "Mixed/Spread"
    return "Long exposure" if score > 0 else ("Short exposure" if score < 0 else "Mixed/Spread")


def aggregate(rows: list[dict]) -> dict[str, dict]:
    """{ticker: {accounts, public_accounts, structures, legs, bias, multi, shares}}"""
    by_t = defaultdict(list)
    for r in rows:
        by_t[r["symbol"]].append(r)
    out = {}
    for t, legs in sorted(by_t.items()):
        by_acct = defaultdict(list)
        for r in legs:
            by_acct[r["account"]].append(r)
        structs, pub_structs, detail = [], [], []
        pub = {r["account"]: r.get("public", "Account") for r in legs}
        n_units = 0
        for a, ar in by_acct.items():
            found = detect_structures(ar)
            n_units += len(found)
            for s in compact(found):
                structs.append(f"{s} ({a})")
                pub_structs.append(f"{s} ({pub[a]})")
            detail += [f"{a}: {_leg_text(r)}" for r in ar]
        names = [None] * n_units
        out[t] = {"ticker": t, "accounts": sorted(by_acct), "public_accounts": sorted(set(pub.values())),
                  "structures": structs, "public_structures": pub_structs, "legs": detail, "bias": bias(legs),
                  "multi": len(names) > 1, "shares": sum(r["qty"] for r in legs if r["secType"] == "STK")}
    return out


def badge(entry: dict | None, public: bool = False) -> str:
    if not entry:
        return ""
    n = len(entry["public_accounts"] if public else entry["accounts"])
    s = f"Already held: {n} account{'s' if n != 1 else ''} — {entry['bias'].lower()}"
    if entry.get("multi"):
        s += " · multiple structures"
    return s


def public_view(agg: dict[str, dict]) -> dict[str, dict]:  # for the snapshot mode (L-features)
    """Privacy-safe copy for the HTML snapshot: tickers, generic account labels, structure names, bias."""
    return {t: {"ticker": t, "accounts": e["public_accounts"], "structures": e["public_structures"],
                "bias": e["bias"], "multi": e["multi"], "badge": badge(e, public=True)} for t, e in agg.items()}
