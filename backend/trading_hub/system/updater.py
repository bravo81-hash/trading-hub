"""N8: self-updater (OD desk/updater's git step). Checks how far the hub's git checkout is behind its upstream and,
on the POST, fast-forwards it (`git pull --ff-only`). Refuses when the checkout has local changes or has diverged:
it never merges, rebases or discards anything. A restart is needed afterwards (the page says so); if
pyproject.toml or package.json changed, it says to reinstall dependencies too."""
from __future__ import annotations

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
