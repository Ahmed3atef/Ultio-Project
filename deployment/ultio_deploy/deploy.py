"""Load and review a production stack, protect its credentials and run local Compose operations."""

import hashlib
import json
import os
import re
import secrets
import socket
import stat
import tomllib
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal, Self

import tomlkit
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .checks import check_sites, local_docker, stack_lock
from .runner import Runner

DIRECTORY = Path(__file__).resolve().parents[1]
MAJOR = tomllib.loads((DIRECTORY / "stack.example.toml").read_text())["major"]
DEFAULT = DIRECTORY / "stack.toml"
Architecture = Literal["standard", "compact"]
DEDICATED = ("nginx", "node-socketio", "bench-scheduler", "bench-worker-short", "bench-worker-long")
StackName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$", max_length=32)]
HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


class SiteSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    name: str = Field(max_length=253)
    apps: list[str]

    @model_validator(mode="after")
    def validate_site(self) -> Self:
        labels = self.name.split(".")
        if len(labels) < 2 or not all(HOST_LABEL.fullmatch(label) for label in labels):
            raise ValueError("Use a lowercase site hostname such as erp.example.com")
        if len(set(self.apps)) != len(self.apps) or any(
            not re.fullmatch("[a-z][a-z0-9_]*", app) or app == "frappe" for app in self.apps
        ):
            raise ValueError("Use unique app names. Frappe is included automatically.")
        return self


class Operations(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    email: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_.+%-]+@[a-zA-Z0-9.-]+[.][a-zA-Z]+$")
    repository: str | None = Field(
        default=None,
        pattern=r"^sftp:(?:[a-zA-Z0-9_][a-zA-Z0-9_.-]*@)?[a-zA-Z0-9][a-zA-Z0-9.-]*:/[a-zA-Z0-9_./-]+$",
    )
    cpu_percent: int = Field(default=90, ge=1, le=100)
    ram_percent: int = Field(default=90, ge=1, le=100)
    disk_percent: int = Field(default=90, ge=1, le=100)
    backup_hour: int = Field(default=2, ge=0, le=23)


