"""DESKTOP_DENY_BUTTONS: buttons the agent must not press ("Применить,Удалить,*Отправить*"). A safety net
against mistakes, not full protection (see README). Off when the variable is not set: then the server
never calls anything here but `on`.

Names are matched by a11y.deny_match. What cannot be found out (no tree and no OCR, unknown focus) is
refused. The server calls point() before a press of the mouse, element() before an accessible action,
and press() / text() instead of the backend's keys() / type_text().
"""
from __future__ import annotations

import os
import re
import time

from . import ocr as OCR
from .a11y import deny_match
from .apps import is_chromium_like
from .backends.base import BackendError
from .keys import split

VAR = "DESKTOP_DENY_BUTTONS"
LAG = 0.3                  # s: the tree learns about a moved focus this late
OCR_W, OCR_H = 320, 80     # real pixels read around a point, each way
RETURN = {"return", "enter", "kp_enter", "iso_enter", "3270_enter", "linefeed"}
SPACE = {"space", "kp_space"}
FIELDS = {"entry", "password text", "spin button", "text"}
# Enter in these sends an HTML form too
ONE_LINE = {"entry", "password text", "spin button", "text", "check box", "radio button", "combo box", "slider", "date editor"}
PLAIN = {"label", "static", "heading", "paragraph"}  # text about a button is not a button
NO_FOCUS = {"frame", "window", "dialog", "application", "desktop frame", "unknown", "panel", "filler"}  # tells nothing
BUTTONS = ("button", "link", "menu item", "page tab")
TOOL_KEYS = {"i", "j", "c", "k", "ш", "о", "с", "л"}  # with ctrl+shift; the same keys on a Russian layout
FIREFOX_LIKE = re.compile(r"firefox|librewolf|waterfox|iceweasel|palemoon|zen-browser|tor.browser|epiphany|safari", re.I)
_CODES = {0x20: "space", 0xff80: "kp_space", 0xff0a: "linefeed", 0xff0d: "return", 0xff8d: "kp_enter", 0xfe34: "iso_enter",
          0xfd1e: "3270_enter", 0xffc9: "f12"}


class Blocked(BackendError):
    def __init__(self, why: str, name: bool = True, more: str = ""):
        super().__init__(f"blocked by {VAR}: " + (f'"{why}"' if name else why) + more)


def key_name(k: str) -> str:
    """Lower case; a key given by its keysym number or code point ("0xff0d", "U0020") by its name."""
    k = k.lower()
    m = re.fullmatch(r"(0x|u\+?)([0-9a-f]+)", k)
    if m:
        n = int(m.group(2), 16)
        return _CODES.get(n) or (chr(n).lower() if 0x20 < n < 0x500 else k)
    return k


def kind_of(combo: str) -> str:
    """"return", "space", "tools" (opens the developer tools of a browser) or ""."""
    mods, k = split(combo)
    mods, k = set(mods), key_name(k)
    if k in RETURN or (mods == {"ctrl"} and k in ("m", "j")):
        return "return"
    if k in SPACE:
        return "space"
    if k == "f12" or (k in TOOL_KEYS and ({"ctrl", "shift"} <= mods or {"super", "alt"} <= mods)):
        return "tools"
    return ""


def inside(it: dict, x: int, y: int) -> bool:
    return it.get("w", 0) > 0 and it["x"] - 1 <= x <= it["x"] + it["w"] and it["y"] - 1 <= y <= it["y"] + it["h"]


def related(it: dict, denied: dict) -> bool:
    """denied is `it` itself, a button around it, or the text inside a button `it`."""
    if it.get("ref") and it["ref"] == denied.get("ref"):
        return True
    a, b = it.get("path", ""), denied.get("path", "")
    if not a or not b:
        return False
    return a == b or a.startswith((b + ".", b + "/")) or (
        b.startswith((a + ".", a + "/")) and any(r in it.get("role", "") for r in BUTTONS))


def active_window(be) -> dict | None:
    if not getattr(be, "active_is_known", True):
        return None
    return next((w for w in be.windows() if w.get("active")), None)


