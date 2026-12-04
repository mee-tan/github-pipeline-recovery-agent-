"""Patch validation (Stage H): apply the patch to a fresh clone and run the allowed checks.

Isolation without Docker (a documented limitation, see the README):
  - a fresh temporary clone at the exact failing commit, deleted afterwards
  - a clean environment: no tokens or API keys are passed to the tests
  - a time limit on every command
  - on macOS, the network is blocked with the built-in `sandbox-exec`
"""

import shutil
import sys
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from app.models.recovery import RecoveryState
from app.policy.config import VALIDATION_COMMANDS, VALIDATION_TIMEOUT_SECONDS
from app.sandbox.workspace import WorkspaceError, apply_patch, run_command, temp_checkout

NO_NETWORK_PROFILE = "(version 1)(allow default)(deny network*)"


def sandboxed(args: list[str]) -> list[str]:
    """On macOS, wrap a command so it cannot use the network."""
    if sys.platform == "darwin" and shutil.which("sandbox-exec"):
        return ["sandbox-exec", "-p", NO_NETWORK_PROFILE, *args]
    return args


def make_validator(
    commands: tuple[tuple[str, ...], ...] = VALIDATION_COMMANDS,
    timeout: float = VALIDATION_TIMEOUT_SECONDS,
    clone_url: str | None = None,
) -> Callable[[RecoveryState, str], dict[str, Any]]:
    def validate_patch(state: RecoveryState, patch: str) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        with temp_checkout(state["repository"], state["head_sha"], clone_url) as workdir:
            try:
                apply_patch(workdir, patch)
            except WorkspaceError as exc:
                return {"passed": False, "reason": f"patch does not apply: {exc}", "commands": []}
            for command in commands:
                result = run_command(sandboxed([sys.executable, "-m", *command]), workdir, timeout)
                results.append(asdict(result) | {"command": " ".join(command)})
                if result.exit_code is None:
                    reason = f"`{' '.join(command)}` timed out after {timeout} s"
                    return {"passed": False, "reason": reason, "commands": results}
                if result.exit_code != 0:
                    reason = f"`{' '.join(command)}` failed (exit code {result.exit_code})"
                    return {"passed": False, "reason": reason, "commands": results}
        return {"passed": True, "reason": "all validation commands passed", "commands": results}

    return validate_patch
