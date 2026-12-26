"""Rotation where an open file cannot be renamed, as on Windows."""
from __future__ import annotations

import os

from desktop_control import journal


def test_the_log_is_closed_before_it_is_renamed(tmp_path, monkeypatch):
    log = journal.Journal({"DESKTOP_AUDIT_LOG": str(tmp_path / "log.jsonl"), "DESKTOP_AUDIT_MAX_MB": "0.0001"})
    is_open, real_open, real_close, real_replace = set(), os.open, os.close, os.replace

    def opened(*a, **kw):
        fd = real_open(*a, **kw)
        is_open.add(fd)
        return fd

    def closed(fd):
        is_open.discard(fd)
        real_close(fd)

    def replace(a, b):
        if is_open:
            raise PermissionError(13, "used by another process")
        real_replace(a, b)
    monkeypatch.setattr(journal, "fcntl", None)
    monkeypatch.setattr(os, "open", opened)
    monkeypatch.setattr(os, "close", closed)
    monkeypatch.setattr(os, "replace", replace)
    for i in range(6):
        log.write({"n": i, "pad": "x" * 60})
    assert log.lost == 0 and (tmp_path / "log.jsonl.1").exists()
