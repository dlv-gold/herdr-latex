"""Source-file polling without background watcher threads or build-output loops."""

import os
from pathlib import Path

IGNORED = {".herdr-latex", ".git", ".venv", "__pycache__", "node_modules"}
SUFFIXES = {".tex", ".bib", ".sty", ".cls", ".png", ".jpg", ".jpeg", ".pdf", ".eps", ".bst"}


def source_snapshot(directory: Path) -> dict:
    snapshot = {}
    pending = [directory]
    while pending:
        folder = pending.pop()
        try:
            entries = os.scandir(folder)
        except OSError:
            continue  # Match os.walk's handling of inaccessible/deleted directories.
        with entries:
            for entry in entries:
                try:
                    if entry.is_dir():
                        if entry.name not in IGNORED and not entry.is_symlink():
                            pending.append(entry.path)
                    else:
                        stem, _, suffix = entry.name.rpartition(".")
                        if stem and "." + suffix.lower() in SUFFIXES:
                            info = entry.stat()
                            snapshot[Path(entry.path)] = (
                                info.st_mtime_ns,
                                info.st_ctime_ns,
                                info.st_size,
                                info.st_ino,
                            )
                except FileNotFoundError:
                    pass  # An atomic save can replace a file during the scan.
    return snapshot


def inputs_changed(previous: dict, current: dict, root: Path) -> bool:
    """Root-buffer saves are handled explicitly; detect changes to other inputs."""
    return any(
        path != root and current.get(path) != info for path, info in previous.items()
    ) or any(path != root and path not in previous for path in current)
