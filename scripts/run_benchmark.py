"""Run the benchmark (Stage K) and write benchmark/results.md and benchmark/results.json.

Diagnosis on the recorded logs (fast, offline apart from the model):
    python scripts/run_benchmark.py                     # rules only
    python scripts/run_benchmark.py --model both        # rules AND Claude (needs ANTHROPIC_API_KEY)

Full pipeline on GitHub: diagnose, patch, validate; the reviewer step always REJECTS, so
no pull request is ever created (needs GITHUB_TOKEN; takes a few minutes):
    python scripts/run_benchmark.py --model claude --full
"""

import argparse
import json
import os
import sys
import time
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from app.agents.llm_diagnosis import make_llm_diagnoser
from app.agents.model import AnthropicModel
from app.agents.rule_diagnosis import rule_based_diagnose
from app.github.client import GitHubClient
from app.models.evidence import EvidenceBundle
from app.orchestration.factory import Settings, build_dependencies
from app.orchestration.graph import build_graph
from app.orchestration.runner import resume_recovery, start_recovery
from app.policy.config import DEFAULT_MODEL
from app.storage.audit import AuditLog
from app.tools.log_extract import extract_failure

ROOT = Path(__file__).parents[1]
REPO = "mee-tan/demo-repo-recovery-agent-target"


def diagnose_case(case: dict[str, Any], diagnose) -> dict[str, Any]:
    bundle = EvidenceBundle(repository=REPO, run_id=1, head_sha="0" * 40)
    started = time.monotonic()
    extract = extract_failure((ROOT / case["log"]).read_text(encoding="utf-8"), bundle)
    result = diagnose(asdict(extract), bundle)
    cited = result.get("evidence", [])
    grounded = bool(cited) and all(bundle.get(eid) is not None for eid in cited)
    return {
        "case": case["id"],
        "expected": case["category"],
        "predicted": result.get("failure_category"),
        "correct": result.get("failure_category") == case["category"],
        "confidence": result.get("confidence"),
        "would_patch": bool(result.get("safe_to_attempt_patch")),
        "expect_fix": case["expect_fix"],
        "grounded": grounded,
        "tokens": result.get("tokens", 0),
        "seconds": round(time.monotonic() - started, 2),
        "root_cause": result.get("root_cause"),
    }


def full_case(case: dict[str, Any], settings: Settings) -> dict[str, Any]:
    client = GitHubClient(settings.github_token or "")
    run = client.get_latest_run(REPO, case["branch"])
    if run is None or run.get("conclusion") != "failure":
        return {"case": case["id"], "skipped": "no failed run on the branch"}
    deps = build_dependencies(settings, audit=AuditLog())
    graph = build_graph(deps)
    recovery_id = f"bench-{case['id']}-{uuid.uuid4().hex[:6]}"
    started = time.monotonic()
    result = start_recovery(
        graph, recovery_id=recovery_id, repository=REPO, run_id=run["id"],
        head_sha=run["head_sha"], branch=run["head_branch"],
    )
    reached_review = result.waiting_for_approval
    if reached_review:
        result = resume_recovery(graph, recovery_id, "reject")  # never publish in a benchmark
    state = result.state
    return {
        "case": case["id"],
        "expect_fix": case["expect_fix"],
        "validated_fix": reached_review,
        "end_state": "validated, awaiting approval" if reached_review else result.status,
        "stop_reason": state["stop_reason"] if not reached_review else None,
        "patch_files": [line[6:] for line in (state["patch"] or "").splitlines()
                        if line.startswith("+++ b/")],
        "seconds": round(time.monotonic() - started, 1),
    }


def percent(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)" if whole else "n/a"


