"""Run Docker commands on the host and redact deployment credentials from streamed logs."""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path


class Runner:
    def __init__(
        self,
        cwd: Path,
        log: Callable[[str], None] = lambda text: sys.stderr.write(text + "\n"),
        status: Callable[[str], None] | None = None,
    ):
        self.cwd = cwd
        self.env = os.environ.copy()
        self._write = log
        self._status = status
        self._secrets: set[str] = set()

    def secret(self, value: str) -> None:
        self._secrets.add(value)

    def log(self, text: str) -> None:
        for value in self._secrets:
            text = text.replace(value, "••••")
        self._write(text)

    def stage(self, text: str) -> None:
        self.log(text)
        if self._status:
            self._status(text)

    def cmd(
        self,
        *args: str | Path,
        env: dict | None = None,
        cwd: Path | None = None,
        quiet: bool = False,
        check: bool = True,
        input: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        output = []
        with subprocess.Popen(
            args,
            cwd=cwd or self.cwd,
            env=self.env | (env or {}),
            stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        ) as process:
            try:
                if process.stdin:
                    process.stdin.write(input)
                    process.stdin.close()
                for line in process.stdout:
                    if quiet:
                        output.append(line)
                    else:
                        self.log(line.rstrip())
                code = process.wait()
            except BaseException:
                process.kill()
                raise
        if code and check:
            if output:
                self.log("".join(output).rstrip())
            raise RuntimeError(f"{args[0]} exited with status {code}")
        return subprocess.CompletedProcess(args, code, "".join(output))
