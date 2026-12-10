import asyncio

from PIL import Image, ImageDraw
from textual import events

from herdr_latex.pdf import PDFWords
from herdr_latex.ui import Workspace


class CaptureGraphics:
    enabled = True
    visible = True
    cell = (8, 16)

    def __init__(self):
        self.frames = []
        self.clears = 0

    def measure(self):
        return self.cell

    def present(self, image, x, y, cols, rows):
        self.frames.append((image, x, y, cols, rows))

    def clear(self):
        self.clears += 1


async def test_pdf_frame_is_clipped_and_cleared_for_picker(tmp_path):
    path = tmp_path / "main.tex"
    path.write_text("source")
    app = Workspace(path, graphics="text", auto_compile=False)
    capture = CaptureGraphics()
    app.backend = capture
    async with app.run_test(size=(130, 40)) as pilot:
        page = Image.new("RGB", (600, 1500), "white")
        ImageDraw.Draw(page).rectangle((100, 80, 500, 120), fill="black")
        app.preview.replace([page.size])
        app.preview.cache_image(0, page)
        await app.paint()
        assert capture.frames
        image, x, y, cols, rows = capture.frames[-1]
        region = app.preview.scrollable_content_region
        assert (x, y, cols, rows) == tuple(region)
        assert image.size == (cols * 8, rows * 16)
        assert x >= app.editor.region.right  # Never covers the source editor.
        assert image.getextrema()[0] == (0, 255)
        await pilot.press("f9")
        await pilot.pause()
        await app.paint()
        image, x, y, cols, rows = capture.frames[-1]
        assert (x, y, cols, rows) == tuple(app.preview.scrollable_content_region)
        assert x >= app.editor.region.right > app.files.region.right
        assert image.size == (cols * 8, rows * 16)
        app.preview.scroll_end(animate=False, immediate=True)
        app.change_zoom(0.5)
        await app.paint()
        assert capture.enabled
        await pilot.resize_terminal(80, 28)
        await app.paint()
        app.action_open()
        await pilot.pause()
        await app.paint()
        assert capture.clears > 0
        await pilot.press("escape")


async def test_scroll_frame_contains_both_pages_and_gap(tmp_path):
    path = tmp_path / "main.tex"
    path.write_text("source")
    app = Workspace(path, graphics="text", auto_compile=False)
    capture = CaptureGraphics()
    app.backend = capture
    async with app.run_test(size=(120, 36)) as pilot:
        # Leave room to scroll beyond the gap even with the build log hidden.
        page_size = (100, 200)
        app.preview.replace([page_size, page_size])
        app.preview.cache_image(0, Image.new("RGB", page_size, "red"))
        app.preview.cache_image(1, Image.new("RGB", page_size, "blue"))
        await pilot.pause()
        app.preview.prepare(capture.cell)
        app.preview.scroll_to(y=app.preview.starts[1] - 4, animate=False, immediate=True)
        await app.paint()
        frame = capture.frames[-1][0]
        _, second_top = app.preview.page_origin(1)
        assert frame.getpixel((20, 0)) == (255, 0, 0)
        assert frame.getpixel((20, second_top - 16)) == (55, 62, 78)
        assert frame.getpixel((20, second_top + 16)) == (0, 0, 255)
        before = float(app.preview.scroll_y)
        app.preview.post_message(
            events.MouseScrollDown(app.preview, 2, 2, 0, 0, 0, False, False, False)
        )
        await pilot.pause()
        assert app.preview.scroll_y > before
        assert not app.query("#previous, #next")


async def test_long_pdf_loads_visible_pages_and_keeps_scroll_after_rebuild(tmp_path, monkeypatch):
    path = tmp_path / "main.tex"
    path.write_text("source")
    sizes = [(100, 200)] * 60
    rendered = []
    monkeypatch.setattr("herdr_latex.ui.page_sizes", lambda path: sizes)
    monkeypatch.setattr("herdr_latex.ui.page_words", lambda *args: PDFWords(100, 200, ()))

    def raster(path, page, max_size):
        rendered.append(page)
        return Image.new("RGB", (max_size // 2, max_size), "white")

    monkeypatch.setattr("herdr_latex.ui.page_image", raster)
    app = Workspace(path, graphics="text", auto_compile=False)
    capture = CaptureGraphics()
    app.backend = capture

    async def eventually(predicate):
        async with asyncio.timeout(5):
            while not predicate():
                await asyncio.sleep(0.05)

    async with app.run_test(size=(120, 36)) as pilot:
        app.pdf = tmp_path / "preview.pdf"
        await app.load_preview()
        await eventually(lambda: 0 in app.preview.images)
        assert len(rendered) < 5
        app.preview.focus()
        await pilot.press("end")
        await eventually(lambda: 59 in app.preview.images)
        assert 60 in rendered and len(rendered) < 6
        page, fraction = app.preview.reading_position()
        await app.load_preview()
        assert app.preview.reading_position() == (page, fraction)
        await eventually(lambda: 59 in app.preview.images)
        for number in range(15):
            app.preview.scroll_to(y=app.preview.starts[number], animate=False, immediate=True)
            await eventually(lambda: number in app.preview.images)
        assert len(app.preview.images) <= 6
        assert (
            sum(tile.width * tile.height * 3 for tile in app.preview.scaled.values()) <= 60_000_000
        )
        position = app.preview.reading_position()
        app.change_zoom(0.8)
        assert app.preview.reading_position() == position
        await pilot.press("f9")
        await pilot.pause()
        await app.paint()
        assert app.preview.reading_position() == position


async def test_resize_source_and_pdf_with_divider(tmp_path):
    path = tmp_path / "main.tex"
    path.write_text("source")
    app = Workspace(path, graphics="text", auto_compile=False)
    app.backend = CaptureGraphics()
    async with app.run_test(size=(140, 36)) as pilot:
        source = app.query_one("#source-column")
        preview = app.query_one("#preview-column")
        divider = app.query_one("#pane-divider")
        view = app.preview
        view.replace([(600, 900)] * 3)
        await pilot.pause()
        view.show_location(2, 300, 450)
        page = view.current_page
        original = source.region.width
        initial_height = source.region.height

        await pilot.mouse_down(divider, offset=(0, 3))
        target = divider.region.x - 15, divider.region.y + 3
        await pilot.hover(offset=target)
        await pilot.mouse_up(offset=target)
        await pilot.pause()
        assert source.region.width == original - 15
        assert preview.region.width > source.region.width
        assert source.region.height == initial_height
        assert app.mouse_captured is None
        await app.paint()
        assert tuple(view.scrollable_content_region) == app.backend.frames[-1][1:]
        assert view.current_page == page

        await pilot.press("right")
        assert source.region.width == original - 14
        await pilot.press("left")
        assert source.region.width == original - 15
        share = source.region.width / (source.region.width + preview.region.width)
        await pilot.press("f9")
        await pilot.resize_terminal(88, 26)
        await pilot.pause()
        assert abs(source.region.width - share * (source.region.width + preview.region.width)) <= 1

        await pilot.mouse_down(divider)
        await pilot.hover(offset=(87, 3))
        await pilot.mouse_up(offset=(87, 3))
        assert source.region.width > preview.region.width >= 24
        assert preview.region.contains_region(app.query_one("#jump-pdf").region)
        await pilot.press("home")
        assert abs(source.region.width - preview.region.width) <= 1
        await pilot.click("#source")
        await pilot.press("right")
        assert app.editor.cursor_location == (0, 1)
