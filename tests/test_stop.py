"""The human's stop: `desktop-control stop` / `unlock`, the stop file and how the server obeys it."""
from __future__ import annotations

import inspect
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import desktop_control.server as server
from desktop_control import cli, stop
from desktop_control.backends.base import BackendError

ROOT = Path(__file__).resolve().parent.parent
MESSAGE = "Stopped by the human. Only they can run: desktop-control unlock"


@pytest.fixture
def dirs(tmp_path, monkeypatch, real_stop_folders):
    """The real choice of folders, from an environment of our own."""
    run, state = tmp_path / "run", tmp_path / "state"
    run.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    return run, state


def press_stop():
    assert stop.stop_command() == 0


def press_unlock(ago: float = 0.0):
    """`unlock`, `ago` seconds back."""
    assert stop.unlock_command() == 0
    t = time.time() - ago
    for f in stop.folders():
        if os.path.exists(os.path.join(f, stop.LIFTED)):
            os.utime(os.path.join(f, stop.LIFTED), (t, t))


def acting(fake) -> list:
    looks = {"grab", "monitors", "cursor", "windows", "window_ids", "window_title", "idle_ms"}
    return [c for c in fake.calls if c[0] not in looks]


# ---------------- the commands ----------------

def test_stop_creates_the_file_and_can_be_repeated(dirs):
    run, _ = dirs
    assert stop.blocked() == ""
    press_stop()
    assert (run / "desktop-control.stop").exists()
    press_stop()  # not a toggle
    assert (run / "desktop-control.stop").exists()
    assert stop.blocked() == MESSAGE


def test_unlock_removes_the_file_and_can_be_repeated(dirs, capsys):
    run, _ = dirs
    press_stop()
    assert stop.unlock_command() == 0
    assert not (run / "desktop-control.stop").exists()
    assert stop.blocked() == ""
    assert stop.unlock_command() == 0
    assert "not stopped" in capsys.readouterr().out


@pytest.mark.parametrize("value", [None, "", "relative/dir", "missing"])
def test_without_a_runtime_dir_the_state_dir_is_used(dirs, monkeypatch, tmp_path, value):
    if value is None:
        monkeypatch.delenv("XDG_RUNTIME_DIR")
    else:
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "nope") if value == "missing" else value)
    assert stop.blocked() == ""  # a normal machine: nothing is in the way
    press_stop()
    assert (dirs[1] / "desktop-control" / "desktop-control.stop").exists()
    assert stop.blocked() == MESSAGE
    assert stop.unlock_command() == 0
    assert stop.blocked() == ""


@pytest.mark.parametrize("server_has_it", [True, False])
def test_the_command_and_the_server_may_differ_in_the_runtime_dir(dirs, monkeypatch, server_has_it):
    """A hotkey and an MCP client start programs with different environments."""
    run, _ = dirs
    if server_has_it:
        monkeypatch.delenv("XDG_RUNTIME_DIR")
    press_stop()
    if server_has_it:
        monkeypatch.setenv("XDG_RUNTIME_DIR", str(run))
    else:
        monkeypatch.delenv("XDG_RUNTIME_DIR")
    assert stop.blocked() == MESSAGE


def test_a_place_that_cannot_be_read_counts_as_stopped(dirs, monkeypatch):
    real = os.lstat

    def lstat(p, *a, **k):
        if str(p).startswith(str(dirs[0])):
            raise PermissionError(13, "Permission denied", str(p))
        return real(p, *a, **k)
    monkeypatch.setattr(stop.os, "lstat", lstat)
    why = stop.blocked()
    assert "cannot tell" in why and str(dirs[0]) in why and "Permission denied" in why


def test_no_place_at_all_counts_as_stopped(dirs, monkeypatch, capsys):
    monkeypatch.setattr(stop, "folders", lambda: [])
    assert "cannot tell" in stop.blocked()
    assert stop.stop_command() == 1
    assert "NOT stopped" in capsys.readouterr().err


def test_a_stop_that_could_not_be_written_is_a_failure(dirs, monkeypatch, capsys):
    def refuse(path):
        raise PermissionError(13, "Permission denied", path)
    monkeypatch.setattr(stop, "touch", refuse)
    assert stop.stop_command() == 1
    assert "NOT stopped" in capsys.readouterr().err


def test_an_unlock_that_left_the_file_is_a_failure(dirs, monkeypatch, capsys):
    press_stop()

    def refuse(path):
        raise PermissionError(13, "Permission denied", path)
    monkeypatch.setattr(stop.os, "unlink", refuse)
    assert stop.unlock_command() == 1
    assert "STILL stopped" in capsys.readouterr().err


# ---------------- the command line ----------------

