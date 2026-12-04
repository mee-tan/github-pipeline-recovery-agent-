"""Send a correctly signed `workflow_run` webhook for a real failed run to the local server,
exactly as GitHub would. Used for the demo, because GitHub cannot reach a laptop directly.

    export GITHUB_TOKEN=$(gh auth token) GITHUB_WEBHOOK_SECRET=<the same secret as the server>
    python scripts/send_test_webhook.py seed/logic-bug
    python scripts/send_test_webhook.py seed/logic-bug --bad-signature   # must be rejected
"""

import argparse
import hashlib
import hmac
import json
import os
import sys
import uuid

import httpx

from app.github.client import GitHubClient

REPO = "mee-tan/demo-repo-recovery-agent-target"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("branch")
    parser.add_argument("--url", default="http://127.0.0.1:8000/webhooks/github")
    parser.add_argument("--bad-signature", action="store_true")
    args = parser.parse_args()
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET")
    token = os.environ.get("GITHUB_TOKEN")
    if not secret or not token:
        sys.exit("Set GITHUB_WEBHOOK_SECRET and GITHUB_TOKEN first.")

    run = GitHubClient(token).get_latest_run(REPO, args.branch)
    if run is None:
        sys.exit(f"No runs on {args.branch}")
    payload = {
        "action": "completed",
        "workflow_run": {
            "id": run["id"],
            "run_attempt": run.get("run_attempt", 1),
            "conclusion": run["conclusion"],
            "head_sha": run["head_sha"],
            "head_branch": run["head_branch"],
        },
        "repository": {"full_name": REPO},
    }
    body = json.dumps(payload).encode()
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if args.bad_signature:
        signature = "sha256=" + "0" * 64
    response = httpx.post(
        args.url,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-GitHub-Event": "workflow_run",
            "X-GitHub-Delivery": str(uuid.uuid4()),
            "X-Hub-Signature-256": signature,
        },
        timeout=30,
    )
    print(response.status_code, response.text)


if __name__ == "__main__":
    main()
