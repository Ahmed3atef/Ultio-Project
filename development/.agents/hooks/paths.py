"""Shared path helpers for the agent hooks.

AGENTS_DIR: the .agents folder of this workspace.
APPS_DIR: the bench apps folder of this workspace.
app_of: return the app name that holds a path, or None when the path is outside the apps folder.
"""

from pathlib import Path

AGENTS_DIR = Path(__file__).resolve().parents[1]
APPS_DIR = AGENTS_DIR.parent / "frappe-bench" / "apps"


def app_of(path: str) -> str | None:
    try:
        relative = Path(path).resolve().relative_to(APPS_DIR.resolve())
    except ValueError:
        return None
    return relative.parts[0] if relative.parts else None
