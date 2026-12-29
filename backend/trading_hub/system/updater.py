"""N8: self-updater (OD desk/updater's git step). Checks how far the hub's git checkout is behind its upstream and,
on the POST, fast-forwards it (`git pull --ff-only`). Refuses when the checkout has local changes or has diverged:
it never merges, rebases or discards anything. A restart is needed afterwards (the page says so); if
pyproject.toml or package.json changed, it says to reinstall dependencies too."""
from __future__ import annotations

import re
import subprocess

from trading_hub import config


def _git(*args: str, timeout: int = 60) -> tuple[int, str]:
    try:
        r = subprocess.run(["git", "-C", str(config.root()), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, f"{type(e).__name__}: {e}"
    return r.returncode, (r.stdout or r.stderr).strip()


def check(fetch: bool = True) -> dict:
    rc, branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    if rc:
        return {"ok": False, "error": "not a git checkout: update by downloading the new version"}
    rc, up = _git("rev-parse", "--abbrev-ref", "@{u}")
    if rc:
        return {"ok": False, "branch": branch, "error": "this branch has no upstream to update from"}
    if fetch:
        rc, out = _git("fetch", "--quiet")
        if rc:
            return {"ok": False, "branch": branch, "error": f"fetch failed: {out[:200]}"}
    _, counts = _git("rev-list", "--left-right", "--count", "HEAD...@{u}")
    ahead, behind = (int(x) for x in counts.split()) if counts else (0, 0)
    _, dirty = _git("status", "--porcelain", "--untracked-files=no")
    _, head = _git("log", "-1", "--format=%h %cs %s")
    _, new = _git("log", "--format=%h %s", "HEAD..@{u}", "-20")
    return {"ok": True, "branch": branch, "upstream": up, "head": head, "ahead": ahead, "behind": behind,
            "dirty": bool(dirty), "incoming": new.splitlines() if new else []}


def update() -> dict:
    c = check()
    if not c.get("ok"):
        return c
    if c["dirty"]:
        return {**c, "ok": False, "error": "local changes in the checkout: not updating (commit or discard them first)"}
    if c["ahead"]:
        return {**c, "ok": False, "error": "this checkout has commits the upstream doesn't: not updating"}
    if not c["behind"]:
        return {**c, "updated": False, "detail": "already up to date"}
    _, before = _git("rev-parse", "HEAD")
    rc, out = _git("pull", "--ff-only", "--quiet", timeout=180)
    if rc:
        return {**c, "ok": False, "error": f"pull failed: {out[:200]}"}
    _, changed = _git("diff", "--name-only", before, "HEAD")
    deps = [f for f in changed.splitlines() if f.endswith(("pyproject.toml", "package.json", "package-lock.json"))]
    return {**check(fetch=False), "updated": True, "restart": True,
            "detail": "Updated. Restart the hub" + (" after reinstalling dependencies (" + ", ".join(deps) + " changed)" if deps else "") + "."}


_followed: dict[str, tuple[float, str]] = {}


def follow(commit: str) -> str | None:
    """The waiting computer brings itself to the version the hub runs on the other one (twin/): one he has already let in there.
    Fast-forward only, then the parts that changed. "updated": start again. Anything else says in words what is in the way."""
    import time
    if (old := _followed.get(commit)) and time.monotonic() - old[0] < 3600:
        return old[1]
    said = _follow(commit)
    _followed[commit] = (time.monotonic(), said)
    return said


def _follow(commit: str) -> str:
    import shutil
    import sys
    by_hand = "update it by hand (docs/MAC.md)"
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        return f"the other computer's version isn't known: {by_hand}"
    _, dirty = _git("status", "--porcelain", "--untracked-files=no")
    if dirty:
        return f"this computer's hub has local changes and stays on its own version: {by_hand}"
    rc, out = _git("fetch", "--quiet", "origin", timeout=180)
    if rc:
        return f"the new version could not be fetched ({out[:120]})"
    if _git("merge-base", "--is-ancestor", commit, "origin/main")[0]:
        return f"the other computer runs a version that isn't in main: {by_hand}"
    _, before = _git("rev-parse", "HEAD")
    if not _git("merge-base", "--is-ancestor", commit, "HEAD")[0]:
        return "this computer has a newer version than the other one"
    rc, out = _git("merge", "--ff-only", "--quiet", commit, timeout=180)
    if rc:
        return f"the new version could not be put in place ({out[:120]}): {by_hand}"
    changed = _git("diff", "--name-only", before, commit)[1].splitlines()
    steps = []
    if any(f in ("backend/pyproject.toml", "backend/constraints.txt") for f in changed):
        steps.append(("backend", [sys.executable.replace("pythonw", "python"), "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "-e", ".[tws]", "-c", "constraints.txt"]))
    if any(f.startswith("frontend/") for f in changed):
        npm = shutil.which("npm")
        if not npm:
            _git("reset", "--hard", before)      # nothing of his is lost: the checkout was clean, and this only undoes the step above
            return f"the pages of the new version can't be built here, npm wasn't found: {by_hand}"
        if "frontend/package-lock.json" in changed:
            steps.append(("frontend", [npm, "ci", "--no-audit", "--no-fund", "--loglevel=error"]))
        steps.append(("frontend", [npm, "run", "build"]))
    for where, cmd in steps:
        try:
            r = subprocess.run(cmd, cwd=config.root() / where, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            failed = None if r.returncode == 0 else (r.stderr or r.stdout).strip()[-160:]
        except (OSError, subprocess.TimeoutExpired) as e:
            failed = type(e).__name__
        if failed:
            _git("reset", "--hard", before)
            return f"the new version didn't install ({failed}): {by_hand}"
    return "updated"
