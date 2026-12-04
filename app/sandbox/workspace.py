"""Temporary workspaces: a fresh clone of the target repository at the exact failing commit.

Every stage that touches code (patching, validation, publishing) gets its own fresh
clone, and the clone is deleted afterwards, whatever happens. Commands always run as an
argument list, never through a shell, so nothing in a file name or log can become a
command.
"""

import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

GIT_TIMEOUT_SECONDS = 120
OUTPUT_TAIL_CHARS = 3_000


class WorkspaceError(Exception):
    """A git step failed: clone, checkout or applying a patch."""


@dataclass(frozen=True)
class CommandResult:
    command: str
    exit_code: int | None  # None = killed at the time limit
    seconds: float
    output: str            # the last OUTPUT_TAIL_CHARS of stdout and stderr


def clean_env(workdir: Path) -> dict[str, str]:
    """A minimal environment: no tokens, no API keys, nothing from the agent's own shell."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(workdir),
        "LANG": "C.UTF-8",
        "PYTHONPATH": "src",              # the demo project keeps its code in src/
        "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_TERMINAL_PROMPT": "0",       # never stop and ask for a password
    }


def run_command(
    args: list[str], cwd: Path, timeout: float, env: dict[str, str] | None = None
) -> CommandResult:
    started = time.monotonic()
    try:
        done = subprocess.run(
            args,
            cwd=cwd,
            env=env if env is not None else clean_env(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        output = (done.stdout or "") + (done.stderr or "")
        code: int | None = done.returncode
    except subprocess.TimeoutExpired as exc:
        output = f"killed after {timeout} seconds\n{exc.stdout or ''}"
        code = None
    return CommandResult(
        command=" ".join(args[-4:]) if len(args) > 4 else " ".join(args),
        exit_code=code,
        seconds=round(time.monotonic() - started, 2),
        output=output[-OUTPUT_TAIL_CHARS:],
    )


def _git(args: list[str], cwd: Path, input_text: str | None = None) -> str:
    done = subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=clean_env(cwd),
        input=input_text,
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT_SECONDS,
        check=False,
    )
    if done.returncode != 0:
        raise WorkspaceError(f"git {args[0]} failed: {done.stderr.strip()[:500]}")
    return done.stdout


@contextmanager
def temp_checkout(repository: str, sha: str, clone_url: str | None = None) -> Iterator[Path]:
    """Yield a fresh clone of `repository` checked out at `sha`; delete it afterwards."""
    root = Path(tempfile.mkdtemp(prefix="recovery-"))
    workdir = root / "repo"
    try:
        url = clone_url or f"https://github.com/{repository}.git"
        _git(["clone", "--quiet", "--no-tags", url, str(workdir)], cwd=root)
        _git(["checkout", "--quiet", "--detach", sha], cwd=workdir)
        yield workdir
    finally:
        shutil.rmtree(root, ignore_errors=True)


def apply_patch(workdir: Path, patch: str) -> None:
    """Apply a unified diff. `--check` first, so a bad patch changes nothing."""
    text = patch if patch.endswith("\n") else patch + "\n"
    _git(["apply", "--check", "-"], cwd=workdir, input_text=text)
    _git(["apply", "-"], cwd=workdir, input_text=text)


def current_diff(workdir: Path) -> str:
    return _git(["diff"], cwd=workdir)
