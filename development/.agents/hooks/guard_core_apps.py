"""PreToolUse hook: deny file edits inside core Frappe apps.

Input: the file paths the tool call edits.
Output: a deny decision when a path is under frappe-bench/apps/{frappe,erpnext,hrms}.
Writes no data.
"""

from events import Event, Result
from paths import app_of

CORE_APPS = {"frappe", "erpnext", "hrms"}


def check(event: Event) -> Result | None:
    for path in event.paths:
        app = app_of(path)
        if app in CORE_APPS:
            return Result(
                "deny",
                f"'{app}' is a core app. Editing core is never an option (AGENTS.md). "
                "Implement the change in the target custom app with hooks or overrides.",
            )
    return None
