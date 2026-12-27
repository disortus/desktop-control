"""Direct Linux /dev/uinput pointer and keyboard (pure Python stdlib, no dotool/ydotoold needed).

Creates two lazy virtual input devices only when first needed:
  - absolute pointer (ABS_X/ABS_Y 0..65535, BTN_LEFT/RIGHT/MIDDLE, REL_WHEEL/REL_HWHEEL)
  - keyboard (EV_KEY codes 1..248)
"""
from __future__ import annotations

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
import os
import select
import struct
import threading
import time

# Linux ioctl encoding (asm-generic/ioctl.h)
_IOC_WRITE = 1
_UINPUT_BASE = ord("U")


def _ioc(direction: int, ioc_type: int, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ioc_type << 8) | nr


UI_DEV_CREATE = _ioc(0, _UINPUT_BASE, 1, 0)
UI_DEV_DESTROY = _ioc(0, _UINPUT_BASE, 2, 0)
UI_DEV_SETUP = _ioc(_IOC_WRITE, _UINPUT_BASE, 3, 92)       # struct uinput_setup (8 + 80 + 4)
UI_ABS_SETUP = _ioc(_IOC_WRITE, _UINPUT_BASE, 4, 28)       # struct uinput_abs_setup (2 + 2 + 24)
UI_SET_EVBIT = _ioc(_IOC_WRITE, _UINPUT_BASE, 100, 4)
UI_SET_KEYBIT = _ioc(_IOC_WRITE, _UINPUT_BASE, 101, 4)
UI_SET_RELBIT = _ioc(_IOC_WRITE, _UINPUT_BASE, 102, 4)
UI_SET_ABSBIT = _ioc(_IOC_WRITE, _UINPUT_BASE, 103, 4)

# linux/input-event-codes.h
EV_SYN = 0x00
EV_KEY = 0x01
EV_REL = 0x02
EV_ABS = 0x03
SYN_REPORT = 0x00

ABS_X = 0x00
ABS_Y = 0x01
ABS_MAX = 65535

REL_HWHEEL = 0x06
REL_WHEEL = 0x08

BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}  # BTN_LEFT, BTN_RIGHT, BTN_MIDDLE
BUS_VIRTUAL = 0x06

UINPUT_PATH = "/dev/uinput"
INIT_DELAY = float(os.environ.get("DESKTOP_UINPUT_DELAY", os.environ.get("DESKTOP_DOTOOL_DELAY", "0.5")))


class UInputError(RuntimeError):
    """Could not open, configure, or write to /dev/uinput."""


def abs_coords(x: int, y: int, root: dict) -> tuple[int, int]:
    """Map virtual desktop pixel (x, y) into clamped ABS_X/ABS_Y [0, 65535]."""
    w = max(1, int(root["width"]))
    h = max(1, int(root["height"]))
    fx = min(1.0, max(0.0, (x - int(root["left"])) / max(1, w - 1)))
    fy = min(1.0, max(0.0, (y - int(root["top"])) / max(1, h - 1)))
    return round(fx * ABS_MAX), round(fy * ABS_MAX)


def pack_event(ev_type: int, code: int, value: int) -> bytes:
    """Pack a Linux 64-bit struct input_event (struct timeval = 16 bytes + u16 + u16 + s32 = 24 bytes)."""
    return struct.pack("=qqHHi", 0, 0, ev_type, code, value)


def _setup_packet(name: bytes, product: int) -> bytes:
    return struct.pack("=HHHH80sI", BUS_VIRTUAL, 0x1234, product, 1, name[:79], 0)


def _abs_setup_packet(code: int, maximum: int) -> bytes:
    return struct.pack("=HHiiiiii", code, 0, 0, 0, maximum, 0, 0, 0)


