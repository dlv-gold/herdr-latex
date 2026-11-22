import asyncio
import json
import shutil

import pytest
from textual.widgets import Button

from herdr_latex.pdf import PDFWord, PDFWords, page_words
from herdr_latex.review import Passage, read_highlights, review_directory, save_comment
from herdr_latex.review_panel import ReviewPanel
from herdr_latex.ui import Workspace


def test_passage_matches_only_recorded_or_unique_quote():
    passage = Passage(1, 0, ("one", "two"))

    def layer(text):
        return PDFWords(100, 100, tuple(PDFWord(w, (0, 0, 1, 1), 0) for w in text.split()))

    assert passage.locate(layer("one two one two")) == range(2)
    assert passage.locate(layer("shift one two")) == range(1, 3)
    assert passage.locate(layer("shift one two one two")) is None
    assert passage.locate(layer("one three")) is None


def test_notes_remain_independent_when_an_agent_edits_them(tmp_path):
    root = tmp_path / "main.tex"
    p = Passage(1, 0, ("ink",))
    a = save_comment(root, [p], "ink", None, "First request")
    b = save_comment(root, [p], "ink", None, "Second request")
    a.write_text("incomplete JSON")
    assert read_highlights(root) == ({0: [(p, "Second request")]}, [a.name])
    b.write_text(json.dumps({**json.loads(b.read_text()), "status": "resolved"}))
    assert read_highlights(root) == ({}, [a.name])


@pytest.mark.skipif(
    not all(shutil.which(t) for t in ("latexmk", "synctex", "pdftotext")),
    reason="Needs TeX and Poppler",
)
@pytest.mark.parametrize("graphics", [False, True])
async def test_comment_from_selected_pdf_to_agent_edit(tmp_path, monkeypatch, graphics):
    root = tmp_path / "main.tex"
    part = tmp_path / "part.tex"
    root.write_text("\\documentclass{article}\n\\begin{document}\n\\input{part}\n\\end{document}")
    part.write_text("Introduction.\\par\n\\vspace{1in}\nUnclear claim.\\par\n")
    app = Workspace(root, graphics="text", auto_compile=False)
    app.backend.enabled = graphics
    app.backend.visible = False
    monkeypatch.setattr(app.backend, "measure", lambda: app.backend.cell)
    async with app.run_test(size=(135, 40)) as pilot:
        await pilot.press("f5")
        await app.build_task
        await pilot.pause()
        view = app.preview
        layer = page_words(app.pdf, 1)
        index = next(i for i, word in enumerate(layer.words) if word.text == "Unclear")
        if graphics:
            view.cache_words(0, layer)
            x0, y0, x1, y1 = layer.words[index].box
            x, y = (x0 + x1) / 2, (y0 + y1) / 2
            view.show_location(1, x, y)
            left, top = view.page_origin(0)
            width, height = view.widths[0]
            point = (
                int((left + x * width / layer.width) / view.cell[0]),
                int((top + y * height / layer.height) / view.cell[1]),
            )
            await pilot.click("#pdf", offset=point)
        else:
            row = view.text_lines.index("Unclear claim.") - int(view.scroll_y)
            await pilot.mouse_down("#pdf", offset=(0, row))
            await pilot.hover("#pdf", offset=(6, row))
            await pilot.mouse_up("#pdf", offset=(6, row))
        await pilot.pause()
        assert not app.query_one("#comment-pdf", Button).disabled
        await pilot.click("#comment-pdf")
        panel = app.query_one(ReviewPanel)
        assert panel.screen is view.screen is app.screen
        assert panel.quote == "Unclear"
        assert panel.region.y >= view.region.bottom and view.region.height > 0
        await pilot.press("escape")
        assert not review_directory(root).exists()
        await pilot.press("f2")
        panel = app.query_one(ReviewPanel)
        panel.input.load_text("Use a more precise adjective.")
        await pilot.click("#source")
        assert app.editor.has_focus
        await pilot.press("end", "space")
        assert app.dirty
        await pilot.click("#zoom-in")
        assert view.zoom > 1
        await app.load_preview()
        await pilot.press("f2")
        assert panel.input.has_focus
        assert panel.quote == "Unclear"
        assert panel.input.text == "Use a more precise adjective."
        await pilot.press("ctrl+q", "escape")
        assert panel.is_attached
        app.editor.load_text(root.read_text())
        await pilot.click("#review-save")
        (record_path,) = review_directory(root).glob("*.json")
        record = json.loads(record_path.read_text())
        assert record["quote"] == "Unclear"
        assert record["source"] == {"file": "part.tex", "line": 3, "column": 1}
        assert record["comment"] == "Use a more precise adjective."
        if graphics:
            view.cache_words(0, layer)
        assert view.marked_words[0][index] == record["comment"]
        assert not app.query(ReviewPanel)
        # A new preview reconstructs highlights from disk and the PDF text layer.
        await app.load_preview()
        if graphics:
            view.cache_words(0, layer)
        assert view.marked_words[0][index] == record["comment"]
        record_path.write_text(json.dumps({**record, "status": "resolved"}))
        part.write_text(part.read_text().replace("Unclear", "Precise"))
        app.action_auto()
        async with asyncio.timeout(10):
            while view.highlights or "Precise" not in [
                w.text for w in page_words(app.pdf, 1).words
            ]:
                await asyncio.sleep(0.05)
        assert not view.marked_words
