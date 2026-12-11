"""Build the draft release body for ZTE-Home-Router.

This repository intentionally keeps no CHANGELOG (the release page is the only
place version notes live), so the Chinese section is a placeholder for the
reviewer to fill in. The English section is grouped from conventional-commit
prefixes, which means the reviewer never has to reorder English bullets by hand
and never has to invent English wording for a change somebody else wrote.

If a CHANGELOG.md is ever added, its section for this version is used for the
Chinese part automatically.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

VERSION = os.environ["VERSION"]
BASE_TAG = os.environ.get("BASE_TAG") or "v0.0.0"
CHANGELOG = Path("CHANGELOG.md")

PLACEHOLDER = "<!-- 请在此按分组写本版中文说明，写完删掉本行 -->"

# commit prefix -> which English heading it lands under
PREFIXES = {
    "feat": "feat",
    "fix": "fix",
    "chore": "chore",
    "docs": "chore",
    "ci": "chore",
    "test": "chore",
    "refactor": "refactor",
    "perf": "refactor",
}


def commits() -> list[str]:
    """Commit subjects since BASE_TAG, or the recent history on a first release."""
    command = ["git", "log", "--no-merges", "--pretty=format:%s"]
    known = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", BASE_TAG],
        capture_output=True,
        text=True,
        check=False,
    )
    if known.returncode == 0:
        command.append(f"{BASE_TAG}..HEAD")
    else:
        command.extend(["-n", "30", "HEAD"])
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def changelog_section() -> str:
    """Return the CHANGELOG entry for VERSION, or "" when there is none."""
    if not CHANGELOG.exists():
        return ""
    match = re.search(
        rf"^##\s+{re.escape(VERSION)}\b[^\n]*\n(.*?)(?=^##\s|\Z)",
        CHANGELOG.read_text(encoding="utf-8"),
        flags=re.MULTILINE | re.DOTALL,
    )
    return match.group(1).strip() if match else ""


def split_prefix(subject: str) -> tuple[str, str]:
    """'fix(api): text' -> ('fix', 'text'); no known prefix -> ('', subject)."""
    match = re.match(r"^([A-Za-z]+)(?:\([^)]*\))?!?:\s+(.+)$", subject)
    if not match:
        return "", subject
    return match.group(1).lower(), match.group(2).strip()


subjects = commits()
buckets: dict[str, list[str]] = {"feat": [], "fix": [], "chore": [], "refactor": []}
ungrouped: list[str] = []

for subject in subjects:
    prefix, text = split_prefix(subject)
    bucket = PREFIXES.get(prefix)
    if bucket:
        buckets[bucket].append(text)
    else:
        ungrouped.append(subject)

zh = changelog_section()

lines = [
    "<!-- 发布前请整理：中文段在前、English 段在后，按 Features / Bug Fixes / Chores / Improvements 分组。",
    "     正文只写本版实际改动，不要写安装步骤与免责声明。 -->",
    "",
    "## 中文",
    "",
]
lines.extend(zh.splitlines() if zh else [PLACEHOLDER])
lines.extend(
    [
        "",
        "## English",
        "",
        f"ZTE router integration for Home Assistant, version {VERSION}.",
        "",
    ]
)

sections = (
    ("Features", buckets["feat"]),
    ("Bug Fixes", buckets["fix"]),
    ("Chores", buckets["chore"]),
    ("Improvements", buckets["refactor"] + ungrouped),
)

written = False
for heading, items in sections:
    if not items:
        continue
    written = True
    lines.append(f"### {heading}")
    lines.append("")
    lines.extend(f"- {item}" for item in items)
    lines.append("")

if not written:
    lines.extend(["See the Chinese notes above.", ""])

Path("release_notes.md").write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
