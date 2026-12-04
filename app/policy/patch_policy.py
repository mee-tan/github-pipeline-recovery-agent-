"""Patch policy (Stage G): every check a patch must pass BEFORE anything runs it.

The model can propose anything. Application code, not the model, decides what is
allowed. A patch with any violation is refused and the recovery ends in a report.
"""

import re
from dataclasses import dataclass

from app.policy.config import MAX_PATCH_FILES, MAX_PATCH_LINES, PROTECTED_PATHS, TEST_PATHS

DIFF_HEADER = re.compile(r"^diff --git a/(\S+) b/(\S+)$", re.MULTILINE)


@dataclass(frozen=True)
class PatchSummary:
    files: tuple[str, ...]
    added: int
    removed: int


def summarize(diff: str) -> PatchSummary:
    files: list[str] = []
    for old, new in DIFF_HEADER.findall(diff):
        for path in (old, new):
            if path not in files:
                files.append(path)
    added = sum(
        1 for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")
    )
    removed = sum(
        1 for line in diff.splitlines() if line.startswith("-") and not line.startswith("---")
    )
    return PatchSummary(tuple(files), added, removed)


def check_patch(diff: str) -> list[str]:
    """Return every rule the patch breaks. An empty list means it may be validated."""
    summary = summarize(diff)
    violations: list[str] = []
    if not summary.files:
        violations.append("the patch changes no files")
    if len(summary.files) > MAX_PATCH_FILES:
        violations.append(f"changes {len(summary.files)} files (limit {MAX_PATCH_FILES})")
    if summary.added + summary.removed > MAX_PATCH_LINES:
        violations.append(
            f"changes {summary.added + summary.removed} lines (limit {MAX_PATCH_LINES})"
        )
    for path in summary.files:
        name = path.rsplit("/", 1)[-1]
        if path.startswith("/") or ".." in path.split("/"):
            violations.append(f"unsafe path: {path}")
        elif path.startswith(PROTECTED_PATHS) or "secret" in path.lower():
            violations.append(f"touches a protected path: {path}")
        elif path.startswith(TEST_PATHS) or name.startswith("test_"):
            violations.append(f"edits a test file: {path} (fix the code, not the test)")
    if "GIT binary patch" in diff or re.search(r"^Binary files ", diff, re.MULTILINE):
        violations.append("contains a binary change")
    if re.search(r"^(new file mode|new mode) 120000", diff, re.MULTILINE):
        violations.append("adds a symbolic link")
    if re.search(r"^deleted file mode", diff, re.MULTILINE):
        violations.append("deletes a file")
    if re.search(r"^(new mode|old mode) ", diff, re.MULTILINE):
        violations.append("changes file permissions")
    return violations
