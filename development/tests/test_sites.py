"""Check site command order, wizard defaults and install failures without accessing a live Bench."""

import json
from datetime import date
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock, call

import pytest

from ultio import assets, sites
from ultio.config import CORE, App, Site
from ultio.runner import CommandError, Runner


@pytest.fixture
def run(tmp_path: Path) -> Mock:
    runner = Mock(spec=Runner, bench=tmp_path)
    runner.cmd.return_value = CompletedProcess([], 0, "")
    return runner


@pytest.fixture
def profile() -> Site:
    return Site(
        site_name="test.localhost",
        apps=[App(name=name, branch="main") for name in ("extra", *CORE, "optional")],
        setup={"company_name": "Acme", "password": "secret"},
    )


@pytest.mark.parametrize(
    ("db", "help_text", "expected"),
    [
        (
            "mariadb",
            "--mariadb-user-host-login-scope --no-mariadb-socket",
            "--mariadb-user-host-login-scope=%",
        ),
        ("mariadb", "--no-mariadb-socket", "--no-mariadb-socket"),
        ("mariadb", "", None),
        ("postgresql", "", None),
    ],
)
def test_clean_site(run: Mock, db: str, help_text: str, expected: str | None) -> None:
    run.cmd.return_value.stdout = help_text
    site = Site(site_name="clean.localhost")
    sites.setup(run, site, set(), install=False, db=db, password="a b", wizard=True)
    calls = [call("bench", "set-config", "-g", "db_host", db)]
    if db == "mariadb":
        calls.append(call("bench", "new-site", "--help", quiet=True))
    calls.append(
        call(
            "bench",
            "new-site",
            "--db-root-username=root",
            "--db-root-password=123",
            f"--db-type={db}",
            "--admin-password=a b",
            "clean.localhost",
            f"--db-host={db}",
            *([expected] if expected else []),
        )
    )
    assert run.cmd.call_args_list == calls
    run.secret.assert_any_call("a b")


def test_existing_site_is_untouched(run: Mock, profile: Site) -> None:
    (run.bench / "sites" / profile.site_name).mkdir(parents=True)
    sites.setup(run, profile, set(), install=True, db="mariadb", password="pw", wizard=True)
    run.cmd.assert_not_called()


def test_required_app_skipped_before_creation(run: Mock, profile: Site) -> None:
    with pytest.raises(RuntimeError, match="erpnext"):
        sites.setup(run, profile, {"erpnext"}, install=True, db="mariadb", password="pw", wizard=True)
    run.cmd.assert_not_called()


@pytest.mark.parametrize(("wizard", "orphans"), [(True, []), (True, ["fabrica.localhost"]), (False, [])])
def test_profile_order_and_skips(
    run: Mock, profile: Site, monkeypatch: pytest.MonkeyPatch, wizard: bool, orphans: list[str]
) -> None:
    check = (run.bench / "env/bin/python", "-I", Path(sites.__file__).with_name("demo_checks.py"))

    def command(*args, **kwargs) -> CompletedProcess:
        if args[:3] == check:
            assert kwargs["cwd"] == run.bench / "sites"
            return CompletedProcess(args, 0, json.dumps(orphans if args[3] == "orphans" else []))
        return CompletedProcess(args, 0, '{"status": "ok"}\nA newer version of bench is available\n')

    run.cmd.side_effect = command
    checkout = Mock()
    monkeypatch.setattr(sites, "checkout", checkout)
    for app in profile.apps:
        (run.bench / "apps" / app.name).mkdir(parents=True)
    assets.mark_pending(run.bench, "extra")
    (run.bench / "apps/extra/package.json").write_text("{}")
    sites.setup(run, profile, {"optional"}, install=True, db="postgresql", password="pw", wizard=wizard)
    assert checkout.call_args_list == [call(run, app) for app in profile.apps if app.name != "optional"]
    prefix = ("bench", "--site", profile.site_name)
    expected = [(*prefix, "install-app", app) for app in CORE]
    commands = [
        entry.args for entry in run.cmd.call_args_list if entry.args[1] not in ("set-config", "new-site")
    ]
    if wizard:
        wizard_args = next(command[-1] for command in commands if "--args" in command)
        (payload,) = json.loads(wizard_args)
        assert payload["company_name"] == "Acme"
        assert payload["setup_demo"] == int(not orphans)
        assert payload["password"] == "secret"
        run.secret.assert_any_call("secret")
        expected.append((*check, "orphans"))
        expected.append(
            (
                *prefix,
                "execute",
                "frappe.desk.page.setup_wizard.setup_wizard.setup_complete",
                "--args",
                wizard_args,
            )
        )
        if orphans:
            expected.append((*prefix, "execute", "erpnext.setup.demo.setup_demo_data"))
            assert "fabrica.localhost" in str(run.log.call_args_list)
        else:
            expected.append(("bench", "worker", "--queue", "default", "--burst"))
        expected.append((*check, "verify", profile.site_name))
    expected.extend(
        [
            (*prefix, "install-app", "extra"),
            (*prefix, "migrate"),
            ("bench", "setup", "requirements", "--node", "extra"),
            ("bench", "build", "--app", "extra"),
        ]
    )
    assert commands == expected


