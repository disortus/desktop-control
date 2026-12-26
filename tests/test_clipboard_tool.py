"""The clipboard tool: reading only on permission, never a marked secret; writing confirmed by reading back."""
from __future__ import annotations

import subprocess

import pytest

import desktop_control.server as server
from desktop_control import clipboard as C
from desktop_control.backends import x11
from desktop_control.backends.base import SECRET_HINT, BackendError
from desktop_control.backends.x11 import X11Backend

SECRET = "correct-horse-battery"


@pytest.fixture
def clip(fake, monkeypatch):
    """fake with a clipboard: clip["types"] {type: bytes}; allowed to read."""
    box = {"types": {"UTF8_STRING": b""}, "reads": 0}
    monkeypatch.setenv("DESKTOP_ALLOW_CLIPBOARD_READ", "1")

    def get(t):
        box["reads"] += 1
        return box["types"][t]
    monkeypatch.setattr(fake, "clip_read", lambda: C.read(lambda: list(box["types"]), get), raising=False)
    monkeypatch.setattr(fake, "clip_write", lambda text: box.update(types={"UTF8_STRING": text.encode()}), raising=False)
    return box


def test_reading_is_off_by_default(clip, monkeypatch):
    clip["types"] = {"UTF8_STRING": SECRET.encode()}
    for value in (None, "0", ""):
        monkeypatch.delenv("DESKTOP_ALLOW_CLIPBOARD_READ") if value is None else monkeypatch.setenv("DESKTOP_ALLOW_CLIPBOARD_READ", value)
        with pytest.raises(BackendError, match="DESKTOP_ALLOW_CLIPBOARD_READ=1") as e:
            server.clipboard("read")
        assert SECRET not in str(e.value)
    assert clip["reads"] == 0
    assert "8 characters" in server.clipboard("write", "Привет, ")  # writing needs no permission


def test_read(clip):
    clip["types"] = {"image/png": b"x", "UTF8_STRING": "Привет\n🙂".encode()}
    assert server.clipboard("read") == "clipboard text, 8 characters:\nПривет\n🙂"


def test_a_secret_is_refused_without_reading_it(clip):
    clip["types"] = {"UTF8_STRING": SECRET.encode(), SECRET_HINT: b"secret"}
    with pytest.raises(BackendError, match="marked as a secret") as e:
        server.clipboard("read")
    assert clip["reads"] == 0 and SECRET not in str(e.value)


def test_a_secret_copied_while_reading_is_not_returned():
    types = [["UTF8_STRING"], ["UTF8_STRING", SECRET_HINT]]
    with pytest.raises(BackendError, match="marked as a secret") as e:
        C.read(lambda: types.pop(0), lambda t: SECRET.encode())
    assert SECRET not in str(e.value)


def test_text_only(clip):
    clip["types"] = {"image/png": b"\x89PNG", "TARGETS": b""}
    with pytest.raises(BackendError, match="no text.*image/png"):
        server.clipboard("read")
    clip["types"] = {}
    assert server.clipboard("read") == "the clipboard is empty"


def test_long_text_is_cut_and_says_so(clip):
    clip["types"] = {"UTF8_STRING": ("я" * 20_001).encode()}
    out = server.clipboard("read")
    assert out.startswith("clipboard text, the first 20000 of 20001 characters:\n") and out.count("я") == 20_000


@pytest.mark.parametrize("args", [("paste",), ("write",), ("read", "x"), ("write", "x" * (1024 * 1024 + 1))])
def test_arguments(clip, args):
    before = dict(clip["types"])
    with pytest.raises(BackendError):
        server.clipboard(*args)
    assert clip["types"] == before


def test_an_empty_text_clears(clip):
    clip["types"] = {"UTF8_STRING": b"old"}
    assert "cleared" in server.clipboard("write", "")
    assert clip["types"]["UTF8_STRING"] == b""


def test_the_pause_holds(clip):
    server._state["paused"] = True
    for args in (("read",), ("write", "x")):
        with pytest.raises(BackendError, match="Paused"):
            server.clipboard(*args)


def test_it_acts_and_is_not_a_batch_step(clip):
    t = next(t for t in server.mcp._tool_manager.list_tools() if t.name == "clipboard")
    assert t.annotations.readOnlyHint is False and t.annotations.destructiveHint is True
    with pytest.raises(BackendError, match="not allowed in batch"):
        server.batch([{"tool": "clipboard", "action": "read"}])


def test_backends_without_it(fake, monkeypatch):
    monkeypatch.setenv("DESKTOP_ALLOW_CLIPBOARD_READ", "1")
    for args in (("read",), ("write", "x")):
        with pytest.raises(BackendError, match="not supported"):
            server.clipboard(*args)


# ---------------- X11 and Wayland ----------------

def test_x11_empty_clipboard_and_failures_differ(monkeypatch):
    b = X11Backend.__new__(X11Backend)

    def run(text):
        def f(*a, **k):
            raise BackendError(text)
        return f
    monkeypatch.setattr(x11, "run", run("xclip: Error: target TARGETS not available"))
    assert b.clip_read() is None
    monkeypatch.setattr(x11, "run", run("xclip is not installed, run doctor"))
    with pytest.raises(BackendError, match="not installed"):
        b.clip_read()


@pytest.mark.parametrize("now,ok", [("новое", True), ("чужое", False)])
def test_x11_write_is_read_back(monkeypatch, now, ok):
    b, put = X11Backend.__new__(X11Backend), []

    def run(cmd, input=None, **k):
        assert "новое" not in " ".join(cmd)  # never on the command line: `ps` shows it
        if input is not None:
            put.append(input)
        return subprocess.CompletedProcess(cmd, 0, now.encode(), b"")
    monkeypatch.setattr(x11.subprocess, "run", run)
    if ok:
        b.clip_write("новое")
    else:
        with pytest.raises(BackendError, match="NOT confirmed") as e:
            b.clip_write("новое")
        assert "чужое" not in str(e.value)
    assert put == ["новое".encode()]


def wayland(monkeypatch, replies):
    from test_wayland import make
    b, ran = make(monkeypatch, "sway"), []

    def run(*cmd, stdin=None, **k):
        ran.append(cmd)
        r = replies[cmd[1]] if cmd[1] in replies else b""
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(b, "_run", run)
    monkeypatch.setattr(b, "_clip_set", lambda data, sel: ran.append(("set", data)))
    return b, ran


def test_wayland(monkeypatch):
    b, ran = wayland(monkeypatch, {"--list-types": b"text/plain;charset=utf-8\ntext/html\n", "--no-newline": "да".encode()})
    assert b.clip_read() == "да"
    b.clip_write("да")
    assert ("set", "да".encode()) in ran
    with pytest.raises(BackendError, match="NOT confirmed"):
        b.clip_write("нет")
    b, _ = wayland(monkeypatch, {"--list-types": BackendError("wl-paste: Nothing is copied")})
    assert b.clip_read() is None
