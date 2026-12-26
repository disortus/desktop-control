"""3.4: DESKTOP_DENY_BUTTONS, the buttons the agent must not press. Defaults: off, and then nothing is read."""
import pytest
from conftest import FakeBackend

import desktop_control.server as server
from desktop_control import a11y
from desktop_control import deny_buttons as D
from desktop_control.backends.base import BackendError

NO = 'blocked by DESKTOP_DENY_BUTTONS: "Применить"'
ACTIONS = ("a11y_act", "a11y_set_text", "click", "button", "keys", "type_text")


def element(n, role, name, y, **kw):
    return {"path": f"0.{n}", "role": role, "name": name, "states": [], "x": 100, "y": y, "w": 200, "h": 40, "ref": f"/r/{n}", **kw}


class Web(FakeBackend):
    """A window with a denied button, a harmless one, one that only contains the name, and a field.
    focus: the focused element (None = the tree does not tell); order: what Tab goes through."""

    def __init__(self):
        super().__init__()
        self.items = [element(1, "push button", "Применить", 100), element(2, "push button", "Отмена", 200),
                      element(3, "push button", "Применить фильтр", 300), element(4, "entry", "Тема", 400)]
        self.focus_at, self.multiline = 3, False
        self.silent, self.error, self.scans, self.truncated = False, "", 0, False

    def deny_scan(self, window, names, point=None, hidden=False):
        self.scans += 1
        if self.error:
            raise BackendError(self.error)
        ok = a11y.deny_match(names)
        f = [] if self.focus_at is None else [self.items[self.focus_at]]
        return {"items": [dict(i) for i in self.items if ok(i["name"])], "silent": self.silent, "truncated": self.truncated,
                "focus": [{"role": i["role"], "name": i["name"], "multiline": self.multiline, "path": i["path"]} for i in f]}

    def a11y_tree(self, window, query="", role=""):
        r = super().a11y_tree(window, query, role)
        return {**r, "total": len(r["items"])}

    def keys(self, combos):
        super().keys(combos)
        for c in combos:
            if c == "Tab":
                self.focus_at = (self.focus_at + 1) % len(self.items)

    def did(self):
        return [c for c in self.calls if c[0] in ACTIONS]


@pytest.fixture
def web(fake, monkeypatch):
    b = Web()
    monkeypatch.setattr(server, "DENY", D.DenyButtons({"DESKTOP_DENY_BUTTONS": "Применить, Удалить"}))
    monkeypatch.setattr(server.OCR, "available", lambda: False)
    server.set_backend(b)
    return b


def blocked(fn, *a, why=NO, **kw):
    with pytest.raises(BackendError) as e:
        fn(*a, **kw)
    assert str(e.value).startswith(why), e.value
    return str(e.value)


# ---- names ----

@pytest.mark.parametrize("name", ["Применить", "применить", "  ПРИМЕНИТЬ ", "Применить…", "Применить...", "Применить ...",
                                  "При\u00adменить", "Применить\u00a0", "\u200bПрименить"])
def test_the_whole_name_without_case_spaces_and_ellipsis(name):
    assert a11y.deny_match(["Применить"])(name)


@pytest.mark.parametrize("rule,name,hit", [
    ("Применить", "Применить фильтр", False), ("Применить", "Не применить", False), ("Применить", "", False),
    ("*Применить*", "Применить фильтр", True), ("*Применить*", "Не  применить", True), ("Применить*", "Не применить", False),
    ("*применить", "Не применить", True), ("Удалить всё", "удалить   ВСЁ…", True), ("a.c", "abc", False), ("a[bc]", "ab", False)])
def test_patterns(rule, name, hit):
    assert a11y.deny_match([rule])(name) is hit


def test_the_list_is_read_once_and_shown_by_doctor(web):
    assert '"Применить", "Удалить"' in server.doctor()
    empty = D.DenyButtons({"DESKTOP_DENY_BUTTONS": " , ,"})
    assert not empty.on and empty.doctor()[0][1] is False
    off = D.DenyButtons({})
    assert not off.on and off.doctor() == []


