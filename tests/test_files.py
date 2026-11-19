import asyncio

from textual.widgets import Input, Static

from herdr_latex.files import NewFolder
from herdr_latex.ui import Choice, FilePicker, Workspace


async def eventually(predicate):
    async with asyncio.timeout(5):
        while not predicate():
            await asyncio.sleep(0.05)


def child(tree, path):
    return next((node for node in tree.root.children if node.data.path == path), None)


async def test_sidebar_shows_all_files_refreshes_and_moves_up(tmp_path):
    source = tmp_path / "main.tex"
    source.write_text("source")
    for name in ("notes.md", "data.csv", ".hidden"):
        (tmp_path / name).write_text("contents")
    (tmp_path / "figures").mkdir()
    app = Workspace(source, graphics="text", auto_compile=False)
    async with app.run_test(size=(140, 40)) as pilot:
        assert not app.files.display
        await pilot.press("f9")
        assert app.files.display
        await eventually(lambda: len(app.files.file_tree.root.children) == 5)
        assert {node.data.path.name for node in app.files.file_tree.root.children} == {
            "main.tex",
            "notes.md",
            "data.csv",
            ".hidden",
            "figures",
        }
        app.files.file_tree.select_node(child(app.files.file_tree, tmp_path / "data.csv"))
        await pilot.pause()
        assert app.document.path == source
        assert "data.csv" in str(app.query_one("#status", Static).render())
        (tmp_path / "new.txt").write_text("external file")
        await pilot.click("#files-refresh")
        await eventually(lambda: child(app.files.file_tree, tmp_path / "new.txt") is not None)
        await pilot.press("f9")
        assert not app.files.display
        assert app.editor.has_focus
        await pilot.click("#files")
        assert app.files.display
        await pilot.click("#files-up")
        assert app.files.directory == tmp_path.parent
        assert app.document.path == source


async def test_create_folder_in_selection_then_new_document(tmp_path):
    source = tmp_path / "main.tex"
    source.write_text("source")
    parent = tmp_path / "chapters"
    parent.mkdir()
    existing = parent / "existing"
    existing.mkdir()
    app = Workspace(source, graphics="text", auto_compile=False)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.press("f9")
        await eventually(lambda: child(app.files.file_tree, parent) is not None)
        app.files.file_tree.move_cursor(child(app.files.file_tree, parent))
        await pilot.click("#files-new-folder")
        assert isinstance(app.screen, NewFolder)
        assert app.screen.parent_directory == parent
        app.screen.query_one(Input).value = "existing"
        await pilot.press("enter")
        assert isinstance(app.screen, NewFolder)
        assert "already exists" in str(app.screen.query_one("#folder-status", Static).render())
        app.screen.query_one(Input).value = "../escape"
        await pilot.press("enter")
        assert isinstance(app.screen, NewFolder)
        assert not (tmp_path / "escape").exists()
        app.screen.query_one(Input).value = "new chapter"
        await pilot.press("enter")
        folder = parent / "new chapter"
        await eventually(lambda: app.files.selected_directory == folder)
        assert folder.is_dir() and existing.is_dir()
        await pilot.click("#files-new-file")
        assert isinstance(app.screen, FilePicker)
        assert app.screen.creating and app.screen.directory == folder
        app.screen.query_one("#filename", Input).value = "draft"
        await pilot.press("enter")
        await eventually(lambda: app.document.path == folder / "draft.tex")
        assert app.files.directory == tmp_path
        assert source.read_text() == "source"


async def test_sidebar_open_preserves_unsaved_edits_on_cancel(tmp_path):
    source = tmp_path / "main.tex"
    source.write_text("original")
    other = tmp_path / "other.tex"
    other.write_text("other document")
    app = Workspace(source, graphics="text", auto_compile=False)
    async with app.run_test(size=(140, 40)) as pilot:
        app.editor.load_text("unsaved")
        await pilot.press("f9")
        await eventually(lambda: child(app.files.file_tree, other) is not None)
        app.files.file_tree.select_node(child(app.files.file_tree, other))
        await pilot.pause()
        assert isinstance(app.screen, Choice)
        await pilot.press("escape")
        assert app.document.path == source and app.editor.text == "unsaved"
        app.files.file_tree.select_node(child(app.files.file_tree, other))
        await pilot.pause()
        await pilot.click("#discard")
        await eventually(lambda: app.document.path == other)
        assert app.editor.text == "other document"
        assert source.read_text() == "original"


async def test_cancel_new_folder_creates_nothing(tmp_path):
    source = tmp_path / "main.tex"
    source.write_text("source")
    app = Workspace(source, graphics="text", auto_compile=False)
    async with app.run_test(size=(140, 40)) as pilot:
        await pilot.press("f9")
        await pilot.click("#files-new-folder")
        app.screen.query_one(Input).value = "cancelled"
        await pilot.press("escape")
        assert not (tmp_path / "cancelled").exists()
        assert app.document.path == source
