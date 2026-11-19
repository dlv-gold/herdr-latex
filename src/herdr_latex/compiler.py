"""Bounded latexmk builds with process-group cancellation and a last good PDF."""

import asyncio
import os
import shutil
import signal
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass
class BuildResult:
    success: bool
    log: str
    pdf: Path | None
    seconds: float


async def stop_process(process):
    if process.returncode is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        await asyncio.wait_for(process.wait(), 2)
    except TimeoutError:
        os.killpg(process.pid, signal.SIGKILL)
        await process.wait()
    except ProcessLookupError:
        await process.wait()


async def compile_tex(path: Path, engine: str = "pdflatex", timeout: float = 120) -> BuildResult:
    start = time.monotonic()
    if engine not in {"pdflatex", "xelatex", "lualatex"}:
        raise ValueError(f"Unsupported TeX engine: {engine}")
    if not shutil.which("latexmk"):
        return BuildResult(
            False, "latexmk is missing. Install latexmk and a TeX distribution.", None, 0
        )
    build = path.parent / ".herdr-latex" / path.stem / "work"
    build.mkdir(parents=True, exist_ok=True)
    produced = build / f"{path.stem}.pdf"
    mapping = build / f"{path.stem}.synctex.gz"
    flag = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}[engine]
    command = [
        "latexmk",
        "-norc",
        flag,
        "-interaction=nonstopmode",
        "-halt-on-error",
        "-file-line-error",
        "-no-shell-escape",
        "-recorder",
        "-synctex=1",
        # latexmk can consider pre-SyncTeX builds up to date after flags change.
        *(["-g"] if produced.exists() and not mapping.exists() else []),
        f"-outdir={build}",
        f"./{path.name}",
    ]
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=path.parent,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )
    output = bytearray()

    async def collect():
        while chunk := await process.stdout.read(8192):
            output.extend(chunk)
            if len(output) > 120_000:
                del output[:-120_000]
        return await process.wait()

    try:
        code = await asyncio.wait_for(collect(), timeout)
    except TimeoutError:
        await stop_process(process)
        return BuildResult(
            False,
            output.decode(errors="replace") + "\nBuild timed out.",
            None,
            time.monotonic() - start,
        )
    except asyncio.CancelledError:
        await stop_process(process)
        raise
    log = output.decode(errors="replace")
    success = code == 0 and produced.is_file()
    pdf = None
    if success:
        pdf = build.parent / "preview.pdf"
        staging = build.parent / "preview.tmp"
        shutil.copyfile(produced, staging)
        preview_map = pdf.with_suffix(".synctex.gz")
        if mapping.is_file():
            staged_map = build.parent / "preview.synctex.tmp"
            shutil.copyfile(mapping, staged_map)
            staged_map.replace(preview_map)
        else:
            preview_map.unlink(missing_ok=True)
        staging.replace(pdf)
    return BuildResult(success, log, pdf, time.monotonic() - start)
