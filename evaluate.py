"""Evaluate the labeler on data.csv and save a reproducible run folder (plan §6, §6.1).

    python evaluate.py --label baseline              # full pipeline on the dev split (default)
    python evaluate.py --label stage1-only --no-llm  # ablation: Stage 1 flags become labels
    python evaluate.py --label smoke --ids syn-001 real-002
    python evaluate.py --label final --split test --final-test   # once, at the very end

Tuning happens on dev only. Scoring test (or all) needs --final-test and is
refused if a saved run already scored test rows, unless --rescore-test is given
(log why in results/ITERATION_LOG.md).

Writes results/runs/<YYYYMMDD-HHMM>_<label>/ with manifest.json, decisions.jsonl,
metrics.json and errors.csv. Commit the folder (and cache/) with the change it
measures. Nothing is ever posted or labeled on Bluesky.

Real posts are snapshotted to cache/posts/<id>/ on first load and read from
there if the live post is gone (or no Bluesky login is set). If the LLM quota
runs out, the run stops cleanly without writing a run folder; rerunning
resumes from cache. With LLM_PROVIDER_FALLBACK=ollama it instead finishes on
the local model and records the switch in the manifest and per post.
"""

import argparse
import csv
from collections import Counter
import json
import logging
import os
import platform
import sys
import time
import tracemalloc
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple

from atproto import Client
from dotenv import load_dotenv

from labeler.dataset import SPLIT_ALL, SPLIT_DEV, SPLIT_TEST, select_split, split_counts
from labeler.dataset import read_rows as read_dataset
from labeler.llm_judge import PROMPT_VERSION, Judge, QuotaExhausted
from labeler.loader import SOURCE_REAL, load_post
from labeler.snapshots import PostSnapshots
from labeler.usage import DailyUsage, quota_day
from labeler.metrics import OUTCOME_ERROR, compute_metrics, outcome
from labeler.run_artifacts import (
    MANIFEST_FILE,
    MODE_FULL,
    MODE_STAGE1_ONLY,
    directory_sha256,
    file_sha256,
    RUNS_DIR,
    git_state,
    list_runs,
    new_run_dir,
    read_json,
    write_run,
)
from labeler.signals import FLAG_RULE_VERSION
from policy_proposal_labeler import PolicyProposalLabeler

PAID_RATES_FILE = Path("results/paid_rates.json")
EXIT_QUOTA_EXHAUSTED = 3
logger = logging.getLogger("evaluate")


def parse_args() -> argparse.Namespace:
    """Command-line options."""
    parser = argparse.ArgumentParser(description="Evaluate the labeler and save a run folder.")
    parser.add_argument("--label", required=True, help="short run name, e.g. baseline, prompt-v2")
    parser.add_argument("--data", type=Path, default=Path("data.csv"))
    parser.add_argument("--inputs", type=Path, default=Path("labeler-inputs"))
    parser.add_argument("--no-llm", action="store_true", help="Stage 1 only (ablation)")
    parser.add_argument("--split", choices=[SPLIT_DEV, SPLIT_TEST, SPLIT_ALL], default=SPLIT_DEV,
                        help="which data.csv split to evaluate (default: dev)")
    parser.add_argument("--final-test", action="store_true", help="required to score the test (or all) split")
    parser.add_argument("--rescore-test", action="store_true", help="allow scoring test again (log why)")
    parser.add_argument("--ids", nargs="*", help="only evaluate these row ids (within the split)")
    parser.add_argument("--notes", default="", help="free-text note stored in the manifest")
    parser.add_argument("--runs-dir", type=Path, default=RUNS_DIR,
                        help="where to write the run folder (default results/runs; demos use a temp dir)")
    return parser.parse_args()


def read_split_rows(path: Path, split: str, ids: Optional[List[str]]) -> List[dict]:
    """data.csv rows of one split, optionally restricted to some ids (ids outside the split are an error)."""
    rows = select_split(read_dataset(path), split)
    if ids:
        unknown = set(ids) - {row["id"] for row in rows}
        if unknown:
            raise SystemExit(f"Ids not in the {split} split: {sorted(unknown)}")
        rows = [row for row in rows if row["id"] in ids]
    return rows


