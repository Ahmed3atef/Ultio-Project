"""Per-project maintenance schedule, health history and state-change notifications."""

import http.client
import json
import os
import shutil
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import psutil

from .backups import backup, restic, restore_test, services
from .checks import local_docker
from .deploy import DIRECTORY, Deployment
from .host import probe, public_path
from .monitor import sample
from .runner import Runner

DAY = 86400
HEADER = "# Managed by Ultio"


def notify(stack: Deployment, status: str, message: str) -> None:
    path = stack.credentials / "alert-url"
    if not path.exists():
        return
    if path.is_symlink() or path.stat().st_mode & 0o077 or not path.is_file():
        raise ValueError(f"Use a private file with mode 0600 at {path}")
    try:
        url = urlsplit(path.read_text().strip())
        if url.scheme != "https" or not url.hostname or url.username or url.fragment:
            raise ValueError
        conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=10)
        try:
            payload = json.dumps({"project": stack.project, "status": status, "message": message})
            conn.request(
                "POST",
                url.path + ("?" + url.query if url.query else ""),
                payload,
                {"Content-Type": "application/json"},
            )
            if not 200 <= conn.getresponse().status < 300:
                raise ValueError
        finally:
            conn.close()
    except (ValueError, OSError, http.client.HTTPException) as error:
        raise RuntimeError("Could not deliver HTTPS alert. Check the private alert-url file.") from error


def database(stack: Deployment) -> sqlite3.Connection:
    db = sqlite3.connect(stack.credentials / "operations.sqlite3")
    db.execute("CREATE TABLE IF NOT EXISTS events (at INTEGER, action TEXT, ok INTEGER, message TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS alerts (action TEXT PRIMARY KEY, message TEXT)")
    return db


def record(stack: Deployment, run: Runner, action: str, ok: bool, message: str) -> None:
    run.log(message)
    with closing(database(stack)) as db:
        now = int(time.time())
        with db:
            db.execute("DELETE FROM events WHERE at < ?", (now - 30 * DAY,))
            db.execute("INSERT INTO events VALUES (?,?,?,?)", (now, action, ok, message))
        previous = db.execute("SELECT message FROM alerts WHERE action=?", (action,)).fetchone()
        if ok and previous:
            notify(stack, "recovered", f"{action} recovered")
            with db:
                db.execute("DELETE FROM alerts WHERE action=?", (action,))
        elif not ok and not previous:
            notify(stack, "failed", message)
            with db:
                db.execute("INSERT INTO alerts VALUES (?,?)", (action, message))


def history(stack: Deployment, run: Runner) -> None:
    with closing(database(stack)) as db:
        rows = db.execute(
            "SELECT datetime(at,'unixepoch'),ok,message FROM events ORDER BY rowid DESC LIMIT 30"
        ).fetchall()
        for stamp, ok, message in rows:
            run.log(f"{stamp} UTC  {'OK' if ok else 'FAIL'}  {message}")
        if not rows:
            run.log("No recorded operations yet.")


class ThresholdExceeded(RuntimeError):
    pass


def health(stack: Deployment, run: Runner) -> str:
    snapshot = sample(stack.project)
    cpu = snapshot.host.cores * 100 / snapshot.cpus
    ram = snapshot.host.memory * 100 / snapshot.capacity
    disk = psutil.disk_usage("/").percent
    line = (
        f"Host CPU {cpu:.1f}% RAM {ram:.1f}% disk {disk:.1f}% | "
        f"Stack CPU {snapshot.total.cores / snapshot.cpus:.1%} RAM {snapshot.total.memory / snapshot.capacity:.1%}"
    )
    services(stack, run)
    tls = public_path(stack).exists()
    for site in stack.sites:
        probe(site.name, stack.port)
        if tls:
            probe(site.name, 443, True)
    limits = stack.operations
    if cpu >= limits.cpu_percent or ram >= limits.ram_percent or disk >= limits.disk_percent:
        raise ThresholdExceeded("Threshold exceeded. " + line)
    return line


