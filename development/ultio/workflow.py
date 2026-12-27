"""Validate the selected work, initialize Bench and run ordered setup steps."""

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import apps, git, sites
from .config import BRANCH, CORE, REPO, App, Site, check_version
from .runner import Runner

MODES = {
    "install": "Install apps and set up sites",
    "sites-only": "Create sites from profiles without apps",
    "clean": "Create one clean site",
    "get-apps": "Fetch and register apps only",
    "switch-refs": "Switch existing Git branches and tags",
    "start": "Start Bench",
}


@dataclass
class Plan:
    mode: str
    bench: Path
    apps: list[App] = field(default_factory=list)
    sites: list[Site] = field(default_factory=list)
    db: str = "mariadb"
    password: str = field(default="admin", repr=False)
    repo: str = REPO
    branch: str = BRANCH
    python: str = ""
    node: str = ""
    verbose: bool = False
    wizard: bool = True
    start: bool = False
    fetch: bool = True
    keep_going: bool = False

    def validate(self) -> None:
        if self.bench.exists() and not (self.bench / "apps").is_dir():
            raise ValueError(f"{self.bench} exists but has no Bench apps directory")
        if self.mode in ("start", "switch-refs") and not self.bench.is_dir():
            raise ValueError(f"No bench at {self.bench}. Check Settings.")
        if self.mode == "switch-refs" and (len(self.sites) != 1 or not self.sites[0].apps):
            raise ValueError("Select exactly one profile containing app refs")
        if self.mode in ("install", "clean", "sites-only") and not self.sites:
            raise ValueError("Select at least one site")
        if self.mode in ("install", "get-apps") and not self.apps:
            raise ValueError("Select at least one app")
        if self.mode in ("start", "switch-refs"):
            return
        if not self.bench.exists():
            check_version(self.branch)
            if not self.repo or not self.branch or self.bench.name.startswith("-"):
                raise ValueError("Check the bench name, repository and branch")
        if self.db not in ("mariadb", "postgresql") or not self.password:
            raise ValueError("Check database type and administrator password")
        if self.mode == "install":
            available = {app.folder for app in self.apps} | {"frappe"}
            for site in self.sites:
                if (self.bench / "sites" / site.site_name).is_dir():
                    continue
                required = {app.name for app in site.apps}
                if missing := set(CORE) - required:
                    raise ValueError(f"{site.site_name} needs refs for {', '.join(sorted(missing))}")
                for name in required - available:
                    if not (self.bench / "apps" / name).is_dir():
                        raise ValueError(f"Select {name} in Apps for {site.site_name}")

    def summary(self) -> str:
        self.validate()
        lines = [MODES[self.mode], f"Bench   {self.bench}"]
        if not self.bench.exists():
            lines.append(
                f"Initialize   {self.branch}   Python {self.python or 'default'}   Node {self.node or 'default'}"
            )
        if self.mode in ("install", "sites-only", "clean"):
            lines.append(f"Database   {self.db}")
        if self.mode == "install":
            lines.append("Setup wizard and demo data   " + ("yes" if self.wizard else "no"))
        if self.apps:
            existing = [app.folder for app in self.apps if (self.bench / "apps" / app.folder).is_dir()]
            missing = [app.folder for app in self.apps if app.folder not in existing]
            if existing:
                lines.append("Check and reuse   " + ", ".join(existing))
            if missing:
                lines.append("Fetch   " + ", ".join(missing))
        for site in self.sites:
            exists = (self.bench / "sites" / site.site_name).is_dir()
            skip = exists and self.mode != "switch-refs"
            lines.append(f"\n{site.site_name}" + ("   •   already exists, will skip" if skip else ""))
            if not skip and self.mode in ("install", "switch-refs"):
                lines.extend(f"  {app.name}   →   {app.branch}" for app in site.apps)
        if self.mode in ("install", "switch-refs"):
            lines.append("\nChanging app refs affects every site on this bench.")
        if self.mode == "switch-refs":
            lines.append(f"Fetch first   {self.fetch}     Continue on error   {self.keep_going}")
        if self.start:
            lines.append("Start Bench after setup")
        return "\n".join(lines)

    def execute(self, run: Runner, progress: Callable[[int, int], None] | None = None) -> None:
        self.validate()
        if self.mode == "switch-refs":
            run.stage("Switching Git refs")
            git.switch(run, self.sites[0], self.fetch, self.keep_going)
        elif self.mode != "start":
            self._install(run, progress)
        if self.mode == "start" or self.start:
            run.stage("Starting Bench")
            run.cmd("bench", "start")
        run.stage("Finished")

    def _install(self, run: Runner, progress: Callable[[int, int], None] | None) -> None:
        total = 1 + bool(self.apps) + len(self.sites)
        if progress:
            progress(0, total)
        run.stage("Preparing Bench")
        self._prepare(run)
        skipped = set()
        if self.apps:
            if progress:
                progress(1, total)
            run.stage("Fetching and registering apps")
            skipped = apps.acquire(run, self.apps)
            if self.mode == "install" and skipped.intersection(CORE):
                raise RuntimeError("Cannot set up sites with skipped core apps")
        for index, site in enumerate(self.sites, 1 + bool(self.apps)):
            if progress:
                progress(index, total)
            run.stage(f"Setting up {site.site_name}")
            sites.setup(
                run,
                site,
                skipped,
                install=self.mode == "install",
                db=self.db,
                password=self.password,
                wizard=self.wizard,
            )
        if progress:
            progress(total, total)

    def _prepare(self, run: Runner) -> None:
        if self.node:
            versions = Path(os.environ.get("NVM_DIR", Path.home() / ".nvm")) / "versions/node"
            version = self.node.removeprefix("v")
            matches = [
                p
                for p in versions.glob("v*")
                if (p.name == f"v{version}" or p.name.startswith(f"v{version}."))
                and (p / "bin/node").is_file()
            ]
            if not matches:
                raise ValueError(f"Node {version} is not installed in {versions}")
            selected = max(matches, key=lambda p: tuple(map(int, p.name[1:].split("."))))
            run.env["PATH"] = f"{selected}/bin:{run.env['PATH']}"
        if not self.bench.exists():
            args = [
                "bench",
                "init",
                "--skip-redis-config-generation",
                f"--frappe-path={self.repo}",
                f"--frappe-branch={self.branch}",
            ]
            if self.verbose:
                args.append("--verbose")
            if self.python:
                path = Path(self.python).expanduser()
                if not path.is_file():
                    path = (
                        Path(os.environ.get("PYENV_ROOT", Path.home() / ".pyenv"))
                        / "versions"
                        / self.python
                        / "bin/python"
                    )
                if not path.is_file():
                    raise ValueError(f"Python {self.python} is not installed")
                args.extend(["--python", str(path.absolute())])
            run.cmd(*args, self.bench.name, cwd=self.bench.parent)
            for key, value in (
                ("db_type", self.db),
                ("redis_cache", "redis://redis-cache:6379"),
                ("redis_queue", "redis://redis-queue:6379"),
                ("redis_socketio", "redis://redis-queue:6379"),
                ("developer_mode", "1"),
                ("allow_tests", "1"),
            ):
                run.cmd("bench", "set-config", "-gp" if value == "1" else "-g", key, value)
            if not (self.bench / "apps/frappe/node_modules").is_dir():
                run.cmd("bench", "setup", "requirements", "--node", "frappe")
