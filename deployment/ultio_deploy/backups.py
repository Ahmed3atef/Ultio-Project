"""Encrypted off-host snapshots and offline recovery drills for a single stack."""

import json
import os
import secrets
import shutil
import subprocess
import time
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from .deploy import DEDICATED, DIRECTORY, Deployment
from .runner import Runner

VOLUMES = {"sites": "bench", "database": "mariadb", "queue": "redis-queue"}


def restic(stack: Deployment, run: Runner, *args: str, cwd: Path | None = None) -> None:
    repo = stack.operations.repository
    if not repo:
        raise ValueError("Set operations.repository to an off-host SFTP repository in the profile")
    key = stack.credentials / "restic-password"
    if args == ("init",) and not key.exists():
        with os.fdopen(os.open(key, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w") as file:
            file.write(secrets.token_urlsafe(48) + "\n")
        run.log(f"Save a separate, secure copy of {key} before the first backup.")
    run.secret(stack._read_secret(key))
    run.cmd(
        "restic",
        "--repo",
        repo,
        "--password-file",
        key,
        "-o",
        "sftp.args=-oBatchMode=yes -oStrictHostKeyChecking=yes",
        *args,
        cwd=cwd,
    )


def services(stack: Deployment, run: Runner) -> dict:
    ids = stack._compose(run, "ps", "--all", "--quiet", quiet=True).stdout.split()
    if not ids:
        raise RuntimeError("Stack is stopped or missing")
    containers = json.loads(run.cmd("docker", "inspect", *ids, quiet=True).stdout)
    result = {}
    for container in containers:
        labels = container["Config"]["Labels"]
        name = labels["com.docker.compose.service"]
        state = container["State"]
        if labels["com.docker.compose.project"] != stack.project or name in result:
            raise RuntimeError("Unexpected Compose project or duplicate service")
        if (
            not state["Running"]
            or state["Paused"]
            or state.get("Health", {}).get("Status", "healthy") != "healthy"
        ):
            raise RuntimeError(f"Service {name} is unavailable")
        result[name] = container
    expected = {"bench", "redis-cache", "redis-queue", "mariadb"}
    if stack.architecture == "standard":
        expected.update(DEDICATED)
    if result.keys() != expected:
        raise RuntimeError("Running services differ from the saved architecture")
    return result


def archive(run: Runner, image: str, volume: str, path: Path, *, extract: bool = False) -> None:
    """Stream tar directly between a named volume and a private file without unpacking on the host."""
    mount = f"type=volume,source={volume},target=/data,volume-nocopy"
    command = [
        "docker",
        "run",
        "--rm",
        "-i",
        "--network=none",
        "--user=0",
        "--mount",
        mount if extract else mount + ",readonly",
        "--entrypoint",
        "tar",
        image,
        "-C",
        "/data",
        "--numeric-owner",
        "-xf" if extract else "-cf",
        "-",
        ".",
    ]
    with path.open("rb" if extract else "xb") as stream:
        result = subprocess.run(
            command,
            env=run.env,
            stdin=stream if extract else subprocess.DEVNULL,
            stdout=subprocess.DEVNULL if extract else stream,
            check=False,
        )
    if result.returncode:
        raise RuntimeError(f"Volume transfer failed for {volume}")


def check_space(stack: Deployment, run: Runner) -> None:
    """Estimate uncompressed cold-copy space before interrupting services."""
    mounts = []
    for volume in VOLUMES:
        mounts.extend(
            [
                "--mount",
                f"type=volume,source={stack.project}_{volume},target=/snapshot/{volume},readonly,volume-nocopy",
            ]
        )
    sizes = run.cmd(
        "docker",
        "run",
        "--rm",
        "--network=none",
        "--user=0",
        *mounts,
        "--entrypoint",
        "du",
        stack.image,
        "-sb",
        "/snapshot",
        quiet=True,
    )
    estimate = int(sizes.stdout.split()[0])
    if shutil.disk_usage(stack.credentials).free < estimate * 1.1 + 64 * 1024**2:
        raise RuntimeError("Insufficient free space for the local copy. Services are still running.")


def backup(stack: Deployment, run: Runner) -> None:
    run.stage("Checking the backup repository and live stack")
    restic(stack, run, "snapshots", "--tag", stack.project, "--latest", "1")
    stack._payload(run)
    stack._check_volumes(run)
    live = services(stack, run)
    images = {key: live[key]["Config"]["Image"] for key in set(VOLUMES.values())}
    if images["bench"] != stack.image or any("@sha256:" not in image for image in images.values()):
        raise RuntimeError("Expected pinned images matching the deployment profile")
    for volume, service in VOLUMES.items():
        if not any(m.get("Name") == f"{stack.project}_{volume}" for m in live[service]["Mounts"]):
            raise RuntimeError(f"Unexpected volume for {service}")
    check_space(stack, run)
    with TemporaryDirectory(dir=stack.credentials) as directory:
        stage = Path(directory)
        (stage / "manifest.json").write_text(json.dumps({"profile": stack.model_dump(), "images": images}))
        for path in [stack.db_file, *(stack.admin_file(site) for site in stack.sites)]:
            shutil.copy(path, stage / path.name)
        run.stage("Stopping services for a consistent snapshot")
        try:
            stack._compose(run, "stop", "--timeout", "120")
            for volume in VOLUMES:
                run.stage(f"Copying {volume}")
                archive(run, stack.image, f"{stack.project}_{volume}", stage / f"{volume}.tar")
        finally:
            run.stage("Restarting the original containers")
            stack._compose(run, "start", "--wait", "--wait-timeout", "180")
        run.stage("Uploading encrypted snapshot")
        restic(stack, run, "backup", "--host", stack.project, "--tag", stack.project, ".", cwd=stage)


def restore_test(stack: Deployment, run: Runner) -> None:
    run.stage("Downloading and verifying the latest snapshot for this project")
    with TemporaryDirectory(dir=stack.credentials) as directory, ExitStack() as cleanup:
        stage = Path(directory)
        restic(
            stack,
            run,
            "restore",
            "latest",
            "--host",
            stack.project,
            "--tag",
            stack.project,
            "--target",
            directory,
            "--verify",
        )
        data = json.loads((stage / "manifest.json").read_text())
        saved = Deployment.model_validate(data["profile"])
        if saved.project != stack.project or saved.image != stack.image or saved.sites != stack.sites:
            raise ValueError("The snapshot has a different project, image or site list")
        config = json.loads(stack._compose(run, "config", "--format", "json", quiet=True).stdout)
        images = {key: config["services"][key]["image"] for key in set(VOLUMES.values())}
        if images != data["images"]:
            raise ValueError("Recovery requires the original pinned images")
        for path in [stack.db_file, *(stack.admin_file(site) for site in stack.sites)]:
            stack._read_secret(stage / path.name)
        lab = "ultio-drill-" + secrets.token_hex(12)
        run.stage("Restoring isolated volumes")
        for volume in VOLUMES:
            name = f"{lab}-{volume}"
            run.cmd("docker", "volume", "create", name)
            cleanup.callback(run.cmd, "docker", "volume", "rm", name)
            archive(run, stack.image, name, stage / f"{volume}.tar", extract=True)
        run.cmd("docker", "network", "create", "--internal", lab)
        cleanup.callback(run.cmd, "docker", "network", "rm", lab)
        for service, alias, volume in (
            ("mariadb", "db", "database"),
            ("redis-queue", "redis-queue", "queue"),
        ):
            name = f"{lab}-{alias}"
            extra = ["--network-alias", "redis-cache"] if service == "redis-queue" else []
            target = "/data" if extra else "/var/lib/mysql"
            run.cmd(
                "docker",
                "run",
                "-d",
                "--name",
                name,
                "--network",
                lab,
                "--network-alias",
                alias,
                *extra,
                "-v",
                f"{lab}-{volume}:{target}",
                images[service],
                *config["services"][service]["command"],
            )
            cleanup.callback(run.cmd, "docker", "rm", "-fv", name)
        run.stage("Checking restored MariaDB, Redis and installed apps on every site")
        for _ in range(90):
            database = run.cmd(
                "docker",
                "exec",
                f"{lab}-db",
                "healthcheck.sh",
                "--connect",
                "--innodb_initialized",
                quiet=True,
                check=False,
            )
            queue = run.cmd(
                "docker", "exec", f"{lab}-redis-queue", "redis-cli", "ping", quiet=True, check=False
            )
            if database.returncode == queue.returncode == 0 and queue.stdout.strip() == "PONG":
                break
            time.sleep(1)
        else:
            raise RuntimeError("The restored database or queue did not become ready")
        run.cmd(
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            lab,
            "-v",
            f"{lab}-sites:/home/frappe/frappe-bench/sites",
            "-v",
            f"{DIRECTORY / 'provision.py'}:/opt/ultio/provision.py:ro",
            "--entrypoint",
            "python3",
            stack.image,
            "/opt/ultio/provision.py",
            "verify",
            input=json.dumps(stack.model_dump()),
        )
    run.stage("Restore test passed. Temporary resources removed.")
