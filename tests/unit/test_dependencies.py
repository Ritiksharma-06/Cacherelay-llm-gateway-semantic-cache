"""Check that both installation paths honor the project dependency ranges."""

import tomllib
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[2]
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def read_pins(filename: str) -> dict[str, Version]:
    pins: dict[str, Version] = {}
    for line in (ROOT / filename).read_text(encoding="utf-8").splitlines():
        entry = line.partition("#")[0].strip()
        if entry:
            name, version = entry.split("==")
            key = canonicalize_name(name)
            assert key not in pins, f"Duplicate pin for {key} in {filename}"
            pins[key] = Version(version)
    return pins


def test_runtime_lock_satisfies_project_dependencies() -> None:
    runtime = read_pins("requirements.lock")
    for requirement in map(Requirement, PROJECT["dependencies"]):
        assert runtime[canonicalize_name(requirement.name)] in requirement.specifier


def test_dev_lock_preserves_runtime_and_adds_tools() -> None:
    runtime = read_pins("requirements.lock")
    dev = read_pins("requirements-dev.lock")
    assert runtime.items() <= dev.items()
    for requirement in map(Requirement, PROJECT["optional-dependencies"]["dev"]):
        key = canonicalize_name(requirement.name)
        assert key not in runtime
        assert dev[key] in requirement.specifier
