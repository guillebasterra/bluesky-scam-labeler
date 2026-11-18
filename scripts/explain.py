"""Pretty-print one post's decision trail from a saved run (for the video demo).

    python -m scripts.explain syn-001                  # latest full run
    python -m scripts.explain real-002 --run 20261118-1430_baseline

Reads only results/runs/; never calls the labeler or any API.
"""

import argparse
import sys
import textwrap
from pathlib import Path
from typing import Optional

from labeler.run_artifacts import (
    MANIFEST_FILE,
    MODE_FULL,
    RUNS_DIR,
    latest_run,
    read_decisions,
    read_json,
)

WIDTH = 92
CRITERIA = (
    ("depicts_political_figure", "Q1a political figure shown"),
    ("likely_manipulated_or_fabricated", "Q1b manipulated / fabricated"),
    ("financial_ask", "Q2  financial lure + CTA"),
    ("claims_endorsement", "Q3  false endorsement"),
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Show one post's decision trail from a saved run.")
    parser.add_argument("id", help="data.csv row id, e.g. syn-001")
    parser.add_argument("--run", help="run folder name (default: latest full run)")
    return parser.parse_args()


def resolve_run(name: Optional[str]) -> Path:
    """The requested run folder, or the latest full run."""
    run_dir = RUNS_DIR / name if name else latest_run(mode=MODE_FULL) or latest_run(mode=None)
    if run_dir is None or not (run_dir / MANIFEST_FILE).is_file():
        sys.exit(f"No saved run found ({name or 'latest'}). Run evaluate.py first.")
    return run_dir


def heading(title: str) -> str:
    return f"\n── {title} " + "─" * max(0, WIDTH - len(title) - 4)


def wrap(text: str, indent: str = "  ") -> str:
    return textwrap.fill(text, WIDTH, initial_indent=indent, subsequent_indent=indent)


def yes_no(value) -> str:
    return {True: "yes", False: "no"}.get(value, "?")


def format_stage1(stage1: dict) -> list:
    """Signals and the Stage 1 decision."""
    if stage1["skip_reason"]:
        decision = f"OUT OF SCOPE ({stage1['skip_reason']}): never sent to Stage 2"
    elif stage1["flagged"]:
        decision = f"FLAGGED by {', '.join(stage1['flag_reasons'])} → sent to Stage 2"
    else:
        decision = "not flagged → no label"
    wallets = [f"{w['chain']} {w['address']}" for w in stage1["wallets"]]
    return [
        heading("Stage 1: signals"),
        f"  political figures : {', '.join(stage1['political_figures']) or '-'}",
        f"  financial terms   : {', '.join(stage1['financial_terms']) or '-'}",
        f"  wallets           : {', '.join(wallets) or '-'}",
        f"  calls to action   : {', '.join(stage1['calls_to_action']) or '-'}",
        f"  links             : {', '.join(stage1['links']) or '-'}",
        f"  decision          : {decision}",
    ]


def format_stage2(stage2: Optional[dict], latency: dict) -> list:
    """The LLM's per-criterion verdict and rationale."""
    lines = [heading("Stage 2: LLM judge")]
    if stage2 is None:
        return lines + ["  not run"]
    source = "cache hit" if stage2["cache_hit"] else f"{stage2['attempts']} API call(s)"
    fallback = " (fallback model)" if stage2["fallback_used"] else ""
    lines.append(f"  answered by: {stage2['provider']}:{stage2['model_used']}{fallback}, "
                 f"prompt {stage2['prompt_version']}, {source}")
    if stage2["error"]:
        return lines + [f"  ERROR: {stage2['error']} → no label (fail closed)"]
    judgment = stage2["judgment"]
    for key, description in CRITERIA:
        lines.append(f"  {description:<32}: {yes_no(judgment[key])}")
    lines.append(f"  figure: {judgment['figure_name'] or '-'}   confidence: {judgment['confidence']}")
    lines.append("  rationale:")
    lines.append(wrap(judgment["rationale"], indent="    "))
    tokens = f"{stage2['input_tokens']}/{stage2['output_tokens']}/{stage2['thought_tokens']}"
    lines.append(f"  tokens in/out/thinking: {tokens}")
    lines.append("  " + format_llm_timing(stage2))
    return lines


def format_llm_timing(stage2: dict) -> str:
    """Pure call latency with retry overhead and pacing shown separately (older runs: total only)."""
    if "call_latency_s" not in stage2:  # runs before per-attempt timing was recorded
        return f"LLM latency incl. retries: {stage2.get('llm_latency_s')}s (older run format)"
    return (f"original call: {stage2['call_latency_s']}s API   retry overhead: {stage2['retry_overhead_s']}s   "
            f"RPM pacing: {stage2['pacing_wait_s']}s   attempts: {stage2['attempt_latencies_s']}")


def format_record(record: dict, run_id: str) -> str:
    """The whole decision trail for one post."""
    verdict = "✓ correct" if record["outcome"] in ("TP", "TN") else f"✗ {record['outcome']}"
    lines = [
        f"{record['id']}  [{record['source']} · {record['category']}]   run {run_id}",
        f"  expected : {record['expected']}",
        f"  predicted: {record['predicted']}   {verdict}",
    ]
    if record["url"]:
        lines.append(f"  url      : {record['url']}")
    if record["load_error"]:
        return "\n".join(lines + [f"  LOAD ERROR: {record['load_error']}"])
    origin = record.get("post_origin") or "-"
    lines.append(f"  images: {record['n_images']}   video: {record['has_video']}   loaded from: {origin}")
    lines += format_stage1(record["stage1"])
    lines += format_stage2(record["stage2"], record["latency_s"])
    timing = ", ".join(f"{stage} {seconds:.3f}s" for stage, seconds in record["latency_s"].items())
    lines += [heading("Timing (this run)"), f"  {timing}"]
    return "\n".join(lines)


def main() -> None:
    args = parse_args()
    run_dir = resolve_run(args.run)
    records = {record["id"]: record for record in read_decisions(run_dir)}
    if args.id not in records:
        sys.exit(f"{args.id} is not in run {run_dir.name} ({len(records)} posts).")
    manifest = read_json(run_dir / MANIFEST_FILE)
    print(format_record(records[args.id], manifest["run_id"]))


if __name__ == "__main__":
    main()
