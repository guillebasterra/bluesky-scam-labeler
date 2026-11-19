"""Tests for metrics computed from decision records and for run-folder artifacts."""

import csv
import json
from datetime import datetime

import pytest

from labeler import LABEL
from labeler.metrics import (
    classification_rates,
    compute_metrics,
    confusion,
    cost_estimate,
    outcome,
    percentile,
)
from labeler.run_artifacts import (
    MODE_FULL,
    MODE_STAGE1_ONLY,
    directory_sha256,
    latest_run,
    list_runs,
    new_run_dir,
    read_decisions,
    slugify,
    write_run,
)

RATES = {"source": "test", "models": {"flash": {"input": 1.0, "output": 10.0}}}


def make_record(row_id, category, expected, predicted, flagged=None, stage2=None, skip=None, error=None):
    """A decisions.jsonl-shaped record."""
    flagged = bool(predicted) if flagged is None else flagged
    return {
        "id": row_id,
        "category": category,
        "source": "synthetic",
        "url": None,
        "expected": [LABEL] if expected else [],
        "predicted": [LABEL] if predicted else [],
        "outcome": "ERROR" if error else outcome([LABEL] if expected else [], [LABEL] if predicted else []),
        "load_error": error,
        "n_images": 1,
        "stage1": None if error else {
            "flagged": flagged, "skip_reason": skip, "flag_reasons": [], "political_figures": [],
            "financial_terms": [], "wallets": [], "calls_to_action": [], "links": [],
        },
        "reached_stage2": stage2 is not None,
        "stage2": stage2,
        "latency_s": {"load": 0.1, "stage1": 0.001, **({"stage2": 2.0} if stage2 else {})},
    }


def make_stage2(cache_hit=False, error=None, model="flash"):
    return {
        "judgment": None if error else {"rationale": "because"}, "model_used": model,
        "cache_hit": cache_hit, "attempts": 0 if cache_hit else 1, "fallback_used": False,
        "provider": "gemini", "call_latency_s": 2.0, "attempt_latencies_s": [2.0],
        "retry_overhead_s": 0.0 if cache_hit else 3.5, "pacing_wait_s": 1.0, "total_latency_s": 6.5,
        "input_tokens": 1000, "output_tokens": 100, "thought_tokens": 0, "error": error,
    }


# --- metrics ----------------------------------------------------------------


def test_outcome():
    assert outcome([LABEL], [LABEL]) == "TP"
    assert outcome([], [LABEL]) == "FP"
    assert outcome([], []) == "TN"
    assert outcome([LABEL], []) == "FN"


def test_rates_from_confusion():
    rates = classification_rates({"tp": 3, "fp": 1, "tn": 5, "fn": 1})
    assert rates == {"n": 10, "accuracy": 0.8, "precision": 0.75, "recall": 0.75, "f1": 0.75}


def test_rates_undefined_are_none_not_zero():
    rates = classification_rates({"tp": 0, "fp": 0, "tn": 4, "fn": 0})
    assert rates["precision"] is None and rates["recall"] is None and rates["f1"] is None
    assert rates["accuracy"] == 1.0


def test_confusion_ignores_errors():
    assert confusion(["TP", "FP", "ERROR"]) == {"tp": 1, "fp": 1, "tn": 0, "fn": 0}


def test_percentile():
    assert percentile([1, 2, 3, 4, 5], 0.5) == 3
    assert percentile([1, 2], 0.95) == pytest.approx(1.95)
    assert percentile([], 0.5) is None


def test_compute_metrics_end_to_end():
    records = [
        make_record("p1", "positive", True, True, stage2=make_stage2()),
        make_record("p2", "positive", True, False, flagged=True, stage2=make_stage2(cache_hit=True)),
        make_record("n1", "hn-parody", False, True, stage2=make_stage2()),
        make_record("n2", "hn-parody", False, False, skip="no-image"),
        make_record("e1", "positive", True, False, error="deleted"),
    ]
    metrics = compute_metrics(records, RATES, peak_memory_bytes=5_000_000)

    assert metrics["n_rows"] == 5 and metrics["n_scored"] == 4 and metrics["n_load_errors"] == 1
    assert metrics["overall"]["tp"] == 1 and metrics["overall"]["fn"] == 1 and metrics["overall"]["fp"] == 1
    assert metrics["per_category"]["hn-parody"]["fp"] == 1
    # Stage 1 alone would also have labeled p2 (flagged), turning its FN into a TP.
    assert metrics["ablation_stage1_only"]["overall"]["tp"] == 2
    assert metrics["funnel"]["reached_stage2"] == 3
    assert metrics["funnel"]["skipped"] == {"no-image": 1}
    assert metrics["api"]["api_calls_this_run"] == 2 and metrics["api"]["cache_hits"] == 1
    assert metrics["latency_s"]["llm_call"]["n"] == 3
    assert metrics["latency_s"]["llm_call"]["p50"] == 2.0  # pure call time, not total
    assert metrics["llm_retry_overhead_s"] == {"total": 7.0, "posts_affected": 2,
                                               "mean_per_stage2_post": 2.333, "max": 3.5}
    assert metrics["llm_pacing_wait_s"]["total"] == 3.0
    assert metrics["api"]["providers_used"] == {"gemini": 3}
    assert metrics["peak_memory_mb"] == 5.0


