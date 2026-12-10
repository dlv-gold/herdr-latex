"""A continuous PDF viewport with page-sized caches and clipped graphics."""

import math
from bisect import bisect_right
from collections import OrderedDict

from PIL import Image, ImageDraw
from rich.cells import cell_len, get_character_cell_size
from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.geometry import Size
from textual.message import Message
from textual.scroll_view import ScrollView
from textual.strip import Strip

from .selection import WordSelection


class PDFView(ScrollView):
    TILE_ROWS = 256
    SCALED_CACHE_PIXELS = 20_000_000  # At most 60 MB of RGB display tiles.
    can_focus = True
    ALLOW_SELECT = True
    DEFAULT_CSS = "PDFView { height: 1fr; background: #373e4e; scrollbar-gutter: stable; }"
    BINDINGS = [
        Binding("ctrl+c", "copy", "Copy selection", show=False),
        Binding("escape", "clear_mark", "Clear selection", show=False),
    ]

    class SelectionChanged(Message):
        pass

    class CopyRequested(Message):
        pass

    class SourceRequested(Message):
        def __init__(self, page, point):
            super().__init__()
            self.page = page
            self.point = point

    def __init__(self):
        super().__init__(id="pdf")
        self.zoom = 1.0
        self.revision = 0
        self.sizes = []
        self.images = OrderedDict()
        self.scaled = OrderedDict()
        self.scaled_pixels = 0
        self.errors = set()
        self.text_layers = {}
        self.text_rows = {}
        self.highlights = {}
        self.marked_words = {}
        self.text_errors = set()
        self.word_selection = None
        self.native_selection = None
        self.dragging = False
        self.pointer = None
        self.drag_timer = None
        self.text = "Compile with F5 to see the PDF."
        self.text_lines = self.text.splitlines()
        self._text_size = Size(len(self.text), 1)
        self.text_mode = True
        self.starts = []
        self.heights = []
        self.widths = []
        self._layout_key = None
        self._pending_position = None
        self.cell = (8, 16)

    @property
    def current_page(self):
        return max(0, min(len(self.starts) - 1, bisect_right(self.starts, int(self.scroll_y)) - 1))

    @property
    def allow_select(self):
        return self.text_mode and super().allow_select

    def reading_position(self):
        if not self.starts:
            return 0, 0.0
        page = self.current_page
        return page, (float(self.scroll_y) - self.starts[page]) / max(1, self.heights[page])

    def action_scroll_home(self):
        self.scroll_home(animate=False, immediate=True)

    def action_scroll_end(self):
        self.scroll_end(animate=False, immediate=True)

    def replace(self, sizes, text_pages=None):
        self.action_clear_mark()
        self._pending_position = self.reading_position()
        self.sizes = sizes
        self.text_mode = text_pages is not None
        self.images.clear()
        self.clear_scaled()
        self.errors.clear()
        self.text_layers.clear()
        self.text_rows.clear()
        self.marked_words.clear()
        self.highlights.clear()
        self.text_errors.clear()
        self._layout_key = None
        self.revision += 1
        if self.text_mode:
            self.text_lines = ["PDF text preview (graphics unavailable)", ""]
            self.starts, self.heights = [], []
            for index in range(len(sizes)):
                self.starts.append(len(self.text_lines))
                layer = text_pages[index]
                self.text_layers[index] = layer
                self.text_lines.extend([f"Page {index + 1}", ""])
                for _, indices in layer.lines:
                    spans = []
                    column = 0
                    for i in indices:
                        end = column + len(layer.words[i].text)
                        spans.append((column, end, i))
                        column = end + 1
                    self.text_rows[len(self.text_lines)] = index, spans
                    self.text_lines.append(" ".join(layer.words[i].text for i in indices))
                self.heights.append(len(self.text_lines) - self.starts[-1])
                self.text_lines.extend(["", ""])
            self.text = "\n".join(self.text_lines)
            self._text_size = Size(
                max((cell_len(line) for line in self.text_lines), default=1), len(self.text_lines)
            )
        else:
            self.text_lines, self.text = [], ""
        self.prepare(self.cell)
        self.refresh()

    def reset(self):
        self.replace([], [])
        self.starts, self.heights = [], []
        self.text = "Compile with F5 to see the PDF."
        self.text_lines = self.text.splitlines()
        self._text_size = Size(len(self.text), 1)
        self.virtual_size = Size(1, 1)
        self._pending_position = None
        self.scroll_home(animate=False)

    def prepare(self, cell):
        self.cell = cell
        region = self.scrollable_content_region
        if self.text_mode:
            self.virtual_size = self._text_size
        elif self.sizes:
            key = (region.width, cell, self.zoom)
            if key != self._layout_key:
                position = self._pending_position or self.reading_position()
                width = max(1, min(6000, round(region.width * cell[0] * self.zoom)))
                max_width = max(size[0] for size in self.sizes)
                self.starts, self.heights, self.widths = [], [], []
                top = 0
                for page_width, page_height in self.sizes:
                    pixels = max(1, round(width * page_width / max_width))
                    height = max(1, round(pixels * page_height / page_width))
                    rows = math.ceil(height / cell[1])
                    self.starts.append(top)
                    self.heights.append(rows)
                    self.widths.append((pixels, height))
                    top += rows + 2
                self.virtual_size = Size(math.ceil(width / cell[0]), max(1, top - 2))
                self.clear_scaled()
                self._layout_key = key
                self._pending_position = position
        if self._pending_position is not None and self.starts:
            page, fraction = self._pending_position
            page = min(page, len(self.starts) - 1)
            self.scroll_to(
                y=self.starts[page] + fraction * self.heights[page],
                animate=False,
                force=True,
                immediate=True,
            )
            self._pending_position = None

    def visible_pages(self):
        if not self.starts:
            return []
        top = int(self.scroll_y)
        bottom = top + self.scrollable_content_region.height
        page = max(0, bisect_right(self.starts, top) - 1)
        visible = []
        while page < len(self.starts) and self.starts[page] < bottom:
            if self.starts[page] + self.heights[page] > top:
                visible.append(page)
            page += 1
        return visible

    def raster_size(self, page):
        return min(2000, max(300, *self.widths[page]))

    def missing_pages(self):
        return [
            page
            for page in self.visible_pages()
            if page not in self.errors
            and (
                page not in self.images
                or max(self.images[page].size) + 2 < self.raster_size(page)
                or (page not in self.text_layers and page not in self.text_errors)
            )
        ]

    def cache_image(self, page, image):
        self.images[page] = image
        self.images.move_to_end(page)
        self.clear_scaled(page)
        visible = set(self.visible_pages())
        limit = max(6, len(visible))
        for old in list(self.images):
            if len(self.images) <= limit:
                break
            if old not in visible:
                self.images.pop(old)
                self.clear_scaled(old)
        self.prune_text_layers()
        self.revision += 1

    def clear_scaled(self, page=None):
        if page is None:
            self.scaled.clear()
            self.scaled_pixels = 0
        else:
            for key in list(self.scaled):
                if key[0] == page:
                    tile = self.scaled.pop(key)
                    self.scaled_pixels -= tile.width * tile.height

    def scaled_tile(self, page, top):
        key = page, top
        if key in self.scaled:
            self.scaled.move_to_end(key)
            return self.scaled[key]
        width, height = self.widths[page]
        rows = min(self.TILE_ROWS, height - top)
        image = self.images[page]
        tile = image.resize(
            (width, rows),
            Image.Resampling.LANCZOS,
            box=(0, top * image.height / height, image.width, (top + rows) * image.height / height),
        )
        pixels = width * rows
        while self.scaled and self.scaled_pixels + pixels > self.SCALED_CACHE_PIXELS:
            _, old = self.scaled.popitem(last=False)
            self.scaled_pixels -= old.width * old.height
        self.scaled[key] = tile
        self.scaled_pixels += pixels
        return tile

    def cache_words(self, page, words):
        self.text_layers[page] = words
        self.match_highlights(page)
        self.prune_text_layers()
        self.revision += 1

    def set_highlights(self, highlights):
        self.highlights = highlights
        self.marked_words.clear()
        for page in self.text_layers:
            self.match_highlights(page)
        self.revision += 1
        self.refresh()

    def match_highlights(self, page):
        marks = {}
        for passage, message in self.highlights.get(page, ()):
            indices = passage.locate(self.text_layers[page])
            if indices is not None:
                marks.update((i, message) for i in indices)
        if marks:
            self.marked_words[page] = marks
        else:
            self.marked_words.pop(page, None)

    def prune_text_layers(self):
        if self.text_mode:
            return
        selected = self.word_selection.pages if self.word_selection else ()
        visible = self.visible_pages()
        for page in list(self.text_layers):
            if page not in self.images and page not in visible and page not in selected:
                self.text_layers.pop(page)
                self.marked_words.pop(page, None)

    @property
    def has_selection(self):
        return self.word_selection is not None if not self.text_mode else bool(self.selected_text())

    def selected_text(self):
        if self.text_mode:
            return self.get_selection(self.native_selection)[0] if self.native_selection else ""
        if self.word_selection:
            if all(page in self.text_layers for page in self.word_selection.pages):
                return self.word_selection.text(self.text_layers)
        return ""

    def get_selection(self, selection):
        if not self.text_mode:
            return None
        lines = []
        for row in self.selected_rows(selection):
            line = self.text_lines[row]
            if (span := selection.get_span(row)) is not None:
                start, end = span
                lines.append(line[start : None if end < 0 else end])
        return "\n".join(lines), "\n"

    def selected_rows(self, selection):
        start = selection.start.y if selection.start else 0
        stop = selection.end.y + 1 if selection.end else len(self.text_lines)
        return range(max(0, start), min(stop, len(self.text_lines)))

    def review_selection(self):
        if not self.text_mode:
            return self.word_selection
        if self.native_selection is None:
            return None
        first = last = None
        for row in self.selected_rows(self.native_selection):
            if row not in self.text_rows:
                continue
            page, spans = self.text_rows[row]
            selected = self.native_selection.get_span(row)
            if selected is None:
                continue
            left, right = selected
            for start, end, index in spans:
                if end > left and (right < 0 or start < right) and right != left:
                    last = page, index
                    if first is None:
                        first = last
        return WordSelection(first, last) if first is not None else None

    def selected_word_location(self):
        """Return the first selected word's one-based page and PDF point."""
        if (selection := self.review_selection()) is not None:
            (page, index), _ = selection.bounds
            layer = self.text_layers.get(page)
            if layer is not None and index < len(layer.words):
                return page + 1, layer.words[index].center
        return None

    def selection_updated(self, selection):
        if self.text_mode:
            # Textual clears the screen selection on a toolbar click. Retain the
            # passage for actions that work on it.
            if selection is None and getattr(self.app.focused, "id", None) in {
                "copy-pdf",
                "comment-pdf",
                "jump-pdf",
            }:
                return
            self.native_selection = selection
            self.refresh()
            self.post_message(self.SelectionChanged().set_sender(self))

    def on_mount(self):
        self.drag_timer = self.set_interval(0.1, self.update_drag, pause=True)

    def page_origin(self, page):
        document_width = self.virtual_size.width * self.cell[0]
        viewport_width = self.scrollable_content_region.width * self.cell[0]
        scroll_x = min(int(self.scroll_x) * self.cell[0], max(0, document_width - viewport_width))
        return (
            (document_width - self.widths[page][0]) // 2 - scroll_x,
            (self.starts[page] - int(self.scroll_y)) * self.cell[1],
        )

    def show_location(self, page, x, y):
        """Reveal a one-based SyncTeX location in PDF points."""
        if not 1 <= page <= len(self.sizes):
            raise ValueError("SyncTeX page is outside the displayed PDF.")
        index = page - 1
        self.prepare(self.cell)
        row = self.starts[index]
        column = 0
        if not self.text_mode:
            width, height = self.widths[index]
            page_width, page_height = self.sizes[index]
            left = (self.virtual_size.width * self.cell[0] - width) // 2
            region = self.scrollable_content_region
            column = (left + x * width / page_width) / self.cell[0] - region.width // 2
            row += y * height / page_height / self.cell[1] - region.height // 2
        self.scroll_to(x=column, y=row, animate=False, immediate=True, force=True)
        self.focus()

    def request_source_at(self, x, y):
        row = y + int(self.scroll_y)
        page = bisect_right(self.starts, row) - 1
        if page < 0 or row >= self.starts[page] + self.heights[page]:
            return
        if self.text_mode:
            if row not in self.text_rows:
                return
            line = self.text_lines[row]
            column = self.character_at_cell(line, x + int(self.scroll_x))
            _, spans = self.text_rows[row]
            index = next((i for start, end, i in spans if start <= column < end), None)
            if index is None:
                return
            point = self.text_layers[page].words[index].center
        else:
            left, top = self.page_origin(page)
            px = (x + 0.5) * self.cell[0] - left
            py = (y + 0.5) * self.cell[1] - top
            width, height = self.widths[page]
            if not (0 <= px < width and 0 <= py < height):
                return
            page_width, page_height = self.sizes[page]
            point = px * page_width / width, py * page_height / height
        self.post_message(self.SourceRequested(page + 1, point))

    def word_at(self, x, y, *, nearest=False):
        if not self.starts or not self.widths:
            return None
        page = max(
            0, min(len(self.starts) - 1, bisect_right(self.starts, y + float(self.scroll_y)) - 1)
        )
        layer = self.text_layers.get(page)
        if layer is None or not layer.words:
            return None
        left, top = self.page_origin(page)
        width, height = self.widths[page]
        px, py = (x + 0.5) * self.cell[0] - left, (y + 0.5) * self.cell[1] - top
        if not nearest and not (0 <= px < width and 0 <= py < height):
            return None
        px, py = px * layer.width / width, py * layer.height / height

        index, distance = layer.nearest_word(px, py)
        tolerance = max(12, self.cell[1] * layer.height / height)
        return (page, index) if nearest or distance <= tolerance**2 else None

    def on_mouse_down(self, event: events.MouseDown):
        if event.button != 1 or (self.text_mode and not event.ctrl):
            return
        point = event.get_content_offset(self)
        if point is None or not (
            0 <= point.x < self.scrollable_content_region.width
            and 0 <= point.y < self.scrollable_content_region.height
        ):
            return
        event.stop()
        event.prevent_default()
        self.focus()
        self.prepare(self.cell)
        if event.ctrl:
            self.request_source_at(point.x, point.y)
            return
        word = self.word_at(point.x, point.y)
        self.word_selection = WordSelection(word, word) if word is not None else None
        self.dragging = word is not None
        self.pointer = point
        if self.dragging:
            self.capture_mouse()
            if self.drag_timer:
                self.drag_timer.resume()
        self.mark_changed()

    def on_mouse_move(self, event: events.MouseMove):
        if self.dragging:
            event.stop()
            event.prevent_default()
            self.pointer = event.get_content_offset_capture(self)
            self.update_drag()

    def on_mouse_up(self, event: events.MouseUp):
        if self.dragging and event.button == 1:
            event.stop()
            event.prevent_default()
            self.pointer = event.get_content_offset_capture(self)
            self.update_drag()
            self.dragging = False
            if self.drag_timer:
                self.drag_timer.pause()
            self.release_mouse()
            self.post_message(self.SelectionChanged().set_sender(self))

    def update_drag(self):
        if not self.dragging or not self.is_attached or self.pointer is None:
            return
        region = self.scrollable_content_region
        if region.height < 1:
            return
        if self.pointer.y < 0:
            self.scroll_relative(y=-3, animate=False, immediate=True)
        elif self.pointer.y >= region.height:
            self.scroll_relative(y=3, animate=False, immediate=True)
        word = self.word_at(
            self.pointer.x, min(max(0, self.pointer.y), region.height - 1), nearest=True
        )
        if word is not None and self.word_selection is not None:
            selection = WordSelection(self.word_selection.anchor, word)
            if selection != self.word_selection:
                self.word_selection = selection
                self.mark_changed()

    def mark_changed(self):
        self.revision += 1
        self.prune_text_layers()
        self.post_message(self.SelectionChanged().set_sender(self))

    def action_clear_mark(self):
        self.word_selection = None
        self.native_selection = None
        if self.dragging:
            self.release_mouse()
        self.dragging = False
        if self.drag_timer:
            self.drag_timer.pause()
        if self.text_mode and self.is_attached:
            self.screen.clear_selection()
        self.revision += 1
        self.prune_text_layers()
        self.refresh()
        self.post_message(self.SelectionChanged().set_sender(self))

    def action_copy(self):
        self.post_message(self.CopyRequested())

    @staticmethod
    def character_at_cell(text, cell):
        width = 0
        for index, char in enumerate(text):
            width += get_character_cell_size(char)
            if width > cell:
                return index
        return len(text)

    def render_line(self, y):
        row = int(self.scroll_y) + y
        text = self.text_lines[row] if row < len(self.text_lines) else ""
        width = self.scrollable_content_region.width
        line = Text(text)
        if row in self.text_rows:
            page, spans = self.text_rows[row]
            marks = self.marked_words.get(page, {})
            for start, end, index in spans:
                if index in marks:
                    line.stylize("#141a29 on #dfc178", start, end)
        if self.native_selection and (span := self.native_selection.get_span(row)) is not None:
            line.stylize("black on #a9c7ff", span[0], None if span[1] < 0 else span[1])
        start = self.character_at_cell(text, int(self.scroll_x)) if self.scroll_x else 0
        return (
            Strip(list(line[start:].render(self.app.console)))
            .apply_style(self.rich_style)
            .adjust_cell_length(width, self.rich_style)
            .apply_offsets(start, row)
        )

    def frame(self, cell):
        self.prepare(cell)
        region = self.scrollable_content_region
        width, height = region.width * cell[0], region.height * cell[1]
        if self.text_mode or not self.sizes or min(width, height) < 1:
            return None
        canvas = Image.new("RGB", (width, height), "#373e4e")
        document_width = self.virtual_size.width * cell[0]
        scroll_x = min(int(self.scroll_x) * cell[0], max(0, document_width - width))
        for page in self.visible_pages():
            page_width, page_height = self.widths[page]
            x = (document_width - page_width) // 2 - scroll_x
            y = (self.starts[page] - int(self.scroll_y)) * cell[1]
            image = self.images.get(page)
            if image is None:
                draw = ImageDraw.Draw(canvas)
                draw.rectangle((x, y, x + page_width - 1, y + page_height - 1), fill="white")
                label = (
                    f"Cannot render page {page + 1}"
                    if page in self.errors
                    else f"Loading page {page + 1}…"
                )
                draw.text((x + 8, max(0, y) + 8), label, fill="black")
                continue
            left, top = max(0, -x), max(0, -y)
            right, bottom = min(page_width, width - x), min(page_height, height - y)
            if right > left and bottom > top:
                for row in range(top // self.TILE_ROWS * self.TILE_ROWS, bottom, self.TILE_ROWS):
                    tile = self.scaled_tile(page, row)
                    first, last = max(top, row), min(bottom, row + tile.height)
                    canvas.paste(
                        tile.crop((left, first - row, right, last - row)), (max(0, x), y + first)
                    )
        if self.word_selection or self.marked_words:
            overlay = Image.new("RGBA", canvas.size)
            draw = ImageDraw.Draw(overlay)
            for page in self.visible_pages():
                layer = self.text_layers.get(page)
                if layer is None:
                    continue
                x, y = self.page_origin(page)
                scale_x, scale_y = (
                    self.widths[page][0] / layer.width,
                    self.widths[page][1] / layer.height,
                )
                colors = dict.fromkeys(self.marked_words.get(page, ()), (248, 189, 62, 120))
                if self.word_selection:
                    colors.update(
                        dict.fromkeys(
                            self.word_selection.indices(page, len(layer.words)), (65, 125, 245, 105)
                        )
                    )
                for index, color in colors.items():
                    x0, y0, x1, y1 = layer.words[index].box
                    box = (
                        max(0, x + x0 * scale_x),
                        max(0, y + y0 * scale_y),
                        min(width, x + x1 * scale_x),
                        min(height, y + y1 * scale_y),
                    )
                    if box[2] > box[0] and box[3] > box[1]:
                        draw.rectangle(box, fill=color)
            canvas = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
        return canvas
