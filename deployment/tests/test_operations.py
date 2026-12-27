"""Keep public, privileged and disruptive operations opt-in, scoped and recoverable."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest
from textual.widgets import Static

from ultio_deploy import backups, cli, host, maintenance, operations, ui
from ultio_deploy.deploy import DIRECTORY, Deployment, Operations, SiteSpec
from ultio_deploy.views import Decision, OperationsMenu


@pytest.fixture
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    path = tmp_path / "test % profile.toml"
    path.write_bytes((DIRECTORY / "stack.example.toml").read_bytes())
    return path


@pytest.fixture
def stack(profile: Path) -> Deployment:
    stack = Deployment.load(profile)
    stack.operations = Operations(email="admin@example.com", repository="sftp:store@server:/erp")
    stack.initialize()
    return stack


@pytest.mark.parametrize(
    "repository", ["/tmp/storage", "sftp:bad:pass@host:/tmp", "sftp:-x:/tmp", "sftp:host:/tmp\n"]
)
def test_disallow_local_and_unsafe_repositories(repository):
    with pytest.raises(ValueError):
        Operations(repository=repository)


@pytest.mark.parametrize("action", sorted(set(operations.ACTIONS) - {"health", "history"}))
def test_explicit_confirmation(action, profile, monkeypatch):
    perform = Mock()
    monkeypatch.setattr(cli, "perform", perform)
    with pytest.raises(SystemExit):
        cli.main([action, "--config", str(profile)])
    perform.assert_not_called()
    assert cli.main([action, "--yes", "--config", str(profile)]) == 0
    assert perform.call_args.args[2] == action


def test_do_not_retarget_timer(profile):
    with pytest.raises(ValueError, match="another project"):
        cli.main(["maintain", "--yes", "--config", str(profile), "--expected-project", "wrong"])


def test_validate_public_names_and_certificate_rollback(stack, tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="public DNS"):
        host.https_config(stack, True)
    stack.sites = [SiteSpec(name=name, apps=[]) for name in ("erp.example.com", "hr.example.com")]
    config = host.https_config(stack, True)
    assert "return 308" in config and "listen 443 ssl" in config
    assert "X-Forwarded-Proto https" in config and "Upgrade $http_upgrade" in config
    assert "listen 443" not in host.https_config(stack, False)
    monkeypatch.setattr(host, "NGINX", tmp_path)
    path = host.public_path(stack)
    path.write_text("unmanaged")
    with pytest.raises(ValueError, match="Unmanaged"):
        host.https(stack, Mock(), True)
    old = f"# Managed by Ultio for {stack.project}\nold"
    path.write_text(old)
    install = Mock()
    sudo = Mock()
    monkeypatch.setattr(host, "privileged", sudo)
    monkeypatch.setattr(host, "probe", Mock())
    monkeypatch.setattr(host, "verify_public", Mock(side_effect=RuntimeError("verification")))
    monkeypatch.setattr(host, "_install", install)
    run = Mock()
    with pytest.raises(RuntimeError, match="verification"):
        host.https(stack, run, True)
    assert install.call_args_list == [
        call(run, path, host.https_config(stack, False)),
        call(run, path, config),
        call(run, path, old),
    ]
    certbot = sudo.call_args_list[1].args
    assert certbot[1:3] == ("certbot", "certonly") and certbot.count("-d") == 2
    assert "--deploy-hook" in certbot and "certbot.timer" in sudo.call_args.args


def test_ubuntu_security_policy(tmp_path, monkeypatch):
    policy = 'Unattended-Upgrade::Allowed-Origins:: "${distro_id}:${distro_codename}-security";'
    sudo = Mock(return_value=SimpleNamespace(stdout=policy))
    monkeypatch.setattr(host, "PERIODIC", tmp_path / "periodic")
    monkeypatch.setattr(host, "privileged", sudo)
    host.security_updates(Mock(), False)
    assert "--dry-run" in sudo.call_args.args
    assert not any("systemctl" in c.args for c in sudo.call_args_list)
    sudo.return_value.stdout = policy + '\nUnattended-Upgrade::Allowed-Origins:: "other";'
    with pytest.raises(ValueError, match="security-only"):
        host.security_updates(Mock(), True)
    sudo.return_value.stdout = policy + '\nUnattended-Upgrade::Automatic-Reboot "true";'
    with pytest.raises(ValueError, match="reboots"):
        host.security_updates(Mock(), True)
    sudo.return_value.stdout = (
        policy
        + '\nAPT::Periodic::Enable "1";\nAPT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";'
    )
    host.security_updates(Mock(), True)
    assert "apt-daily-upgrade.timer" in sudo.call_args.args


def test_restic_key_is_private(stack):
    run = Mock()
    backups.restic(stack, run, "init")
    key = stack.credentials / "restic-password"
    assert key.stat().st_mode & 0o777 == 0o600
    assert key.read_text().strip() not in str(run.cmd.call_args)
    assert "sftp.args=-oBatchMode=yes -oStrictHostKeyChecking=yes" in run.cmd.call_args.args
    key.chmod(0o644)
    with pytest.raises(ValueError, match="0600"):
        backups.restic(stack, run, "snapshots")


def test_backup_always_restarts_after_failed_copy(stack, monkeypatch):
    live = {
        service: {"Config": {"Image": stack.image}, "Mounts": [{"Name": stack.project + "_" + volume}]}
        for volume, service in backups.VOLUMES.items()
    }
    monkeypatch.setattr(backups, "services", Mock(return_value=live))
    monkeypatch.setattr(backups, "check_space", Mock())
    restic = Mock()
    compose = Mock()
    monkeypatch.setattr(backups, "restic", restic)
    monkeypatch.setattr(Deployment, "_compose", compose)
    monkeypatch.setattr(Deployment, "_check_volumes", Mock())
    copy = Mock(side_effect=OSError("disk full"))
    monkeypatch.setattr(backups, "archive", copy)
    run = Mock()
    with pytest.raises(OSError, match="disk full"):
        backups.backup(stack, run)
    assert [c.args[1] for c in compose.call_args_list] == ["stop", "start"]
    assert not copy.call_args.args[-1].parent.exists()
    assert restic.call_count == 1


def test_restore_rejects_wrong_project_before_docker(stack, monkeypatch):
    def wrong(*args):
        stage = Path(args[args.index("--target") + 1])
        data = {"profile": stack.model_dump() | {"name": "somebody-else"}}
        (stage / "manifest.json").write_text(json.dumps(data))

    monkeypatch.setattr(backups, "restic", wrong)
    run = Mock()
    with pytest.raises(ValueError, match="different project"):
        backups.restore_test(stack, run)
    run.cmd.assert_not_called()


def test_alert_history_and_recovery(stack, monkeypatch):
    notify = Mock()
    monkeypatch.setattr(maintenance, "notify", notify)
    check = Mock(
        side_effect=[RuntimeError("private diagnostics"), RuntimeError("private diagnostics"), "working"]
    )
    monkeypatch.setattr(maintenance, "health", check)
    run = Mock()
    for _ in range(2):
        with pytest.raises(RuntimeError):
            maintenance.checked(stack, run, "health")
    maintenance.checked(stack, run, "health")
    assert [c.args[1] for c in notify.call_args_list] == ["failed", "recovered"]
    maintenance.history(stack, run)
    assert "private diagnostics" not in str(notify.call_args_list) + str(run.log.call_args_list)
    assert "working" in str(run.log.call_args_list)


def test_no_insecure_alert_delivery(stack, monkeypatch):
    url = stack.credentials / "alert-url"
    url.write_text("http://example.com/secret")
    url.chmod(0o600)
    with pytest.raises(RuntimeError, match="HTTPS"):
        maintenance.notify(stack, "failed", "alert")
    url.write_text("https://example.com/secret")
    client = Mock()
    client.return_value.getresponse.return_value.status = 204
    monkeypatch.setattr(maintenance.http.client, "HTTPSConnection", client)
    maintenance.notify(stack, "failed", "alert")
    assert client.return_value.request.call_args.args[:2] == ("POST", "/secret")


def test_scheduled_backup_does_not_repeat_downtime(stack, monkeypatch):
    stack.operations.backup_hour = datetime.now(UTC).hour
    monkeypatch.setattr(maintenance, "health", Mock(return_value="ok"))
    monkeypatch.setattr(maintenance, "local_docker", Mock())
    backup = Mock(side_effect=RuntimeError("upload failed"))
    drill = Mock()
    monkeypatch.setattr(maintenance, "backup", backup)
    monkeypatch.setattr(maintenance, "restore_test", drill)
    with pytest.raises(RuntimeError, match="backup"):
        maintenance.maintain(stack, Mock())
    maintenance.maintain(stack, Mock())
    backup.assert_called_once()
    drill.assert_called_once()


def test_timer_scope_and_removal(stack, profile, monkeypatch):
    monkeypatch.setattr(maintenance, "restic", Mock())
    monkeypatch.setattr(maintenance.shutil, "which", lambda _: "/usr/bin/uv")
    run = Mock()
    run.cmd.return_value.stdout = "yes"
    maintenance.schedule(stack, run, profile, True)
    folder = Path.home() / ".config/systemd/user"
    content = (folder / f"{stack.project}-maintenance.service").read_text()
    assert "test %% profile.toml" in content and "--expected-project " + stack.project in content
    assert "restic-password" not in content
    maintenance.schedule(stack, run, profile, False)
    assert not list(folder.iterdir())


def test_operations_menu(profile, monkeypatch):
    app = ui.DeploymentUI(profile)
    perform = Mock()
    monkeypatch.setattr(ui, "perform", perform)

    async def scenario():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.press("f7")
            assert isinstance(app.screen, OperationsMenu)
            await pilot.click("#ops-backup")
            assert isinstance(app.screen, Decision)
            assert "Stop services" in str(app.screen.query_one(Static).content)
            await pilot.click("#no")
            perform.assert_not_called()
            await pilot.press("f7")
            await pilot.click("#ops-health")
            await app.workers.wait_for_complete()
            assert perform.call_args.args[2] == "health"

    asyncio.run(scenario())


def test_check_staging_space_before_downtime(stack, monkeypatch):
    run = Mock()
    run.cmd.return_value.stdout = "12345 /snapshot"
    monkeypatch.setattr(backups.shutil, "disk_usage", lambda path: SimpleNamespace(free=100))
    with pytest.raises(RuntimeError, match="Insufficient free space"):
        backups.check_space(stack, run)
    args = run.cmd.call_args.args
    assert "--network=none" in args
    assert sum("readonly" in arg for arg in args) == 3


def test_changed_nginx_config_revises_compose_label(stack):
    run = Mock()
    stack._compose(run, "config")
    original = run.cmd.call_args.kwargs["env"]["ULTIO_NGINX_REVISION"]
    stack.sites.append(SiteSpec(name="second.localhost", apps=[]))
    stack._compose(run, "config")
    assert run.cmd.call_args.kwargs["env"]["ULTIO_NGINX_REVISION"] != original
