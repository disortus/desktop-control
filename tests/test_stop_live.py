"""The human's stop on a real display (a hidden X server): how fast, and whether anything stays pressed."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import threading
import time

import pytest

import desktop_control.server as server
from desktop_control import stop
from desktop_control.backends.base import BackendError

pytestmark = [pytest.mark.live, pytest.mark.skipif(not sys.platform.startswith("linux") or not os.environ.get("DISPLAY"),
                                                   reason="needs an X11 display")]
LIMIT = 0.2  # s


@pytest.fixture
def desk(tmp_path, monkeypatch, real_stop_folders):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    run = tmp_path / "run"
    run.mkdir()
    monkeypatch.setattr(stop, "folders", lambda: [str(run), str(tmp_path / "state" / "desktop-control")])
    from desktop_control.backends.x11 import X11Backend
    be = X11Backend()
    if be._x() is None:
        pytest.skip("XTest not available")
    monkeypatch.setattr(be, "idle_ms", lambda: None)  # takeover is not under test here
    server.set_backend(be)
    server.screenshot()
    yield be
    server.set_backend(None)


def buttons_down() -> bool:
    out = subprocess.run(["/usr/bin/python3", "-c", """
import ctypes as c
x = c.CDLL("libX11.so.6"); x.XOpenDisplay.restype = c.c_void_p
d = x.XOpenDisplay(None); x.XDefaultRootWindow.argtypes = [c.c_void_p]; x.XDefaultRootWindow.restype = c.c_ulong
i, u, m = c.c_int(), c.c_ulong(), c.c_uint()
x.XQueryPointer.argtypes = [c.c_void_p, c.c_ulong] + [c.c_void_p] * 7
x.XQueryPointer(d, x.XDefaultRootWindow(d), *[c.byref(v) for v in (u, u, i, i, i, i, m)])
print(m.value)"""], capture_output=True, text=True, timeout=10).stdout
    return bool(int(out) & 0x1F05)  # buttons 1-5, shift, control


def stopped_after(call, delay: float) -> tuple[float, str]:
    """Seconds from the stop file to the end of `call`, and its error."""
    at = []

    def press():
        time.sleep(delay)
        at.append(time.monotonic())
        stop.stop_command()
    t = threading.Thread(target=press)
    t.start()
    with pytest.raises(BackendError) as e:
        call()
    end = time.monotonic()
    t.join()
    print(f"REACTION {end - at[0]:.3f}")
    return end - at[0], str(e.value)


CALLS = {
    "wait": (0.45, lambda: server.wait(20)),
    "batch, in a wait": (0.45, lambda: server.batch([{"tool": "wait", "seconds": 10}, {"tool": "click", "x": 5, "y": 5}])),
    "batch, in actions": (0.45, lambda: server.batch([{"tool": "move_mouse", "x": 5 + i, "y": 5} for i in range(50)])),
    "keys": (0.3, lambda: server.key("shift+Down Up " * 20, repeat=50)),
    "scroll": (0.45, lambda: server.scroll(300, 300, amount=30)),
    "wait_for": (0.45, lambda: server.wait_for(role="no such role", timeout=20)),
}


@pytest.mark.parametrize("name", CALLS)
def test_reaction(desk, name):
    delay, call = CALLS[name]
    took, text = stopped_after(call, delay)
    assert text.startswith("Stopped by the human")
    assert took <= LIMIT
    assert not buttons_down()


@pytest.mark.parametrize("steps", [1, 5, 10])
def test_reaction_inside_a_drag(desk, monkeypatch, steps):
    at, moves, real = [], [], desk.move

    def move(x, y):
        real(x, y)
        moves.append((x, y))
        if len(moves) == steps + 1:
            at.append(time.monotonic())
            stop.stop_command()
    monkeypatch.setattr(desk, "move", move)
    with pytest.raises(BackendError, match="Stopped by the human"):
        server.drag(100, 100, 700, 500)
    took = time.monotonic() - at[0]
    print(f"REACTION {took:.3f}")
    assert took <= LIMIT and len(moves) == steps + 1
    assert not buttons_down()


def test_the_real_server_and_the_real_commands(tmp_path):
    """Over MCP: stop during a wait, resume refused, doctor answers, unlock, and the same server acts again."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    env = {**os.environ, "XDG_RUNTIME_DIR": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state"), "DESKTOP_CURSOR": "0"}

    def cli(cmd):
        subprocess.run([sys.executable, "-m", "desktop_control.cli", cmd], env=env, check=True, timeout=20, capture_output=True)

    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-m", "desktop_control.server"], env=env)
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()

            async def call(tool, **args):
                res = await s.call_tool(tool, args)
                return res.isError, " ".join(getattr(c, "text", "") for c in res.content)
            assert not (await call("screenshot"))[0]
            job = asyncio.create_task(call("wait", seconds=20))
            await asyncio.sleep(1)
            t0 = time.monotonic()
            await asyncio.to_thread(cli, "stop")
            started = time.time()
            bad, text = await job
            whole = time.monotonic() - t0
            took = max(0.0, time.time() - os.stat(tmp_path / "desktop-control.stop").st_mtime)
            print(f"REACTION {took:.3f} from the file, {whole:.3f} with the start of the command", started and "")
            assert bad and "Stopped by the human" in text and took <= LIMIT
            subprocess.run(["xdotool", "mousemove", "400", "400"], check=True)  # the human, meanwhile
            for tool, args in (("resume", {}), ("click", {"x": 5, "y": 5}), ("screenshot", {})):
                bad, text = await call(tool, **args)
                assert bad and "Stopped by the human" in text
            bad, text = await call("doctor")
            assert not bad and "✗ stop" in text
            await asyncio.to_thread(cli, "unlock")
            subprocess.run(["xdotool", "mousemove", "420", "400"], check=True)
            bad, text = await call("click", x=5, y=5)
            assert bad and "again later" in text
            await asyncio.sleep(3.3)
            bad, text = await call("click", x=5, y=5)
            assert not bad and "clicked" in text, text
    asyncio.run(run())


def test_read_only_server(tmp_path):
    """The human moves the mouse all the time; a read-only server keeps looking and moves nothing itself."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    env = {**os.environ, "XDG_RUNTIME_DIR": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state"), "DESKTOP_DOCTOR_PROBE": "1"}

    def where():
        return subprocess.run(["xdotool", "getmouselocation"], capture_output=True, text=True, check=True).stdout

    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-m", "desktop_control.cli", "--read-only"], env=env)
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            tools = {t.name for t in (await s.list_tools()).tools}
            assert len(tools) == 10 and not tools & {"click", "batch", "launch", "resume"}
            for i in range(3):
                subprocess.run(["xdotool", "mousemove", str(500 + 50 * i), "400"], check=True)
                assert not (await s.call_tool("wait", {"seconds": 1})).isError
            was = where()
            for tool, args in (("screenshot", {}), ("doctor", {}), ("list_windows", {}), ("cursor_position", {})):
                res = await s.call_tool(tool, args)
                assert not res.isError, res
            assert (await s.call_tool("click", {"x": 1, "y": 1})).isError
            assert where() == was
    asyncio.run(run())
