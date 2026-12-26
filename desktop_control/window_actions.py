"""window_action: close, minimize, maximize, restore, move or resize a window, and look whether it happened.
Coordinates here are real pixels, as in Backend.windows()."""
from __future__ import annotations

import time

from .backends.base import Backend, BackendError

ACTIONS = ("close", "minimize", "maximize", "restore", "move", "resize")
TIMEOUT = 2.0    # s: how long a window may take
POLL = 0.1
TOLERANCE = 2    # px
_clock, _sleep = time.monotonic, time.sleep


def check(window: str, action: str, x: int | None, y: int | None, width: int | None, height: int | None) -> None:
    if action not in ACTIONS:
        raise BackendError(f"action: {', '.join(ACTIONS)}, not {action!r}")
    if not window.strip():
        raise BackendError('give window (its id, a part of the title or app name, or "active")')
    given = {k for k, v in (("x", x), ("y", y), ("width", width), ("height", height)) if v is not None}
    need = {"move": {"x", "y"}, "resize": {"width", "height"}}.get(action, set())
    if given != need:
        raise BackendError(f"give {' and '.join(sorted(need))} for {action}, nothing else" if need else
                           f"give x, y, width and height only for move and resize, not for {action}")
    if action == "resize" and (width < 1 or height < 1):
        raise BackendError("give width and height above 0")


def rivals(rows: list[dict], query: str, w: dict) -> list[dict]:
    """The windows `query` fits as well as `w`: an id or a title given in full is clear, a part may not be."""
    q = query.casefold()
    try:
        if w["id"] == query or int(w["id"], 0) == int(query, 0):
            return []
    except ValueError:
        pass
    same = [r for r in rows if r["title"].casefold() == q] or \
           [r for r in rows if q in r["title"].casefold() or q in r["app"].casefold()]
    return same if len(same) > 1 else []


def perform(be: Backend, w: dict, action: str, box: tuple[int, int] | None, check_cancel) -> tuple[str, dict]:
    """(what came of it, the window as it is now): "done", "already", "still open", "nothing", "unknown",
    "other" (moved or resized to something else than asked), "unhidden"/"unmaximized" for restore."""
    def now() -> dict | None:
        return next((r for r in be.windows() if r["id"] == w["id"]), None)

    def wait(ok) -> bool:
        end = _clock() + TIMEOUT
        while True:
            check_cancel()
            if ok():
                return True
            if _clock() >= end:
                return False
            _sleep(POLL)
    if action == "close":
        be.window_do(w, "close")
        return ("done" if wait(lambda: now() is None) else "still open"), w
    if action in ("minimize", "maximize") or (action == "restore" and w["hidden"]):
        if action == "maximize":
            def state():
                return be.window_maximized(w)
            if w["hidden"]:
                be.focus(w)
        else:
            def state():
                return (now() or {}).get("hidden")
        want = action != "restore"
        if state() is want and not (action == "maximize" and w["hidden"]):
            return "already", w
        be.window_do(w, action)
        if wait(lambda: state() is want):
            return ("done" if want else "unhidden"), now() or w
        return ("unknown" if state() is None else "nothing"), w
    maximized = be.window_maximized(w)
    if action == "restore":
        if maximized is False and w["hidden"] is False:
            return "already", w
        be.window_do(w, "restore")
        if wait(lambda: be.window_maximized(w) is False):
            return ("unmaximized" if maximized else "unknown"), now() or w
        return ("unknown" if be.window_maximized(w) is None else "nothing"), w
    if w["hidden"] or maximized:
        raise BackendError(f'window "{w["title"]}" is {"minimized" if w["hidden"] else "maximized"}: restore it first, '
                           f"nothing was done")
    keys = ("x", "y") if action == "move" else ("w", "h")

    def at() -> tuple | None:
        r = now()
        return r and tuple(r[k] for k in keys)

    def there(p) -> bool:
        return p is not None and all(abs(a - b) <= TOLERANCE for a, b in zip(p, box))
    was, seen = at(), []
    if there(was):
        return "already", w
    be.window_do(w, action, box)

    def quiet() -> bool:
        seen.append(at())
        return there(seen[-1]) or (seen[-1] != was and len(seen) > 3 and len(set(seen[-4:])) == 1)
    wait(quiet)
    fresh = now()
    if fresh is None:
        raise BackendError(f'window "{w["title"]}" was closed meanwhile')
    return ("done" if there(at()) else "other" if at() != was else "nothing"), fresh
