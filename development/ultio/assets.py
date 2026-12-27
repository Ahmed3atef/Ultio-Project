"""Track unfinished asset work per bench so several sites can share one build."""

from collections.abc import Iterable
from pathlib import Path

from .runner import Runner


def _marker(bench: Path, name: str) -> Path:
    return bench / ".ultio" / "pending-assets" / name


def mark_pending(bench: Path, name: str) -> None:
    # Registration and site creation can happen in separate Ultio sessions.
    marker = _marker(bench, name)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()


def build_pending(run: Runner, names: Iterable[str]) -> None:
    pending = [name for name in names if _marker(run.bench, name).is_file()]
    node = [name for name in pending if (run.bench / "apps" / name / "package.json").is_file()]
    # Bench interprets an empty list as a request to refresh every app.
    if node:
        run.stage(f"Installing Node dependencies for {', '.join(node)}")
        run.cmd("bench", "setup", "requirements", "--node", *node)
    for name in pending:
        run.stage(f"Building assets for {name}")
        run.cmd("bench", "build", "--app", name)
        _marker(run.bench, name).unlink()
