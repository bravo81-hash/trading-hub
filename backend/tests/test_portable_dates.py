"""The hub runs on Windows: strftime codes like %-d (no leading zero) are Linux/Mac only and raise there."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "trading_hub"


def test_no_platform_only_strftime_codes():
    bad = [f"{p.relative_to(ROOT)}:{i}" for p in ROOT.rglob("*.py")
           for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if "strftime" in line and re.search(r"%-[dmHIMSjyb]", line)]
    assert not bad, f"%-x strftime codes fail on Windows: {bad}"
