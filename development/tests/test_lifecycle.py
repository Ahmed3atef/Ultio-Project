"""Exercise container setup and agent skill synchronization in disposable homes without network access."""

import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LIFECYCLE = ROOT.parent / ".devcontainer/scripts/lifecycle.py"


@pytest.mark.parametrize("profiles", [(), (".profile",), (".bashrc", ".profile", ".zshrc")])
def test_host_setup(tmp_path: Path, profiles: tuple[str, ...]) -> None:
    setting = b"export BUILDX_BAKE_ENTITLEMENTS_FS=0\n"
    for name in profiles:
        (tmp_path / name).write_bytes(setting if name == ".profile" else b"# existing settings\n")

    script = LIFECYCLE.with_name("setup-host.py")
    for _ in range(2):
        subprocess.run([sys.executable, script], env={**os.environ, "HOME": str(tmp_path)}, check=True)

    assert {path.name for path in tmp_path.iterdir()} == set(profiles or (".bashrc",))
    for path in tmp_path.iterdir():
        contents = path.read_bytes()
        assert contents.count(setting) == 1
        if path.name == ".profile":
            assert contents == setting
        elif path.name in profiles:
            assert contents.startswith(b"# existing settings\n")


def test_configure_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / ".gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (tmp_path / ".gitconfig.host").write_text("[user]\nname = Test User\nemail = test@example.com\n")
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    (ssh / "id_ed25519.pub").write_text("ssh-ed25519 example\n")
    lifecycle = runpy.run_path(str(LIFECYCLE))
    lifecycle["configure_git"]()
    assert lifecycle["git_value"]("--global", "user.name") == "Test User"
    assert lifecycle["git_value"]("--global", "commit.gpgsign") == "true"
    assert (ssh / "allowed_signers").read_text() == 'test@example.com namespaces="git" ssh-ed25519 example\n'


@pytest.mark.parametrize("blocked", ["directory", "public_key"])
def test_configure_git_without_ssh_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, blocked: str
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / ".gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    (tmp_path / ".gitconfig.host").write_text("[user]\nname = Test User\n")
    ssh = tmp_path / ".ssh"
    ssh.mkdir()
    key = ssh / "id_ed25519.pub"
    key.write_text("ssh-ed25519 example\n")
    (ssh if blocked == "directory" else key).chmod(0)
    if os.access(key, os.R_OK):
        pytest.skip("This user can bypass file permissions")

    lifecycle = runpy.run_path(str(LIFECYCLE))
    lifecycle["configure_git"]()
    assert lifecycle["git_value"]("--global", "user.name") == "Test User"
    assert lifecycle["git_value"]("--global", "commit.gpgsign") == ""


@pytest.fixture
def agents(tmp_path: Path) -> Path:
    target = tmp_path / ".agents"
    target.mkdir()
    for file in ("sync.py", "render_agents.py", "skills.sources.json"):
        shutil.copy2(ROOT / ".agents" / file, target)
    for folder in ("roles", "local-skills"):
        shutil.copytree(ROOT / ".agents" / folder, target / folder)
    shutil.copy2(ROOT / "skills-lock.json", tmp_path)
    return target


def test_sync_local(agents: Path) -> None:
    script = [sys.executable, agents / "sync.py", "local"]
    subprocess.run(script, check=True)
    memory = agents / "rules/memory.local.md"
    assert memory.read_text().startswith("---\ntrigger: always_on")
    memory.write_text("local preferences")
    (agents / "skills/obsolete").mkdir()
    subprocess.run(script, check=True)
    assert memory.read_text() == "local preferences"
    assert not (agents / "skills/obsolete").exists()
    for target in (agents, agents.parent / ".claude"):
        assert (target / "skills/frappe-doc-first-implementation/SKILL.md").is_file()
    assert (agents.parent / ".codex/agents/frappe-reviewer.toml").is_file()


@pytest.mark.parametrize("offline", [False, True])
def test_daily_preserves_lock_and_retries_after_failure(agents: Path, offline: bool) -> None:
    root = agents.parent
    lock = root / "skills-lock.json"
    expected = lock.read_bytes()
    for name, body in {
        "node": "import sys; sys.stdout.write('20')",
        "npx": (
            "import sys\n"
            "from pathlib import Path\n"
            "with Path('calls').open('a') as log: log.write(' '.join(sys.argv[1:]) + '\\n')\n"
            "if 'update' in sys.argv:\n"
            "    Path('skills-lock.json').write_text('changed')\n"
            f"    sys.exit({int(offline)})"
        ),
    }.items():
        path = root / name
        path.write_text(f"#!{sys.executable}\n{body}\n")
        path.chmod(0o755)
    for _ in range(2):
        subprocess.run(
            [sys.executable, agents / "sync.py", "daily"],
            env={**os.environ, "PATH": str(root)},
            check=True,
        )
        assert lock.read_bytes() == expected
    calls = (root / "calls").read_text().splitlines()
    assert "node@22" in calls[0] and "--frozen-lockfile" in calls[0]
    assert "update -p -y" in calls[1]
    assert len(calls) == (4 if offline else 2)
