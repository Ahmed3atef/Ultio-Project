"""Manage Git refs for acquisition, installation and standalone switching.

transfer retries interrupted network operations and refresh updates the refspec.
switch applies a profile to existing repositories and checkout resolves missing
site refs. _prepare checks local edits and logs shared-bench changes.
_same_yarn_lock compares the tracked lockfile across revisions.
"""

import time
from pathlib import Path

from .assets import mark_pending
from .config import MAJOR, App, Site
from .runner import CommandError, Runner

TRANSIENT_ERRORS = (
    "Connection closed by ",
    "Connection reset by peer",
    "Connection timed out",
    "Broken pipe",
)


def transfer(run: Runner, cwd: Path, *args: str | Path) -> None:
    """Retry only interrupted transfers. Git messages must be in English for error classification."""
    delays = iter((2, 4, 8))
    while True:
        try:
            run.cmd("git", *args, cwd=cwd, env={"LC_ALL": "C"})
            return
        except CommandError as exc:
            delay = next(delays, None)
            if not delay or not any(message in exc.output for message in TRANSIENT_ERRORS):
                raise
            run.log(f"Git connection interrupted. Retrying in {delay}s.")
            for _ in range(delay):
                run.check_cancelled()
                time.sleep(1)


def refresh(run: Runner, repo: Path) -> None:
    """Limit large core repositories to the current branch and expose all branches for other apps."""
    _require_repository(repo)
    remote = _remote(run, repo)
    key = f"remote.{remote}.fetch"
    existing = run.cmd("git", "config", "--get", key, cwd=repo, quiet=True, check=False).stdout.strip()
    wildcard = f"+refs/heads/*:refs/remotes/{remote}/*"
    if repo.name in {"frappe", "erpnext"}:
        if existing == wildcard:
            branch = _branch(run, repo) or f"version-{MAJOR}"
            run.cmd("git", "config", key, wildcard.replace("*", branch), cwd=repo)
    elif existing != wildcard:
        run.cmd("git", "config", key, wildcard, cwd=repo)
    transfer(run, repo, "fetch", remote, "--tags", "--depth=1")


def switch(run: Runner, site: Site, fetch: bool, keep_going: bool) -> None:
    """Apply the selected profile only to existing repositories. Report partial failures as errors."""
    failed = []
    switched = 0
    for app in site.apps:
        run.check_cancelled()
        try:
            repo, current = _prepare(run, app)
            if fetch:
                transfer(run, repo, "fetch", "--all", "--tags", "--prune")
            if app.branch not in (current, "HEAD"):
                if fetch:
                    _resolve(run, repo, app.branch)
                else:
                    _checkout(run, repo, app.branch)
            switched += 1
        except RuntimeError as exc:
            run.check_cancelled()
            if not keep_going:
                raise
            run.log(f"{app.folder} failed: {exc}")
            failed.append(app.folder)
    run.log(f"Switched {switched}/{switched + len(failed)} app refs")
    if failed:
        raise RuntimeError(f"Failed to switch {', '.join(failed)}")


def checkout(run: Runner, app: App) -> None:
    """During setup, fetch a missing branch or tag even if the remote tracks just one branch."""
    repo, current = _prepare(run, app, setup=True)
    if app.branch not in (current, "HEAD"):
        _resolve(run, repo, app.branch)


def _resolve(run: Runner, repo: Path, ref: str) -> None:
    """Fetch the requested ref explicitly if the clone tracks only one branch."""
    prefixes = ("heads", "tags", "remotes/origin", "remotes/upstream")
    targets = [f"refs/{prefix}/{ref}" for prefix in prefixes]
    refs = run.cmd("git", "for-each-ref", "--format=%(refname)", *targets, cwd=repo, quiet=True)
    if set(targets).intersection(refs.stdout.splitlines()):
        _checkout(run, repo, ref)
        return

    remote = _remote(run, repo)
    try:
        transfer(run, repo, "fetch", remote, f"+refs/heads/{ref}:refs/remotes/{remote}/{ref}")
    except CommandError as exc:
        if "couldn't find remote ref refs/heads/" not in exc.output:
            raise
        transfer(run, repo, "fetch", remote, f"+refs/tags/{ref}:refs/tags/{ref}")
        _checkout(run, repo, ref)
    else:
        _checkout(run, repo, "-b", ref, f"refs/remotes/{remote}/{ref}")
        run.cmd("git", "config", f"branch.{ref}.remote", remote, cwd=repo)
        run.cmd("git", "config", f"branch.{ref}.merge", f"refs/heads/{ref}", cwd=repo)


def _checkout(run: Runner, repo: Path, *args: str) -> None:
    # Two tags or branches can point to the same commit.
    before = run.cmd("git", "rev-parse", "--verify", "HEAD", cwd=repo, quiet=True, check=False)
    run.cmd("git", "checkout", *args, "--", cwd=repo)
    after = run.cmd("git", "rev-parse", "HEAD", cwd=repo, quiet=True)
    if before.stdout != after.stdout:
        mark_pending(run.bench, repo.name)


def _prepare(run: Runner, app: App, *, setup: bool = False) -> tuple[Path, str]:
    repo = run.bench / "apps" / app.folder
    _require_repository(repo)
    ref = app.branch
    if run.cmd("git", "check-ref-format", f"refs/heads/{ref}", cwd=repo, quiet=True, check=False).returncode:
        raise RuntimeError(f"Invalid ref for {app.folder}: {ref}")
    status = run.cmd("git", "status", "--porcelain", "-uno", cwd=repo, quiet=True).stdout.rstrip("\n")
    # Yarn can rewrite the root lockfile during installation. The leading space means unstaged.
    if status and not (setup and status == " M yarn.lock" and _same_yarn_lock(run, repo, ref)):
        raise RuntimeError(f"{app.folder} has uncommitted changes. Commit or stash them first.")
    current = (
        _branch(run, repo)
        or run.cmd("git", "tag", "--points-at", "HEAD", "--list", ref, cwd=repo, quiet=True).stdout.strip()
        or "detached HEAD"
    )
    run.log(f"{app.folder}: {current} → {ref}")
    if ref not in (current, "HEAD") and any((run.bench / "sites").glob("*/site_config.json")):
        run.log(f"Warning: switching {app.folder} affects all sites on this bench.")
    return repo, current


def _same_yarn_lock(run: Runner, repo: Path, ref: str) -> bool:
    diff = run.cmd(
        "git", "diff", "--quiet", "HEAD", ref, "--", "yarn.lock", cwd=repo, quiet=True, check=False
    )
    return diff.returncode == 0


def _require_repository(repo: Path) -> None:
    if not (repo / ".git").exists():
        raise RuntimeError(f"Missing app Git repository: {repo}")


def _branch(run: Runner, repo: Path) -> str:
    return run.cmd("git", "branch", "--show-current", cwd=repo, quiet=True).stdout.strip()


def _remote(run: Runner, repo: Path) -> str:
    remotes = run.cmd("git", "remote", cwd=repo, quiet=True).stdout.splitlines()
    return "upstream" if "upstream" in remotes else "origin"