def test_with_image_subset_excludes_no_image_posts():
    records = [
        make_record("p1", "positive", True, True, stage2=make_stage2()),
        make_record("n1", "hn-parody", False, True, stage2=make_stage2()),
        make_record("t1", "hn-no-synthetic-media", False, False, skip="no-image"),
        make_record("t2", "hn-political-neutral", False, False, skip="no-image"),
    ]
    for record in records[2:]:
        record["n_images"] = 0
    subset = compute_metrics(records, RATES, 0)["with_image_subset"]
    assert subset["n"] == 2
    assert subset["overall"]["tn"] == 0 and subset["overall"]["fp"] == 1
    assert subset["overall"]["accuracy"] == 0.5  # vs 0.75 overall: the trivial TNs are gone
    assert set(subset["per_category"]) == {"positive", "hn-parody"}
    assert subset["without_image"] == {"n": 2, "outcomes": {"TN": 2}}
    assert subset["ablation_stage1_only"]["tp"] == 1


def test_cost_counts_tokens_of_cached_judgments_too():
    records = [
        make_record("a", "positive", True, True, stage2=make_stage2(cache_hit=True)),
        make_record("b", "hn-parody", False, False),
    ]
    cost = cost_estimate(records, RATES)
    # (1000 * $1 + 100 * $10) / 1M = $0.002 for one judgment, averaged over 2 posts.
    assert cost["usd_judged_posts_total"] == pytest.approx(0.002)
    assert cost["usd_per_1m_posts"] == pytest.approx(1000.0)


def test_cost_flags_unpriced_models():
    records = [make_record("a", "positive", True, True, stage2=make_stage2(model="mystery"))]
    assert cost_estimate(records, RATES)["unpriced_models"] == ["mystery"]


# --- run artifacts ----------------------------------------------------------


def test_slugify():
    assert slugify("Prompt v2: stricter Q1!") == "prompt-v2-stricter-q1"


def test_new_run_dir_naming_and_collisions(tmp_path):
    now = datetime(2026, 11, 18, 14, 5)
    first = new_run_dir("baseline", now, tmp_path)
    second = new_run_dir("baseline", now, tmp_path)
    assert first.name == "20261118-1405_baseline"
    assert second.name == "20261118-1405_baseline-2"


def test_directory_sha256_changes_with_content(tmp_path):
    (tmp_path / "a.csv").write_text("x")
    before = directory_sha256(tmp_path)
    (tmp_path / "a.csv").write_text("y")
    assert directory_sha256(tmp_path) != before


def write_fake_run(runs_dir, name, mode, records):
    run_dir = runs_dir / name
    run_dir.mkdir(parents=True)
    write_run(run_dir, {"run_id": name, "mode": mode}, records, {"run_id": name})
    return run_dir


def test_write_run_artifacts(tmp_path):
    records = [
        make_record("p1", "positive", True, False, flagged=True, stage2=make_stage2()),
        make_record("n1", "hn-parody", False, False),
        make_record("e1", "positive", True, False, error="deleted"),
    ]
    run_dir = write_fake_run(tmp_path, "20261118-1405_t", MODE_FULL, records)

    assert sorted(p.name for p in run_dir.iterdir()) == [
        "decisions.jsonl", "errors.csv", "manifest.json", "metrics.json",
    ]
    assert [r["id"] for r in read_decisions(run_dir)] == ["p1", "n1", "e1"]
    with open(run_dir / "errors.csv", newline="") as file:
        errors = list(csv.DictReader(file))
    assert [(row["id"], row["outcome"]) for row in errors] == [("p1", "FN"), ("e1", "ERROR")]
    assert errors[0]["rationale"] == "because"
    assert errors[1]["error"] == "deleted"
    assert json.loads((run_dir / "manifest.json").read_text())["mode"] == MODE_FULL


def test_latest_run_by_mode(tmp_path):
    write_fake_run(tmp_path, "20261118-1400_a", MODE_FULL, [])
    write_fake_run(tmp_path, "20261118-1500_b", MODE_STAGE1_ONLY, [])
    write_fake_run(tmp_path, "20261118-1600_c", MODE_FULL, [])
    assert [p.name for p in list_runs(tmp_path)] == ["20261118-1400_a", "20261118-1500_b", "20261118-1600_c"]
    assert latest_run(tmp_path, MODE_FULL).name == "20261118-1600_c"
    assert latest_run(tmp_path, MODE_STAGE1_ONLY).name == "20261118-1500_b"
    assert latest_run(tmp_path / "missing") is None
