"""Is a saved daily bar really that day's close? (BUG-30, third review 23 Dec 2026). One rule for every source and store.

A bar saved in the last hour carries the right date and the wrong close, and a free source runs 15 minutes late. So a bar is
the close only when it was fetched after the close had settled, and a bar that came back unchanged shortly after the close
proves nothing: the source may still be sending the old one.
"""
from __future__ import annotations

from datetime import date

from . import calendar as nyse

SETTLE = 15 * 60         # seconds after the close before a free source's daily bar is final (Yahoo runs 15 minutes late)
SAME_BAR = 2 * 3600      # a bar that comes back unchanged is believed only this long after the close: it may still be the old one


def fetch_time(day: date, same: bool, was: float | None, at: float) -> float | None:
    """The time to remember for `day`'s bar fetched at `at`. `same`: it is exactly the bar that was already saved at `was`.
    An early bar that comes back the same within SAME_BAR keeps its old time, so it still reads as early and is asked for
    again. One that nobody could date stays undated (None) for the same reason."""
    if not same:
        return at
    end = nyse.session_close(day)
    if end is None or at >= end.timestamp() + SAME_BAR or (was is not None and was >= end.timestamp() + SETTLE):
        return at
    return was
