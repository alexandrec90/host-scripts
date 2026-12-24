"""The pre-commit group in `.github/dependabot.yml` can match the hooks pinned here."""

import re
from fnmatch import fnmatchcase
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def pre_commit_entry() -> str:
    text = (ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8")
    entries = re.split(r"^  - package-ecosystem: ", text, flags=re.M)
    entry = next(e for e in entries if e.startswith("pre-commit\n"))
    return "\n".join(line for line in entry.splitlines() if not line.lstrip().startswith("#"))


def listed(entry: str, key: str) -> list[str]:
    """The strings under `key:` in the entry's group."""
    block = re.search(rf"^ +{key}:\n((?: +- .*\n?)+)", entry, re.M)
    return re.findall(r'- "([^"]+)"', block[1]) if block else []


def hooks() -> dict[str, str]:
    """Each hook repository Dependabot updates here, and its rev."""
    config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    found = re.findall(r"^  - repo: (https\S+)\n    rev: (\S+)", config, re.M)
    return {repo: rev for repo, rev in found if "devkit" not in repo}


def test_the_group_does_not_judge_versions_dependabot_cannot_read() -> None:
    """Dependabot's `pre_commit` version class refuses a leading `v`, and an `update-types`
    group leaves out every version it refuses: with all four revs spelled `v1.2.3`, the
    group matched nothing and #82, a minor bump, came on its own."""
    assert any(rev.startswith("v") for rev in hooks().values())
    assert "update-types" not in pre_commit_entry()


def test_every_hook_is_grouped() -> None:
    """A hook left out by name opens its minor and patch bumps alone, whatever its majors do."""
    entry = pre_commit_entry()
    grouped = {
        repo
        for repo in hooks()
        if any(fnmatchcase(repo, p) for p in listed(entry, "patterns"))
        and not any(fnmatchcase(repo, p) for p in listed(entry, "exclude-patterns"))
    }
    assert hooks()
    assert set(hooks()) - grouped == set()
