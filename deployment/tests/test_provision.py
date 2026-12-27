"""Run production site provisioning against disposable Bench trees and simulated Bench commands."""

import json
import runpy
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "provision.py"
provision = runpy.run_path(str(SCRIPT))["provision"]


@pytest.fixture
def plan(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    monkeypatch.chdir(tmp_path)
    Path("sites/assets").mkdir(parents=True)
    Path("sites/flow-server").mkdir()
    for app in ("frappe", "erpnext", "my_app"):
        package = Path("apps", app, app)
        package.mkdir(parents=True)
        (package / "__init__.py").write_text('__version__ = "16.2.0"\n')
    return {
        "major": 16,
        "db_password": "db-credential",
        "sites": [
            {"name": "first.example", "apps": ["erpnext"], "password": "first-credential"},
            {"name": "second.example", "apps": ["erpnext", "my_app"], "password": "second-credential"},
        ],
    }


def test_provision_and_reuse_sites(plan: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    created = []
    enabled = []
    checked = []
    common = Path("sites/common_site_config.json")
    common.write_text('{"keep":true,"developer_mode":1,"allow_tests":1}')

    def run(args, **kwargs):
        assert "credential" not in str(args)
        if args[0] == "bench":
            site = args[2]
            assert args[1] == "--site"
            if args[3] == "enable-scheduler":
                enabled.append(site)
            else:
                assert args[3:] == ["list-apps", "--format", "json"]
                checked.append(site)
                apps = next(s["apps"] for s in plan["sites"] if s["name"] == site)
                return subprocess.CompletedProcess(args, 0, json.dumps({site: ["frappe", *apps]}))
        else:
            assert kwargs["cwd"] == Path("sites")
            assert args[0] == str(Path("env/bin/python").absolute())
            site = plan["sites"][len(created)]
            assert site["name"] in args
            assert [args[i + 1] for i, key in enumerate(args) if key == "--install-app"] == site["apps"]
            assert json.loads(kwargs["input"]) == {
                "db_root_password": plan["db_password"],
                "admin_password": site["password"],
            }
            directory = Path("sites", site["name"])
            directory.mkdir()
            (directory / "site_config.json").write_text('{"db_name":"example"}')
            created.append(site["name"])
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", run)
    provision(plan)
    config = json.loads(common.read_text())
    assert config["keep"] and config["db_host"] == "db"
    assert config["webserver_host"] == "127.0.0.1"
    assert Path("sites/.ultio-ready").is_file()
    assert config["developer_mode"] == config["allow_tests"] == 0
    assert config["redis_queue"] == config["redis_socketio"] == "redis://redis-queue:6379"
    assert "credential" not in common.read_text()
    apps = Path("sites/apps.txt")
    assert set(apps.read_text().splitlines()) == {"erpnext", "frappe", "my_app"}
    before = (apps.stat().st_ino, common.stat().st_ino)
    provision(plan)
    assert before == (apps.stat().st_ino, common.stat().st_ino)
    assert created == enabled == ["first.example", "second.example"]
    assert checked == created * 2


@pytest.mark.parametrize("issue", ["major", "missing_app", "omitted", "incomplete", "development", "drift"])
def test_preflight_stops_before_writes(plan: dict, monkeypatch: pytest.MonkeyPatch, issue: str) -> None:
    def run(args, **kwargs):
        assert args == ["bench", "--site", "second.example", "list-apps", "--format", "json"]
        return subprocess.CompletedProcess(args, 0, '{"second.example": ["frappe", "erpnext"]}')

    monkeypatch.setattr(subprocess, "run", run)
    if issue == "major":
        plan["major"] = 15
    elif issue == "missing_app":
        plan["sites"][1]["apps"].append("missing")
    elif issue == "omitted":
        Path("sites/omitted.example").mkdir()
        Path("sites/omitted.example/site_config.json").write_text("{}")
    else:
        directory = Path("sites/second.example")
        directory.mkdir()
        if issue != "incomplete":
            (directory / "site_config.json").write_text(json.dumps({"allow_tests": issue == "development"}))

    with pytest.raises((ValueError, RuntimeError)):
        provision(plan)
    assert not Path("sites/common_site_config.json").exists()
    assert not Path("sites/.ultio-ready").exists()
    assert not Path("sites/apps.txt").exists()


def test_failed_create_does_not_disclose_credentials(
    plan: dict, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def run(args, **kwargs):
        return subprocess.CompletedProcess(args, 1, kwargs["input"], kwargs["input"])

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(RuntimeError, match="first.example") as error:
        provision(plan)
    assert "credential" not in str(error.value) + caplog.text


def test_finish_setup_resumes_interrupted_scheduler_step(plan: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    marker = Path("sites/.first.example.pending-scheduler")
    marker.touch()
    for site in plan["sites"]:
        folder = Path("sites", site["name"])
        folder.mkdir()
        (folder / "site_config.json").write_text("{}")
    enabled = []

    def run(args, **kwargs):
        assert args[0] == "bench"
        name = args[2]
        if args[3] == "enable-scheduler":
            enabled.append(name)
        apps = next(site["apps"] for site in plan["sites"] if site["name"] == name)
        return subprocess.CompletedProcess(args, 0, json.dumps({name: ["frappe", *apps]}))

    monkeypatch.setattr(subprocess, "run", run)
    provision(plan)
    assert enabled == ["first.example"]
    assert not marker.exists()
