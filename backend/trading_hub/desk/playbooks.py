"""Strategy playbooks (12 Dec 2026): read-only reference text from `playbooks.yaml`.

Each entry pairs the hub's own rule with an outside teacher's playbook. Where they differ the hub rule stays the rule
and the playbook is shown as "reference, not tested". Text only: nothing here feeds a verdict, size, check or number.
"""
from __future__ import annotations

from pathlib import Path

import yaml

PATH = Path(__file__).resolve().parent / "playbooks.yaml"
FIELDS = ("entry", "target", "defense", "best_time", "worst_time")
VERDICTS = {"agrees": "matches the hub rule", "differs": "reference, not tested", "own": "the hub's own card"}


def load() -> list[dict]:
    rows = yaml.safe_load(PATH.read_text(encoding="utf-8")) or []
    for r in rows:
        r["verdict_label"] = VERDICTS.get(r.get("verdict"), "reference, not tested")
        r.setdefault("differences", [])
    return rows
