"""Run a recovery by hand.

Diagnose a saved log (no network needed):
    python -m app.cli --log tests/fixtures/logs/logic_bug.log

Diagnose the latest failed run on a branch (reads GitHub; needs GITHUB_TOKEN):
    python -m app.cli --branch seed/logic-bug
    python -m app.cli --branch seed/logic-bug --model claude      # needs ANTHROPIC_API_KEY

Also generate and validate a fix, then ask for approval (nothing is published):
    python -m app.cli --branch seed/lint-unused-import --fix

The full loop: after you type "approve", open a real DRAFT pull request:
    python -m app.cli --branch seed/lint-unused-import --fix --publish
"""

import argparse
import sys
import uuid
from pathlib import Path

from app.github.client import GitHubClient
from app.orchestration.factory import Settings, SettingsError, build_dependencies
from app.orchestration.graph import Dependencies, build_graph
from app.orchestration.runner import resume_recovery, start_recovery
from app.storage.audit import AuditLog

DEMO_REPO = "mee-tan/demo-repo-recovery-agent-target"
FAKE_SHA = "0" * 40


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one recovery by hand.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--log", type=Path, help="a log saved with `gh run view --log`")
    source.add_argument("--run-id", type=int, help="a failed workflow run on GitHub")
    source.add_argument("--branch", help="use the latest run on this branch")
    parser.add_argument("--repo", default=DEMO_REPO, help=f"owner/name (default {DEMO_REPO})")
    parser.add_argument("--model", choices=["rules", "claude"], default="rules")
    parser.add_argument("--fix", action="store_true", help="generate and validate a real fix")
    parser.add_argument("--publish", action="store_true", help="open a real draft PR")
    parser.add_argument("--demo-fake-fix", action="store_true", help="labelled fakes (offline)")
    parser.add_argument("--decision", help="answer for the approval step (asked if missing)")
    parser.add_argument("--audit-db", default=":memory:", help="SQLite file for the audit log")
    args = parser.parse_args()

    audit = AuditLog(args.audit_db)
    settings = Settings.from_env(
        use_llm=args.model == "claude", fix=args.fix, publish=args.publish
    )
    branch = None
    try:
        if args.log:
            run_id, head_sha = 1, FAKE_SHA
            deps = Dependencies(fetch_log=lambda repo, rid: args.log.read_text(encoding="utf-8"))
            if settings.use_llm:
                from app.agents.llm_diagnosis import make_llm_diagnoser
                from app.orchestration.factory import make_model

                deps.diagnose = make_llm_diagnoser(make_model(settings))
        else:
            deps = build_dependencies(settings)
            client = GitHubClient(settings.github_token or "")
            if args.branch:
                run = client.get_latest_run(args.repo, args.branch)
                if run is None:
                    sys.exit(f"No runs found on {args.branch}.")
            else:
                run = client.get_run(args.repo, args.run_id)
            if run.get("conclusion") != "failure":
                sys.exit(f"Run {run['id']} did not fail (conclusion: {run.get('conclusion')}).")
            run_id, head_sha, branch = run["id"], run["head_sha"], run["head_branch"]
            print(f"Run {run_id} on {branch} at {head_sha[:7]}: {run['html_url']}")
    except SettingsError as exc:
        sys.exit(str(exc))

    if args.demo_fake_fix:
        deps.generate_patch = lambda state: (
            "diff --git a/src/fake.py b/src/fake.py\n--- a/src/fake.py\n+++ b/src/fake.py\n"
            "@@ -1 +1 @@\n-FAKE = 1\n+FAKE = 2\n"
        )
        deps.validate_patch = lambda state, patch: {"passed": True, "reason": "FAKE (demo)"}
        deps.publish = lambda state: "dry-run: no pull request was created"
    if settings.fix and not settings.publish:
        deps.publish = lambda state: "DRY RUN: no pull request was created (add --publish)"
    deps.audit = audit
    graph = build_graph(deps)

    recovery_id = f"rec-{uuid.uuid4().hex[:8]}"
    result = start_recovery(
        graph, recovery_id=recovery_id, repository=args.repo, run_id=run_id,
        head_sha=head_sha, branch=branch,
    )
    if result.waiting_for_approval:
        state = result.state
        print("\n=== Approval needed ===")
        print(f"Diagnosis: {state['diagnosis'].get('root_cause')}")
        print(f"Validation: {state['validation'].get('reason')}")
        print(f"Patch:\n{state['patch']}")
        if not args.publish and not args.demo_fake_fix:
            print("(Dry run: without --publish, approving creates no pull request.)")
        decision = args.decision or input("Type approve or reject: ").strip()
        result = resume_recovery(graph, recovery_id, decision)

    state = result.state
    print(f"\nRecovery {recovery_id} finished: {result.status}")
    print(f"Path: {' -> '.join(state['history'])}")
    if state["diagnosis"]:
        d = state["diagnosis"]
        print(
            f"Diagnosis: {d.get('failure_category')} (confidence {d.get('confidence')}, "
            f"by {d.get('diagnosed_by')}): {d.get('root_cause')}"
        )
    if state["stop_reason"]:
        print(f"Stop reason: {state['stop_reason']}")
    if state["pr_url"]:
        print(f"Pull request: {state['pr_url']}")
    if state["report"]:
        print("\n" + state["report"])
    print("\nAudit log (times in UTC):")
    for row in audit.rows(recovery_id):
        print(f"  {row.at[11:19]}  {row.node:<24} {row.status:<20} {row.detail or ''}")
    if args.demo_fake_fix:
        print("\nNOTE: --demo-fake-fix was used. The patch, validation and PR above are FAKES.")


if __name__ == "__main__":
    main()
