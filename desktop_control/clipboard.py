"""Reading the clipboard as text for the `clipboard` tool: which type to take and what is refused."""
from __future__ import annotations

from .backends.base import SECRET_HINT, BackendError

MAX_READ = 20_000            # characters of a reply
MAX_WRITE = 1024 * 1024      # bytes of UTF-8
TEXT_TYPES = ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "STRING")
NOT_CONTENT = {"TARGETS", "TIMESTAMP", "MULTIPLE", "SAVE_TARGETS", "DELETE"}


def check(action: str, text: str | None) -> None:
    if action not in ("read", "write"):
        raise BackendError(f"action: read or write, not {action!r}")
    if action == "read" and text is not None:
        raise BackendError("give text only for write")
    if action == "write" and text is None:
        raise BackendError('give text for write ("" clears the clipboard)')
    if text and len(text.encode("utf-8", "replace")) > MAX_WRITE:
        raise BackendError("the text is over 1 MB: nothing was copied")


def read(types, get) -> str | None:
    """The text on the clipboard, None if it is empty. types(): the offered types; get(type): its bytes. The
    types are asked again afterwards: a password manager may have copied while the text was on its way."""
    def offered() -> list[str]:
        there = types()
        if SECRET_HINT in there:
            raise BackendError("the clipboard content is marked as a secret by a password manager: it was not read")
        return there
    there = offered()
    kind = next((t for t in TEXT_TYPES if t in there), None)
    if kind is None:
        other = [t for t in there if t not in NOT_CONTENT]
        if not other:
            return None
        raise BackendError(f"the clipboard holds no text, only {', '.join(other[:5])}")
    data = get(kind)
    offered()
    return data.decode("latin-1" if kind == "STRING" else "utf-8", "replace") or None


def shown(text: str | None) -> str:
    if text is None:
        return "the clipboard is empty"
    n = len(text)
    size = f"{n} characters" if n <= MAX_READ else f"the first {MAX_READ} of {n} characters"
    return f"clipboard text, {size}:\n{text[:MAX_READ]}"