def previous_test_runs(runs_dir: Path = RUNS_DIR) -> List[str]:
    """Saved runs that scored any test rows (split test or all)."""
    runs = []
    for run in list_runs(runs_dir, mode=None):
        if read_json(run / MANIFEST_FILE).get("split") in (SPLIT_TEST, SPLIT_ALL):
            runs.append(run.name)
    return runs


def check_test_guard(args) -> None:
    """Test is scored once, at the end: require --final-test, refuse a second time without --rescore-test."""
    if args.split == SPLIT_DEV:
        return
    if not args.final_test:
        raise SystemExit(f"--split {args.split} scores test rows. Tune on dev; pass --final-test only for "
                         "the final, once-only test evaluation (plan §6).")
    earlier = previous_test_runs()
    if earlier and not args.rescore_test:
        raise SystemExit(f"Test rows were already scored in {earlier}. Pass --rescore-test (and log why "
                         "in results/ITERATION_LOG.md) to score them again.")


def login_if_needed(rows: List[dict]) -> Optional[Client]:
    """Log in to Bluesky only when real posts must be fetched.

    Without credentials, real posts come from their snapshots (cache/posts/).
    """
    if not any(row["source"] == SOURCE_REAL for row in rows):
        return None
    if not os.getenv("USERNAME") or not os.getenv("PW"):
        print("No Bluesky credentials: real posts will be read from cache/posts/ snapshots.")
        return None
    client = Client()
    client.login(os.getenv("USERNAME"), os.getenv("PW"))
    return client


def evaluate_row(labeler: PolicyProposalLabeler, client: Optional[Client], row: dict, base_dir: Path,
                 snapshots: Optional[PostSnapshots] = None) -> dict:
    """Load, decide and record one row. Load failures are recorded, never dropped.

    QuotaExhausted from Stage 2 propagates to the caller (stop or switch provider).
    """
    record = {
        "id": row["id"],
        "category": row["category"],
        "source": row["source"],
        "url": row.get("url") or None,
        "expected": json.loads(row["expected_labels"]),
    }
    start = time.perf_counter()
    try:
        post = load_post(client, row, base_dir, snapshots)
    except Exception as error:  # deleted post, missing image, network: record and move on
        logger.error("Could not load %s: %s", row["id"], error)
        return {
            **record, "predicted": [], "outcome": OUTCOME_ERROR, "load_error": f"{type(error).__name__}: {error}",
            "post_origin": None,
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
        "post_origin": post.origin,
        "n_images": len(post.images),
        "has_video": post.has_video,
        "stage1": decision.stage1.to_dict(),
        "reached_stage2": decision.reached_stage2,
        "stage2": decision.stage2.to_dict() if decision.stage2 else None,
        "latency_s": {stage: round(seconds, 4) for stage, seconds in latency.items()},
    }


def build_manifest(args, run_dir: Path, judge: Optional[Judge], rows: List[dict], records: List[dict],
                   started: datetime, wall_seconds: float, provider_switch: Optional[dict]) -> dict:
    """Everything needed to know exactly what produced this run.

    `model` / `provider` are what was configured; `models_answered` /
    `providers_used` count what actually answered each Stage 2 post.
    """
    judged = [record["stage2"] for record in records if record["stage2"]]
    providers_used = Counter(result["provider"] for result in judged)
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
        "models_answered": dict(Counter(f"{r['provider']}:{r['model_used']}" for r in judged if r["model_used"])),
        "providers_used": dict(providers_used),
        "mixed_providers": len(providers_used) > 1,
        "provider_switch": provider_switch,
        "max_rpm": judge.rate_limiter.max_per_minute if judge and judge.rate_limiter else None,
        "llm_usage_today": DailyUsage().read().get(quota_day(), {}),
        "post_origins": {record["id"]: record.get("post_origin") or "load_error" for record in records},
        "prompt_version": PROMPT_VERSION,
        "flag_rule_version": FLAG_RULE_VERSION,
        "data_file": str(args.data),
        "data_sha256": file_sha256(args.data),
        "inputs_dir": str(args.inputs),
        "inputs_sha256": directory_sha256(args.inputs),
        "split": args.split,
        "split_counts": split_counts(rows),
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


