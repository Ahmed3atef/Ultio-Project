"""Drive the real terminal interface using Textual's headless pilot and a temporary bench."""

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from textual.widgets import ContentSwitcher, Input, Select, SelectionList, Static

from ultio import config, views
from ultio.runner import Cancelled, Runner
from ultio.ui import Ultio
from ultio.workflow import Plan


@pytest.fixture(autouse=True)
def log_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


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
            assert app.query_one(ContentSwitcher).current == "git"
            assert app.query_one("#ref-profile", Select).value == "tutorial"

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


@pytest.mark.parametrize("result", ["Finished", "Failed", "Stopped"])
def test_restore_last_run(app: Ultio, monkeypatch: pytest.MonkeyPatch, result: str) -> None:
    def execute(plan: Plan, run: Runner, progress) -> None:
        run.secret("secret-password")
        run.log("starting\nsecret-\x1b[31mpassword\x1b[0m")
        if result == "Failed":
            raise RuntimeError("error secret-password")
        if result == "Stopped":
            raise Cancelled("stopped")

    async def scenario() -> None:
        async with app.run_test(size=(90, 24)) as pilot:
            await pilot.press("f2")
            await pilot.click("#execute")
            await app.workers.wait_for_complete()
            assert app.step == result
            assert not app.query_one("#progress").display
            assert not app.bench.exists()

        restored = Ultio(app.bench)
        async with restored.run_test(size=(90, 24)) as pilot:
            await pilot.press("f3")
            assert result in str(restored.query_one("#status").content)
            assert not restored.query_one("#progress").display
            assert restored.query_one("#retry").disabled
            await pilot.click("#copy-logs")
            ending = {"Finished": "", "Failed": "\nerror ••••", "Stopped": "\nstopped"}[result]
            assert restored.clipboard == "starting\n••••" + ending
            await pilot.click("#nav-settings")
            restored.query_one("#bench", Input).value = str(app.bench.parent / "other")
            await pilot.click("#nav-logs")
            assert not restored.query_one(views.OutputLog).lines
            assert "No saved" in str(restored.query_one("#status").content)

    monkeypatch.setattr(Plan, "execute", execute)
    asyncio.run(scenario())


def test_live_progress_keeps_only_the_final_line(app: Ultio, monkeypatch: pytest.MonkeyPatch) -> None:
    def execute(plan: Plan, run: Runner, progress) -> None:
        run.cmd(
            sys.executable,
            "-c",
            r'print("Starting\n\rUpdating 3%\rUpdating 4%\rUpdating 100%\nDone")',
            cwd=app.bench.parent,
        )

    async def scenario() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f2")
            await pilot.click("#execute")
            await app.workers.wait_for_complete()
            await pilot.click("#copy-logs")
            assert app.clipboard == "Starting\nUpdating 100%\nDone"
            assert not app.query_one("#live-line").display

    monkeypatch.setattr(Plan, "execute", execute)
    asyncio.run(scenario())


def test_copy_logs(app: Ultio) -> None:
    async def scenario() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f3")
            app.runner = Runner(app.bench, app._write_line)
            app.runner.secret("hidden-password")
            await asyncio.to_thread(app.runner.log, "\x1b[31mError\x1b[0m installing insights")
            await asyncio.to_thread(app.runner.log, "status 167 hidden-password")
            await pilot.pause()
            await pilot.mouse_down("#output", offset=(6, 0))
            await pilot.hover("#output", offset=(9, 1))
            await pilot.mouse_up("#output", offset=(9, 1))
            await pilot.press("ctrl+c")
            assert app.clipboard == "installing insights\nstatus 167"

            long_line = "details " * 20
            await asyncio.to_thread(app.runner.log, long_line)
            await pilot.click("#copy-logs")
            assert app.clipboard == f"Error installing insights\nstatus 167 ••••\n{long_line}"
            app.runner = None
            app.query_one("#output").clear()
            await asyncio.to_thread(app._write_line, "Next run")
            await pilot.pause(app.query_one("#copy-logs").active_effect_duration)
            await pilot.click("#copy-logs")
            assert app.clipboard == "Next run"

    asyncio.run(scenario())


