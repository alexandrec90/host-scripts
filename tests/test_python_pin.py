"""Every place that pins this project's Python names the version `.devkit.toml` does.

A move that misses one leaves CI testing one interpreter and a session another, with
nothing red to say so.
"""

import re
import tomllib
from pathlib import Path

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


def test_scripts_stay_formatted_for_the_vendored_floor() -> None:
    """At py314 `ruff format` rewrites `except (A, B):` to `except A, B:`, which is drift
    in a vendored script and a syntax error on the older Pythons devkit's still support."""
    assert toml("ruff.toml")["per-file-target-version"] == {"scripts/**/*.py": "py312"}
