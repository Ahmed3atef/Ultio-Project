"""Configure the mounted Bench and create missing sites from a deployment plan on stdin.

Validate the image and existing sites before creating anything. Pass credentials to
Frappe through a private pipe and leave existing site data and credentials unchanged.
"""

import json
import logging
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

SITES = Path("sites")
READY = SITES / ".ultio-ready"
SETTINGS = {
    "db_host": "db",
    "db_port": 3306,
    "redis_cache": "redis://redis-cache:6379",
    "redis_queue": "redis://redis-queue:6379",
    "redis_socketio": "redis://redis-queue:6379",
    "socketio_port": 9000,
    "webserver_host": os.getenv("ULTIO_WEB_HOST", "127.0.0.1"),
    "webserver_port": 8000,
    "developer_mode": 0,
    "allow_tests": 0,
}
logger = logging.getLogger(__name__)


def provision(plan: dict) -> None:
    available = _validate_image(plan)
    planned = {site["name"] for site in plan["sites"]}
    for path in SITES.iterdir():
        # The sites volume also holds framework directories such as assets and flow-server.
        if (path / "site_config.json").is_file() and path.name not in planned:
            raise RuntimeError(f"Sites volume contains an unlisted site: {path.name}.")
    missing = []
    for site in plan["sites"]:
        path = SITES / site["name"]
        if path.exists():
            _verify_site(site)
            logger.info("Reusing %s.", site["name"])
        else:
            missing.append(site)

    _configure(available)
    for site in missing:
        _create(site, plan["db_password"])
    for site in plan["sites"]:
        _finish_setup(site["name"])
    if not READY.exists():
        READY.touch()


def serve() -> None:
    """Wait for first provisioning via Compose exec. Restarts reuse the persistent readiness marker."""
    while not READY.exists():
        time.sleep(1)
    command = sys.argv[2:] or ["honcho", "start", "--no-colour"]
    os.execvp(command[0], command)


def _validate_image(plan: dict) -> list[str]:
    apps = Path("apps")
    for app in ("frappe", "erpnext"):
        source = (apps / app / app / "__init__.py").read_text()
        version = re.search(r"""^__version__\s*=\s*["'](\d+)\.""", source, re.MULTILINE)
        if not version or int(version[1]) != plan["major"]:
            raise ValueError(f"Image does not contain the requested major version of {app}.")

    available = sorted(path.name for path in apps.iterdir() if (path / path.name / "__init__.py").is_file())
    for site in plan["sites"]:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", site["name"]):
            raise ValueError("Invalid site name.")
        missing = set(site["apps"]) - set(available)
        if missing:
            raise ValueError(f"Missing from the image: {', '.join(sorted(missing))}.")
    return available


def _configure(available: list[str]) -> None:
    common = SITES / "common_site_config.json"
    config = json.loads(common.read_text()) if common.exists() else {}
    config.update(SETTINGS)
    chromium = Path("/usr/lib/chromium/chromium-headless-shell")
    if chromium.is_file():
        config["chromium_path"] = str(chromium)
    _write_if_changed(common, json.dumps(config, indent=2) + "\n")
    _write_if_changed(SITES / "apps.txt", "\n".join(available) + "\n")


def _write_if_changed(path: Path, contents: str) -> None:
    if path.exists() and path.read_text() == contents:
        return
    with NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as temp:
        temp.write(contents)
    Path(temp.name).replace(path)


def _verify_site(site: dict) -> None:
    name = site["name"]
    config = SITES / name / "site_config.json"
    if not config.is_file():
        raise RuntimeError(f"Incomplete site {name}. Inspect the sites volume before retrying.")
    settings = json.loads(config.read_text())
    if settings.get("developer_mode") or settings.get("allow_tests"):
        raise RuntimeError(f"Development settings are enabled for {name}.")
    result = subprocess.run(
        ["bench", "--site", name, "list-apps", "--format", "json"],
        capture_output=True,
        text=True,
        check=True,
    )
    installed = json.loads(result.stdout).get(name, [])
    if set(installed) != {"frappe", *site["apps"]}:
        raise RuntimeError(f"Installed apps on {name} differ from the plan. Check the site before retrying.")


def _create(site: dict, db_password: str) -> None:
    name = site["name"]
    logger.info("Creating %s.", name)
    # Run Bench's new-site Click command from the sites directory. Click's default_map
    # accepts passwords from stdin without putting them in argv or the environment.
    command = [
        str(Path("env/bin/python").absolute()),
        "-I",
        "-c",
        (
            "import json, sys; from frappe.commands.site import new_site; "
            "new_site.main(prog_name='bench new-site', default_map=json.load(sys.stdin))"
        ),
        name,
        "--db-host=db",
        "--db-type=mariadb",
        "--mariadb-user-host-login-scope=%",
    ]
    for app in site["apps"]:
        if app != "frappe":
            command.extend(["--install-app", app])
    secrets = {"db_root_password": db_password, "admin_password": site["password"]}
    (SITES / f".{name}.pending-scheduler").touch()
    result = subprocess.run(
        command,
        check=False,
        input=json.dumps(secrets),
        cwd=SITES,
        capture_output=True,
        text=True,
    )
    if result.returncode:
        error = next(
            (
                line.split(":", 1)[0]
                for line in reversed(result.stderr.splitlines())
                if re.match(r"^[A-Za-z_.]+(?:Error|Exception):", line)
            ),
            f"exit {result.returncode}",
        )
        raise RuntimeError(
            f"Site creation failed for {name} ({error}). Inspect the database and sites volume."
        )
    _verify_site(site)
    logger.info("Created %s.", name)


def _finish_setup(name: str) -> None:
    pending = SITES / f".{name}.pending-scheduler"
    if pending.exists():
        subprocess.run(
            ["bench", "--site", name, "enable-scheduler"],
            capture_output=True,
            check=True,
        )
        pending.unlink()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if sys.argv[1:2] == ["serve"]:
        serve()
    try:
        plan = json.load(sys.stdin)
        if sys.argv[1:2] == ["verify"]:
            _validate_image(plan)
            for site in plan["sites"]:
                _verify_site(site)
                logger.info("Verified restored site %s.", site["name"])
        else:
            provision(plan)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(f"Provisioning stopped. {error}")
