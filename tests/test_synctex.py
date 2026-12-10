import shutil
import subprocess

import pytest
from textual.widgets import Button, Static

from herdr_latex.compiler import compile_tex
from herdr_latex.pdf import page_words
from herdr_latex.synctex import pdf_location, source_location
from herdr_latex.ui import Choice, Workspace

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("latexmk", "synctex", "pdftotext")),
    reason="Needs TeX, SyncTeX and Poppler",
)


@pytest.fixture
def paper(tmp_path):
    directory = tmp_path / "my paper"
    parts = directory / "parts"
    parts.mkdir(parents=True)
    root = directory / "my paper.tex"
    included = parts / "chapter one.tex"
    root.write_text(
        "\\documentclass{article}\n\\begin{document}\nRoot text.\\par\n"
        "\\newpage\n\\input{parts/chapter one}\n\\newpage\nLast page.\n\\end{document}\n"
    )
    included.write_text("Included opening.\\par\n\\vspace{2in}\nUnique destination.\\par\n")
    return root, included


async def test_upgrade_cached_build_and_retain_map_on_error(paper):
    root, included = paper
    work = root.parent / ".herdr-latex" / root.stem / "work"
    work.mkdir(parents=True)
    subprocess.run(
        ["latexmk", "-norc", "-pdf", f"-outdir={work}", root.name],
        cwd=root.parent,
        capture_output=True,
        check=True,
    )
    result = await compile_tex(root)
    assert result.success, result.log
    pdf = result.pdf
    mapping = pdf.with_suffix(".synctex.gz").read_bytes()
    page, x, y = pdf_location(pdf, root.parent, included, 3, 1)
    assert page == 2
    assert source_location(pdf, root.parent, page, x, y)[:2] == (included, 3)
    included.write_text(r"\undefinedcommand")
    assert not (await compile_tex(root)).success
    assert pdf.with_suffix(".synctex.gz").read_bytes() == mapping
    assert source_location(pdf, root.parent, page, x, y)[:2] == (included, 3)


@pytest.mark.parametrize("graphics", [False, True])
@pytest.mark.parametrize("gesture", ["ctrl-click", "jump-button", "ctrl+f4"])
async def test_navigation_through_editor_and_preview(paper, graphics, gesture, monkeypatch):
    root, included = paper
    app = Workspace(root, graphics="text", auto_compile=False)
    app.backend.enabled = graphics
    # Exercise real PDF geometry in a terminal without sending a graphics stream.
    app.backend.visible = False
    monkeypatch.setattr(app.backend, "measure", lambda: app.backend.cell)
    async with app.run_test(size=(130, 38)) as pilot:
        jump = app.query_one("#jump-pdf", Button)
        assert jump.disabled
        if gesture == "ctrl+f4":
            await pilot.press("ctrl+f4")
            assert "Select a PDF word" in str(app.query_one("#status", Static).render())
        await pilot.press("f4")
        assert "F5" in str(app.query_one("#status", Static).render())
        await pilot.press("f5")
        await app.build_task
        await pilot.pause()
        view = app.preview
        assert len(view.sizes) == 3
        assert view.text_mode is not graphics
        app.editor.move_cursor((2, 0))
        await pilot.press("f4")
        assert "page 1" in str(app.query_one("#status", Static).render())
        if graphics:
            app.change_zoom(2)
            layer = page_words(app.pdf, 2)
            x0, y0, x1, y1 = next(word.box for word in layer.words if word.text == "Unique")
            x, y = (x0 + x1) / 2, (y0 + y1) / 2
            view.show_location(2, x, y)
            left, top = view.page_origin(1)
            width, height = view.widths[1]
            click = (
                int((left + x * width / layer.width) / view.cell[0]),
                int((top + y * height / layer.height) / view.cell[1]),
            )
            expected_row = 2
        else:
            view.show_location(2, 0, 0)
            row = view.text_lines.index("Unique destination.")
            click = (3, row - int(view.scroll_y))
            expected_row = 2
        app.editor.load_text(root.read_text() + "% unsaved")
        if gesture != "ctrl-click":
            if graphics:
                view.cache_words(1, layer)
                await pilot.click("#pdf", offset=click)
            else:
                await pilot.mouse_down("#pdf", offset=(0, click[1]))
                await pilot.hover("#pdf", offset=(5, click[1]))
                await pilot.mouse_up("#pdf", offset=(5, click[1]))
            await pilot.pause()
            assert not jump.disabled

        async def request_jump():
            if gesture == "jump-button":
                await pilot.click(jump)
            elif gesture == "ctrl+f4":
                await pilot.press("ctrl+f4")
            else:
                await pilot.click("#pdf", offset=click, control=True)

        await request_jump()
        assert isinstance(app.screen, Choice)
        if gesture == "ctrl+f4":
            choice = app.screen
            await pilot.press("ctrl+f4")
            assert app.screen is choice
        await pilot.press("escape")
        assert app.document.path == root and app.dirty
        await request_jump()
        await pilot.click("#discard")
        assert app.document.path == included
        assert app.editor.cursor_location[0] == expected_row
        assert app.root_path == root
        app.editor.move_cursor((2, 0))
        await pilot.press("f4")
        assert "page 2" in str(app.query_one("#status", Static).render())
        assert 1 in view.visible_pages()
        app.editor.load_text(included.read_text().replace("Unique", "Revised"))
        await pilot.press("f5")
        await app.build_task
        await pilot.pause()
        assert app.pages == 3
        assert "Revised" in {w.text for w in page_words(app.pdf, 2).words}
        assert not (included.parent / ".herdr-latex").exists()
        assert jump.disabled
