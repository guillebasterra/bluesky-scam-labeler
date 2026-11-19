"""Print report-ready Markdown tables from one saved run (reads results/runs/ only).

    python -m scripts.run_tables <run_id>

Used to write docs/TEAM_HANDOFF.md: every number comes straight from the run's
metrics.json / manifest.json, with the run ID printed next to each table.
"""

import argparse

from labeler.run_artifacts import MANIFEST_FILE, METRICS_FILE, RUNS_DIR, read_json

RATE_KEYS = ("precision", "recall", "f1", "accuracy")


def fmt(value) -> str:
    """Rates as 0.000, None as n/a."""
    if value is None:
        return "n/a"
    return f"{value:.3f}" if isinstance(value, float) else str(value)


def confusion_table(overall: dict) -> str:
    return "\n".join([
        "| | labeled | not labeled |", "|---|---|---|",
        f"| **should label** | TP {overall['tp']} | FN {overall['fn']} |",
        f"| **should not** | FP {overall['fp']} | TN {overall['tn']} |",
    ])


def rates_table(rows: list) -> str:
    """rows: [(name, summary_dict)]"""
    lines = ["| | n | precision | recall | F1 | accuracy |", "|---|---|---|---|---|---|"]
    for name, summary in rows:
        lines.append(f"| {name} | {summary['n']} | " + " | ".join(fmt(summary[k]) for k in RATE_KEYS[:3])
                     + f" | {fmt(summary['accuracy'])} |")
    return "\n".join(lines)


def category_table(per_category: dict, subset: dict) -> str:
    lines = ["| category | n | TP | FP | TN | FN | accuracy | with-image n | with-image FP | with-image FN |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for category, s in per_category.items():
        w = subset.get(category, {"n": 0, "fp": 0, "fn": 0})
        lines.append(f"| `{category}` | {s['n']} | {s['tp']} | {s['fp']} | {s['tn']} | {s['fn']} | {fmt(s['accuracy'])} "
                     f"| {w['n']} | {w['fp']} | {w['fn']} |")
    return "\n".join(lines)


def mapping_text(mapping: dict) -> str:
    """{'no-image': 3} -> 'no-image 3' (readable in a report)."""
    return ", ".join(f"{key} {value}" for key, value in mapping.items()) or "none"


def rates_text(rates_used: dict) -> str:
    """Paid rates as '$0.30 in / $2.50 out per 1M tokens (model)'."""
    return "; ".join(f"${r['input']:.2f} in / ${r['output']:.2f} out per 1M tokens ({model})" for model, r in rates_used.items())


def efficiency_table(metrics: dict) -> str:
    latency, funnel, api, cost = metrics["latency_s"], metrics["funnel"], metrics["api"], metrics["cost"]
    lines = ["| measure | value |", "|---|---|"]
    for stage, label in (("load", "load post"), ("stage1", "Stage 1 (signals)"), ("stage2", "Stage 2 (this run, incl. cache)"),
                         ("llm_call", "LLM call, pure API time")):
        if stage in latency:
            lines.append(f"| latency {label}: p50 / p95 | {latency[stage]['p50']:.3f} s / {latency[stage]['p95']:.3f} s (n={latency[stage]['n']}) |")
    retry, pacing = metrics.get("llm_retry_overhead_s", {}), metrics.get("llm_pacing_wait_s", {})
    lines += [
        f"| retry/backoff overhead (total s, posts affected) | {retry.get('total')} s, {retry.get('posts_affected')} |",
        f"| RPM pacing waits (total s) | {pacing.get('total')} s |",
        f"| posts reaching Stage 2 | {funnel['reached_stage2']} of {funnel['n']} ({funnel['pct_reaching_stage2']:.1f}%) |",
        f"| removed by scope rules | {mapping_text(funnel['skipped'])} |",
        f"| Stage 2 errors | {funnel['stage2_errors']} |",
        f"| API calls made in this run / cache hits | {api['api_calls_this_run']} / {api['cache_hits']} |",
        f"| models that answered (posts) | {mapping_text(api['models_used'])} |",
        f"| tokens (input / output / thinking) | {api['tokens']['input']} / {api['tokens']['output']} / {api['tokens']['thought']} |",
        f"| mean tokens per Stage 2 post (in / out) | {api['mean_tokens_per_stage2_post']['input']} / {api['mean_tokens_per_stage2_post']['output']} |",
        f"| peak memory (tracemalloc) | {metrics['peak_memory_mb']} MB |",
        f"| est. cost per 1M posts at paid rates | ${cost['usd_per_1m_posts']} ({rates_text(cost['rates_used'])}, retrieved {cost['rates_retrieved']}) |",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Report tables from one saved run.")
    parser.add_argument("run_id")
    run = RUNS_DIR / parser.parse_args().run_id
    metrics, manifest = read_json(run / METRICS_FILE), read_json(run / MANIFEST_FILE)
    subset = metrics["with_image_subset"]
    print(f"### Run `{run.name}`: split {manifest['split']}, {manifest['row_count']} rows, prompt "
          f"{manifest['prompt_version']}, flag rule {manifest['flag_rule_version']}, model {manifest['models_answered']}, "
          f"commit {manifest['git_sha'][:7]} (dirty: {manifest['git_dirty']})\n")
    print(f"Confusion matrix (run `{run.name}`):\n\n{confusion_table(metrics['overall'])}\n")
    print(f"Headline rates (run `{run.name}`):\n")
    print(rates_table([
        ("full pipeline, all posts", metrics["overall"]),
        ("full pipeline, posts with an image", subset["overall"]),
        ("Stage 1 only, all posts", metrics["ablation_stage1_only"]["overall"]),
        ("Stage 1 only, posts with an image", subset["ablation_stage1_only"]),
    ]) + "\n")
    print(f"Posts without an image: {subset['without_image']}\n")
    print(f"Per category (run `{run.name}`):\n\n{category_table(metrics['per_category'], subset['per_category'])}\n")
    print(f"Per source (run `{run.name}`):\n\n" + rates_table(list(metrics["per_source"].items())) + "\n")
    print(f"Efficiency (run `{run.name}`):\n\n{efficiency_table(metrics)}\n")


if __name__ == "__main__":
    main()
