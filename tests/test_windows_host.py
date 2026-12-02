"""The scheduled scripts against a real Windows host: the local end-to-end tier.

Marked `local`: `addopts` deselects them everywhere but `scripts/e2e.py`, which devkit's
`devkit-local-e2e` job runs on the PC `devkit.localE2e` assigns. CI parses the scripts
with Linux `pwsh` (`test_windows_scripts.py`), which is not what the scheduled tasks run:
they start `powershell.exe`, Windows PowerShell 5.1, and call cmdlets -- the
`NetTCPIP`, `Storage` and `NetAdapter` modules -- that no Linux shell has. A script
using PowerShell 7 syntax, or a cmdlet this Windows lacks, passes CI and fails here,
which is where it would fail at its next fire.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = sorted((ROOT / "windows").glob("*.ps1"))

# Every parse error, and every command the script calls that neither it defines nor this
# host resolves. A call through a variable (`& $exe`) has no name to check and is left out.
CHECK = (
    "$errors = $null; "
    "$ast = [System.Management.Automation.Language.Parser]::ParseFile("
    "$env:SCRIPT_TO_CHECK, [ref]$null, [ref]$errors); "
    "$found = @($errors | ForEach-Object { 'PARSE ' + $_.Message }); "
    "$defined = @($ast.FindAll({ param($n) "
    "$n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true)"
    " | ForEach-Object { $_.Name }); "
    "$found += @($ast.FindAll({ param($n) "
    "$n -is [System.Management.Automation.Language.CommandAst] }, $true)"
    " | ForEach-Object { $_.GetCommandName() }"
    " | Where-Object { $_ -and $defined -notcontains $_ } | Sort-Object -Unique"
    " | Where-Object { -not (Get-Command $_ -ErrorAction SilentlyContinue) }"
    " | ForEach-Object { 'MISSING ' + $_ }); "
    "$found; exit $found.Count"
)


def windows_powershell() -> str:
    """`powershell.exe`, the shell each scheduled task starts; a failure naming it if absent."""
    found = shutil.which("powershell.exe") or shutil.which("powershell")
    if not found:
        pytest.fail("no powershell.exe on PATH: this tier runs on the Windows PC it schedules")
    return found


@pytest.mark.local
@pytest.mark.parametrize("script", SCRIPTS, ids=lambda p: p.name)
def test_each_script_runs_on_windows_powershell(script):
    # The path goes by environment: `-Command` joins any further argument onto the
    # command text, where a path is a parse error of its own.
    done = subprocess.run(  # noqa: S603 - a fixed command over this repo's own files
        [windows_powershell(), "-NoProfile", "-NonInteractive", "-Command", CHECK],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**os.environ, "SCRIPT_TO_CHECK": str(script)},
    )
    assert done.returncode == 0, done.stdout + done.stderr
