import pytest

from herdr_latex.cli import main
from herdr_latex.ui import Workspace


def test_new_cli_creates_then_refuses_to_overwrite(tmp_path, monkeypatch):
    path = tmp_path / "paper"
    opened = []
    monkeypatch.setattr(Workspace, "run", lambda self: opened.append(self.initial_path))
    monkeypatch.setattr("sys.argv", ["herdr-latex", "--new", "--graphics", "text", str(path)])
    main()
    created = path.with_suffix(".tex")
    assert opened == [created]
    created.write_text("keep my edits")
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 1
    assert created.read_text() == "keep my edits"


@pytest.mark.parametrize("option, split", [(None, False), ("--split", True), ("--pane", True)])
def test_action_uses_same_window_unless_split_requested(monkeypatch, option, split):
    opened = []

    def open_workspace(path, context, **options):
        opened.append(options)
        return {}

    monkeypatch.delenv("HERDR_LATEX_FILE", raising=False)
    monkeypatch.setattr("herdr_latex.cli.open_pane", open_workspace)
    monkeypatch.setattr("sys.argv", ["herdr-latex", "--action", *([option] if option else [])])
    main()
    assert opened[0]["split"] is split
    assert opened[0]["terminal"] is False


def test_action_can_explicitly_request_terminal(monkeypatch):
    opened = []
    monkeypatch.delenv("HERDR_LATEX_FILE", raising=False)
    monkeypatch.setattr(
        "herdr_latex.cli.open_pane", lambda *args, **options: opened.append(options)
    )
    monkeypatch.setattr("sys.argv", ["herdr-latex", "--action", "--terminal"])
    main()
    assert opened[0]["terminal"] is True
