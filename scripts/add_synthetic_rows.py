"""Add (or refresh) the synthetic rows from scripts/synthetic_specs.py in data.csv.

    python -m scripts.add_synthetic_rows

Idempotent. New rows get the designed `expected_labels` (to be confirmed by the
two-annotator process) and a split from `assign_splits`. Existing rows keep
their split and expected_labels (which may already be adjudicated); only text,
image path, category and notes are refreshed from the spec.
"""

import json

from labeler.dataset import DATA_FILE, assign_splits, read_rows, split_counts, write_rows
from scripts.synthetic_specs import SyntheticSpec, build_specs


def spec_row(spec: SyntheticSpec) -> dict:
    """A new data.csv row for a spec (split assigned later)."""
    return {
        "id": spec.id,
        "source": "synthetic",
        "split": "",
        "url": "",
        "text": spec.post_text,
        "image_path": spec.image_path,
        "expected_labels": json.dumps(spec.expected_labels),
        "category": spec.category,
        "notes": spec.notes,
    }


def upsert_specs(rows: list, specs: list) -> tuple:
    """Insert new spec rows and refresh existing ones; returns (added, refreshed) counts."""
    by_id = {row["id"]: row for row in rows}
    added = refreshed = 0
    for spec in specs:
        fresh = spec_row(spec)
        if spec.id in by_id:
            existing = by_id[spec.id]
            for column in ("text", "image_path", "category", "notes"):
                existing[column] = fresh[column]
            refreshed += 1
        else:
            rows.append(fresh)
            added += 1
    return added, refreshed


def main() -> None:
    rows = read_rows(DATA_FILE)
    added, refreshed = upsert_specs(rows, build_specs())
    newly_split = assign_splits(rows)
    write_rows(rows, DATA_FILE)
    print(f"Added {added}, refreshed {refreshed} synthetic rows; assigned splits to {len(newly_split)}.")
    for category, counts in split_counts(rows).items():
        print(f"  {category:<32} dev {counts['dev']:>3}   test {counts['test']:>3}")
    print(f"  total rows: {len(rows)}")


if __name__ == "__main__":
    main()
