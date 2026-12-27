"""Test the host deployment commands without launching services or writing real credentials."""

import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
from pydantic import ValidationError

from ultio_deploy import cli as deploy_cli
from ultio_deploy.checks import check_sites, stack_lock
from ultio_deploy.deploy import DIRECTORY, MAJOR, Deployment
from ultio_deploy.runner import Runner


@pytest.fixture
def stack(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Deployment:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    return Deployment.load(DIRECTORY / "stack.example.toml")


@pytest.mark.parametrize(
    "override",
    [
        {"major": 16 if MAJOR == 15 else 15},
        {"name": "../../bad"},
        {"port": 70000},
        {"architecture": "unknown"},
        {"architecture": "compact", "web_port": 9000, "socketio_port": 9000},
        {"architecture": "compact", "port": 8500, "web_port": 8500},
        {"image": "frappe/erpnext:latest"},
        {"sites": []},
        {"sites": [{"name": "erp.example", "apps": ["--bad"]}]},
        {"sites": [{"name": "../production", "apps": ["erpnext"]}]},
        {"sites": [{"name": "erp.example", "apps": ["erpnext"]}] * 2},
        {"password": "should-never-appear"},
    ],
)
def test_invalid_profile(stack: Deployment, override: dict) -> None:
    with pytest.raises(ValidationError) as error:
        Deployment.model_validate(stack.model_dump() | override)
    assert "should-never-appear" not in str(error.value)


def test_init_plan_and_confirmation(stack: Deployment, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    path = tmp_path / "local.toml"
    args = ["--config", str(path)]
    assert deploy_cli.main(["plan", "--config", str(DIRECTORY / "stack.example.toml")]) == 0
    assert not stack.credentials.exists()
    deploy_cli.main(["init", *args])
    db = stack.db_file.read_text().strip()
    admin = stack.admin_file(stack.sites[0]).read_text().strip()
    assert db != admin
    assert stack.db_file.stat().st_mode & 0o777 == 0o600
    with path.open("a") as stream:
        stream.write('\n[[sites]]\nname = "other.localhost"\napps = ["erpnext"]\n')
    deploy_cli.main(["init", *args])
    assert (stack.credentials / "other.localhost.admin").is_file()
    assert stack.db_file.read_text().strip() == db
    assert stack.admin_file(stack.sites[0]).read_text().strip() == admin
    for action in ("apply", "stop"):
        with pytest.raises(SystemExit) as error:
            deploy_cli.main([action, *args])
        assert error.value.code == 2
    report = str(capsys.readouterr()) + path.read_text()
    assert db not in report and admin not in report
    assert "other.localhost" in report


def test_only_local_docker(stack: Deployment, tmp_path: Path) -> None:
    run = Runner(tmp_path)
    run.env["DOCKER_HOST"] = "ssh://remote"
    with pytest.raises(ValueError, match="DOCKER_HOST"):
        stack.execute(run, "status")


def test_exclusive_operation(stack: Deployment) -> None:
    stack.initialize()
    with (
        stack_lock(stack.credentials),
        pytest.raises(RuntimeError, match="Another operation"),
        stack_lock(stack.credentials),
    ):
        pytest.fail("Second operation must not start")


def docker_runner(tmp_path: Path, volumes: str = "") -> Runner:
    run = Runner(tmp_path)

    def command(*args, **kwargs):
        out = ""
        if args[1] == "context":
            out = "unix:///var/run/docker.sock"
        elif args[1:3] == ("volume", "ls"):
            out = volumes
        elif args[1:3] == ("volume", "inspect"):
            out = '[{"Labels": {"io.ultio.image": "another release"}}]'
        return subprocess.CompletedProcess(args, 0, out)

    run.cmd = Mock(side_effect=command)
    return run


@pytest.mark.parametrize("architecture", ["standard", "compact"])
def test_apply_order_and_secrets(
    stack: Deployment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, architecture: str
) -> None:
    stack = stack.with_architecture(architecture)
    stack.initialize()
    monkeypatch.setattr("ultio_deploy.deploy.socket.socket", Mock(return_value=MagicMock()))
    run = docker_runner(tmp_path)
    check = Mock()
    monkeypatch.setattr("ultio_deploy.deploy.check_sites", check)
    stack.execute(run, "apply")
    calls = [c for c in run.cmd.call_args_list if c.args[1] == "compose"]
    validate, start, provision, services = calls
    assert "config" in validate.args
    assert start.args[-3:] == ("up", "--detach", "bench")
    assert all(DIRECTORY / f"compose.{architecture}.yaml" in c.args for c in calls)
    assert provision.args[-5:] == ("exec", "-T", "bench", "python3", "/opt/ultio/provision.py")
    assert "up" in services.args and "--wait" in services.args
    assert start.kwargs["env"]["ULTIO_WEB_PORT"] == str(stack.web_port)
    assert start.kwargs["env"]["ULTIO_SOCKETIO_PORT"] == str(stack.socketio_port)
    if MAJOR == 15:
        bench = json.loads(start.kwargs["input"])["services"]["bench"]
        if architecture == "compact":
            assert bench["extra_hosts"] == {"erp.localhost": "127.0.0.1"}
        else:
            assert bench["networks"]["default"]["aliases"] == ["erp.localhost"]
    assert all(stack.project in call.args for call in calls)
    check.assert_called_once_with(
        run, stack.web_port if architecture == "compact" else stack.port, ["erp.localhost"]
    )
    stack.execute(run, "check")
    check.assert_called_with(run, stack.port, ["erp.localhost"])
    plan = json.loads(provision.kwargs["input"])
    assert plan["major"] == MAJOR
    for secret in [plan["db_password"], plan["sites"][0]["password"]]:
        assert secret not in stack.summary()
        assert all(secret not in str((c.args, c.kwargs["env"])) for c in calls)
    stack.execute(run, "stop")
    assert run.cmd.call_args.args[-1] == "stop"


def test_refuse_image_change(stack: Deployment, tmp_path: Path) -> None:
    stack.initialize()
    run = docker_runner(tmp_path, f"{stack.project}_sites\n{stack.project}_database\n")
    with pytest.raises(ValueError, match="Image mismatch"):
        stack.execute(run, "apply")
    assert all("up" not in c.args for c in run.cmd.call_args_list)


def test_insecure_credential(stack: Deployment, tmp_path: Path) -> None:
    stack.initialize()
    stack.db_file.chmod(0o644)
    run = docker_runner(tmp_path)
    with pytest.raises(ValueError, match="0600"):
        stack.execute(run, "apply")
    assert all("up" not in c.args for c in run.cmd.call_args_list)


def test_ping_every_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    connection = Mock()
    response = connection.return_value.getresponse.return_value
    response.status = 200
    response.read.return_value = b'{"message": "pong"}'
    monkeypatch.setattr("ultio_deploy.checks.http.client.HTTPConnection", connection)
    hosts = ["a.example", "b.example"]
    check_sites(Runner(tmp_path), 8016, hosts)
    assert [c.kwargs["headers"]["Host"] for c in connection.return_value.request.call_args_list] == hosts


def test_lost_credentials_are_not_replaced(stack: Deployment) -> None:
    stack.initialize()
    stack.db_file.unlink()
    with pytest.raises(ValueError, match="Restore"):
        stack.initialize()
    assert not stack.db_file.exists()


def test_partial_volumes_stop_before_changes(stack: Deployment, tmp_path: Path) -> None:
    stack.initialize()
    run = docker_runner(tmp_path, f"{stack.project}_database\n")
    with pytest.raises(ValueError, match="Missing"):
        stack.execute(run, "apply")
    assert all("create" not in c.args for c in run.cmd.call_args_list)


def test_operator_stack_name(stack: Deployment, tmp_path: Path) -> None:
    path = tmp_path / "customer.toml"
    args = ["init", "--config", str(path), "--name"]
    with pytest.raises(ValueError):
        deploy_cli.main([*args, "../bad"])
    assert not path.exists()
    deploy_cli.main([*args, "prod-acme"])
    custom = Deployment.load(path)
    assert custom.project == f"ultio-v{MAJOR}-prod-acme"
    assert f"{custom.project}-bench-1" in custom.summary()
    assert custom.credentials != stack.credentials
    assert custom.db_file.exists()
    with pytest.raises(ValueError, match="another stack"):
        deploy_cli.main([*args, "other"])
    assert Deployment.load(path) == custom


def test_host_nginx_config(stack: Deployment, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    path = tmp_path / "sites.toml"
    path.write_text(
        (DIRECTORY / "stack.example.toml").read_text() + '\n[[sites]]\nname = "accounts.example"\napps = []\n'
    )
    with pytest.raises(ValueError, match="Standard includes"):
        deploy_cli.main(["nginx", "--config", str(path)])
    stack = Deployment.load(path).save_architecture(path, "compact")
    assert deploy_cli.main(["nginx", "--config", str(path)]) == 0
    config = capsys.readouterr().out
    assert f"listen 127.0.0.1:{stack.port};" in config
    assert "server_name erp.localhost accounts.example;" in config
    assert "erp[.]localhost|accounts[.]example" in config
    assert f"proxy_pass http://127.0.0.1:{stack.web_port};" in config
    assert f"proxy_pass http://127.0.0.1:{stack.socketio_port};" in config
    assert "proxy_set_header Upgrade $http_upgrade;" in config
    assert not stack.credentials.exists()


def test_initialize_layout_and_preserve_older_profiles(stack: Deployment, tmp_path: Path) -> None:
    assert stack.architecture == "standard"
    assert "9 containers" in stack.summary()
    assert "bench:8000" in stack.nginx_config()
    assert "node-socketio:9000" in stack.nginx_config()
    path = tmp_path / "example.toml"
    args = ["init", "--config", str(path)]
    deploy_cli.main([*args, "--architecture", "compact"])
    assert Deployment.load(path).architecture == "compact"
    with pytest.raises(ValueError, match="already exists"):
        deploy_cli.main([*args, "--architecture", "standard"])
    path.write_text(path.read_text().replace('architecture = "compact"', "# old profile"))
    old = Deployment.load(path)
    assert old.architecture == "compact"
    old.save_architecture(path, "standard")
    assert "# old profile" in path.read_text()
    assert Deployment.load(path) == stack
    with pytest.raises(ValueError, match="changed on disk"):
        old.save_architecture(path, "compact")


def test_compact_retires_only_dedicated_services(
    stack: Deployment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(Deployment, "_check_port", Mock())
    run = docker_runner(tmp_path)
    run.cmd.side_effect = [subprocess.CompletedProcess([], 0, "nginx running\nother running\n"), None]
    stack.with_architecture("compact")._prepare_architecture(run)
    removal = run.cmd.call_args.args
    assert "rm" in removal
    assert set(removal[removal.index("--force") + 1 :]) == {
        "nginx",
        "bench-scheduler",
        "bench-worker-short",
        "bench-worker-long",
        "node-socketio",
    }
    assert "--volumes" not in removal


def test_conflicting_host_nginx_stops_before_start(
    stack: Deployment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stack.initialize()
    run = docker_runner(tmp_path)
    sock = MagicMock()
    sock.__enter__.return_value.bind.side_effect = OSError("in use")
    monkeypatch.setattr("ultio_deploy.deploy.socket.socket", Mock(return_value=sock))
    with pytest.raises(ValueError, match="Release the host listener"):
        stack.execute(run, "apply")
    assert all("up" not in c.args for c in run.cmd.call_args_list)


def test_compact_checks_ports_before_removing_services(
    stack: Deployment, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = docker_runner(tmp_path)
    run.cmd.side_effect = [subprocess.CompletedProcess([], 0, "nginx running\n")]
    check = Mock(side_effect=[None, ValueError("Port busy")])
    monkeypatch.setattr(Deployment, "_check_port", check)
    with pytest.raises(ValueError, match="Port busy"):
        stack.with_architecture("compact")._prepare_architecture(run)
    check.assert_called_with(stack.socketio_port)
    assert run.cmd.call_count == 1
