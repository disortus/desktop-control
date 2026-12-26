"""window_action: the result is looked at, never taken from an exit code. Fake windows and mocked tools."""
from __future__ import annotations

import json

import pytest
from conftest import FakeBackend

import desktop_control.server as server
from desktop_control import window_actions as W
from desktop_control.backends import x11
from desktop_control.backends.base import BackendError
from desktop_control.backends.x11 import X11Backend


class Windows(FakeBackend):
    """A backend with a small window manager. deaf: requests are accepted and nothing happens."""
    deaf = False
    knows_max = True

    def __init__(self):
        super().__init__()
        self.maxi: set[str] = set()
        self.asks = None  # a dialog that comes up instead of closing
        self.limit = None  # the window manager keeps y at least here

    def window_maximized(self, window):
        return window["id"] in self.maxi if self.knows_max else None

    def window_do(self, window, action, box=None):
        self.calls.append(("window_do", window["id"], action, box))
        if self.deaf:
            return
        w = next(w for w in self.wins if w["id"] == window["id"])
        if action == "close":
            if self.asks:
                for v in self.wins:
                    v["active"] = False
                self.wins.append({**w, "id": "0x9", "title": self.asks, "active": True})
            else:
                self.wins.remove(w)
        elif action == "minimize":
            w["hidden"] = True
        elif action == "maximize":
            self.maxi.add(w["id"])
        elif action == "restore":
            self.maxi.discard(w["id"])
            w["hidden"] = False
        elif action == "move":
            w["x"], w["y"] = box[0], max(box[1], self.limit or 0)
        elif action == "resize":
            w["w"], w["h"] = box


