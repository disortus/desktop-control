"""Live: DESKTOP_DENY_BUTTONS in a real Chrome page (DESKTOP_LIVE=1, an X display nobody is using). The page
counts every press of its buttons itself, so nothing here relies on the server's own reading."""
from __future__ import annotations

import statistics
import time

import pytest
from test_html_live import open_page, pytestmark  # noqa: F401

import desktop_control.server as server
from desktop_control import deny_buttons as D
from desktop_control.backends.base import BackendError

TITLE = "dc-deny-test"
PAGE = """<!doctype html><meta charset=utf-8><title>dc-deny-test</title>
<style>button,canvas,input,textarea,.e{display:inline-block;margin:6px;padding:8px 24px;font-size:20px}.e{border:1px solid;min-width:200px}</style>
<form id=f onsubmit="n.sent++;return false"><input id=one aria-label=Тема>
<button id=apply onclick="n.apply++">Применить</button></form>
<button id=icon onclick="n.apply++"><b><i>Применить…</i></b></button>
<button id=filter onclick="n.filter++">Применить фильтр</button><button id=cancel onclick="n.cancel++">Отмена</button><br>
<textarea id=area aria-label=Заметки rows=3></textarea><div class=e id=ed contenteditable aria-label=План></div><br>
<canvas id=cv width=320 height=60 onclick="n.canvas++"></canvas><canvas id=cv2 width=320 height=60 onclick="n.cancel++"></canvas>
<div style="height:1500px"></div><p>конец</p>
<script>
let n = {}, done = 0
const $ = i => document.getElementById(i)
const zero = () => { n = {apply: 0, sent: 0, filter: 0, cancel: 0, canvas: 0}; $('one').value = $('area').value = ''; $('ed').innerHTML = ''
  document.activeElement.blur(); scrollTo(0, 0) }
for (const [id, t] of [['cv', 'Применить'], ['cv2', 'Отмена']]) {
  const c = $(id).getContext('2d'); c.fillStyle = '#ddd'; c.fillRect(0, 0, 320, 60); c.fillStyle = '#000'; c.font = '26px sans-serif'; c.fillText(t, 90, 38) }
zero()
const mid = e => { const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, r.width, r.height] }
const state = () => ({n, done, focus: document.activeElement.id, one: $('one').value, area: $('area').value, ed: $('ed').innerText,
  at: Object.fromEntries(['apply', 'icon', 'filter', 'cancel', 'one', 'cv', 'cv2'].map(i => [i, mid($(i))])), off: [mozX(), mozY()]})
const mozX = () => screenX + (outerWidth - innerWidth) / 2, mozY = () => screenY + outerHeight - innerHeight
setInterval(() => fetch('/state', {method: 'POST', body: JSON.stringify(state())}), 100)
setInterval(async () => { const c = await (await fetch('/cmd')).json(); if (c.n > done) { eval(c.js); done = c.n } }, 80)
</script>"""


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    yield from open_page(tmp_path_factory.mktemp("chrome"), PAGE, TITLE, "Применить")


@pytest.fixture(autouse=True)
def fresh(page, monkeypatch):
    server.set_backend(None)
    monkeypatch.setattr(server.backend(), "idle_ms", lambda: None)  # see test_set_text_live.py
    monkeypatch.setattr(server, "DENY", D.DenyButtons({"DESKTOP_DENY_BUTTONS": "Применить,Удалить"}))
    server.focus_window(TITLE)
    page.js("zero()")
    server.screenshot()


def at(page, name, dx=0.0, dy=0.0):
    """Screenshot coordinates of a page element, from the page's own layout; dx, dy in halves of its size."""
    s = page.state()
    x, y, w, h = s["at"][name]
    return server.to_shot(server.view(), s["off"][0] + x + dx * w / 2, s["off"][1] + y + dy * h / 2)


def no(fn, *a, **kw):
    with pytest.raises(BackendError, match='^blocked by DESKTOP_DENY_BUTTONS: "Применить'):
        fn(*a, **kw)


