"""Evaluate the labeler on data.csv and save a reproducible run folder (plan §6, §6.1).

    python evaluate.py --label baseline              # full pipeline (Stage 1 + LLM)
    python evaluate.py --label stage1-only --no-llm  # ablation: Stage 1 flags become labels
    python evaluate.py --label smoke --ids syn-001 real-002

Writes results/runs/<YYYYMMDD-HHMM>_<label>/ with manifest.json, decisions.jsonl,
metrics.json and errors.csv. Commit the folder (and cache/) with the change it
measures. Nothing is ever posted or labeled on Bluesky.
"""

import argparse
import csv
import json
import logging
import os
import platform
import sys
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from atproto import Client
from dotenv import load_dotenv

from labeler.llm_judge import PROMPT_VERSION, Judge
from labeler.loader import SOURCE_REAL, load_post
from labeler.metrics import OUTCOME_ERROR, compute_metrics, outcome
from labeler.run_artifacts import (
    MODE_FULL,
    MODE_STAGE1_ONLY,
    directory_sha256,
    file_sha256,
    git_state,
    new_run_dir,
    read_json,
    write_run,
)
from labeler.signals import FLAG_RULE_VERSION
from policy_proposal_labeler import PolicyProposalLabeler

PAID_RATES_FILE = Path("results/paid_rates.json")
logger = logging.getLogger("evaluate")


def parse_args() -> argparse.Namespace:
    """Command-line options."""
    parser = argparse.ArgumentParser(description="Evaluate the labeler and save a run folder.")
    parser.add_argument("--label", required=True, help="short run name, e.g. baseline, prompt-v2")
    parser.add_argument("--data", type=Path, default=Path("data.csv"))
    parser.add_argument("--inputs", type=Path, default=Path("labeler-inputs"))
    parser.add_argument("--no-llm", action="store_true", help="Stage 1 only (ablation)")
    parser.add_argument("--ids", nargs="*", help="only evaluate these row ids")
    parser.add_argument("--notes", default="", help="free-text note stored in the manifest")
    return parser.parse_args()


