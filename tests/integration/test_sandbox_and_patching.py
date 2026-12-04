"""Workspaces, validation and patch generation, run for real against a local git repository
(see the `demo_repo` fixture in tests/conftest.py). No network is needed."""

import sys

import pytest

from app.agents.model import FakeModel
from app.agents.patcher import candidate_files, make_patcher
from app.policy.patch_policy import check_patch
from app.sandbox.validate import NO_NETWORK_PROFILE, make_validator, sandboxed
from app.sandbox.workspace import WorkspaceError, apply_patch, clean_env, temp_checkout
from tests.conftest import FIXED_OPS, fix_patch

PYTEST = (("pytest", "-q", "-p", "no:cacheprovider"),)


def state_for(repo, diagnosis=None, evidence_items=None):
    return {
        "recovery_id": "rec-t", "repository": "mee-tan/demo", "run_id": 1,
        "head_sha": repo.sha, "branch": "main",
        "diagnosis": diagnosis or {"failure_category": "unit_test", "root_cause": "b - a",
                                   "affected_files": ["src/calculator/ops.py"]},
        "evidence": {"repository": "a/b", "run_id": 1, "head_sha": "0" * 40,
                     "max_total_chars": 20000, "items": evidence_items or []},
    }


# ---------- workspaces ----------

def test_checkout_is_at_the_exact_commit_and_deleted_afterwards(demo_repo):
    with temp_checkout("mee-tan/demo", demo_repo.sha, demo_repo.url) as workdir:
        assert "return b - a" in (workdir / "src/calculator/ops.py").read_text()
        kept = workdir
    assert not kept.exists()


def test_a_patch_that_does_not_apply_changes_nothing(demo_repo):
    with temp_checkout("mee-tan/demo", demo_repo.sha, demo_repo.url) as workdir:
        with pytest.raises(WorkspaceError):
            apply_patch(workdir, fix_patch().replace("return b - a", "return nonsense"))
        assert "return b - a" in (workdir / "src/calculator/ops.py").read_text()


def test_clean_env_carries_no_secrets(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    env = clean_env(tmp_path)
    assert "GITHUB_TOKEN" not in env and "ANTHROPIC_API_KEY" not in env
    assert set(env) == {"PATH", "HOME", "LANG", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE",
                        "GIT_TERMINAL_PROMPT"}


# ---------- validation ----------

def test_the_right_fix_passes_validation(demo_repo):
    validate = make_validator(PYTEST, timeout=60, clone_url=demo_repo.url)
    result = validate(state_for(demo_repo), fix_patch())
    assert result["passed"] is True, result
    assert result["commands"][0]["exit_code"] == 0


def test_a_wrong_fix_fails_validation(demo_repo):
    wrong = fix_patch().replace("+    return a - b", "+    return a + b")
    result = make_validator(PYTEST, 60, demo_repo.url)(state_for(demo_repo), wrong)
    assert result["passed"] is False
    assert "pytest" in result["reason"] and "failed" in result["reason"]


def test_a_hanging_command_is_killed(demo_repo):
    sleeper = (("timeit", "-n", "1", "-r", "1", "import time; time.sleep(30)"),)
    result = make_validator(sleeper, timeout=1, clone_url=demo_repo.url)(
        state_for(demo_repo), fix_patch()
    )
    assert result["passed"] is False
    assert "timed out" in result["reason"]


@pytest.mark.skipif(sys.platform != "darwin", reason="sandbox-exec exists only on macOS")
def test_macos_sandbox_runs_commands_but_blocks_the_network(tmp_path):
    import subprocess

    ok = subprocess.run(sandboxed([sys.executable, "-c", "print('hi')"]), capture_output=True)
    assert ok.returncode == 0, ok.stderr
    probe = "import socket; socket.create_connection(('1.1.1.1', 53), timeout=3)"
    blocked = subprocess.run(sandboxed([sys.executable, "-c", probe]), capture_output=True)
    assert blocked.returncode != 0
    assert NO_NETWORK_PROFILE in " ".join(sandboxed(["x"]))


# ---------- patch generation ----------

def test_model_fix_produces_a_policy_clean_diff(demo_repo):
    model = FakeModel([f"<file>\n{FIXED_OPS}</file>"])
    patch = make_patcher(model, demo_repo.url)(state_for(demo_repo))
    assert patch is not None
    assert "-    return b - a" in patch and "+    return a - b" in patch
    assert check_patch(patch) == []
    assert "<file>" not in patch


def test_the_model_is_never_offered_a_test_file(demo_repo):
    diagnosis = {"failure_category": "unit_test", "root_cause": "x",
                 "affected_files": ["tests/test_ops.py", "src/calculator/ops.py"]}
    with temp_checkout("mee-tan/demo", demo_repo.sha, demo_repo.url) as workdir:
        assert candidate_files(state_for(demo_repo, diagnosis), workdir) == [
            "src/calculator/ops.py"
        ]


def test_no_model_means_no_patch_for_logic_bugs(demo_repo):
    assert make_patcher(None, demo_repo.url)(state_for(demo_repo)) is None


def test_unparseable_model_reply_means_no_patch(demo_repo):
    model = FakeModel(["Sure! Here is the fix: return a - b"])
    assert make_patcher(model, demo_repo.url)(state_for(demo_repo)) is None


def test_lint_is_fixed_by_ruff_without_the_model(demo_repo, tmp_path):
    pytest.importorskip("ruff")
    import subprocess

    origin = demo_repo.url
    ops = f"{origin}/src/calculator/ops.py"
    with open(ops) as f:
        content = f.read()
    with open(ops, "w") as f:
        f.write("import os\n\n\n" + content)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "lint"],
                   cwd=origin, check=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=origin, capture_output=True,
                         text=True, check=True).stdout.strip()
    state = state_for(demo_repo, {"failure_category": "lint", "root_cause": "unused import"})
    state["head_sha"] = sha
    patch = make_patcher(None, origin)(state)
    assert patch is not None and "-import os" in patch
    assert check_patch(patch) == []