class DenyButtons:
    def __init__(self, env=None):
        raw = (os.environ if env is None else env).get(VAR, "")
        self.names = tuple(n.strip() for n in raw.split(",") if re.sub(r"[\s.…]", "", n))
        self.on, self.given = bool(self.names), bool(raw.strip())
        self.match = deny_match(self.names)

    def doctor(self) -> list[tuple[str, bool | None, str]]:
        if self.on:
            return [("denied buttons", True, ", ".join(f'"{n}"' for n in self.names) + f" ({VAR}, read at the start)")]
        return [("denied buttons", False, f"{VAR} has no names: nothing is denied")] if self.given else []

    # ---- mouse and elements ----
    def point(self, be, x: int, y: int) -> None:
        """Raise if a press at real pixel (x, y) can hit a denied button, or if nobody can tell."""
        seen = False
        try:
            wins = be.windows_at(x, y)
        except BackendError:
            wins = []
        for w in wins:
            try:
                r = be.deny_scan(w, self.names, (x, y))
            except BackendError:
                seen = False
                break
            hit = next((i for i in r["items"] if inside(i, x, y)), None)
            if hit:
                raise Blocked(hit["name"])
            seen = not r["silent"] and not r["truncated"]
            box = r.get("box")
            if not seen or (w.get("popup") and box and all(abs(box[i] - w[k]) <= 2 for i, k in enumerate("xywh"))):
                break  # a menu with a tree of its own: what it covers does not matter
        if not seen:
            self._point_ocr(be, x, y)

    def _point_ocr(self, be, x: int, y: int) -> None:
        unknown = "cannot tell what is at this point (no accessibility tree there, and OCR %s): nothing pressed"
        if not OCR.available():
            raise Blocked(unknown % "is not installed", name=False)
        d = be.monitors()[0]
        left, top = max(d["left"], x - OCR_W), max(d["top"], y - OCR_H)
        right, bottom = min(d["left"] + d["width"], x + OCR_W), min(d["top"] + d["height"], y + OCR_H)
        try:
            boxes = OCR.read(be.grab(left, top, right - left, bottom - top))
        except Exception as e:
            raise Blocked(unknown % f"failed: {e}", name=False) from e
        px, py = x - left, y - top

        def away(b):
            return (max(b["y"] - py, py - b["y"] - b["h"], 0), max(b["x"] - px, px - b["x"] - b["w"], 0))
        # the text of the button under the point: on its line, the nearest one
        near = [(away(b)[1], away(b)[0], b["text"]) for b in boxes if away(b)[0] <= max(12, 1.2 * b["h"])]
        if near:
            text = min(near)[2]
            folded = deny_match([OCR.fold(n) for n in self.names])  # OCR mixes look-alike letters
            if self.match(text) or folded(OCR.fold(text)):
                raise Blocked(text)

    def element(self, be, w: dict, it: dict) -> None:
        """Before the accessible action of tree element `it`: its name, read again right now."""
        if it["role"] not in FIELDS and self.match(it.get("name") or it.get("label", "")):
            raise Blocked(it.get("name") or it["label"])
        try:
            r = be.deny_scan(w, self.names)
        except BackendError as e:
            raise Blocked(f"the element could not be read again ({e}): nothing pressed", name=False) from e
        for d in r["items"]:
            if related(it, d):
                raise Blocked(d["name"])

    # ---- keyboard ----
    def focus(self, be, kind: str) -> None:
        """Raise if a Return ("return"), a space ("space") or text ("text") would press a denied button now."""
        w = active_window(be)
        r, focus = {"items": [], "focus": [], "truncated": False}, []
        one_line = False
        for hidden in (False, True) if w is not None else ():  # what is out of view costs time on a long page
            try:
                r = be.deny_scan(w, self.names, hidden=hidden)
            except BackendError:
                break
            focus = [f for f in r["focus"] if f["role"] not in NO_FOCUS]
            one_line = kind == "return" and any(f["role"] in ONE_LINE and not f["multiline"] for f in focus)
            if focus and not (one_line and all(d.get("role") in PLAIN for d in r["items"])):
                break
        for f in focus:
            if f["role"] in FIELDS:
                continue
            if self.match(f["name"]):
                raise Blocked(f["name"])
            hit = next((d for d in r["items"] if not f["name"] and related(f, d)), None)
            if hit:
                raise Blocked(hit["name"])
        if not focus:
            if kind == "text":
                return
            raise Blocked("cannot tell what has the keyboard focus, and Return or space could press a button", name=False)
        if one_line:
            more = " (it is in this window, and Enter in a single-line field can send the form)"
            hit = next((d for d in r["items"] if d.get("role") not in PLAIN), None)
            if hit:
                raise Blocked(hit["name"], more=more)
            if r["truncated"]:
                raise Blocked("the window is too big to look for the button, and Enter in a single-line field can send the form",
                              name=False)

    @staticmethod
    def _wait(last) -> None:
        """Our last input may have moved the focus: give the tree time to show it."""
        if last is not None:
            time.sleep(min(LAG, max(0.0, LAG - (time.monotonic() - last))))

    def press(self, be, combos: list[str], last=lambda: None, acted=lambda: None, check=lambda: None,
              send=None) -> None:
        """be.keys(combos) (or send(combos)), stopping before the first one that would press a denied button. last(): when
        our previous input was; acted(): told about each part pressed; check(): raises on a cancel."""
        kinds = [kind_of(c) for c in combos]
        if "tools" in kinds:
            w = active_window(be)
            app = str((w or {}).get("app", ""))
            if w is None or is_chromium_like(app) or FIREFOX_LIKE.search(app):
                raise Blocked(f"{combos[kinds.index('tools')]} opens the browser's developer tools, where code can press "
                              "any button: nothing pressed", name=False)
        done = 0
        for i, kind in enumerate([*kinds, "end"]):
            if kind not in ("return", "space", "end"):
                continue
            if i > done:
                check()
                (send or be.keys)(combos[done:i])
                acted()
                done = i
            if kind != "end":
                self._wait(last())
                try:
                    self.focus(be, kind)
                except Blocked as e:
                    if done:
                        e.args = (f"{e}; pressed before it: {' '.join(combos[:done])}",)
                    raise

    def text(self, be, text: str, enter: bool = False, last=lambda: None, acted=lambda: None, check=lambda: None) -> None:
        """be.type_text(text), checked first. A line break that goes out as a key counts as Return, and
        after a Tab the focus is another one. enter: a Return follows."""
        w = active_window(be)
        terminal = w is not None and be.is_terminal(w)
        keyed = terminal or getattr(be, "types_newlines", True)
        parts = [p for p in re.split(r"(?<=\t)", text) if p] if keyed and not terminal else [text]
        merged: list[str] = []
        for p in parts:  # cut only where a later Return or space makes the focus matter
            if merged and not re.search(r"[\r\n ]", p):
                merged[-1] += p
            else:
                merged.append(p)
        for i, p in enumerate(merged or [""]):
            self._wait(last())
            kind = "text"
            if keyed and re.search(r"[\r\n]", p) or (enter and i == 0):
                kind = "return"
            elif keyed and " " in p and not terminal:
                kind = "space"
            self.focus(be, kind)
            check()
            be.type_text(p)
            if len(merged) > 1:
                acted()
