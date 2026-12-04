"""Webhook intake (Stage J) and the recovery endpoints.

POST /webhooks/github            GitHub calls this when a workflow run completes
GET  /recoveries/{id}            where a recovery is (read-only)
POST /recoveries/{id}/decision   a reviewer approves or rejects (needs REVIEWER_TOKEN)

Settings come from environment variables:
  GITHUB_WEBHOOK_SECRET   the secret shared with GitHub (required)
  REVIEWER_TOKEN          the token a reviewer sends to approve (required for decisions)
  GITHUB_TOKEN, ANTHROPIC_API_KEY, RECOVERY_FIX=1, RECOVERY_PUBLISH=1, AUDIT_DB
"""

import hashlib
import hmac
import json
import os
import threading
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from app.orchestration.factory import Settings, build_dependencies
from app.orchestration.graph import build_graph
from app.orchestration.runner import resume_recovery, start_recovery
from app.policy.config import ALLOWED_REPOSITORIES, MAX_WEBHOOK_BYTES
from app.storage.audit import AuditLog

router = APIRouter()


# ---------- pure checks (no web framework needed to test them) ----------

def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """GitHub signs each delivery: "sha256=" + HMAC-SHA256(secret, raw body).
    compare_digest takes the same time whatever the input, so an attacker can't
    discover the right signature one character at a time."""
    if not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


def should_handle(event: str, payload: dict[str, Any]) -> tuple[bool, str]:
    """Only completed, failed workflow runs from allowlisted repositories (FR01)."""
    if event != "workflow_run":
        return False, f"event {event!r} is not handled"
    if payload.get("action") != "completed":
        return False, "run is not completed"
    run = payload.get("workflow_run") or {}
    if run.get("conclusion") != "failure":
        return False, f"run conclusion is {run.get('conclusion')!r}, not 'failure'"
    repository = (payload.get("repository") or {}).get("full_name")
    if repository not in ALLOWED_REPOSITORIES:
        return False, f"repository {repository!r} is not on the allowlist"
    return True, "accepted"


# ---------- the service that owns the graph ----------

class RecoveryService:
    def __init__(self, graph, audit: AuditLog) -> None:
        self.graph = graph
        self.audit = audit
        self._claimed: set[str] = set()
        self._lock = threading.Lock()

    def claim(self, recovery_id: str) -> bool:
        """True the first time a recovery id is seen; False for every duplicate (FR03)."""
        with self._lock:
            if recovery_id in self._claimed:
                return False
            self._claimed.add(recovery_id)
            return True

    def start(self, recovery_id: str, repository: str, run_id: int, sha: str, branch: str):
        start_recovery(
            self.graph, recovery_id=recovery_id, repository=repository, run_id=run_id,
            head_sha=sha, branch=branch,
        )

    def status(self, recovery_id: str) -> dict[str, Any] | None:
        snapshot = self.graph.get_state({"configurable": {"thread_id": recovery_id}})
        if not snapshot.values:
            return None
        values = snapshot.values
        waiting = "human_review" in snapshot.next
        return {
            "recovery_id": recovery_id,
            "status": "awaiting_approval" if waiting else str(values["status"]),
            "path": values["history"],
            "diagnosis": values["diagnosis"],
            "patch": values["patch"],
            "validation": values["validation"],
            "stop_reason": values["stop_reason"],
            "pr_url": values["pr_url"],
            "report": values["report"],
        }

    def decide(self, recovery_id: str, decision: str) -> None:
        resume_recovery(self.graph, recovery_id, decision)


def service_from_env() -> RecoveryService:
    settings = Settings.from_env(
        use_llm=bool(os.environ.get("ANTHROPIC_API_KEY")),
        fix=os.environ.get("RECOVERY_FIX") == "1",
        publish=os.environ.get("RECOVERY_PUBLISH") == "1",
    )
    audit = AuditLog(os.environ.get("AUDIT_DB", "recoveries.db"))
    deps = build_dependencies(settings, audit=audit)
    if settings.fix and not settings.publish:
        deps.publish = lambda state: "DRY RUN: no pull request was created"
    return RecoveryService(build_graph(deps), audit)


def get_service(request: Request) -> RecoveryService:
    if getattr(request.app.state, "service", None) is None:
        request.app.state.service = service_from_env()
    return request.app.state.service


# ---------- endpoints ----------

@router.post("/webhooks/github", status_code=202)
async def github_webhook(request: Request, background: BackgroundTasks) -> dict[str, Any]:
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET")
    if not secret:
        raise HTTPException(503, "GITHUB_WEBHOOK_SECRET is not set")
    body = await request.body()
    if len(body) > MAX_WEBHOOK_BYTES:
        raise HTTPException(413, "payload too large")
    # Verify BEFORE parsing: nothing in an unsigned payload is trusted or even read.
    if not verify_signature(secret, body, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(401, "invalid signature")
    payload = json.loads(body)
    accepted, reason = should_handle(request.headers.get("X-GitHub-Event", ""), payload)
    if not accepted:
        return {"status": "ignored", "reason": reason}
    run = payload["workflow_run"]
    recovery_id = f"rec-{run['id']}-{run.get('run_attempt', 1)}"
    service = get_service(request)
    if not service.claim(recovery_id):
        return {"status": "duplicate_ignored", "recovery_id": recovery_id}
    background.add_task(
        service.start, recovery_id, payload["repository"]["full_name"], run["id"],
        run["head_sha"], run["head_branch"],
    )
    return {"status": "accepted", "recovery_id": recovery_id}


@router.get("/recoveries/{recovery_id}")
def recovery_status(recovery_id: str, request: Request) -> dict[str, Any]:
    status = get_service(request).status(recovery_id)
    if status is None:
        raise HTTPException(404, "no such recovery")
    return status


class Decision(BaseModel):
    decision: str


@router.post("/recoveries/{recovery_id}/decision", status_code=202)
def recovery_decision(
    recovery_id: str, body: Decision, request: Request, background: BackgroundTasks
) -> dict[str, Any]:
    expected = os.environ.get("REVIEWER_TOKEN")
    given = request.headers.get("X-Reviewer-Token", "")
    if not expected or not hmac.compare_digest(expected, given):
        raise HTTPException(403, "a valid X-Reviewer-Token header is required")
    service = get_service(request)
    status = service.status(recovery_id)
    if status is None:
        raise HTTPException(404, "no such recovery")
    if status["status"] != "awaiting_approval":
        raise HTTPException(409, f"recovery is {status['status']}, not awaiting approval")
    background.add_task(service.decide, recovery_id, body.decision)
    return {"status": "decision_recorded", "decision": body.decision}
