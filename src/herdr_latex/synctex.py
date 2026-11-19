"""Query the SyncTeX map retained with the displayed PDF."""

import math
import os
import subprocess
from pathlib import Path


def _query(pdf, directory, *arguments):
    if not pdf.with_suffix(".synctex.gz").is_file():
        raise ValueError("No SyncTeX map for this PDF. Compile with F5.")
    # SyncTeX otherwise honors these variables by launching an external application.
    env = {k: v for k, v in os.environ.items() if k not in {"SYNCTEX_EDITOR", "SYNCTEX_VIEWER"}}
    try:
        result = subprocess.run(
            ["synctex", *arguments], cwd=directory, env=env, capture_output=True, timeout=5
        )
    except FileNotFoundError as exc:
        raise ValueError("Install the synctex command from your TeX distribution.") from exc
    output = os.fsdecode(result.stdout)
    records = output.partition("SyncTeX result begin")[2].partition("SyncTeX result end")[0]
    fields = {}
    for line in records.splitlines():
        key, sep, value = line.partition(":")
        if sep and key in fields:
            break  # The first match is the command's preferred location.
        if sep:
            fields[key] = value
    if result.returncode or not fields:
        raise ValueError("SyncTeX found no matching location in the last successful build.")
    return fields


def pdf_location(pdf: Path, directory: Path, source: Path, line: int, column: int):
    fields = _query(pdf, directory, "view", "-i", f"{line}:{column}:{source}", "-o", str(pdf))
    try:
        page = int(fields["Page"])
        x, y = float(fields["x"]), float(fields["y"])
        if page >= 1 and math.isfinite(x) and math.isfinite(y):
            return page, x, y
    except (KeyError, ValueError):
        pass
    raise ValueError("SyncTeX returned an invalid PDF location.")


def source_location(pdf: Path, directory: Path, page: int, x: float, y: float):
    fields = _query(pdf, directory, "edit", "-o", f"{page}:{x:.4f}:{y:.4f}:{pdf}")
    try:
        line = int(fields["Line"])
        if line >= 1 and fields["Input"]:
            return (
                (directory / fields["Input"]).resolve(),
                line,
                max(1, int(fields.get("Column", -1))),
            )
    except (KeyError, ValueError):
        pass
    raise ValueError("SyncTeX returned an invalid source location.")
