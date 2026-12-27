"""Configure Git, pre-commit and skills on creation. Start SSH and refresh skills on startup."""

import argparse
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)
HOME = Path.home()
SSH_KEY = HOME / ".ssh/id_ed25519"
SYNC = Path("/workspace/development/.agents/sync.py")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("event", choices=("create", "start"))
    event = parser.parse_args().event
    if event == "create":
        if not shutil.which("pre-commit"):
            subprocess.run(["uv", "tool", "install", "pre-commit"], check=True)
        subprocess.run(["pre-commit", "--version"], check=True)
        configure_git()
        sync_skills("restore")
    else:
        try:
            start_agent()
        except (OSError, subprocess.CalledProcessError) as error:
            logger.warning("Could not start the SSH agent. %s", error)
        sync_skills("daily")


def git_value(*args: str | Path) -> str:
    result = subprocess.run(["git", "config", *args], cwd=HOME, text=True, capture_output=True, check=False)
    return result.stdout.strip()


def configure_git() -> None:
    host = HOME / ".gitconfig.host"
    if host.is_file():
        for key in ("user.name", "user.email"):
            if value := git_value("--file", host, "--get", key):
                subprocess.run(["git", "config", "--global", key, value], cwd=HOME, check=True)
                logger.info("Copied %s from the host Git config.", key)
    else:
        logger.info("No mounted host Git config. Set user.name and user.email manually.")

    public_key = SSH_KEY.with_suffix(".pub")
    try:
        key_text = public_key.read_text().strip()
    except FileNotFoundError:
        return
    except PermissionError:
        logger.warning("Skipping SSH commit signing. Cannot read %s.", public_key)
        return

    signers = SSH_KEY.parent / "allowed_signers"
    settings = {
        "user.signingkey": public_key,
        "gpg.format": "ssh",
        "commit.gpgsign": "true",
        "gpg.ssh.allowedSignersFile": signers,
    }
    for key, value in settings.items():
        subprocess.run(["git", "config", "--global", key, value], cwd=HOME, check=True)
    email = git_value("--global", "user.email") or git_value("--system", "user.email") or "*"
    signers.write_text(f'{email} namespaces="git" {key_text}\n')
    logger.info("Configured SSH commit signing.")


def start_agent() -> None:
    if not SSH_KEY.is_file():
        return
    probe = subprocess.run(["ssh-keygen", "-y", "-P", "", "-f", SSH_KEY], capture_output=True, check=False)
    if probe.returncode == 0:
        return

    agent = subprocess.check_output(["ssh-agent", "-s"], text=True)
    variables = dict(re.findall(r"^(SSH_AUTH_SOCK|SSH_AGENT_PID)=([^;]+);", agent, re.MULTILINE))
    env_file = HOME / ".ssh-agent.env"
    env_file.write_text(agent)
    bashrc = HOME / ".bashrc"
    source = f"source {env_file}"
    if not bashrc.exists() or source not in bashrc.read_text().splitlines():
        with bashrc.open("a") as handle:
            handle.write(f"\n{source}\n")

    # A devcontainer startup command usually has no controlling terminal for a passphrase.
    try:
        with Path("/dev/tty").open() as tty:
            subprocess.run(["ssh-add", SSH_KEY], stdin=tty, env={**os.environ, **variables}, check=True)
    except (OSError, subprocess.CalledProcessError):
        logger.warning("Run 'ssh-add ~/.ssh/id_ed25519' in your terminal to unlock the SSH key.")


def sync_skills(mode: str) -> None:
    if SYNC.is_file() and subprocess.run([sys.executable, SYNC, mode], check=False).returncode:
        logger.warning("Skills %s failed. Run 'python3 .agents/sync.py %s' later.", mode, mode)


if __name__ == "__main__":
    main()
