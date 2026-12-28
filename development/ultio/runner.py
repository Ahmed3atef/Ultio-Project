"""Run argument vectors, stream output and stop active process groups on cancellation."""

import os
import signal
import subprocess
import sys
import threading
from collections import deque
from collections.abc import Callable, Iterator
from io import TextIOWrapper
from pathlib import Path
from time import monotonic

from rich.text import Text


class CommandError(RuntimeError):
    def __init__(self, command: str, returncode: int, output: str):
        super().__init__(f"{command} exited with status {returncode}")
        self.returncode = returncode
        self.output = output


class Cancelled(RuntimeError):
    """The user stopped this operation."""


class Runner:
    def __init__(
        self,
        bench: Path,
        log: Callable[[str], None] = lambda text: sys.stderr.write(text + "\n"),
        confirm: Callable[[str], bool] | None = None,
        status: Callable[[str], None] | None = None,
        live_line: Callable[[str], None] | None = None,
    ):
        self.bench = bench.resolve()
        self._write = log
        self._live_line = live_line
        self._status = status
        self._confirm = confirm
        self._secrets = set()
        self._cancelled = threading.Event()
        self._active = set()
        self._lock = threading.RLock()
        self._stage = ""
        self._started = monotonic()
        # Keep uv run's interpreter out of the bench and its nested package installs.
        self.env = os.environ.copy()
        self.env.pop("VIRTUAL_ENV", None)
        self.env.pop("UV_PROJECT_ENVIRONMENT", None)
        self.env["PATH"] = os.pathsep.join(
            p for p in self.env["PATH"].split(os.pathsep) if Path(p) != Path(sys.prefix) / "bin"
        )
        self.env.update(PYTHONUNBUFFERED="1", GIT_TERMINAL_PROMPT="0")

    def secret(self, value: str) -> None:
        if value:
            self._secrets.add(value)

    def log(self, text: str) -> None:
        self._write(self._mask(text))

    def _mask(self, text: str, *, partial: bool = False) -> str:
        # Color codes can split a password across adjacent spans.
        plain = Text.from_ansi(text).plain if self._secrets and "\x1b" in text else text
        masked = plain
        for value in sorted(self._secrets, key=len, reverse=True):
            masked = masked.replace(value, "••••")
            if partial:
                # The rest of a password may arrive in the next pipe read.
                for length in range(min(len(masked), len(value) - 1), 0, -1):
                    if masked.endswith(value[:length]):
                        masked = masked[:-length] + "••••"
                        break
        return text if masked == plain else masked

    def stage(self, text: str) -> None:
        now = monotonic()
        if self._stage:
            self.log(f"{self._stage} · {now - self._started:.1f}s")
        self._started = now
        self._stage = text
        self.log(text)
        if self._status:
            self._status(text)

    def confirm(self, question: str) -> bool:
        self.check_cancelled()
        if self._confirm is None:
            raise RuntimeError("App installation failed. Inspect the site before retrying.")
        return self._confirm(question)

    def check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise Cancelled("Stopped. Already completed steps were kept.")

    def cancel(self) -> None:
        self._cancelled.set()
        with self._lock:
            for process in self._active:
                self._signal(process, signal.SIGTERM)
            if self._active:
                timer = threading.Timer(3, self._kill_remaining)
                timer.daemon = True
                timer.start()

    def _kill_remaining(self) -> None:
        with self._lock:
            for process in self._active:
                self._signal(process, signal.SIGKILL)

    @staticmethod
    def _signal(process: subprocess.Popen, sig: signal.Signals) -> None:
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            pass

    def cmd(
        self,
        *args: str | Path,
        cwd: Path | None = None,
        env: dict | None = None,
        check: bool = True,
        quiet: bool = False,
        input: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        with self._lock:
            self.check_cancelled()
            process = subprocess.Popen(
                args,
                cwd=cwd or self.bench,
                env=self.env | (env or {}),
                stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                start_new_session=True,
            )
            self._active.add(process)
        output = deque(maxlen=None if quiet else 200)
        try:
            if process.stdin:
                process.stdin.write(input)
                process.stdin.close()
            lines = process.stdout if quiet or not self._live_line else self._terminal_lines(process.stdout)
            for line in lines:
                output.append(line)
                if not quiet:
                    self.log(line.rstrip())
            code = process.wait()
        except BaseException:
            self._signal(process, signal.SIGKILL)
            process.wait()
            raise
        finally:
            process.stdout.close()
            with self._lock:
                self._active.discard(process)
        self.check_cancelled()
        result = subprocess.CompletedProcess(args, code, "".join(output))
        if check and code:
            if quiet and result.stdout:
                self.log(result.stdout.rstrip())
            raise CommandError(str(args[0]), code, result.stdout)
        return result

    def _terminal_lines(self, stream: TextIOWrapper) -> Iterator[str]:
        """Preview carriage-return redraws and commit the final text on newline or EOF."""
        pending = bytearray()
        redraw = False
        # Read available bytes before universal newline translation turns CR into LF.
        while chunk := stream.buffer.read1():
            for part in chunk.splitlines(keepends=True):
                if pending.endswith(b"\r") and part != b"\n":
                    pending.clear()
                pending.extend(part)
                if part.endswith(b"\n"):
                    if redraw:
                        self._live_line("")
                        redraw = False
                    yield pending.rstrip(b"\r\n").decode(stream.encoding, "replace") + "\n"
                    pending.clear()
                elif part.endswith(b"\r"):
                    redraw = True
            if redraw:
                preview = pending.rstrip(b"\r").decode(stream.encoding, "ignore")
                self._live_line(self._mask(preview, partial=True))
        if redraw:
            self._live_line("")
        if pending:
            yield pending.rstrip(b"\r").decode(stream.encoding, "replace")
