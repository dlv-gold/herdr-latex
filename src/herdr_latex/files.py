"""Optional folder browser and explicit creation of folders."""

from pathlib import Path

from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Input, Static


class NewFolder(ModalScreen[Path | None]):
    DEFAULT_CSS = """
    NewFolder { align: center middle; background: $background 90%; }
    #folder-dialog { width: 70; max-width: 95%; height: auto; border: round $accent; padding: 1 2; }
    #folder-dialog Static { height: auto; margin-bottom: 1; }
    #folder-dialog Horizontal { height: 3; margin-top: 1; }
    #folder-dialog Button { margin-right: 1; }
    """
    BINDINGS = [("escape", "cancel", "Cancel")]

    def __init__(self, parent: Path):
        super().__init__()
        self.parent_directory = parent

    def compose(self):
        with Vertical(id="folder-dialog"):
            yield Static(f"New folder in {self.parent_directory}", markup=False)
            yield Input(placeholder="Folder name", id="folder-name")
            yield Static("", id="folder-status", markup=False)
            with Horizontal():
                yield Button("Create folder", id="folder-create", variant="primary")
                yield Button("Cancel", id="folder-cancel")

    def on_mount(self):
        self.query_one(Input).focus()

    def create(self):
        name = self.query_one(Input).value.strip()
        if not name or name in {".", ".."} or Path(name).name != name:
            self.query_one("#folder-status", Static).update("Enter a folder name, without a path.")
            return
        path = self.parent_directory / name
        try:
            path.mkdir()
        except FileExistsError:
            self.query_one("#folder-status", Static).update(
                "A file or folder with that name already exists."
            )
        except (OSError, ValueError) as exc:
            self.query_one("#folder-status", Static).update(f"Cannot create folder: {exc}")
        else:
            self.dismiss(path)

    def on_input_submitted(self, event: Input.Submitted):
        event.stop()
        self.create()

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        if event.button.id == "folder-create":
            self.create()
        elif event.button.id == "folder-cancel":
            self.action_cancel()

    def action_cancel(self):
        self.dismiss(None)


class FileSidebar(Vertical):
    DEFAULT_CSS = """
    FileSidebar { display: none; width: 26; min-width: 21; max-width: 32%; height: 1fr; background: $surface; border-right: solid #3c4359; }
    #files-path { height: 1; background: $panel; color: $accent; text-style: bold; padding-left: 1; }
    #files-actions, #files-navigation { height: 1; }
    #files-actions Button { min-width: 6; width: 1fr; height: 1; padding: 0; }
    #files-new-folder { min-width: 12; }
    #files-navigation Button { min-width: 4; width: 1fr; height: 1; padding: 0; }
    #files-tree { height: 1fr; }
    """

    class FileChosen(Message):
        def __init__(self, path: Path):
            super().__init__()
            self.path = path

    class NewFile(Message):
        def __init__(self, directory: Path):
            super().__init__()
            self.directory = directory

    class FolderCreated(Message):
        def __init__(self, path: Path):
            super().__init__()
            self.path = path

    def __init__(self, directory: Path):
        super().__init__(id="files-sidebar")
        self.directory = directory.expanduser().resolve()

    @property
    def file_tree(self) -> DirectoryTree:
        return self.query_one("#files-tree", DirectoryTree)

    def compose(self):
        caption = Static("Project", id="files-path")
        caption.tooltip = str(self.directory)
        yield caption
        yield DirectoryTree(self.directory, id="files-tree")
        with Horizontal(id="files-actions"):
            yield Button("New file", id="files-new-file", compact=True)
            yield Button("New folder", id="files-new-folder", compact=True)
        with Horizontal(id="files-navigation"):
            yield Button("Up", id="files-up", compact=True)
            yield Button("Refresh", id="files-refresh", compact=True)

    @property
    def selected_directory(self) -> Path:
        node = self.file_tree.cursor_node
        path = node.data.path if node and node.data else self.directory
        return path if path.is_dir() else path.parent

    def set_directory(self, directory: Path):
        directory = directory.expanduser().resolve()
        if directory != self.directory:
            self.directory = directory
            self.file_tree.path = directory
            self.query_one("#files-path", Static).tooltip = str(directory)

    def follow_document(self, path: Path):
        # Keep the project tree when opening a document in a nested folder.
        if not path.is_relative_to(self.directory):
            self.set_directory(path.parent)

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected):
        event.stop()
        self.post_message(self.FileChosen(event.path))

    async def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        if event.button.id == "files-new-folder":
            self.app.push_screen(NewFolder(self.selected_directory), self.folder_created)
        elif event.button.id == "files-new-file":
            self.post_message(self.NewFile(self.selected_directory))
        elif event.button.id == "files-up":
            self.set_directory(self.directory.parent)
            self.file_tree.focus()
        elif event.button.id == "files-refresh":
            await self.file_tree.reload()
            self.file_tree.focus()

    async def folder_created(self, path: Path | None):
        if path is None:
            return
        node = self.file_tree.cursor_node
        if node and node.data and node.data.path == path.parent:
            node.expand()
        await self.file_tree.reload()
        pending = [self.file_tree.root]
        while pending:
            node = pending.pop()
            if node.data and node.data.path == path:
                node.expand()
                # Reload/expansion invalidates row numbers until the next render.
                self.file_tree.call_after_refresh(self.file_tree.move_cursor, node)
                self.file_tree.focus()
                break
            pending.extend(node.children)
        self.post_message(self.FolderCreated(path))
