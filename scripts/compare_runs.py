"""Print metric deltas between two saved runs as Markdown (for ITERATION_LOG.md entries).

    python -m scripts.compare_runs 20261118-1430_baseline 20261119-1010_prompt-v2

Reads only results/runs/. Also lists posts whose outcome changed.
"""

import argparse
from typing import Optional

from labeler.run_artifacts import MANIFEST_FILE, METRICS_FILE, RUNS_DIR, read_decisions, read_json

OVERALL_KEYS = ("precision", "recall", "f1", "accuracy", "tp", "fp", "tn", "fn")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare two saved runs.")
    parser.add_argument("before")
    parser.add_argument("after")
    return parser.parse_args()


def delta(before: Optional[float], after: Optional[float]) -> str:
    """'0.80 → 0.90 (+0.10)', tolerating undefined values."""
    if before is None or after is None:
        return f"{before} → {after}"
    change = after - before
    return f"{before} → {after} ({change:+.4g})"


def metric_rows(before: dict, after: dict) -> list:
    """Markdown table rows for the headline numbers."""
    rows = [f"| {key} | {delta(before['overall'][key], after['overall'][key])} |" for key in OVERALL_KEYS]
    reached = [run["funnel"]["pct_reaching_stage2"] for run in (before, after)]
    cost = [run["cost"]["usd_per_1m_posts"] for run in (before, after)]
    rows.append(f"| % reaching stage 2 | {delta(*reached)} |")
    rows.append(f"| est. $ / 1M posts | {delta(*cost)} |")
    return rows


def changed_outcomes(before_id: str, after_id: str) -> list:
    """Posts whose TP/FP/TN/FN outcome differs between the runs."""
    before = {r["id"]: r["outcome"] for r in read_decisions(RUNS_DIR / before_id)}
    after = {r["id"]: r for r in read_decisions(RUNS_DIR / after_id)}
    return [
        f"- `{row_id}` ({record['category']}): {before[row_id]} → {record['outcome']}"
        for row_id, record in after.items()
        if row_id in before and before[row_id] != record["outcome"]
    ]


def main() -> None:
    args = parse_args()
    before = read_json(RUNS_DIR / args.before / METRICS_FILE)
    after = read_json(RUNS_DIR / args.after / METRICS_FILE)
    manifests = [read_json(RUNS_DIR / run / MANIFEST_FILE) for run in (args.before, args.after)]
    print(f"Runs: `{args.before}` → `{args.after}`")
    for key in ("prompt_version", "flag_rule_version", "data_sha256", "inputs_sha256", "model"):
        if manifests[0].get(key) != manifests[1].get(key):
            print(f"- {key}: {manifests[0].get(key)} → {manifests[1].get(key)}")
    print("\n| metric | before → after |\n|---|---|")
    print("\n".join(metric_rows(before, after)))
    changes = changed_outcomes(args.before, args.after)
    print("\nOutcome changes:\n" + ("\n".join(changes) if changes else "- none"))


if __name__ == "__main__":
    main()
