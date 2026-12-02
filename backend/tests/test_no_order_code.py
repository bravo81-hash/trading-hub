"""Only trading_hub/staging/ may build or place orders (docs/PROPOSALS.md, Order staging)."""
import re
from pathlib import Path

PKG = Path(__file__).resolve().parents[1] / "trading_hub"
STAGING = PKG / "staging"

FORBIDDEN = re.compile(
    r"\bplaceOrder\b|\bcancelOrder\b|\bLimitOrder\b|\bMarketOrder\b|\bStopOrder\b"
    r"|\bComboLeg\b|\bOrder\s*\(|\btransmit\b|\bbracketOrder\b"
)


def _py_files_outside_staging():
    for p in PKG.rglob("*.py"):
        if STAGING not in p.parents:
            yield p


def test_no_order_code_outside_staging():
    hits = []
    for p in _py_files_outside_staging():
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if FORBIDDEN.search(line):
                hits.append(f"{p.relative_to(PKG)}:{n}: {line.strip()}")
    assert not hits, "order code outside staging/:\n" + "\n".join(hits)


def test_ib_connections_are_read_only():
    """Any IB connect call outside staging/ must pass readonly=True."""
    hits = []
    for p in _py_files_outside_staging():
        text = p.read_text(encoding="utf-8")
        for m in re.finditer(r"\.connect(?:Async)?\(([^)]*)\)", text):
            args = m.group(1)
            if ("clientId" in args or "port" in args) and "readonly=True" not in args:
                line = text[: m.start()].count("\n") + 1
                hits.append(f"{p.relative_to(PKG)}:{line}")
    assert not hits, "IB connection without readonly=True outside staging/: " + ", ".join(hits)
