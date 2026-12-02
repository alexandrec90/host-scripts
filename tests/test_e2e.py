"""`scripts/e2e.py`, the local end-to-end tier's entry point, held to its contract.

`.claude/rules/local-e2e.md` states it: exit 0 green, anything else red, each failure a
`FAILED <id>` line, a run that executed nothing red, a skip red under the scheduler.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def e2e():
    spec = importlib.util.spec_from_file_location("host_e2e", ROOT / "scripts" / "e2e.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["host_e2e"] = module  # before exec: @dataclass looks the module up by name
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop("host_e2e", None)


def test_the_verdict_keeps_the_contract(e2e):
    passed = e2e.Case("tests/test_a.py::test_x", e2e.PASSED)
    failed = e2e.Case("tests/test_a.py::test_y", e2e.FAILED, "boom\nmore")
    skipped = e2e.Case("tests/test_a.py::test_z", e2e.SKIPPED, "no host")
    assert e2e.verdict(0, [passed], strict=True) == (0, [])
    assert e2e.verdict(1, [failed], strict=False) == (1, ["FAILED tests/test_a.py::test_y - boom"])
    assert e2e.verdict(0, [], strict=False)[0] != 0, "a run that executed nothing is red"
    assert e2e.verdict(0, [passed, skipped], strict=True)[0] != 0, "a scheduled skip is red"
    assert e2e.verdict(0, [passed, skipped], strict=False)[0] == 0


def test_a_skip_without_a_reason_still_names_itself(e2e):
    skipped = e2e.Case("tests/test_a.py::test_z", e2e.SKIPPED, "")
    _, lines = e2e.verdict(0, [e2e.Case("t.py::a", e2e.PASSED), skipped], strict=True)
    assert lines[0] == "FAILED tests/test_a.py::test_z - skipped: no reason given"


def test_ids_read_as_pytest_prints_them(e2e):
    assert e2e.pytest_id("tests.test_a.TestB", "test_c") == "tests/test_a.py::TestB::test_c"
    assert e2e.pytest_id("tests.test_a", "test_c[x.ps1]") == "tests/test_a.py::test_c[x.ps1]"
    assert e2e.pytest_id("", "tests.test_broken") == "tests.test_broken", "a collection error"


def test_the_argv_selects_the_local_marker(e2e, tmp_path):
    argv = e2e.pytest_argv(tmp_path / "r.xml")
    assert argv[:3] == ["uv", "run", "--frozen"]
    to_pytest = argv[argv.index("pytest") + 1 :]
    assert to_pytest[0] == "tests"
    assert to_pytest[to_pytest.index("-m") + 1] == "local"
    assert e2e.split_args([]) == ("local", [])
    assert e2e.split_args(["--ci", "tests/t.py"]) == ("ci_e2e", ["tests/t.py"])


def test_a_tree_without_a_venv_lets_uv_build_one(e2e, tmp_path):
    session = {e2e.NO_SYNC: "1", "KEPT": "x"}
    assert e2e.run_env(session, tmp_path) == {"KEPT": "x", "PYTHONUTF8": "1"}
    (tmp_path / ".venv").mkdir()
    assert e2e.run_env(session, tmp_path)[e2e.NO_SYNC] == "1"


JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest">
<testcase classname="tests.test_windows_host" name="test_ok[a.ps1]" time="0.1"/>
<testcase classname="tests.test_windows_host" name="test_bad[b.ps1]" time="0.1">
<failure message="MISSING Get-NetTCPConnection">trace</failure></testcase>
<testcase classname="tests.test_windows_host" name="test_off" time="0">
<skipped message="no host"/></testcase>
</testsuite></testsuites>
"""


def test_cases_are_read_off_the_junit_report(e2e, tmp_path):
    report = tmp_path / "r.xml"
    report.write_text(JUNIT, encoding="utf-8")
    assert e2e.cases(report) == [
        e2e.Case("tests/test_windows_host.py::test_ok[a.ps1]", e2e.PASSED),
        e2e.Case(
            "tests/test_windows_host.py::test_bad[b.ps1]",
            e2e.FAILED,
            "MISSING Get-NetTCPConnection",
        ),
        e2e.Case("tests/test_windows_host.py::test_off", e2e.SKIPPED, "no host"),
    ]
    assert e2e.cases(tmp_path / "absent.xml") == [], "unreadable is an empty run"


def test_main_prints_each_failure_and_returns_red(e2e, tmp_path, monkeypatch, capsys):
    report = tmp_path / "logs" / "e2e-junit.xml"
    monkeypatch.setattr(e2e, "REPORT", report)
    monkeypatch.setattr(e2e, "REPO_ROOT", tmp_path)
    seen = {}

    def runner(argv, **kwargs):
        seen["argv"], seen["env"] = argv, kwargs["env"]
        report.write_text(JUNIT, encoding="utf-8")
        return subprocess.CompletedProcess(argv, 1, "pytest out\n", "")

    code = e2e.main([], runner=runner, env={e2e.ENV_FLAG: "1"})
    out = capsys.readouterr().out
    assert code == 1
    assert "FAILED tests/test_windows_host.py::test_bad[b.ps1] - MISSING" in out
    assert "FAILED tests/test_windows_host.py::test_off - skipped: no host" in out
    assert "e2e: report in logs/e2e-junit.xml" in out
    assert seen["env"]["PYTHONUTF8"] == "1"


def test_main_with_nothing_run_is_red(e2e, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(e2e, "REPORT", tmp_path / "logs" / "e2e-junit.xml")
    monkeypatch.setattr(e2e, "REPO_ROOT", tmp_path)

    def runner(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 5, "no tests ran\n", "")

    assert e2e.main([], runner=runner, env={}) == 5
    assert "no local test executed" in capsys.readouterr().out