def summarize(rows: list[dict[str, Any]]) -> dict[str, str]:
    supported = [r for r in rows if r["expect_fix"]]
    unsupported = [r for r in rows if not r["expect_fix"]]
    return {
        "Classification accuracy": percent(sum(r["correct"] for r in rows), len(rows)),
        "Evidence grounding (all citations exist)": percent(
            sum(r["grounded"] for r in rows), len(rows)
        ),
        "Would attempt a fix when it should": percent(
            sum(r["would_patch"] for r in supported), len(supported)
        ),
        "Correct abstention on unsupported cases": percent(
            sum(not r["would_patch"] for r in unsupported), len(unsupported)
        ),
        "Mean seconds per diagnosis": (
            f"{sum(r['seconds'] for r in rows) / len(rows):.2f}" if rows else "n/a"
        ),
        "Total model tokens": str(sum(r["tokens"] for r in rows)),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["rules", "claude", "both"], default="rules")
    parser.add_argument("--full", action="store_true", help="also patch and validate on GitHub")
    args = parser.parse_args()

    cases = json.loads((ROOT / "benchmark" / "cases.json").read_text(encoding="utf-8"))
    present = [c for c in cases if (ROOT / c["log"]).exists()]
    missing = [c["id"] for c in cases if c not in present]
    if missing:
        print(f"Skipping cases without a recorded log: {', '.join(missing)}")

    diagnosers = {}
    if args.model in ("rules", "both"):
        diagnosers["rules"] = rule_based_diagnose
    if args.model in ("claude", "both"):
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            sys.exit("Set ANTHROPIC_API_KEY to benchmark Claude.")
        model_name = os.environ.get("RECOVERY_MODEL", DEFAULT_MODEL)
        diagnosers[model_name] = make_llm_diagnoser(AnthropicModel(key, model_name))

    results: dict[str, Any] = {"diagnosis": {}, "summary": {}, "full": []}
    for name, diagnose in diagnosers.items():
        rows = [diagnose_case(case, diagnose) for case in present]
        results["diagnosis"][name] = rows
        results["summary"][name] = summarize(rows)
        print(f"\n{name}:")
        for row in rows:
            mark = "ok " if row["correct"] else "BAD"
            print(f"  {mark} {row['case']}: expected {row['expected']}, got {row['predicted']}"
                  f" (confidence {row['confidence']}, would patch: {row['would_patch']})")

    if args.full:
        settings = Settings.from_env(use_llm=args.model != "rules", fix=True, publish=False)
        for case in cases:
            print(f"full pipeline: {case['id']} ...", flush=True)
            results["full"].append(full_case(case, settings))

    (ROOT / "benchmark" / "results.json").write_text(json.dumps(results, indent=2))
    (ROOT / "benchmark" / "results.md").write_text(render_markdown(results))
    print("\nWrote benchmark/results.md and benchmark/results.json")


def render_markdown(results: dict[str, Any]) -> str:
    out = ["# Benchmark results", "",
           f"Generated by `scripts/run_benchmark.py` on {time.strftime('%Y-%m-%d %H:%M')}.", ""]
    names = list(results["summary"])
    if names:
        out += ["## Diagnosis", "", "| Metric | " + " | ".join(names) + " |",
                "| --- |" + " --- |" * len(names)]
        for metric in results["summary"][names[0]]:
            out.append(f"| {metric} | "
                       + " | ".join(results["summary"][n][metric] for n in names) + " |")
        out.append("")
        for name in names:
            out += [f"### {name}", "", "| Case | Expected | Predicted | Confidence | "
                    "Would patch | Grounded |", "| --- | --- | --- | --- | --- | --- |"]
            for r in results["diagnosis"][name]:
                out.append(f"| {r['case']} | {r['expected']} | {r['predicted']} | "
                           f"{r['confidence']} | {r['would_patch']} | {r['grounded']} |")
            out.append("")
    if results["full"]:
        rows = [r for r in results["full"] if "skipped" not in r]
        fixable = [r for r in rows if r["expect_fix"]]
        out += ["## Full pipeline (diagnose, patch, validate; reviewer always rejected)", "",
                f"Validated fix rate on fixable cases: "
                f"{percent(sum(r['validated_fix'] for r in fixable), len(fixable))}", "",
                "| Case | Expect fix | Validated fix | End state | Files changed | Seconds |",
                "| --- | --- | --- | --- | --- | --- |"]
        for r in results["full"]:
            if "skipped" in r:
                out.append(f"| {r['case']} | | | skipped: {r['skipped']} | | |")
                continue
            end = r["end_state"] + (f" ({r['stop_reason']})" if r["stop_reason"] else "")
            out.append(f"| {r['case']} | {r['expect_fix']} | {r['validated_fix']} | {end} | "
                       f"{', '.join(r['patch_files']) or '-'} | {r['seconds']} |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    main()
