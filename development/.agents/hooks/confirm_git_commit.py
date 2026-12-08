"""PreToolUse hook: require user confirmation before any git commit.

Input: the shell command of the tool call.
Output: an "ask" decision when the command runs `git commit`, so the user approves each commit.
Codex cannot ask from a hook; .codex/rules/git.rules prompts for its commits instead.
Writes no data.
"""

import re

from events import Event, Result

# git, then optional global options (-C <dir>, -c <k=v>, --flag), then the commit subcommand.
GIT_COMMIT = re.compile(r"\bgit(?:\s+(?:-[Cc]\s+\S+|--?[\w-]+(?:=\S+)?))*\s+commit\b")


def check(event: Event) -> Result | None:
    if GIT_COMMIT.search(event.command):
        return Result("ask", "AGENTS.md: commits need explicit user approval.")
    return None