def test_display_controls(app: Ultio) -> None:
    async def scenario() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            assert app.theme == "textual-dark"
            await pilot.press("f4", "f5")
            assert app.theme == "textual-light"
            assert isinstance(app.screen, views.DisplayOptions)
            await pilot.click("#compact")
            await pilot.click("#follow")
            await pilot.press("escape")
            assert app.screen is app.default_screen
            assert app.screen.has_class("compact")
            assert not app.query_one("#output").auto_scroll
            await pilot.press("f5")
            await pilot.click("DisplayOptions Button")
            assert app.screen is app.default_screen
            assert app.query_one(ContentSwitcher).current == "home"
            for theme in ("cyberpunk-2077", "edgerunners", "textual-dark"):
                await pilot.press("f4")
                assert app.current_theme.name == theme
                assert app.screen.has_class("compact")
                assert not app.query_one("#output").auto_scroll

    asyncio.run(scenario())


@pytest.mark.parametrize("fetch", [False, True])
def test_switch_refs_from_site_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fetch: bool) -> None:
    monkeypatch.setattr(views, "connections", lambda _: "Offline test")
    monkeypatch.setattr(config, "PROFILES", tmp_path)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    bench = tmp_path / "bench"
    (bench / "apps").mkdir(parents=True)
    run = Runner(bench)
    targets = {"accounts": "release", "reports": "v1.0"}
    for name, ref in targets.items():
        source = tmp_path / name
        run.cmd("git", "init", "--initial-branch=main", source)
        run.cmd(
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "commit",
            "--allow-empty",
            "-m",
            "initial",
            cwd=source,
        )
        run.cmd("git", "tag" if name == "reports" else "branch", ref, cwd=source)
        repo = bench / "apps" / name
        run.cmd("git", "clone", "--single-branch", "--no-tags", source, repo)
        if not fetch:
            run.cmd("git", "tag" if name == "reports" else "branch", ref, cwd=repo)

    (tmp_path / "other.json").write_text(
        '{"site_name":"other.localhost","apps":[{"name":"missing","branch":"main"}]}'
    )
    (tmp_path / "demo.json").write_text(
        json.dumps(
            {
                "site_name": "demo.localhost",
                "apps": [{"name": name, "branch": ref} for name, ref in targets.items()],
            }
        )
    )
    ui = Ultio(bench)
    commands = []
    original = Runner.cmd

    def record(self, *args, **kwargs):
        commands.append(args[:2])
        return original(self, *args, **kwargs)

    async def scenario() -> None:
        async with ui.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.click("#switch" if fetch else "#nav-git")
            assert ui.query_one(ContentSwitcher).current == "git"
            assert ui.query_one("#review-refs").disabled
            ui.query_one("#ref-profile", Select).value = "demo"
            await pilot.pause()
            if not fetch:
                await pilot.click("#fetch")
            preview = str(ui.query_one("#ref-targets", Static).content)
            assert "release" in preview and "v1.0" in preview and "missing" not in preview
            await pilot.click("#review-refs")
            assert ui.query_one(ContentSwitcher).current == "review"
            assert ui.plan.mode == "switch-refs" and not ui.plan.apps and not ui.plan.start
            assert [site.site_name for site in ui.plan.sites] == ["demo.localhost"]
            await pilot.click("#back")
            assert ui.query_one(ContentSwitcher).current == "git"
            await pilot.press("f2")
            await pilot.click("#execute")
            await ui.workers.wait_for_complete()
            assert ui.step == "Finished"
            await pilot.click("#nav-setup")
            assert set(ui.query_one("#profiles", SelectionList).selected) == {"demo", "other"}

    with monkeypatch.context() as patch:
        patch.setattr(Runner, "cmd", record)
        asyncio.run(scenario())
    assert all(program == "git" and action != "clone" for program, action in commands)
    assert (("git", "fetch") in commands) == fetch
    assert run.cmd("git", "branch", "--show-current", cwd=bench / "apps/accounts").stdout.strip() == "release"
    assert (
        run.cmd("git", "describe", "--tags", "--exact-match", cwd=bench / "apps/reports").stdout.strip()
        == "v1.0"
    )
    assert not (bench / "sites").exists()
