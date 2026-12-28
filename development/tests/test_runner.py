"""Exercise Runner's terminal output with local subprocesses.

test_live_progress checks immediate redraws, masking and the retained line.
test_command_output covers carriage returns at EOF, CRLF and quiet capture.
"""

import sys
from pathlib import Path

from ultio.runner import Runner


def test_live_progress(tmp_path: Path) -> None:
    lines, previews = [], []

    def update(text: str) -> None:
        previews.append(text)
        if text:
            (tmp_path / "shown").touch()

    run = Runner(tmp_path, lines.append, live_line=update)
    run.secret("password")
    # The child waits for the first preview before it sends another update.
    script = r"""
import sys
import time
from pathlib import Path
sys.stdout.write("Starting\r\n\rUpdating 3% passwor")
sys.stdout.flush()
for _ in range(300):
    if Path("shown").exists():
        break
    time.sleep(0.01)
else:
    sys.exit(1)
sys.stdout.write("d\rUpdating 4%\rUpdating 100% pass\x1b[31mword\x1b[0m\nDone\n")
"""
    run.cmd(sys.executable, "-c", script)
    assert previews[0] == "Updating 3% ••••"
    assert previews[-1] == ""
    assert lines == ["Starting", "Updating 100% ••••", "Done"]


def test_command_output(tmp_path: Path) -> None:
    lines, previews = [], []
    run = Runner(tmp_path, lines.append, live_line=previews.append)
    script = r'import sys; sys.stdout.write("a\r\nb\n\nrévision 1\rrévision 2")'
    result = run.cmd(sys.executable, "-c", script, quiet=True)
    assert result.stdout == "a\nb\n\nrévision 1\nrévision 2"
    assert not previews and not lines
    run.cmd(sys.executable, "-c", script)
    assert lines == ["a", "b", "", "révision 2"]
    assert previews[-1] == ""
