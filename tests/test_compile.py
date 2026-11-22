import asyncio
import os
import shutil
from pathlib import Path

import pytest

from herdr_latex.compiler import compile_tex
from herdr_latex.pdf import (
    document_text,
    document_words,
    page_count,
    page_image,
    page_sizes,
    page_text,
    page_words,
)


@pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("latexmk", "pdflatex", "pdftotext")),
    reason="Needs pdfTeX and Poppler",
)
async def test_unmapped_tex_glyph_preserves_selectable_words_on_later_page(tmp_path):
    path = tmp_path / "glyph.tex"
    path.write_text(
        r"\documentclass{article}\pdfgentounicode=1\pdfglyphtounicode{A}{0010}"
        r"\begin{document}First page.\newpage Second page.\newpage Before A after.\end{document}"
    )
    result = await compile_tex(path)
    assert result.success, result.log
    layer = page_words(result.pdf, 3)
    assert [word.text for word in layer.words[:3]] == ["Before", "\ufffd", "after."]
    assert document_words(result.pdf)[2] == layer
    for i, word in enumerate(layer.words[:3]):
        x0, y0, x1, y1 = word.box
        assert layer.nearest_word((x0 + x1) / 2, (y0 + y1) / 2) == (i, 0)


@pytest.mark.skipif(
    not shutil.which("latexmk") or not shutil.which("pdftoppm"), reason="Needs TeX and Poppler"
)
async def test_real_compile_pages_and_failure_preserves_preview(tmp_path):
    # Spaces in both the directory and filename exercise argv and TeX handling.
    directory = tmp_path / "my paper"
    directory.mkdir()
    path = directory / "preview.tex"
    path.write_text(
        r"\documentclass{article}\begin{document}First page\newpage Second page\end{document}"
    )
    result = await compile_tex(path)
    assert result.success, result.log
    assert page_count(result.pdf) == 2
    assert len(page_sizes(result.pdf)) == 2
    assert "First page" in document_text(result.pdf)[0]
    assert "Second page" in document_text(result.pdf)[1]
    assert "Second page" in page_text(result.pdf, 2)
    layer = page_words(result.pdf, 1)
    assert [word.text for word in layer.words[:2]] == ["First", "page"]
    assert layer.width > 0 and layer.height > 0
    assert all(0 <= word.box[0] < word.box[2] <= layer.width for word in layer.words)
    image = page_image(result.pdf, 1)
    assert max(image.size) == 2000
    assert image.getextrema()[0][0] < 100  # Actual ink, not a blank white raster.
    preview = result.pdf.read_bytes()
    path.write_text(r"\documentclass{article}\begin{document}\undefinedcommand\end{document}")
    failure = await compile_tex(path)
    assert not failure.success
    assert "Undefined control sequence" in failure.log
    assert result.pdf.read_bytes() == preview


def fake_latexmk(tmp_path, monkeypatch):
    executable = tmp_path / "latexmk"
    executable.write_text("#!/bin/sh\nsleep 60 &\necho $! > child.pid\nwait\n")
    executable.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    path = tmp_path / "paper.tex"
    path.write_text("test")
    return path


async def test_timeout_and_cancellation_stop_compiler_group(tmp_path, monkeypatch):
    path = fake_latexmk(tmp_path, monkeypatch)
    result = await compile_tex(path, timeout=0.15)
    assert not result.success and "timed out" in result.log
    (tmp_path / "child.pid").unlink(missing_ok=True)
    task = asyncio.create_task(compile_tex(path))
    async with asyncio.timeout(2):
        while not (tmp_path / "child.pid").exists():
            await asyncio.sleep(0.02)
    child = int((tmp_path / "child.pid").read_text())
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # Delivery to the child and reaping can lag the parent process's exit.
    stat = Path(f"/proc/{child}/stat")
    async with asyncio.timeout(2):
        while True:
            try:
                state = stat.read_text().split()[2]
            except (FileNotFoundError, ProcessLookupError):
                state = None
            if state in {None, "Z", "X"}:  # Reaped, zombie, or dead.
                break
            await asyncio.sleep(0.02)
