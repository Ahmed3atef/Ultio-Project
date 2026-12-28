"""Provision a clean site or apply a site profile to a new Bench site.

setup orders checkouts, creation, installation and asset builds. _create selects
the Bench database options, _install handles rollback decisions and _wizard
runs initial setup with the country defaults calculated by _wizard_args.
_wizard_finished checks the wizard response before direct demo creation.
_demo_check reads queue and site state using the Bench environment.
"""

import json
from datetime import date
from pathlib import Path

from .assets import build_pending
from .config import CORE, App, Site
from .git import checkout
from .runner import CommandError, Runner

FISCAL_DATES = {
    "Australia": ("07-01", "06-30"),
    "Bangladesh": ("07-01", "06-30"),
    "Costa Rica": ("10-01", "09-30"),
    "Egypt": ("07-01", "06-30"),
    "Ethiopia": ("07-08", "07-07"),
    "Hong Kong": ("04-01", "03-31"),
    "India": ("04-01", "03-31"),
    "Iran": ("06-23", "06-22"),
    "Kenya": ("07-01", "06-30"),
    "Malaysia": ("07-01", "06-30"),
    "Myanmar": ("04-01", "03-31"),
    "Nepal": ("07-16", "07-15"),
    "New Zealand": ("04-01", "03-31"),
    "Pakistan": ("07-01", "06-30"),
    "Singapore": ("04-01", "03-31"),
    "South Africa": ("03-01", "02-28"),
    "Thailand": ("10-01", "09-30"),
    "United Kingdom": ("04-01", "03-31"),
}

WIZARD_DEFAULTS = {
    "language": "English",
    "country": "Egypt",
    "currency": "EGP",
    "timezone": "Africa/Cairo",
    "full_name": "Admin",
    "email": "admin@localhost",
    "password": "admin",
    "company_name": "",
    "company_abbr": "",
    "chart_of_accounts": "Standard",
    "domain": "",
}


def setup(
    run: Runner, site: Site, skipped: set[str], *, install: bool, db: str, password: str, wizard: bool
) -> None:
    name = site.site_name
    if (run.bench / "sites" / name).is_dir():
        run.log(f"Skipping existing site {name}")
        return
    if not install:
        _create(run, name, db, password)
        return

    apps = {app.name: app for app in site.apps if app.name not in skipped}
    for core in CORE:
        if core not in apps or not apps[core].branch:
            raise RuntimeError(
                f"{name} requires {core} and its branch or tag. Check the profile and skipped apps."
            )

    run.stage(f"Checking out apps for {name}")
    for app in apps.values():
        checkout(run, app)
    _create(run, name, db, password)
    installed = []
    for core in CORE:
        if _install(run, name, apps[core]):
            installed.append(core)
    if wizard:
        _wizard(run, site)
    for app in apps.values():
        if app.name not in CORE and _install(run, name, app):
            installed.append(app.name)

    run.stage(f"Migrating {name}")
    run.cmd("bench", "--site", name, "migrate")
    build_pending(run, installed)
    run.log(f"Site ready: {name}")


def _create(run: Runner, name: str, db: str, password: str) -> None:
    run.stage(f"Creating {name} on {db}")
    run.cmd("bench", "set-config", "-g", "db_host", db)
    options = [f"--db-host={db}"]
    if db == "mariadb":
        flags = run.cmd("bench", "new-site", "--help", quiet=True).stdout
        if "--mariadb-user-host-login-scope" in flags:
            options.append("--mariadb-user-host-login-scope=%")
        elif "--no-mariadb-socket" in flags:
            options.append("--no-mariadb-socket")

    run.secret(password)
    run.secret("123")
    run.cmd(
        "bench",
        "new-site",
        "--db-root-username=root",
        "--db-root-password=123",
        f"--db-type={db}",
        f"--admin-password={password}",
        name,
        *options,
    )


def _install(run: Runner, name: str, app: App) -> bool:
    run.stage(f"Installing {app.name} at {app.branch} on {name}")
    try:
        run.cmd("bench", "--site", name, "install-app", app.name)
    except CommandError:
        if run.confirm(f"Failed to install {app.name}. Roll back this app and stop? Choose No to skip it."):
            run.cmd(
                "bench",
                "--site",
                name,
                "uninstall-app",
                app.name,
                "--force",
                "--no-backup",
                input="y\n",
                check=False,
            )
            raise
        run.log(f"Skipping failed app {app.name}")
        return False
    return True


def _wizard(run: Runner, site: Site) -> None:
    run.stage("Checking the default queue for orphaned jobs")
    orphans = _demo_check(run, "orphans")
    if orphans:
        run.log(
            f"Default queue has jobs for missing sites: {', '.join(orphans)}. Skipping the shared worker."
        )
    run.stage(f"Running setup wizard for {site.site_name} with demo data")
    args = _wizard_args(site, date.today())
    # Disable the enqueue hook when creating demo data directly.
    args["setup_demo"] = int(not orphans)
    password = str(args["password"])
    run.secret(password)
    run.secret(json.dumps(password)[1:-1])
    wizard = run.cmd(
        "bench",
        "--site",
        site.site_name,
        "execute",
        "frappe.desk.page.setup_wizard.setup_wizard.setup_complete",
        "--args",
        json.dumps([args]),
    )
    if orphans:
        if not _wizard_finished(wizard.stdout):
            raise RuntimeError(
                f"Setup wizard has not finished on {site.site_name}. Demo data was not started."
            )
        run.stage(f"Creating demo data directly on {site.site_name}")
        run.cmd("bench", "--site", site.site_name, "execute", "erpnext.setup.demo.setup_demo_data")
    else:
        run.stage("Processing demo data")
        run.cmd("bench", "worker", "--queue", "default", "--burst")

    run.stage(f"Verifying demo data on {site.site_name}")
    missing = _demo_check(run, "verify", site.site_name)
    if missing:
        raise RuntimeError(f"Demo data incomplete on {site.site_name}. Missing: {', '.join(missing)}.")


def _wizard_finished(output: str) -> bool:
    # Bench can print update notices after the wizard's JSON response.
    for line in reversed(output.splitlines()):
        if line.startswith('{"status"'):
            return json.loads(line)["status"] == "ok"
    return False


def _demo_check(run: Runner, *args: str) -> list[str]:
    result = run.cmd(
        run.bench / "env/bin/python",
        "-I",
        Path(__file__).with_name("demo_checks.py"),
        *args,
        cwd=run.bench / "sites",
        quiet=True,
    )
    return json.loads(result.stdout)


def _wizard_args(site: Site, today: date) -> dict[str, str | int]:
    args = {key: site.setup.get(key, default) for key, default in WIZARD_DEFAULTS.items()}
    start, end = FISCAL_DATES.get(args["country"], ("01-01", "12-31"))
    year = today.year if today.strftime("%m-%d") >= start else today.year - 1
    return {
        **args,
        "fy_start_date": f"{year}-{start}",
        "fy_end_date": f"{year + 1}-{end}",
        "enable_telemetry": 0,
        "allow_recording_first_session": 0,
    }
