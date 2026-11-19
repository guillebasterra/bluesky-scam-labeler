"""Run the course's test_labeler.py loop against PolicyProposalLabeler.

    python run_course_harness.py labeler-inputs data/real_post_urls.csv

Same loop and output as the starter's test_labeler.py (which is left
untouched and still tests the starter AutomatedLabeler), but with our labeler.
The URL CSV uses the starter's format (columns URL, Labels) and lists our real
data.csv rows; `python run_course_harness.py --export-urls` regenerates it.

Deliberately no --emit_labels: we never emit labels to Bluesky during
development. Stage 2 verdicts come from cache/llm/ when available (the cache
is keyed by content, so URLs hit the same entries as the eval).
"""

import argparse
import csv
import json
import os
import sys
from pathlib import Path

import pandas as pd
from atproto import Client
from dotenv import load_dotenv

from labeler.dataset import read_rows
from labeler.llm_judge import QuotaExhausted
from labeler.loader import SOURCE_REAL
from policy_proposal_labeler import PolicyProposalLabeler

load_dotenv(override=True)
USERNAME = os.getenv("USERNAME")
PW = os.getenv("PW")

DATA_FILE = Path("data.csv")
DEFAULT_URLS_FILE = Path("data/real_post_urls.csv")


def export_urls(data_file: Path = DATA_FILE, output: Path = DEFAULT_URLS_FILE) -> int:
    """Write the real rows of data.csv as a starter-format URL CSV; returns the row count."""
    rows = [row for row in read_rows(data_file) if row["source"] == SOURCE_REAL]
    with open(output, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["URL", "Labels"])
        writer.writerows([row["url"], row["expected_labels"]] for row in rows)
    return len(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("labeler_inputs_dir", type=str, nargs="?")
    parser.add_argument("input_urls", type=str, nargs="?")
    parser.add_argument("--export-urls", action="store_true", help=f"regenerate {DEFAULT_URLS_FILE} and exit")
    args = parser.parse_args()
    if not args.export_urls and not (args.labeler_inputs_dir and args.input_urls):
        parser.error("labeler_inputs_dir and input_urls are required (or use --export-urls)")
    return args


def main():
    """Mirror of test_labeler.main(), using PolicyProposalLabeler and never emitting labels."""
    args = parse_args()
    if args.export_urls:
        print(f"Wrote {export_urls()} real rows to {DEFAULT_URLS_FILE}")
        return

    client = Client()
    client.login(USERNAME, PW)
    labeler = PolicyProposalLabeler(client, args.labeler_inputs_dir)

    urls = pd.read_csv(args.input_urls)
    num_correct, total, load_errors = 0, urls.shape[0], 0
    for index, row in urls.iterrows():
        url, expected_labels = row["URL"], json.loads(row["Labels"])
        try:
            labels = labeler.moderate_post(url)
        except QuotaExhausted as quota:
            print(f"LLM quota exhausted after {index} of {total} URLs ({quota.provider}:{quota.model}). "
                  "Verdicts so far are cached; rerun after the quota resets to resume.")
            sys.exit(3)
        except Exception as error:  # deleted / blocked post: count it as wrong and keep going
            load_errors += 1
            print(f"For {url}, could not load the post ({type(error).__name__}); counted as incorrect")
            continue
        if sorted(labels) == sorted(expected_labels):
            num_correct += 1
        else:
            print(f"For {url}, labeler produced {labels}, expected {expected_labels}")
    print(f"The labeler produced {num_correct} correct labels assignments out of {total}")
    print(f"Overall ratio of correct label assignments {num_correct/total}")
    if load_errors:
        print(f"({load_errors} post(s) could not be loaded; evaluate.py uses committed snapshots for those)")


if __name__ == "__main__":
    main()
