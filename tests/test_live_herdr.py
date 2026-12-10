"""Opt-in integration owning its server, registry, config and terminal panes."""

import os
import shutil
import subprocess
import tempfile
import time
import tomllib
from pathlib import Path

import pytest
from PIL import Image

from herdr_latex.graphics import Graphics
from herdr_latex.herdr import call, open_pane

pytestmark = pytest.mark.skipif(
    os.environ.get("HERDR_LATEX_LIVE_TEST") != "1", reason="Opt-in isolated Herdr integration"
)


def eventually(check, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.1)
    raise AssertionError("Isolated Herdr did not reach the expected state")


@pytest.mark.parametrize("split", [False, True])
def test_workspace_shell_and_graphics(monkeypatch, split):
    binary = shutil.which("herdr")
    assert binary
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="hlx-") as directory:
        temp = Path(directory)
        env = {key: value for key, value in os.environ.items() if not key.startswith("HERDR_")}
        env.update(
            XDG_CONFIG_HOME=str(temp / "config"),
            XDG_STATE_HOME=str(temp / "state"),
            XDG_DATA_HOME=str(temp / "data"),
            XDG_CACHE_HOME=str(temp / "cache"),
            SHELL="/bin/sh",
            TERM="xterm-256color",
        )
        config = temp / "config/herdr"
        config.mkdir(parents=True)
        (config / "config.toml").write_text(
            'onboarding=false\n[terminal]\ndefault_shell="/bin/sh"\nshell_mode="non_login"\nkitty_graphics=true\n'
        )
        subprocess.run(
            [binary, "plugin", "link", str(root)],
            env=env,
            capture_output=True,
            check=True,
            timeout=15,
        )
        endpoint = config / "sessions/latex-test/herdr.sock"
        monkeypatch.setenv("HERDR_ENV", "1")
        monkeypatch.setenv("HERDR_SOCKET_PATH", str(endpoint))
        server = subprocess.Popen(
            [binary, "--session", "latex-test", "server"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        backend = None
        try:
            eventually(lambda: call("ping", {}))
            project = temp / "paper"
            project.mkdir()
            path = project / "main.tex"
            shutil.copyfile(root / "examples/main.tex", path)
            source = call("workspace.create", {"cwd": str(project)})["root_pane"]
            original_layout = call("layout.export", {"tab_id": source["tab_id"]})["layout"]["root"]
            result = open_pane(path, {"focused_pane_id": source["pane_id"]})
            editor = result["plugin_pane"]["pane"]
            monkeypatch.setenv("HERDR_PANE_ID", editor["pane_id"])

            def panes():
                return call("pane.list", {"workspace_id": source["workspace_id"]})["panes"]

            eventually(lambda: len(panes()) == 2)

            def screen():
                return call(
                    "pane.read",
                    {"pane_id": editor["pane_id"], "source": "visible", "format": "text"},
                )["read"]["text"]

            eventually(lambda: "Compiled PDF" in screen())
            eventually(lambda: (project / ".herdr-latex/main/preview.pdf").exists())
            eventually(lambda: "page(s) in" in screen())
            call("pane.send_keys", {"pane_id": editor["pane_id"], "keys": ["ctrl+f4"]})
            eventually(lambda: "Select a PDF word" in screen())
            assert any(p["terminal_id"] == source["terminal_id"] for p in panes())
            manifest = tomllib.loads((root / "herdr-plugin.toml").read_text())
            assert manifest["panes"][0]["placement"] == "overlay"
            assert call("layout.export", {"tab_id": source["tab_id"]})["layout"]["zoomed"]
            # Closing the default same-window view restores the original layout.
            subprocess.run(
                [binary, "pane", "send-keys", editor["pane_id"], "ctrl+q"],
                env={**env, "HERDR_SOCKET_PATH": str(endpoint), "HERDR_ENV": "1"},
                check=True,
                capture_output=True,
                timeout=10,
            )
            eventually(lambda: len(panes()) == 1)
            assert (
                call("layout.export", {"tab_id": source["tab_id"]})["layout"]["root"]
                == original_layout
            )
            # Both opening modes leave the terminal optional.
            result = open_pane(path, {"focused_pane_id": source["pane_id"]}, split=split)
            editor = result["plugin_pane"]["pane"]
            monkeypatch.setenv("HERDR_PANE_ID", editor["pane_id"])
            eventually(lambda: "Compiled PDF" in screen())
            assert len(panes()) == 2
            # F6 explicitly opens the optional terminal.
            subprocess.run(
                [binary, "pane", "send-keys", editor["pane_id"], "f6"],
                env={**env, "HERDR_SOCKET_PATH": str(endpoint), "HERDR_ENV": "1"},
                check=True,
                capture_output=True,
                timeout=10,
            )
            eventually(lambda: len(panes()) == 3)
            assert not call("layout.export", {"tab_id": source["tab_id"]})["layout"]["zoomed"]
            shell = next(
                p for p in panes() if p["pane_id"] not in {source["pane_id"], editor["pane_id"]}
            )
            call("pane.send_text", {"pane_id": shell["pane_id"], "text": "pwd\n"})
            eventually(
                lambda: (
                    str(project)
                    in call(
                        "pane.read",
                        {
                            "pane_id": shell["pane_id"],
                            "source": "recent_unwrapped",
                            "format": "text",
                        },
                    )["read"]["text"]
                )
            )
            # Send a real PNG through the same graphics API used by the preview.
            backend = Graphics()
            assert backend.enabled, backend.error
            backend.present(Image.new("RGB", (80, 32), "white"), 1, 1, 10, 2)
            # Use a second request as a server synchronization point.
            call("ping", {})
            assert backend.stream is not None
            subprocess.run(
                [binary, "pane", "send-keys", editor["pane_id"], "f6"],
                env={**env, "HERDR_SOCKET_PATH": str(endpoint), "HERDR_ENV": "1"},
                check=True,
                capture_output=True,
                timeout=10,
            )
            assert len(panes()) == 3  # F6 reuses the shell rather than spawning another.
        finally:
            if "editor" in locals():
                print(
                    "EDITOR",
                    call(
                        "pane.read",
                        {
                            "pane_id": editor["pane_id"],
                            "source": "recent_unwrapped",
                            "format": "text",
                        },
                    )["read"]["text"][-5000:],
                )
                print("PLUGIN LOG", call("plugin.log.list", {"plugin_id": "herdr-latex"}))
            if backend:
                backend.clear()
            subprocess.run(
                [binary, "--session", "latex-test", "server", "stop"],
                env=env,
                capture_output=True,
                timeout=10,
            )
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.terminate()  # Only this test's isolated child server.
                server.wait(timeout=5)
