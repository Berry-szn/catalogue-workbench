"""Writes that survive the machine falling over.

A file is written under a temporary name, forced to disk, then swapped into place, so after a
crash it is either the old complete version or the new complete version, never half of one. A
line appended to a record of finished work is forced to disk before the work counts as done.
"""

import os


def _fsync_dir(folder):
    try:
        fd = os.open(folder, os.O_RDONLY)
    except (OSError, AttributeError):
        return                                  # Windows cannot open a folder this way; NTFS journals the rename
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def write_text(path, text, encoding="utf-8", newline=None):
    path = os.fspath(path)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding=encoding, newline=newline) as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    _fsync_dir(os.path.dirname(path) or ".")


def to_csv(df, path, **kw):
    path = os.fspath(path)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding=kw.pop("encoding", "utf-8"), newline="") as fh:
        df.to_csv(fh, **kw)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def append_line(path, line):
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(line if line.endswith("\n") else line + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def fsync_file(fh):
    fh.flush()
    os.fsync(fh.fileno())