def run_cli(*args, module="desktop_control.cli", **env):
    return subprocess.run([sys.executable, "-m", module, *args], cwd=ROOT, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60, env={**os.environ, "PYTHONPATH": str(ROOT), **env})


@pytest.mark.parametrize("module", ["desktop_control.cli", "desktop_control.server"])
def test_the_program_takes_both_commands(dirs, module):
    p = run_cli("stop", module=module)
    assert p.returncode == 0, p.stderr
    assert stop.blocked() == MESSAGE
    p = run_cli("unlock", module=module)
    assert p.returncode == 0, p.stderr
    assert stop.blocked() == ""


def test_a_console_script_from_before_the_commands_takes_them_too(dirs):
    code = "import sys; sys.argv = ['desktop-control', 'stop']; from desktop_control.server import main; main()"
    p = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    assert p.returncode == 0, p.stderr
    assert stop.blocked() == MESSAGE


def test_a_mistyped_command_starts_no_server(dirs):
    p = run_cli("stpo")
    assert p.returncode == 2 and "stpo" in p.stderr and p.stdout == ""


def test_the_command_does_not_load_the_server():
    code = "import sys; from desktop_control import cli; print('desktop_control.server' in sys.modules, 'mcp' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60).stdout
    assert out.split() == ["False", "False"]


def test_without_arguments_the_server_starts(monkeypatch):
    seen = []
    monkeypatch.setattr(server, "install_shutdown_handlers", lambda: seen.append("handlers"))
    monkeypatch.setattr(server.mcp, "run", lambda: seen.append("run"))
    monkeypatch.setattr(sys, "argv", ["desktop-control"])
    cli.main()
    assert seen == ["handlers", "run"]


# ---------------- the server under a stop ----------------

SAMPLE = {"x": 1, "y": 1, "x0": 1, "y0": 1, "x1": 5, "y1": 5, "text": "a", "combo": "a", "window": "w", "app": "a",
          "actions": [{"tool": "wait"}], "action": "close"}


def registered():
    return sorted(t.name for t in server.mcp._tool_manager.list_tools())


@pytest.mark.parametrize("name", registered())
def test_only_doctor_answers_during_a_stop(dirs, fake, name):
    press_stop()
    fn = getattr(server, name)
    need = {k: SAMPLE[k] for k, p in inspect.signature(fn).parameters.items() if p.default is inspect.Parameter.empty}
    if name == "doctor":
        assert "✗ stop: " + MESSAGE in fn()
        return
    with pytest.raises(BackendError) as e:
        fn(**need)
    assert str(e.value) == MESSAGE
    assert fake.calls == []  # not even a release: the human may be holding a key


def test_doctor_says_nothing_about_a_stop_without_one(dirs, fake):
    assert "stop" not in server.doctor().lower()


def test_doctor_does_not_probe_the_mouse_during_a_stop(dirs, fake, monkeypatch):
    monkeypatch.setenv("DESKTOP_DOCTOR_PROBE", "1")
    seen = []
    monkeypatch.setattr(fake, "doctor", lambda: seen.append(fake.may_probe()) or [])
    server.doctor()
    press_stop()
    server.doctor()
    press_unlock()
    server.doctor()
    assert seen == [True, False, True]


def test_resume_neither_lifts_the_stop_nor_removes_the_file(dirs, fake):
    press_stop()
    with pytest.raises(BackendError, match="Stopped by the human"):
        server.resume()
    assert (dirs[0] / "desktop-control.stop").exists()


def human(fake, monkeypatch, idle_s: float | None, since_act: float = 60.0):
    """The human's last input was idle_s ago, ours since_act ago, and the task is going on."""
    fake.idle = None if idle_s is None else int(idle_s * 1000)
    now = time.monotonic()
    server._state["t_act"], server._state["t_call"] = now - since_act, now


def test_moving_the_mouse_during_a_stop_does_not_pause(dirs, fake, monkeypatch):
    server.click(5, 5)
    press_stop()
    human(fake, monkeypatch, 0.1)
    with pytest.raises(BackendError, match="Stopped by the human"):
        server.click(5, 5)
    assert server._state["paused"] is False


@pytest.mark.parametrize("call_meanwhile", [True, False])
def test_an_action_5_s_after_unlock_goes_through(dirs, fake, monkeypatch, call_meanwhile):
    server.click(5, 5)
    press_stop()
    if call_meanwhile:
        with pytest.raises(BackendError):
            server.click(5, 5)
    press_unlock(ago=5)
    human(fake, monkeypatch, 5)
    fake.pos = (900, 900)  # and it moved
    fake.calls.clear()
    server.click(6, 6)
    assert [c[0] for c in acting(fake)] == ["click"]
    assert server._state["paused"] is False


