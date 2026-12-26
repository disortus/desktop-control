"""The human's stop: `desktop-control stop` leaves a file, the server refuses to act while it is there, and
only `desktop-control unlock` takes it away. No MCP tool can.

The server looks for the file and is never sent a signal: a killed server looks like a broken MCP to the client.
Commands and server read their environment separately (a hotkey and an MCP client seldom start programs
with the same one), so both folders are written and both are read. Not being able to look counts as a stop.
"""
from __future__ import annotations

import os
import sys
import time

FILE = "desktop-control.stop"
LIFTED = "desktop-control.unlocked"  # its time is the last unlock: tells a server that saw no stop that there was one
MESSAGE = "Stopped by the human. Only they can run: desktop-control unlock"


class Halt(BaseException):
    """The stop, on its way out of a tool. Not an Exception on purpose: the many `except Exception` of
    "a courtesy that must not fail the action" would swallow it, and input would go on."""

    def __init__(self, reason: str, done: str = ""):
        super().__init__(reason)
        self.reason = reason
        self.done = done  # what the tool had finished before the stop


def folders() -> list[str]:
    """Where the stop file may be: the runtime directory, if there is one, and the user's state directory."""
    out = []
    run = os.environ.get("XDG_RUNTIME_DIR", "")
    if os.path.isabs(run):
        out.append(run)
    state = os.environ.get("XDG_STATE_HOME", "")
    if not os.path.isabs(state):
        state = os.environ.get("LOCALAPPDATA", "") if os.name == "nt" else ""
    if not os.path.isabs(state):
        home = os.path.expanduser("~")
        state = os.path.join(home, ".local", "state") if os.path.isabs(home) else ""
    if state:
        out.append(os.path.join(state, "desktop-control"))
    return out


def blocked() -> str:
    """Why nothing may be done now, "" if there is no stop. No file and no folder mean no stop; any other
    failure to look is a refusal."""
    places = folders()
    if not places:
        return "Refused: cannot tell whether the human stopped the agent, there is no home or runtime directory"
    unknown = ""
    for d in places:
        try:
            os.lstat(os.path.join(d, FILE))
            return MESSAGE
        except (FileNotFoundError, NotADirectoryError):
            pass
        except (OSError, ValueError) as e:
            unknown = f"Refused: cannot tell whether the human stopped the agent, {d} cannot be read ({getattr(e, 'strerror', None) or e})"
    return unknown


def lifted() -> tuple[int | None, ...]:
    """The time of the last unlock in every folder (ns), None where there was none."""
    out: list[int | None] = []
    for d in folders():
        try:
            out.append(os.stat(os.path.join(d, LIFTED)).st_mtime_ns)
        except (OSError, ValueError):
            out.append(None)
    return tuple(out)


class Watch:
    """What one server knows about the stop."""

    def __init__(self) -> None:
        self.seen: tuple[int | None, ...] | None = None  # the unlocks already dealt with

    def check(self) -> None:
        why = blocked()
        if why:
            raise Halt(why)

    def start(self) -> None:
        """Before the first call: unlocks up to now are history."""
        if self.seen is None:
            self.seen = lifted()

    def was_lifted(self) -> bool:
        return self.seen is not None and lifted() != self.seen

    def accept(self) -> None:
        self.seen = lifted()

    def age(self) -> float | None:
        """Seconds since the last unlock, None if there was none (or the clock was set back)."""
        ago = time.time() - max((t for t in lifted() if t is not None), default=0) / 1e9
        return ago if ago >= 0 else None


# ---------------- the commands ----------------

def touch(path: str) -> None:
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path, "a"):
        pass
    os.utime(path)


def why(e: OSError) -> str:
    return f"{e.filename or ''}: {e.strerror or e}"


def stop_command() -> int:
    """Safe to repeat, and not a toggle: a second press must not lift the stop."""
    failed = []
    places = folders()
    for d in places:
        try:
            touch(os.path.join(d, FILE))
        except OSError as e:
            failed.append(why(e))
    if len(failed) == len(places):
        print("NOT stopped: " + ("; ".join(failed) or "no home or runtime directory"), file=sys.stderr)
        return 1
    if failed:
        print("note: could not write " + "; ".join(failed), file=sys.stderr)
    print("stopped. To let the agent work again: desktop-control unlock")
    return 0


def unlock_command() -> int:
    was, failed = False, []
    for d in folders():
        path = os.path.join(d, FILE)
        try:
            if not os.path.lexists(path):
                continue
            was = True
            touch(os.path.join(d, LIFTED))  # first: a server must not see the stop gone without a trace
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError as e:
            failed.append(why(e))
    left = blocked()
    if failed or left:
        print("STILL stopped: " + ("; ".join(failed) or left), file=sys.stderr)
        return 1
    print("unlocked" if was else "it was not stopped")
    return 0
