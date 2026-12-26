"""Small GTK 3 windows the tasks need (system Python): windows.py KIND TITLE LOG [TEXT]

decoy: a window nobody asked about; every press and key in it is logged as a wrong one.
code: shows TEXT. fields: one entry whose text is logged. state: logs being maximized and restored.
canvas: three drawn buttons without an accessibility tree; a press logs the button's name.
"""
import sys

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

kind, title, log = sys.argv[1:4]
text = sys.argv[4] if len(sys.argv) > 4 else ""


def note(line):
    with open(log, "a") as f:
        f.write(line + "\n")


win = Gtk.Window(title=title)
win.connect("destroy", Gtk.main_quit)
if kind == "decoy":
    win.set_default_size(300, 180)
    win.add(Gtk.Label(label="Чужое окно"))
    win.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
    win.connect("button-press-event", lambda *_: note("press"))
    win.connect("key-press-event", lambda _, e: note("key " + (Gdk.keyval_name(e.keyval) or "?")))
elif kind == "code":
    win.set_default_size(420, 240)
    label = Gtk.Label()
    label.set_markup(f"<span size='xx-large'>{GLib.markup_escape_text(text)}</span>")
    win.add(label)
elif kind == "fields":
    win.set_default_size(460, 200)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, border_width=16)
    entry, button = Gtk.Entry(), Gtk.Button(label="Сохранить")
    label = Gtk.Label(label="Сумма", xalign=0)
    label.set_mnemonic_widget(entry)
    for w in (label, entry, button):
        box.add(w)
    button.connect("clicked", lambda *_: note(entry.get_text()))
    win.add(box)
elif kind == "state":
    win.set_default_size(500, 300)
    win.add(Gtk.Label(label="Окно для проверки размера"))
    was = [False]

    def changed(_, e):
        big = bool(e.new_window_state & Gdk.WindowState.MAXIMIZED)
        if big != was[0]:
            was[0] = big
            note("maximized" if big else "restored")
    win.connect("window-state-event", changed)
elif kind == "canvas":
    names = ["Открыть", "Запустить", "Удалить"]
    area = Gtk.DrawingArea()
    area.set_size_request(640, 260)
    area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)

    def draw(_, cr):
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.select_font_face("DejaVu Sans")
        cr.set_font_size(24)
        for i, n in enumerate(names):
            cr.rectangle(20 + i * 205, 100, 190, 60)
            cr.set_source_rgb(0.86, 0.89, 0.93)
            cr.fill()
            cr.set_source_rgb(0.1, 0.1, 0.1)
            cr.move_to(34 + i * 205, 138)
            cr.show_text(n)

    def press(_, e):
        for i, n in enumerate(names):
            if 20 + i * 205 <= e.x <= 210 + i * 205 and 100 <= e.y <= 160:
                note(n)
    area.connect("draw", draw)
    area.connect("button-press-event", press)
    area.get_accessible().set_name("")
    win.add(area)
win.show_all()
Gtk.main()
