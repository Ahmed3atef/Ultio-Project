"""Navigate the Textual panels and deliver worker progress to the terminal."""

from pathlib import Path
from queue import Queue
from time import monotonic
from typing import ClassVar

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    Button,
    Checkbox,
    ContentSwitcher,
    Footer,
    Input,
    Label,
    ProgressBar,
    Select,
    SelectionList,
    Static,
)

from . import views
from .config import CATALOG, MAJOR, Site, catalog, profiles
from .runner import Cancelled, Runner
from .themes import CUSTOM_THEMES, NEXT_THEME
from .workflow import Plan

NAV = {
    "home": "Dashboard",
    "setup": "Setup",
    "apps": "Applications",
    "git": "Switch refs",
    "settings": "Settings",
    "logs": "Logs",
}


class Ultio(App):
    CSS_PATH = "ui.tcss"
    BINDINGS: ClassVar = [
        ("f2", "review", "Review"),
        ("f3", "logs", "Logs"),
        ("f4", "theme", "Theme"),
        ("f5", "display_options", "Display"),
        ("ctrl+q", "quit", "Quit"),
    ]

    def __init__(self, bench: Path, apps_file: Path = CATALOG):
        super().__init__()
        for theme in CUSTOM_THEMES:
            self.register_theme(theme)
        self.bench = bench
        self.catalog = catalog(apps_file)
        self.profiles = profiles()
        self.selected = {app.folder for app in self.catalog}
        self.visible_apps = set()
        self.plan = None
        self.runner = None
        self._log_bench = None
        self.started = 0.0
        self.step = ""

    def compose(self) -> ComposeResult:
        yield Static(f"ULTIO    /    Frappe {MAJOR}", id="brand")
        with Horizontal(id="body"):
            with Vertical(id="nav"):
                for key, title in NAV.items():
                    yield Button(title, id=f"nav-{key}")
            with ContentSwitcher(initial="home"):
                yield from views.dashboard()
                yield from views.setup(self.profiles)
                yield from views.switch_refs(self.profiles)
                yield from views.settings(self.bench)
                yield from views.execution()
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#live-line").display = False
        self._filter("")
        self._show("home")
        self.set_interval(1, self._clock)

    def _show(self, page: str) -> None:
        if self.runner:
            page = "logs"
        elif page == "setup" and self.query_one("#mode", Select).value == "switch-refs":
            page = "git"
        self.query_one(ContentSwitcher).current = page
        for key in NAV:
            self.query_one(f"#nav-{key}").set_class(page == key, "active")
        if page == "home":
            bench = Path(self._input("bench")).expanduser().resolve()
            self.query_one("#overview", Static).update(views.inspect_bench(bench))
            self.query_one("#start").disabled = not (bench / "apps").is_dir()
            self._health(str(self.query_one("#db", Select).value))
        if page == "setup":
            self._mode()
        if page == "git":
            self._ref_targets()
        if page == "logs" and not self.runner:
            self._restore_logs()
        focus = {
            "home": "new",
            "setup": "mode",
            "git": "ref-profile",
            "apps": "search",
            "settings": "bench",
            "review": "back",
            "logs": "output",
        }
        self.query_one("#" + focus[page]).focus()

    @work(thread=True, exclusive=True, group="health")
    def _health(self, db: str) -> None:
        self.call_from_thread(self.query_one("#services", Static).update, views.connections(db))

    def _input(self, key: str) -> str:
        return self.query_one("#" + key, Input).value

    def _checked(self, key: str) -> bool:
        return self.query_one("#" + key, Checkbox).value

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "mode":
            if event.value == "switch-refs" and self.query_one(ContentSwitcher).current == "setup":
                self._show("git")
            else:
                self._mode()
        elif event.select.id == "ref-profile":
            self._ref_targets()

    def _ref_targets(self) -> None:
        site = self.profiles.get(str(self.query_one("#ref-profile", Select).value))
        targets = "\n".join(f"{app.name}   →   {app.branch}" for app in site.apps) if site else ""
        self.query_one("#ref-targets", Static).update(targets)
        self.query_one("#review-refs").disabled = not site

    def _mode(self) -> None:
        mode = self.query_one("#mode", Select).value
        for key, show in {
            "site-label": mode in ("install", "sites-only"),
            "profiles": mode in ("install", "sites-only"),
            "clean": mode == "clean",
            "wizard": mode == "install",
            "auto": mode in ("install", "clean", "sites-only"),
            "choose": mode in ("install", "get-apps"),
            "app-count": mode in ("install", "get-apps"),
        }.items():
            self.query_one("#" + key).display = show
        self._remember()
        self.query_one("#app-count", Static).update(
            f"{len(self.selected)} of {len(self.catalog)} apps selected"
        )

    def _remember(self) -> None:
        self.selected.difference_update(self.visible_apps)
        self.selected.update(self.query_one("#catalog", SelectionList).selected)

    def _filter(self, text: str) -> None:
        self._remember()
        listing = self.query_one("#catalog", SelectionList)
        listing.clear_options()
        self.visible_apps.clear()
        for app in self.catalog:
            label = f"{app.folder:<25}  {app.branch or 'default'}"
            if text.casefold() in label.casefold():
                listing.add_option((label, app.folder, app.folder in self.selected))
                self.visible_apps.add(app.folder)

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "search":
            self._filter(event.value)

    def _read_plan(self, start: bool) -> Plan:
        self._remember()
        mode = "start" if start else str(self.query_one("#mode", Select).value)
        if not self._input("bench").strip():
            raise ValueError("Enter a bench directory in Settings")
        plan = Plan(
            mode,
            Path(self._input("bench")).expanduser().resolve(),
            db=str(self.query_one("#db", Select).value),
            password=self._input("password"),
            repo=self._input("repo"),
            branch=self._input("branch"),
            python=self._input("python"),
            node=self._input("node"),
            verbose=self._checked("verbose"),
            wizard=self._checked("wizard"),
            start=mode in ("install", "sites-only", "clean") and self._checked("auto"),
            fetch=self._checked("fetch"),
            keep_going=self._checked("continue"),
        )
        if mode in ("install", "get-apps"):
            plan.apps = [app for app in self.catalog if app.folder in self.selected]
        if mode == "clean":
            plan.sites = [Site(site_name=self._input("clean"))]
        elif mode == "switch-refs":
            key = self.query_one("#ref-profile", Select).value
            if key is Select.NULL:
                raise ValueError("Choose a site JSON file containing app refs")
            plan.sites = [self.profiles[key]]
        elif mode in ("install", "sites-only"):
            plan.sites = [self.profiles[key] for key in self.query_one("#profiles", SelectionList).selected]
        return plan

    def action_review(self, start: bool = False) -> None:
        if self.runner:
            return
        try:
            plan = self._read_plan(start)
            summary = plan.summary()
        except (ValueError, OSError) as error:
            self.notify(str(error), severity="error")
            return
        self.plan = plan
        self.query_one("#summary", Static).update(summary)
        self._show("review")

    def action_logs(self) -> None:
        self._show("logs")

    def _restore_logs(self) -> None:
        self.query_one("#progress").display = False
        bench = Path(self._input("bench")).expanduser().resolve()
        if bench == self._log_bench:
            return
        self.query_one("#retry").disabled = True
        try:
            status = self.query_one(views.OutputLog).restore(bench)
        except OSError as error:
            status = f"Could not read the last run: {error}"
        self.query_one("#status", Label).update(status)
        self._log_bench = bench

    def action_theme(self) -> None:
        self.theme = NEXT_THEME.get(self.theme, "textual-dark")

    def action_display_options(self) -> None:
        if self.screen is self.default_screen:
            self.push_screen(views.DisplayOptions())

    def action_quit(self) -> None:
        if self.runner:
            self.notify("Stop the current operation before quitting.")
        else:
            self.exit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        key = event.button.id.removeprefix("nav-")
        if key == "stop":
            self.push_screen(
                views.Decision("Stop active processes? Completed steps will remain.", "Stop", "Keep running"),
                self._stop,
            )
        elif key == "copy-logs":
            self.query_one(views.OutputLog).copy_logs()
        elif self.runner:
            return
        elif key in ("preview", "review-refs", "start", "retry"):
            self.action_review(key == "start" or (key == "retry" and self.plan.mode == "start"))
        elif key == "execute":
            self._begin()
        elif key in ("all", "clear"):
            listing = self.query_one("#catalog", SelectionList)
            if key == "all":
                listing.select_all()
            else:
                listing.deselect_all()
        elif key in ("git", "switch"):
            self.query_one("#mode", Select).value = "switch-refs"
            self._show("git")
        elif key in ("home-btn", "refresh"):
            self._show("home")
        elif key in ("new", "done", "save", "back", "setup"):
            if key == "new" or (key == "setup" and self.query_one("#mode", Select).value == "switch-refs"):
                self.query_one("#mode", Select).value = "install"
            self._show("setup")
        elif key == "choose":
            self._show("apps")
        elif key in NAV:
            self._show(key)

    def _begin(self) -> None:
        self._log_bench = self.plan.bench
        self.query_one(views.OutputLog).clear()
        self.query_one("#progress").display = True
        self.query_one("#progress", ProgressBar).update(total=None, progress=0)
        self.query_one("#stop").disabled = False
        self.query_one("#retry").disabled = True
        self.query_one("#nav").disabled = True
        self.query_one("#home-btn").disabled = True
        self.step = "Preparing"
        self.started = monotonic()
        self.runner = Runner(
            self.plan.bench, self._write_line, self._confirm, self._status, live_line=self._live_line
        )
        self._clock()
        self._show("logs")
        self._execute(self.plan, self.runner)

    @work(thread=True, group="operation")
    def _execute(self, plan: Plan, run: Runner) -> None:
        try:
            plan.execute(run, self._progress)
        except (OSError, RuntimeError, ValueError) as error:
            run.log(str(error))
            result = "Stopped" if isinstance(error, Cancelled) else "Failed"
        else:
            result = "Finished"
        self.call_from_thread(self._finish, result)

    def _finish(self, result: str) -> None:
        self.step = result
        self._clock()
        self.runner = None
        self.query_one("#stop").disabled = True
        self.query_one("#retry").disabled = result == "Finished"
        self.query_one("#nav").disabled = False
        self.query_one("#home-btn").disabled = False
        self.query_one("#progress").display = False
        try:
            self.query_one(views.OutputLog).save(self._log_bench, result)
        except OSError as error:
            self.notify(f"Could not save the last run: {error}", severity="warning")

    def _stop(self, yes: bool) -> None:
        if yes and self.runner:
            self.runner.cancel()

    def _confirm(self, question: str) -> bool:
        result = Queue()
        self.call_from_thread(self.push_screen, views.Decision(question, "Rollback", "Skip app"), result.put)
        return result.get()

    def _write_line(self, text: str) -> None:
        self.call_from_thread(self.query_one(views.OutputLog).write_output, Text.from_ansi(text))

    def _live_line(self, text: str) -> None:
        def update() -> None:
            line = self.query_one("#live-line", Static)
            line.display = bool(text)
            line.update(Text.from_ansi(text))

        self.call_from_thread(update)

    def _progress(self, completed: int, total: int) -> None:
        self.call_from_thread(
            self.query_one("#progress", ProgressBar).update, total=total, progress=completed
        )

    def _status(self, text: str) -> None:
        self.step = text
        self.call_from_thread(self._clock)

    def _clock(self) -> None:
        if self.runner:
            elapsed = int(monotonic() - self.started)
            self.query_one("#status", Label).update(f"{elapsed // 60:02}:{elapsed % 60:02}   {self.step}")