def checked(stack: Deployment, run: Runner, action: str) -> None:
    try:
        if action == "health":
            result = health(stack, run)
        else:
            local_docker(run)
            {"backup": backup, "restore-test": restore_test}[action](stack, run)
            result = f"{action} succeeded for {stack.project}"
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        # Keep diagnostics local. Never forward arbitrary Docker logs or credentials.
        message = (
            str(error)
            if isinstance(error, ThresholdExceeded)
            else f"{action} failed for {stack.project}. Check the Ultio log."
        )
        record(stack, run, action, False, message)
        raise RuntimeError(f"{action} failed. {error}") from error
    else:
        record(stack, run, action, True, result)


def maintain(stack: Deployment, run: Runner) -> None:
    now = datetime.now(UTC)
    jobs = ["health"]
    if now.hour == stack.operations.backup_hour:
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        with closing(database(stack)) as db:
            recent = dict(db.execute("SELECT action,max(at) FROM events WHERE ok=1 GROUP BY action"))
            # A failed cold backup must not take the site down again every five minutes.
            attempted = dict(db.execute("SELECT action,max(at) FROM events GROUP BY action"))
        for action, days in (("backup", 1), ("restore-test", 7)):
            if attempted.get(action, 0) < midnight and recent.get(action, 0) < midnight - (days - 1) * DAY:
                jobs.append(action)
    failures = []
    for action in jobs:
        try:
            checked(stack, run, action)
        except (OSError, ValueError, RuntimeError) as error:
            run.log(str(error))
            failures.append(action)
    if failures:
        raise RuntimeError("Unsuccessful operations " + ", ".join(failures))


def unit_files(stack: Deployment, profile: Path) -> dict[str, str]:
    def quote(path: Path | str) -> str:
        value = str(path)
        if any(c in value for c in "\n\r\x00"):
            raise ValueError("Invalid path for systemd")
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'

    uv = shutil.which("uv")
    if not uv:
        raise ValueError("Install uv first")
    uv_dir = Path(uv).parent
    if ":" in str(uv_dir):
        raise ValueError("Invalid uv directory")
    command = (
        f"{quote(DIRECTORY / 'ultio')} deploy maintain --config {quote(profile.resolve())} "
        f"--expected-project {stack.project} --yes"
    )
    name = stack.project + "-maintenance"
    return {
        name + ".service": f"""{HEADER}
[Unit]
Description=Ultio maintenance for {stack.project}

[Service]
Type=oneshot
UMask=0077
Environment={quote("PATH=" + str(uv_dir) + ":/usr/local/bin:/usr/bin:/bin")}
ExecStart=:{command}
TimeoutStartSec=infinity
""",
        name + ".timer": f"""{HEADER}
[Unit]
Description=Ultio health checks and backups for {stack.project}

[Timer]
OnCalendar=*-*-* *:00/5:00 UTC
Persistent=true

[Install]
WantedBy=timers.target
""",
    }


def schedule(stack: Deployment, run: Runner, profile: Path, enable: bool) -> None:
    folder = Path.home() / ".config/systemd/user"
    units = unit_files(stack, profile)
    timer = stack.project + "-maintenance.timer"
    for name in units:
        path = folder / name
        if path.is_symlink() or (path.exists() and not path.read_text().startswith(HEADER + "\n")):
            raise ValueError(f"Refusing to overwrite unmanaged unit {path}")
    if enable:
        restic(stack, run, "snapshots", "--tag", stack.project, "--latest", "1")
        linger = run.cmd(
            "loginctl", "show-user", str(os.getuid()), "--property=Linger", "--value", quiet=True
        )
        if linger.stdout.strip() != "yes":
            raise ValueError(
                "Enable login lingering for this account with loginctl enable-linger, then retry"
            )
        folder.mkdir(parents=True, exist_ok=True)
        for name, content in units.items():
            (folder / name).write_text(content)
        run.cmd("systemctl", "--user", "daemon-reload")
        run.cmd("systemctl", "--user", "enable", "--now", timer)
        run.cmd("systemctl", "--user", "is-active", timer)
    else:
        if not (folder / timer).exists():
            raise ValueError("No managed timer found")
        run.cmd("systemctl", "--user", "disable", "--now", timer)
        for name in units:
            (folder / name).unlink(missing_ok=True)
        run.cmd("systemctl", "--user", "daemon-reload")
