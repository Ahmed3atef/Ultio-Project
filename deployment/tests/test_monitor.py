"""Verify server-relative resource accounting, CLI selection and the live dashboard."""

import asyncio
import json
import subprocess
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from rich.console import Console
from textual.widgets import Button, Static

from ultio_deploy import cli, monitor, views
from ultio_deploy.deploy import DIRECTORY, Deployment
from ultio_deploy.monitor import Snapshot, Usage
from ultio_deploy.ui import DeploymentUI

GIB = 1024**3


def _stat(key: str, name: str, cpu: str, memory: str) -> str:
    return json.dumps({"ID": key, "Name": name, "CPUPerc": cpu, "MemUsage": f"{memory} / 2GiB"})


@pytest.fixture
def docker(monkeypatch: pytest.MonkeyPatch) -> Mock:
    mock = Mock(
        side_effect=[
            ["a\tprod", "b\tprod", "c\tprod-other", "d\t"],
            [
                _stat("a", "prod-bench-1", "125.00%", "128MiB"),
                _stat("b", "prod-mariadb-1", "25.00%", "1.5GiB"),
                _stat("c", "prod-other-bench-1", "50.00%", "384MiB"),
                _stat("d", "unrelated", "50.00%", "1GiB"),
            ],
        ]
    )
    monkeypatch.setattr(monitor, "_docker", mock)
    monkeypatch.setattr(monitor, "local_docker", Mock())
    monkeypatch.setattr(monitor.psutil, "cpu_count", lambda: 8)
    monkeypatch.setattr(monitor.psutil, "cpu_percent", Mock(side_effect=[0, 50]))
    monkeypatch.setattr(
        monitor.psutil, "virtual_memory", lambda: SimpleNamespace(total=8 * GIB, available=3 * GIB)
    )
    return mock


def render(snapshot: Snapshot, by_cpu: bool = False) -> str:
    stream = StringIO()
    Console(file=stream, width=80).print(monitor.report(snapshot, by_cpu))
    return stream.getvalue()


def test_project_filter_and_server_percentages(docker: Mock) -> None:
    snapshot = monitor.sample("prod")
    assert "label=com.docker.compose.project=prod" in docker.call_args_list[0].args
    assert docker.call_args.args[-2:] == ("a", "b")
    assert snapshot.host == Usage("Server", 4, 5 * GIB)
    assert snapshot.total == Usage("Stack (2)", 1.5, 1664 * 1024**2)
    text = render(snapshot)
    assert "18.75%" in text and "20.31%" in text
    assert "unrelated" not in text and "prod-other" not in text
    assert text.index("mariadb-1") < text.index("bench-1")
    by_cpu = render(snapshot, True)
    assert by_cpu.index("bench-1") < by_cpu.index("mariadb-1")


def test_group_all_stacks_by_exact_label(docker: Mock) -> None:
    snapshot = monitor.sample(None)
    assert "label=com.docker.compose.project" in docker.call_args_list[0].args
    assert docker.call_args.args[-3:] == ("a", "b", "c")
    assert snapshot.total == Usage("All stacks (2)", 2, 2 * GIB)
    assert snapshot.rows == (
        Usage("prod", 1.5, 1664 * 1024**2),
        Usage("prod-other", 0.5, 384 * 1024**2),
    )


@pytest.mark.parametrize("project", ["prod", None])
def test_empty_stack_never_calls_unfiltered_stats(docker: Mock, project: str | None) -> None:
    docker.side_effect = [[]]
    snapshot = monitor.sample(project)
    assert docker.call_count == 1
    assert snapshot.total.memory == snapshot.total.cores == 0
    assert "No running" in render(snapshot)


@pytest.mark.parametrize("rows", [[], ["invalid"], [_stat("a", "bench", "1%", "unknown")]])
def test_incomplete_sample_is_not_reported_as_zero(docker: Mock, rows: list[str]) -> None:
    docker.side_effect = [["a\tprod"], rows]
    with pytest.raises(RuntimeError):
        monitor.sample("prod")


def test_docker_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=subprocess.TimeoutExpired("docker", 10)))
    with pytest.raises(RuntimeError, match="timed out"):
        monitor._docker("stats")


def test_monitor_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    show = Mock(return_value=0)
    monkeypatch.setattr(cli, "monitor", show)
    path = tmp_path / "missing.toml"
    assert cli.main(["monitor", "--all", "--once", "--config", str(path)]) == 0
    show.assert_called_once_with(None, True)
    assert not path.exists()
    path = DIRECTORY / "stack.example.toml"
    assert cli.main(["monitor", "--config", str(path)]) == 0
    show.assert_called_with(Deployment.load(path).project, False)
    with pytest.raises(SystemExit):
        cli.main(["apply", "--all"])


def test_monitor_screen_switches_and_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    app = DeploymentUI(DIRECTORY / "stack.example.toml")
    project = Deployment.load(app.path).project
    snapshot = Snapshot(None, "12:00:00", 4, 8 * GIB, Usage("Server", 2, GIB), ())
    read = Mock(side_effect=[RuntimeError("Docker unavailable"), snapshot])
    monkeypatch.setattr(views, "sample", read)

    async def scenario() -> None:
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.click("#monitor")
            await app.workers.wait_for_complete()
            assert isinstance(app.screen, views.ResourceMonitor)
            read.assert_called_once_with(project)
            assert "Docker unavailable" in str(app.screen.query_one("#usage", Static).content)
            await pilot.click("#all-stacks")
            await app.workers.wait_for_complete()
            read.assert_called_with(None)
            assert app.screen.snapshot == snapshot
            await pilot.click("#sort-usage")
            assert app.screen.by_cpu
            await pilot.press("escape")
            assert app.screen is app.default_screen

    asyncio.run(scenario())


def test_all_stacks_without_a_profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    app = DeploymentUI(tmp_path / "missing.toml")
    read = Mock(return_value=Snapshot(None, "12:00:00", 4, GIB, Usage("Server", 2, GIB), ()))
    monkeypatch.setattr(views, "sample", read)

    async def scenario() -> None:
        async with app.run_test() as pilot:
            await pilot.press("f6")
            await app.workers.wait_for_complete()
            read.assert_called_once_with(None)
            assert app.screen.query_one("#this-stack", Button).disabled
            await pilot.click("#close-monitor")
            assert app.screen is app.default_screen

    asyncio.run(scenario())
