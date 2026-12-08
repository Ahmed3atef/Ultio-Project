"""Entry point for the hooks shared by Claude Code, Codex and Antigravity.

Usage: hook.py <agent> <check>
    agent: claude, codex or antigravity; selects the hook JSON format (see events.py).
    check: session-start, guard-core-apps, confirm-git-commit or ruff-on-edit.
Input: the agent's hook JSON on stdin.
Output: the check's decision in the agent's hook JSON format on stdout.
Only session-start and ruff-on-edit write data (see their modules).
"""

import json
import sys

import confirm_git_commit
import guard_core_apps
import ruff_on_edit
import session_start
from events import read_event, write_result

CHECKS = {
    "session-start": session_start.check,
    "guard-core-apps": guard_core_apps.check,
    "confirm-git-commit": confirm_git_commit.check,
    "ruff-on-edit": ruff_on_edit.check,
}


def main() -> None:
    agent, check = sys.argv[1], sys.argv[2]
    event = read_event(agent, json.load(sys.stdin))
    write_result(agent, event, CHECKS[check](event))


if __name__ == "__main__":
    main()
