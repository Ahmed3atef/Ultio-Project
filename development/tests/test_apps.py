"""Test acquisition, dependency conflict handling and Git operations on isolated repositories."""

from pathlib import Path
from subprocess import CompletedProcess
from threading import Barrier
from unittest.mock import Mock, call

import pytest

from ultio import apps, assets, git
from ultio.config import App, Site
from ultio.runner import CommandError, Runner


@pytest.fixture
def run(tmp_path: Path) -> Runner:
    (tmp_path / "apps").mkdir()
    (tmp_path / "sites").mkdir()
    return Runner(tmp_path)


def test_staged_clones_preserve_registration_order(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    ready = Barrier(2)
    order = []

    def clone(runner: Runner, cwd: Path, *args: str | Path) -> None:
        destination = Path(args[-1])
        destination.mkdir()
        ready.wait(timeout=5)

    def register(runner: Runner, repo: Path, constraints: Path) -> bool:
        assert repo.is_dir()
        order.append(repo.name)
        return True

    monkeypatch.setattr(git, "transfer", clone)
    monkeypatch.setattr(git, "refresh", Mock())
    monkeypatch.setattr(apps, "_register", register)
    selected = [App(repo_url=f"https://example.org/{name}.git") for name in ("z", "a")]
    assert apps.acquire(run, selected) == set()
    assert order == ["z", "a"]
    assert not list(run.bench.glob(".ultio-*"))


def test_named_app_constraints(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = run.bench / "apps/frappe"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(
        '[project]\ndependencies = ["gunicorn @ git+https://example.org/fork@revision", "foo>=1"]'
    )
    (repo / "requirements.txt").write_text("example @ https://example.org/package.whl#hash\n")
    captured = []

    def command(*args: str, **kwargs: object) -> CompletedProcess:
        if args[0] == "bench":
            assert args == ("bench", "get-app", "demo", "--branch", "main")
            env = kwargs["env"]
            assert env["PIP_CONSTRAINT"] == env["UV_CONSTRAINT"]
            captured.extend(Path(env["UV_CONSTRAINT"]).read_text().splitlines())
        return CompletedProcess(args, 0, "bar==2\n")

    monkeypatch.setattr(run, "cmd", command)
    monkeypatch.setattr(git, "refresh", Mock())
    apps.acquire(run, [App(name="demo", branch="main")])
    assert captured == [
        "bar==2",
        "example @ https://example.org/package.whl#hash",
        "gunicorn @ git+https://example.org/fork@revision",
    ]


@pytest.mark.parametrize("name", ["insights", "demo"])
@pytest.mark.parametrize("existing_repo", [False, True])
def test_sqlglot_pin_is_relaxed_only_for_insights(
    run: Runner, monkeypatch: pytest.MonkeyPatch, name: str, existing_repo: bool
) -> None:
    repo = run.bench / "apps" / name
    if existing_repo:
        repo.mkdir()
    constraints = run.bench / "constraints.txt"
    installed = "sqlglot==30.41.0\nsql_metadata==3.0.1\n"
    monkeypatch.setattr(run, "cmd", Mock(return_value=CompletedProcess([], 0, installed)))

    assert apps._install(run, App(name=name), repo, constraints)
    pins = constraints.read_text().splitlines()
    assert "sql_metadata==3.0.1" in pins
    assert ("sqlglot==30.41.0" in pins) == (name != "insights")


def test_conflicts_skip_only_affected_app(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    registry = run.bench / "sites/apps.txt"
    registry.write_text("frappe")
    for name in ("conflict", "working", "tool"):
        (run.bench / "apps" / name).mkdir()
    (run.bench / "apps/working/requirements.txt").touch()
    command = Mock()
    ok = CompletedProcess([], 0, "")
    command.side_effect = [
        ok,
        CommandError("uv", 1, "No solution found when resolving dependencies"),
        ok,
        ok,
        ok,
    ]
    refresh = Mock()
    monkeypatch.setattr(run, "cmd", command)
    monkeypatch.setattr(git, "refresh", refresh)
    selected = [App(name="conflict"), App(name="working"), App(name="tool", frappe_app=False)]
    assert apps.acquire(run, selected) == {"conflict"}
    assert registry.read_text() == "frappe\nworking\n"
    assert "--dry-run" in command.call_args_list[3].args
    assert "--dry-run" not in command.call_args_list[4].args
    assert "--requirement" in command.call_args_list[4].args
    refresh.assert_not_called()


@pytest.mark.parametrize("installed", [True, False])
def test_registered_app_checks_environment(
    run: Runner, monkeypatch: pytest.MonkeyPatch, installed: bool
) -> None:
    repo = run.bench / "apps/test"
    repo.mkdir()
    registry = run.bench / "sites/apps.txt"
    registry.write_text("test\n")
    command = Mock(return_value=CompletedProcess([], 0, "test==1.0\n" if installed else ""))
    monkeypatch.setattr(run, "cmd", command)
    assert apps.acquire(run, [App(name="test")]) == set()
    assert registry.read_text() == "test\n"
    assert command.call_count == (1 if installed else 4)
    assets.build_pending(run, ["test"])
    if installed:
        assert command.call_count == 1
    else:
        command.assert_called_with("bench", "build", "--app", "test")


def test_retry_only_transient_failures(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    command = Mock(
        side_effect=[CommandError("git", 1, "Broken pipe"), CommandError("git", 1, "Access denied")]
    )
    monkeypatch.setattr(run, "cmd", command)
    monkeypatch.setattr(git.time, "sleep", Mock())
    with pytest.raises(CommandError):
        git.transfer(run, run.bench, "fetch")
    assert command.call_count == 2


@pytest.mark.parametrize("keep_going", [True, False])
def test_switch_protects_local_edits(run: Runner, keep_going: bool) -> None:
    repo = run.bench / "apps/demo"
    run.cmd("git", "init", "--initial-branch=main", repo)
    (repo / "edited").write_text("work in progress")
    run.cmd("git", "add", "edited", cwd=repo)
    profile = Site(site_name="test", apps=[App(name=name, branch="other") for name in ("demo", "missing")])
    expected = "demo, missing" if keep_going else "uncommitted changes"
    with pytest.raises(RuntimeError, match=expected):
        git.switch(run, profile, fetch=False, keep_going=keep_going)
    assert (repo / "edited").read_text() == "work in progress"


@pytest.fixture
def yarn_repo(run: Runner, monkeypatch: pytest.MonkeyPatch) -> Path:
    repo = run.bench / "apps/demo"
    monkeypatch.setitem(run.env, "GIT_CONFIG_GLOBAL", str(run.bench / "gitconfig"))
    run.cmd("git", "init", "--initial-branch=main", repo)
    for tag, version in (("previous", "old"), ("target", "current"), ("latest", "current")):
        (repo / "yarn.lock").write_text(version)
        (repo / "source").write_text(tag)
        run.cmd("git", "add", "yarn.lock", "source", cwd=repo)
        run.cmd(
            "git", "-c", "user.name=Test", "-c", "user.email=test@example.org", "commit", "-m", tag, cwd=repo
        )
        run.cmd("git", "tag", tag, cwd=repo)
    (repo / "yarn.lock").write_text("local")
    return repo


def test_setup_preserves_unstaged_yarn_lock(run: Runner, yarn_repo: Path) -> None:
    git.checkout(run, App(name="demo", branch="target"))
    assert (yarn_repo / "source").read_text() == "target"
    assert (yarn_repo / "yarn.lock").read_text() == "local"


@pytest.mark.parametrize("case", ["staged", "other_edit", "different_lock", "missing_ref", "switch"])
def test_yarn_lock_protection(run: Runner, yarn_repo: Path, case: str) -> None:
    if case == "staged":
        run.cmd("git", "add", "yarn.lock", cwd=yarn_repo)
    if case == "other_edit":
        (yarn_repo / "source").write_text("work in progress")
    branch = {"different_lock": "previous", "missing_ref": "missing"}.get(case, "target")
    app = App(name="demo", branch=branch)
    with pytest.raises(RuntimeError, match="uncommitted changes"):
        if case == "switch":
            git.switch(run, Site(site_name="test", apps=[app]), fetch=False, keep_going=False)
        else:
            git.checkout(run, app)
    assert (yarn_repo / "yarn.lock").read_text() == "local"
    assert git._branch(run, yarn_repo) == "main"


def test_checkout_missing_branch_tries_tag(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = run.bench / "apps/demo"
    run.cmd("git", "init", "--initial-branch=main", repo)
    run.cmd("git", "remote", "add", "upstream", str(run.bench / "remote"), cwd=repo)
    transfer = Mock(side_effect=[CommandError("git", 1, "couldn't find remote ref refs/heads/v1"), None])
    monkeypatch.setattr(git, "transfer", transfer)
    command = Mock(wraps=run.cmd)
    monkeypatch.setattr(run, "cmd", command)
    with pytest.raises(CommandError):  # The fake fetch leaves the test repository empty.
        git.checkout(run, App(name="demo", branch="v1"))
    assert transfer.call_args_list == [
        call(run, repo, "fetch", "upstream", "+refs/heads/v1:refs/remotes/upstream/v1"),
        call(run, repo, "fetch", "upstream", "+refs/tags/v1:refs/tags/v1"),
    ]
    command.assert_called_with("git", "checkout", "v1", "--", cwd=repo)


def test_reuse_installed_and_clone_only_repos(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    (run.bench / "sites/apps.txt").write_text("frappe\nmy_app\n")
    for name in ("frappe", "my_app", "tool"):
        (run.bench / "apps" / name).mkdir()
    command = Mock(return_value=CompletedProcess([], 0, "frappe==16.0\nmy-app==1.0\n"))
    monkeypatch.setattr(run, "cmd", command)
    selected = [
        App(name="frappe"),
        App(url="https://example.org/my_app.git"),
        App(url="https://example.org/tool.git", frappe_app=False),
    ]
    assert apps.acquire(run, selected) == set()
    command.assert_called_once()
    assert command.call_args.args[:3] == ("uv", "pip", "list")


def test_add_one_named_app_to_existing_bench(run: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    (run.bench / "sites/apps.txt").write_text("frappe\n")
    (run.bench / "apps/frappe").mkdir()
    command = Mock(return_value=CompletedProcess([], 0, "frappe==1.0\n"))
    refresh = Mock()
    monkeypatch.setattr(run, "cmd", command)
    monkeypatch.setattr(git, "refresh", refresh)
    assert apps.acquire(run, [App(name="frappe"), App(name="demo")]) == set()
    assets.build_pending(run, ["frappe", "demo"])
    refresh.assert_called_once_with(run, run.bench / "apps/demo")
    assert [c.args for c in command.call_args_list if c.args[0] != "uv"] == [("bench", "get-app", "demo")]


@pytest.mark.parametrize("changed", [True, False])
def test_checkout_marks_only_changed_commits(
    run: Runner, changed: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = run.bench / "apps/test"
    repo.mkdir()
    command = Mock(
        side_effect=[CompletedProcess([], 0, text) for text in ("abc", "", "def" if changed else "abc", "")]
    )
    monkeypatch.setattr(run, "cmd", command)
    git._checkout(run, repo, "other")
    assets.build_pending(run, ["test"])
    assert command.call_count == (4 if changed else 3)
    if changed:
        command.assert_called_with("bench", "build", "--app", "test")