def switch_provider(labeler: PolicyProposalLabeler, quota: QuotaExhausted, row_id: str) -> Optional[dict]:
    """Swap in LLM_PROVIDER_FALLBACK's judge after a quota stop; returns the switch record, or None."""
    fallback = (os.getenv("LLM_PROVIDER_FALLBACK") or "").strip().lower()
    if not fallback or fallback == labeler.judge.provider:
        return None
    old_judge = labeler.judge
    labeler.judge = Judge.from_env(provider=fallback, cache=old_judge.cache, usage=old_judge.usage)
    switch = {
        "at_row": row_id,
        "from": f"{old_judge.provider}:{old_judge.model}",
        "to": f"{labeler.judge.provider}:{labeler.judge.model}",
        "reason": str(quota)[:500],
    }
    print(f"\n  !!! QUOTA EXHAUSTED on {switch['from']} at {row_id}. Switching to {switch['to']} "
          f"(LLM_PROVIDER_FALLBACK) for the rest of this run. Recorded per post and in the manifest.\n")
    return switch


def stop_for_quota(quota: QuotaExhausted, rows: List[dict], index: int) -> None:
    """Explain the clean stop and exit; judged posts are already cached."""
    left = len(rows) - index
    print(f"\nQuota exhausted for {quota.provider}:{quota.model} at row {rows[index]['id']}.")
    print(f"  {index} of {len(rows)} rows done, {left} left. Every verdict so far is cached in cache/llm/,")
    print("  so rerunning the same command after the quota resets (midnight Pacific) resumes from cache.")
    print("  No run folder was written: a partial run would skew the metrics.")
    print("  To finish now on a local model instead, set LLM_PROVIDER_FALLBACK=ollama in .env.")
    sys.exit(EXIT_QUOTA_EXHAUSTED)


def evaluate_rows(labeler: PolicyProposalLabeler, client: Optional[Client], rows: List[dict], base_dir: Path,
                  snapshots: Optional[PostSnapshots]) -> Tuple[List[dict], Optional[dict]]:
    """Evaluate every row in order. On QuotaExhausted, switch provider once (if configured)
    and retry that row, or stop cleanly. Returns (records, provider_switch)."""
    records, provider_switch, index = [], None, 0
    while index < len(rows):
        row = rows[index]
        try:
            record = evaluate_row(labeler, client, row, base_dir, snapshots)
        except QuotaExhausted as quota:
            switch = None if provider_switch else switch_provider(labeler, quota, row["id"])
            if switch is None:
                stop_for_quota(quota, rows, index)
            provider_switch = switch
            continue  # retry this row on the new provider
        records.append(record)
        index += 1
        origin = f" [{record['post_origin']}]" if record.get("post_origin") == "snapshot" else ""
        print(f"[{index}/{len(rows)}] {row['id']}: {record['outcome']}{origin}", flush=True)
    return records, provider_switch


def main() -> None:
    """Run the eval and write the run folder."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    load_dotenv(Path(".env"), override=True)
    args = parse_args()
    check_test_guard(args)
    rows = read_split_rows(args.data, args.split, args.ids)
    client = login_if_needed(rows)
    judge = None if args.no_llm else Judge.from_env()
    labeler = PolicyProposalLabeler(client, args.inputs, judge=judge, use_llm=not args.no_llm)
    snapshots = PostSnapshots()

    started = datetime.now(timezone.utc)
    tracemalloc.start()
    clock = time.perf_counter()
    records, provider_switch = evaluate_rows(labeler, client, rows, args.data.parent, snapshots)
    wall_seconds = time.perf_counter() - clock
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    run_dir = new_run_dir(args.label, datetime.now(), args.runs_dir)
    metrics = {
        "run_id": run_dir.name,
        **compute_metrics(records, read_json(PAID_RATES_FILE), peak),
    }
    manifest = build_manifest(args, run_dir, judge, rows, records, started, wall_seconds, provider_switch)
    write_run(run_dir, manifest, records, metrics)
    print_summary(run_dir, metrics)
    if manifest["git_dirty"]:
        print("  WARNING: code had uncommitted changes; commit first so git_sha identifies this run.")
    if manifest["mixed_providers"]:
        print(f"  WARNING: mixed providers {manifest['providers_used']}; see manifest provider_switch.")


if __name__ == "__main__":
    main()
