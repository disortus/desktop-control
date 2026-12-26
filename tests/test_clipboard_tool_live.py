"""Live: the clipboard tool against the real clipboard of a hidden display, X11 or sway (DESKTOP_LIVE=1)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest

import desktop_control.server as server
from desktop_control.backends.base import SECRET_HINT, BackendError

SWAY = bool(os.environ.get("SWAYSOCK"))
NEED = ("wl-copy", "wl-paste") if SWAY else ("xclip",)
pytestmark = [pytest.mark.live, *([pytest.mark.wayland] if SWAY else []),
              pytest.mark.skipif(not sys.platform.startswith("linux") or not all(map(shutil.which, NEED)), reason="Linux only")]
TEXT = "Привет, мир 🙂\n\tвторая строка"
PASSWORD = "correct-horse-battery"


@pytest.fixture(autouse=True)
def ready(monkeypatch):
    monkeypatch.setenv("DESKTOP_ALLOW_CLIPBOARD_READ", "1")
    server.set_backend(None)
    yield
    server.clipboard("write", "")
    server.set_backend(None)


def outside() -> str:
    """The clipboard as another program sees it."""
    cmd = ["wl-paste", "--no-newline"] if SWAY else ["xclip", "-selection", "clipboard", "-o", "-t", "UTF8_STRING"]
    return subprocess.run(cmd, capture_output=True, timeout=5).stdout.decode()


def offer(offers: dict[str, str]):
    if SWAY:
        from desktop_control.wl_clip_owner import WlClipOwner
        return WlClipOwner(offers)
    from desktop_control.clip_owner import ClipOwner
    return ClipOwner(offers, "/usr/bin/python3")


def test_write_then_read():
    assert server.clipboard("write", TEXT) == f"copied {len(TEXT)} characters to the clipboard"
    assert outside() == TEXT
    assert server.clipboard("read").endswith(":\n" + TEXT)


def test_cleared_is_empty():
    server.clipboard("write", "x")
    assert server.clipboard("write", "") == "the clipboard was cleared"
    assert outside() == "" and server.clipboard("read") == "the clipboard is empty"


def test_a_password_managers_secret_is_not_read():
    kind = "text/plain;charset=utf-8" if SWAY else "UTF8_STRING"
    owner = offer({kind: PASSWORD, SECRET_HINT: "secret"})
    try:
        with pytest.raises(BackendError, match="marked as a secret") as e:
            server.clipboard("read")
        assert PASSWORD not in str(e.value)
    finally:
        owner.release()


def test_a_picture_is_not_text():
    owner = offer({"image/png": "not really"})
    try:
        with pytest.raises(BackendError, match="no text.*image/png"):
            server.clipboard("read")
    finally:
        owner.release()


def test_long_text():
    server.clipboard("write", "я" * 50_000)
    out = server.clipboard("read")
    assert "the first 20000 of 50000" in out and out.count("я") == 20_000