class UInputDevice:
    def __init__(self, path: str = UINPUT_PATH, init_delay: float = INIT_DELAY):
        self._path = path
        self._init_delay = init_delay
        self._ptr_fd: int | None = None
        self._kbd_fd: int | None = None
        self._held_buttons: set[str] = set()
        self._held_keys: set[int] = set()
        self._lock = threading.Lock()

    def _open_fd(self) -> int:
        if fcntl is None or not hasattr(os, "O_NONBLOCK"):
            raise UInputError("/dev/uinput requires Linux")
        try:
            return os.open(self._path, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as e:
            raise UInputError(f"cannot open {self._path}: {e}")

    def _ensure_pointer(self) -> int:
        if self._ptr_fd is not None:
            return self._ptr_fd
        fd = self._open_fd()
        try:
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_SYN)
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
            for code in BUTTONS.values():
                fcntl.ioctl(fd, UI_SET_KEYBIT, code)
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_ABS)
            fcntl.ioctl(fd, UI_SET_ABSBIT, ABS_X)
            fcntl.ioctl(fd, UI_SET_ABSBIT, ABS_Y)
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_REL)
            fcntl.ioctl(fd, UI_SET_RELBIT, REL_WHEEL)
            fcntl.ioctl(fd, UI_SET_RELBIT, REL_HWHEEL)
            fcntl.ioctl(fd, UI_ABS_SETUP, _abs_setup_packet(ABS_X, ABS_MAX))
            fcntl.ioctl(fd, UI_ABS_SETUP, _abs_setup_packet(ABS_Y, ABS_MAX))
            fcntl.ioctl(fd, UI_DEV_SETUP, _setup_packet(b"desktop-control pointer", 0x5678))
            fcntl.ioctl(fd, UI_DEV_CREATE)
        except OSError as e:
            os.close(fd)
            raise UInputError(f"failed to create virtual pointer: {e}")
        self._ptr_fd = fd
        if self._init_delay > 0:
            time.sleep(self._init_delay)
        return fd

    def _ensure_keyboard(self) -> int:
        if self._kbd_fd is not None:
            return self._kbd_fd
        fd = self._open_fd()
        try:
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_SYN)
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
            for code in range(1, 249):
                fcntl.ioctl(fd, UI_SET_KEYBIT, code)
            fcntl.ioctl(fd, UI_DEV_SETUP, _setup_packet(b"desktop-control keyboard", 0x5679))
            fcntl.ioctl(fd, UI_DEV_CREATE)
        except OSError as e:
            os.close(fd)
            raise UInputError(f"failed to create virtual keyboard: {e}")
        self._kbd_fd = fd
        if self._init_delay > 0:
            time.sleep(self._init_delay)
        return fd

    @staticmethod
    def _emit(fd: int, *events: tuple[int, int, int]) -> None:
        buf = b"".join(pack_event(t, c, v) for t, c, v in events) + pack_event(EV_SYN, SYN_REPORT, 0)
        view = memoryview(buf)
        deadline = time.monotonic() + 1.0
        while view:
            try:
                wrote = os.write(fd, view)
            except BlockingIOError:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise UInputError("uinput write timed out (EAGAIN)")
                select.select([], [fd], [], rem)
                continue
            except OSError as e:
                raise UInputError(f"uinput write failed: {e}")
            if wrote <= 0:
                raise UInputError("uinput write returned 0 bytes")
            view = view[wrote:]

    def move(self, x: int, y: int, root: dict) -> None:
        ax, ay = abs_coords(x, y, root)
        with self._lock:
            fd = self._ensure_pointer()
            self._emit(fd, (EV_ABS, ABS_X, ax), (EV_ABS, ABS_Y, ay))

    def button(self, name: str, down: bool) -> None:
        code = BUTTONS.get(name)
        if code is None:
            raise UInputError(f"unknown button {name!r}")
        with self._lock:
            fd = self._ensure_pointer()
            if down:
                self._held_buttons.add(name)
            self._emit(fd, (EV_KEY, code, 1 if down else 0))
            if not down:
                self._held_buttons.discard(name)

    def click(self, name: str, count: int = 1, check_stop=None) -> None:
        code = BUTTONS.get(name)
        if code is None:
            raise UInputError(f"unknown button {name!r}")
        with self._lock:
            fd = self._ensure_pointer()
            for i in range(max(1, min(count, 3))):
                if i:
                    time.sleep(0.05)
                if check_stop is not None:
                    check_stop()
                self._emit(fd, (EV_KEY, code, 1))
                time.sleep(0.02)
                self._emit(fd, (EV_KEY, code, 0))

    def scroll(self, direction: str, notches: int, check_stop=None) -> None:
        spec = {"up": (REL_WHEEL, 1), "down": (REL_WHEEL, -1),
                "left": (REL_HWHEEL, -1), "right": (REL_HWHEEL, 1)}.get(direction)
        if spec is None:
            raise UInputError(f"unknown scroll direction {direction!r}")
        code, value = spec
        with self._lock:
            fd = self._ensure_pointer()
            for _ in range(max(1, min(notches, 30))):
                if check_stop is not None:
                    check_stop()
                self._emit(fd, (EV_REL, code, value))
                time.sleep(0.02)

    def key_combo(self, codes: list[int]) -> None:
        with self._lock:
            fd = self._ensure_keyboard()
            for c in codes:
                self._held_keys.add(c)
                self._emit(fd, (EV_KEY, c, 1))
            time.sleep(0.01)
            for c in reversed(codes):
                self._emit(fd, (EV_KEY, c, 0))
                self._held_keys.discard(c)

    def keys_down(self, codes: list[int]) -> None:
        with self._lock:
            fd = self._ensure_keyboard()
            for c in codes:
                self._held_keys.add(c)
                self._emit(fd, (EV_KEY, c, 1))

    def keys_up(self, codes: list[int]) -> None:
        with self._lock:
            fd = self._ensure_keyboard()
            for c in reversed(codes):
                self._emit(fd, (EV_KEY, c, 0))
                self._held_keys.discard(c)

    def release_all(self) -> None:
        got = self._lock.acquire(timeout=0.3)
        try:
            if self._ptr_fd is not None and self._held_buttons:
                for name in sorted(self._held_buttons):
                    try:
                        self._emit(self._ptr_fd, (EV_KEY, BUTTONS[name], 0))
                    except UInputError:
                        pass
                self._held_buttons.clear()
            if self._kbd_fd is not None and self._held_keys:
                for c in sorted(self._held_keys):
                    try:
                        self._emit(self._kbd_fd, (EV_KEY, c, 0))
                    except UInputError:
                        pass
                self._held_keys.clear()
        finally:
            if got:
                self._lock.release()

    def close(self) -> None:
        self.release_all()
        with self._lock:
            for attr in ("_ptr_fd", "_kbd_fd"):
                fd = getattr(self, attr)
                if fd is not None:
                    try:
                        fcntl.ioctl(fd, UI_DEV_DESTROY)
                    except OSError:
                        pass
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    setattr(self, attr, None)
