"""What `checkout-runs-pinned-python.toml` measures: the Python a checkout really runs.

Standard library only: the health run starts it under the machine's Python.
"""

import re
import subprocess
import sys
import tomllib
from pathlib import Path

VERSION = re.compile(r"^Python (\d+\.\d+)", re.M)


def pinned(root: Path) -> str:
    manifest = tomllib.loads((root / ".devkit.toml").read_text(encoding="utf-8"))
    return manifest["python"]["version"]


def commands(root: Path) -> list[list[str]]:
    """The checkout's own interpreter, and what `uv run` picks. `--no-sync`: a
    measurement must not rebuild the `.venv` it measures."""
    return [
        [str(root / ".venv" / "Scripts" / "python.exe"), "--version"],
        ["uv", "run", "--frozen", "--no-sync", "python", "--version"],
    ]


def version_of(command: list[str], root: Path) -> str:
    """The `major.minor` `command` prints, or "" when it cannot be run."""
    try:
        done = subprocess.run(command, cwd=root, capture_output=True, text=True, check=False)
    except OSError:
        return ""
    found = VERSION.search(done.stdout)
    return found[1] if found else ""


def report(pin: str, versions: list[str]) -> list[str]:
    read = [version for version in versions if version]
    return [
        f"pinned: {pin}; running: {', '.join(read) or 'none'}",
        f"interpreters_read = {len(read)}",
        f"off_the_pin = {sum(version != pin for version in read)}",
    ]


if __name__ == "__main__":
    checkout = Path(sys.argv[1])
    print(
        "\n".join(report(pinned(checkout), [version_of(c, checkout) for c in commands(checkout)]))
    )
