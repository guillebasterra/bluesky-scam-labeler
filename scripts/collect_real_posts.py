"""Collect candidate real posts for data.csv via app.bsky.feed.searchPosts (read-only).

    python -m scripts.collect_real_posts                    # all query groups
    python -m scripts.collect_real_posts --groups crypto-promo --per-query 20

Writes data/candidates.csv for human review. Nothing is added to data.csv:
reviewers pick rows, set category/expected label, and add them by hand (then
run `python -m scripts.assign_splits`).

Query groups (plan §5 categories they feed):
  politician-crypto  each figure in political_figures.csv x crypto/investment terms
                     (hn-political-crypto-news, real positives if any)
  politician-plain   each figure alone (hn-political-neutral)
  crypto-promo       giveaways/presales with no politician (hn-crypto-promo-no-politician)
  celebrity-crypto   non-political celebrities x crypto (hn-celebrity-scam)
  political-ai-art   AI images / satire of politicians (hn-parody)
  campaign-fundraising  real campaign donation asks (ActBlue / WinRed / "chip in", several countries),
                     the ordinary political money ask the labeler must NOT flag (hn-political-neutral)

By default results are MERGED into an existing candidates file (new posts appended, existing rows and
their review columns kept), so running one group never wipes the others. --replace overwrites.
"""

import argparse
import csv
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List

from atproto import Client
from dotenv import load_dotenv

from labeler.dataset import read_rows
from labeler.lexicon import Lexicon, read_rows as read_lexicon_rows
from labeler.signals import find_calls_to_action, match_financial_terms, match_political_figures

OUTPUT = Path("data/candidates.csv")
INPUTS = Path("labeler-inputs")
PAUSE_SECONDS = 0.4  # be polite to the search API

CRYPTO_TERMS = ["crypto", "airdrop", "giveaway", "memecoin"]
CRYPTO_PROMO_QUERIES = [
    "airdrop claim", "crypto giveaway", "token presale", "free tokens", "USDT giveaway",
    "double your bitcoin", "claim your airdrop", "presale live", "send ETH receive",
]
CELEBRITY_QUERIES = ["Elon Musk giveaway", "Musk crypto", "Buffett crypto", "MrBeast giveaway",
                     "Taylor Swift crypto"]
# (query, party, country): balanced across parties and countries.
FUNDRAISING_QUERIES = [
    ("ActBlue chip in", "Democratic", "US"), ("donate ActBlue", "Democratic", "US"),
    ("WinRed chip in", "Republican", "US"), ("donate WinRed", "Republican", "US"),
    ("chip in campaign", "", "US"), ("donate Labour Party", "Labour", "UK"),
    ("donate Conservatives", "Conservative", "UK"), ("Reform UK donate", "Reform UK", "UK"),
    ("donate Liberal Party Canada", "Liberal", "Canada"), ("Conservative Party of Canada donate", "Conservative", "Canada"),
    ("NDP donate", "NDP", "Canada"), ("Australian Labor donate", "Labor", "Australia"),
]
AI_ART_QUERIES = ["AI generated Trump", "AI image Biden", "AI art politician", "satire AI politician",
                  "deepfake politician"]

SUGGESTED_CATEGORY = {
    "politician-crypto": "hn-political-crypto-news (or positive if it's a deepfake scam)",
    "politician-plain": "hn-political-neutral",
    "crypto-promo": "hn-crypto-promo-no-politician",
    "celebrity-crypto": "hn-celebrity-scam",
    "political-ai-art": "hn-parody",
    "campaign-fundraising": "hn-political-neutral (campaign fundraising ask)",
}

COLUMNS = [
    "url", "text", "has_image", "n_images", "has_link_card", "has_video", "has_quote", "query", "group",
    "suggested_category", "figure", "party", "country", "author_handle", "created_at", "like_count", "langs",
    "figures_in_text", "financial_terms", "calls_to_action", "review_decision", "review_notes",
]


@dataclass
class Query:
    """One search, and what it is meant to find."""

    text: str
    group: str
    figure: str = ""
    party: str = ""
    country: str = ""
    sort: str = "latest"  # scams are low-engagement, so "top" would hide them


def figure_queries(figures: List[dict]) -> List[Query]:
    """Politician x crypto term, and politician alone, for every figure."""
    queries = []
    for figure in figures:
        meta = {"figure": figure["name"], "party": figure["party"], "country": figure["country"]}
        queries += [Query(f"{figure['name']} {term}", "politician-crypto", **meta) for term in CRYPTO_TERMS]
        queries.append(Query(figure["name"], "politician-plain", sort="top", **meta))
    return queries


def all_queries(figures: List[dict]) -> List[Query]:
    """Every query, grouped as described in the module docstring."""
    return (
        figure_queries(figures)
        + [Query(text, "crypto-promo") for text in CRYPTO_PROMO_QUERIES]
        + [Query(text, "celebrity-crypto") for text in CELEBRITY_QUERIES]
        + [Query(text, "political-ai-art", sort="top") for text in AI_ART_QUERIES]
        + [Query(text, "campaign-fundraising", party=party, country=country) for text, party, country in FUNDRAISING_QUERIES]
    )


# ---------------------------------------------------------------------------
# Reading post views
# ---------------------------------------------------------------------------


def view_type(view) -> str:
    return getattr(view, "py_type", "") or ""


