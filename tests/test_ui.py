import asyncio
import shutil

import pytest
from textual.widgets import Input, RichLog, Static

from herdr_latex.ui import Choice, FilePicker, Workspace


async def eventually(predicate, timeout=10):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.05)


async def test_edit_save_external_reload_and_conflict(tmp_path):
    path = tmp_path / "paper.tex"
    path.write_text("original")
    app = Workspace(path, graphics="text", auto_compile=False)
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.pause(0.3)
        app.editor.load_text("human edit")
        await pilot.press("ctrl+s")
        assert path.read_text() == "human edit"
        assert not app.dirty
        path.write_text("agent edit")
        await eventually(lambda: app.editor.text == "agent edit")
        app.editor.load_text("unsaved human edit")
        path.write_text("another agent edit")
        await eventually(lambda: app.conflict)
        assert app.editor.text == "unsaved human edit"
        await pilot.press("ctrl+s")
        assert isinstance(app.screen, Choice)
        await pilot.click("#overwrite")
        assert path.read_text() == "unsaved human edit"
        assert (
            next((tmp_path / ".herdr-latex/backups").iterdir()).read_text() == "another agent edit"
        )
        assert not app.conflict


async def test_dirty_quit_open_and_reload_require_choice(tmp_path):
    path = tmp_path / "paper.tex"
    path.write_text("disk")
    app = Workspace(path, graphics="text", auto_compile=False)
    async with app.run_test(size=(120, 36)) as pilot:
        app.editor.load_text("unsaved")
        for key in ("ctrl+q", "ctrl+o", "ctrl+r"):
            await pilot.press(key)
            assert isinstance(app.screen, Choice)
            await pilot.press("escape")
            assert app.editor.text == "unsaved"
        app.editor.load_text("disk")
        await pilot.press("ctrl+o")
        assert isinstance(app.screen, FilePicker)
        await pilot.press("escape")
        await pilot.resize_terminal(55, 18)
        assert app.editor.text == "disk"


@pytest.mark.skipif(not shutil.which("latexmk"), reason="Needs TeX")
async def test_compile_scroll_and_agent_rebuild(tmp_path):
    path = tmp_path / "paper.tex"
    body = r"\par A line of text for scrolling." * 25
    source = (
        r"\documentclass{article}\begin{document}First"
        + body
        + r"\newpage Second"
        + body
        + r"\end{document}"
    )
    path.write_text(source)
    app = Workspace(path, graphics="text")
    async with app.run_test(size=(120, 36)) as pilot:
        log = app.query_one("#log", RichLog)
        assert not log.display
        await eventually(lambda: app.pages == 2 and "First" in app.preview.text)
        assert "Second" in app.preview.text
        app.preview.focus()
        await pilot.press("end")
        assert app.preview.scroll_y > 0
        old_position = app.preview.reading_position()
        path.write_text(source.replace("Second", "Agent revision"))
        await eventually(lambda: "Agent revision" in app.preview.text)
        assert app.preview.reading_position() == old_position
        assert "Agent revision" in app.editor.text
        assert not log.display
        await pilot.press("f8")
        assert log.display and log.lines
        await pilot.click("#log-button")
        assert not log.display
        app.editor.load_text(
            r"\documentclass{article}\begin{document}\undefinedcommand\end{document}"
        )
        await pilot.press("f5")
        await app.build_task
        assert log.display
        assert "Compilation failed" in str(app.query_one("#status", Static).render())
        assert "Agent revision" in app.preview.text


async def test_terminal_failure_is_visible(tmp_path, monkeypatch):
    path = tmp_path / "paper.tex"
    path.write_text("source")

    def unavailable(*args, **kwargs):
        raise ValueError("No Herdr pane")

    monkeypatch.setattr("herdr_latex.ui.open_terminal", unavailable)
    app = Workspace(path, graphics="text", auto_compile=False)
    async with app.run_test() as pilot:
        await pilot.press("f6")
        assert "No Herdr pane" in str(app.query_one("#status", Static).render())


@pytest.mark.skipif(not shutil.which("latexmk"), reason="Needs TeX")
async def test_new_from_initial_picker_creates_and_compiles(tmp_path, monkeypatch):
    monkeypatch.setenv("HERDR_LATEX_DIRECTORY", str(tmp_path))
    existing = tmp_path / "existing.tex"
    existing.write_text("keep this")
    app = Workspace(graphics="text")
    async with app.run_test(size=(120, 36)) as pilot:
        await pilot.click("#picker-new")
        picker = app.screen
        assert isinstance(picker, FilePicker) and picker.creating
        picker.query_one("#filename", Input).value = str(existing)
        picker.query_one("#filename", Input).focus()
        await pilot.press("enter")
        assert app.screen is picker
        assert "already exists" in str(picker.query_one("#picker-status", Static).render())
        assert existing.read_text() == "keep this"
        picker.query_one("#filename", Input).value = "new paper"
        await pilot.press("enter")
        await eventually(lambda: app.document is not None)
        assert app.document.path == tmp_path / "new paper.tex"
        assert app.editor.text == app.document.path.read_text()
        assert not app.dirty
        await eventually(lambda: app.pages == 1 and "Start writing here." in app.preview.text)


async def test_new_shortcut_preserves_unsaved_buffer_on_cancel(tmp_path):
    path = tmp_path / "original.tex"
    path.write_text("original")
    app = Workspace(path, graphics="text", auto_compile=False)
    async with app.run_test(size=(120, 36)) as pilot:
        app.editor.load_text("unsaved work")
        await pilot.press("ctrl+n")
        assert isinstance(app.screen, Choice)
        await pilot.press("escape")
        assert app.editor.text == "unsaved work"
        await pilot.press("ctrl+n")
        await pilot.click("#discard")
        assert isinstance(app.screen, FilePicker) and app.screen.creating
        await pilot.press("escape")
        assert app.editor.text == "unsaved work"
        assert path.read_text() == "original"
        assert not (tmp_path / "untitled.tex").exists()