def test_off_nothing_is_read(web, monkeypatch):
    monkeypatch.setattr(server, "DENY", D.DenyButtons({}))
    server.click(100, 60)
    server.key("Return space F12")
    server.type_text("a\nb", enter=True)
    server.drag(100, 60, 300, 300)
    assert web.scans == 0 and ("click", 200, 120, "left", 1, []) in web.did()


# ---- mouse ----  (a screenshot pixel is two real ones)

@pytest.mark.parametrize("kw", [{}, {"clicks": 2}, {"button": "right"}, {"button": "middle"}, {"modifiers": "ctrl"}])
def test_click_on_the_button(web, kw):
    assert blocked(server.click, 100, 60, **kw) == NO
    assert web.did() == []


def test_click_next_to_it_works(web):
    server.click(100, 110)
    server.click(100, 160)
    assert len(web.did()) == 2


def test_a_menu_hides_what_is_under_it_only_with_a_tree_of_its_own(web, monkeypatch):
    menu = {**web.wins[0], "id": "0x9", "x": 90, "y": 90, "w": 300, "h": 100, "popup": True}
    web.windows_at = lambda x, y: [menu, web.wins[0]]
    scan = web.deny_scan
    box = [90, 90, 300, 100]
    web.deny_scan = lambda w, *a, **kw: {**scan(w, *a, **kw), **({"items": [], "box": box} if w["id"] == "0x9" else {})}
    server.click(100, 60)
    box[2] = 1000  # the reader took another window for the menu
    blocked(server.click, 100, 60)
    assert len(web.did()) == 1


def test_drag_from_or_to_the_button(web):
    blocked(server.drag, 100, 60, 105, 62)
    blocked(server.drag, 100, 60, 300, 300)
    blocked(server.drag, 300, 300, 100, 60)
    assert web.did() == []
    server.drag(100, 110, 100, 160)
    assert web.did()


def ocr(monkeypatch, *boxes):
    monkeypatch.setattr(server.OCR, "available", lambda: True)
    monkeypatch.setattr(server.OCR, "read", lambda img: [dict(zip(("text", "x", "y", "w", "h"), b), score=0.9) for b in boxes])


@pytest.mark.parametrize("broken", ["error", "silent"])
def test_no_tree_ocr_decides(web, monkeypatch, broken):
    web.error, web.silent = ("no tree", False) if broken == "error" else ("", True)
    web.items, web.focus_at = [], None
    left, top = 1000 - D.OCR_W, 600 - D.OCR_H
    ocr(monkeypatch, ("Применить", 1000 - left - 40, 600 - top - 10, 80, 20))
    assert blocked(server.click, 500, 300) == NO
    ocr(monkeypatch, ("Применить", 1000 - left + 60, 600 - top - 10, 80, 20), ("Отмена", 1000 - left - 40, 600 - top - 10, 80, 20))
    server.click(500, 300)  # the nearest text is another button
    ocr(monkeypatch, ("Применить фильтр", 1000 - left - 40, 600 - top - 10, 120, 20))
    server.click(500, 300)
    assert len(web.did()) == 2


def test_no_tree_and_no_ocr_refuses(web, monkeypatch):
    web.error = "no tree"
    blocked(server.click, 500, 500, why="blocked by DESKTOP_DENY_BUTTONS: ")
    monkeypatch.setattr(server.OCR, "available", lambda: True)
    monkeypatch.setattr(server.OCR, "read", lambda img: 1 / 0)
    blocked(server.click, 500, 500, why="blocked by DESKTOP_DENY_BUTTONS: ")
    blocked(server.drag, 500, 500, 600, 600, why="blocked by DESKTOP_DENY_BUTTONS: ")
    assert web.did() == []


# ---- elements ----

def test_ui_click(web):
    assert blocked(server.ui_click, query="Применить", role="push button", why="") == NO
    web.items[0]["name"] = "Применить…"
    blocked(server.ui_click, query="Применить…", why="blocked by")
    blocked(server.ui_click, query="Применить…", clicks=2, why="blocked by")
    assert web.did() == []
    server.ui_click(query="Отмена")
    server.ui_click(query="Применить фильтр")
    assert [c[0] for c in web.did()] == ["a11y_act", "a11y_act"]


