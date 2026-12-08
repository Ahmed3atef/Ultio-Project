"""PostToolUse hook: run the app's own pre-commit ruff hooks on each edited Python file.

Input: the file paths the tool call edited.
Effect: formats and sorts imports in the edited files in place (writes data to those files only).
Output: remaining lint findings are returned to the agent as context; the edit is never blocked.
Antigravity has no field for this context, so there only the formatting applies.
Skips core apps, files outside the bench apps, apps without .pre-commit-config.yaml,
and hosts without pre-commit.
"""

import shutil
import subprocess

from events import Event, Result
from guard_core_apps import CORE_APPS
from paths import APPS_DIR, app_of

RUFF_HOOK_IDS = ("ruff", "ruff-format")


def check(event: Event) -> Result | None:
    pre_commit = shutil.which("pre-commit")
    findings = [_lint(pre_commit, path) for path in event.paths] if pre_commit else []
    text = "\n".join(f for f in findings if f)
    if text:
        return Result("context", f"ruff (app pre-commit) reported issues:\n{text[-3000:]}")
    return None


def _lint(pre_commit: str, path: str) -> str:
    app = app_of(path) if path.endswith(".py") else None
    app_dir = APPS_DIR / app if app else None
    if not app_dir or app in CORE_APPS or not (app_dir / ".pre-commit-config.yaml").exists():
        return ""
    findings = [_run_hook(pre_commit, hook_id, app_dir, path) for hook_id in RUFF_HOOK_IDS]
    return "\n".join(f for f in findings if f)


def _run_hook(pre_commit: str, hook_id: str, app_dir, path: str) -> str:
    # pre-commit exits 1 both when it fixed the file and when lint errors remain,
    # so a run that modified the file is repeated once to see what is left.
    for _ in range(2):
        result = subprocess.run(
            [pre_commit, "run", hook_id, "--files", path],
            cwd=app_dir,
            capture_output=True,
            text=True,
            timeout=55,
        )
        output = result.stdout + result.stderr
        if "files were modified" not in output:
            return output if result.returncode else ""
    return ""
