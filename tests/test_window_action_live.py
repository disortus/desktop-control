"""Live: window_action on a GTK 3 window, X11 with a window manager or sway (DESKTOP_LIVE=1)."""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

import desktop_control.server as server
from desktop_control.backends.base import BackendError

SWAY = bool(os.environ.get("SWAYSOCK"))
pytestmark = [pytest.mark.live, *([pytest.mark.wayland] if SWAY else []),
              pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux only")]
SYS_PY = os.environ.get("DESKTOP_SYSTEM_PYTHON", "/usr/bin/python3")
WIN = r'''
import sys, gi
gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk
mode = sys.argv[1]
w = Gtk.Window(title="dc-actions")
w.set_default_size(420, 300)
if mode == "headerbar":
    w.set_titlebar(Gtk.HeaderBar(title="dc-actions", show_close_button=True))
def close(*_):
    if mode != "asks":
        print("closed", flush=True)
        GLib.idle_add(Gtk.main_quit)
        return False
    d = Gtk.Dialog(title="Сохранить изменения?", transient_for=w)
    d.set_default_size(200, 100)
    d.show_all()
    return True
box = Gtk.Box()
box.set_size_request(200, 120)
w.add(box)
w.connect("delete-event", close)
w.show_all()
GLib.timeout_add(500, lambda: print("ready", flush=True) and False)
GLib.timeout_add_seconds(50, Gtk.main_quit)
Gtk.main()
print("bye", flush=True)
'''


@pytest.fixture
def window(request):
    if subprocess.run([SYS_PY, "-c", "import gi; gi.require_version('Gtk', '3.0')"], capture_output=True).returncode:
        pytest.skip("no GTK 3")
    p = subprocess.Popen([SYS_PY, "-c", WIN, getattr(request, "param", "plain")], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "ready"
        server.set_backend(None)
        yield p
    finally:
        p.kill()
        p.wait()
        server.set_backend(None)


def act(action, **kw):
    out = server.window_action("dc-actions", action, **kw)
    print(out)
    return out


def test_close_ends_the_program_by_itself(window):
    assert act("close").startswith('closed "dc-actions"')
    assert window.stdout.read().split() == ["closed", "bye"] and window.wait(5) == 0


@pytest.mark.parametrize("window", ["asks"], indirect=True)
def test_unsaved_changes_leave_it_open(window):
    server.screenshot()
    out = act("close")
    assert out.startswith("still open") and 'new window: "Сохранить изменения?"' in out
    assert window.poll() is None


@pytest.mark.skipif(SWAY, reason="sway has neither")
def test_minimize_maximize_restore(window):
    be = server.backend()
    assert act("minimize").startswith("minimized") and server.find_window("dc-actions")["hidden"]
    assert "no longer minimized" in act("restore")
    small = server.find_window("dc-actions")
    assert act("maximize").startswith("maximized")
    big = server.find_window("dc-actions")
    assert be.window_maximized(big) and big["w"] > 1.5 * small["w"]
    with pytest.raises(BackendError, match="restore it first"):
        act("move", x=100, y=100)
    assert "no longer maximized" in act("restore")
    now = server.find_window("dc-actions")
    assert abs(now["w"] - small["w"]) <= 2 and abs(now["h"] - small["h"]) <= 2
    assert "nothing to restore" in act("restore")


@pytest.mark.parametrize("window", ["plain", "headerbar"], indirect=True)
def test_move_and_resize(window):
    if SWAY:
        with pytest.raises(BackendError, match="tiled"):
            act("move", x=200, y=150)
        subprocess.run(["swaymsg", '[title="dc-actions"] floating enable'], check=True, capture_output=True)
    for x, y in ((200, 150), (333, 217)):
        out = act("move", x=x, y=y)
        w = server.find_window("dc-actions")
        assert "WARNING" not in out and max(abs(a - b) for a, b in zip(server.shot(w["x"], w["y"]), (x, y))) <= 2
    out = act("resize", width=500, height=360)
    w = server.find_window("dc-actions")
    k = server.view()["k"]
    assert "WARNING" not in out and abs(w["w"] * k - 500) <= 2 and abs(w["h"] * k - 360) <= 2
    assert "WARNING" in act("resize", width=5, height=5)  # smaller than GTK allows


@pytest.mark.skipif(not SWAY, reason="sway only")
def test_sway_refuses_what_it_does_not_have(window):
    for action in ("minimize", "maximize", "restore"):
        with pytest.raises(BackendError):
            act(action)
    subprocess.run(["swaymsg", '[title="dc-actions"] floating enable, border normal'], check=True, capture_output=True)
    assert "WARNING" not in act("move", x=200, y=150) and "WARNING" not in act("resize", width=500, height=360)
    w = server.find_window("dc-actions")
    assert max(abs(a - b) for a, b in zip(server.shot(w["x"], w["y"]), (200, 150))) <= 2
