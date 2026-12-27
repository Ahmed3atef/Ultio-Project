"""Exercise deployment review, confirmation and worker errors without contacting Docker."""

import asyncio
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest
from textual.widgets import Button, RichLog, Static

from ultio_deploy.deploy import DIRECTORY, Deployment
from ultio_deploy.runner import Runner
from ultio_deploy.ui import DeploymentUI
from ultio_deploy.views import Decision


@pytest.fixture
def app(tmp_path: Path) -> DeploymentUI:
    profile = tmp_path / "stack.toml"
    profile.write_bytes((DIRECTORY / "stack.example.toml").read_bytes())
    return DeploymentUI(profile)


@pytest.fixture
def execute_stack(monkeypatch: pytest.MonkeyPatch) -> Mock:
    execute = Mock()
    monkeypatch.setattr(Deployment, "execute", execute)
    return execute


@pytest.mark.parametrize("action", ["apply", "stop"])
def test_confirm_changes(app: DeploymentUI, execute_stack: Mock, action: str) -> None:
    async def scenario() -> None:
        async with app.run_test(size=(60, 20)) as pilot:
            assert app.deployment is not None
            assert app.deployment.sites[0].name in str(app.query_one("#summary", Static).content)
            await pilot.click("#" + action)
            assert isinstance(app.screen, Decision)
            assert app.deployment.project in str(app.screen.query_one(Static).content)
            assert app.focused.id == "no"
            await pilot.press("enter")
            execute_stack.assert_not_called()

            await pilot.click("#" + action)
            await pilot.click("#yes")
            await app.workers.wait_for_complete()
            execute_stack.assert_called_once()
            assert execute_stack.call_args.args[1] == action
            assert app.query_one("#activity", Static).content == f"{action.capitalize()} complete"

    asyncio.run(scenario())


def test_missing_profile_and_reload(app: DeploymentUI, execute_stack: Mock) -> None:
    app.path.unlink()

    async def scenario() -> None:
        async with app.run_test() as pilot:
            assert "ultio deploy init" in str(app.query_one("#summary", Static).content)
            for key in ("apply", "stop", "logs", "status", "check"):
                assert app.query_one("#" + key, Button).disabled
            app.path.write_bytes((DIRECTORY / "stack.example.toml").read_bytes())
            await pilot.click("#reload")
            assert app.deployment is not None
            assert app.deployment.sites[0].name in str(app.query_one("#summary", Static).content)
            assert not app.query_one("#apply", Button).disabled
            execute_stack.assert_not_called()

    asyncio.run(scenario())


def test_read_only_actions_and_failure(app: DeploymentUI, execute_stack: Mock) -> None:
    def execute(run: Runner, action: str) -> None:
        if action == "logs":
            run.secret("private-value")
            raise RuntimeError("Cannot open private-value")
        run.log("Services running")

    execute_stack.side_effect = execute

    async def scenario() -> None:
        async with app.run_test() as pilot:
            await pilot.click("#status")
            await app.workers.wait_for_complete()
            output = app.query_one(RichLog)
            assert "Services running" in output.lines[-1].text
            await pilot.click("#logs")
            await app.workers.wait_for_complete()
            assert "Cannot open" in output.lines[-1].text
            assert "private-value" not in output.lines[-1].text
            assert app.query_one("#activity", Static).content == "Logs failed"
            assert not app.query_one("#actions").disabled

    asyncio.run(scenario())


def test_wait_for_running_operation(app: DeploymentUI, execute_stack: Mock) -> None:
    finish = Event()

    def execute(run: Runner, action: str) -> None:
        run.log("Checking services")
        finish.wait(timeout=5)

    execute_stack.side_effect = execute

    async def scenario() -> None:
        async with app.run_test() as pilot:
            try:
                await pilot.click("#status")
                assert app.query_one("#actions").disabled
                await pilot.press("ctrl+q")
                assert app.is_running
                await pilot.click("#apply")
                assert app.screen is app.default_screen
            finally:
                finish.set()
            await app.workers.wait_for_complete()
            execute_stack.assert_called_once()
            assert not app.query_one("#actions").disabled

    asyncio.run(scenario())


def test_architecture_preview_and_confirmation(app: DeploymentUI, monkeypatch: pytest.MonkeyPatch) -> None:
    applied = []

    def execute(stack: Deployment, run: Runner, action: str) -> None:
        applied.append((stack.architecture, action))

    monkeypatch.setattr(Deployment, "execute", execute)

    async def scenario() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            assert app.query_one("#standard").value
            original = app.path.read_text()
            await pilot.click("#compact")
            assert "4 containers" in str(app.query_one("#summary", Static).content)
            await pilot.click("#apply")
            assert "Compact" in app.screen.question
            await pilot.click("#no")
            assert not applied and app.path.read_text() == original
            await pilot.click("#reload")
            assert app.query_one("#standard").value
            await pilot.click("#compact")
            await pilot.click("#apply")
            await pilot.click("#yes")
            await app.workers.wait_for_complete()
            assert applied == [("compact", "apply")]
            assert Deployment.load(app.path).architecture == "compact"
            await pilot.click("#standard")
            await pilot.click("#apply")
            await pilot.click("#yes")
            await app.workers.wait_for_complete()
            assert applied[-1] == ("standard", "apply")
            assert Deployment.load(app.path).architecture == "standard"

    asyncio.run(scenario())
