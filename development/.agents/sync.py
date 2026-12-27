#!/usr/bin/env python3
"""Manage upstream skills, copy local skills, preserve personal memory and render agent roles.

restore installs the lock, sync reconciles sources, update advances the lock, daily refreshes
without changing the lock, and local performs only the offline steps shared by all commands.
"""

import argparse
import hashlib
import json
import logging
import os
import shutil
import subprocess
from datetime import date
from pathlib import Path

import render_agents

logger = logging.getLogger(__name__)
AGENTS = Path(__file__).resolve().parent
ROOT = AGENTS.parent
LOCK = ROOT / "skills-lock.json"
STAMP = AGENTS / ".skills-updated"
MEMORY = AGENTS / "rules/memory.local.md"
TARGETS = (AGENTS / "skills", ROOT / ".claude/skills")
SKILLS_CLI = "skills@1.10.1"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="[skills] %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("restore", "sync", "update", "daily", "local"))
    mode = parser.parse_args().mode
    if mode != "local":
        config = json.loads((AGENTS / "skills.sources.json").read_text())
        agents = [arg for agent in config["agents"] for arg in ("-a", agent)]
        if mode == "daily":
            refresh_daily(agents)
        elif mode == "sync":
            reconcile(config["sources"], agents)
        elif mode == "restore":
            restore(agents)
        else:
            skills("update", "-p", "-y")
    copy_local()
    ensure_memory()
    render_agents.main()
    logger.info("Skills ready and roles rendered.")


def skills(*args: str) -> None:
    # Use a temporary Node 22 when the Bench image ships an older runtime.
    version = subprocess.check_output(["node", "-p", 'process.versions.node.split(".")[0]'], text=True)
    packages = [SKILLS_CLI] if int(version) >= 22 else ["-p", "node@22", "-p", SKILLS_CLI, "--", "skills"]
    subprocess.run(
        ["npx", "-y", *packages, *args],
        cwd=ROOT,
        check=True,
        env={**os.environ, "DO_NOT_TRACK": "1", "DISABLE_TELEMETRY": "1"},
    )


def restore(agents: list[str]) -> None:
    skills("install", "--frozen-lockfile", *agents, "-y")


def refresh_daily(agents: list[str]) -> None:
    saved = LOCK.read_bytes()
    state = f"{date.today()} {hashlib.sha256(saved).hexdigest()}\n"
    if STAMP.exists() and STAMP.read_text() == state:
        logger.info("Skills already updated today.")
        return
    try:
        restore(agents)
        skills("update", "-p", "-y")
    except (OSError, subprocess.CalledProcessError) as error:
        logger.warning("Skills update failed. Keeping the installed skills. %s", error)
    else:
        STAMP.write_text(state)
    finally:
        if not LOCK.exists() or LOCK.read_bytes() != saved:
            LOCK.write_bytes(saved)


def locked_skills() -> set[str]:
    return set(json.loads(LOCK.read_text())["skills"]) if LOCK.is_file() else set()


def reconcile(sources: dict[str, list[str]], agents: list[str]) -> None:
    wanted = {name for names in sources.values() for name in names}
    for name in sorted(locked_skills() - wanted):
        skills("remove", name, "-y")
    for source, names in sorted(sources.items()):
        args = [arg for name in names for arg in ("--skill", name)]
        skills("add", source, *args, *agents, "--copy", "-y", "-q")


def copy_local() -> None:
    local = {path.parent.name: path.parent for path in (AGENTS / "local-skills").glob("*/SKILL.md")}
    locked = locked_skills()
    if collisions := locked.intersection(local):
        raise SystemExit(f"Local and upstream skills share names: {', '.join(sorted(collisions))}")
    for target in TARGETS:
        target.mkdir(parents=True, exist_ok=True)
        for path in target.iterdir():
            if path.name not in locked and path.is_dir() and not path.name.startswith("."):
                if path.is_symlink():
                    path.unlink()
                else:
                    shutil.rmtree(path)
        for name, source in local.items():
            shutil.copytree(source, target / name)


def ensure_memory() -> None:
    if MEMORY.exists():
        return
    MEMORY.parent.mkdir(parents=True, exist_ok=True)
    MEMORY.write_text(
        "---\ntrigger: always_on\n---\n\n# Personal Memory\n\n"
        "Personal preferences and work facts. Follow the Memory rules in AGENTS.md.\n"
    )


if __name__ == "__main__":
    main()
