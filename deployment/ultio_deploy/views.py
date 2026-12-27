"""Deployment confirmations, display controls and the live resource monitor."""

import asyncio

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Checkbox, Label, RichLog, Static

from .monitor import INTERVAL, Snapshot, report, sample
from .operations import ACTIONS


class Decision(ModalScreen[bool]):
    def __init__(self, question: str, yes: str, no: str):
        super().__init__()
        self.question = question
        self.yes = yes
        self.no = no

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Static(self.question, markup=False)
            with Horizontal():
                yield Button(self.no, id="no")
                yield Button(self.yes, variant="error", id="yes")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class DisplayOptions(ModalScreen):
    """Adjust spacing and log scrolling without leaving the current panel."""

    BINDINGS = (("escape", "dismiss", "Close"),)

    def compose(self) -> ComposeResult:
        with Vertical():
            yield Label("Display options", classes="title")
            yield Checkbox("Compact layout", self.app.default_screen.has_class("compact"), id="compact")
            yield Checkbox("Follow live output", self.app.query_one(RichLog).auto_scroll, id="follow")
            yield Button("Done", variant="primary")

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if event.checkbox.id == "compact":
            self.app.default_screen.set_class(event.value, "compact")
        else:
            self.app.query_one(RichLog).auto_scroll = event.value

    def on_button_pressed(self) -> None:
        self.dismiss()


class ResourceMonitor(ModalScreen):
    """Poll only while the monitor is open. Keep each sample off the Textual event loop."""

    BINDINGS = (("escape", "dismiss", "Back"),)

    def __init__(self, project: str | None):
        super().__init__()
        self.project = project
        self.scope = project
        self.snapshot: Snapshot | None = None
        self.sampling = False
        self.by_cpu = False

    def compose(self) -> ComposeResult:
        yield Static(f"ULTIO    /    Resources    ·    Every {INTERVAL}s", id="meter-title")
        with VerticalScroll():
            yield Static("Reading server and container usage…", id="usage", markup=False)
        with Horizontal():
            yield Button("This stack", id="this-stack", disabled=not self.project)
            yield Button("All stacks", id="all-stacks")
            yield Button("Sort by CPU", id="sort-usage")
            yield Button("Back", id="close-monitor")

    def on_mount(self) -> None:
        self._select_scope(self.scope)
        self.set_interval(INTERVAL, self._poll)

    def _select_scope(self, scope: str | None) -> None:
        self.scope = scope
        self.snapshot = None
        self.query_one("#usage", Static).update("Reading server and container usage…")
        self.query_one("#this-stack", Button).variant = "primary" if scope else "default"
        self.query_one("#all-stacks", Button).variant = "default" if scope else "primary"
        self._poll()

    def _poll(self) -> None:
        if not self.sampling:
            self.sampling = True
            self._read(self.scope)

    @work
    async def _read(self, scope: str | None) -> None:
        try:
            snapshot = await asyncio.to_thread(sample, scope)
        except (OSError, ValueError, RuntimeError) as error:
            if self.scope == scope:
                self.snapshot = None
                self.query_one("#usage", Static).update(f"{error}\nRetrying automatically…")
        else:
            if self.scope == scope:
                self.snapshot = snapshot
                self._render_usage()
        finally:
            self.sampling = False
        if self.scope != scope:
            self._poll()

    def _render_usage(self) -> None:
        if self.snapshot:
            self.query_one("#usage", Static).update(report(self.snapshot, self.by_cpu))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "close-monitor":
            self.dismiss()
        elif event.button.id == "sort-usage":
            self.by_cpu = not self.by_cpu
            event.button.label = "Sort by RAM" if self.by_cpu else "Sort by CPU"
            self._render_usage()
        else:
            self._select_scope(self.project if event.button.id == "this-stack" else None)


class OperationsMenu(ModalScreen[str]):
    BINDINGS = (("escape", "dismiss", "Back"),)

    def compose(self) -> ComposeResult:
        yield Static("ULTIO    /    Server operations    ·    Esc to return", id="ops-title")
        with VerticalScroll():
            for action, label in ACTIONS.items():
                if action != "maintain":
                    yield Button(label, id="ops-" + action)
            yield Button("Back", id="ops-back")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        action = event.button.id.removeprefix("ops-")
        self.dismiss(None if action == "back" else action)
