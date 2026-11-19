"""Explicit Herdr pane integration; never target another client's focused pane."""

import json
import os
import socket
import warnings
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .document import checked_file


class HerdrError(ValueError):
    def __init__(self, error):
        super().__init__(error.get("message", str(error)))
        self.code = error.get("code")


def call(method: str, params: dict) -> dict:
    endpoint = os.environ.get("HERDR_SOCKET_PATH")
    if os.environ.get("HERDR_ENV") != "1" or not endpoint:
        raise ValueError("This operation requires a Herdr-managed terminal")
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(endpoint)
        sock.sendall(
            (json.dumps({"id": "herdr-latex", "method": method, "params": params}) + "\n").encode()
        )
        with sock.makefile("rb") as reader:
            raw = reader.readline(4 * 1024 * 1024)
    response = json.loads(raw)
    if "error" in response:
        raise HerdrError(response["error"])
    return response["result"]


def local_file(url: str) -> Path:
    parsed = urlsplit(url)
    if parsed.scheme != "file" or parsed.netloc not in {
        "",
        "localhost",
        socket.gethostname(),
        socket.getfqdn(),
    }:
        raise ValueError("Expected a local file:// TeX link")
    return checked_file(Path(unquote(parsed.path)))


def synchronize_size(pane: dict):
    """Settle initial plugin PTY geometry by reapplying its existing split ratio."""
    try:
        layout = call("layout.export", {"tab_id": pane["tab_id"]})["layout"]
        pending = [(layout["root"], [])]
        while pending:
            node, location = pending.pop()
            if node.get("type") != "split":
                continue
            for side, child in enumerate((node["first"], node["second"])):
                if child.get("pane_id") == pane["pane_id"]:
                    call(
                        "layout.set_split_ratio",
                        {"tab_id": pane["tab_id"], "path": location, "ratio": node["ratio"]},
                    )
                    return
                pending.append((child, [*location, bool(side)]))
    except (OSError, ValueError, KeyError) as exc:
        # The pane already exists; do not invite a duplicate launch on a sizing error.
        warnings.warn(f"Pane opened, but sizing could not synchronize: {exc}", stacklevel=2)


def open_pane(
    path: Path | None,
    context: dict | None = None,
    *,
    engine="pdflatex",
    graphics="auto",
    auto_compile=True,
    split=False,
    terminal=False,
) -> dict:
    context = context or {}
    pane = context.get("focused_pane_id") or os.environ.get("HERDR_PANE_ID")
    if not pane:
        raise ValueError("Open the workspace from a Herdr pane")
    directory = (
        str(path.parent)
        if path
        else context.get("focused_pane_cwd") or context.get("workspace_cwd") or os.getcwd()
    )
    if not split:
        # Herdr overlays use the active pane and reject an explicit target.
        call("pane.focus", {"pane_id": pane})
    result = call(
        "plugin.pane.open",
        {
            "plugin_id": "herdr-latex",
            "entrypoint": "editor",
            "placement": "split" if split else "overlay",
            **({"target_pane_id": pane, "direction": "right"} if split else {}),
            "focus": True,
            "cwd": directory,
            "env": {
                "HERDR_LATEX_FILE": str(path) if path else "",
                "HERDR_LATEX_DIRECTORY": directory,
                "HERDR_LATEX_TERMINAL": "1" if terminal else "0",
                "HERDR_LATEX_ENGINE": engine,
                "HERDR_LATEX_GRAPHICS": graphics,
                "HERDR_LATEX_AUTO": "1" if auto_compile else "0",
            },
        },
    )
    if split:
        synchronize_size(result["plugin_pane"]["pane"])
    return result


def open_terminal(directory: Path, existing: str | None = None, *, focus: bool = True) -> str:
    if existing:
        # A closed pane is never silently replaced with an unrelated pane.
        call("pane.get", {"pane_id": existing})
        if focus:
            call("pane.focus", {"pane_id": existing})
        return existing
    pane = os.environ.get("HERDR_PANE_ID")
    if not pane:
        raise ValueError("The agent terminal requires a Herdr pane")
    result = call(
        "pane.split",
        {
            "target_pane_id": pane,
            "direction": "down",
            "ratio": 0.72,
            "cwd": str(directory),
            "focus": focus,
            "env": {"HERDR_LATEX_ROOT": str(directory)},
        },
    )
    synchronize_size(result["pane"])
    return result["pane"]["pane_id"]
