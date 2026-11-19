"""Tests for the candidate collector's pure helpers (no network)."""

from pathlib import Path
from types import SimpleNamespace as NS

from labeler.lexicon import Lexicon
from scripts.collect_real_posts import (
    FUNDRAISING_QUERIES,
    SUGGESTED_CATEGORY,
    Query,
    all_queries,
    candidate_row,
    figure_queries,
    media_counts,
    merge_candidates,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
FIGURE = {"name": "Elizabeth Warren", "party": "Democratic", "country": "US"}


def images_view(n):
    return NS(py_type="app.bsky.embed.images#view", images=[NS()] * n)


def test_media_counts_images_card_video_and_quotes():
    assert media_counts(images_view(2))["images"] == 2
    card = NS(py_type="app.bsky.embed.external#view", external=NS(thumb="https://cdn/x.jpg"))
    assert media_counts(card)["link_card"] == 1
    bare_card = NS(py_type="app.bsky.embed.external#view", external=NS(thumb=None))
    assert media_counts(bare_card)["link_card"] == 0
    assert media_counts(NS(py_type="app.bsky.embed.video#view"))["video"] == 1
    assert media_counts(None) == {"images": 0, "link_card": 0, "video": 0, "quote": 0}


def test_media_counts_quoted_images_and_quote_with_media():
    quote = NS(py_type="app.bsky.embed.record#view", record=NS(embeds=[images_view(1)]))
    assert media_counts(quote) == {"images": 1, "link_card": 0, "video": 0, "quote": 1}
    with_media = NS(py_type="app.bsky.embed.recordWithMedia#view", media=images_view(1),
                    record=NS(record=NS(), embeds=None))
    assert media_counts(with_media)["images"] == 1 and media_counts(with_media)["quote"] == 1


def test_figure_queries_cover_crypto_terms_and_plain():
    queries = figure_queries([FIGURE])
    assert [q.group for q in queries].count("politician-crypto") == 4
    assert [q.text for q in queries if q.group == "politician-plain"] == ["Elizabeth Warren"]
    assert all(q.country == "US" for q in queries)


def test_every_group_has_a_suggested_category():
    assert {q.group for q in all_queries([FIGURE])} == set(SUGGESTED_CATEGORY)


def test_candidate_row_extracts_text_signals():
    view = NS(
        uri="at://did:plc:x/app.bsky.feed.post/3abc", author=NS(handle="someone.bsky.social"),
        record=NS(text="Senator Warren airdrop! Claim now", created_at="2026-11-01T00:00:00Z", langs=["en"]),
        embed=images_view(1), like_count=3,
    )
    row = candidate_row(view, Query("Elizabeth Warren airdrop", "politician-crypto", figure="Elizabeth Warren"),
                        Lexicon.from_dir(REPO_ROOT / "labeler-inputs"))
    assert row["url"] == "https://bsky.app/profile/someone.bsky.social/post/3abc"
    assert row["has_image"] is True and row["n_images"] == 1
    assert row["figures_in_text"] == "Elizabeth Warren"
    assert "airdrop" in row["financial_terms"] and "claim now" in row["calls_to_action"]
    assert row["review_decision"] == ""


def test_fundraising_queries_are_balanced():
    parties = {party for _q, party, _c in FUNDRAISING_QUERIES}
    countries = {country for _q, _p, country in FUNDRAISING_QUERIES}
    assert {"Democratic", "Republican", "Labour", "Conservative"} <= parties
    assert len(countries) >= 3


def test_merge_keeps_existing_rows_and_review_columns():
    existing = [{"url": "a", "review_decision": "accept"}, {"url": "b", "review_decision": ""}]
    merged = merge_candidates(existing, [{"url": "b", "review_decision": ""}, {"url": "c", "review_decision": ""}])
    assert [row["url"] for row in merged] == ["a", "b", "c"]
    assert merged[0]["review_decision"] == "accept"
