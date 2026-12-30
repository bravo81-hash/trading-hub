"""`python -m trading_hub serve`: the hub, or the waiting page while the other computer has it."""
from __future__ import annotations

import logging
import logging.config
import threading
import time

from . import keeper, link, role

log = logging.getLogger(__name__)


FILES = 4096


def more_files() -> int | None:
    """macOS gives a program it starts by itself 256 open files. The hub holds over half of them, so a download of many tickers at once ran out:
    no names looked up, no database opened (BUG-215). Returns the limit from now on; None where there is none to set (Windows)."""
    try:
        import resource
    except ImportError:
        return None
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    top = FILES if hard == resource.RLIM_INFINITY else min(FILES, hard)
    if soft == resource.RLIM_INFINITY or soft >= top:
        return soft
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (top, hard))
    except (OSError, ValueError):
        log.warning("open files stay limited to %s", soft)
        return soft
    return top


def run(port: int, log_config: dict) -> int:
    import uvicorn
    more_files()
    if role.on():
        logging.config.dictConfig(log_config)
        link.running()
        if not wait(port, log_config):
            link.start_again()
            return 0
    server = uvicorn.Server(uvicorn.Config("trading_hub.app:app", host="127.0.0.1", port=port, log_config=log_config, timeout_graceful_shutdown=10))
    moved = threading.Event()

    def stop() -> None:
        moved.set()
        server.should_exit = True
    keeper.stop_hub = stop
    server.run()
    if moved.is_set():
        link.start_again()
    return 0 if server.started else 3


def wait(port: int, log_config: dict) -> bool:
    """The waiting page on the hub's own port until this computer gets the hub. False: start this program again."""
    import uvicorn

    from trading_hub.system import updater

    from . import imports, waiting
    from .waiter import Waiter
    w = Waiter(link.store())
    if w.step():       # it had the hub and still has it: nothing to wait for
        return True
    over, won = threading.Event(), []
    server = uvicorn.Server(uvicorn.Config(waiting.make(w), host="127.0.0.1", port=port, log_config=log_config, timeout_graceful_shutdown=3))

    def look() -> None:
        try:
            won.append(w.run(over, updater.follow))
        except Exception:
            log.exception("waiting ended")
        server.should_exit = True
    t = threading.Thread(target=look, name="twin-wait", daemon=True)
    t.start()
    threading.Thread(target=imports.loop, args=(over,), name="twin-imports", daemon=True).start()
    for _ in range(20):        # the hub that just stopped here may still hold the port for a moment
        try:
            server.run()
        except SystemExit:      # uvicorn's way of saying that the port is taken
            server.should_exit = False
        if server.started or over.is_set() or won:
            break
        time.sleep(1)
    over.set()
    w.wake.set()
    t.join(30)
    if not won and not server.started:
        raise SystemExit(f"port {port} is in use")
    return bool(won and won[0])
