"""Shared dashboard and automation entry points for managed server operations."""

from pathlib import Path

from .backups import restic
from .checks import stack_lock
from .deploy import Deployment
from .host import https, security_updates
from .maintenance import checked, history, maintain, schedule
from .runner import Runner

ACTIONS = {
    "health": "Health check",
    "history": "Recent history",
    "backup-init": "Initialize backup storage",
    "backup": "Back up stack",
    "restore-test": "Test latest restore",
    "schedule": "Enable scheduled maintenance",
    "unschedule": "Disable scheduled maintenance",
    "https": "Enable public HTTPS",
    "https-off": "Remove public HTTPS",
    "updates-check": "Preview Ubuntu security updates",
    "updates": "Install Ubuntu security updates",
    "maintain": "Run scheduled tasks",
}


def description(stack: Deployment, action: str) -> str:
    repo = stack.operations.repository or "(set operations.repository)"
    names = ", ".join(site.name for site in stack.sites)
    hour = stack.operations.backup_hour
    return {
        "https": f"Publish {names} on ports 80 and 443, agree to Let's Encrypt terms for {stack.operations.email or '(set operations.email)'}, reload host Nginx and enable renewal?",
        "https-off": "Remove the public Nginx listener and reload host Nginx? Certificates remain.",
        "backup-init": f"Initialize encrypted storage at {repo}? Keep the recovery password separately.",
        "backup": f"Stop services while copying volumes, restart them and upload to {repo}?",
        "restore-test": f"Download the latest snapshot from {repo} and test it in isolated Docker volumes?",
        "schedule": f"Check health every five minutes, stop services for a daily backup at {hour:02d}:00 UTC to {repo} and test restores weekly?",
        "unschedule": "Remove this stack's maintenance timer? Certificate and OS timers stay active.",
        "maintain": f"Run health checks and any due backups and restore tests? Backups stop services during the local copy to prepare for upload to {repo}.",
        "updates-check": "Refresh the host APT index and simulate Ubuntu security upgrades?",
        "updates": "Install Ubuntu security updates for the whole host and enable daily APT timers? Services may restart.",
        "health": "Check services, routes and server capacity. Send configured alerts on state changes.",
        "history": "Show the last 30 events.",
    }[action]


def perform(stack: Deployment, run: Runner, action: str, profile: Path) -> None:
    if Deployment.load(profile) != stack:
        raise ValueError("The saved profile changed. Reload and review it again.")
    if action == "history":
        history(stack, run)
        return
    with stack_lock(stack.credentials):
        if action in ("https", "https-off"):
            https(stack, run, action == "https")
        elif action in ("updates", "updates-check"):
            security_updates(run, action == "updates")
        elif action == "backup-init":
            restic(stack, run, "init")
        elif action in ("schedule", "unschedule"):
            schedule(stack, run, profile, action == "schedule")
        elif action in ("backup", "restore-test", "health", "maintain"):
            if action == "maintain":
                maintain(stack, run)
            else:
                checked(stack, run, action)
        else:
            raise ValueError("Unknown server operation")
