"""Tests for the report-table generator (pure formatting of saved metrics)."""

from scripts.run_tables import category_table, confusion_table, fmt, rates_table


def summary(n=10, precision=0.5, recall=None):
    return {"n": n, "precision": precision, "recall": recall, "f1": None, "accuracy": 0.9}


def test_fmt():
    assert fmt(0.96774) == "0.968" and fmt(None) == "n/a" and fmt(3) == "3"


def test_confusion_table():
    table = confusion_table({"tp": 30, "fp": 1, "tn": 84, "fn": 1})
    assert "TP 30" in table and "FN 1" in table and "FP 1" in table and "TN 84" in table


def test_rates_table_shows_undefined_as_na():
    table = rates_table([("all", summary())])
    assert "| all | 10 | 0.500 | n/a | n/a | 0.900 |" in table


def test_category_table_uses_zero_for_missing_subset_rows():
    per = {"hn-x": {"n": 3, "tp": 0, "fp": 1, "tn": 2, "fn": 0, "accuracy": 0.667}}
    assert "| `hn-x` | 3 | 0 | 1 | 2 | 0 | 0.667 | 0 | 0 | 0 |" in category_table(per, {})
