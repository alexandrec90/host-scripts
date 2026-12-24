"""Every place that pins this project's Python names the version `.devkit.toml` does.

A move that misses one leaves CI testing one interpreter and a session another, with
nothing red to say so.
"""

import re
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def toml(name: str) -> dict:
    return tomllib.loads((ROOT / name).read_text(encoding="utf-8"))


PIN = toml(".devkit.toml")["python"]["version"]


def test_workflows_install_the_pinned_python() -> None:
    pins = {
        path.name: re.findall(
            r"^\s*python-version:\s*[\"']([\d.]+)[\"']", path.read_text(encoding="utf-8"), re.M
        )
        for path in (ROOT / ".github" / "workflows").glob("*.yml")
    }
    assert pins["pr-gate.yml"] and pins["nightly.yml"]
    wrong = {name: found for name, found in pins.items() if set(found) - {PIN}}
    assert not wrong, f".devkit.toml pins {PIN}"


def test_setup_action_defaults_to_the_pinned_python() -> None:
    action = ROOT / ".github" / "actions" / "setup-python-env" / "action.yml"
    assert f'default: "{PIN}"' in action.read_text(encoding="utf-8")


def test_lint_and_type_check_target_the_pinned_python() -> None:
    assert toml("pyproject.toml")["tool"]["mypy"]["python_version"] == PIN
    assert toml("ruff.toml")["target-version"] == "py" + PIN.replace(".", "")


def test_the_quick_start_builds_on_the_pinned_python() -> None:
    """A bare `uv sync` takes any interpreter `requires-python` allows."""
    syncs = re.findall(r"^uv sync .*", (ROOT / "README.md").read_text(encoding="utf-8"), re.M)
    assert syncs
    assert all(f"--python {PIN}" in line for line in syncs), syncs


def running_python() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


OFF_THE_PIN = (
    "this .venv is not on the version .devkit.toml pins, and `uv sync` alone keeps it: "
    f"run `uv sync --all-extras --all-groups --python {PIN}` with the machine's Python"
)


def test_these_tests_run_on_the_pinned_python() -> None:
    """#81 moved every pin, and the checkout's `.venv` stayed on 3.12 with nothing red:
    `requires-python` is a floor, so uv keeps whatever interpreter it finds there."""
    assert running_python() == PIN, OFF_THE_PIN


@pytest.mark.local
def test_the_local_tier_runs_on_the_pinned_python() -> None:
    """The same for `scripts/e2e.py`, which runs in the checkout and selects `local` alone."""
    assert running_python() == PIN, OFF_THE_PIN


def test_no_python_version_file() -> None:
    """With one, `uv run` from a `.venv` on another version empties that `.venv` and then
    fails on its running `python.exe`. devkit starts `scripts/e2e.py` exactly so.
    `scripts/deploy.py` moves the checkout's `.venv` to the pin instead."""
    assert not (ROOT / ".python-version").exists()


def test_scripts_stay_formatted_for_the_vendored_floor() -> None:
    """At py314 `ruff format` rewrites `except (A, B):` to `except A, B:`, which is drift
    in a vendored script and a syntax error on the older Pythons devkit's still support."""
    assert toml("ruff.toml")["per-file-target-version"] == {"scripts/**/*.py": "py312"}
