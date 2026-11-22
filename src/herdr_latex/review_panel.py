"""Inline editor for one draft, anchored to its original PDF passage."""

from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.widgets import Button, Static, TextArea


class ReviewPanel(Vertical):
    DEFAULT_CSS = """
    ReviewPanel { height: 6; max-height: 50%; background: $surface; border-top: solid $accent; }
    #review-quote { height: 1; color: $accent; padding: 0 1; text-overflow: ellipsis; }
    #review-message { height: 1fr; border: none; padding: 0 1; }
    #review-actions { height: 1; }
    #review-actions Button { min-width: 1; width: auto; }
    """
    BINDINGS = [("escape", "cancel", "Cancel"), ("ctrl+enter", "save", "Save comment")]

    class Finished(Message):
        def __init__(self, panel, message):
            super().__init__()
            self.panel = panel
            self.message = message

    def __init__(self, root, passages, quote, source):
        super().__init__()
        self.root_path = root
        self.passages = passages
        self.quote = quote
        self.source = source
        self.input = TextArea(placeholder="What should change here?", id="review-message")

    def compose(self):
        self.border_title = f"Comment · {self.root_path.name} · p. {self.passages[0].page}"
        excerpt = Static(" ".join(self.quote.split()), id="review-quote", markup=False)
        yield excerpt
        yield self.input
        with Horizontal(id="review-actions"):
            yield Button(
                "Save comment", id="review-save", compact=True, variant="primary", disabled=True
            )
            yield Button("Cancel", id="review-cancel", compact=True)

    def on_text_area_changed(self, event: TextArea.Changed):
        event.stop()
        self.query_one("#review-save", Button).disabled = not event.text_area.text.strip()

    def action_cancel(self):
        self.post_message(self.Finished(self, None))

    def action_save(self):
        if message := self.input.text.strip():
            self.post_message(self.Finished(self, message))

    def on_button_pressed(self, event: Button.Pressed):
        event.stop()
        if event.button.id == "review-save":
            self.action_save()
        else:
            self.action_cancel()