@pytest.fixture
def be(fake, monkeypatch):
    b = Windows()
    clock = [0.0]
    monkeypatch.setattr(W, "_clock", lambda: clock[0])
    monkeypatch.setattr(W, "_sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    server.set_backend(b)
    return b


def done(b):
    return [c[1:] for c in b.calls if c[0] == "window_do"]


def test_close(be):
    out = server.window_action("Терминал", "close")
    assert out.startswith('closed "Терминал"') and done(be) == [("0x2", "close", None)]


def test_a_window_that_asks_about_saving_is_still_open(be):
    be.asks = "Сохранить изменения?"
    server.click(1, 1)
    out = server.window_action("Терминал", "close")
    assert out.startswith('still open: "Терминал"') and 'new window: "Сохранить изменения?" (active)' in out
    assert "closed \"" not in out


def test_still_open_stops_a_batch_and_names_the_dialog(be):
    be.asks = "Save?"
    out = server.batch([{"tool": "window_action", "window": "Терминал", "action": "close"},
                        {"tool": "key", "combo": "Return"}], look=False)
    assert "ERROR in window_action: still open" in out and 'new window: "Save?"' in out
    assert not [c for c in be.calls if c[0] == "keys"]


@pytest.mark.parametrize("action,word", [("minimize", "minimized"), ("maximize", "maximized")])
def test_minimize_and_maximize(be, action, word):
    assert server.window_action("firefox", action).startswith(f'{word} "Mozilla Firefox"')
    assert server.window_action("0x1", action).startswith(f'"Mozilla Firefox" is already {word}')
    assert len(done(be)) == 1


def test_restore_takes_one_step(be):
    server.window_action("0x1", "maximize")
    server.window_action("0x1", "minimize")
    assert "no longer minimized" in server.window_action("0x1", "restore")


def test_restore_of_maximized_and_of_normal(be):
    be.maxi.add("0x1")
    assert "no longer maximized" in server.window_action("0x1", "restore")
    n = len(done(be))
    assert "neither minimized nor maximized" in server.window_action("0x1", "restore") and len(done(be)) == n


def test_move_and_resize_take_screenshot_pixels(be):
    out = server.window_action("0x1", "move", x=100, y=50)  # the scale is 0.5
    assert done(be)[-1] == ("0x1", "move", (200, 100)) and out.startswith('moved "Mozilla Firefox" to 100,50')
    out = server.window_action("0x1", "resize", width=300, height=200)
    assert done(be)[-1] == ("0x1", "resize", (600, 400)) and "300x200" in out


def test_another_place_than_asked_is_said(be):
    be.limit = 60
    out = server.window_action("0x1", "move", x=100, y=0)
    assert "WARNING" in out and "100,30" in out and "100,0" in out


@pytest.mark.parametrize("args", [{"action": "minimize"}, {"action": "maximize"}, {"action": "move", "x": 9, "y": 9},
                                  {"action": "resize", "width": 90, "height": 90}])
def test_no_effect_is_an_error(be, args):
    be.deaf = True
    with pytest.raises(BackendError, match="did not"):
        server.window_action("0x1", **args)


def test_unknown_state_is_not_success(be):
    be.knows_max = False
    with pytest.raises(BackendError, match="NOT confirmed"):
        server.window_action("0x1", "maximize")
    be.wins[0]["hidden"] = None
    be.deaf = True
    with pytest.raises(BackendError, match="NOT confirmed"):
        server.window_action("0x1", "minimize")


def test_a_maximized_or_minimized_window_is_not_moved(be):
    be.maxi.add("0x1")
    with pytest.raises(BackendError, match="maximized.*restore"):
        server.window_action("0x1", "move", x=1, y=1)
    be.maxi.clear()
    be.wins[0]["hidden"] = True
    with pytest.raises(BackendError, match="minimized.*restore"):
        server.window_action("0x1", "resize", width=100, height=100)
    assert not done(be)


@pytest.mark.parametrize("args", [
    {"action": "kill"}, {"action": "move"}, {"action": "move", "x": 1}, {"action": "move", "x": 1, "y": 1, "width": 5},
    {"action": "resize", "width": 5}, {"action": "resize", "width": 0, "height": 5}, {"action": "close", "x": 1},
    {"action": "move", "x": 5000, "y": 1}])
def test_arguments_are_checked_first(be, args):
    with pytest.raises(BackendError):
        server.window_action("0x1", **args)
    assert not done(be)


def test_batch_checks_the_arguments_before_the_first_step(be):
    with pytest.raises(BackendError, match="step 2.*nothing was done"):
        server.batch([{"tool": "click", "x": 1, "y": 1}, {"tool": "window_action", "window": "0x1", "action": "move"}])
    assert not [c for c in be.calls if c[0] == "click"]


def test_which_window_must_be_clear(be):
    be.wins.append({**be.wins[1], "id": "0x3", "title": "Терминал 2"})
    be.wins.append({**be.wins[1], "id": "0x4", "title": "Терминал 3"})
    with pytest.raises(BackendError, match="several windows match.*0x3.*0x4"):
        server.window_action("gnome-terminal", "close")
    with pytest.raises(BackendError, match="give window"):
        server.window_action("", "close")
    server.window_action("Терминал", "close")  # an exact title
    server.window_action("active", "minimize")
    assert done(be) == [("0x2", "close", None), ("0x1", "minimize", None)]


def test_the_human_pauses_it(be):
    server._state["paused"] = True
    with pytest.raises(BackendError, match="Paused"):
        server.window_action("0x1", "close")
    assert not done(be)


def test_backends_without_it_say_so(fake):
    with pytest.raises(BackendError, match="fake: window actions are not supported"):
        server.window_action("0x1", "close")


# ---------------- X11 ----------------

class Props:
    alive, root = True, 1

    def __init__(self, protocols=("WM_DELETE_WINDOW",), state=()):
        self.p = {"WM_PROTOCOLS": list(protocols), "_NET_WM_STATE": list(state)}

    def prop_atoms(self, w, name):
        return self.p[name]


def x11_be(monkeypatch, props):
    b = X11Backend.__new__(X11Backend)
    b._xl, ran = props, []
    monkeypatch.setattr(x11, "run", lambda *a, **k: ran.append(a) or "")
    monkeypatch.setattr(x11, "xdo", lambda *a: ran.append(("xdotool", *a)))
    return b, ran


W1 = {"id": "0x0000002a", "title": "T", "x": 0, "y": 0, "w": 5, "h": 5, "hidden": False}


def test_x11_commands(monkeypatch):
    b, ran = x11_be(monkeypatch, Props())
    for action, box in (("close", None), ("minimize", None), ("maximize", None), ("restore", None), ("move", (3, 4)), ("resize", (30, 40))):
        b.window_do(W1, action, box)
    assert ran == [("wmctrl", "-ic", "0x0000002a"), ("xdotool", "windowminimize", "42"),
                   ("wmctrl", "-ir", "0x0000002a", "-b", "add,maximized_vert,maximized_horz"),
                   ("wmctrl", "-ir", "0x0000002a", "-b", "remove,maximized_vert,maximized_horz"),
                   ("wmctrl", "-ir", "0x0000002a", "-e", "10,3,4,-1,-1"), ("wmctrl", "-ir", "0x0000002a", "-e", "0,-1,-1,30,40")]


def test_x11_never_kills_a_window_that_cannot_be_asked(monkeypatch):
    b, ran = x11_be(monkeypatch, Props(protocols=()))
    with pytest.raises(BackendError, match="cannot be asked to close"):
        b.window_do(W1, "close")
    assert not ran


def test_x11_maximized_needs_both_directions(monkeypatch):
    full = ("_NET_WM_STATE_MAXIMIZED_VERT", "_NET_WM_STATE_MAXIMIZED_HORZ")
    assert x11_be(monkeypatch, Props(state=full))[0].window_maximized(W1) is True
    assert x11_be(monkeypatch, Props(state=full[:1]))[0].window_maximized(W1) is False


# ---------------- Wayland ----------------

def test_kde_commands(monkeypatch):
    from test_wayland import make
    b, ran = make(monkeypatch, "kde"), []
    monkeypatch.setattr(b, "_has", lambda t: t == "kdotool")
    monkeypatch.setattr(b, "_run", lambda *a, **k: ran.append(a[1:]) or b"")
    w = {"id": "{aaa}", "title": "T", "hidden": False}
    for action, box in (("close", None), ("minimize", None), ("maximize", None), ("restore", None), ("move", (3, 4)), ("resize", (30, 40))):
        b.window_do(w, action, box)
    b.window_do({**w, "hidden": True}, "restore")
    assert ran == [("windowclose", "{aaa}"), ("windowminimize", "{aaa}"), ("windowstate", "--add", "maximized", "{aaa}"),
                   ("windowstate", "--remove", "maximized", "{aaa}"), ("windowmove", "{aaa}", "3", "4"),
                   ("windowsize", "{aaa}", "30", "40"), ("windowstate", "--remove", "minimized", "{aaa}")]


@pytest.mark.parametrize("info,want", [(None, None), ({"minimized": False}, None),
                                       ({"maximizeHorizontal": "2", "maximizeVertical": "1"}, True),
                                       ({"maximizeHorizontal": "0", "maximizeVertical": "1"}, False),
                                       ({"maximizeHorizontal": True, "maximizeVertical": True}, True)])
def test_kde_maximized_comes_from_kwin(monkeypatch, info, want):
    from test_wayland import make
    b = make(monkeypatch, "kde")
    monkeypatch.setattr(b, "_kwin_info", lambda wid: info)
    assert b.window_maximized({"id": "{aaa}"}) is want


def sway(monkeypatch, **node):
    from test_wayland import make
    b, ran = make(monkeypatch, "sway"), []
    tree = {"type": "root", "nodes": [], "floating_nodes": [{"id": 7, "pid": 5, "name": "T", "rect": {"x": 10, "y": 30, "width": 90, "height": 80},
                                                            "type": "floating_con", "deco_rect": {"height": 0}, **node}]}

    def run(*a, **k):
        if "get_tree" in a:
            return json.dumps(tree).encode()
        ran.append(a)
        return b""
    monkeypatch.setattr(b, "_run", run)
    return b, ran


def test_sway(monkeypatch):
    b, ran = sway(monkeypatch)
    w, = b.windows()
    b.window_do(w, "close")
    b.window_do(w, "move", (50, 60))
    b.window_do(w, "resize", (100, 200))
    assert ran == [("swaymsg", "[con_id=7] kill"), ("swaymsg", "[con_id=7] move absolute position 50 60"),
                   ("swaymsg", "[con_id=7] resize set 100 px 200 px, move absolute position 10 30")]


def test_sway_counts_the_title_bar(monkeypatch):
    b, ran = sway(monkeypatch, deco_rect={"height": 25})
    w, = b.windows()
    b.window_do(w, "move", (50, 60))
    b.window_do(w, "resize", (100, 200))
    assert ran == [("swaymsg", "[con_id=7] move absolute position 50 35"), ("swaymsg", "[con_id=7] resize set 100 px 225 px, move absolute position 10 5")]


@pytest.mark.parametrize("action", ["minimize", "maximize", "restore"])
def test_sway_has_no_such_thing(monkeypatch, action):
    b, ran = sway(monkeypatch)
    with pytest.raises(BackendError, match="sway"):
        b.window_do(b.windows()[0], action)
    assert not ran


def test_sway_moves_floating_windows_only(monkeypatch):
    b, ran = sway(monkeypatch, type="con")
    for action in ("move", "resize"):
        with pytest.raises(BackendError, match="tiled"):
            b.window_do(b.windows()[0], action, (5, 5))
    assert not ran


@pytest.mark.parametrize("compositor", ["hyprland", "gnome", "river"])
def test_other_compositors_refuse(monkeypatch, compositor):
    from test_wayland import make
    b = make(monkeypatch, compositor)
    monkeypatch.setattr(b, "_run", lambda *a, **k: pytest.fail("ran"))
    with pytest.raises(BackendError, match="not supported"):
        b.window_do({"id": "1", "title": "T", "hidden": False}, "close")