def untouched(page):
    time.sleep(0.2)
    n = page.state()["n"]
    assert n["apply"] == n["sent"] == n["canvas"] == 0, n


def test_ui_click(page):
    no(server.ui_click, query="Применить", role="push button")
    no(server.ui_click, query="Применить", role="push button", clicks=2)
    no(server.ui_click, query="Применить…", role="push button")
    untouched(page)
    server.ui_click(query="Применить фильтр", role="push button")
    server.ui_click(query="Отмена", role="push button")
    assert page.state()["n"] | {"filter": 1, "cancel": 1} == page.state()["n"]


def test_the_name_changed_after_it_was_found(page):
    server.ui_find("Отмена", "push button")
    page.js("$('cancel').firstChild.data = 'Применить'")
    try:
        with pytest.raises(BackendError):
            server.ui_click(1)
        assert page.state()["n"]["cancel"] == 0
    finally:
        page.js("$('cancel').firstChild.data = 'Отмена'")


def test_coordinates(page):
    for name in ("apply", "icon"):
        for dx, dy in ((0, 0), (-.9, -.8), (.9, .8)):
            no(server.click, *at(page, name, dx, dy))
        no(server.click, *at(page, name), clicks=2)
        no(server.click, *at(page, name), clicks=3)
        no(server.click, *at(page, name), modifiers="ctrl")
    x, y = at(page, "apply")
    no(server.drag, x, y, x + 3, y + 2)
    no(server.drag, *at(page, "cancel"), x, y)
    untouched(page)
    server.click(*at(page, "filter"))
    server.click(*at(page, "cancel"))
    n = page.state()["n"]
    assert (n["filter"], n["cancel"]) == (1, 1)


def test_ocr(page):
    server.find_text("Применить")
    t = server._state["tree"]["items"]
    exact = [i for i, it in enumerate(t, 1) if it["name"].strip(".… ") == "Применить"]
    assert exact, t
    for i in exact:
        server.find_text("Применить")
        no(server.ui_click, i)
    no(server.click, *at(page, "cv"))  # drawn by the page: only OCR sees this one
    untouched(page)
    server.click(*at(page, "cv2"))
    server.ui_click(query="фильтр", ocr=True)
    n = page.state()["n"]
    assert (n["filter"], n["cancel"]) == (1, 1), n


def test_enter_from_the_field(page):
    server.click(*at(page, "one"))
    for combo in ("Return", "KP_Enter", "ISO_Enter", "ctrl+Return", "ctrl+m", "ctrl+j", "0xff0d"):
        no(server.key, combo)
    no(server.type_text, "x", enter=True)
    assert "Enter was NOT pressed: blocked by DESKTOP_DENY_BUTTONS" in server.ui_set_text(query="Тема", text="урок", enter=True)
    server.type_text("\n")  # pasted: a single-line field drops it
    untouched(page)
    assert page.state()["one"].startswith("урок")


def test_enter_when_the_button_is_scrolled_out_of_view(page):
    page.js("$('one').focus({preventScroll: true}); scrollTo(0, 1400)")
    no(server.key, "Return")
    untouched(page)


def test_a_focused_button_out_of_view(page):
    page.js("$('apply').focus({preventScroll: true}); scrollTo(0, 1400)")
    no(server.key, "space")
    untouched(page)


def test_tab_and_space(page):
    for _ in range(5):
        page.js("$('one').focus()")
        no(server.key, "Tab space")
        assert page.state()["focus"] == "apply"
        page.js("$('one').focus()")
        server.key("Tab")
        no(server.key, "space")
        no(server.key, "Return")
        no(server.key, "ctrl+Return")
        no(server.type_text, " ")
    untouched(page)
    page.js("$('filter').focus()")
    server.key("space")
    server.key("Tab Return")
    n = page.state()["n"]
    assert (n["filter"], n["cancel"]) == (1, 1), n