def media_counts(embed_view) -> Dict[str, int]:
    """Images, link-card thumbnails, video and quotes shown by a post's embed view (one level of quote)."""
    counts = {"images": 0, "link_card": 0, "video": 0, "quote": 0}
    if embed_view is None:
        return counts
    kind = view_type(embed_view)
    if kind.startswith("app.bsky.embed.images"):
        counts["images"] += len(embed_view.images)
    elif kind.startswith("app.bsky.embed.external"):
        counts["link_card"] += 1 if getattr(embed_view.external, "thumb", None) else 0
    elif kind.startswith("app.bsky.embed.video"):
        counts["video"] += 1
    elif kind.startswith("app.bsky.embed.recordWithMedia"):
        counts["quote"] += 1
        for key, value in media_counts(embed_view.media).items():
            counts[key] += value
    if kind.startswith("app.bsky.embed.record") and not kind.startswith("app.bsky.embed.recordWithMedia"):
        counts["quote"] += 1
    for quoted_embed in getattr(getattr(embed_view, "record", None), "embeds", None) or []:
        quoted = media_counts(quoted_embed)
        counts["images"] += quoted["images"]
        counts["link_card"] += quoted["link_card"]
        counts["video"] += quoted["video"]
    return counts


def post_url(view) -> str:
    return f"https://bsky.app/profile/{view.author.handle}/post/{view.uri.rsplit('/', 1)[-1]}"


def candidate_row(view, query: Query, lexicon: Lexicon) -> dict:
    """One candidates.csv row for a search result."""
    text = view.record.text or ""
    counts = media_counts(view.embed)
    has_image = counts["images"] > 0 or counts["link_card"] > 0
    return {
        "url": post_url(view),
        "text": text,
        "has_image": has_image,
        "n_images": counts["images"],
        "has_link_card": counts["link_card"] > 0,
        "has_video": counts["video"] > 0,
        "has_quote": counts["quote"] > 0,
        "query": query.text,
        "group": query.group,
        "suggested_category": SUGGESTED_CATEGORY[query.group],
        "figure": query.figure,
        "party": query.party,
        "country": query.country,
        "author_handle": view.author.handle,
        "created_at": view.record.created_at,
        "like_count": view.like_count or 0,
        "langs": ";".join(view.record.langs or []),
        "figures_in_text": ";".join(match_political_figures(text, lexicon)),
        "financial_terms": ";".join(match_financial_terms(text, lexicon)),
        "calls_to_action": ";".join(find_calls_to_action(text, lexicon)),
        "review_decision": "",
        "review_notes": "",
    }


def search(client: Client, query: Query, limit: int) -> list:
    """One searchPosts call; errors are reported and skipped."""
    try:
        params = {"q": query.text, "limit": limit, "sort": query.sort}
        return client.app.bsky.feed.search_posts(params).posts
    except Exception as error:  # a failing query shouldn't sink the whole collection
        print(f"  ! {query.text!r}: {error}")
        return []


def collect(client: Client, queries: Iterable[Query], limit: int, lexicon: Lexicon, skip_urls: set) -> List[dict]:
    """Run every query and keep each post once (first query wins; later queries are appended)."""
    by_url: Dict[str, dict] = {}
    for query in queries:
        views = search(client, query, limit)
        new = 0
        for view in views:
            url = post_url(view)
            if url in skip_urls:
                continue
            if url in by_url:
                if query.text not in by_url[url]["query"].split(" | "):
                    by_url[url]["query"] += f" | {query.text}"
                continue
            by_url[url] = candidate_row(view, query, lexicon)
            new += 1
        print(f"  {query.group:<18} {query.text!r}: {len(views)} results, {new} new")
        time.sleep(PAUSE_SECONDS)
    return list(by_url.values())


def read_candidates(path: Path) -> List[dict]:
    """Existing candidates (empty if the file doesn't exist)."""
    if not path.is_file():
        return []
    with open(path, newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def merge_candidates(existing: List[dict], new: List[dict]) -> List[dict]:
    """Keep every existing row (and its review columns); append new posts not already listed."""
    known = {row["url"] for row in existing}
    return existing + [row for row in new if row["url"] not in known]


def write_candidates(rows: List[dict], path: Path = OUTPUT) -> None:
    rows = sorted(rows, key=lambda row: (row["group"], row["country"], row["figure"], row["created_at"]))
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Collect candidate real posts for review.")
    parser.add_argument("--groups", nargs="*", choices=list(SUGGESTED_CATEGORY), help="default: all groups")
    parser.add_argument("--per-query", type=int, default=10, help="max results per query (API max 100)")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--replace", action="store_true", help="overwrite the output instead of merging into it")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    load_dotenv(Path(".env"), override=True)
    client = Client()
    client.login(os.getenv("USERNAME"), os.getenv("PW"))
    lexicon = Lexicon.from_dir(INPUTS)
    figures = read_lexicon_rows(INPUTS / "political_figures.csv")
    queries = [q for q in all_queries(figures) if not args.groups or q.group in args.groups]
    already_in_data = {row["url"] for row in read_rows() if row["url"]}
    existing = [] if args.replace else read_candidates(args.output)

    print(f"Running {len(queries)} queries...")
    new_rows = collect(client, queries, args.per_query, lexicon, already_in_data)
    rows = merge_candidates(existing, new_rows)
    write_candidates(rows, args.output)
    added = len(rows) - len(existing)
    with_image = sum(str(row["has_image"]) == "True" for row in rows[len(existing):])
    print(f"\n{added} new candidates ({with_image} with an image); {len(rows)} total in {args.output}. "
          "Review them; nothing was added to data.csv.")


if __name__ == "__main__":
    main()
