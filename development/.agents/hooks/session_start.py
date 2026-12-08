"""SessionStart hook: copy the local skills and render the subagent roles (`.agents/sync.sh local`).

Writes the generated skill and agent folders (see .agents/sync.sh). Returns no decision.
"""

import subprocess

from events import Event
from paths import AGENTS_DIR


def check(event: Event) -> None:
    subprocess.run(["bash", str(AGENTS_DIR / "sync.sh"), "local"], stdout=subprocess.DEVNULL, timeout=25)