def test_an_action_1_s_after_unlock_asks_to_repeat_and_does_not_pause(dirs, fake, monkeypatch):
    server.click(5, 5)
    press_stop()
    press_unlock(ago=1)
    human(fake, monkeypatch, 1)
    fake.calls.clear()
    for _ in range(2):
        with pytest.raises(BackendError, match="human is still working.*again later"):
            server.click(6, 6)
    assert acting(fake) == []
    assert server._state["paused"] is False
    press_unlock_age(5)
    human(fake, monkeypatch, 5)
    server.click(6, 6)


def press_unlock_age(ago):
    t = time.time() - ago
    for f in stop.folders():
        os.utime(os.path.join(f, stop.LIFTED), (t, t))
    # the same unlock, only seen later: the server must still treat it as not yet accepted


def test_without_an_idle_clock_the_unlock_itself_is_the_last_input(dirs, fake, monkeypatch):
    server.click(5, 5)
    press_stop()
    press_unlock(ago=1)
    human(fake, monkeypatch, None)
    fake.pos = (900, 900)
    with pytest.raises(BackendError, match="again later"):
        server.click(6, 6)
    assert server._state["paused"] is False


def test_waiting_right_after_unlock_is_possible(dirs, fake, monkeypatch):
    server.click(5, 5)
    press_stop()
    press_unlock(ago=1)
    human(fake, monkeypatch, 1)
    assert server.wait(3) == "waited 3 s"
    assert server._state["paused"] is False


def test_the_takeover_guard_works_again_after_the_first_action(dirs, fake, monkeypatch):
    server.click(5, 5)
    press_stop()
    press_unlock(ago=5)
    human(fake, monkeypatch, 5)
    server.click(6, 6)
    human(fake, monkeypatch, 0.1, since_act=5)
    with pytest.raises(BackendError, match="Paused"):
        server.click(6, 6)
    assert server._state["paused"] is True


def test_unlock_does_not_lift_a_pause_from_before_the_stop(dirs, fake, monkeypatch):
    server.click(5, 5)
    human(fake, monkeypatch, 0.1, since_act=5)
    with pytest.raises(BackendError, match="Paused"):
        server.click(5, 5)
    press_stop()
    press_unlock(ago=10)
    human(fake, monkeypatch, 10)
    with pytest.raises(BackendError, match="Paused"):
        server.click(5, 5)
    assert server.resume() == "resumed"
    server.click(5, 5)


def test_resume_accepts_the_unlock_too(dirs, fake, monkeypatch):
    """After resume the guard is back at once: input since then is a takeover, not a leftover of the stop."""
    server.click(5, 5)
    server._state["paused"] = True
    press_stop()
    press_unlock(ago=10)
    fake.idle = 10_000
    server.resume()
    human(fake, monkeypatch, 4, since_act=10)
    with pytest.raises(BackendError, match="Paused"):
        server.click(5, 5)


# ---------------- a stop in the middle ----------------

def stop_after(monkeypatch, n: int):
    """The stop comes during the n-th sleep."""
    slept = []

    def sleep(s):
        slept.append(s)
        if len(slept) == n:
            press_stop()
    monkeypatch.setattr(time, "sleep", sleep)
    return slept


def test_a_drag_stops_on_its_way_and_lets_go(dirs, fake, monkeypatch):
    slept = stop_after(monkeypatch, 3)
    with pytest.raises(BackendError, match="Stopped by the human") as e:
        server.drag(0, 0, 100, 100)
    assert "part of it may be done" in str(e.value)
    assert len(slept) == 3
    steps = [c for c in fake.calls if c[0] in ("move", "button", "release_all")]
    assert len([c for c in steps if c[0] == "move"]) == 4  # the start and three steps, not 13
    assert steps[-2:] == [("button", "left", False), ("release_all",)]


def test_a_wait_stops_at_once(dirs, fake, monkeypatch):
    slept = stop_after(monkeypatch, 2)
    with pytest.raises(BackendError, match="Stopped by the human"):
        server.wait(30)
    assert len(slept) == 2 and max(slept) <= 0.1


@pytest.mark.parametrize("gone", [False, True])
def test_wait_for_stops(dirs, fake, monkeypatch, gone):
    slept = stop_after(monkeypatch, 2)
    monkeypatch.setattr(server.OCR, "available", lambda: False)
    with pytest.raises(BackendError, match="Stopped by the human"):
        server.wait_for("Сохранить" if gone else "no such thing", timeout=20, gone=gone)
    assert len(slept) == 2


def test_a_batch_stops_between_steps_and_tells_what_was_done(dirs, fake, monkeypatch):
    real = fake.click

    def click(*a, **k):
        real(*a, **k)
        press_stop()
    monkeypatch.setattr(fake, "click", click)
    with pytest.raises(BackendError) as e:
        server.batch([{"tool": "key", "combo": "a"}, {"tool": "click", "x": 1, "y": 1}, {"tool": "key", "combo": "b"}])
    text = str(e.value)
    assert text.startswith(MESSAGE)
    assert "1. pressed a" in text and "2. clicked" in text and "3." not in text
    assert [c[0] for c in acting(fake)] == ["keys", "click", "release_all"]
    assert server._state["batch"] is False


