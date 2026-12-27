"""Launch the TUI by default or run an explicit workflow for automation."""

import argparse
import os
import sys
from pathlib import Path

from .config import BRANCH, CATALOG, REPO, Site, catalog, profile, profiles
from .runner import Runner
from .workflow import MODES, Plan


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description="Open Ultio or run a non-interactive bench operation.")
    cli.add_argument("mode", nargs="?", choices=MODES)
    cli.add_argument("profile", nargs="?", help="Profile name or JSON path for switch-refs")
    cli.add_argument("--bench", type=Path, default=os.getenv("BENCH_DIR", "frappe-bench"))
    cli.add_argument("--apps-file", type=Path, default=CATALOG)
    cli.add_argument("--app", action="append", help="App folder to fetch (repeatable, defaults to all)")
    cli.add_argument("--site", action="append", help="Site profile or path (repeatable), or clean site name")
    cli.add_argument("--db", choices=("mariadb", "postgresql"), default=os.getenv("DB_TYPE", "mariadb"))
    cli.add_argument("--repo", default=REPO)
    cli.add_argument("--branch", default=BRANCH)
    cli.add_argument("--python", default="", help="pyenv version or executable path")
    cli.add_argument("--node", default="", help="Installed nvm version")
    cli.add_argument("--verbose", action="store_true")
    cli.add_argument("--no-fetch", action="store_true")
    cli.add_argument("--continue-on-error", action="store_true")
    cli.add_argument("--no-wizard", action="store_true")
    cli.add_argument("--start", action="store_true", help="Start Bench after site setup")
    cli.add_argument("--on-install-error", choices=("abort", "skip", "rollback"), default="abort")
    cli.add_argument("--dry-run", action="store_true", help="Review the plan without making changes")
    return cli


def build_plan(args: argparse.Namespace) -> Plan:
    if args.profile and args.mode != "switch-refs":
        raise ValueError("Use --site to select a profile")
    if args.start and args.mode not in ("install", "clean", "sites-only"):
        raise ValueError("--start requires site setup")
    plan = Plan(
        args.mode,
        args.bench.resolve(),
        db=args.db,
        password=os.getenv("ADMIN_PASSWORD", "admin"),
        repo=args.repo,
        branch=args.branch,
        python=args.python,
        node=args.node,
        verbose=args.verbose,
        wizard=not args.no_wizard and os.getenv("WAIT_FOR_INITIAL_SETUP", "1") == "1",
        start=args.start,
        fetch=not args.no_fetch,
        keep_going=args.continue_on_error,
    )
    if args.mode in ("install", "get-apps"):
        plan.apps = catalog(args.apps_file)
        if args.app:
            if unknown := set(args.app) - {app.folder for app in plan.apps}:
                raise ValueError(f"Unknown apps: {', '.join(sorted(unknown))}")
            plan.apps = [app for app in plan.apps if app.folder in args.app]
    if args.mode == "clean":
        if args.site and len(args.site) != 1:
            raise ValueError("Choose one clean site name")
        plan.sites = [Site(site_name=args.site[0] if args.site else "clean.localhost")]
    elif args.mode == "switch-refs":
        names = (args.site or []) + ([args.profile] if args.profile else [])
        plan.sites = [profile(name) for name in names]
    elif args.mode in ("install", "sites-only"):
        plan.sites = [profile(name) for name in args.site] if args.site else list(profiles().values())
    return plan


def main() -> int:
    cli = parser()
    args = cli.parse_intermixed_args()
    try:
        if not args.mode:
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                cli.error("Interactive mode requires a terminal. Specify a command or use --help.")
            from .ui import Ultio

            Ultio(args.bench, args.apps_file).run()
            return 0
        plan = build_plan(args)
        if args.dry_run:
            sys.stdout.write(plan.summary() + "\n")
        else:
            policy = args.on_install_error
            run = Runner(plan.bench, confirm=None if policy == "abort" else lambda _: policy == "rollback")
            try:
                plan.execute(run)
            except KeyboardInterrupt:
                run.cancel()
                return 130
    except (ValueError, OSError, RuntimeError) as error:
        sys.stderr.write(f"Ultio: {error}\n")
        return 1
    return 0
