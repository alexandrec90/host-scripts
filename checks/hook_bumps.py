"""What `hook-bumps-grouped.toml` measures: how Dependabot's pre-commit PRs were grouped.

Standard library only: the health run starts it under the machine's Python.
"""

import json
import re
import subprocess
import sys

REPO = "alexandrec90/host-scripts"
# The ungrouped bump that showed the defect. Only later PRs say anything about the fix.
LAST_BEFORE_FIX = 82
BRANCH = "dependabot/pre_commit/"
ON_ITS_OWN = "/pre-commit-hooks"

# "Updates `<hook>` from v1.2.3 to 1.3.0" for each hook of a grouped PR, and
# "Bumps [<hook>](<url>) from v1.2.3 to 1.3.0." for a PR of one.
BUMP = re.compile(
    r"^(?:Updates `(?P<grouped>[^`]+)`|Bumps \[(?P<alone>[^\]]+)\]\([^)]*\))"
    r" from v?(?P<old>\d+)\S* to v?(?P<new>\d+)",
    re.M,
)


def report(prs: list[dict]) -> list[str]:
    minor = ungrouped = grouped_majors = 0
    for pr in prs:
        if pr["number"] <= LAST_BEFORE_FIX or not pr["headRefName"].startswith(BRANCH):
            continue
        for bump in BUMP.finditer(pr["body"]):
            if (bump["grouped"] or bump["alone"]).endswith(ON_ITS_OWN):
                continue
            if bump["old"] != bump["new"]:
                grouped_majors += bump["grouped"] is not None
                continue
            minor += 1
            ungrouped += bump["grouped"] is None
    return [
        f"minor_or_patch_bumps = {minor}",
        f"ungrouped_minor_or_patch = {ungrouped}",
        f"grouped_majors = {grouped_majors}",
    ]


def pull_requests() -> list[dict]:
    command = ["gh", "pr", "list", "-R", REPO, "--state", "all", "--limit", "200"]
    command += ["--author", "app/dependabot", "--json", "number,headRefName,body"]
    done = subprocess.run(command, capture_output=True, encoding="utf-8", check=False)
    if done.returncode != 0:
        sys.exit(f"gh could not list the PRs: {done.stderr.strip()}")
    return json.loads(done.stdout)


if __name__ == "__main__":
    print("\n".join(report(pull_requests())))