def test_batch(page):
    x, y = at(page, "apply")
    for steps in ([{"tool": "ui_click", "query": "Применить", "role": "push button"}], [{"tool": "click", "x": x, "y": y}],
                  [{"tool": "drag", "x0": x, "y0": y, "x1": x + 2, "y1": y}],
                  [{"tool": "ui_set_text", "query": "Тема", "text": "а"}, {"tool": "key", "combo": "Tab"}, {"tool": "key", "combo": "space"}],
                  [{"tool": "ui_set_text", "query": "Тема", "text": "а"}, {"tool": "key", "combo": "Return"}]):
        out = server.batch(steps, look=False)
        assert 'blocked by DESKTOP_DENY_BUTTONS: "Применить"' in out, out
    untouched(page)
    server.batch([{"tool": "ui_set_text", "query": "Тема", "text": "б"}, {"tool": "ui_click", "query": "Применить фильтр"}], look=False)
    s = page.state()
    assert s["one"] == "б" and s["n"]["filter"] == 1


def test_lines_in_editors_and_developer_tools(page):
    page.js("$('area').focus()")
    server.type_text("a\nb")
    server.key("Return")
    page.js("$('ed').focus()")
    server.key("a Return b")
    s = page.state()
    assert s["area"] == "a\nb\n" and s["ed"].split() == ["a", "b"], s
    for combo in ("F12", "ctrl+shift+i", "ctrl+shift+J", "ctrl+shift+c", "ctrl+shift+k"):
        with pytest.raises(BackendError, match="^blocked by DESKTOP_DENY_BUTTONS: .*developer tools"):
            server.key(combo)
    untouched(page)


def test_the_page_counts_when_nothing_is_denied(page, monkeypatch):
    """The other tests prove something only if these attempts do press the button."""
    monkeypatch.setattr(server, "DENY", D.DenyButtons({}))
    server.click(*at(page, "apply"))
    server.click(*at(page, "cv"))
    page.js("$('one').focus()")
    server.key("Return")
    server.key("Tab space")
    server.ui_click(query="Применить", role="push button")
    n = page.state()["n"]
    assert n["apply"] == 4 and n["sent"] == 4 and n["canvas"] == 1, n


def test_added_time(page, monkeypatch):
    be, (x, y) = server.backend(), at(page, "cancel")
    deny, rx, ry = server.DENY, *server.real(x, y)
    page.js("$('area').focus()")

    def ms(fn, times=20):
        t = []
        for _ in range(times):
            t0 = time.perf_counter()
            fn()
            t.append((time.perf_counter() - t0) * 1000)
        return f"median {statistics.median(t):.1f}, max {max(t):.1f} ms"
    it = be.a11y_tree(server.find_window(TITLE), "Отмена")["items"][0]
    cx, cy = server.real(*at(page, "cv2"))
    print("\nclick point:", ms(lambda: deny.point(be, rx, ry)), "| point, OCR:", ms(lambda: deny.point(be, cx, cy)),
          "| ui_click:", ms(lambda: deny.element(be, server.find_window(TITLE), it)), "| Return, focus:", ms(lambda: deny.focus(be, "return")))
    for on in (True, False, True, False):
        monkeypatch.setattr(server, "DENY", deny if on else D.DenyButtons({}))
        print("click() whole,", "on:" if on else "off:", ms(lambda: server.click(x, y)))
    page.js("document.body.insertAdjacentHTML('beforeend', '<ul>' + '<li>строка <a href=#>ссылка</a></li>'.repeat(3000) + '</ul>')")
    print("page with 3000 more rows: point", ms(lambda: deny.point(be, rx, ry), 5), "| Return", ms(lambda: deny.focus(be, "return"), 3))
    page.js("$('one').focus()")
    other = D.DenyButtons({"DESKTOP_DENY_BUTTONS": "Нет такой"})
    print("the same page, Enter in a single-line field, no such button (the whole page is read):", ms(lambda: other.focus(be, "return"), 3))
    page.js("document.querySelector('ul').remove()")
