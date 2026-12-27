"""Set the Docker Buildx workaround in the host user's shell profiles on Linux and macOS."""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)
SETTING = b"BUILDX_BAKE_ENTITLEMENTS_FS=0"


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="[setup-host] %(message)s")
    home = Path.home()
    bashrc = home / ".bashrc"
    profile = home / ".profile"
    if not bashrc.is_file() and not profile.is_file():
        bashrc.touch()

    updated = False
    for path in (bashrc, profile, home / ".zshrc"):
        if path.is_file() and SETTING not in path.read_bytes():
            with path.open("ab") as stream:
                stream.write(b"\n# Docker Buildx Bake workaround for Dev Containers (issue #11896)\n")
                stream.write(b"export " + SETTING + b"\n")
            logger.info("Updated %s", path)
            updated = True

    if updated:
        logger.info("If the first container build fails, restart VS Code to reload your environment.")


if __name__ == "__main__":
    main()
