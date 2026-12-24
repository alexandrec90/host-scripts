"""The scripts the acceptance checks measure with (`checks/*.py`)."""

import importlib.util
import sys
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

CHECKS = Path(__file__).resolve().parents[1] / "checks"


def load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"checks_{name}", CHECKS / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checkout_python = load("checkout_python")
hook_bumps = load("hook_bumps")

GROUP = "dependabot/pre_commit/minor-and-patch-7560f85708"
ALONE = "dependabot/pre_commit/https-/github.com/astral-sh/ruff-pre-commit-0.17.8"
RUFF = "https://github.com/astral-sh/ruff-pre-commit"
HOOKS = "https://github.com/pre-commit/pre-commit-hooks"


def pr(branch: str, body: str, number: int = 90) -> dict:
    return {"number": number, "headRefName": branch, "body": body}


@pytest.mark.parametrize(
    ("prs", "counts"),
    [
        ([], (0, 0, 0)),
        # #82's own words, under a later number.
        ([pr(ALONE, f"Bumps [{RUFF}]({RUFF}) from v0.16.0 to 0.17.8.\n")], (1, 1, 0)),
        ([pr(ALONE, f"Bumps [{RUFF}]({RUFF}) from v0.16.0 to 0.17.8.\n", 82)], (0, 0, 0)),
        (
            [
                pr(
                    GROUP,
                    "Bumps the minor-and-patch group with 2 updates.\n\n"
                    f"Updates `{RUFF}` from v0.17.8 to 0.18.0\n"
                    "Updates `https://github.com/rhysd/actionlint` from v1.7.12 to 1.7.13\n",
                )
            ],
            (2, 0, 0),
        ),
        ([pr(GROUP, f"Updates `{RUFF}` from v0.18.0 to 1.0.0\n")], (0, 0, 1)),
        ([pr(ALONE, f"Bumps [{RUFF}]({RUFF}) from v0.18.0 to 1.0.0.\n")], (0, 0, 0)),
        # No hook is exempt: `pre-commit-hooks` once was, so its lone minor went uncounted.
        ([pr(ALONE, f"Bumps [{HOOKS}]({HOOKS}) from v6.0.0 to 6.1.0.\n")], (1, 1, 0)),
        ([pr(GROUP, f"Updates `{HOOKS}` from v6.0.0 to 6.1.0\n")], (1, 0, 0)),
        ([pr(GROUP, f"Updates `{HOOKS}` from v6.0.0 to 7.0.0\n")], (0, 0, 1)),
        ([pr(ALONE, f"Bumps [{HOOKS}]({HOOKS}) from v6.0.0 to 7.0.0.\n")], (0, 0, 0)),
        ([pr("dependabot/uv/ruff-1", "Bumps [ruff](x) from 0.17.7 to 0.17.8.\n")], (0, 0, 0)),
    ],
)
def test_hook_bumps_are_counted_by_how_they_were_grouped(prs, counts) -> None:
    assert hook_bumps.report(prs) == [
        f"minor_or_patch_bumps = {counts[0]}",
        f"ungrouped_minor_or_patch = {counts[1]}",
        f"grouped_majors = {counts[2]}",
    ]


def test_the_hook_check_bounds_every_reading_but_a_major_in_the_group() -> None:
    """Dependabot cannot tell a hook's major from its minor, so no setting keeps one out."""
    text = (CHECKS / "hook-bumps-grouped.toml").read_text(encoding="utf-8")
    measures = set(tomllib.loads(text)["measure"])
    readings = {line.partition(" = ")[0] for line in hook_bumps.report([])}
    assert readings - measures == {"grouped_majors"}
    assert measures <= readings


def test_an_interpreter_off_the_pin_is_counted() -> None:
    assert checkout_python.report("3.14", ["3.12", "3.14"])[1:] == [
        "interpreters_read = 2",
        "off_the_pin = 1",
    ]


def test_an_interpreter_that_cannot_be_read_is_not_a_pass() -> None:
    assert checkout_python.report("3.14", ["", "3.14"])[1] == "interpreters_read = 1"
    assert checkout_python.version_of(["no-such-program-here"], CHECKS) == ""


def test_a_version_is_read_from_the_interpreter_itself() -> None:
    running = f"{sys.version_info.major}.{sys.version_info.minor}"
    assert checkout_python.version_of([sys.executable, "--version"], CHECKS) == running
