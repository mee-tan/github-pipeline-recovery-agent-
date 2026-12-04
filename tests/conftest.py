"""Shared test fixtures."""

import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

OPS = """# Subtraction of two numbers
def subtract(a: float, b: float) -> float:
    return b - a
"""

TEST_OPS = """from calculator.ops import subtract


def test_subtract():
    assert subtract(5, 3) == 2
"""

FIXED_OPS = OPS.replace("return b - a", "return a - b")


@dataclass(frozen=True)
class LocalRepo:
    url: str    # a local path works as a git clone URL
    sha: str    # the commit with the bug


def _git(path: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.email=test@example.com", "-c", "user.name=test", *args],
        cwd=path, capture_output=True, text=True, check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def demo_repo(tmp_path: Path) -> LocalRepo:
    """A tiny copy of the demo project, with the logic bug, as a local git repository."""
    repo = tmp_path / "origin"
    (repo / "src" / "calculator").mkdir(parents=True)
    (repo / "tests").mkdir()
    (repo / "src" / "calculator" / "__init__.py").write_text("")
    (repo / "src" / "calculator" / "ops.py").write_text(OPS)
    (repo / "tests" / "test_ops.py").write_text(TEST_OPS)
    _git(repo, "init", "--quiet", "--initial-branch=main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "--quiet", "-m", "demo with a bug")
    return LocalRepo(url=str(repo), sha=_git(repo, "rev-parse", "HEAD"))


def fix_patch() -> str:
    return (
        "diff --git a/src/calculator/ops.py b/src/calculator/ops.py\n"
        "--- a/src/calculator/ops.py\n"
        "+++ b/src/calculator/ops.py\n"
        "@@ -1,3 +1,3 @@\n"
        " # Subtraction of two numbers\n"
        " def subtract(a: float, b: float) -> float:\n"
        "-    return b - a\n"
        "+    return a - b\n"
    )
