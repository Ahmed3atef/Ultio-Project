"""Drive the real terminal interface using Textual's headless pilot and a temporary bench."""

import asyncio
import sys
from pathlib import Path

import pytest
from textual.widgets import ContentSwitcher, Input, Select, SelectionList, Static

from ultio import views
from ultio.runner import Runner
from ultio.ui import Ultio
from ultio.workflow import Plan


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ultio:
    monkeypatch.setattr(views, "connections", lambda _: "Offline test")
    return Ultio(tmp_path / "bench")


def test_search_and_review(app: Ultio) -> None:
    async def scenario() -> None:
        async with app.run_test(size=(90, 30)) as pilot:
            await pilot.pause()
            await pilot.click("#nav-apps")
            await pilot.press("w", "i", "k", "i")
            listing = app.query_one("#catalog", SelectionList)
            assert listing.selected == ["wiki"]
            await pilot.click("#clear")
            app.query_one("#search", Input).value = ""
            await pilot.pause()
            assert "wiki" not in listing.selected
            assert "erpnext" in listing.selected
            await pilot.click("#done")
            await pilot.press("f2")
            assert app.query_one(ContentSwitcher).current == "review"
            assert "tutorial.localhost" in str(app.query_one("#summary", Static).content)
            assert all(a.folder != "wiki" for a in app.plan.apps)
            assert not app.bench.exists()
            await pilot.click("#nav-settings")
            assert app.query_one("#password", Input).password
            await pilot.click("#nav-git")
            assert app.query_one("#mode", Select).value == "switch-refs"

    asyncio.run(scenario())


def test_run_and_decide(app: Ultio, monkeypatch: pytest.MonkeyPatch) -> None:
    def execute(plan: Plan, run: Runner, progress) -> None:
        run.stage("Starting")
        progress(0, 2)
        assert plan.mode == "clean"
        assert not run.confirm("Rollback?")
        run.cmd(sys.executable, "-c", "pass", cwd=app.bench.parent)
        progress(2, 2)

    async def scenario() -> None:
        async with app.run_test(size=(92, 30)) as pilot:
            await pilot.press("enter")
            app.query_one("#mode", Select).value = "clean"
            await pilot.press("f2")
            await pilot.click("#execute")
            await pilot.pause()
            assert isinstance(app.screen, views.Decision)
            await pilot.click("#no")
            await app.workers.wait_for_complete()
            assert app.step == "Finished"
            assert app.runner is None
            assert app.query_one(ContentSwitcher).current == "logs"

    monkeypatch.setattr(Plan, "execute", execute)
    asyncio.run(scenario())


def test_stop_running_bench(app: Ultio, monkeypatch: pytest.MonkeyPatch) -> None:
    def execute(plan: Plan, run: Runner, progress) -> None:
        run.stage("Starting")
        run.cmd(sys.executable, "-c", "import time; time.sleep(8)")

    async def scenario() -> None:
        async with app.run_test(size=(90, 30)) as pilot:
            await pilot.pause()
            await pilot.click("#start")
            await pilot.click("#execute")
            await pilot.click("#stop")
            await pilot.click("#yes")
            await asyncio.wait_for(app.workers.wait_for_complete(), timeout=4)
            assert app.step == "Stopped"
            assert not app.query_one("#retry").disabled

    (app.bench / "apps").mkdir(parents=True)
    monkeypatch.setattr(Plan, "execute", execute)
    asyncio.run(scenario())


def test_display_controls(app: Ultio) -> None:
    async def scenario() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f4", "f5")
            assert app.theme == "textual-light"
            assert isinstance(app.screen, views.DisplayOptions)
            await pilot.click("#compact")
            await pilot.click("#follow")
            await pilot.press("escape")
            assert app.screen is app.default_screen
            assert app.screen.has_class("compact")
            assert not app.query_one("#output").auto_scroll

    asyncio.run(scenario())
