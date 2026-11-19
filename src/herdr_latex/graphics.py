"""An owned Herdr graphics layer, scoped to this editor pane."""

import io
import json
import os
import socket

from .herdr import HerdrError, call


class Graphics:
    def __init__(self, mode="auto"):
        self.enabled = mode != "text"
        self.cell = (8, 16)
        self.visible = True
        self.stream = None
        self.pane = os.environ.get("HERDR_PANE_ID")
        self.layer = f"herdr-latex-{os.getpid()}"
        self.error = ""
        if self.enabled:
            try:
                self.measure()
            except (OSError, ValueError, KeyError) as exc:
                self.enabled = False
                self.error = str(exc)

    def measure(self):
        try:
            info = call("pane.graphics.info", {"pane_id": self.pane})
        except HerdrError as exc:
            if exc.code != "cell_size_unavailable":
                raise
            self.visible = False
            return self.cell
        self.visible = info.get("pane_visible", True)
        if info["cell_width_px"] and info["cell_height_px"]:
            self.cell = info["cell_width_px"], info["cell_height_px"]
        # Headless servers have no cell metrics yet. Retry when a client attaches.
        return self.cell

    def present(self, image, x, y, cols, rows):
        data = io.BytesIO()
        image.save(data, format="PNG", compress_level=1)
        payload = data.getvalue()
        if self.stream is None:
            self.stream = socket.socket(socket.AF_UNIX)
            self.stream.settimeout(2)
            self.stream.connect(os.environ["HERDR_SOCKET_PATH"])
            request = {
                "id": "graphics",
                "method": "pane.graphics.stream",
                "params": {"pane_id": self.pane, "layer_id": self.layer, "z_index": 1},
            }
            self.stream.sendall((json.dumps(request) + "\n").encode())
            with self.stream.makefile("rb", buffering=0) as reader:
                reply = json.loads(reader.readline(65536))
            if "error" in reply:
                raise ValueError(str(reply["error"]))
        header = {
            "format": "png",
            "image_width": image.width,
            "image_height": image.height,
            "data_length": len(payload),
            "placement": {
                "viewport_col": x,
                "viewport_row": y,
                "grid_cols": cols,
                "grid_rows": rows,
            },
        }
        self.stream.sendall((json.dumps(header) + "\n").encode() + payload)
        # Inline PNG frames are one-way; only file-backed frames receive an ack.

    def clear(self):
        if self.stream is not None:
            self.stream.close()
            self.stream = None
