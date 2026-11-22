"""Adjust the horizontal split between the source editor and PDF preview."""

from textual import events
from textual.widgets import Static


class PaneDivider(Static, can_focus=True):
    ALLOW_SELECT = False
    DEFAULT_CSS = """
    PaneDivider { width: 1; height: 1fr; content-align: center middle;
        background: #3c4359; color: #c4cee0; pointer: ew-resize; }
    PaneDivider:hover, PaneDivider:focus { background: $accent; color: $background; }
    """
    BINDINGS = [
        ("left", "move(-1)", "Widen PDF"),
        ("right", "move(1)", "Widen source"),
        ("home", "balance", "Equal widths"),
    ]

    def __init__(self):
        super().__init__("⋮", id="pane-divider")
        self.tooltip = "Drag to resize · Left/Right to adjust · Home for equal widths"

    def set_divider_position(self, screen_x):
        source = self.parent.query_one("#source-column")
        preview = self.parent.query_one("#preview-column")
        available = source.region.width + preview.region.width
        if available < 2:
            return
        # Reserve some working space on each side, including in small terminals.
        minimum = min(24, max(1, available // 3))
        width = max(minimum, min(available - minimum, screen_x - source.region.x))
        # Fractional weights retain the split on sidebar and terminal resizes.
        source.styles.width = f"{width}fr"
        preview.styles.width = f"{available - width}fr"

    def action_move(self, direction: int):
        self.set_divider_position(self.region.x + direction)

    def action_balance(self):
        self.parent.query_one("#source-column").styles.width = "1fr"
        self.parent.query_one("#preview-column").styles.width = "1fr"

    def on_mouse_down(self, event: events.MouseDown):
        if event.button == 1:
            self.focus()
            self.capture_mouse()
            event.stop()

    def on_mouse_move(self, event: events.MouseMove):
        if self.app.mouse_captured is self:
            self.set_divider_position(event.screen_x)
            event.stop()

    def on_mouse_up(self, event: events.MouseUp):
        if event.button == 1 and self.app.mouse_captured is self:
            self.set_divider_position(event.screen_x)
            self.release_mouse()
            event.stop()