def test_ui_click_reads_the_name_again_by_ref(web):
    server.ui_find("Отмена")
    web.items[1]["name"] = "Применить"
    assert blocked(server.ui_click, 1) == NO
    assert web.did() == []


def test_ui_click_inside_the_button_and_on_a_nameless_one_around_it(web):
    web.items.append(element(9, "icon", "значок", 900, path="0.1.0"))
    assert blocked(server.ui_click, query="значок") == NO
    web.items.append(element(10, "push button", "", 900, path="0.10", label="кнопка"))
    web.items.append(element(11, "label", "Удалить", 900, path="0.10.0"))
    server.ui_find()
    blocked(server.ui_click, 6, why='blocked by DESKTOP_DENY_BUTTONS: "Удалить"')
    assert web.did() == []


def test_ui_click_on_ocr_text(web, monkeypatch):
    web.error = "no tree"
    ocr(monkeypatch, ("Применить", 100, 100, 200, 40), ("Отмена", 100, 200, 200, 40))
    server.find_text()
    assert blocked(server.ui_click, 1) == NO
    assert web.did() == []


# ---- keys ----

RETURNS = ["Return", "Enter", "enter", "KP_Enter", "ISO_Enter", "ctrl+Return", "ctrl+KP_Enter", "shift+Return", "alt+Enter",
           "ctrl+m", "ctrl+j", "ctrl+M", "0xff0d", "0xff8d", "Linefeed"]


@pytest.mark.parametrize("combo", [*RETURNS, "space", "shift+space", "KP_Space", "0x20", "U0020"])
def test_key_on_the_focused_button(web, combo):
    web.focus_at = 0
    assert blocked(server.key, combo) == NO
    web.focus_at = None
    blocked(server.key, combo, why="blocked by DESKTOP_DENY_BUTTONS: ")
    assert web.did() == []
    web.focus_at = 1
    server.key(combo)
    assert len(web.did()) == 1


def test_tab_and_space_in_one_call(web):
    web.focus_at = 2
    out = blocked(server.key, "Tab Tab space")
    assert "Tab Tab" in out and [c for c in web.did()] == [("keys", ["Tab", "Tab"])]
    web.calls.clear()
    web.focus_at = 3
    blocked(server.key, "Tab space", repeat=3)
    assert web.did() == [("keys", ["Tab"])]


@pytest.mark.parametrize("combo", RETURNS)
def test_return_in_a_single_line_field_of_a_window_with_the_button(web, combo):
    blocked(server.key, combo)
    web.multiline = True
    server.key(combo)
    web.multiline, web.items[0]["name"] = False, "Готово"
    server.key(combo)
    web.truncated = True  # not the whole window was read
    blocked(server.key, combo, why="blocked by DESKTOP_DENY_BUTTONS: ")
    assert len(web.did()) == 2


def test_space_in_a_field_and_other_keys_work(web):
    server.key("space")
    web.focus_at = None
    server.key("Tab Escape ctrl+a", repeat=1) if web.focus_at is not None else server.key("Escape ctrl+a")
    assert len(web.did()) == 2


@pytest.mark.parametrize("app,combo,no", [
    ("google-chrome.Google-chrome", "F12", True), ("Navigator.firefox", "ctrl+shift+K", True), ("firefox", "shift+ctrl+i", True),
    ("chromium", "ctrl+shift+J", True), ("firefox", "ctrl+shift+c", True), ("firefox", "ctrl+shift+ш", True),
    ("firefox", "ctrl+shift+t", False), ("firefox", "ctrl+c", False), ("gedit", "F12", False), ("gedit", "ctrl+shift+c", False)])
def test_developer_tools(web, app, combo, no):
    web.wins[0]["app"] = app
    if no:
        blocked(server.key, "Escape " + combo, why="blocked by DESKTOP_DENY_BUTTONS: ")
        assert web.did() == []
    else:
        server.key(combo)


# ---- text ----

@pytest.mark.parametrize("text", ["\n", "a\nb", "a\r\nb", "a\rb", "конец\n"])
def test_a_line_break_is_a_return(web, text):
    blocked(server.type_text, text)
    web.focus_at = None
    blocked(server.type_text, text, why="blocked by DESKTOP_DENY_BUTTONS: ")
    assert web.did() == []
    web.focus_at, web.multiline = 3, True
    server.type_text(text)
    assert web.did() == [("type_text", text)]


