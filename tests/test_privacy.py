"""Private campaigns must never leak into the public repo.

Loads every campaign file on this machine except the public example, and fails if its name or
client appears in any file git would commit. On a fresh clone there are no private campaigns,
so the test passes trivially.
"""

import subprocess

import pytest
import yaml

from sieve.config import CAMPAIGNS_DIR, ROOT

PUBLIC = {"example"}


def private_terms() -> set[str]:
    terms = set()
    for path in CAMPAIGNS_DIR.glob("*.yaml"):
        if path.stem in PUBLIC:
            continue
        data = yaml.safe_load(path.read_text()) or {}
        for key in ("name", "client"):
            if data.get(key):
                terms.add(str(data[key]).lower())
    return terms


def committable_files() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a git checkout")
    return [line for line in out.splitlines() if line]


def test_private_campaigns_are_gitignored():
    files = set(committable_files())
    for path in CAMPAIGNS_DIR.glob("*"):
        if path.name.split(".")[0] not in PUBLIC:
            assert f"campaigns/{path.name}" not in files, f"{path.name} would be committed"


def test_no_private_name_in_committable_files():
    terms = private_terms()
    if not terms:
        pytest.skip("no private campaigns on this machine")
    leaks = []
    for rel in committable_files():
        try:
            text = (ROOT / rel).read_text(errors="ignore").lower()
        except (IsADirectoryError, FileNotFoundError):
            continue
        leaks += [f"{rel}: {term}" for term in terms if term in text]
    assert not leaks, f"private campaign names in committable files: {leaks}"
