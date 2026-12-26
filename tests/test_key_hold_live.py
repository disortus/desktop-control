"""Live: key(hold_ms=...) into a GTK 3 window that reports every press and release (DESKTOP_LIVE=1), X11 or sway."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

import pytest

import desktop_control.server as server

SWAY = bool(os.environ.get("SWAYSOCK"))
pytestmark = [pytest.mark.live, *([pytest.mark.wayland] if SWAY else []),
              pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")]
WIN = r'''
import time, gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk
w = Gtk.Window(title="dc-hold")
w.set_default_size(400, 200)
def say(what):
    return lambda _, e: print(what, Gdk.keyval_name(e.keyval), int(time.monotonic() * 1000), flush=True)
w.connect("key-press-event", say("down"))
w.connect("key-release-event", say("up"))
w.show_all()
GLib.timeout_add(600, lambda: print("ready", flush=True) and False)
GLib.timeout_add_seconds(40, Gtk.main_quit)
Gtk.main()
'''


@pytest.fixture
def window():
    if subprocess.run(["/usr/bin/python3", "-c", "import gi; gi.require_version('Gtk', '3.0')"], capture_output=True).returncode:
        pytest.skip("no GTK 3")
    p = subprocess.Popen(["/usr/bin/python3", "-c", WIN], stdout=subprocess.PIPE, text=True)
    seen: list[tuple[str, str, int]] = []
    try:
        assert p.stdout.readline().strip() == "ready"
        threading.Thread(target=lambda: seen.extend((a, b, int(c)) for a, b, c in map(str.split, p.stdout)), daemon=True).start()
        server.set_backend(None)
        server.focus_window("dc-hold")
        yield seen
    finally:
        p.kill()
        p.wait()
        server.set_backend(None)


def span(seen, name):
    """ms between the first press of the key and its last release."""
    time.sleep(0.3)
    mine = [e for e in seen if e[1] == name]
    assert mine and mine[-1][0] == "up", seen
    return mine[-1][2] - mine[0][2]


@pytest.mark.parametrize("ms", [300, 1500])
def test_the_key_is_down_that_long(window, ms):
    out = server.key("Right", hold_ms=ms)
    assert out.startswith(f"held Right for {ms} ms")
    assert ms - 50 <= span(window, "Right") <= ms + 250


def test_a_combo(window):
    server.key("ctrl+Right", hold_ms=400)
    assert 350 <= span(window, "Right") <= 650
    if not SWAY:  # wtype sends modifiers as a state, not as keys
        assert span(window, "Control_L") >= 350


def test_cancelled_in_the_middle(window, monkeypatch):
    flag = threading.Event()
    monkeypatch.setattr(server, "_cancel", flag)
    threading.Timer(0.8, flag.set).start()
    with pytest.raises(server.Cancelled):
        server.key("Right", hold_ms=5000)
    assert span(window, "Right") < 1500


def test_the_server_is_told_to_quit_in_the_middle(window):
    code = ("import signal, threading, os\nimport desktop_control.server as s\ns.install_shutdown_handlers()\n"
            "threading.Timer(1.2, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()\n"
            "t = threading.Thread(target=lambda: s.key('Right', hold_ms=5000), daemon=True); t.start()\nt.join(9)\n")
    t0 = time.monotonic()
    subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=20)
    assert time.monotonic() - t0 < 5
    assert span(window, "Right") < 3000
