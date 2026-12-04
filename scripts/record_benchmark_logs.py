"""Record each benchmark case's latest failed CI log into benchmark/logs/.

Uses the agent's own GitHub client (Stage D), so the logs are exactly what the agent sees.
    export GITHUB_TOKEN=$(gh auth token)
    python scripts/record_benchmark_logs.py
"""

import json
import os
import sys
from pathlib import Path

from app.github.client import GitHubClient, make_log_fetcher

ROOT = Path(__file__).parents[1]
REPO = "mee-tan/demo-repo-recovery-agent-target"


def main() -> None:
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        sys.exit("Set GITHUB_TOKEN first: export GITHUB_TOKEN=$(gh auth token)")
    client = GitHubClient(token)
    fetch_log = make_log_fetcher(client)
    cases = json.loads((ROOT / "benchmark" / "cases.json").read_text(encoding="utf-8"))
    for case in cases:
        target = ROOT / case["log"]
        if target.exists():
            print(f"{case['id']}: already recorded ({case['log']})")
            continue
        run = client.get_latest_run(REPO, case["branch"])
        if run is None:
            print(f"{case['id']}: no run yet on {case['branch']} (did the seed script run?)")
            continue
        if run["status"] != "completed":
            print(f"{case['id']}: run {run['id']} is still {run['status']}; try again shortly")
            continue
        if run["conclusion"] != "failure":
            print(f"{case['id']}: run {run['id']} concluded {run['conclusion']!r}, not failure!")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(fetch_log(REPO, run["id"]), encoding="utf-8")
        print(f"{case['id']}: recorded run {run['id']} -> {case['log']}")


if __name__ == "__main__":
    main()
