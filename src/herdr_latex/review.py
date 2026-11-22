"""Agent-readable PDF review notes, one independent file per comment."""

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from .pdf import PDFWords


@dataclass(frozen=True)
class Passage:
    page: int  # One-based PDF page.
    start: int  # Zero-based word index.
    words: tuple[str, ...]

    def locate(self, layer: PDFWords):
        """Only mark text that still matches the recorded quote."""
        words = layer.words

        def matches(i):
            return i + len(self.words) <= len(words) and all(
                words[i + j].text == word for j, word in enumerate(self.words)
            )

        if matches(self.start):
            start = self.start
        else:
            candidates = (i for i, w in enumerate(words) if w.text == self.words[0] and matches(i))
            start = next(candidates, None)
            if start is None or next(candidates, None) is not None:
                return None
        return range(start, start + len(self.words))


def review_directory(root: Path) -> Path:
    return root.with_name(root.name + ".comments")


def save_comment(root, passages, quote, source, message):
    folder = review_directory(root)
    folder.mkdir(exist_ok=True)
    path = folder / f"{uuid4().hex}.json"
    record = {
        "status": "open",
        "root": root.name,
        "source": source,
        "quote": quote,
        "comment": message,
        "passages": [asdict(p) for p in passages],
    }
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False) as tmp:
        try:
            json.dump(record, tmp, indent=2, ensure_ascii=False)
            tmp.write("\n")
            tmp.flush()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    return path


def read_highlights(root):
    """Load open passages. A malformed external note cannot hide valid notes."""
    highlights = {}
    errors = []
    for path in sorted(review_directory(root).glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["status"] != "open":
                continue
            message = record["comment"]
            if not isinstance(message, str):
                raise ValueError("Invalid comment")
            entries = []
            for entry in record["passages"]:
                page, start, words = entry["page"], entry["start"], entry["words"]
                if not (
                    isinstance(page, int)
                    and page >= 1
                    and isinstance(start, int)
                    and start >= 0
                    and isinstance(words, list)
                    and words
                    and all(isinstance(w, str) for w in words)
                ):
                    raise ValueError("Invalid passage")
                entries.append(Passage(page, start, tuple(words)))
            for passage in entries:
                highlights.setdefault(passage.page - 1, []).append((passage, message))
        except (OSError, ValueError, KeyError, TypeError):
            errors.append(path.name)
    return highlights, errors
