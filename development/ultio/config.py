"""Read the branch's app catalog, validate profiles and resolve input paths."""

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "scripts/apps/apps.json"
PROFILES = ROOT / "scripts/sites"
CORE = ("frappe", "erpnext", "hrms")
MAJOR = int(os.environ.get("SUPPORTED_FRAPPE_MAJOR", "16"))
BRANCH = f"version-{MAJOR}"
REPO = "https://github.com/frappe/frappe"


def check_version(ref: str) -> None:
    match = re.match(r"^(?:v|version-)?(\d+)(?:[.-]|$)", ref.strip().lower())
    if match and int(match[1]) != MAJOR:
        raise ValueError(f"Ref {ref!r} is incompatible with {BRANCH}")


class App(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True, str_strip_whitespace=True)
    name: str = ""
    branch: str = ""
    url: str = ""
    repo_url: str = ""
    frappe_app: bool = True

    @property
    def folder(self) -> str:
        if not self.url:
            return self.name
        path = urlsplit(self.url).path if "://" in self.url else self.url.rsplit(":", 1)[-1]
        return Path(path).name.removesuffix(".git")

    @model_validator(mode="after")
    def validate_repo(self) -> "App":
        self.url = self.url or self.repo_url
        if not re.fullmatch(r"[\w][\w.-]*", self.folder):
            raise ValueError("Provide an app name or a repository URL with a valid folder name")
        if self.branch.startswith("-") or self.url.startswith("-"):
            raise ValueError("Invalid branch or repository URL")
        if self.folder in CORE[:2]:
            check_version(self.branch)
        return self


class Site(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    site_name: str = Field(pattern=r"^[\w][\w.-]*$")
    apps: list[App] = Field(default_factory=list)
    setup: dict = Field(default_factory=dict, repr=False)

    @model_validator(mode="after")
    def validate_refs(self) -> "Site":
        for app in self.apps:
            if app.name != app.folder or not app.branch:
                raise ValueError("Site apps need a name and a branch or tag")
        return self


def catalog(path: Path = CATALOG) -> list[App]:
    data = json.loads(path.read_text())
    rows = data["apps"] if isinstance(data, dict) and "apps" in data else data
    return TypeAdapter(list[App], config=ConfigDict(hide_input_in_errors=True)).validate_python(rows)


def profile(name: str) -> Site:
    for path in (Path(name), PROFILES / name, PROFILES / f"{name}.json"):
        if path.is_file():
            return Site.model_validate_json(path.read_text())
    raise ValueError(f"Site profile not found: {name}")


def profiles() -> dict[str, Site]:
    result = {}
    for path in sorted(PROFILES.glob("*.json")):
        try:
            result[path.stem] = profile(str(path))
        except ValueError as exc:
            if f"incompatible with {BRANCH}" not in str(exc):
                raise ValueError(f"{path.name}: {exc}") from exc
    return result
