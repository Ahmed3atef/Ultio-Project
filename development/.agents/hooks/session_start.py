"""SessionStart hook: copy the local skills and render the subagent roles (`.agents/sync.py local`).

Writes the generated skill and agent folders (see .agents/sync.py). Returns no decision.
"""

import subprocess
import sys

from events import Event
from paths import AGENTS_DIR


def check(event: Event) -> None:
    subprocess.run(
        [sys.executable, str(AGENTS_DIR / "sync.py"), "local"],
        stdout=subprocess.DEVNULL,
        timeout=25,
        check=False,
    )
