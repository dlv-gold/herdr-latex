"""Word selection in PDF reading order, independent of viewport geometry."""

from dataclasses import dataclass

from .pdf import PDFWords


@dataclass(frozen=True)
class WordSelection:
    anchor: tuple[int, int]
    head: tuple[int, int]

    @property
    def bounds(self):
        return min(self.anchor, self.head), max(self.anchor, self.head)

    @property
    def pages(self):
        first, last = self.bounds
        return range(first[0], last[0] + 1)

    def indices(self, page: int, count: int):
        first, last = self.bounds
        if not first[0] <= page <= last[0]:
            return range(0)
        start = first[1] if page == first[0] else 0
        stop = last[1] + 1 if page == last[0] else count
        return range(max(0, start), min(count, stop))

    def text(self, layers: dict[int, PDFWords]) -> str:
        pages = []
        for page in self.pages:
            layer = layers[page]
            lines = []
            previous = None
            for index in self.indices(page, len(layer.words)):
                word = layer.words[index]
                if previous != word.line:
                    lines.append([])
                lines[-1].append(word.text)
                previous = word.line
            if lines:
                pages.append("\n".join(" ".join(line) for line in lines))
        return "\n\n".join(pages)
