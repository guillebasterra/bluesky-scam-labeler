"""data.csv schema, reading/writing, and the dev/test split (plan §5, §6).

The split is stratified by category: about a third of each category is `dev`
(used for tuning the prompt and flag rule), the rest is `test` (scored once at
the end). Assignment is stable: a row's split never changes once set, and new
rows are assigned by a hash of their id, so growing the dataset never moves an
existing test row into dev.
"""

import csv
import hashlib
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional

DATA_FILE = Path("data.csv")
COLUMNS = ["id", "source", "split", "url", "text", "image_path", "expected_labels", "category", "notes"]

# Categories from plan §5; a row's category says which A2 rule it tests.
POSITIVE = "positive"
CATEGORIES = (
    POSITIVE,
    "hn-political-crypto-news",
    "hn-parody",
    "hn-crypto-promo-no-politician",
    "hn-real-photo-fake-quote",
    "hn-celebrity-scam",
    "hn-genuine-endorsement",
    "hn-political-neutral",
    "hn-no-synthetic-media",
    "hn-scam-warning",  # reports / warns about a scam, often showing it; no ask to the reader
    "hn-political-fundraising",  # real campaign donation asks: a donation is not an investment lure
)

SPLIT_DEV = "dev"
SPLIT_TEST = "test"
SPLIT_ALL = "all"
SPLITS = (SPLIT_DEV, SPLIT_TEST)
DEV_FRACTION = 1 / 3


def read_rows(path: Path = DATA_FILE) -> List[dict]:
    """All rows of data.csv as dicts (missing columns read as '')."""
    with open(path, newline="", encoding="utf-8") as file:
        return [{column: row.get(column) or "" for column in COLUMNS} for row in csv.DictReader(file)]


def write_rows(rows: Iterable[dict], path: Path = DATA_FILE) -> None:
    """Write rows in COLUMNS order (extra keys are an error, so the schema stays explicit)."""
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS, extrasaction="raise")
        writer.writeheader()
        writer.writerows(rows)


def id_hash(row_id: str) -> str:
    """Deterministic, order-independent sort key for split assignment."""
    return hashlib.sha256(row_id.encode("utf-8")).hexdigest()


def assign_splits(rows: List[dict], dev_fraction: float = DEV_FRACTION) -> List[str]:
    """Give every row without a split one, keeping each category near `dev_fraction` dev.

    Existing assignments are never changed. Returns the ids that were assigned.
    """
    by_category = defaultdict(list)
    for row in rows:
        by_category[row["category"]].append(row)
    assigned = []
    for group in by_category.values():
        target_dev = round(len(group) * dev_fraction)
        dev_count = sum(row["split"] == SPLIT_DEV for row in group)
        for row in sorted((r for r in group if not r["split"]), key=lambda r: id_hash(r["id"])):
            row["split"] = SPLIT_DEV if dev_count < target_dev else SPLIT_TEST
            dev_count += row["split"] == SPLIT_DEV
            assigned.append(row["id"])
    return assigned


def select_split(rows: List[dict], split: str) -> List[dict]:
    """Rows in `split` ('dev', 'test' or 'all'). Rows without a split are an error."""
    missing = [row["id"] for row in rows if row["split"] not in SPLITS]
    if missing:
        raise ValueError(f"Rows without a valid split: {missing[:10]} (run python -m scripts.assign_splits)")
    if split == SPLIT_ALL:
        return list(rows)
    if split not in SPLITS:
        raise ValueError(f"Unknown split {split!r}")
    return [row for row in rows if row["split"] == split]


def split_counts(rows: List[dict]) -> Dict[str, Dict[str, int]]:
    """{category: {"dev": n, "test": n}} for reporting."""
    counts: Dict[str, Dict[str, int]] = defaultdict(lambda: {SPLIT_DEV: 0, SPLIT_TEST: 0})
    for row in rows:
        if row["split"] in SPLITS:
            counts[row["category"]][row["split"]] += 1
    return {category: dict(value) for category, value in sorted(counts.items())}


def find_row(rows: List[dict], row_id: str) -> Optional[dict]:
    """The row with this id, or None."""
    return next((row for row in rows if row["id"] == row_id), None)
