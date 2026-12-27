#!/usr/bin/env python3
"""Run or debug the tests of one app, module, or file on a local site.

Usage:
    python scripts/run_tests.py --file <path of a test file> [--site <site>] [--test <test name>]
    python scripts/run_tests.py --module <dotted module>     [--site <site>] [--test <test name>]
    python scripts/run_tests.py --app <app>                  [--site <site>]

Lists the sites of the bench when --site is empty. Turns on allow_tests in the config of the
selected site when it is off. Runs in this process, so a debugger can stop in tests and app code.
Set BENCH_DIR when the bench is not development/frappe-bench.

Writes data: the tests can write to the selected site. Do not use a site with data that you need.
"""

import argparse
import json
import os
import re
import runpy
import sys
from pathlib import Path

BENCH_DIR = Path(os.environ.get("BENCH_DIR") or Path(__file__).resolve().parents[1] / "frappe-bench")
APPS_DIR = BENCH_DIR / "apps"
SITES_DIR = BENCH_DIR / "sites"


def main() -> None:
    args = parse_args()
    target = get_target(args)
    site = args.site or choose_site()
    if not (SITES_DIR / site / "site_config.json").is_file():
        sys.exit(f"Site not found: {site}")

    allow_tests(site)
    command = ["frappe", "--site", site, "--verbose", "run-tests", *target]
    if args.test:
        command += ["--test", args.test]
    # Frappe 16 removed this option and runs no test when it is present.
    if get_frappe_major_version() < 16:
        command.append("--skip-test-records")

    print("bench", *command[1:], flush=True)
    run_bench_command(command)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--file")
    group.add_argument("--module")
    group.add_argument("--app")
    parser.add_argument("--site")
    parser.add_argument("--test")
    return parser.parse_args()


def get_target(args: argparse.Namespace) -> list[str]:
    if args.app:
        return ["--app", args.app]
    return ["--module", args.module or get_module(args.file)]


def get_module(file: str) -> str:
    path = Path(file).resolve()
    if not path.is_relative_to(APPS_DIR.resolve()) or not re.fullmatch(r"test_\w+\.py", path.name):
        sys.exit(f"Open a test_*.py file of an app in {APPS_DIR}. Current file: {path}")
    # The first folder is the app repository. The Python package starts below it.
    return ".".join(path.relative_to(APPS_DIR.resolve()).with_suffix("").parts[1:])


def choose_site() -> str:
    sites = sorted(config.parent.name for config in SITES_DIR.glob("*/site_config.json"))
    if not sites:
        sys.exit(f"No site found in {SITES_DIR}. Start Ultio with `ultio` first.")
    for index, site in enumerate(sites, start=1):
        print(f"{index:2d}) {site}")
    while True:
        answer = input("Site number or name: ").strip()
        if answer in sites:
            return answer
        if answer.isdigit() and 1 <= int(answer) <= len(sites):
            return sites[int(answer) - 1]
        print("Select a site from the list.")


def allow_tests(site: str) -> None:
    site_config = SITES_DIR / site / "site_config.json"
    common = read_json(SITES_DIR / "common_site_config.json")
    config = read_json(site_config)
    if {**common, **config}.get("allow_tests"):
        return

    config["allow_tests"] = True
    site_config.write_text(json.dumps(config, indent=1, sort_keys=True))
    print(f"Turned on allow_tests for {site}.")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.is_file() else {}


def get_frappe_major_version() -> int:
    source = (APPS_DIR / "frappe/frappe/__init__.py").read_text()
    return int(re.search(r'^__version__ = "(\d+)', source, re.MULTILINE).group(1))


def run_bench_command(command: list[str]) -> None:
    helper = APPS_DIR / "frappe/frappe/utils/bench_helper.py"
    os.chdir(SITES_DIR)
    sys.argv = [str(helper), *command]
    runpy.run_path(str(helper), run_name="__main__")


if __name__ == "__main__":
    main()
