"""Tests for the demo dashboard's pure helpers (no Streamlit, no network, no API)."""

from pathlib import Path

from labeler import LABEL
from labeler.dataset import read_rows
from labeler.signals import Stage1Result, Wallet
from labeler.snapshots import PostSnapshots
from scripts.dashboard_helpers import (
    DEMO_PICKS,
    ReadOnlyCache,
    criteria_rows,
    label_sentence,
    load_row_offline,
    matches_expected,
    ordered_rows,
    percent,
    post_from_upload,
    stage1_signal_rows,
    stage1_verdict,
    tally_outcomes,
    upload_key,
)

ROW_SCAM = {"id": "a", "expected_labels": f'["{LABEL}"]'}
ROW_CLEAN = {"id": "b", "expected_labels": "[]"}


def test_ordered_rows_puts_demo_picks_first_and_keeps_every_row():
    rows = [{"id": f"x-{i}"} for i in range(3)] + [{"id": row_id} for row_id, _ in reversed(DEMO_PICKS)]
    ordered = ordered_rows(rows)
    assert [row["id"] for row in ordered[: len(DEMO_PICKS)]] == [row_id for row_id, _ in DEMO_PICKS]
    assert sorted(row["id"] for row in ordered) == sorted(row["id"] for row in rows)


def test_demo_picks_exist_in_data_csv_and_load_offline():
    rows = {row["id"]: row for row in read_rows(Path("data.csv"))}
    for row_id, _ in DEMO_PICKS:
        post = load_row_offline(rows[row_id], PostSnapshots())
        assert post.images, f"{row_id} should load with its image"


def test_post_from_upload_finds_links_and_aligns_alt_text():
    post = post_from_upload(b"\x89PNGfake", "Claim at claim.invalid/airdrop now")
    assert post.links == ["claim.invalid/airdrop"]
    assert post.alt_texts == [""] and post.source_id.startswith("upload-")


def test_upload_key_changes_with_text_or_image():
    assert upload_key(b"img", "a") == upload_key(b"img", "a")
    assert upload_key(b"img", "a") != upload_key(b"img", "b")
    assert upload_key(b"img", "a") != upload_key(b"other", "a")


def test_stage1_verdict_covers_skip_pass_and_stop():
    assert stage1_verdict(Stage1Result("p", skip_reason="no-image"))[0] == "skip"
    assert "video" in stage1_verdict(Stage1Result("p", skip_reason="video-only"))[1]
    assert stage1_verdict(Stage1Result("p", flagged=True, flag_reasons=["wallet-lure"]))[0] == "pass"
    assert stage1_verdict(Stage1Result("p"))[0] == "stop"


def test_stage1_signal_rows_shows_matches_or_dash():
    result = Stage1Result("p", political_figures=["Barack Obama"], wallets=[Wallet("BTC", "bc1qfakeaddress000")])
    rows = dict(stage1_signal_rows(result))
    assert rows["Political figures"] == "Barack Obama"
    assert rows["Crypto wallets"].startswith("BTC bc1qfake")
    assert rows["Links"] == "-"


def test_criteria_rows_in_policy_order():
    judgment = {"depicts_political_figure": True, "likely_manipulated_or_fabricated": True,
                "financial_ask": False, "claims_endorsement": True}
    assert [answer for _, answer in criteria_rows(judgment)] == [True, True, False, True]


def test_label_sentence_and_ground_truth_match():
    assert label_sentence([LABEL]).startswith("Labeled")
    assert label_sentence([]) == "No label: []"
    assert matches_expected([LABEL], ROW_SCAM) and matches_expected([], ROW_CLEAN)
    assert not matches_expected([], ROW_SCAM)


def test_tally_outcomes_and_percent():
    counts = tally_outcomes([{"outcome": "TP"}, {"outcome": "TP"}, {"outcome": "FN"}])
    assert counts["TP"] == 2 and counts["FN"] == 1 and counts["FP"] == 0
    assert percent(0.96774) == "96.8%" and percent(None) == "n/a"


def test_read_only_cache_reads_but_never_writes():
    class Store:
        def __init__(self):
            self.written = []

        def get(self, key):
            return {"key": key}

        def put(self, key, entry):
            self.written.append(key)

    store = Store()
    cache = ReadOnlyCache(store)
    assert cache.get("k") == {"key": "k"}
    cache.put("k", {})
    assert store.written == []
