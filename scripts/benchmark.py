"""Reproducible local performance probes; no live Herdr session is modified."""

import argparse
import asyncio
import cProfile
import io
import json
import platform
import pstats
import statistics
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from herdr_latex.compiler import BuildResult
from herdr_latex.graphics import Graphics
from herdr_latex.pdf import PDFWord, PDFWords
from herdr_latex.ui import Workspace
from herdr_latex.watch import source_snapshot


def measure(function, count=12):
    samples = []
    for _ in range(count):
        start = time.perf_counter()
        function()
        samples.append((time.perf_counter() - start) * 1000)
    return round(statistics.median(samples), 3)


def picture():
    image = Image.new("RGB", (1000, 1400), "white")
    draw = ImageDraw.Draw(image)
    for row in range(55):
        draw.text(
            (70, 80 + row * 22),
            f"Line {row:02d}: LaTeX document text and equations abc = 123.",
            fill="black",
        )
    return image


class Capture:
    enabled = True
    visible = True
    cell = (8, 16)

    def __init__(self):
        self.frames = 0

    def measure(self):
        return self.cell

    def present(self, *args):
        self.frames += 1

    def clear(self):
        pass


class Sink:
    def sendall(self, payload):
        self.size = len(payload)


async def run(profile_path=None):
    results = {"python": platform.python_version(), "platform": platform.platform()}
    with tempfile.TemporaryDirectory(prefix="latex-perf-") as temporary:
        root = Path(temporary)
        tree = root / "large-project"
        tree.mkdir()
        for directory in range(40):
            folder = tree / f"d{directory}"
            folder.mkdir()
            for number in range(500):
                suffix = ".tex" if number % 10 == 0 else ".txt"
                (folder / f"f{number}{suffix}").touch()
        source_snapshot(tree)
        results["watch_20000_files_ms"] = measure(lambda: source_snapshot(tree))

        source = root / "main.tex"
        source.write_text("source")
        app = Workspace(source, graphics="text", auto_compile=False)
        capture = Capture()
        app.backend = capture
        async with app.run_test(size=(200, 60)) as pilot:
            view = app.preview
            view.replace([(600, 840)] * 100)
            for page in range(6):
                view.cache_image(page, picture())
                view.cache_words(page, PDFWords(600, 840, ()))
            await pilot.pause()
            results["render"] = {}
            for zoom in (1, 3):
                view.zoom = zoom
                view.prepare(capture.cell)
                first = []
                peak_scaled = 0
                for page in range(6):
                    view.scroll_to(y=view.starts[page] + 2, animate=False, immediate=True)
                    start = time.perf_counter()
                    view.frame(capture.cell)
                    first.append((time.perf_counter() - start) * 1000)
                    peak_scaled = max(
                        peak_scaled,
                        sum(
                            image.width * image.height * len(image.getbands())
                            for image in view.scaled.values()
                        ),
                    )
                warm = []
                for number in range(120):
                    page = number % 6
                    view.scroll_to(y=view.starts[page] + number % 18, animate=False, immediate=True)
                    start = time.perf_counter()
                    view.frame(capture.cell)
                    warm.append((time.perf_counter() - start) * 1000)
                results["render"][f"zoom_{zoom}"] = {
                    "first_frame_ms": round(statistics.median(first), 3),
                    "scroll_frame_ms": round(statistics.median(warm), 3),
                    "scaled_cache_mib": round(peak_scaled / 2**20, 3),
                }
            layer = PDFWords(
                600,
                840,
                tuple(
                    PDFWord(
                        f"w{line}_{column}",
                        (20 + column * 27, 10 + line * 11, 43 + column * 27, 19 + line * 11),
                        line,
                    )
                    for line in range(70)
                    for column in range(20)
                ),
            )
            view.zoom = 1
            view.prepare(capture.cell)
            view.scroll_home(animate=False, immediate=True)
            view.cache_words(0, layer)
            hits = []
            for number in range(1200):
                start = time.perf_counter()
                view.word_at(number % 90, number % 40, nearest=True)
                hits.append((time.perf_counter() - start) * 1000)
            results["selection_1400_words_ms"] = round(statistics.median(hits), 3)
            if profile_path:
                profiler = cProfile.Profile()
                profiler.enable()
                for number in range(200):
                    view.word_at(number % 90, number % 40, nearest=True)
                profiler.disable()
                with Path(profile_path).open("w") as stream:
                    pstats.Stats(profiler, stream=stream).sort_stats("cumtime").print_stats(12)

            frame = view.frame(capture.cell)
            sink = Sink()
            backend = Graphics("text")
            backend.stream = sink
            results["png_present_ms"] = measure(lambda: backend.present(frame, 0, 0, 100, 50))
            results["png_present_bytes"] = sink.size
            levels = {}
            for level in (1, 3, 6):
                buffer = io.BytesIO()

                def encode(level=level):
                    buffer.seek(0)
                    buffer.truncate()
                    frame.save(buffer, format="PNG", compress_level=level)

                levels[str(level)] = {"ms": measure(encode), "bytes": buffer.tell()}
            results["png_levels"] = levels
            await pilot.pause(0.3)
            frames = capture.frames
            cpu = time.process_time()
            start = time.perf_counter()
            await asyncio.sleep(2)
            results["idle"] = {
                "seconds": round(time.perf_counter() - start, 3),
                "cpu_ms": round((time.process_time() - cpu) * 1000, 3),
                "frames": capture.frames - frames,
            }

        builds = []

        async def fake_build(*args):
            builds.append(1)
            return BuildResult(False, "benchmark", None, 0)

        with patch("herdr_latex.ui.compile_tex", fake_build):
            app = Workspace(source, graphics="text")
            async with app.run_test() as pilot:
                await pilot.pause(0.35)
                builds.clear()
                app.editor.load_text("one edit")
                app.action_save()
                await asyncio.sleep(1.7)
                results["builds_per_save"] = len(builds)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--profile", type=Path)
    args = parser.parse_args()
    result = asyncio.run(run(args.profile))
    rendered = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(rendered)
    print(rendered)
