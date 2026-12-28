"""Compose the dashboard, installer forms, review and live output panels."""

import os
import platform
import shutil
import socket
from collections import deque
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Self

from rich.cells import cell_len
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.selection import Selection
from textual.strip import Strip
from textual.widgets import (
    Button,
    Checkbox,
    Input,
    Label,
    ProgressBar,
    RichLog,
    Select,
    SelectionList,
    Static,
)

from .config import BRANCH, MAJOR, REPO, Site
from .workflow import MODES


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


def dashboard() -> ComposeResult:
    with VerticalScroll(id="home"):
        yield Label("Development bench", classes="title")
        yield Static(id="overview", markup=False)
        yield Label("Services", classes="title")
        yield Static("Checking connections…", id="services", markup=False)
        with Horizontal():
            yield Button("Set up", id="new", variant="primary")
            yield Button("Start bench", id="start")
            yield Button("Switch refs", id="switch")
            yield Button("Refresh", id="refresh")


def inspect_bench(bench: Path) -> str:
    apps = bench / "sites/apps.txt"
    count = len(apps.read_text().splitlines()) if apps.is_file() else 0
    names = sorted(p.parent.name for p in (bench / "sites").glob("*/site_config.json"))
    status = "Existing" if (bench / "apps").is_dir() else "New"
    return (
        f"{status}   {bench}\nFrappe target {MAJOR}   ·   Python {platform.python_version()}   ·   "
        f"{count} registered apps\nSites   {', '.join(names) or 'None yet'}"
    )


def connections(db: str) -> str:
    results = []
    for host, port in ((db, 3306 if db == "mariadb" else 5432), ("redis-cache", 6379), ("redis-queue", 6379)):
        try:
            with socket.create_connection((host, port), timeout=1):
                state = "reachable"
        except OSError:
            state = "unreachable"
        results.append(f"{host:<17} {state}")
    for name in ("bench", "node", "git", "uv"):
        results.append(f"{name:<17} {shutil.which(name) or 'missing'}")
    return "\n".join(results)


def setup(available: dict[str, Site]) -> ComposeResult:
    with VerticalScroll(id="setup"):
        yield Label("What do you want to do?", classes="title")
        yield Select(
            [(text, key) for key, text in MODES.items() if key != "start"],
            allow_blank=False,
            value="install",
            id="mode",
        )
        yield Label("Site profiles", id="site-label", classes="title")
        yield SelectionList(
            *[(f"{name}   ·   {site.site_name}", name, True) for name, site in available.items()],
            id="profiles",
        )
        yield Input("clean.localhost", placeholder="Site name", id="clean")
        yield Checkbox(
            "Run setup wizard with demo data", os.getenv("WAIT_FOR_INITIAL_SETUP", "1") == "1", id="wizard"
        )
        yield Checkbox("Start Bench after setup", True, id="auto")
        yield Static(id="app-count")
        with Horizontal():
            yield Button("Choose apps", id="choose")
            yield Button("Review", id="preview", variant="primary")
    with Vertical(id="apps"):
        yield Label("Applications to fetch", classes="title")
        yield Input(placeholder="Search by name or branch", id="search")
        yield SelectionList(id="catalog")
        with Horizontal():
            yield Button("Select all", id="all")
            yield Button("Clear", id="clear")
            yield Button("Done", id="done", variant="primary")


def switch_refs(available: dict[str, Site]) -> ComposeResult:
    choices = [(f"{name}.json   ·   {site.site_name}", name) for name, site in available.items() if site.apps]
    with VerticalScroll(id="git"):
        yield Label("Switch app branches and tags", classes="title")
        yield Static("Existing repositories only. No installation, build or migration.")
        yield Select(
            choices,
            prompt="Choose one site JSON file" if choices else "No site profiles with app refs",
            value=choices[0][1] if len(choices) == 1 else Select.NULL,
            disabled=not choices,
            id="ref-profile",
        )
        yield Static(id="ref-targets", markup=False)
        yield Checkbox("Fetch branches and tags first", True, id="fetch")
        yield Checkbox("Continue if a repository fails", False, id="continue")
        yield Button("Review", id="review-refs", variant="primary")


