"""PDF information and page rasterization through system Poppler tools."""

import io
import re
import subprocess
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from PIL import Image

# These characters can occur in Poppler's glyph text but are forbidden in XML 1.0.
_INVALID_XML_GLYPHS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


@dataclass(frozen=True)
class PDFWord:
    text: str
    box: tuple[float, float, float, float]
    line: int

    @property
    def center(self):
        x0, y0, x1, y1 = self.box
        return (x0 + x1) / 2, (y0 + y1) / 2


@dataclass(frozen=True)
class PDFWords:
    width: float
    height: float
    words: tuple[PDFWord, ...]

    @cached_property
    def lines(self):
        groups = {}
        for index, word in enumerate(self.words):
            groups.setdefault(word.line, []).append(index)
        return tuple(
            (
                (
                    min(self.words[i].box[0] for i in indices),
                    min(self.words[i].box[1] for i in indices),
                    max(self.words[i].box[2] for i in indices),
                    max(self.words[i].box[3] for i in indices),
                ),
                indices,
            )
            for indices in groups.values()
        )

    def nearest_word(self, x, y):
        """Prune word searches by line bounds, preserving exact distance/tie order."""

        def distance(box):
            x0, y0, x1, y1 = box
            return max(x0 - x, 0, x - x1) ** 2 + max(y0 - y, 0, y - y1) ** 2

        lines = [(distance(box), indices) for box, indices in self.lines]
        closest = min(range(len(lines)), key=lambda index: lines[index][0])
        best = min((distance(self.words[index].box), index) for index in lines[closest][1])
        for line, (lower_bound, indices) in enumerate(lines):
            if line != closest and lower_bound <= best[0]:
                best = min(best, min((distance(self.words[index].box), index) for index in indices))
        return best[1], best[0]


def _word_layers(path: Path, *page_range: str) -> list[PDFWords]:
    result = subprocess.run(
        ["pdftotext", "-bbox-layout", "-enc", "UTF-8", *page_range, str(path), "-"],
        capture_output=True,
        check=True,
        timeout=20,
    )
    try:
        layers = []
        xml = _INVALID_XML_GLYPHS.sub("\ufffd", result.stdout.decode("utf-8", errors="replace"))
        for element in ET.fromstring(xml).findall(".//{*}page"):
            words = []
            for line, node in enumerate(element.findall(".//{*}line")):
                for word in node.findall("{*}word"):
                    box = tuple(float(word.attrib[key]) for key in ("xMin", "yMin", "xMax", "yMax"))
                    words.append(PDFWord("".join(word.itertext()), box, line))
            layers.append(
                PDFWords(
                    float(element.attrib["width"]), float(element.attrib["height"]), tuple(words)
                )
            )
        if not layers:
            raise ValueError("Could not read the PDF text layer")
        return layers
    except (ET.ParseError, KeyError) as exc:
        raise ValueError("Could not read the PDF text layer") from exc


def page_words(path: Path, page: int) -> PDFWords:
    return _word_layers(path, "-f", str(page), "-l", str(page))[0]


def document_words(path: Path) -> list[PDFWords]:
    return _word_layers(path)


def page_count(path: Path) -> int:
    result = subprocess.run(["pdfinfo", str(path)], capture_output=True, check=True, timeout=15)
    match = re.search(rb"^Pages:\s+(\d+)", result.stdout, re.MULTILINE)
    if not match:
        raise ValueError("Could not read the PDF page count")
    return int(match[1])


def page_sizes(path: Path) -> list[tuple[float, float]]:
    count = page_count(path)
    result = subprocess.run(
        ["pdfinfo", "-f", "1", "-l", str(count), str(path)],
        capture_output=True,
        check=True,
        timeout=15,
    )
    sizes = re.findall(
        rb"^Page\s+(?:\d+\s+)?size:\s+([\d.]+)\s+x\s+([\d.]+)\s+pts",
        result.stdout,
        re.MULTILINE,
    )
    rotations = re.findall(rb"^Page\s+(?:\d+\s+)?rot:\s+(-?\d+)", result.stdout, re.MULTILINE)
    if len(sizes) != count:
        raise ValueError("Could not read the PDF page sizes")
    pages = []
    for index, (width, height) in enumerate(sizes):
        width, height = float(width), float(height)
        if min(width, height) <= 0:
            raise ValueError("Invalid PDF page size")
        if index < len(rotations) and int(rotations[index]) % 180:
            width, height = height, width
        pages.append((width, height))
    return pages


def page_image(path: Path, page: int, max_size: int = 2000) -> Image.Image:
    result = subprocess.run(
        [
            "pdftoppm",
            "-f",
            str(page),
            "-l",
            str(page),
            "-singlefile",
            "-scale-to",
            str(max_size),
            "-png",
            str(path),
        ],
        capture_output=True,
        check=True,
        timeout=20,
    )
    with Image.open(io.BytesIO(result.stdout)) as image:
        return image.convert("RGB")


def page_text(path: Path, page: int) -> str:
    result = subprocess.run(
        ["pdftotext", "-f", str(page), "-l", str(page), "-layout", str(path), "-"],
        capture_output=True,
        check=True,
        timeout=15,
    )
    return result.stdout.decode(errors="replace").strip()


def document_text(path: Path) -> list[str]:
    result = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"],
        capture_output=True,
        check=True,
        timeout=20,
    )
    pages = result.stdout.decode(errors="replace").split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return [page.strip() for page in pages]
