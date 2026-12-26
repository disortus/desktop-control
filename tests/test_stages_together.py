"""The new tools and the human's limits: a denied app, a denied button and a stop hold for them as well."""
from __future__ import annotations

import json

import pytest
from test_app_rules import desk  # noqa: F401
from test_deny_buttons import blocked, web  # noqa: F401

import desktop_control.server as server
from desktop_control import cli
from desktop_control import window_actions as W
from desktop_control.backends.base import BackendError
from desktop_control.journal import Journal


def test_a_closed_app_window_is_not_touched(desk):  # noqa: F811
    b = desk()
    app, title = b.wins[0]["app"], b.wins[0]["title"]
    b = desk(deny=app)
    done = []
    b.__class__.window_do = lambda self, w, *a: done.append(w["id"])
    try:
        for how in ({"action": "close"}, {"action": "minimize"}, {"action": "move", "x": 5, "y": 5}):
            with pytest.raises(BackendError) as e:
                server.window_action(b.wins[0]["id"], **how)
            assert title not in str(e.value)
    finally:
        del b.__class__.window_do
    assert not done


def test_a_held_key_obeys_the_app_lists(desk):  # noqa: F811
    b = desk()
    app = next(w["app"] for w in b.wins if w["active"])
    b = desk(deny=app)
    held = []
    b.__class__.hold = lambda self, *a: held.append(a)
    try:
        with pytest.raises(BackendError, match="DESKTOP_DENY_APPS"):
            server.key("Right", hold_ms=100)
        b = desk(allow=app)
        with pytest.raises(BackendError, match="super"):
            server.key("super", hold_ms=100)
    finally:
        del b.__class__.hold
    assert not held


def test_a_held_return_does_not_press_a_denied_button(web, monkeypatch):  # noqa: F811
    held = []
    monkeypatch.setattr(web, "hold", lambda combo, ms, wait: held.append(combo), raising=False)
    web.focus_at = 0
    for combo in ("Return", "space"):
        blocked(server.key, combo, hold_ms=100)
    assert not held
    server.key("Right", hold_ms=100)
    web.focus_at = 1
    server.key("space", hold_ms=100)
    assert held == ["Right", "space"]


def test_the_journal_hides_the_title_of_a_closed_app(desk, tmp_path, monkeypatch):  # noqa: F811
    b = desk()
    app, title = b.wins[0]["app"], b.wins[0]["title"]
    log = tmp_path / "log.jsonl"
    monkeypatch.setattr(server, "JOURNAL", Journal({"DESKTOP_AUDIT_LOG": str(log), "DESKTOP_AUDIT_TITLES": "1"}))
    b = desk(deny=app)
    with pytest.raises(BackendError):
        server.focus_window(b.wins[0]["id"])
    text = log.read_text()
    assert title not in text and json.loads(text.splitlines()[-1])["ok"] is False


def test_a_stop_ends_the_wait_for_a_window(fake, monkeypatch):
    looks = []

    def check():
        looks.append(1)
        if len(looks) > 2:
            raise server.STOP.Halt("stopped")
    monkeypatch.setattr(server.HUMAN_STOP, "check", check)
    monkeypatch.setattr(W, "_sleep", lambda s: None)
    monkeypatch.setattr(fake, "window_do", lambda *a: None, raising=False)
    with pytest.raises(server.STOP.Halt):
        W.perform(fake, fake.windows()[0], "close", None, server.HUMAN_STOP.check)


def test_report_is_a_command(capsys):
    with pytest.raises(SystemExit) as e:
        cli.command(["report", "/nowhere/log.jsonl"])
    assert e.value.code and "/nowhere/log.jsonl" in capsys.readouterr().err
