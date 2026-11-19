"""Add the real posts accepted in data/shortlist.csv to data.csv (plan §5).

    python -m scripts.add_reviewed_candidates                  # add accepted rows, snapshot them
    python -m scripts.add_reviewed_candidates --dry-run        # show what would be added
    python -m scripts.add_reviewed_candidates --no-snapshot    # offline: skip loading/snapshotting

Reviewers mark `review_decision` (accept / reject) and may edit `category`. Accepted rows
become `real-NNN` rows: the cached text, expected_labels from the category (`positive` gets
the label, hard negatives get []), and notes with the shortlist reason and reviewer notes.
Each new post is loaded once and snapshotted to cache/posts/<id>/ right away, because
scam-adjacent posts get deleted (one candidate vanished before review); posts that can't be
loaded are skipped and reported. Then splits are assigned and data/real_post_urls.csv is
re-exported for the course harness. Idempotent: posts already in data.csv are skipped,
matched by (author, rkey), so a handle URL and a DID URL for the same post count as one.
"""

import argparse
import csv
import json
import os
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from labeler import LABEL
from labeler.dataset import CATEGORIES, DATA_FILE, POSITIVE, assign_splits, read_rows, split_counts, write_rows

SHORTLIST_FILE = Path("data/shortlist.csv")
ACCEPT_WORDS = {"accept", "accepted", "yes", "y", "keep"}
REJECT_WORDS = {"reject", "rejected", "no", "n", "drop"}
PENDING_NOTE = "Designed label; pending two-annotator review."


def decision(value: str) -> Optional[str]:
    """'accept', 'reject', or None (not reviewed yet / unrecognized)."""
    cleaned = (value or "").strip().lower()
    if cleaned in ACCEPT_WORDS:
        return "accept"
    if cleaned in REJECT_WORDS:
        return "reject"
    return None


def post_key(url: str) -> str:
    """The rkey of a bsky.app post URL (unique enough to catch handle-vs-DID duplicates)."""
    return url.rstrip("/").rsplit("/", 1)[-1]


def next_real_ids(rows: List[dict], count: int) -> List[str]:
    """`count` new ids continuing after the highest existing real-NNN."""
    numbers = [int(m.group(1)) for row in rows if (m := re.fullmatch(r"real-(\d+)", row["id"]))]
    start = max(numbers, default=0) + 1
    return [f"real-{n:03d}" for n in range(start, start + count)]


def read_shortlist(path: Path = SHORTLIST_FILE) -> List[dict]:
    with open(path, newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def triage(shortlist: List[dict], rows: List[dict]) -> Dict[str, List[dict]]:
    """Split shortlist rows into accepted (new), already present, rejected, pending, and invalid."""
    existing = {post_key(row["url"]) for row in rows if row["url"]}
    groups = {"accepted": [], "already_in_data": [], "rejected": [], "pending": [], "invalid": []}
    for item in shortlist:
        verdict = decision(item["review_decision"])
        if verdict == "reject":
            groups["rejected"].append(item)
        elif verdict is None:
            groups["pending"].append(item)
        elif item["category"] not in CATEGORIES:
            groups["invalid"].append(item)
        elif post_key(item["url"]) in existing:
            groups["already_in_data"].append(item)
        else:
            groups["accepted"].append(item)
            existing.add(post_key(item["url"]))
    return groups


def data_row(item: dict, row_id: str) -> dict:
    """A new data.csv row for an accepted shortlist item (split assigned later)."""
    reviewer = f" Reviewer: {item['review_notes'].strip()}." if item.get("review_notes", "").strip() else ""
    return {
        "id": row_id,
        "source": "real",
        "split": "",
        "url": item["url"],
        "text": item["text"],
        "image_path": "",
        "expected_labels": json.dumps([LABEL] if item["category"] == POSITIVE else []),
        "category": item["category"],
        "notes": f"Real post from candidate review ({item['shortlist_id']}, query: {item['query']}). "
                 f"{item['reason'].lstrip('⚠ ').strip()}{reviewer} {PENDING_NOTE}",
    }


def snapshot_new_rows(new_rows: List[dict]) -> Tuple[List[dict], List[Tuple[str, str]]]:
    """Load each new post once (saving its snapshot); returns (loaded rows, [(url, error)])."""
    from atproto import Client
    from dotenv import load_dotenv

    from labeler.loader import load_post
    from labeler.snapshots import PostSnapshots

    load_dotenv(Path(".env"), override=True)
    client = Client()
    client.login(os.getenv("USERNAME"), os.getenv("PW"))
    snapshots, loaded, failed = PostSnapshots(), [], []
    for row in new_rows:
        try:
            load_post(client, row, snapshots=snapshots)
            loaded.append(row)
        except Exception as error:  # deleted / blocked / network: report and skip
            failed.append((row["url"], f"{type(error).__name__}: {error}"))
    return loaded, failed


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Add accepted shortlist rows to data.csv.")
    parser.add_argument("--shortlist", type=Path, default=SHORTLIST_FILE)
    parser.add_argument("--dry-run", action="store_true", help="report only; change nothing")
    parser.add_argument("--no-snapshot", action="store_true", help="don't load/snapshot new posts (offline)")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    rows = read_rows(DATA_FILE)
    groups = triage(read_shortlist(args.shortlist), rows)
    for name, items in groups.items():
        print(f"{name:<16} {len(items)}")
    for item in groups["invalid"]:
        print(f"  ! {item['shortlist_id']}: unknown category {item['category']!r}")
    if groups["pending"]:
        print(f"  {len(groups['pending'])} row(s) not reviewed yet (blank or unrecognized review_decision).")
    new_rows = [data_row(item, row_id)
                for item, row_id in zip(groups["accepted"], next_real_ids(rows, len(groups["accepted"])))]
    if args.dry_run or not new_rows:
        print("Dry run: nothing written." if args.dry_run else "Nothing to add.")
        return

    if not args.no_snapshot:
        new_rows, failed = snapshot_new_rows(new_rows)
        for url, error in failed:
            print(f"  ! skipped (could not load, no snapshot): {url} ({error[:100]})")
    rows += new_rows
    assigned = assign_splits(rows)
    write_rows(rows, DATA_FILE)

    from run_course_harness import export_urls

    exported = export_urls()
    print(f"Added {len(new_rows)} real row(s); assigned {len(assigned)} split(s); "
          f"exported {exported} real URLs to data/real_post_urls.csv.")
    for category, counts in split_counts(rows).items():
        print(f"  {category:<32} dev {counts['dev']:>3}   test {counts['test']:>3}")


if __name__ == "__main__":
    main()