def settings(bench: Path) -> ComposeResult:
    with VerticalScroll(id="settings"):
        yield Label("Bench directory", classes="title")
        yield Input(str(bench), id="bench")
        yield Label("Database", classes="title")
        yield Select(
            [("MariaDB", "mariadb"), ("PostgreSQL", "postgresql")],
            value=os.getenv("DB_TYPE", "mariadb"),
            allow_blank=False,
            id="db",
        )
        yield Label("Administrator password", classes="title")
        yield Input(os.getenv("ADMIN_PASSWORD", "admin"), password=True, id="password")
        yield Label("New bench only", classes="title")
        yield Label("Frappe repository and branch")
        yield Input(REPO, placeholder="Frappe repository", id="repo")
        yield Input(BRANCH, placeholder="Frappe branch", id="branch")
        yield Input(placeholder="Optional pyenv version or Python path", id="python")
        yield Input(placeholder="Optional installed Node version", id="node")
        yield Checkbox("Verbose bench init", id="verbose")
        yield Button("Back to setup", id="save", variant="primary")


class OutputLog(RichLog):
    """Keep plain output for copying and expose rendered rows to Textual's mouse selection."""

    def __init__(self) -> None:
        super().__init__(wrap=True, max_lines=5000, min_width=1, id="output")
        self._plain_lines: deque[str] = deque(maxlen=self.max_lines)

    def write_output(self, text: Text) -> None:
        self._plain_lines.extend(text.plain.split("\n"))
        self.write(text)

    def clear(self) -> Self:
        self._plain_lines.clear()
        return super().clear()

    @staticmethod
    def _log_path(bench: Path) -> Path:
        # A failed initialization may leave no bench directory.
        state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        key = sha256(os.fsencode(bench)).hexdigest()
        return state / "ultio" / f"{key}.log"

    def save(self, bench: Path, result: str) -> None:
        path = self._log_path(bench)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as log:
            log.write(result + "\n")
            log.write("\n".join(self._plain_lines))
        Path(log.name).replace(path)

    def restore(self, bench: Path) -> str:
        self.clear()
        path = self._log_path(bench)
        if not path.is_file():
            return "No saved run for this bench"
        result, _, output = path.read_text(encoding="utf-8").partition("\n")
        if output:
            self.write_output(Text(output))
        return f"Last run · {result}"

    def copy_logs(self) -> None:
        if self._plain_lines:
            self.app.copy_to_clipboard("\n".join(self._plain_lines))
            self.notify("Logs copied")
        else:
            self.notify("No logs to copy")

    def get_selection(self, selection: Selection) -> tuple[str, str]:
        selected = []
        for y, line in enumerate(self.lines):
            if span := selection.get_span(y):
                start, end = span
                selected.append(line.text[start : None if end == -1 else end])
        return "\n".join(selected), "\n"

    def render_line(self, y: int) -> Strip:
        """Map screen cells to log rows and highlight the selected characters."""
        line = super().render_line(y)
        x, scroll_y = self.scroll_offset
        row = scroll_y + y
        if self.text_selection and (span := self.text_selection.get_span(row)):
            start, end = span
            text = line.text
            start = max(0, start - x)
            end = len(text) if end == -1 else max(start, end - x)
            highlighted = Strip([Segment(text[start:end], self.rich_style + Style(reverse=True))])
            left, right = cell_len(text[:start]), cell_len(text[:end])
            line = Strip.join((line.crop(0, left), highlighted, line.crop(right)))
        return line.apply_offsets(x, row)


def execution() -> ComposeResult:
    with Vertical(id="review"):
        yield Label("Review changes", classes="title")
        with VerticalScroll():
            yield Static(id="summary", markup=False)
        with Horizontal():
            yield Button("Back", id="back")
            yield Button("Run", id="execute", variant="primary")
    with Vertical(id="logs"):
        yield Label("", id="status", classes="title", markup=False)
        yield ProgressBar(show_eta=False, id="progress")
        yield OutputLog()
        yield Static("", id="live-line", markup=False)
        with Horizontal():
            yield Button("Stop", id="stop", variant="error", disabled=True)
            yield Button("Copy logs", id="copy-logs")
            yield Button("Review again", id="retry", disabled=True)
            yield Button("Dashboard", id="home-btn")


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

    def on_button_pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss()
