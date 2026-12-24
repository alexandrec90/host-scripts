"""`scripts/deploy.py` rebuilds the checkout's `.venv` when the Python pin moves."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "deploy.py"


def _load():
    spec = importlib.util.spec_from_file_location("deploy_under_test", SCRIPT)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


deploy = _load()


def build_venv(checkout: Path, version: str, key: str = "version_info") -> None:
    (checkout / ".venv").mkdir(parents=True)
    config = f"home = C:\\Python\nuv = 0.11.29\n{key} = {version}\n"
    (checkout / ".venv" / "pyvenv.cfg").write_text(config, encoding="utf-8")


class FakeUv:
    """Stands in for `uv sync`: builds the `.venv` it is asked for, then exits `code`."""

    def __init__(self, code: int = 0):
        self.code = code
        self.calls: list[list[str]] = []

    def __call__(self, argv, cwd, **kwargs):
        self.calls.append(argv)
        build_venv(cwd, argv[argv.index("--python") + 1])
        return subprocess.CompletedProcess(argv, self.code, "", "no such package")


def no_uv(argv, **kwargs):
    raise FileNotFoundError("uv")


def test_a_venv_behind_the_pin_is_rebuilt_on_it(tmp_path):
    build_venv(tmp_path, "3.12")
    uv = FakeUv()
    code, said = deploy.deploy(tmp_path, "3.14", uv)
    assert (code, said) == (0, "deploy: rebuilt .venv on Python 3.14, from 3.12")
    assert deploy.venv_python(tmp_path) == "3.14"
    assert not (tmp_path / deploy.ASIDE).exists()
    assert uv.calls == [deploy.sync_argv("3.14")]


@pytest.mark.parametrize("built", ["3.14", None])
def test_a_venv_on_the_pin_or_none_at_all_is_left_alone(tmp_path, built):
    if built:
        build_venv(tmp_path, built)
    uv = FakeUv()
    assert deploy.deploy(tmp_path, "3.14", uv)[0] == 0
    assert uv.calls == []


@pytest.mark.parametrize(
    ("runner", "reason"), [(FakeUv(code=2), "no such package"), (no_uv, "uv could not start")]
)
def test_a_failed_install_puts_the_old_venv_back(tmp_path, runner, reason):
    build_venv(tmp_path, "3.12")
    code, said = deploy.deploy(tmp_path, "3.14", runner)
    assert code == 1
    assert said.startswith("FAILED deploy::venv-python - ")
    assert reason in said
    assert deploy.venv_python(tmp_path) == "3.12"


def test_a_venv_in_use_is_not_touched(tmp_path, monkeypatch):
    build_venv(tmp_path, "3.12")
    monkeypatch.setattr(deploy, "in_use", lambda venv: True)
    uv = FakeUv()
    code, said = deploy.deploy(tmp_path, "3.14", uv)
    assert code == 1
    assert "a program is running from" in said
    assert uv.calls == []
    assert deploy.venv_python(tmp_path) == "3.12"


def test_a_venv_that_cannot_be_moved_is_left_as_it_was(tmp_path, monkeypatch):
    build_venv(tmp_path, "3.12")

    def refuse(self, target):
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "rename", refuse)
    uv = FakeUv()
    assert "denied" in deploy.rebuild(tmp_path, "3.14", uv)
    assert uv.calls == []
    assert deploy.venv_python(tmp_path) == "3.12"


def test_an_interpreter_that_cannot_be_opened_for_writing_is_in_use(tmp_path, monkeypatch):
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    (scripts / "python.exe").write_bytes(b"MZ")
    assert not deploy.in_use(tmp_path)
    assert (scripts / "python.exe").read_bytes() == b"MZ"

    def refuse(self, mode):
        raise PermissionError(mode)

    monkeypatch.setattr(Path, "open", refuse)
    assert deploy.in_use(tmp_path)


@pytest.mark.local
def test_windows_refuses_a_running_interpreter_for_writing():
    """What `in_use` rests on, asked of the interpreter running this test."""
    assert deploy.in_use(Path(sys.prefix))


def test_a_replaced_venv_left_by_an_earlier_run_does_not_stop_the_next(tmp_path):
    build_venv(tmp_path, "3.12")
    (tmp_path / deploy.ASIDE / "Lib").mkdir(parents=True)
    assert deploy.rebuild(tmp_path, "3.14", FakeUv()) == ""


@pytest.mark.parametrize("key", ["version_info", "version"])
def test_venv_python_reads_what_uv_and_the_stdlib_write(tmp_path, key):
    build_venv(tmp_path, "3.12.7", key)
    assert deploy.venv_python(tmp_path) == "3.12"


def test_the_pin_is_devkit_tomls(tmp_path):
    (tmp_path / ".devkit.toml").write_text('[python]\nversion = "3.15"\n', encoding="utf-8")
    assert deploy.pinned_python(tmp_path) == "3.15"


def test_the_checkout_is_the_one_the_tree_hangs_off(tmp_path):
    """The job runs this in a detached tree, whose own `.venv` is not the one to fix."""

    def git(argv, cwd, **kwargs):
        return subprocess.CompletedProcess(argv, 0, f"{tmp_path.as_posix()}/.git\n", "")

    assert deploy.main_checkout(tmp_path / ".claude" / "worktrees" / "deploy-1", git) == tmp_path


def test_the_install_cannot_edit_the_lockfile():
    assert "--frozen" in deploy.sync_argv("3.14")


@pytest.mark.parametrize("code", [0, 1])
def test_main_leaves_what_it_said_in_the_artifact(tmp_path, monkeypatch, capsys, code):
    artifact = tmp_path / "logs" / "deploy.log"
    monkeypatch.setattr(deploy, "ARTIFACT", artifact)
    monkeypatch.setattr(deploy, "main_checkout", lambda tree: tmp_path)
    monkeypatch.setattr(deploy, "deploy", lambda checkout, pin: (code, "what uv said"))
    assert deploy.main() == code
    assert artifact.read_text(encoding="utf-8") == "what uv said\n"
    assert ("details in" in capsys.readouterr().out) == bool(code)
