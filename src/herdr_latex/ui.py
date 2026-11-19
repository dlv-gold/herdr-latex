"""Source/PDF columns and a genuine lower Herdr terminal."""

import asyncio
import os
import subprocess
import time
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Footer, Header, Input, RichLog, Static, TextArea

from .compiler import compile_tex
from .document import ConflictError, Document, checked_file, create_file
from .files import FileSidebar
from .graphics import Graphics
from .herdr import open_terminal
from .pdf import document_text, page_image, page_sizes, page_words
from .preview import PDFView
from .synctex import pdf_location, source_location
from .watch import inputs_changed, source_snapshot


class Choice(ModalScreen[str]):
    DEFAULT_CSS = """
    Choice { align: center middle; background: $background 90%; }
    #choice { width: 76; height: auto; border: round $accent; padding: 1 2; }
    #choice Static { height: auto; margin-bottom: 1; }
    #choice Horizontal { height: auto; align: center middle; }
    #choice Button { margin: 0 1; min-width: 12; }
    """
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, message, choices):
        super().__init__()
        self.message, self.choices = message, choices

    def compose(self):
        with Vertical(id="choice"):
            yield Static(self.message, markup=False)
            with Horizontal():
                for label, value in self.choices:
                    yield Button(label, id=value)

    def on_button_pressed(self, event: Button.Pressed):
        self.dismiss(event.button.id)

    def action_cancel(self):
        self.dismiss("cancel")


class TeXTree(DirectoryTree):
    def filter_paths(self, paths):
        return [
            p
            for p in paths
            if not p.name.startswith(".") and (p.is_dir() or p.suffix.lower() == ".tex")
        ]


class FilePicker(ModalScreen[Path | None]):
    DEFAULT_CSS = """
    FilePicker { background: $background; padding: 1 2; }
    FilePicker Input { dock: top; }
    #picker-status { height: 2; dock: bottom; }
    #picker-actions { height: 3; dock: bottom; }
    #picker-actions Button { margin-right: 1; }
    """
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, directory, *, create=False):
        super().__init__()
        self.directory = directory
        self.creating = create

    def compose(self):
        yield Input(
            value=str(self.directory / "untitled.tex")
            if self.creating
            else str(self.directory) + "/",
            placeholder="Root .tex file",
            id="filename",
        )
        yield TeXTree(self.directory)
        yield Static("Select the root .tex file or enter its path.", id="picker-status")
        with Horizontal(id="picker-actions"):
            yield Button("New file", id="picker-new")
            yield Button("Open existing", id="picker-open")
            yield Button("Cancel", id="picker-cancel")

    def on_mount(self):
        self.set_mode(self.creating)

    def set_mode(self, creating):
        self.creating = creating
        self.query_one(TeXTree).display = not creating
        self.query_one("#picker-new", Button).label = "Create file" if creating else "New file"
        self.query_one("#picker-status", Static).update(
            "Enter a new filename in an existing folder. A starter document will be created; .tex is added if omitted."
            if creating
            else "Select the root .tex file, enter its path, or choose New file."
        )
        self.query_one("#filename", Input).focus()

    def choose(self, value):
        try:
            path = Path(value).expanduser()
            path = path if path.is_absolute() else self.directory / path
            self.dismiss(create_file(path) if self.creating else checked_file(path))
        except (OSError, ValueError) as exc:
            self.query_one("#picker-status", Static).update(str(exc))

    def on_input_submitted(self, event: Input.Submitted):
        self.choose(event.value)

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected):
        event.stop()
        self.choose(event.path)

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        if event.button.id == "picker-cancel":
            self.action_cancel()
        elif event.button.id == "picker-new":
            if self.creating:
                self.choose(self.query_one("#filename", Input).value)
            else:
                self.query_one("#filename", Input).value = str(self.directory / "untitled.tex")
                self.set_mode(True)
        elif event.button.id == "picker-open":
            if self.creating:
                self.query_one("#filename", Input).value = str(self.directory) + "/"
                self.set_mode(False)
            else:
                self.choose(self.query_one("#filename", Input).value)

    def action_cancel(self):
        self.dismiss(None)


