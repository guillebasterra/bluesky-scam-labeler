"""Tests for turning reviewed shortlist rows into data.csv rows (no network)."""

import json

from labeler import LABEL
from scripts.add_reviewed_candidates import data_row, decision, next_real_ids, post_key, triage


def item(n, url, category="hn-political-neutral", review="accept", notes=""):
    return {"shortlist_id": f"sl-{n:03d}", "category": category, "reason": "⚠ Some reason", "url": url,
            "text": f"text {n}", "query": "Keir Starmer", "review_decision": review, "review_notes": notes}


EXISTING = [{"id": "real-003", "url": "https://bsky.app/profile/did:plc:43fd/post/3m7gpyklnl52t"},
            {"id": "real-001", "url": "https://bsky.app/profile/a.bsky.social/post/3aaa"},
            {"id": "syn-pos-001", "url": ""}]


def test_decision_words():
    assert [decision(v) for v in ("accept", " Yes ", "KEEP", "reject", "n", "", "maybe")] == \
        ["accept", "accept", "accept", "reject", "reject", None, None]


def test_post_key_matches_handle_and_did_urls():
    assert post_key("https://bsky.app/profile/fintwitter.bsky.social/post/3m7gpyklnl52t") == \
        post_key("https://bsky.app/profile/did:plc:43fd/post/3m7gpyklnl52t/")


def test_next_real_ids_continue_numbering():
    assert next_real_ids(EXISTING, 2) == ["real-004", "real-005"]
    assert next_real_ids([], 1) == ["real-001"]


def test_triage_groups_rows():
    shortlist = [
        item(1, "https://bsky.app/profile/b.bsky.social/post/3new"),
        item(2, "https://bsky.app/profile/fintwitter.bsky.social/post/3m7gpyklnl52t"),  # same post as real-003
        item(3, "https://bsky.app/profile/c.bsky.social/post/3rej", review="reject"),
        item(4, "https://bsky.app/profile/d.bsky.social/post/3pend", review=""),
        item(5, "https://bsky.app/profile/e.bsky.social/post/3bad", category="hn-typo"),
        item(6, "https://bsky.app/profile/b.bsky.social/post/3new"),  # duplicate within the shortlist
    ]
    groups = triage(shortlist, EXISTING)
    assert [i["shortlist_id"] for i in groups["accepted"]] == ["sl-001"]
    assert [i["shortlist_id"] for i in groups["already_in_data"]] == ["sl-002", "sl-006"]
    assert [len(groups[k]) for k in ("rejected", "pending", "invalid")] == [1, 1, 1]


def test_data_row_labels_and_notes():
    row = data_row(item(7, "https://bsky.app/profile/b/post/3x", notes="check image"), "real-004")
    assert row["source"] == "real" and row["split"] == "" and row["expected_labels"] == "[]"
    assert "(sl-007, query: Keir Starmer)" in row["notes"] and "Reviewer: check image." in row["notes"]
    assert "⚠" not in row["notes"] and row["notes"].endswith("pending two-annotator review.")
    positive = data_row(item(8, "https://bsky.app/profile/b/post/3y", category="positive"), "real-005")
    assert json.loads(positive["expected_labels"]) == [LABEL]
