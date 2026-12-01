"""Repository profiles (profiles/<name>.toml)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .util import ROOT


@dataclass(frozen=True)
class Profile:
    name: str
    display_name: str
    repo_url: str
    base_ref: str
    upstream_ref: str
    license: str
    language: str
    base_image: str
    install_cmd: str
    workdir: str
    source_dirs: list[str] = field(default_factory=list)
    test_dir: str = "tests"
    protected_paths: list[str] = field(default_factory=list)
    changelog: str = "CHANGES.md"
    solution_paths: list[str] = field(default_factory=lambda: ["src"])
    categories: list[str] = field(default_factory=list)


def load_profile(name_or_path: str) -> Profile:
    path = Path(name_or_path)
    if not path.exists():
        path = ROOT / "profiles" / f"{name_or_path}.toml"
    data = tomllib.loads(path.read_text())
    return Profile(**data)