class Workspace(App):
    TITLE = "Herdr LaTeX"
    CSS = """
    Screen { background: #181c24; }
    #tools { height: 3; }
    #tools Button { min-width: 9; margin-right: 1; }
    #columns { height: 1fr; }
    #source-column, #preview-column { width: 1fr; height: 1fr; }
    #source-column { border-right: solid $accent; }
    .caption { height: 1; background: #242b37; color: #c9d7e8; padding-left: 1; }
    TextArea { height: 1fr; }
    #page-tools { height: 3; }
    #page-tools Button { min-width: 5; margin-right: 1; }
    #page-label { width: 1fr; padding: 1 0; }
    #status { height: 2; color: #bac6d8; }
    #log { height: 9; border-top: solid $accent; display: none; }
    """
    BINDINGS = [
        Binding("ctrl+s", "save", "Save", priority=True),
        Binding("f4", "show_pdf", "Show in PDF", priority=True),
        Binding("f5", "compile", "Compile", priority=True),
        Binding("ctrl+o", "open", "Open", priority=True),
        Binding("ctrl+n", "new", "New file", priority=True),
        Binding("ctrl+r", "reload", "Reload", priority=True),
        Binding("f6", "terminal", "Agent shell", priority=True),
        Binding("f7", "auto", "Auto build", priority=True),
        Binding("f8", "log", "Build log", priority=True),
        Binding("f9", "files", "Files", priority=True),
        Binding("ctrl+q", "close", "Quit", priority=True),
    ]

    def __init__(
        self, path=None, *, engine="pdflatex", graphics="auto", auto_compile=True, terminal=False
    ):
        super().__init__()
        self.initial_path = path
        self.directory = (
            path.parent if path else Path(os.environ.get("HERDR_LATEX_DIRECTORY", os.getcwd()))
        )
        self.document = None
        self.root_path = None
        self.sync_pdf = None
        self.engine = engine
        self.backend = Graphics(graphics)
        self.auto_compile = auto_compile
        self.want_terminal = terminal
        self.terminal_pane = None
        self.terminal_directory = None
        self.editor = TextArea(
            show_line_numbers=True, tab_behavior="indent", soft_wrap=False, id="source"
        )
        self.preview = PDFView()
        self.files = FileSidebar(self.directory)
        self.conflict = False
        self.pdf = None
        self.page = 1
        self.pages = 0
        self.build_task = None
        self.watch_task = None
        self.page_task = None
        self.pending_build = False
        self.page_generation = 0
        self.last_page_label = ""
        self.last_frame = None
        self.last_measure = 0
        self.paint_lock = asyncio.Lock()

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal(id="tools"):
            yield Button("Files F9", id="files")
            yield Button("New file", id="new")
            yield Button("Open", id="open")
            yield Button("Save", id="save")
            yield Button("Compile F5", id="compile", variant="primary")
            yield Button("Agent shell", id="terminal")
            yield Button("Auto: on" if self.auto_compile else "Auto: off", id="auto")
            yield Button("Build log", id="log-button")
        with Horizontal(id="columns"):
            yield self.files
            with Vertical(id="source-column"):
                yield Static("LaTeX source", classes="caption", id="source-label", markup=False)
                yield self.editor
            with Vertical(id="preview-column"):
                yield Static("Compiled PDF", classes="caption")
                with Horizontal(id="page-tools"):
                    yield Static("No PDF", id="page-label")
                    yield Button(
                        "Copy",
                        id="copy-pdf",
                        disabled=True,
                        tooltip="Copy selected PDF text (Ctrl+C)",
                    )
                    yield Button("−", id="zoom-out")
                    yield Button("+", id="zoom-in")
                yield self.preview
        yield RichLog(id="log", wrap=True, markup=False, max_lines=2000)
        yield Static(
            "Choose a root .tex file. F6 opens a shell for your agent.", id="status", markup=False
        )
        yield Footer()

    @property
    def dirty(self):
        return self.document is not None and self.editor.text != self.document.text

    async def on_mount(self):
        self.set_interval(0.15, self.paint)
        if self.initial_path:
            await self.load_document(self.initial_path)
        else:
            self.action_open()

    def status(self, text):
        self.query_one("#status", Static).update(text)

    def label(self):
        if self.document:
            state = " [DISK CHANGED]" if self.conflict else " *" if self.dirty else ""
            caption = str(self.document.path) + state
            if self.document.path != self.root_path:
                caption += f"  (root: {self.root_path.name})"
            self.query_one("#source-label", Static).update(caption)

    def on_text_area_changed(self, event: TextArea.Changed):
        self.label()

    async def load_document(self, path):
        try:
            document = Document(path)
        except (OSError, ValueError) as exc:
            self.status(str(exc))
            return
        await self.cancel_work()
        self.document = document
        self.root_path = document.path
        self.sync_pdf = None
        self.directory = document.path.parent
        self.files.follow_document(document.path)
        self.editor.load_text(document.text)
        self.conflict = False
        self.pdf, self.page, self.pages = None, 1, 0
        self.preview.reset()
        self.update_page_label()
        self.last_frame = None
        async with self.paint_lock:
            self.backend.clear()
        self.label()
        self.editor.focus()
        self.status(f"Opened {path.name}. F5 compiles; F6 focuses the agent shell.")
        self.watch_task = asyncio.create_task(self.watch_project())
        if self.want_terminal and self.terminal_pane is None:
            await self.ensure_terminal(focus=False)
        if self.auto_compile:
            self.request_compile()

    def ask_discard(self, callback):
        if self.dirty:
            self.push_screen(
                Choice(
                    "You have unsaved edits. Discard them?",
                    [("Keep editing", "cancel"), ("Discard", "discard")],
                ),
                lambda result: callback() if result == "discard" else None,
            )
        else:
            callback()

    def action_open(self):
        self.ask_discard(lambda: self.push_screen(FilePicker(self.directory), self.picked))

    def action_new(self):
        self.new_in_directory(self.directory)

    def new_in_directory(self, directory):
        if isinstance(self.screen, FilePicker):
            self.screen.query_one("#filename", Input).value = str(directory / "untitled.tex")
            self.screen.set_mode(True)
            return
        self.ask_discard(lambda: self.push_screen(FilePicker(directory, create=True), self.picked))

    def action_files(self):
        self.files.display = not self.files.display
        self.query_one("#files", Button).variant = "primary" if self.files.display else "default"
        self.last_frame = None
        if self.files.display:
            self.files.file_tree.reload()
            self.files.file_tree.focus()
        else:
            self.editor.focus()

    async def on_file_sidebar_file_chosen(self, event: FileSidebar.FileChosen):
        if event.path.suffix.lower() != ".tex":
            self.status(f"{event.path.name} — select a .tex file to edit.")
            return
        if self.document and event.path.resolve() == self.document.path:
            self.editor.focus()
            return
        self.ask_discard(
            lambda: self.run_worker(
                self.load_document(event.path), group="open-document", exclusive=True
            )
        )

    def on_file_sidebar_new_file(self, event: FileSidebar.NewFile):
        self.new_in_directory(event.directory)

    def on_file_sidebar_folder_created(self, event: FileSidebar.FolderCreated):
        self.status(f"Created folder: {event.path}")

    async def picked(self, path):
        if path:
            await self.load_document(path)

    def action_reload(self):
        if self.document:
            self.ask_discard(self.reload_source)

    def reload_source(self):
        try:
            self.editor.load_text(self.document.reload())
            self.conflict = False
            self.label()
            self.status("Reloaded the disk version.")
            if self.auto_compile:
                self.request_compile()
        except (OSError, ValueError) as exc:
            self.status(f"Cannot reload: {exc}")

    def action_save(self):
        self.save_buffer()

    def save_buffer(self, *, overwrite=False, compile_after=False):
        if not self.document:
            return False
        try:
            backup = self.document.save(self.editor.text, overwrite=overwrite)
            self.conflict = False
            self.label()
            self.status(f"Saved. Disk backup: {backup}" if backup else "Saved.")
            if self.auto_compile or compile_after:
                self.request_compile()
            return True
        except ConflictError:
            self.conflict = True
            self.label()

            def resolve(result):
                if result == "reload":
                    self.reload_source()
                    if compile_after and not self.conflict:
                        self.request_compile()
                elif result == "overwrite":
                    self.save_buffer(overwrite=True, compile_after=compile_after)

            self.push_screen(
                Choice(
                    "The file changed on disk, possibly from your agent. Reload the disk version, keep editing, or overwrite with a backup of the disk version.",
                    [
                        ("Keep editing", "cancel"),
                        ("Reload disk", "reload"),
                        ("Overwrite", "overwrite"),
                    ],
                ),
                resolve,
            )
        except (OSError, ValueError) as exc:
            self.status(f"Cannot save: {exc}")
        return False

    def action_compile(self):
        if not self.document:
            self.status("Open a root .tex file first.")
        elif self.dirty or self.conflict:
            self.save_buffer(compile_after=True)
        else:
            self.request_compile()

    def request_compile(self):
        if self.document is None or self.conflict:
            return
        self.pending_build = True
        if self.build_task is None or self.build_task.done():
            self.build_task = asyncio.create_task(self.build_loop())

    async def build_loop(self):
        while self.pending_build:
            self.pending_build = False
            path = self.root_path
            self.status(f"Compiling {path.name} with {self.engine}…")
            try:
                result = await compile_tex(path, self.engine)
                log = self.query_one("#log", RichLog)
                log.clear()
                log.write(result.log)
                if result.success:
                    self.pdf = result.pdf
                    await self.load_preview()
                    self.status(
                        f"Compiled {self.pages} page(s) in {result.seconds:.1f}s. F6: shell · F8: log"
                    )
                else:
                    log.display = True
                    self.status(
                        "Compilation failed. The last successful PDF is still shown; see the build log."
                    )
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.status(f"Build/preview error: {exc}")
                self.query_one("#log", RichLog).write(str(exc))

    async def watch_project(self):
        directory = self.root_path.parent
        try:
            previous = await asyncio.to_thread(source_snapshot, directory)
            while True:
                await asyncio.sleep(0.75)
                current = await asyncio.to_thread(source_snapshot, directory)
                editing = self.document.path
                if current == previous and editing.is_relative_to(directory):
                    continue
                changed = inputs_changed(previous, current, editing)
                previous = current
                buffer_changed = self.inspect_disk()
                if (
                    self.auto_compile
                    and not self.dirty
                    and not self.conflict
                    and (buffer_changed or changed)
                ):
                    self.request_compile()
        except (OSError, ValueError) as exc:
            self.status(f"Watching unavailable: {exc}. Use Ctrl+R to reload.")

    def inspect_disk(self):
        if not self.document:
            return False
        try:
            if not self.document.changed_on_disk():
                return False
            if self.dirty:
                self.conflict = True
                self.label()
                self.status(
                    "File changed on disk while you have unsaved edits. Ctrl+S resolves the conflict; Ctrl+R reloads."
                )
            else:
                location = self.editor.cursor_location
                self.editor.load_text(self.document.reload())
                self.editor.move_cursor(location)
                self.conflict = False
                self.label()
                self.status("Reloaded external edits.")
            return True
        except (OSError, ValueError) as exc:
            self.conflict = True
            self.label()
            self.status(f"Cannot read source; buffer preserved: {exc}")
            return False

    async def load_preview(self):
        self.sync_pdf = None
        if not self.pdf:
            return
        self.page_generation += 1
        generation, pdf = self.page_generation, self.pdf
        if self.page_task and not self.page_task.done():
            self.page_task.cancel()
            await asyncio.gather(self.page_task, return_exceptions=True)
        try:
            sizes = await asyncio.to_thread(page_sizes, pdf)
            texts = None if self.backend.enabled else await asyncio.to_thread(document_text, pdf)
            if generation != self.page_generation:
                return
            self.pages = len(sizes)
            self.preview.replace(sizes, texts)
            self.preview.prepare(self.backend.cell)
            self.sync_pdf = pdf
            self.update_page_label()
            self.last_frame = None
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.status(f"PDF preview error: {exc}. Install Poppler tools.")

    async def action_show_pdf(self):
        if self.screen is not self.preview.screen:
            return
        if not self.sync_pdf:
            self.status("Compile with F5 before using SyncTeX.")
            return
        generation, document = self.page_generation, self.document
        row, col = self.editor.cursor_location
        try:
            page, x, y = await asyncio.to_thread(
                pdf_location, self.sync_pdf, self.directory, document.path, row + 1, col + 1
            )
            if generation == self.page_generation and document is self.document:
                self.preview.show_location(page, x, y)
                self.status(
                    f"{document.path.name}, line {row + 1} → page {page} in the last build."
                )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.status(str(exc))

    async def on_pdfview_source_requested(self, event: PDFView.SourceRequested):
        pdf = self.sync_pdf
        if not pdf:
            self.status("Compile with F5 before using SyncTeX.")
            return
        generation = self.page_generation
        try:
            point = event.point
            if point is None:  # Extracted text has no physical viewport coordinates.
                layer = await asyncio.to_thread(page_words, pdf, event.page)
                if not layer.words:
                    raise ValueError("This page has no extracted text to locate.")
                x0, y0, x1, y1 = layer.words[0].box
                point = ((x0 + x1) / 2, (y0 + y1) / 2)
            path, line, column = await asyncio.to_thread(
                source_location, pdf, self.directory, event.page, *point
            )
            if generation != self.page_generation:
                return

            def jump():
                if generation != self.page_generation:
                    self.status("The preview changed. Select the location again.")
                    return
                if self.document.path != path:
                    try:
                        document = Document(path)
                    except (OSError, ValueError) as exc:
                        self.status(f"Cannot open SyncTeX source {path}: {exc}")
                        return
                    self.document = document
                    self.editor.load_text(document.text)
                    self.conflict = False
                    self.label()
                self.editor.move_cursor((line - 1, column - 1), center=True)
                self.editor.focus()
                self.status(f"Page {event.page} → {path.name}, line {line} in the last build.")

            if path == self.document.path:
                jump()
            else:
                self.ask_discard(jump)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.status(str(exc))

    async def render_visible_pages(self):
        generation, pdf = self.page_generation, self.pdf
        while generation == self.page_generation:
            needed = self.preview.missing_pages()
            if not needed:
                return
            page = needed[0]
            try:
                if page not in self.preview.images or max(
                    self.preview.images[page].size
                ) + 2 < self.preview.raster_size(page):
                    image = await asyncio.to_thread(
                        page_image, pdf, page + 1, self.preview.raster_size(page)
                    )
                    if generation != self.page_generation:
                        return
                    self.preview.cache_image(page, image)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                if generation != self.page_generation:
                    return
                self.preview.errors.add(page)
                self.preview.revision += 1
                self.status(f"Cannot render PDF page {page + 1}: {exc}")
                continue
            if page not in self.preview.text_layers and page not in self.preview.text_errors:
                try:
                    words = await asyncio.to_thread(page_words, pdf, page + 1)
                    if generation != self.page_generation:
                        return
                    self.preview.cache_words(page, words)
                except (OSError, ValueError, subprocess.SubprocessError) as exc:
                    if generation != self.page_generation:
                        return
                    self.preview.text_errors.add(page)
                    self.status(f"Text selection unavailable on page {page + 1}: {exc}")

    def on_pdfview_selection_changed(self, event: PDFView.SelectionChanged):
        selected = self.preview.has_selection
        self.query_one("#copy-pdf", Button).disabled = not selected
        if selected:
            self.status(
                "PDF text selected. Press Ctrl+C or Copy to copy; Escape clears the selection."
            )

    def on_pdfview_copy_requested(self, event: PDFView.CopyRequested):
        self.action_copy_pdf()

    def action_copy_pdf(self):
        self.run_worker(self.copy_pdf_selection(), group="pdf-copy", exclusive=True)

    async def copy_pdf_selection(self):
        generation = self.page_generation
        selection = self.preview.word_selection
        try:
            if self.preview.text_mode:
                text = self.preview.selected_text()
            elif selection is not None:
                layers = {}
                for page in selection.pages:
                    layer = self.preview.text_layers.get(page)
                    if layer is None:
                        if self.pdf is None:
                            raise ValueError("Compile a PDF before copying text")
                        self.status("Preparing selected PDF text…")
                        layer = await asyncio.to_thread(page_words, self.pdf, page + 1)
                    if (
                        generation != self.page_generation
                        or selection != self.preview.word_selection
                    ):
                        return
                    layers[page] = layer
                    self.preview.cache_words(page, layer)
                text = selection.text(layers)
            else:
                text = ""
            if text:
                self.copy_to_clipboard(text)
                self.status(f"Copied {len(text)} characters from the PDF.")
            else:
                self.status("Select PDF text by dragging over it first.")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.status(f"Cannot copy PDF text: {exc}")

    def update_page_label(self):
        self.page = self.preview.current_page + 1
        label = (
            f"Page {self.page} / {self.pages} · {self.preview.zoom:.0%}" if self.pages else "No PDF"
        )
        if label != self.last_page_label:
            self.query_one("#page-label", Static).update(label)
            self.last_page_label = label

    def change_zoom(self, factor):
        self.preview.zoom = max(0.5, min(3.0, self.preview.zoom * factor))
        self.preview.prepare(self.backend.cell)
        self.last_frame = None
        self.update_page_label()

    async def paint(self):
        if self.paint_lock.locked() or not self.preview.is_attached:
            return
        async with self.paint_lock:
            try:
                if (
                    not self.preview.is_attached
                    or self.screen is not self.preview.screen
                    or not self.preview.sizes
                ):
                    self.backend.clear()
                    self.last_frame = None
                    return
                self.preview.prepare(self.backend.cell)
                self.update_page_label()
                if not self.backend.enabled:
                    return
                if time.monotonic() - self.last_measure > 1:
                    self.last_measure = time.monotonic()
                    await asyncio.to_thread(self.backend.measure)
                if not self.backend.visible:
                    return
                self.preview.prepare(self.backend.cell)
                if (
                    self.pdf
                    and self.preview.missing_pages()
                    and (self.page_task is None or self.page_task.done())
                ):
                    self.page_task = asyncio.create_task(self.render_visible_pages())
                region = self.preview.scrollable_content_region
                key = (
                    self.preview.revision,
                    region,
                    int(self.preview.scroll_x),
                    int(self.preview.scroll_y),
                    self.preview.zoom,
                    self.backend.cell,
                )
                if self.last_frame == key:
                    return
                frame = self.preview.frame(self.backend.cell)
                if frame:
                    await asyncio.to_thread(
                        self.backend.present, frame, region.x, region.y, region.width, region.height
                    )
                    self.last_frame = key
            except (OSError, ValueError, KeyError) as exc:
                self.backend.clear()
                self.backend.enabled = False
                self.status(f"PDF graphics unavailable: {exc}. Showing PDF text.")
                await self.load_preview()

    async def ensure_terminal(self, *, focus=True):
        try:
            pane = await asyncio.to_thread(
                open_terminal, self.directory, self.terminal_pane, focus=focus
            )
            if self.terminal_pane is None:
                self.terminal_directory = self.directory
            self.terminal_pane = pane
            self.status(
                f"Agent shell: {pane} in {self.terminal_directory}. Start your preferred agent there."
            )
        except (OSError, ValueError) as exc:
            self.status(f"Cannot open/focus shell: {exc}. If it was closed, reopen the workspace.")

    async def action_terminal(self):
        await self.ensure_terminal()

    def action_auto(self):
        self.auto_compile = not self.auto_compile
        self.query_one("#auto", Button).label = "Auto: on" if self.auto_compile else "Auto: off"
        if self.auto_compile and not self.dirty:
            self.request_compile()

    def action_log(self):
        log = self.query_one("#log", RichLog)
        log.display = not log.display

    async def on_button_pressed(self, event: Button.Pressed):
        actions = {
            "copy-pdf": self.action_copy_pdf,
            "files": self.action_files,
            "new": self.action_new,
            "open": self.action_open,
            "save": self.action_save,
            "compile": self.action_compile,
            "auto": self.action_auto,
            "log-button": self.action_log,
        }
        if event.button.id == "terminal":
            await self.action_terminal()
        elif event.button.id == "zoom-in":
            self.change_zoom(1.25)
        elif event.button.id == "zoom-out":
            self.change_zoom(0.8)
        elif event.button.id in actions:
            actions[event.button.id]()

    def action_close(self):
        self.ask_discard(self.exit)

    async def cancel_work(self):
        self.pending_build = False
        self.page_generation += 1
        tasks = [
            t for t in (self.build_task, self.watch_task, self.page_task) if t and not t.done()
        ]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def on_unmount(self):
        await self.cancel_work()
        async with self.paint_lock:
            self.backend.clear()
