"""Render the subagent roles in .agents/roles/ into the format of each agent host.

Input: .agents/roles/<name>.md. Its frontmatter has name, description, access (read-only or read-write),
an optional `web: true` and a skills list; the body is the subagent prompt.
Writes: .claude/agents/<name>.md (Claude Code), .codex/agents/<name>.toml (Codex) and
.agents/agents/<name>.md (Antigravity). Files of a deleted role are not removed.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROLES_DIR = ROOT / ".agents" / "roles"

CLAUDE_READ_TOOLS = ["Read", "Grep", "Glob", "Bash"]
CLAUDE_WEB_TOOLS = ["WebFetch", "WebSearch"]
CLAUDE_EDIT_TOOLS = ["Edit", "Write", "NotebookEdit"]
ANTIGRAVITY_READ_TOOLS = ["read_file", "run_command"]
ANTIGRAVITY_WEB_TOOLS = ["search_web"]


def main() -> None:
    for path in sorted(ROLES_DIR.glob("*.md")):
        meta, body = parse(path)
        write(ROOT / ".claude" / "agents" / f"{meta['name']}.md", render_claude(meta, body))
        write(ROOT / ".codex" / "agents" / f"{meta['name']}.toml", render_codex(meta, body))
        write(ROOT / ".agents" / "agents" / f"{meta['name']}.md", render_antigravity(meta, body))


def parse(path: Path) -> tuple[dict, str]:
    """Read the frontmatter subset used by roles: `key: value` lines and `  - item` lists."""
    _, head, body = path.read_text().split("---\n", 2)
    meta, key = {}, None
    for line in head.splitlines():
        if line.startswith("  - "):
            meta[key].append(line[4:])
            continue
        key, _, value = line.partition(":")
        meta[key] = value.strip() or []
    return meta, body


def render_claude(meta: dict, body: str) -> str:
    lines = [f"name: {meta['name']}", f"description: {meta['description']}"]
    if meta["access"] == "read-only":
        tools = CLAUDE_READ_TOOLS + (CLAUDE_WEB_TOOLS if meta.get("web") == "true" else [])
        lines += [f"tools: {', '.join(tools)}", f"disallowedTools: {', '.join(CLAUDE_EDIT_TOOLS)}"]
    lines += yaml_list("skills", meta.get("skills", []))
    return frontmatter(lines) + body


def render_antigravity(meta: dict, body: str) -> str:
    lines = [f"name: {meta['name']}", f"description: {meta['description']}"]
    if meta["access"] == "read-only":
        tools = ANTIGRAVITY_READ_TOOLS + (ANTIGRAVITY_WEB_TOOLS if meta.get("web") == "true" else [])
        lines += yaml_list("tools", tools)
    lines += yaml_list("skills", meta.get("skills", []))
    return frontmatter(lines) + body


def render_codex(meta: dict, body: str) -> str:
    instructions = body.strip()
    if meta.get("skills"):
        instructions += (
            "\n\nBefore you start, read the SKILL.md of these skills in .agents/skills/: "
            f"{', '.join(meta['skills'])}."
        )
    return (
        f"# Generated from .agents/roles/{meta['name']}.md by .agents/sync.sh. Do not edit.\n"
        f"name = {json.dumps(meta['name'])}\n"
        f"description = {json.dumps(meta['description'])}\n"
        f"developer_instructions = '''\n{instructions}\n'''\n"
    )


def yaml_list(key: str, items: list[str]) -> list[str]:
    return [f"{key}:"] + [f"  - {item}" for item in items] if items else []


def frontmatter(lines: list[str]) -> str:
    return "---\n" + "\n".join(lines) + "\n---\n"


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


if __name__ == "__main__":
    main()