def test_a_pasted_line_break_is_not_a_key(web):
    web.types_newlines = False  # X11 pastes the text whole
    server.type_text("a\nb")
    web.wins[0].update(app="xterm")
    web.is_terminal = lambda w: True  # there the last line break is a Return
    blocked(server.type_text, "ls\n")
    assert web.did() == [("type_text", "a\nb")]


def test_text_on_the_button_and_text_that_tabs_to_it(web):
    web.focus_at = 0
    blocked(server.type_text, "a b")
    assert web.did() == []
    web.focus_at = 3

    def typed(text):
        web.calls.append(("type_text", text))
        web.focus_at = (web.focus_at + text.count("\t")) % 4
    web.type_text = typed
    blocked(server.type_text, "a\tb c")
    assert web.did() == [("type_text", "a\t")]


def test_enter_true(web):
    blocked(server.type_text, "x", enter=True)
    blocked(server.type_text, "", html="<b>x</b>", enter=True)
    assert web.did() == []
    out = server.ui_set_text(query="Тема", text="x", enter=True)
    assert "Enter was NOT pressed" in out and NO in out and [c[0] for c in web.did()] == ["a11y_set_text"]
    web.items[0]["name"] = "Готово"
    assert "+ Enter" in server.ui_set_text(query="Тема", text="x", enter=True)
    server.type_text("x", enter=True)
    assert ("keys", ["Return"]) in web.did()


def test_the_keyboard_fallback_of_ui_set_text(web, monkeypatch):
    web.a11y_set_text = lambda w, it, text: {"error": "x", "code": "unsupported"}
    value = [""]
    web.a11y_field = lambda w, it=None: {"role": "entry", "name": "Тема", "path": "0.4", "ref": "/r/4", "states": ["focused", "editable"],
                                         "value": value[0], "rows": [], "secret": False, "multiline": False, "truncated": False}

    def typed(text):
        web.calls.append(("type_text", text))
        value[0] = text
    web.type_text = typed
    out = server.ui_set_text(query="Тема", text="x", enter=True)
    assert "the value matches" in out and "Enter was NOT pressed" in out and NO in out
    assert ("type_text", "x") in web.did() and ("keys", ["Return"]) not in web.did()
    web.calls.clear()
    web.focus_at = 0  # the page moved the focus to the button
    blocked(server.ui_set_text, query="Тема", text="y")
    assert not [c for c in web.did() if c[0] == "type_text"]


def test_inside_a_batch(web):
    for step in ({"tool": "ui_click", "query": "Применить", "role": "push button"}, {"tool": "click", "x": 100, "y": 60},
                 {"tool": "key", "combo": "Return"}, {"tool": "type_text", "text": "a\nb"}, {"tool": "drag", "x0": 100, "y0": 60, "x1": 1, "y1": 1}):
        out = server.batch([step, {"tool": "key", "combo": "Escape"}], look=False)
        assert NO in out and "remaining steps were skipped" in out
    assert web.did() == []


# ---- what the backends without a reader of their own do ----

def test_the_default_reader(fake):
    fake.items = [element(1, "push button", "Применить…", 100), element(2, "push button", "Применить фильтр", 200),
                  element(3, "entry", "Тема", 300, states=["focused"])]
    r = fake.deny_scan(fake.wins[0], ["Применить"], (150, 110))
    assert [i["path"] for i in r["items"]] == ["0.1"] and not r["silent"] and [f["name"] for f in r["focus"]] == ["Тема"]
    assert fake.deny_scan(fake.wins[0], ["Применить"], (1000, 700))["silent"]


def test_windows_under_a_point(fake):
    assert [w["id"] for w in fake.windows_at(10, 10)] == ["0x1"]
    fake.wins[1].update(x=0)
    assert [w["id"] for w in fake.windows_at(10, 10)] == ["0x1", "0x2"]  # the order is not known: all of them
    fake.covering = lambda w: []
    assert [w["id"] for w in fake.windows_at(10, 10)] == ["0x1"]
    fake.wins[0]["hidden"] = True
    assert [w["id"] for w in fake.windows_at(10, 10)] == ["0x2"]