def read_rows(path: Path, ids: Optional[List[str]]) -> List[dict]:
    """data.csv rows, optionally restricted to some ids (unknown ids are an error)."""
    with open(path, newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    if ids:
        unknown = set(ids) - {row["id"] for row in rows}
        if unknown:
            raise SystemExit(f"Unknown ids: {sorted(unknown)}")
        rows = [row for row in rows if row["id"] in ids]
    return rows


def login_if_needed(rows: List[dict]) -> Optional[Client]:
    """Log in to Bluesky only when real posts must be fetched."""
    if not any(row["source"] == SOURCE_REAL for row in rows):
        return None
    client = Client()
    client.login(os.getenv("USERNAME"), os.getenv("PW"))
    return client


def evaluate_row(labeler: PolicyProposalLabeler, client: Optional[Client], row: dict, base_dir: Path) -> dict:
    """Load, decide and record one row. Load failures are recorded, never dropped."""
    record = {
        "id": row["id"],
        "category": row["category"],
        "source": row["source"],
        "url": row.get("url") or None,
        "expected": json.loads(row["expected_labels"]),
    }
    start = time.perf_counter()
    try:
        post = load_post(client, row, base_dir)
    except Exception as error:  # deleted post, missing image, network: record and move on
        logger.error("Could not load %s: %s", row["id"], error)
        return {
            **record, "predicted": [], "outcome": OUTCOME_ERROR, "load_error": f"{type(error).__name__}: {error}",
            "n_images": None, "has_video": None, "stage1": None, "reached_stage2": False, "stage2": None,
            "latency_s": {"load": round(time.perf_counter() - start, 4)},
        }
    load_seconds = time.perf_counter() - start

    decision = labeler.decide(post)
    latency = {"load": load_seconds, **decision.latency_s}
    return {
        **record,
        "predicted": decision.labels,
        "outcome": outcome(record["expected"], decision.labels),
        "load_error": None,
        "n_images": len(post.images),
        "has_video": post.has_video,
        "stage1": decision.stage1.to_dict(),
        "reached_stage2": decision.reached_stage2,
        "stage2": decision.stage2.to_dict() if decision.stage2 else None,
        "latency_s": {stage: round(seconds, 4) for stage, seconds in latency.items()},
    }


def build_manifest(args, run_dir: Path, judge: Optional[Judge], rows: List[dict], records: List[dict],
                   started: datetime, wall_seconds: float) -> dict:
    """Everything needed to know exactly what produced this run."""
    judged = [record["stage2"] for record in records if record["stage2"]]
    return {
        "run_id": run_dir.name,
        "label": args.label,
        "mode": MODE_STAGE1_ONLY if args.no_llm else MODE_FULL,
        "notes": args.notes,
        "command": " ".join([Path(sys.executable).name, *sys.argv]),
        **git_state(),
        "provider": judge.provider if judge else None,
        "model": judge.model if judge else None,
        "fallback_model": judge.fallback_model if judge else None,
        "fallback_used": any(result["fallback_used"] for result in judged),
        "prompt_version": PROMPT_VERSION,
        "flag_rule_version": FLAG_RULE_VERSION,
        "data_file": str(args.data),
        "data_sha256": file_sha256(args.data),
        "inputs_dir": str(args.inputs),
        "inputs_sha256": directory_sha256(args.inputs),
        "row_count": len(rows),
        "ids_filter": args.ids or None,
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "wall_time_s": round(wall_seconds, 2),
        "python": platform.python_version(),
    }


def print_summary(run_dir: Path, metrics: dict) -> None:
    """Short console summary; the full numbers are in metrics.json."""
    overall, funnel, api = metrics["overall"], metrics["funnel"], metrics["api"]
    print(f"\nRun saved to {run_dir}/")
    print(f"  scored {metrics['n_scored']}/{metrics['n_rows']} (load errors: {metrics['n_load_errors']})")
    print(f"  TP={overall['tp']} FP={overall['fp']} TN={overall['tn']} FN={overall['fn']}  "
          f"precision={overall['precision']} recall={overall['recall']} f1={overall['f1']}")
    print(f"  reached stage 2: {funnel['reached_stage2']} ({funnel['pct_reaching_stage2']}%), "
          f"API calls: {api['api_calls_this_run']}, cache hits: {api['cache_hits']}, "
          f"est. ${metrics['cost']['usd_per_1m_posts']} per 1M posts")


def main() -> None:
    """Run the eval and write the run folder."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    load_dotenv(Path(".env"), override=True)
    args = parse_args()
    rows = read_rows(args.data, args.ids)
    client = login_if_needed(rows)
    judge = None if args.no_llm else Judge.from_env()
    labeler = PolicyProposalLabeler(client, args.inputs, judge=judge, use_llm=not args.no_llm)

    started = datetime.now(timezone.utc)
    run_dir = new_run_dir(args.label, datetime.now())
    tracemalloc.start()
    clock = time.perf_counter()
    records = []
    for index, row in enumerate(rows, start=1):
        records.append(evaluate_row(labeler, client, row, args.data.parent))
        print(f"[{index}/{len(rows)}] {row['id']}: {records[-1]['outcome']}", flush=True)
    wall_seconds = time.perf_counter() - clock
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    metrics = {
        "run_id": run_dir.name,
        **compute_metrics(records, read_json(PAID_RATES_FILE), peak),
    }
    manifest = build_manifest(args, run_dir, judge, rows, records, started, wall_seconds)
    write_run(run_dir, manifest, records, metrics)
    print_summary(run_dir, metrics)
    if manifest["git_dirty"]:
        print("  WARNING: code had uncommitted changes; commit first so git_sha identifies this run.")


if __name__ == "__main__":
    main()
