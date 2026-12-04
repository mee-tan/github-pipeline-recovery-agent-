"""Tests for app/api/webhooks.py (Stage J)."""

import hashlib
import hmac
import json

import pytest
from fastapi.testclient import TestClient

from app.api.main import app
from app.api.webhooks import should_handle, verify_signature

SECRET = "test-secret"
REPO = "mee-tan/demo-repo-recovery-agent-target"


def payload(**run_overrides) -> dict:
    run = {"id": 99, "run_attempt": 1, "conclusion": "failure", "head_sha": "a" * 40,
           "head_branch": "seed/logic-bug"} | run_overrides
    return {"action": "completed", "workflow_run": run, "repository": {"full_name": REPO}}


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class FakeService:
    def __init__(self) -> None:
        self.started: list[tuple] = []
        self.decisions: list[tuple] = []
        self._claimed: set[str] = set()
        self.state = {"status": "awaiting_approval"}

    def claim(self, recovery_id: str) -> bool:
        if recovery_id in self._claimed:
            return False
        self._claimed.add(recovery_id)
        return True

    def start(self, *args) -> None:
        self.started.append(args)

    def status(self, recovery_id: str):
        return {"recovery_id": recovery_id, **self.state} if self.started else None

    def decide(self, recovery_id: str, decision: str) -> None:
        self.decisions.append((recovery_id, decision))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("REVIEWER_TOKEN", "reviewer-token")
    app.state.service = FakeService()
    yield TestClient(app)
    app.state.service = None


def deliver(client, body: dict, signature: str | None = None, event: str = "workflow_run"):
    raw = json.dumps(body).encode()
    return client.post(
        "/webhooks/github",
        content=raw,
        headers={"X-GitHub-Event": event, "X-Hub-Signature-256": signature or sign(raw),
                 "X-GitHub-Delivery": "d-1", "Content-Type": "application/json"},
    )


# ---------- pure checks ----------

def test_signature_matches_only_the_exact_body_and_secret():
    body = b'{"a": 1}'
    assert verify_signature(SECRET, body, sign(body))
    assert not verify_signature(SECRET, body + b" ", sign(body))       # body changed
    assert not verify_signature(SECRET, body, sign(body, "other"))      # wrong secret
    assert not verify_signature(SECRET, body, None)                     # missing header
    assert not verify_signature(SECRET, body, sign(body).replace("sha256=", "sha1="))


@pytest.mark.parametrize(
    ("event", "body", "reason"),
    [
        ("push", payload(), "not handled"),
        ("workflow_run", payload() | {"action": "requested"}, "not completed"),
        ("workflow_run", payload(conclusion="success"), "not 'failure'"),
        ("workflow_run", payload() | {"repository": {"full_name": "evil/repo"}}, "allowlist"),
    ],
)
def test_only_failed_runs_from_allowed_repos_are_handled(event, body, reason):
    accepted, why = should_handle(event, body)
    assert not accepted and reason in why


# ---------- the endpoint ----------

def test_a_valid_failed_run_starts_exactly_one_recovery(client):
    response = deliver(client, payload())
    assert response.status_code == 202
    assert response.json() == {"status": "accepted", "recovery_id": "rec-99-1"}
    assert app.state.service.started == [
        ("rec-99-1", REPO, 99, "a" * 40, "seed/logic-bug")
    ]


def test_the_same_run_delivered_twice_is_ignored(client):
    deliver(client, payload())
    second = deliver(client, payload())
    assert second.json()["status"] == "duplicate_ignored"
    assert len(app.state.service.started) == 1


def test_a_forged_signature_is_rejected_and_nothing_starts(client):
    response = deliver(client, payload(), signature="sha256=" + "0" * 64)
    assert response.status_code == 401
    assert app.state.service.started == []


def test_a_successful_run_is_ignored(client):
    response = deliver(client, payload(conclusion="success"))
    assert response.json()["status"] == "ignored"
    assert app.state.service.started == []


def test_decisions_need_the_reviewer_token(client):
    deliver(client, payload())
    denied = client.post("/recoveries/rec-99-1/decision", json={"decision": "approve"})
    assert denied.status_code == 403
    allowed = client.post(
        "/recoveries/rec-99-1/decision", json={"decision": "approve"},
        headers={"X-Reviewer-Token": "reviewer-token"},
    )
    assert allowed.status_code == 202
    assert app.state.service.decisions == [("rec-99-1", "approve")]


def test_a_finished_recovery_cannot_be_approved(client):
    deliver(client, payload())
    app.state.service.state = {"status": "diagnosis_only"}
    response = client.post(
        "/recoveries/rec-99-1/decision", json={"decision": "approve"},
        headers={"X-Reviewer-Token": "reviewer-token"},
    )
    assert response.status_code == 409


def test_status_of_an_unknown_recovery_is_404(client):
    assert client.get("/recoveries/nope").status_code == 404