class Deployment(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    major: int
    name: StackName
    # Profiles written before the selector was added used host Nginx.
    architecture: Architecture = "compact"
    port: int = Field(ge=1024, le=65535)
    web_port: int = Field(default=8100 + MAJOR, ge=1024, le=65535)
    socketio_port: int = Field(default=9100 + MAJOR, ge=1024, le=65535)
    image: str = Field(pattern=r"^[a-z0-9][a-z0-9./:_-]*@sha256:[a-f0-9]{64}$")
    sites: list[SiteSpec] = Field(min_length=1)
    operations: Operations = Field(default_factory=Operations)

    @classmethod
    def load(cls, path: Path) -> Self:
        with path.open("rb") as source:
            return cls.model_validate(tomllib.load(source))

    def with_architecture(self, architecture: Architecture) -> Self:
        return self.model_validate(self.model_dump() | {"architecture": architecture})

    def save_architecture(self, path: Path, architecture: Architecture) -> Self:
        """Preserve comments and site settings when the operator confirms the selected layout."""
        document = tomlkit.parse(path.read_text())
        if self.model_validate(document.unwrap()) != self:
            raise ValueError("The profile changed on disk. Reload and review it again.")
        if self.architecture == architecture:
            return self
        selected = self.with_architecture(architecture)
        document["architecture"] = architecture
        with NamedTemporaryFile("w", dir=path.parent, delete=False) as temp:
            temp.write(tomlkit.dumps(document))
        Path(temp.name).replace(path)
        return selected

    @model_validator(mode="after")
    def validate_stack(self) -> Self:
        if self.architecture == "compact" and len({self.port, self.web_port, self.socketio_port}) != 3:
            raise ValueError("Choose distinct ports for host Nginx, Bench and Socket.IO")
        if self.major != MAJOR:
            raise ValueError(f"Use a version-{MAJOR} deployment profile on this branch")
        if len({site.name for site in self.sites}) != len(self.sites):
            raise ValueError("Each site must have a distinct hostname")
        return self

    @property
    def project(self) -> str:
        return f"ultio-v{self.major}-{self.name}"

    @property
    def credentials(self) -> Path:
        return Path.home() / ".config" / "ultio" / self.project

    @property
    def db_file(self) -> Path:
        return self.credentials / "db-root"

    def admin_file(self, site: SiteSpec) -> Path:
        return self.credentials / f"{site.name}.admin"

    def initialize(self) -> None:
        """Generate secrets only on explicit initialization. Repeating this adds credentials for new sites."""
        self.credentials.mkdir(mode=0o700, parents=True, exist_ok=True)
        record = self.credentials / "initialized"
        known = set(record.read_text().splitlines()) if record.exists() else set()
        for path in [self.db_file, *(self.admin_file(site) for site in self.sites)]:
            if path.name in known and not path.exists():
                raise ValueError(f"Restore the original credential from backup at {path}")
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                self._read_secret(path)
            else:
                with os.fdopen(fd, "w") as file:
                    file.write(secrets.token_urlsafe(36) + "\n")
            if path.name not in known:
                with record.open("a") as log:
                    log.write(path.name + "\n")

    @staticmethod
    def _read_secret(path: Path) -> str:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise ValueError(f"Expected a private file with mode 0600 at {path}")
        value = path.read_text().rstrip("\n")
        if not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", value):
            raise ValueError(f"Invalid credential file at {path}")
        return value

    def nginx_config(self) -> str:
        """Render the same hostname and WebSocket rules for both Nginx locations."""
        names = [site.name for site in self.sites]
        standard = self.architecture == "standard"
        template = (DIRECTORY / "nginx.conf.template").read_text()
        return template.format(
            project=self.project,
            listen="8080" if standard else f"127.0.0.1:{self.port}",
            names=" ".join(names),
            hosts="|".join(name.replace(".", "[.]") for name in names),
            web="bench:8000" if standard else f"127.0.0.1:{self.web_port}",
            socketio="node-socketio:9000" if standard else f"127.0.0.1:{self.socketio_port}",
            assets=(
                "    location /assets/ { root /home/frappe/frappe-bench/sites; try_files $uri =404; }\n"
                if standard
                else ""
            ),
        )

    def summary(self) -> str:
        lines = [f"Local Docker host   {self.project}   /   Frappe {self.major}"]
        if self.architecture == "standard":
            lines.extend(
                [
                    "Standard   9 containers · dedicated workers, scheduler and Socket.IO",
                    f"Container Nginx   127.0.0.1:{self.port}   /   HTTP and Socket.IO",
                ]
            )
        else:
            lines.extend(
                [
                    "Compact   4 containers · one worker shares all queues. Long jobs can delay short jobs.",
                    f"Host Nginx   127.0.0.1:{self.port}   /   generate with ./ultio deploy nginx",
                    f"Bench   127.0.0.1:{self.web_port}   /   Socket.IO   127.0.0.1:{self.socketio_port}",
                ]
            )
        lines.extend(
            [
                f"Bench   {self.project}-bench-1",
                f"Image   {self.image}",
                f"Credentials   {self.credentials}",
                "Create missing sites and check existing apps. Volumes are retained.",
            ]
        )
        for site in self.sites:
            lines.append(f"  {site.name}   {' + '.join(['frappe', *site.apps])}")
        return "\n".join(lines)

    def _payload(self, run: Runner) -> str:
        data = {"major": self.major, "db_password": self._read_secret(self.db_file), "sites": []}
        run.secret(data["db_password"])
        for site in self.sites:
            password = self._read_secret(self.admin_file(site))
            run.secret(password)
            data["sites"].append({**site.model_dump(), "password": password})
        return json.dumps(data)

    def _compose(self, run: Runner, *args: str, **kwargs):
        # v15 Socket.IO authenticates against the site's origin on the Bench HTTP port.
        override = []
        if self.major == 15 and args[0] in ("config", "up"):
            names = [site.name for site in self.sites]
            if self.architecture == "standard":
                routing = {"networks": {"default": {"aliases": names}}}
            else:
                routing = {"extra_hosts": dict.fromkeys(names, "127.0.0.1")}
            override = ["--file", "-"]
            kwargs["input"] = json.dumps({"services": {"bench": routing}})
        config = self.nginx_config()
        return run.cmd(
            "docker",
            "compose",
            "--env-file",
            os.devnull,
            "--project-name",
            self.project,
            "--file",
            DIRECTORY / "compose.yaml",
            "--file",
            DIRECTORY / f"compose.{self.architecture}.yaml",
            *override,
            *args,
            env={
                "ULTIO_IMAGE": self.image,
                "ULTIO_PORT": str(self.port),
                "ULTIO_NGINX_CONFIG": config,
                "ULTIO_NGINX_REVISION": hashlib.sha256(config.encode()).hexdigest(),
                "ULTIO_WEB_PORT": str(self.web_port),
                "ULTIO_SOCKETIO_PORT": str(self.socketio_port),
                "ULTIO_DB_FILE": str(self.db_file),
                "COMPOSE_PROFILES": "",
            },
            **kwargs,
        )

    def _check_volumes(self, run: Runner) -> None:
        """Do not attach a new image to existing data without a migration plan."""
        names = run.cmd("docker", "volume", "ls", "--quiet", quiet=True).stdout.splitlines()
        if (f"{self.project}_database" in names) != (f"{self.project}_sites" in names):
            raise ValueError(
                "Missing a database or sites volume. Inspect the stack and restore before retrying."
            )
        for suffix in ("database", "sites"):
            volume = f"{self.project}_{suffix}"
            if volume in names:
                result = run.cmd("docker", "volume", "inspect", volume, quiet=True)
                labels = json.loads(result.stdout)[0]["Labels"] or {}
                if labels.get("io.ultio.image") != self.image:
                    raise ValueError(f"Image mismatch for {volume}. Upgrades require a separate migration.")

    def _prepare_architecture(self, run: Runner) -> None:
        """Retire only the dedicated services of this project when combining them into Bench."""
        result = run.cmd(
            "docker",
            "ps",
            "--all",
            "--filter",
            f"label=com.docker.compose.project={self.project}",
            "--format",
            '{{.Label "com.docker.compose.service"}} {{.State}}',
            quiet=True,
        )
        services = {line.split()[0] for line in result.stdout.splitlines() if line.strip()}
        if self.architecture == "compact" and services.intersection(DEDICATED):
            for port in (self.web_port, self.socketio_port):
                self._check_port(port)
            run.stage("Stopping and removing the dedicated containers. Keeping data volumes.")
            standard = self.with_architecture("standard")
            standard._compose(run, "rm", "--stop", "--force", *DEDICATED)
        elif self.architecture == "standard" and "nginx running" not in result.stdout.splitlines():
            self._check_port(self.port)

    @staticmethod
    def _check_port(port: int) -> None:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as error:
                raise ValueError(
                    f"Port {port} is unavailable. Release the host listener or choose a different port."
                ) from error

    def execute(self, run: Runner, action: str) -> None:
        if action == "check":
            check_sites(run, self.port, [site.name for site in self.sites])
            return
        local_docker(run)
        if action == "status":
            self._compose(run, "ps", "--all", "--format", "table {{.Name}}\t{{.Status}}\t{{.Ports}}")
            return
        if action == "logs":
            self._payload(run)
            self._compose(run, "logs", "--no-color", "--tail", "80")
            return
        if action not in ("apply", "stop"):
            raise ValueError("Unknown deployment action")
        with stack_lock(self.credentials):
            if action == "stop":
                self._compose(run, "stop")
                return
            payload = self._payload(run)
            run.stage("Validating Compose and persistent volumes")
            self._compose(run, "config", "--quiet")
            self._check_volumes(run)
            self._prepare_architecture(run)
            run.stage("Starting MariaDB, Redis and Bench")
            self._compose(run, "up", "--detach", "bench")
            run.stage("Checking sites and creating missing sites")
            self._compose(run, "exec", "-T", "bench", "python3", "/opt/ultio/provision.py", input=payload)
            run.stage("Waiting for Bench and Socket.IO")
            self._compose(run, "up", "--detach", "--wait", "--wait-timeout", "180")
            standard = self.architecture == "standard"
            run.stage("Checking Nginx routing" if standard else "Checking Bench directly")
            check_sites(run, self.port if standard else self.web_port, [site.name for site in self.sites])
            run.stage("Ready" if standard else "Bench ready. Check host routing with ./ultio deploy check")
