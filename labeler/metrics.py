"""Metrics computed from decision records (one dict per post, as in decisions.jsonl).

Pure functions over saved records, so the same code serves evaluate.py and
anything that re-reads a run later. A record is "positive" when the label is
in its expected / predicted lists.
"""

import math
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional

from labeler import LABEL
OUTCOME_ERROR = "ERROR"


def outcome(expected: List[str], predicted: List[str]) -> str:
    """TP / FP / TN / FN for the single label."""
    is_expected, is_predicted = LABEL in expected, LABEL in predicted
    if is_expected:
        return "TP" if is_predicted else "FN"
    return "FP" if is_predicted else "TN"


def confusion(outcomes: Iterable[str]) -> Dict[str, int]:
    """Count outcomes into a confusion matrix (errors excluded)."""
    counts = Counter(outcomes)
    return {key: counts.get(key.upper(), 0) for key in ("tp", "fp", "tn", "fn")}


def safe_ratio(numerator: float, denominator: float) -> Optional[float]:
    """numerator / denominator, or None when undefined (reported as null, not 0)."""
    return round(numerator / denominator, 4) if denominator else None


def classification_rates(matrix: Dict[str, int]) -> Dict[str, Optional[float]]:
    """Accuracy, precision, recall and F1 from a confusion matrix."""
    tp, fp, tn, fn = matrix["tp"], matrix["fp"], matrix["tn"], matrix["fn"]
    precision = safe_ratio(tp, tp + fp)
    recall = safe_ratio(tp, tp + fn)
    f1 = safe_ratio(2 * precision * recall, precision + recall) if precision and recall else None
    return {
        "n": tp + fp + tn + fn,
        "accuracy": safe_ratio(tp + tn, tp + fp + tn + fn),
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def scored(records: List[dict]) -> List[dict]:
    """Records that count toward metrics (posts that loaded)."""
    return [record for record in records if record["outcome"] != OUTCOME_ERROR]


def summarize(records: List[dict], outcome_key: str = "outcome") -> dict:
    """Confusion matrix plus rates for a group of records."""
    matrix = confusion(record[outcome_key] for record in records)
    return {**matrix, **classification_rates(matrix)}


def grouped(records: List[dict], key: str, outcome_key: str = "outcome") -> Dict[str, dict]:
    """`summarize` per value of `key` (e.g. category, source)."""
    groups = defaultdict(list)
    for record in records:
        groups[record[key]].append(record)
    return {name: summarize(group, outcome_key) for name, group in sorted(groups.items())}


def stage1_only_outcome(record: dict) -> str:
    """What the outcome would be if every Stage 1 flag became a label (the ablation)."""
    predicted = [LABEL] if record["stage1"]["flagged"] else []
    return outcome(record["expected"], predicted)


def percentile(values: List[float], fraction: float) -> Optional[float]:
    """Linear-interpolated percentile (fraction in [0, 1]); None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower, upper = math.floor(position), math.ceil(position)
    value = ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)
    return round(value, 4)


def latency_summary(values: List[float]) -> dict:
    """p50 / p95 / mean / max / n for a list of seconds."""
    return {
        "n": len(values),
        "p50": percentile(values, 0.5),
        "p95": percentile(values, 0.95),
        "mean": round(sum(values) / len(values), 4) if values else None,
        "max": round(max(values), 4) if values else None,
    }


def funnel(records: List[dict]) -> dict:
    """How many posts each rule removed and how many reached Stage 2."""
    total = len(records)
    reached = sum(record["reached_stage2"] for record in records)
    skips = Counter(record["stage1"]["skip_reason"] for record in records if record["stage1"]["skip_reason"])
    return {
        "n": total,
        "skipped": dict(sorted(skips.items())),
        "flagged_stage1": sum(record["stage1"]["flagged"] for record in records),
        "reached_stage2": reached,
        "pct_reaching_stage2": safe_ratio(100 * reached, total),
        "stage2_errors": sum(bool(record["stage2"] and record["stage2"]["error"]) for record in records),
    }


def stage_latencies(records: List[dict]) -> dict:
    """Latency per stage in this run, plus `llm_call`: the pure API latency of each
    successful Stage 2 call (from the original call, so also known on cache hits)."""
    by_stage = defaultdict(list)
    for record in records:
        for stage, seconds in record["latency_s"].items():
            by_stage[stage].append(seconds)
        if record["stage2"] and record["stage2"]["call_latency_s"] is not None:
            by_stage["llm_call"].append(record["stage2"]["call_latency_s"])
    return {stage: latency_summary(values) for stage, values in sorted(by_stage.items())}


def overhead_summary(records: List[dict], field_name: str) -> dict:
    """Total / affected posts / mean for a per-judgment overhead (retry backoff or RPM pacing)."""
    values = [record["stage2"][field_name] for record in records if record["stage2"]]
    affected = [value for value in values if value > 0]
    return {
        "total": round(sum(values), 3),
        "posts_affected": len(affected),
        "mean_per_stage2_post": round(sum(values) / len(values), 3) if values else None,
        "max": round(max(values), 3) if values else None,
    }


def api_usage(records: List[dict]) -> dict:
    """Provider calls made this run, cache hits, fallbacks, and tokens of the judgments used."""
    judged = [record["stage2"] for record in records if record["stage2"]]
    tokens = {kind: sum(result[f"{kind}_tokens"] for result in judged) for kind in ("input", "output", "thought")}
    return {
        "stage2_posts": len(judged),
        "api_calls_this_run": sum(result["attempts"] for result in judged),
        "cache_hits": sum(result["cache_hit"] for result in judged),
        "fallback_used": sum(result["fallback_used"] for result in judged),
        "models_used": dict(Counter(result["model_used"] for result in judged if result["model_used"])),
        "providers_used": dict(Counter(result["provider"] for result in judged)),
        "tokens": tokens,
        "mean_tokens_per_stage2_post": {
            kind: (round(total / len(judged), 1) if judged else None) for kind, total in tokens.items()
        },
    }


def judgment_cost_usd(result: dict, rates: dict) -> Optional[float]:
    """Paid-tier cost of one judgment; None if the model has no listed rate."""
    rate = rates.get("models", {}).get(result["model_used"])
    if rate is None:
        return None
    output = result["output_tokens"] + result["thought_tokens"]  # thinking is billed as output
    return (result["input_tokens"] * rate["input"] + output * rate["output"]) / 1_000_000


def cost_estimate(records: List[dict], rates: dict) -> dict:
    """Estimated $ per 1M posts at paid rates, using the tokens of each judgment used.

    Cost per post averages over *all* evaluated posts, so it reflects how many
    posts Stage 1 lets through.
    """
    judged = [record["stage2"] for record in records if record["stage2"] and record["stage2"]["model_used"]]
    costs = [judgment_cost_usd(result, rates) for result in judged]
    unpriced = sorted({result["model_used"] for result, cost in zip(judged, costs) if cost is None})
    total = sum(cost for cost in costs if cost is not None)
    per_post = total / len(records) if records else None
    return {
        "rates_source": rates.get("source"),
        "rates_retrieved": rates.get("retrieved"),
        "rates_used": {model: rates["models"][model] for model in sorted({r["model_used"] for r in judged})
                       if model in rates.get("models", {})},
        "usd_judged_posts_total": round(total, 6),
        "usd_per_post": round(per_post, 8) if per_post is not None else None,
        "usd_per_1m_posts": round(per_post * 1_000_000, 2) if per_post is not None else None,
        "unpriced_models": unpriced,
    }


def has_image(record: dict) -> bool:
    """True if the loaded post showed at least one image (so Stage 2 could run on it)."""
    return bool(record.get("n_images"))


def with_image_subset(records: List[dict]) -> dict:
    """Metrics restricted to posts with an image: where Stage 2 actually runs.

    Posts without an image are out of scope by the no-image rule (plan §2 item 7) and are
    always correctly unlabeled hard negatives, so they inflate overall accuracy; this block
    shows performance where the decision is non-trivial. `without_image` reports their count.
    """
    subset = [record for record in records if has_image(record)]
    without = [record for record in records if not has_image(record)]
    with_s1 = [{**record, "s1": stage1_only_outcome(record)} for record in subset]
    return {
        "n": len(subset),
        "overall": summarize(subset),
        "per_category": grouped(subset, "category"),
        "ablation_stage1_only": summarize(with_s1, "s1"),
        "without_image": {"n": len(without), "outcomes": dict(Counter(r["outcome"] for r in without))},
    }


def compute_metrics(records: List[dict], rates: dict, peak_memory_bytes: int) -> dict:
    """Everything metrics.json holds (except run identity, added by the caller)."""
    usable = scored(records)
    return {
        "n_rows": len(records),
        "n_scored": len(usable),
        "n_load_errors": len(records) - len(usable),
        "post_origins": dict(Counter(record.get("post_origin") or "load_error" for record in records)),
        "overall": summarize(usable),
        "per_category": grouped(usable, "category"),
        "per_source": grouped(usable, "source"),
        "ablation_stage1_only": {
            "overall": summarize([{**r, "s1": stage1_only_outcome(r)} for r in usable], "s1"),
            "per_category": grouped([{**r, "s1": stage1_only_outcome(r)} for r in usable], "category", "s1"),
        },
        "with_image_subset": with_image_subset(usable),
        "funnel": funnel(usable),
        "latency_s": stage_latencies(usable),
        "llm_retry_overhead_s": overhead_summary(usable, "retry_overhead_s"),
        "llm_pacing_wait_s": overhead_summary(usable, "pacing_wait_s"),
        "peak_memory_mb": round(peak_memory_bytes / 1_000_000, 2),
        "api": api_usage(usable),
        "cost": cost_estimate(usable, rates),
    }
