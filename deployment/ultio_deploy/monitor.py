"""Sample the Linux host and Docker Compose projects, then render a shared CLI and dashboard report."""

import json
import re
import subprocess
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import psutil
from rich import box
from rich.console import Console, Group
from rich.filesize import pick_unit_and_suffix
from rich.live import Live
from rich.table import Table
from rich.text import Text

from .checks import local_docker
from .runner import Runner

INTERVAL = 5
UNITS = ("B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB")


@dataclass(frozen=True)
class Usage:
    name: str
    cores: float
    memory: int


@dataclass(frozen=True)
class Snapshot:
    project: str | None
    timestamp: str
    cpus: int
    capacity: int
    host: Usage
    rows: tuple[Usage, ...]

    @property
    def total(self) -> Usage:
        return Usage(
            f"Stack ({len(self.rows)})" if self.project else f"All stacks ({len(self.rows)})",
            sum(row.cores for row in self.rows),
            sum(row.memory for row in self.rows),
        )


def _docker(*args: str) -> list[str]:
    """Keep Docker diagnostics separate from the machine-readable rows and bound each poll."""
    try:
        result = subprocess.run(
            ["docker", *args],
            check=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Docker timed out while reading usage") from error
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Could not read Docker usage")
    return result.stdout.splitlines()


def _memory(value: str) -> int:
    # Docker's second value is the container limit, which may differ from server capacity.
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)", value.partition("/")[0].strip())
    if not match or match[2] not in UNITS:
        raise ValueError("Docker did not return a valid memory sample")
    return round(float(match[1]) * 1024 ** UNITS.index(match[2]))


def _usage(project: str | None, ids: dict[str, str]) -> tuple[Usage, ...]:
    # An empty argument list would return statistics for every container on the host.
    if not ids:
        return ()
    lines = _docker("stats", "--no-stream", "--no-trunc", "--format", "{{json .}}", *ids)
    rows = {}
    for line in lines:
        try:
            stat = json.loads(line)
            key = stat["ID"]
            if key in ids:
                rows[key] = Usage(
                    stat["Name"].removeprefix(ids[key] + "-"),
                    float(stat["CPUPerc"].removesuffix("%")) / 100,
                    _memory(stat["MemUsage"]),
                )
        except (KeyError, ValueError, AttributeError, TypeError) as error:
            raise RuntimeError("Docker returned an incomplete resource sample") from error
    if len(rows) != len(ids):
        raise RuntimeError("The running containers changed during sampling. Refresh to try again.")
    if project:
        return tuple(rows.values())
    groups = defaultdict(list)
    for key, row in rows.items():
        groups[ids[key]].append(row)
    return tuple(
        Usage(name, sum(row.cores for row in members), sum(row.memory for row in members))
        for name, members in groups.items()
    )


def sample(project: str | None) -> Snapshot:
    """Sample host CPU over the Docker stats interval. One fully used logical CPU equals one core."""
    local_docker(Runner(Path.cwd()))
    label = "com.docker.compose.project"
    selector = f"{label}={project}" if project else label
    lines = _docker(
        "ps",
        "--no-trunc",
        "--filter",
        f"label={selector}",
        "--filter",
        "status=running",
        "--format",
        '{{.ID}}\t{{.Label "com.docker.compose.project"}}',
    )
    ids = {}
    for line in lines:
        key, _, name = line.partition("\t")
        if key and name and (project is None or project == name):
            ids[key] = name
    cpus = psutil.cpu_count()
    if not cpus:
        raise RuntimeError("Cannot determine the host CPU count")
    psutil.cpu_percent()
    rows = _usage(project, ids)
    cpu = psutil.cpu_percent(interval=None if ids else 0.2)
    memory = psutil.virtual_memory()
    return Snapshot(
        project,
        datetime.now().strftime("%H:%M:%S"),
        cpus,
        memory.total,
        Usage("Server", cpu * cpus / 100, memory.total - memory.available),
        rows,
    )


def _size(value: int) -> str:
    unit, suffix = pick_unit_and_suffix(value, UNITS, 1024)
    return f"{value / unit:.2f} {suffix}"


def report(snapshot: Snapshot, by_cpu: bool = False) -> Group:
    """Show both the server and project on the same CPU and RAM scales."""
    table = Table(box=box.SIMPLE_HEAD, expand=True, padding=(0, 1), header_style="bold cyan")
    table.add_column("Container" if snapshot.project else "Compose project", ratio=1)
    for label in ("CPU", "Cores", "RAM", "RAM %"):
        table.add_column(label, justify="right", no_wrap=True)
    ordered = sorted(snapshot.rows, key=lambda u: (-(u.cores if by_cpu else u.memory), u.name))
    total = snapshot.total
    for row in (snapshot.host, total, *ordered):
        table.add_row(
            Text(row.name),
            f"{row.cores / snapshot.cpus:.2%}",
            f"{row.cores:.2f}",
            _size(row.memory),
            f"{row.memory / snapshot.capacity:.2%}",
            style="bold cyan" if row is total else "",
            end_section=row is total,
        )
    title = snapshot.project or "All Compose stacks"
    heading = Text(f"{title}   ·   {snapshot.timestamp}", style="bold")
    capacity = Text(f"Server capacity   {snapshot.cpus} logical CPUs   ·   {_size(snapshot.capacity)} RAM")
    note = "Percentages use total server capacity."
    if not ordered:
        note = "No running containers for this project." if snapshot.project else "No running Compose stacks."
    return Group(heading, capacity, table, Text(note, style="dim"))


def monitor(project: str | None, once: bool) -> int:
    """Print one snapshot for scripts or refresh in place in a terminal."""
    console = Console()
    try:
        if once or not sys.stdout.isatty():
            console.print(report(sample(project)))
            return 0
        with Live(console=console, auto_refresh=False) as live:
            while True:
                start = time.monotonic()
                live.update(Group(report(sample(project)), Text("Live · Ctrl+C to exit")), refresh=True)
                time.sleep(max(0, INTERVAL - (time.monotonic() - start)))
    except KeyboardInterrupt:
        return 0
