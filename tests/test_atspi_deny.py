"""atspi.py "deny" mode with a fake pyatspi, and the backends' side of it (DESKTOP_DENY_BUTTONS)."""
from __future__ import annotations

import sys

from test_atspi_helper import App, Node, atspi  # noqa: F401  (fixture)

import desktop_control.backends.wayland as wl
from desktop_control.backends.x11 import X11Backend

SHOW = ("STATE_SHOWING", "STATE_SENSITIVE")


def ask(mod, *wins, **req):
    sys.modules["pyatspi"].apps = [App(10, list(wins))]
    return mod.handle(["deny", "10", wins[0].name], {"names": ["Применить"], **req}, {})


def test_names_focus_and_what_is_out_of_view(atspi):  # noqa: F811
    field = Node("Тема", "entry", states=(*SHOW, "STATE_FOCUSED"))
    w = Node("Применить", children=[Node("Применить…", "button"), Node("Применить фильтр", "push button"), field,
                                    Node("Применить", "push button", states=())])
    r = ask(atspi, w)
    assert [(i["path"], i["role"]) for i in r["items"]] == [("0", "push button")]
    assert r["focus"] == [{"path": "2", "role": "entry", "name": "Тема", "multiline": False}] and not r["truncated"]
    assert [i["path"] for i in ask(atspi, w, hidden=True)["items"]] == ["0", "3"]


def test_too_big_a_window_is_reported(atspi, monkeypatch):  # noqa: F811
    monkeypatch.setattr(atspi, "SEARCH_BUDGET", 2)
    assert ask(atspi, Node("W", children=[Node("a"), Node("Применить")]))["truncated"]


def test_where_the_tree_is_silent(atspi, monkeypatch):  # noqa: F811
    boxes = {"W": (0, 0, 500, 500), "b": (0, 0, 50, 50), "cv": (100, 0, 50, 50), "p": (200, 0, 50, 50)}
    monkeypatch.setattr(atspi, "extents", lambda n: boxes[n.name])
    w = Node("W", children=[Node("b", "push button"), Node("cv", "canvas"), Node("p", "panel")])
    silent = [ask(atspi, w, points=[[x, 10]])["silent"] for x in (10, 110, 210, 400)]
    assert silent == [False, True, True, True]


def test_wayland_boxes_from_the_window_or_from_the_screen():
    b = wl.WaylandBackend.__new__(wl.WaylandBackend)
    asked = []

    def helper(w, mode, stdin):
        asked.append(stdin["points"])
        return {"items": [{"name": "Применить", "x": 5, "y": 6, "w": 9, "h": 9}, {"name": "Применить"}], "focus": [], "silent": False,
                "truncated": False, **({"coords": "window"} if b.compositor == "sway" else {})}
    b._atspi, b.compositor = helper, "kde"
    win = {"x": 100, "y": 200, "w": 500, "h": 500, "cx": 102, "cy": 220}
    r = b.deny_scan(win, ["Применить"], (110, 230))
    assert {(i["x"], i["y"]) for i in r["items"] if "x" in i} == {(5, 6), (107, 226)} and asked[-1] == [[8, 10], [110, 230]]
    b.compositor = "sway"
    r = b.deny_scan(win, ["Применить"], (110, 230))
    assert [(i["x"], i["y"]) for i in r["items"]] == [(107, 226)] and asked[-1] == [[8, 10]]


class XL:
    root = 1

    def __init__(self, chain):
        self.chain = chain

    def client_list(self):
        return [0x10, 0x20]

    def windows_at(self, x, y):
        return self.chain

    def prop_ints(self, w, name):
        return [7] if name == "_NET_WM_PID" and w != 0x99 else None

    def prop_text(self, w, name):
        return ""

    def geometry(self, w):
        return 1, 2, 3, 4


def test_x11_the_server_says_who_gets_the_click(monkeypatch):
    b = X11Backend.__new__(X11Backend)
    rows = [{"id": "0x00000010", "pid": 7, "hidden": False}, {"id": "0x00000020", "pid": 8, "hidden": False}]
    monkeypatch.setattr(b, "windows", lambda: rows, raising=False)
    for chain, ids in (([0x99, 0x20, 0x21], ["0x00000020"]), ([], []), ([0x30], ["0x00000030", "0x00000010"])):
        monkeypatch.setattr(b, "_x", lambda c=chain: XL(c), raising=False)
        assert [w["id"] for w in b.windows_at(5, 5)] == ids