def test_a_batch_stops_inside_its_wait(dirs, fake, monkeypatch):
    slept = stop_after(monkeypatch, 4)
    with pytest.raises(BackendError, match="Stopped by the human"):
        server.batch([{"tool": "wait", "seconds": 10}, {"tool": "click", "x": 1, "y": 1}])
    assert len(slept) == 4
    assert "click" not in [c[0] for c in fake.calls]


def test_a_stop_during_the_search_means_no_click(dirs, fake, monkeypatch):
    fake.items = fake.items[:1]
    real = fake.a11y_tree

    def slow(*a, **k):
        r = real(*a, **k)
        press_stop()
        return r
    monkeypatch.setattr(fake, "a11y_tree", slow)
    with pytest.raises(BackendError, match="Stopped by the human"):
        server.ui_click(query="Сохранить", role="push button")
    assert [c[0] for c in acting(fake) if c[0] not in ("a11y_tree",)] == ["release_all"]


def test_an_action_done_before_the_stop_is_not_hidden(dirs, fake, monkeypatch):
    monkeypatch.setattr(server, "_settle_sleep", lambda s: press_stop() if "click" in [c[0] for c in fake.calls] else None)
    with pytest.raises(BackendError, match="Stopped by the human") as e:
        server.click(5, 5)
    assert "Done before the stop: clicked" in str(e.value)


def test_no_enter_after_a_stop(dirs, fake, monkeypatch):
    real = fake.type_text

    def typed(text):
        real(text)
        press_stop()
    monkeypatch.setattr(fake, "type_text", typed)
    with pytest.raises(BackendError, match="Stopped by the human"):
        server.type_text("rm", enter=True)
    assert not [c for c in fake.calls if c[0] == "keys"]


def test_a_stop_during_a_paste_waits_for_the_application(dirs, fake):
    """The clipboard must not be put back before the application read it: that would paste the old one."""
    press_stop()
    server.paste_settle(0.2)  # does not raise


def test_backends_get_the_check(dirs, fake):
    fake.check_stop()
    press_stop()
    with pytest.raises(BaseException, match="Stopped by the human"):
        fake.check_stop()


def test_a_long_key_sequence_stops(dirs, fake, monkeypatch):
    if sys.platform != "linux":
        pytest.skip("the X11 backend")
    from desktop_control.backends import x11

    class Display:
        pressed: list = []

        def pressed_keycodes(self):
            return set()

        modifier_keycodes = pressed_keycodes

        def keycode(self, k):
            return 38, False

        def key(self, kc, down):
            self.pressed.append(down)
            if len(self.pressed) == 6:
                press_stop()

        def button(self, b, down):
            self.key(b, down)

        def sync(self):
            pass
    be, xl = x11.X11Backend.__new__(x11.X11Backend), Display()
    be.check_stop = fake.check_stop
    with pytest.raises(BaseException, match="Stopped by the human"):
        be._xtest_keys(xl, ["a"] * 50)
    assert xl.pressed == [True, False] * 3
    press_unlock()
    xl.pressed.clear()
    with pytest.raises(BaseException, match="Stopped by the human"):
        be._repeat(xl, 4, 30, 0)
    assert xl.pressed == [True, False] * 3


def test_the_cursor_shows_a_stop_as_a_pause(dirs, fake, monkeypatch):
    sent = []
    cursor = server.CURSOR
    monkeypatch.setattr(cursor, "on", True)
    monkeypatch.setattr(cursor, "kind", "x11")
    monkeypatch.setattr(cursor, "closed", False)  # the shutdown tests close it for good
    monkeypatch.setattr(cursor, "start", lambda: None)
    monkeypatch.setattr(cursor, "send", lambda op, **k: sent.append(k.get("state")))
    press_stop()
    with pytest.raises(BackendError):
        server.click(1, 1)
    assert sent[-1] == "pause"
    press_unlock(ago=5)
    server.click(1, 1)
    assert sent[-1] == "idle"


def test_through_mcp_the_reply_is_an_error_and_the_server_lives(dirs, fake):
    import asyncio
    press_stop()
    with pytest.raises(Exception, match="Stopped by the human"):
        asyncio.run(server.mcp.call_tool("click", {"x": 1, "y": 1}))
    assert "stop" in str(asyncio.run(server.mcp.call_tool("doctor", {})))
    press_unlock(ago=5)
    assert "clicked" in str(asyncio.run(server.mcp.call_tool("click", {"x": 1, "y": 1})))
