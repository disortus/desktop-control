"""Drag along a way of several points, and the agent's cursor that is held to the pointer meanwhile."""
from __future__ import annotations

import math

import pytest

import desktop_control.server as server
from desktop_control import app_rules
from desktop_control import cursor_overlay as ov
from desktop_control.backends.base import BackendError

R = 2  # real pixels per screenshot pixel of the fake screen


def real(x, y):
    return R * x, R * y


class Cursor:
    """The agent's cursor as the server sees it, switched on."""
    usable = True

    def __init__(self):
        self.carried = []

    def fly(self, x, y):
        pass

    def carry(self, on):
        self.carried.append(on)

    held = server.CURSOR.__class__.held

    def __getattr__(self, name):
        return getattr(self.real, name)


@pytest.fixture
def cursor(fake, monkeypatch):
    c = Cursor()
    c.real = server.CURSOR
    monkeypatch.setattr(server, "CURSOR", c)
    now = [0.0]
    monkeypatch.setattr(server, "_drag_clock", lambda: now[0])
    monkeypatch.setattr(server, "rest", lambda s: now.__setitem__(0, now[0] + s))
    return c


def way(fake):
    """The pointer's points between press and release."""
    names = [c[0] for c in fake.calls]
    a, b = names.index("button"), len(names) - 1 - names[::-1].index("button")
    return [tuple(c[1:3]) for c in fake.calls[a:b] if c[0] == "move"]


def test_without_the_cursor_a_plain_drag_is_as_before(fake):
    server.drag(0, 0, 120, 240)
    assert way(fake) == [(R * 10 * i, R * 20 * i) for i in range(1, 13)]


def test_a_path_is_followed_through_every_point(fake):
    server.drag(10, 10, 300, 10, path=[[100, 200], [200, 200]])
    w = way(fake)
    assert w[-1] == (R * 300, R * 10)
    for p in ((R * 100, R * 200), (R * 200, R * 200)):
        assert p in w
    assert max(math.dist(a, b) for a, b in zip(w, w[1:])) <= 60


def test_no_corner_is_cut_where_the_clock_is_coarse(fake, cursor, monkeypatch):
    """time.monotonic() on Windows may stand still for 15 ms."""
    clock = server._drag_clock
    monkeypatch.setattr(server, "_drag_clock", lambda: clock() // 0.0156 * 0.0156)
    points = [[100, 200], [110, 200], [110, 190], [200, 200]]
    server.drag(10, 10, 300, 10, path=points)
    w = way(fake)
    assert [p for p in w if p in [real(*q) for q in points]] == [real(*q) for q in points] and w[-1] == real(300, 10)


def test_a_wrong_path_presses_nothing(fake):
    for bad in ([[5000, 10]], [[1, 2, 3]], [[10, 10]] * 501):
        with pytest.raises(BackendError):
            server.drag(10, 10, 300, 10, path=bad)
    assert not [c for c in fake.calls if c[0] in ("button", "move")]


def test_the_rules_see_every_leg_of_the_path(fake, monkeypatch):
    legs = []
    monkeypatch.setattr(app_rules.AppRules, "check_path", lambda self, a, b: legs.append((a, b)))
    server.drag(10, 10, 300, 10, path=[[100, 200]])
    assert legs == [(real(10, 10), real(100, 200)), (real(100, 200), real(300, 10))]


def test_with_the_cursor_it_starts_and_lands_softly_and_holds_the_pointer(fake, cursor):
    server.drag(0, 0, 1200, 0)
    xs = [x for x, _ in way(fake)]
    steps = [b - a for a, b in zip(xs, xs[1:])]
    assert xs[-1] == R * 1200 and xs == sorted(xs) and len(xs) > 20
    assert max(steps) > 4 * max(1, steps[0]) and max(steps) > 4 * max(1, steps[-1])
    assert cursor.carried == [True, False]


def test_the_cursor_is_let_go_after_an_error(fake, cursor, monkeypatch):
    real, n = fake.move, [0]

    def move(x, y):
        n[0] += 1
        if n[0] == 5:
            raise BackendError("gone")
        real(x, y)
    monkeypatch.setattr(fake, "move", move)
    with pytest.raises(BackendError, match="gone"):
        server.drag(0, 0, 1200, 0)
    assert cursor.carried == [True, False] and [c for c in fake.calls if c[0] == "button"][-1][2] is False


def test_a_held_cursor_is_exactly_at_the_pointer_and_leaves_a_trail():
    m = ov.Motion()
    m.move(0, 0, 0)
    for i in range(1, 11):
        m.put(30 * i, 5 * i, i / 60)
        m.sample(i / 60)
        assert m.at(i / 60) == (30 * i, 5 * i)
    assert len(m.trail(10 / 60)) >= 5 and m.busy(10 / 60)
    m.move(900, 50, 11 / 60)  # and flies on softly from there
    assert math.dist(m.at(11 / 60), (300, 50)) < 1
