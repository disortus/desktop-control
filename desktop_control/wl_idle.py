"""Wayland user idle tracking via ext-idle-notify-v1 (v2 preferred, ignores idle inhibitors).

Runs a tiny daemon thread listening on a dedicated Wayland socket for `idled` / `resumed` events
from ext_idle_notifier_v1 so WaylandBackend.idle_ms() can detect human keyboard AND mouse activity."""
from __future__ import annotations

import os
import select
import struct
import threading
import time

from .wl_wire import Connection, Refused

IDLE_NOTIFIER = "ext_idle_notifier_v1"


class IdleUnsupported(Exception):
    """The compositor does not advertise ext_idle_notifier_v1."""


class IdleTrackerState:
    """Pure state machine for ext_idle_notification_v1 events (unit-testable with a fake clock)."""

    def __init__(self, timeout_ms: int, clock=time.monotonic):
        self.timeout_ms = timeout_ms
        self._clock = clock
        now = clock()
        self.started = now
        self.seen_event = False
        self.is_idle = False
        self.idle_since = now

    def on_idled(self) -> None:
        now = self._clock()
        self.seen_event = True
        self.is_idle = True
        self.idle_since = now - self.timeout_ms / 1000.0

    def on_resumed(self) -> None:
        self.seen_event = True
        self.is_idle = False

    def idle_ms(self) -> int | None:
        now = self._clock()
        if not self.seen_event:
            return None  # unknown before the first idled/resumed event (avoids false "human active" on startup)
        if self.is_idle:
            return max(self.timeout_ms, round((now - self.idle_since) * 1000))
        return 0


class WaylandIdle(Connection):
    def __init__(self, timeout_ms: int = 200, conn_timeout: float = 2.0):
        self.state = IdleTrackerState(timeout_ms)
        self.notif_id = 0
        self.closed = False
        self.version = 0
        self._lock = threading.Lock()
        self._wake_r, self._wake_w = os.pipe()
        try:
            super().__init__(conn_timeout)
            if IDLE_NOTIFIER not in self.globals or "wl_seat" not in self.globals:
                raise IdleUnsupported(f"missing {IDLE_NOTIFIER} or wl_seat")
            self.sock.settimeout(None)
            mgr, self.version = self.bind_version(IDLE_NOTIFIER, 2)
            seat, _ = self.bind_version("wl_seat", 5)
            self.notif_id = self.new_id()
            # op 2 = get_input_idle_notification (v2, ignores idle inhibitors); op 1 = get_idle_notification (v1)
            op = 2 if self.version >= 2 else 1
            self.send(mgr, op, struct.pack("=III", self.notif_id, timeout_ms, seat))
            self.roundtrip()
        except BaseException:
            self._close_fds()
            raise
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def event(self, obj: int, opcode: int, args: bytes) -> None:
        if obj != self.notif_id:
            return
        with self._lock:
            if opcode == 0:
                self.state.on_idled()
            elif opcode == 1:
                self.state.on_resumed()

    def _loop(self) -> None:
        try:
            while not self.closed:
                r, _, _ = select.select([self.sock, self._wake_r], [], [])
                if self._wake_r in r:
                    break
                if self.sock in r:
                    self.pump()
        except (Refused, OSError, ValueError):
            pass
        finally:
            self.closed = True

    def idle_ms(self) -> int | None:
        if self.closed:
            return None
        with self._lock:
            return self.state.idle_ms()

    def _close_fds(self) -> None:
        self.closed = True
        for fd in (self._wake_w, self._wake_r):
            try:
                os.close(fd)
            except OSError:
                pass
        self.close()

    def stop(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            os.write(self._wake_w, b"x")
        except OSError:
            pass
        self._thread.join(timeout=0.5)
        if not self._thread.is_alive():
            self._close_fds()
