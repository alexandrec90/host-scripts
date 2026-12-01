"""The PR gate's dotenv-linter install survives a transient answer from GitHub.

Run 46548005010 went red on `install.sh` from `master`, whose single bare `curl` of
`releases/latest` got an HTTP 618 back. The step now fetches a pinned release asset with
retries, the same lines devkit's `sync-devkit.DOTENV_INSTALL` writes on `--pull`.
"""

from pathlib import Path

GATE = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "pr-gate.yml"


def install_step() -> str:
    """The `run:` block of the gate's `Install dotenv-linter` step."""
    text = GATE.read_text(encoding="utf-8")
    start = text.index("- name: Install dotenv-linter")
    end = text.index("- name:", start + 1)
    # From `run:` on: the step's comment names the old installer it replaced.
    step = text[start:end]
    return step[step.index("run: |") :]


def test_install_does_not_pipe_the_master_installer() -> None:
    step = install_step()
    assert "install.sh" not in step
    assert "releases/latest" not in step


def test_install_fetches_a_pinned_release_with_retries() -> None:
    step = install_step()
    assert "--retry 5 --retry-all-errors" in step
    assert "/releases/download/v4.0.0/dotenv-linter-linux-x86_64.tar.gz" in step


def test_install_still_fails_loudly() -> None:
    assert "|| true" not in install_step()


def test_retired_devkit_templates_are_gone() -> None:
    root = GATE.parents[2]
    for retired in ("scripts/notify.py", "scripts/notify-wrap.py", ".vscode/tasks.json"):
        assert not (root / retired).exists(), retired