def test_orphans_do_not_start_demo_before_wizard_finishes(run: Mock, profile: Site) -> None:
    run.cmd.side_effect = [
        CompletedProcess([], 0, '["old.localhost"]'),
        CompletedProcess([], 0, '{"status": "registered"}'),
    ]
    with pytest.raises(RuntimeError, match="wizard.*test.localhost"):
        sites._wizard(run, profile)
    assert run.cmd.call_count == 2


@pytest.mark.parametrize("orphans", [[], ["old.localhost"]])
def test_incomplete_demo_stops_setup(
    run: Mock, profile: Site, monkeypatch: pytest.MonkeyPatch, orphans: list[str]
) -> None:
    def command(*args, **kwargs) -> CompletedProcess:
        if "orphans" in args:
            return CompletedProcess(args, 0, json.dumps(orphans))
        if "verify" in args:
            return CompletedProcess(args, 0, '["Sales Order"]')
        return CompletedProcess(args, 0, '{"status": "ok"}')

    monkeypatch.setattr(sites, "checkout", Mock())
    run.cmd.side_effect = command
    with pytest.raises(RuntimeError, match="test.localhost.*Sales Order"):
        sites.setup(run, profile, set(), install=True, db="postgresql", password="pw", wizard=True)
    assert not any("migrate" in entry.args for entry in run.cmd.call_args_list)
    assert call("Site ready: test.localhost") not in run.log.call_args_list


@pytest.mark.parametrize("rollback", [True, False])
def test_failed_install_choice(run: Mock, profile: Site, rollback: bool) -> None:
    run.confirm.return_value = rollback
    run.cmd.side_effect = [CommandError("failed", 1, ""), CompletedProcess([], 0)]
    if rollback:
        with pytest.raises(CommandError):
            sites._install(run, profile.site_name, profile.apps[0])
        run.cmd.assert_called_with(
            "bench",
            "--site",
            profile.site_name,
            "uninstall-app",
            "extra",
            "--force",
            "--no-backup",
            input="y\n",
            check=False,
        )
    else:
        sites._install(run, profile.site_name, profile.apps[0])
        run.cmd.assert_called_once_with("bench", "--site", profile.site_name, "install-app", "extra")


@pytest.mark.parametrize(
    ("today", "start", "end"),
    [(date(2026, 6, 30), "2025-07-01", "2026-06-30"), (date(2026, 7, 1), "2026-07-01", "2027-06-30")],
)
def test_egypt_fiscal_year(profile: Site, today: date, start: str, end: str) -> None:
    args = sites._wizard_args(profile, today)
    assert (args["fy_start_date"], args["fy_end_date"]) == (start, end)


def test_shared_assets_built_once_across_sites(
    run: Mock, profile: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sites, "checkout", Mock())
    repo = run.bench / "apps/extra"
    repo.mkdir(parents=True)
    (repo / "package.json").write_text("{}")
    assets.mark_pending(run.bench, "extra")
    for name in ("one.localhost", "two.localhost"):
        site = profile.model_copy(update={"site_name": name})
        sites.setup(run, site, set(), install=True, db="postgresql", password="pw", wizard=False)
        assert call("bench", "--site", name, "install-app", "extra") in run.cmd.call_args_list
        assert call("bench", "--site", name, "migrate") in run.cmd.call_args_list
    assert run.cmd.call_args_list.count(call("bench", "setup", "requirements", "--node", "extra")) == 1
    assert run.cmd.call_args_list.count(call("bench", "build", "--app", "extra")) == 1


def test_pending_asset_work_survives_failed_build(run: Mock) -> None:
    assets.mark_pending(run.bench, "extra")
    run.cmd.side_effect = [CommandError("bench", 1, ""), CompletedProcess([], 0)]
    with pytest.raises(CommandError):
        assets.build_pending(run, ["extra"])
    assets.build_pending(run, ["extra"])
    assets.build_pending(run, ["extra"])
    assert run.cmd.call_args_list == [call("bench", "build", "--app", "extra")] * 2
