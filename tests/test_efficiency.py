import asyncio
import io
import json
import random

from PIL import Image, ImageChops, ImageDraw

from herdr_latex.compiler import BuildResult
from herdr_latex.graphics import Graphics
from herdr_latex.pdf import PDFWord, PDFWords
from herdr_latex.ui import Workspace
from herdr_latex.watch import source_snapshot


def test_nearest_word_matches_exhaustive_search():
    rng = random.Random(429)
    words = []
    for line in range(50):
        for column in range(12):
            x, y = 20 + column * 40, 10 + line * 14
            words.append(PDFWord(str(len(words)), (x, y, x + 30, y + 10), line))
    # Overlapping columns and identical boxes exercise pruning bounds and ties.
    words.extend((PDFWord("overlap", (25, 10, 70, 26), 900), PDFWord("tie", words[0].box, 901)))
    layer = PDFWords(600, 840, tuple(words))
    for x, y in [
        (20, 10),
        (52, 20),
        (0, 0),
        (900, 900),
        *[(rng.uniform(-50, 700), rng.uniform(-30, 900)) for _ in range(200)],
    ]:

        def distance(index):
            x0, y0, x1, y1 = words[index].box
            return max(x0 - x, 0, x - x1) ** 2 + max(y0 - y, 0, y - y1) ** 2

        expected = min(range(len(words)), key=distance)
        actual, squared_distance = layer.nearest_word(x, y)
        assert (actual, squared_distance) == (expected, distance(expected))


def test_fast_png_transport_preserves_pixels():
    image = Image.linear_gradient("L").resize((300, 450)).convert("RGB")
    ImageDraw.Draw(image).text((20, 20), "PDF text and equations", fill="black")
    payloads = []

    class Sink:
        def sendall(self, payload):
            payloads.append(payload)

    backend = Graphics("text")
    backend.stream = Sink()
    backend.present(image, 1, 2, 30, 28)
    header, png = payloads[0].split(b"\n", 1)
    assert json.loads(header)["data_length"] == len(png)
    decoded = Image.open(io.BytesIO(png)).convert("RGB")
    assert ImageChops.difference(image, decoded).getbbox() is None


def test_scan_keeps_source_semantics_and_skips_generated_and_linked_trees(tmp_path):
    source = tmp_path / "main.tex"
    source.write_text("source")
    nested = tmp_path / "chapters"
    nested.mkdir()
    included = nested / ".hidden.TEX"
    included.write_text("chapter")
    (tmp_path / "ignored.txt").touch()
    (tmp_path / ".tex").touch()  # No extension, per pathlib's suffix rules.
    (tmp_path / "source-link.tex").symlink_to(source)
    (tmp_path / "missing.tex").symlink_to(tmp_path / "gone.tex")
    for name in (".herdr-latex", ".git", ".venv", "node_modules"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "generated.pdf").touch()
    (nested / "cycle").symlink_to(tmp_path, target_is_directory=True)
    snapshot = source_snapshot(tmp_path)
    assert set(snapshot) == {source, included, tmp_path / "source-link.tex"}
    before = snapshot[source]
    replacement = tmp_path / "replacement.tex"
    replacement.write_text("new source")
    replacement.replace(source)
    assert source_snapshot(tmp_path)[source] != before


async def test_save_builds_once_and_external_inputs_still_rebuild(tmp_path, monkeypatch):
    path = tmp_path / "main.tex"
    path.write_text("original")
    bibliography = tmp_path / "refs.bib"
    bibliography.write_text("original bibliography")
    builds = []

    async def compile_once(*args):
        builds.append(path.read_text())
        return BuildResult(False, "test build", None, 0)

    monkeypatch.setattr("herdr_latex.ui.compile_tex", compile_once)
    app = Workspace(path, graphics="text")
    async with app.run_test() as pilot:
        await pilot.pause(0.3)
        builds.clear()
        app.editor.load_text("saved edit")
        app.action_save()
        await asyncio.sleep(1.6)
        assert builds == ["saved edit"]
        bibliography.write_text("agent bibliography edit")
        async with asyncio.timeout(3):
            while len(builds) < 2:
                await asyncio.sleep(0.05)
        await asyncio.sleep(0.8)
        assert builds == ["saved edit", "saved edit"]


async def test_viewport_tiles_match_full_page_resizing(tmp_path):
    path = tmp_path / "main.tex"
    path.write_text("source")
    app = Workspace(path, graphics="text", auto_compile=False)
    async with app.run_test(size=(140, 40)):
        view = app.preview
        image = Image.linear_gradient("L").resize((320, 480)).convert("RGB")
        draw = ImageDraw.Draw(image)
        for y in range(20, 450, 23):
            draw.text((20, y), "Text with fine lines", fill="black")
        view.replace([(600, 900)])
        view.cache_image(0, image)
        for zoom in (0.7, 1, 3):
            view.zoom = zoom
            view.prepare((8, 16))
            for row in (0, 14, 16, 17, 37):
                view.scroll_to(y=row, animate=False, immediate=True)
                actual = view.frame((8, 16))
                expected = Image.new("RGB", actual.size, "#30343b")
                x, y = view.page_origin(0)
                expected.paste(
                    image.resize(view.widths[0], Image.Resampling.LANCZOS), (int(x), int(y))
                )
                assert (
                    max(high for _, high in ImageChops.difference(actual, expected).getextrema())
                    <= 3
                )


async def test_high_zoom_display_cache_stays_bounded(tmp_path):
    path = tmp_path / "main.tex"
    path.write_text("source")
    app = Workspace(path, graphics="text", auto_compile=False)
    async with app.run_test(size=(200, 50)):
        view = app.preview
        view.replace([(600, 2400)])
        view.zoom = 3
        view.prepare((8, 16))
        view.cache_image(0, Image.new("RGB", (600, 2400), "white"))
        for row in range(0, 600, 20):
            view.scroll_to(y=row, animate=False, immediate=True)
            view.frame((8, 16))
            assert sum(tile.width * tile.height * 3 for tile in view.scaled.values()) <= 60_000_000
        assert all(tile.height <= 256 for tile in view.scaled.values())
