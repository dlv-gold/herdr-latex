"""Disk snapshots and explicit conflict handling for human/agent editing."""

import os
import tempfile
import time
from pathlib import Path


class ConflictError(ValueError):
    pass


STARTER_TEX = r"""\documentclass[11pt]{article}
\usepackage{amsmath}
\title{Untitled}
\author{}
\date{\today}

\begin{document}
\maketitle

\section{Introduction}
Start writing here.

\end{document}
"""


def create_file(path: Path) -> Path:
    path = path.expanduser()
    if not path.suffix:
        path = path.with_suffix(".tex")
    if path.suffix.lower() != ".tex":
        raise ValueError("Choose a .tex filename")
    # Keep the filename intact so exclusive creation also refuses dangling symlinks.
    path = path.parent.resolve() / path.name
    try:
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(STARTER_TEX)
    except FileExistsError as exc:
        raise ValueError(f"File already exists: {path}. Choose another name.") from exc
    return path


def checked_file(path: Path) -> Path:
    path = path.expanduser().resolve()
    if path.suffix.lower() != ".tex":
        raise ValueError("Choose a .tex file")
    if not path.is_file():
        raise ValueError(f"TeX file not found: {path}")
    return path


class Document:
    def __init__(self, path: Path):
        self.path = checked_file(path)
        self.snapshot = b""
        self.text = ""
        self.reload()

    def reload(self) -> str:
        snapshot = self.path.read_bytes()
        text = snapshot.decode("utf-8")
        self.newline = "\r\n" if b"\r\n" in snapshot else "\n"
        self.text = text.replace("\r\n", "\n")
        self.snapshot = snapshot
        return self.text

    def changed_on_disk(self) -> bool:
        return self.path.read_bytes() != self.snapshot

    def save(self, text: str, *, overwrite: bool = False) -> Path | None:
        disk = self.path.read_bytes()
        backup = None
        if disk != self.snapshot:
            if not overwrite:
                raise ConflictError("File changed on disk. Reload it or explicitly overwrite.")
            backups = self.path.parent / ".herdr-latex" / "backups"
            backups.mkdir(parents=True, exist_ok=True)
            backup = backups / f"{self.path.name}.{time.time_ns()}.bak"
            backup.write_bytes(disk)
        payload = text.replace("\n", self.newline).encode("utf-8")
        fd, name = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.chmod(self.path.stat().st_mode & 0o777)
            # Check again after preparing the new file, before the atomic replacement.
            if self.path.read_bytes() != disk:
                raise ConflictError("File changed again while saving. Retry after reviewing it.")
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)
        self.snapshot, self.text = payload, text
        return backup
