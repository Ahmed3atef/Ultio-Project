"""Translate hook input and output between Claude Code, Codex and Antigravity.

read_event: parse an agent's hook JSON into an Event (event name, edited file paths, shell command).
write_result: print a Result (deny, ask or context) in the agent's own hook JSON format.
Writes no data.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# apply_patch headers that name a file Codex adds, updates, deletes or moves to.
PATCH_FILE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+)$", re.MULTILINE)


@dataclass
class Event:
    name: str
    paths: list[str] = field(default_factory=list)
    command: str = ""


@dataclass
class Result:
    decision: str  # deny, ask or context
    text: str


def read_event(agent: str, payload: dict) -> Event:
    return READERS[agent](payload)


def write_result(agent: str, event: Event, result: Result | None) -> None:
    if agent == "antigravity":
        # Antigravity always expects JSON and has no field for PostToolUse context.
        decided = result and result.decision != "context"
        print(json.dumps({"decision": result.decision, "reason": result.text} if decided else {}))
        return
    if not result:
        return
    output = {"hookEventName": event.name}
    if result.decision == "context":
        output["additionalContext"] = result.text
    else:
        output |= {"permissionDecision": result.decision, "permissionDecisionReason": result.text}
    print(json.dumps({"hookSpecificOutput": output}))


def _read_claude(payload: dict) -> Event:
    tool_input = payload.get("tool_input", {})
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    return Event(payload.get("hook_event_name", ""), [path] if path else [], tool_input.get("command", ""))


def _read_codex(payload: dict) -> Event:
    command = payload.get("tool_input", {}).get("command", "")
    if isinstance(command, list):
        command = " ".join(command)
    name = payload.get("hook_event_name", "")
    if payload.get("tool_name") != "apply_patch":
        return Event(name, [], command)
    cwd = Path(payload.get("cwd", "."))
    return Event(name, [str(cwd / path.strip()) for path in PATCH_FILE.findall(command)])


def _read_antigravity(payload: dict) -> Event:
    args = payload.get("toolCall", {}).get("args", {})
    path = args.get("Path")
    cwd = Path(payload.get("cwd") or ".")
    return Event(payload.get("hookEventName", ""), [str(cwd / path)] if path else [], args.get("CommandLine", ""))


READERS = {"claude": _read_claude, "codex": _read_codex, "antigravity": _read_antigravity}
