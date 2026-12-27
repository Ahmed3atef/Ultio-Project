"""Restrict deployments to the local Docker engine and check the web route for each site."""

import http.client
import json
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .runner import Runner


def local_docker(run: Runner) -> None:
    if os.name != "posix" or run.env.get("DOCKER_HOST"):
        raise ValueError("Run on the Linux Docker host with DOCKER_HOST unset")
    result = run.cmd("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}", quiet=True)
    if not result.stdout.strip().startswith("unix:///"):
        raise ValueError("Select a local Docker context with a Unix socket")


@contextmanager
def stack_lock(directory: Path) -> Iterator[None]:
    import fcntl

    if not directory.is_dir():
        raise ValueError("Missing deployment credentials. Run ultio deploy init first.")
    with (directory / "operation.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Another operation is running for this stack") from error
        yield


def check_sites(run: Runner, port: int, sites: list[str]) -> None:
    for site in sites:
        for attempt in range(30):
            client = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                client.request("GET", "/api/method/ping", headers={"Host": site})
                response = client.getresponse()
                body = json.loads(response.read(4096)) if response.status == 200 else None
                if isinstance(body, dict) and body.get("message") == "pong":
                    run.log(f"{site} responded on 127.0.0.1:{port}")
                    break
            except (OSError, http.client.HTTPException, ValueError):
                pass
            finally:
                client.close()
            if attempt < 29:
                time.sleep(2)
        else:
            raise RuntimeError(f"No successful ping from {site}. Check ultio deploy logs.")
