"""Tests for app/policy/patch_policy.py (Stage G)."""

import pytest

from app.policy.patch_policy import check_patch, summarize
from tests.conftest import fix_patch


def patch_for(path: str, body: str = "-    return b - a\n+    return a - b\n") -> str:
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n{body}"


def test_a_small_source_fix_is_allowed():
    assert check_patch(fix_patch()) == []


def test_summary_counts_files_and_lines():
    summary = summarize(fix_patch())
    assert summary.files == ("src/calculator/ops.py",)
    assert (summary.added, summary.removed) == (1, 1)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("tests/test_ops.py", "edits a test file"),
        ("src/test_helpers.py", "edits a test file"),
        (".github/workflows/ci.yml", "touches a protected path"),
        ("pyproject.toml", "touches a protected path"),
        (".env", "touches a protected path"),
        ("config/secrets.py", "touches a protected path"),
        ("src/../../etc/passwd", "unsafe path"),
    ],
)
def test_forbidden_paths_are_refused(path, expected):
    violations = check_patch(patch_for(path))
    assert any(expected in v for v in violations), violations


def test_too_many_files_is_refused():
    big = "".join(patch_for(f"src/m{i}.py") for i in range(4))
    assert any("files (limit 3)" in v for v in check_patch(big))


def test_too_many_lines_is_refused():
    body = "".join(f"+x{i} = {i}\n" for i in range(41))
    assert any("lines (limit 40)" in v for v in check_patch(patch_for("src/a.py", body)))


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ("new file mode 120000\n", "symbolic link"),
        ("deleted file mode 100644\n", "deletes a file"),
        ("old mode 100644\nnew mode 100755\n", "permissions"),
        ("GIT binary patch\nliteral 3\n", "binary"),
    ],
)
def test_dangerous_kinds_of_change_are_refused(extra, expected):
    diff = "diff --git a/src/a.py b/src/a.py\n" + extra
    assert any(expected in v for v in check_patch(diff))


def test_an_empty_patch_is_refused():
    assert check_patch("") == ["the patch changes no files"]
