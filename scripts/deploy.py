#!/usr/bin/env python3
"""Rebuild this PC's checkout's `.venv` when `[python] version` in `.devkit.toml` has moved.

A pin that moves changes nothing already installed. `uv run` keeps any `.venv` that
satisfies `requires-python`, which is only a floor, and devkit's local job provisions a
checkout that has no `.venv` but never one whose `.venv` is on the old Python. So the
checkout stayed on 3.12 after the pin moved to 3.14 (#81), and its end-to-end tier passed.

devkit runs this once per tip of the default branch, before the local end-to-end tier, in
a detached tree at that tip and under the machine's Python (`.claude/rules/local-e2e.md`).
`scripts/e2e.py` cannot do it: the job starts that one from the `.venv` itself, and Windows
will not delete a running interpreter.

**It leaves a `.venv` that a tool is running from alone** (`in_use`), and the run is red so
that it is tried again. Windows does let a directory be renamed under a running
interpreter, which would then import the new Python's packages. Otherwise the old `.venv`
is moved aside in one rename, and moved back if uv fails.

The same script as d2r-tools', which had the same gap. Stdlib only: the caller is the
machine's Python.

Usage:
    python scripts/deploy.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ARTIFACT = REPO_ROOT / "logs" / "deploy.log"
# Ignored by git, so the checkout stays clean if some of the old `.venv` cannot be deleted.
ASIDE = Path("logs") / "replaced-venv"

# A console program started by a window-less parent opens a console on Windows.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

Runner = Callable[..., subprocess.CompletedProcess[str]]


def pinned_python(root: Path) -> str:
    """`[python] version` in `root`'s `.devkit.toml`."""
    manifest = tomllib.loads((root / ".devkit.toml").read_text(encoding="utf-8"))
    return str(manifest["python"]["version"])


def venv_python(checkout: Path) -> str:
    """The `major.minor` that `checkout`'s `.venv` was built on; "" when it has none."""
    try:
        config = (checkout / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        return ""
    found = re.search(r"^version(?:_info)?\s*=\s*(\d+\.\d+)", config, flags=re.M)
    return found[1] if found else ""


def main_checkout(tree: Path, runner: Runner = subprocess.run) -> Path:
    """The checkout `tree` is a worktree of, or `tree` itself when it is that checkout."""
    done = runner(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=tree,
        capture_output=True,
        encoding="utf-8",
        check=True,
        creationflags=NO_WINDOW,
    )
    return Path(done.stdout.strip()).parent


def sync_argv(pin: str) -> list[str]:
    """The install, on `pin`. `--frozen`, so it cannot edit the checkout's `uv.lock`."""
    return ["uv", "sync", "--frozen", "--all-extras", "--all-groups", "--python", pin]


def in_use(venv: Path) -> bool:
    """Whether an interpreter of `venv` is running: Windows refuses to open a running
    program for writing. The tools' own launchers start this interpreter, so it stands for
    them too. Nothing is written."""
    for python in venv.glob("Scripts/python*.exe"):
        try:
            with python.open("r+b"):
                pass
        except OSError:
            return True
    return False


def rebuild(checkout: Path, pin: str, runner: Runner = subprocess.run) -> str:
    """ "" once `checkout`'s `.venv` is rebuilt on `pin`; else why not, the old one kept."""
    venv, aside = checkout / ".venv", checkout / ASIDE
    if in_use(venv):
        return f"a program is running from {venv}"
    aside.parent.mkdir(exist_ok=True)
    shutil.rmtree(aside, ignore_errors=True)
    try:
        venv.rename(aside)
    except OSError as error:
        return f"could not move {venv} aside: {error}"
    try:
        done = runner(
            sync_argv(pin),
            cwd=checkout,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            creationflags=NO_WINDOW,
        )
        why = "" if done.returncode == 0 else f"uv sync exited {done.returncode}: {done.stderr}"
    except OSError as error:
        why = f"uv could not start: {error}"
    if why:
        shutil.rmtree(venv, ignore_errors=True)
        aside.rename(venv)
        return why
    shutil.rmtree(aside, ignore_errors=True)
    return ""


def deploy(checkout: Path, pin: str, runner: Runner = subprocess.run) -> tuple[int, str]:
    """`(exit code, what to say)` for bringing `checkout`'s `.venv` to `pin`."""
    running = venv_python(checkout)
    if not running:
        return 0, "deploy: the checkout has no .venv; the local job builds it on the pin"
    if running == pin:
        return 0, f"deploy: .venv already runs Python {pin}"
    why = rebuild(checkout, pin, runner)
    if why:
        return 1, f"FAILED deploy::venv-python - .venv stays on {running}, not {pin}: {why}"
    return 0, f"deploy: rebuilt .venv on Python {pin}, from {running}"


def main() -> int:
    code, said = deploy(main_checkout(REPO_ROOT), pinned_python(REPO_ROOT))
    ARTIFACT.parent.mkdir(exist_ok=True)
    ARTIFACT.write_text(said + "\n", encoding="utf-8")
    # ASCII, so a cp1252 console cannot die printing what uv said.
    print(said.encode("ascii", "backslashreplace").decode("ascii"))
    if code:
        print(f"deploy: details in {ARTIFACT}")
    return code


if __name__ == "__main__":
    sys.exit(main())
