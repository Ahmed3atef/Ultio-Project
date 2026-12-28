"""Acquire selected repositories and register apps in the shared Bench environment.

acquire overlaps independent Git transfers. _install serializes Bench and uv changes,
_register handles editable installs and _constraints gathers the environment pins.
"""

import re
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

from . import assets, git
from .config import ROOT, App
from .runner import CommandError, Runner

DIRECT_URL = re.compile(r"^([\w.-]+)(?:\s*\[[^\]]+\])?\s*@\s*\S+")


def acquire(run: Runner, apps: list[App]) -> set[str]:
    """Stage clones outside apps/ so Bench and the dependency scanner see only ready repositories."""
    skipped = set()
    repos = run.bench / "apps"
    selected = _needed(run, apps)
    if not selected:
        return skipped
    with (
        TemporaryDirectory(dir=run.bench, prefix=".ultio-") as temp,
        ThreadPoolExecutor(max_workers=3) as pool,
    ):
        staging = Path(temp)
        clones = {
            name: pool.submit(git.transfer, run, run.bench, "clone", "--", app.url, staging / name)
            for name, app in selected.items()
            if app.url and not (repos / name).exists()
        }
        fetches = []
        try:
            for name, app in selected.items():
                run.check_cancelled()
                run.stage(f"Getting {name}")
                repo = repos / name
                new_repo = not repo.is_dir()
                if name in clones:
                    clones[name].result()
                    if not repo.exists():
                        (staging / name).rename(repo)
                if not _install(run, app, repo, staging / "constraints.txt"):
                    skipped.add(name)
                elif new_repo:
                    fetches.append(pool.submit(git.refresh, run, repo))
            for fetch in fetches:
                fetch.result()
        finally:
            for task in [*clones.values(), *fetches]:
                task.cancel()
    if skipped:
        run.log(f"Skipped due to dependency conflicts: {', '.join(sorted(skipped))}")
    return skipped


def _package_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _needed(run: Runner, apps: list[App]) -> dict[str, App]:
    registry = run.bench / "sites/apps.txt"
    registered = set(registry.read_text().splitlines()) if registry.exists() else set()
    installed = None
    needed = {}
    for app in apps:
        name = app.folder
        if (run.bench / "apps" / name).is_dir():
            if not app.frappe_app:
                run.log(f"Reusing repository {name}")
                continue
            # Bench may register an app before its Python installation succeeds.
            if name in registered:
                if installed is None:
                    installed = {_package_name(pin.split("==", 1)[0]) for pin in _pins(run)}
                if _package_name(name) in installed:
                    run.log(f"Reusing installed app {name}")
                    continue
        needed[name] = app
    return needed


def _install(run: Runner, app: App, repo: Path, constraints: Path) -> bool:
    if not repo.is_dir():
        _constraints(run, constraints, repo.name)
        env = {"UV_CONSTRAINT": str(constraints), "PIP_CONSTRAINT": str(constraints)}
        branch = ["--branch", app.branch] if app.branch else []
        run.cmd("bench", "get-app", app.name, *branch, env=env)
        return True
    if not app.frappe_app:
        return True
    return _register(run, repo, constraints)


def _register(run: Runner, repo: Path, constraints: Path) -> bool:
    registry = run.bench / "sites/apps.txt"
    entries = registry.read_text() if registry.exists() else ""
    registered = repo.name in entries.splitlines()
    python = run.bench / "env/bin/python"
    _constraints(run, constraints, repo.name)
    args = ["--python", python, "--constraint", constraints, "--editable", repo]
    if (repo / "requirements.txt").is_file():
        args.extend(["--requirement", repo / "requirements.txt"])
    try:
        run.cmd("uv", "pip", "install", "--dry-run", *args, quiet=True)
    except CommandError as exc:
        if "No solution found when resolving dependencies" not in exc.output:
            raise
        run.log(f"Skipping {repo.name} due to a dependency conflict.")
        return False
    run.cmd("uv", "pip", "install", *args)
    assets.mark_pending(run.bench, repo.name)
    if not registered:
        with registry.open("a") as handle:
            if entries and not entries.endswith("\n"):
                handle.write("\n")
            handle.write(repo.name + "\n")
    return True


def _constraints(run: Runner, destination: Path, app_name: str) -> None:
    pins = set()
    names = set()
    for repo in (run.bench / "apps").iterdir():
        for dependency in _requirements(repo):
            if match := DIRECT_URL.match(dependency):
                pins.add(dependency)
                names.add(match[1].lower())

    # An explicit URL in this checkout takes precedence over the default fork revision.
    baseline = ROOT / "scripts/constraints.txt"
    if baseline.is_file():
        for raw in baseline.read_text().splitlines():
            line = raw.strip()
            match = DIRECT_URL.match(line)
            if line and not line.startswith("#") and not (match and match[1].lower() in names):
                pins.add(line)

    installed = _pins(run)
    if app_name == "insights":
        # Insights requires a narrower sqlglot range than Frappe's sql_metadata dependency.
        installed = {pin for pin in installed if not pin.lower().startswith("sqlglot==")}
    pins.update(installed)
    destination.write_text("".join(f"{pin}\n" for pin in sorted(pins)))


def _pins(run: Runner) -> set[str]:
    installed = run.cmd(
        "uv",
        "pip",
        "list",
        "--quiet",
        "--python",
        run.bench / "env/bin/python",
        "--format",
        "freeze",
        quiet=True,
    )
    return {line for line in installed.stdout.splitlines() if "==" in line}


def _requirements(repo: Path) -> list[str]:
    dependencies = []
    project = repo / "pyproject.toml"
    if project.is_file():
        data = tomllib.loads(project.read_text()).get("project", {})
        dependencies.extend(data.get("dependencies", []))
        for group in data.get("optional-dependencies", {}).values():
            dependencies.extend(group)
    requirements = repo / "requirements.txt"
    if requirements.is_file():
        for line in requirements.read_text().splitlines():
            dependencies.append(line.partition(" #")[0].strip())
    return dependencies
