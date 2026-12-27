"""App classification shared by all backends."""
from __future__ import annotations

import os
import re
import shlex

from .desktop_entry import desktop_program

TERMINALS = (
    "gnome-terminal", "terminal", "kitty", "alacritty", "konsole", "tilix", "terminator",
    "wezterm", "ptyxis", "ghostty", "tabby", "guake", "yakuake", "foot", "st-256color",
    "cosmicterm", "cosmic-term", "com.system76.cosmicterm",
)
LEGACY_TERMINALS = ("xterm", "urxvt", "rxvt")  # no ctrl+shift+v: paste PRIMARY with shift+Insert
_SUFFIX = re.compile(r"-(stable|beta|unstable|dev|browser|bin)$")


def paste_combo_for(app: str) -> str | None:
    """Paste shortcut for a terminal app name/id (case-insensitive), else None."""
    low = (app or "").casefold()
    if any(t in low for t in LEGACY_TERMINALS):
        return "shift+Insert"
    if any(t in low for t in TERMINALS) or low.endswith(("ptyxis", "console")):
        return "ctrl+shift+v"
    return None


def list_procs() -> list[tuple[str, str]]:
    """(comm, argv[0]) of running processes on Linux from /proc; [] on failure or other OS."""
    out: list[tuple[str, str]] = []
    try:
        names = os.listdir("/proc")
    except OSError:
        return out
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/comm", encoding="utf-8", errors="replace") as f:
                comm = f.read().strip()
            with open(f"/proc/{name}/cmdline", "rb") as f:
                raw = f.read()
            argv0 = raw.split(b"\0", 1)[0].decode("utf-8", errors="replace") if raw else ""
        except OSError:
            continue
        out.append((comm, argv0))
    return out


def chromium_running(program: str, procs: list[tuple[str, str]]) -> bool:
    """Is this Chromium-like program already running? Wrappers name the real binary differently
    (google-chrome-stable -> chrome, brave-browser -> brave), so compare the stripped names."""
    base = os.path.basename(program).lower()
    names = {base}
    while _SUFFIX.search(base):
        base = _SUFFIX.sub("", base)
        names.add(base)
    if base.startswith("google-"):
        names.add(base[len("google-"):])
    names.discard("")
    return any(comm.lower()[:15] in {n[:15] for n in names} or os.path.basename(a0).lower() in names
               for comm, a0 in procs)

# Program basenames / ids of Chromium and Electron apps: they expose web content to the
# accessibility API only when started with --force-renderer-accessibility. Matched only as a
# WHOLE basename (or one part of a reverse-DNS id), so short common words like "arc", "zoom",
# "code" or "cursor" never match inside other names.
CHROMIUM_LIKE = frozenset({
    "chrome", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave",
    "brave-browser", "msedge", "microsoft-edge", "microsoft-edge-stable", "vivaldi", "vivaldi-stable",
    "opera", "yandex", "yandex-browser", "arc", "electron", "code", "code-insiders", "code-oss", "vscode",
    "codium", "vscodium", "cursor", "windsurf", "slack", "discord", "obsidian", "notion", "teams",
    "ms-teams", "teams-for-linux", "spotify", "figma", "figma-linux", "postman", "signal", "signal-desktop",
    "element", "element-desktop", "whatsapp", "1password", "bitwarden", "github-desktop", "mattermost",
    "mattermost-desktop", "zoom",
})
# Distinctive product words: matched as a whole whitespace-separated word of an app name
# ("Google Chrome", "Brave Browser") or a dash-separated part of the basename
# ("google-chrome-beta", "whatsapp-for-linux"). Only words that are not ordinary English.
PRODUCT_WORDS = frozenset({
    "chrome", "chromium", "brave", "vivaldi", "electron", "slack", "discord", "obsidian", "notion",
    "spotify", "postman", "vscode", "vscodium", "codium", "windsurf", "figma", "whatsapp", "1password",
    "bitwarden", "mattermost", "msedge",
})
PHRASES = ("visual studio code", "google chrome", "microsoft edge", "microsoft teams", "yandex browser")
_EXT = re.compile(r"\.(exe|app|desktop|appimage)$")
_UNQUOTED_EXE = re.compile(r"^[^\"']*?\.(?:exe|app)(?=\s|$)", re.IGNORECASE)


def _argv(s: str) -> list[str]:
    """Split without eating Windows backslashes; quoted paths with spaces stay whole."""
    m = _UNQUOTED_EXE.match(s)
    if m and " " in m.group(0):  # C:\Program Files\App\app.exe --x (unquoted path with spaces)
        return [m.group(0), *s[m.end():].split()]
    try:
        parts = shlex.split(s, posix=False)
    except ValueError:
        parts = s.split()
    return [p[1:-1] if len(p) >= 2 and p[0] == p[-1] and p[0] in "\"'" else p for p in parts]


def is_chromium_like(name_or_exec: str) -> bool:
    """True if a program path, command line, .desktop id, bundle id or app name ("Google Chrome")
    names a Chromium/Electron app. Never pass a window TITLE: titles are free text ("bash —
    ~/cursor-fix", "notes about slack.md") and would give false positives.

    The program (past env/sh -c/flatpak run wrappers) matches by its whole basename or a reverse-DNS
    part (com.visualstudio.code -> code); distinctive product words also match as whole words."""
    s = (name_or_exec or "").strip()
    if not s:
        return False
    argv = _argv(s)
    if not argv:
        return False
    prog = desktop_program(argv) or argv[0]
    base = _EXT.sub("", re.split(r"[\\/]", prog)[-1].lower())
    # teams_for_linux; only as a whole name: "obsidian_notes.md" is not Obsidian
    if base.replace("_", "-") in CHROMIUM_LIKE or set(base.split(".")) & CHROMIUM_LIKE:
        return True
    if set(re.split(r"[-\s]+", base)) & PRODUCT_WORDS or base in PHRASES:  # "Google Chrome.app"
        return True
    if prog != argv[0] or any(a.startswith("-") or "/" in a or "\\" in a for a in argv):
        return False  # a command line: only its program counts, not words in its arguments
    low = s.lower()  # an app name: "Google Chrome", "Visual Studio Code"
    return any(p in low for p in PHRASES) or bool(set(low.split()) & PRODUCT_WORDS)
