"""Load every row of data.csv into a Post and print it (M1 smoke test).

Run from the repo root:
    python -m scripts.show_posts                 # all rows in data.csv
    python -m scripts.show_posts --csv other.csv

Real rows need Bluesky credentials (USERNAME / PW) in .env; synthetic rows
need `python -m scripts.make_sample_images` first. Nothing is posted or
labeled; this only reads.
"""

import argparse
import logging
import os
from pathlib import Path
from typing import Optional

import pandas as pd
from atproto import Client
from dotenv import load_dotenv

from labeler.loader import SOURCE_REAL, load_post


def parse_args() -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--csv", type=Path, default=Path("data.csv"), help="test set to load")
    return parser.parse_args()


def login_if_needed(rows: pd.DataFrame) -> Optional[Client]:
    """Log in to Bluesky only when the CSV contains real posts."""
    if not (rows["source"] == SOURCE_REAL).any():
        return None
    load_dotenv(Path(".env"), override=True)
    client = Client()
    client.login(os.getenv("USERNAME"), os.getenv("PW"))
    return client


def main() -> None:
    """Load and print each post, reporting failures without stopping."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    args = parse_args()
    rows = pd.read_csv(args.csv, dtype=str, keep_default_na=False)
    client = login_if_needed(rows)
    base_dir = args.csv.parent

    failures = 0
    for _index, row in rows.iterrows():
        try:
            post = load_post(client, row, base_dir)
        except Exception as error:  # report and keep going: this is a smoke test
            failures += 1
            print(f"[FAILED] {row['id']}: {error}\n")
            continue
        print(post.summary())
        print(f"  expected: {row['expected_labels']}  category: {row['category']}\n")

    print(f"Loaded {len(rows) - failures}/{len(rows)} posts from {args.csv}")


if __name__ == "__main__":
    main()
