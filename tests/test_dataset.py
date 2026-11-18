"""Tests for the dev/test split, the evaluate test-set guard, and data.csv integrity."""

import json
import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

import evaluate
from labeler import LABEL
from labeler.dataset import (
    CATEGORIES,
    COLUMNS,
    POSITIVE,
    SPLIT_DEV,
    SPLIT_TEST,
    assign_splits,
    read_rows,
    select_split,
    split_counts,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA = REPO_ROOT / "data.csv"


def make_rows(category_sizes, split=""):
    return [{"id": f"{category}-{i}", "category": category, "split": split}
            for category, size in category_sizes.items() for i in range(size)]


# --- split assignment -------------------------------------------------------


def test_assign_splits_is_stratified_by_category():
    rows = make_rows({"positive": 45, "hn-parody": 15, "hn-political-neutral": 25})
    assign_splits(rows)
    counts = split_counts(rows)
    assert counts["positive"] == {"dev": 15, "test": 30}
    assert counts["hn-parody"] == {"dev": 5, "test": 10}
    assert counts["hn-political-neutral"] == {"dev": 8, "test": 17}


def test_assign_splits_never_moves_existing_rows():
    rows = make_rows({"positive": 3}, split=SPLIT_TEST)
    rows += make_rows({"positive": 6})[3:]  # ids positive-3..5, unassigned
    assign_splits(rows)
    assert [row["split"] for row in rows[:3]] == [SPLIT_TEST] * 3
    assert sum(row["split"] == SPLIT_DEV for row in rows) == 2  # round(6/3) dev, all from new rows


def test_assign_splits_is_deterministic_and_order_independent():
    first, second = make_rows({"positive": 12}), list(reversed(make_rows({"positive": 12})))
    assign_splits(first)
    assign_splits(second)
    assert {r["id"]: r["split"] for r in first} == {r["id"]: r["split"] for r in second}


def test_select_split_rejects_rows_without_split():
    with pytest.raises(ValueError):
        select_split([{"id": "x", "split": "", "category": "positive"}], SPLIT_DEV)


# --- evaluate test-set guard ------------------------------------------------


def guard_args(split, final_test=False, rescore_test=False):
    return SimpleNamespace(split=split, final_test=final_test, rescore_test=rescore_test)


def test_dev_needs_no_flag():
    evaluate.check_test_guard(guard_args("dev"))


@pytest.mark.parametrize("split", ["test", "all"])
def test_scoring_test_requires_final_flag(split):
    with pytest.raises(SystemExit):
        evaluate.check_test_guard(guard_args(split))


def test_scoring_test_twice_requires_rescore_flag(monkeypatch):
    monkeypatch.setattr(evaluate, "previous_test_runs", lambda: ["20261130-1200_final"])
    with pytest.raises(SystemExit):
        evaluate.check_test_guard(guard_args("test", final_test=True))
    evaluate.check_test_guard(guard_args("test", final_test=True, rescore_test=True))


# --- data.csv integrity -----------------------------------------------------

ROWS = read_rows(DATA)
ETH = re.compile(r"0x[a-fA-F0-9]{40}")


def test_columns_match_schema():
    assert DATA.read_text(encoding="utf-8").splitlines()[0] == ",".join(COLUMNS)


def test_ids_unique():
    assert [i for i, n in Counter(r["id"] for r in ROWS).items() if n > 1] == []


@pytest.mark.parametrize("row", ROWS, ids=[r["id"] for r in ROWS])
def test_row_is_well_formed(row):
    assert row["source"] in ("real", "synthetic")
    assert row["split"] in (SPLIT_DEV, SPLIT_TEST)
    assert row["category"] in CATEGORIES
    labels = json.loads(row["expected_labels"])
    assert labels in ([], [LABEL])
    if row["source"] == "real":
        assert row["url"].startswith("https://bsky.app/profile/")
    else:
        assert row["text"] and not row["url"]
        assert all(path.startswith("data/images/") for path in row["image_path"].split(";") if path)


@pytest.mark.parametrize("row", [r for r in ROWS if r["source"] == "synthetic"],
                         ids=[r["id"] for r in ROWS if r["source"] == "synthetic"])
def test_synthetic_rows_use_placeholder_wallets_and_dead_domains(row):
    for address in ETH.findall(row["text"]):
        assert address.lower() == "0x1234567890abcdef1234567890abcdef12345678" or "0000" in address
    for link in re.findall(r"https?://([^/\s]+)", row["text"]):
        assert link.endswith(".invalid"), link


def test_only_positive_category_is_labeled():
    for row in ROWS:
        assert (json.loads(row["expected_labels"]) == [LABEL]) == (row["category"] == POSITIVE), row["id"]
