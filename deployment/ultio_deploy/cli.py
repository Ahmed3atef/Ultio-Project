"""Review, initialize and operate a deployment from the Docker host."""

import argparse
import sqlite3
import sys
from pathlib import Path

from pydantic import TypeAdapter

from .deploy import DEFAULT, DIRECTORY, Deployment, StackName
from .monitor import monitor
from .operations import ACTIONS, description, perform
from .runner import Runner


def main(argv: list[str]) -> int:
    cli = argparse.ArgumentParser(prog="ultio deploy", description=__doc__)
    cli.add_argument(
        "action",
        choices=("init", "plan", "apply", "nginx", "check", "status", "monitor", "logs", "stop", *ACTIONS),
        nargs="?",
        help="Omit to open the deployment dashboard",
    )
    cli.add_argument("--config", type=Path, default=DEFAULT, help="Path to a stack TOML profile")
    cli.add_argument("--architecture", choices=("standard", "compact"), help="Layout for a new profile")
    cli.add_argument("--name", help="Stack name for init, such as prod-acme")
    cli.add_argument("--yes", action="store_true", help="Confirm changes or a maintenance operation")
    cli.add_argument("--all", action="store_true", help="Monitor all running Compose stacks on this host")
    cli.add_argument("--once", action="store_true", help="Print one resource snapshot and exit")
    cli.add_argument("--expected-project", help=argparse.SUPPRESS)
    args = cli.parse_args(argv)
    if args.expected_project and args.action != "maintain":
        cli.error("--expected-project is only available for scheduled maintenance")
    if (args.all or args.once) and args.action != "monitor":
        cli.error("--all and --once are only available with monitor")
    if args.architecture and args.action != "init":
        cli.error("--architecture is for init. Use the dashboard to change an existing profile.")
    if args.name is not None:
        if args.action != "init":
            cli.error("--name is only available with init. Use --config to select an existing stack.")
        TypeAdapter(StackName).validate_python(args.name)
    if args.all:
        return monitor(None, args.once)
    path = args.config.expanduser().resolve()
    if not args.action:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            cli.error("Use ultio deploy plan for a non-interactive preview")
        from .ui import DeploymentUI

        DeploymentUI(path).run()
        return 0
    if args.action == "init" and not path.exists():
        template = DIRECTORY / "stack.example.toml"
        if not template.is_file():
            raise ValueError("Run from the Ultio checkout on the Docker host")
        contents = template.read_text()
        if args.architecture:
            contents = contents.replace('architecture = "standard"', f'architecture = "{args.architecture}"')
        if args.name:
            default = Deployment.load(template).name
            contents = contents.replace(f'name = "{default}"', f'name = "{args.name}"', 1)
        with path.open("x") as output:
            output.write(contents)
    if not path.is_file():
        raise ValueError(f"Missing {path}. Run ultio deploy init first.")
    deployment = Deployment.load(path)
    if args.expected_project and args.expected_project != deployment.project:
        raise ValueError("Scheduled profile now points to another project. Review the schedule.")
    if args.action == "monitor":
        return monitor(deployment.project, args.once)
    if args.action == "nginx":
        if deployment.architecture != "compact":
            raise ValueError("Standard includes Nginx. Only Compact requires a host server block.")
        sys.stdout.write(deployment.nginx_config())
        return 0
    if args.action == "init":
        if args.architecture and deployment.architecture != args.architecture:
            raise ValueError("The profile already exists. Change its architecture in the dashboard.")
        if args.name and deployment.name != args.name:
            raise ValueError("This profile already belongs to another stack. Use a new --config path.")
        deployment.initialize()
        sys.stdout.write(
            f"Project   {deployment.project}\nProfile   {path}\nPrivate credentials   {deployment.credentials}\n"
        )
        return 0
    if args.action in ("plan", "apply", "stop"):
        sys.stdout.write(deployment.summary() + "\n")
        sys.stdout.flush()
        if args.action == "plan":
            return 0
        if not args.yes:
            cli.error("Review the plan, then confirm with --yes or use the interactive dashboard")
    run = Runner(Path.cwd())
    try:
        if args.action in ACTIONS:
            if args.action not in ("history", "health"):
                print(f"{deployment.project}   {description(deployment, args.action)}", flush=True)
                if not args.yes:
                    cli.error("Review the operation, then confirm with --yes or use the dashboard")
            perform(deployment, run, args.action, path)
        else:
            deployment.execute(run, args.action)
    except KeyboardInterrupt:
        return 130
    return 0


def entrypoint() -> int:
    try:
        return main(sys.argv[1:])
    except (ValueError, OSError, RuntimeError, sqlite3.Error) as error:
        sys.stderr.write(f"Ultio: {error}\n")
        return 1
