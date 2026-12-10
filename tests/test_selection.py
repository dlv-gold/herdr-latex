import asyncio

from PIL import Image
from textual.widgets import Button

from herdr_latex.pdf import PDFWord, PDFWords
from herdr_latex.selection import WordSelection
from herdr_latex.ui import Workspace


def words():
    return PDFWords(
        600,
        900,
        (
            PDFWord("Alpha", (60, 60, 120, 100), 0),
            PDFWord("beta", (135, 60, 195, 100), 0),
            PDFWord("Gamma", (60, 120, 130, 160), 1),
            PDFWord("delta", (145, 120, 215, 160), 1),
        ),
    )


def point(view, page, index):
    layer = view.text_layers[page]
    word = layer.words[index]
    left, top = view.page_origin(page)
    width, height = view.widths[page]
    x = left + (word.box[0] + word.box[2]) / 2 * width / layer.width
    y = top + (word.box[1] + word.box[3]) / 2 * height / layer.height
    return int(x / view.cell[0]), int(y / view.cell[1])


async def eventually(predicate):
    async with asyncio.timeout(5):
        while not predicate():
            await asyncio.sleep(0.05)


async def test_mouse_marks_words_in_both_directions_and_copies(tmp_path):
    source = tmp_path / "main.tex"
    source.write_text("source")
    app = Workspace(source, graphics="text", auto_compile=False)
    async with app.run_test(size=(140, 40)) as pilot:
        view = app.preview
        view.replace([(600, 900)])
        view.cache_image(0, Image.new("RGB", (600, 900), "white"))
        view.cache_words(0, words())
        await pilot.pause()
        for start, end in ((0, 2), (2, 0)):
            await pilot.mouse_down("#pdf", offset=point(view, 0, start))
            await pilot.hover("#pdf", offset=point(view, 0, end))
            await pilot.mouse_up("#pdf", offset=point(view, 0, end))
            assert view.selected_text() == "Alpha beta\nGamma"
            assert view.selected_word_location() == (1, (90, 80))
            frame = view.frame(view.cell)
            x, y = point(view, 0, 0)
            assert frame.getpixel((x * 8 + 4, y * 16 + 8)) != (255, 255, 255)
            x, y = point(view, 0, 3)
            assert frame.getpixel((x * 8 + 4, y * 16 + 8)) == (255, 255, 255)
        await pilot.press("ctrl+c")
        await eventually(lambda: app.clipboard == "Alpha beta\nGamma")
        assert not app.query_one("#copy-pdf", Button).disabled
        app.copy_to_clipboard("")
        await pilot.click("#copy-pdf")
        await eventually(lambda: app.clipboard == "Alpha beta\nGamma")
        view.focus()
        await pilot.press("escape")
        assert not view.has_selection
        assert app.query_one("#copy-pdf", Button).disabled
        assert app.query_one("#jump-pdf", Button).disabled


async def test_drag_across_page_gap_and_keep_mark_when_zooming(tmp_path):
    source = tmp_path / "main.tex"
    source.write_text("source")
    app = Workspace(source, graphics="text", auto_compile=False)
    async with app.run_test(size=(140, 40)) as pilot:
        view = app.preview
        view.replace([(600, 900), (600, 900)])
        for page in (0, 1):
            view.cache_image(page, Image.new("RGB", (600, 900), "white"))
        first = PDFWords(600, 900, (PDFWord("End", (60, 800, 140, 840), 0),))
        second = PDFWords(600, 900, (PDFWord("Beginning", (60, 60, 180, 100), 0),))
        view.cache_words(0, first)
        view.cache_words(1, second)
        await pilot.pause()
        view.scroll_to(y=view.starts[1] - 8, animate=False, immediate=True)
        await pilot.mouse_down("#pdf", offset=point(view, 0, 0))
        await pilot.hover("#pdf", offset=point(view, 1, 0))
        await pilot.mouse_up("#pdf", offset=point(view, 1, 0))
        assert view.selected_text() == "End\n\nBeginning"
        selected = view.word_selection
        app.change_zoom(0.8)
        await pilot.press("f9")
        await pilot.pause()
        view.prepare(view.cell)
        assert view.word_selection == selected
        assert view.selected_text() == "End\n\nBeginning"
        view.replace([(600, 900)])
        await pilot.pause()
        assert not view.has_selection
        assert app.query_one("#copy-pdf", Button).disabled


async def test_copy_loads_text_of_intermediate_unrendered_pages(tmp_path, monkeypatch):
    source = tmp_path / "main.tex"
    source.write_text("source")
    app = Workspace(source, graphics="text", auto_compile=False)
    requested = []

    def read_words(path, page):
        requested.append(page)
        return PDFWords(600, 900, (PDFWord("Middle", (60, 60, 150, 100), 0),))

    monkeypatch.setattr("herdr_latex.ui.page_words", read_words)
    async with app.run_test():
        app.pdf = tmp_path / "preview.pdf"
        view = app.preview
        view.replace([(600, 900)] * 3)
        view.word_selection = WordSelection((0, 0), (2, 0))
        view.cache_words(0, PDFWords(600, 900, (PDFWord("First", (60, 60, 150, 100), 0),)))
        view.cache_words(2, PDFWords(600, 900, (PDFWord("Last", (60, 60, 150, 100), 0),)))
        await app.copy_pdf_selection()
        assert requested == [2]
        assert app.clipboard == "First\n\nMiddle\n\nLast"
        assert not view.images  # Copying text does not rasterize hidden pages.


async def test_text_fallback_mouse_selection_and_copy(tmp_path):
    source = tmp_path / "main.tex"
    source.write_text("source")
    app = Workspace(source, graphics="text", auto_compile=False)
    async with app.run_test(size=(120, 36)) as pilot:
        view = app.preview
        view.replace([(600, 900)], [words()])
        await pilot.pause()
        await pilot.mouse_down("#pdf", offset=(0, 4))
        await pilot.hover("#pdf", offset=(4, 4))
        await pilot.mouse_up("#pdf", offset=(4, 4))
        assert view.selected_text() == "Alpha"
        await pilot.press("ctrl+c")
        await eventually(lambda: app.clipboard == "Alpha")
