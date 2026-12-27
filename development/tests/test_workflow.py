"""Exercise the command entry point and Bench initialization without a Frappe installation."""

import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from ultio import apps, cli, config, sites
from ultio.config import BRANCH, MAJOR, Site
from ultio.runner import Runner


def test_clean_site_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    bench = tmp_path / "my bench"
    record = tmp_path / "calls"
    tool = tmp_path / "bench"
    tool.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "assert 'VIRTUAL_ENV' not in os.environ\n"
        "args = sys.argv[1:]\n"
        "with Path(os.environ['RECORD']).open('a') as log: log.write(json.dumps(args) + '\\n')\n"
        "if args[0] == 'init': Path(args[-1], 'apps').mkdir(parents=True)\n"
        "if args[0] == 'new-site': sys.stdout.write(str(args) + '\\n')\n"
    )
    tool.chmod(0o755)
    password = "secret test $word"
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("ADMIN_PASSWORD", password)
    monkeypatch.setenv("RECORD", str(record))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "ultio",
            "clean",
            "--site",
            "new.localhost",
            "--bench",
            str(bench),
            "--python",
            sys.executable,
            "--start",
        ],
    )
    assert cli.main() == 0
    calls = [json.loads(line) for line in record.read_text().splitlines()]
    assert calls[0][-1] == bench.name
    assert f"--frappe-branch={BRANCH}" in calls[0]
    assert "--python" in calls[0]
    assert ["set-config", "-gp", "allow_tests", "1"] in calls
    assert ["setup", "requirements", "--node", "frappe"] in calls
    assert f"--admin-password={password}" in calls[-2]
    assert "new.localhost" in calls[-2]
    assert calls[-1] == ["start"]
    assert password not in capsys.readouterr().err


def test_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture) -> None:
    bench = tmp_path / "new"
    monkeypatch.setattr(
        sys, "argv", ["ultio", "install", "--site", "tutorial", "--bench", str(bench), "--dry-run"]
    )
    assert cli.main() == 0
    text = capsys.readouterr().out
    assert BRANCH in text and "tutorial.localhost" in text
    assert f"v{MAJOR}." in text
    assert not bench.exists()


def test_incompatible_ref(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "PROFILES", tmp_path)
    wrong = tmp_path / "other.json"
    wrong.write_text(
        json.dumps({"site_name": "test", "apps": [{"name": "erpnext", "branch": f"v{MAJOR + 1}.0"}]})
    )
    assert config.profiles() == {}
    with pytest.raises(ValueError, match="incompatible"):
        config.profile("other")


@pytest.mark.parametrize("mode", ["sites-only", "install", "get-apps", "switch-refs"])
def test_existing_bench_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    (tmp_path / "apps/frappe").mkdir(parents=True)
    run = Runner(tmp_path)
    command, acquire, setup, switch = Mock(), Mock(return_value=set()), Mock(), Mock()
    monkeypatch.setattr(run, "cmd", command)
    monkeypatch.setattr(apps, "acquire", acquire)
    monkeypatch.setattr(sites, "setup", setup)
    monkeypatch.setattr("ultio.git.switch", switch)
    options = [mode, "--bench", str(tmp_path)]
    if mode == "switch-refs":
        options += ["tutorial.json", "--no-fetch", "--continue-on-error"]
    elif mode == "get-apps":
        options += ["--app", "hrms"]
    else:
        options += ["--site", "tutorial"]
    plan = cli.build_plan(cli.parser().parse_intermixed_args(options))
    plan.execute(run)
    command.assert_not_called()
    assert acquire.called == (mode in ("install", "get-apps"))
    assert setup.called == (mode in ("install", "sites-only"))
    if mode == "get-apps":
        assert [app.folder for app in plan.apps] == ["hrms"]
    if mode == "switch-refs":
        switch.assert_called_once_with(run, plan.sites[0], False, True)
    if setup.called:
        assert setup.call_args.kwargs["install"] == (mode == "install")


def test_skipped_core_stops_site_setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "apps/frappe/node_modules").mkdir(parents=True)
    plan = cli.build_plan(cli.parser().parse_intermixed_args(["install", "--bench", str(tmp_path)]))
    monkeypatch.setattr(apps, "acquire", Mock(return_value={"erpnext"}))
    setup = Mock()
    monkeypatch.setattr(sites, "setup", setup)
    with pytest.raises(RuntimeError, match="skipped core"):
        plan.execute(Runner(tmp_path))
    setup.assert_not_called()


@pytest.mark.parametrize("unsafe", ["../x", "--help", "/etc"])
def test_invalid_site_name(unsafe: str) -> None:
    with pytest.raises(ValueError):
        Site(site_name=unsafe)
