"""Assign dev/test splits to data.csv rows that don't have one yet (plan §5).

    python -m scripts.assign_splits

Stratified by category (about 1/3 dev). Existing assignments never change, so
the test set stays untouched as the dataset grows.
"""

from labeler.dataset import DATA_FILE, assign_splits, read_rows, split_counts, write_rows


def main() -> None:
    rows = read_rows(DATA_FILE)
    assigned = assign_splits(rows)
    write_rows(rows, DATA_FILE)
    print(f"Assigned {len(assigned)} new row(s).")
    print(f"{'category':<34}{'dev':>5}{'test':>6}")
    for category, counts in split_counts(rows).items():
        print(f"{category:<34}{counts['dev']:>5}{counts['test']:>6}")
    total_dev = sum(c["dev"] for c in split_counts(rows).values())
    print(f"{'total':<34}{total_dev:>5}{len(rows) - total_dev:>6}")


if __name__ == "__main__":
    main()
