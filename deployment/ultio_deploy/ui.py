"""Review a deployment profile, confirm changes and stream Compose output in Textual."""

import sqlite3
from pathlib import Path
from time import monotonic
from typing import ClassVar

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.containers import Horizontal, VerticalScroll
from textual.widgets import Button, Footer, RadioButton, RadioSet, RichLog, Static

from .deploy import Deployment
from .operations import ACTIONS, description, perform
from .runner import Runner
from .views import Decision, DisplayOptions, OperationsMenu, ResourceMonitor


class DeploymentUI(App):
    CSS_PATH = "ui.tcss"
    CSS = """
    #architecture { margin: 0 2; width: 1fr; height: auto; }
    #plan { height: 1fr; padding: 0 2; }
    #actions { padding: 0 1; }
    #actions Button { width: 1fr; min-width: 7; }
    #actions #reload, #actions #status { min-width: 8; }
    #actions #monitor { min-width: 9; }
    #actions #logs, #actions #stop { min-width: 6; }
    #activity { padding: 0 2; margin: 0; }
    #activity.failed { color: $error; }
    #output { display: none; height: 2fr; margin: 0 2; }
    #output.visible { display: block; }
    Screen.compact #plan { padding: 0 1; }
    Screen.compact #actions Button { border: none; }
    """
    BINDINGS: ClassVar = [
        ("f7", "operations", "Operations"),
        ("f6", "monitor", "Monitor"),
        ("f5", "display_options", "Display"),
        ("ctrl+q", "quit", "Quit"),
    ]

    def __init__(self, path: Path):
        super().__init__()
        self.path = path
        self.started = 0.0
        self.stage = ""
        self.deployment: Deployment | None = None
        self.busy = False

    def compose(self) -> ComposeResult:
        yield Static("ULTIO    /    Deployment", id="brand")
        with RadioSet(id="architecture"):
            yield RadioButton("Standard   9 containers · built-in Nginx", id="standard")
            yield RadioButton("Compact    4 containers · host Nginx", id="compact")
        with VerticalScroll(id="plan"):
            yield Static(str(self.path), classes="title", markup=False)
            yield Static(id="summary", markup=False)
        with Horizontal(id="actions"):
            yield Button("Reload", id="reload")
            yield Button("Status", id="status")
            yield Button("Monitor", id="monitor")
            yield Button("Logs", id="logs")
            yield Button("Check", id="check")
            yield Button("Apply", id="apply", variant="primary")
            yield Button("Stop", id="stop", variant="error")
        yield Static(id="activity", classes="title", markup=False)
        yield RichLog(id="output", wrap=True, max_lines=5000, min_width=1)
        yield Footer()

    def on_mount(self) -> None:
        self._reload()
        self.set_interval(1, self._clock)

    def _clock(self) -> None:
        if self.busy:
            elapsed = int(monotonic() - self.started)
            self._activity(f"{elapsed // 60:02d}:{elapsed % 60:02d}   {self.stage}")

    def _reload(self) -> None:
        self.query_one(RichLog).remove_class("visible")
        self.deployment = None
        try:
            deployment = Deployment.load(self.path)
            summary = deployment.summary()
        except FileNotFoundError:
            summary = "Profile missing. Run ./ultio deploy init, then select Reload."
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            summary = str(error)
        else:
            self.deployment = deployment
            self.query_one("#" + deployment.architecture, RadioButton).value = True
        self.query_one("#architecture").disabled = self.deployment is None
        self.query_one("#summary", Static).update(summary)
        self.query_one("#plan", VerticalScroll).scroll_home(animate=False)
        for button in self.query("#actions Button"):
            button.disabled = self.deployment is None and button.id not in ("reload", "monitor")
        if self.deployment:
            self._activity("Review the plan. Apply and Stop require confirmation.")
        else:
            self._activity("Check the profile and select Reload.", failed=True)

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        if self.deployment is None or self.busy:
            return
        self.query_one(RichLog).remove_class("visible")
        try:
            selected = self.deployment.with_architecture(event.pressed.id)
            summary = selected.summary()
        except ValueError as error:
            summary = str(error)
            self.query_one("#apply").disabled = True
        else:
            self.query_one("#apply").disabled = False
        self.query_one("#summary", Static).update(summary)
        self.query_one("#plan", VerticalScroll).scroll_home(animate=False)
        if event.pressed.id != self.deployment.architecture:
            self._activity("Apply saves the new layout. Other actions use the saved profile.")
        else:
            self._activity("Review the plan. Apply and Stop require confirmation.")

    def action_operations(self) -> None:
        if not self.busy and self.screen is self.default_screen:
            if self.deployment is None:
                self.notify("Load a valid profile first.")
            else:
                self.push_screen(OperationsMenu(), self._choose_operation)

    def _choose_operation(self, action: str | None) -> None:
        if action and self.deployment:
            if action in ("history", "health"):
                self._begin(action)
                return
            question = f"{self.deployment.project}\n{description(self.deployment, action)}"
            self.push_screen(
                Decision(question, "Confirm", "Cancel"),
                lambda confirmed: self._begin(action) if confirmed else None,
            )

    def action_monitor(self) -> None:
        if not self.busy and self.screen is self.default_screen:
            self.push_screen(ResourceMonitor(self.deployment.project if self.deployment else None))

    def action_display_options(self) -> None:
        if self.screen is self.default_screen:
            self.push_screen(DisplayOptions())

    def action_quit(self) -> None:
        if self.busy:
            self.notify("Wait for the operation to finish before quitting.")
        else:
            self.exit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        action = event.button.id
        if self.busy or self.screen is not self.default_screen:
            return
        if action == "reload":
            self._reload()
        elif action == "monitor":
            self.action_monitor()
        elif action in ("apply", "stop") and self.deployment:
            project = self.deployment.project
            if action == "stop":
                question = f"Stop {project}? Sites will go offline. Data volumes will remain."
            else:
                choice = self.query_one("#architecture", RadioSet).pressed_button.id
                question = f"Apply {choice.title()} to {project}?"
                if choice != self.deployment.architecture:
                    question += (
                        " This saves the layout and replaces containers."
                        " Expect downtime. Volumes stay in place."
                    )
                else:
                    question += " This can create sites and start or change services."
            self.push_screen(
                Decision(question, action.capitalize(), "Cancel"),
                lambda confirmed: self._begin(action) if confirmed else None,
            )
        elif action in ("status", "logs", "check"):
            self._begin(action)

    def _begin(self, action: str) -> None:
        if self.busy or self.deployment is None:
            return
        if action == "apply":
            choice = self.query_one("#architecture", RadioSet).pressed_button.id
            try:
                self.deployment = self.deployment.save_architecture(self.path, choice)
            except (OSError, ValueError) as error:
                self._activity(str(error), failed=True)
                return
        self.busy = True
        self.query_one("#architecture").disabled = True
        self.query_one("#actions").disabled = True
        self.query_one(RichLog).clear().add_class("visible")
        self.started = monotonic()
        self.stage = f"{action.capitalize()} in progress…"
        self._clock()
        self._execute(self.deployment, action)

    @work(thread=True)
    def _execute(self, deployment: Deployment, action: str) -> None:
        run = Runner(Path.cwd(), log=self._write, status=self._status)
        try:
            if action in ACTIONS:
                perform(deployment, run, action, self.path)
            else:
                deployment.execute(run, action)
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            run.log(str(error))
            self.call_from_thread(self._finish, action, True)
        else:
            self.call_from_thread(self._finish, action, False)

    def _status(self, stage: str) -> None:
        self.call_from_thread(setattr, self, "stage", stage)

    def _write(self, line: str) -> None:
        self.call_from_thread(self.query_one(RichLog).write, Text.from_ansi(line))

    def _finish(self, action: str, failed: bool) -> None:
        self.busy = False
        self.query_one("#architecture").disabled = False
        self.query_one("#actions").disabled = False
        self._activity(f"{action.capitalize()} {'failed' if failed else 'complete'}", failed)

    def _activity(self, message: str, failed: bool = False) -> None:
        activity = self.query_one("#activity", Static)
        activity.set_class(failed, "failed")
        activity.update(message)
