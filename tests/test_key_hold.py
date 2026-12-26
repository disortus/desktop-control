"""key(hold_ms=...): the key is down for the asked time and always comes up again. No display."""
from __future__ import annotations

import subprocess

import pytest
from test_x11_xtest import backend as x11_backend

import desktop_control.server as server
from desktop_control.backends import x11
from desktop_control.backends.base import BackendError


@pytest.fixture
def held(fake, monkeypatch):
    """fake that can hold: fake.calls gets ("down", combo, ms), ("up", combo)."""
    def hold(combo, ms, wait):
        fake.calls.append(("down", combo, ms))
        try:
            wait()
        finally:
            fake.calls.append(("up", combo))
    monkeypatch.setattr(fake, "hold", hold, raising=False)
    return fake


def keys(b):
    return [c for c in b.calls if c[0] in ("down", "up", "keys")]


def test_hold(held):
    out = server.key("ctrl+Right", hold_ms=1200)
    assert out.startswith("held ctrl+Right for 1200 ms")
    assert keys(held) == [("down", "ctrl+Right", 1200), ("up", "ctrl+Right")]


def test_without_hold_nothing_changes(held):
    assert server.key("Down Return", repeat=2).startswith("pressed Down Return ×2")
    assert keys(held) == [("keys", ["Down", "Return"] * 2)]


@pytest.mark.parametrize("args", [{"hold_ms": 5001}, {"hold_ms": -1}, {"hold_ms": 100, "repeat": 2}, {"combo": "Down Down", "hold_ms": 100}])
def test_limits(held, args):
    args = {"combo": "Down", **args}
    with pytest.raises(BackendError, match="hold_ms"):
        server.key(**args)
    with pytest.raises(BackendError, match="step 2.*hold_ms.*nothing was done"):
        server.batch([{"tool": "click", "x": 1, "y": 1}, {"tool": "key", **args}])
    assert not keys(held) and not [c for c in held.calls if c[0] == "click"]


@pytest.mark.parametrize("error", [server.Cancelled("cancelled by the client"), BackendError("Paused: the human touched the mouse")])
def test_cancel_and_takeover_release_the_key(held, monkeypatch, error):
    def nap(s, check):
        raise error
    monkeypatch.setattr(server, "nap", nap)
    with pytest.raises(type(error)):
        server.key("Down", hold_ms=3000)
    assert keys(held)[-1] == ("up", "Down")


def during(monkeypatch, fake, happens):
    """time.sleep on a fake clock; happens(t) runs after each slice of the hold."""
    now = [1000.0]
    monkeypatch.setattr(server.time, "monotonic", lambda: now[0])

    def sleep(s):
        now[0] += s
        happens(now[0] - 1000)
    monkeypatch.setattr(server.time, "sleep", sleep)


def test_autorepeat_is_not_a_takeover(held, monkeypatch):
    """The X server repeats a held key and restarts the idle clock each time, as a human's key would."""
    during(monkeypatch, held, lambda t: setattr(held, "idle", 20))
    assert server.key("Down", hold_ms=3000).startswith("held") and not server._state["paused"]


def test_a_moved_mouse_ends_the_hold(held, monkeypatch):
    during(monkeypatch, held, lambda t: setattr(held, "pos", (900, 900)) if t > 1 else None)
    with pytest.raises(BackendError, match="Paused: the human touched the mouse"):
        server.key("Down", hold_ms=5000)
    assert keys(held)[-1] == ("up", "Down") and server._state["paused"] and server.time.monotonic() < 1002


def test_backends_without_it(fake):
    with pytest.raises(BackendError, match="not supported"):
        server.key("Down", hold_ms=100)


# ---------------- X11 ----------------

def backend(monkeypatch):
    return x11_backend(monkeypatch)[0]


def test_x11_presses_waits_releases(monkeypatch):
    b = backend(monkeypatch)
    b.hold("ctrl+a", 500, lambda: b._xl.ev.append("wait"))
    ev = [e for e in b._xl.ev if e != ("sync",)]
    assert ev == [("key", 37, True), ("key", 38, True), "wait", ("key", 38, False), ("key", 37, False)]


def test_x11_releases_after_an_error_and_on_shutdown(monkeypatch):
    b = backend(monkeypatch)

    def wait():
        b.release_all()  # SIGTERM meanwhile
        assert ("key", 38, False) in b._xl.ev
        b._xl.ev.clear()
        raise BackendError("x")
    with pytest.raises(BackendError):
        b.hold("a", 500, wait)
    assert ("key", 38, False) in b._xl.ev
    b._xl.ev.clear()
    b.release_all()
    assert ("key", 38, False) not in b._xl.ev


def test_x11_unknown_key_presses_nothing(monkeypatch):
    b = backend(monkeypatch)
    monkeypatch.setattr(x11, "check_key", lambda k: (_ for _ in ()).throw(BackendError(f'unknown key "{k}"')))
    with pytest.raises(BackendError, match="unknown key"):
        b.hold("nosuch", 100, lambda: pytest.fail("held"))
    assert not b._xl.ev


# ---------------- Wayland ----------------

class Proc:
    def __init__(self, log):
        self.log, self.returncode = log, 0

    def wait(self, timeout=None):
        self.log.append("wait")
        self.over = True
        return 0

    def terminate(self):
        self.log.append("terminate")

    over = False

    def poll(self):
        return 0 if self.over else None


def wayland(monkeypatch, compositor, tools):
    from test_wayland import make
    b, log = make(monkeypatch, compositor), []
    monkeypatch.setattr(b, "_has", lambda t: t in tools)
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: log.append(tuple(cmd)) or Proc(log))
    monkeypatch.setattr(b, "_ydo_checked", lambda *a: log.append(a))
    monkeypatch.setattr(b, "_ydo_is_legacy", lambda: False)
    return b, log


@pytest.mark.parametrize("combo,args", [("ctrl+Right", "-M ctrl -P Right -s 700 -p Right -m ctrl"), ("a", "-P a -s 700 -p a"),
                                        ("shift", "-M shift -s 700 -m shift"), ("plus", "-P plus -s 700 -p plus")])
def test_wtype_holds_and_lets_go_by_itself(monkeypatch, combo, args):
    """The whole hold is one wtype run: the key comes up even if the server is killed meanwhile."""
    b, log = wayland(monkeypatch, "sway", ("wtype",))
    b.hold(combo, 700, lambda: log.append("held"))
    assert log == [("wtype", *args.split(), "-k", "VoidSymbol"), "held", "wait"]


def test_wtype_is_stopped_on_an_error(monkeypatch):
    b, log = wayland(monkeypatch, "sway", ("wtype",))
    with pytest.raises(ZeroDivisionError):
        b.hold("a", 700, lambda: 1 / 0)
    assert "terminate" in log


def test_ydotool_on_kde(monkeypatch):
    b, log = wayland(monkeypatch, "kde", ("ydotool",))
    with pytest.raises(ZeroDivisionError):
        b.hold("ctrl+a", 700, lambda: 1 / 0)
    assert log == [("key", "29:1", "30:1"), ("key", "30:0", "29:0")]


def test_ydotool_shutdown_releases_the_held_key(monkeypatch):
    b, log = wayland(monkeypatch, "kde", ("ydotool",))
    b.hold("a", 700, b.release_all)
    assert any("30:0" in x for x in log[1:-1])
