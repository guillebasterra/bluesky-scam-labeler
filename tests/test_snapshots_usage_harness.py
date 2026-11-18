"""Tests for post snapshots, free-tier pacing/usage, quota handling in evaluate, and the course harness."""

import csv
import json
from pathlib import Path

import pytest

import evaluate
import run_course_harness
from labeler.llm_judge import JudgeResult, QuotaExhausted
from labeler.loader import ORIGIN_LIVE, ORIGIN_LOCAL, ORIGIN_SNAPSHOT, SOURCE_REAL, Post, load_post
from labeler.snapshots import PostSnapshots, safe_name
from labeler.usage import DailyUsage, RateLimiter
from policy_proposal_labeler import PolicyProposalLabeler

REPO_ROOT = Path(__file__).resolve().parent.parent
PNG = b"\x89PNG\r\n\x1a\nfake"
JPEG = b"\xff\xd8\xfffake"
ROW = {"id": "real-009", "source": "real", "url": "https://bsky.app/profile/x.bsky.social/post/3abc"}


def real_post() -> Post:
    return Post(
        source_id="real-009", text="Trump airdrop, claim now", source=SOURCE_REAL, author_handle="x.bsky.social",
        images=[JPEG, PNG], alt_texts=["card", ""], links=["https://scam.example"], embedded_texts=["quoted"],
        url=ROW["url"], origin=ORIGIN_LIVE, facets=[{"features": [{"$type": "app.bsky.richtext.facet#link"}]}],
    )


# --- snapshots --------------------------------------------------------------


def test_snapshot_round_trip_preserves_content(tmp_path):
    snapshots = PostSnapshots(tmp_path)
    folder = snapshots.save(real_post())
    assert sorted(p.name for p in folder.iterdir()) == ["image_1.jpg", "image_2.png", "post.json"]

    restored = snapshots.load("real-009")
    original = real_post()
    for field_name in ("text", "images", "alt_texts", "links", "embedded_texts", "facets", "url", "author_handle"):
        assert getattr(restored, field_name) == getattr(original, field_name), field_name
    assert restored.origin == ORIGIN_SNAPSHOT


def test_snapshot_keeps_cache_fingerprint(tmp_path):
    from labeler.cache import post_fingerprint

    snapshots = PostSnapshots(tmp_path)
    snapshots.save(real_post())
    assert post_fingerprint(snapshots.load("real-009")) == post_fingerprint(real_post())


def test_safe_name_for_at_uris():
    assert safe_name("at://did:plc:abc/app.bsky.feed.post/3k") == "at_did_plc_abc_app.bsky.feed.post_3k"


def test_first_live_load_saves_snapshot_once(tmp_path, monkeypatch):
    import labeler.loader as loader

    monkeypatch.setattr(loader, "post_from_bluesky_url", lambda client, url, source_id: real_post())
    snapshots = PostSnapshots(tmp_path)
    post = load_post(object(), ROW, snapshots=snapshots)
    assert post.origin == ORIGIN_LIVE and snapshots.exists("real-009")

    saved = (tmp_path / "real-009" / "post.json").read_text()
    changed = real_post()
    changed.text = "edited later"
    monkeypatch.setattr(loader, "post_from_bluesky_url", lambda client, url, source_id: changed)
    load_post(object(), ROW, snapshots=snapshots)
    assert (tmp_path / "real-009" / "post.json").read_text() == saved  # first load wins


def test_deleted_post_falls_back_to_snapshot(tmp_path, monkeypatch):
    import labeler.loader as loader

    snapshots = PostSnapshots(tmp_path)
    snapshots.save(real_post())

    def deleted(client, url, source_id):
        raise RuntimeError("Could not locate record")

    monkeypatch.setattr(loader, "post_from_bluesky_url", deleted)
    post = load_post(object(), ROW, snapshots=snapshots)
    assert post.origin == ORIGIN_SNAPSHOT and post.text == "Trump airdrop, claim now"


def test_no_client_uses_snapshot(tmp_path):
    snapshots = PostSnapshots(tmp_path)
    snapshots.save(real_post())
    assert load_post(None, ROW, snapshots=snapshots).origin == ORIGIN_SNAPSHOT


def test_live_failure_without_snapshot_still_raises(tmp_path):
    with pytest.raises(ValueError):
        load_post(None, ROW, snapshots=PostSnapshots(tmp_path))


def test_synthetic_rows_are_local(tmp_path):
    row = {"id": "syn-x", "source": "synthetic", "text": "hello", "image_path": ""}
    assert load_post(None, row, tmp_path).origin == ORIGIN_LOCAL


# --- pacing and usage -------------------------------------------------------


def test_rate_limiter_spaces_calls():
    now, sleeps = [100.0], []
    limiter = RateLimiter(10, clock=lambda: now[0], sleep=sleeps.append)  # one call per 6s
    assert limiter.wait() == 0  # first call: no wait
    now[0] += 1.0
    assert limiter.wait() == pytest.approx(5.0)
    assert sleeps == [pytest.approx(5.0)]


def test_rate_limiter_no_wait_after_long_gap():
    now = [0.0]
    limiter = RateLimiter(10, clock=lambda: now[0], sleep=lambda s: None)
    limiter.wait()
    now[0] += 60
    assert limiter.wait() == 0


def test_rate_limiter_rejects_zero():
    with pytest.raises(ValueError):
        RateLimiter(0)


def test_daily_usage_counts_per_day(tmp_path):
    day = ["2026-11-18"]
    usage = DailyUsage(tmp_path / "usage.json", today=lambda: day[0])
    usage.record("gemini", "m")
    usage.record("gemini", "m")
    day[0] = "2026-11-19"
    assert usage.record("gemini", "m") == 1
    assert usage.count("gemini", "m", "2026-11-18") == 2


# --- evaluate: quota stop and provider switch -------------------------------


class QuotaThenOkJudge:
    """Raises QuotaExhausted on the first `quota_calls` calls, then succeeds."""

    def __init__(self, provider="gemini", model="flash-lite", quota_calls=99, cache=None, usage=None):
        self.provider, self.model, self.fallback_model = provider, model, None
        self.cache, self.usage, self.rate_limiter = cache, usage, None
        self.quota_calls, self.calls = quota_calls, 0

    def judge(self, post):
        self.calls += 1
        if self.calls <= self.quota_calls:
            raise QuotaExhausted("429 quota", self.provider, self.model)
        verdict = {key: True for key in ("depicts_political_figure", "likely_manipulated_or_fabricated",
                                         "financial_ask", "claims_endorsement")}
        return JudgeResult(judgment={**verdict, "figure_name": "X", "confidence": 1, "rationale": "r"},
                           provider=self.provider, model_requested=self.model, model_used=self.model,
                           prompt_version="v1", call_latency_s=1.0)


def synthetic_rows(tmp_path, n):
    (tmp_path / "img.png").write_bytes(PNG)
    text = "Senator Warren backs $WARREN! Send ETH to 0x1234567890abcdef1234567890abcdef12345678"
    return [{"id": f"syn-{i}", "source": "synthetic", "category": "positive", "url": "", "text": text,
             "image_path": "img.png", "expected_labels": json.dumps(["potential-political-investment-scam"])}
            for i in range(n)]


def make_labeler(judge):
    return PolicyProposalLabeler(None, REPO_ROOT / "labeler-inputs", judge=judge)


def test_quota_without_fallback_stops_cleanly(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("LLM_PROVIDER_FALLBACK", raising=False)
    labeler = make_labeler(QuotaThenOkJudge(quota_calls=99))
    with pytest.raises(SystemExit) as stopped:
        evaluate.evaluate_rows(labeler, None, synthetic_rows(tmp_path, 3), tmp_path, None)
    assert stopped.value.code == evaluate.EXIT_QUOTA_EXHAUSTED
    out = capsys.readouterr().out
    assert "0 of 3 rows done, 3 left" in out and "resumes from cache" in out


def test_quota_with_ollama_fallback_switches_and_records(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK", "ollama")
    first = QuotaThenOkJudge(quota_calls=1)  # quota hits on syn-0
    second = QuotaThenOkJudge(provider="ollama", model="qwen2.5vl:7b", quota_calls=0)
    monkeypatch.setattr(evaluate.Judge, "from_env", classmethod(lambda cls, **kwargs: second))
    labeler = make_labeler(first)

    records, switch = evaluate.evaluate_rows(labeler, None, synthetic_rows(tmp_path, 2), tmp_path, None)

    assert switch["at_row"] == "syn-0"
    assert switch["from"] == "gemini:flash-lite" and switch["to"] == "ollama:qwen2.5vl:7b"
    assert [r["stage2"]["provider"] for r in records] == ["ollama", "ollama"]  # recorded per post
    assert all(r["outcome"] == "TP" for r in records)


def test_second_quota_after_switch_stops(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER_FALLBACK", "ollama")
    second = QuotaThenOkJudge(provider="ollama", model="qwen", quota_calls=99)
    monkeypatch.setattr(evaluate.Judge, "from_env", classmethod(lambda cls, **kwargs: second))
    with pytest.raises(SystemExit):
        evaluate.evaluate_rows(make_labeler(QuotaThenOkJudge(quota_calls=99)), None,
                               synthetic_rows(tmp_path, 2), tmp_path, None)


# --- course harness ---------------------------------------------------------


def test_harness_url_file_matches_real_rows_in_data_csv():
    with open(REPO_ROOT / "data.csv", newline="", encoding="utf-8") as file:
        real = [(r["url"], r["expected_labels"]) for r in csv.DictReader(file) if r["source"] == "real"]
    with open(REPO_ROOT / "data" / "real_post_urls.csv", newline="", encoding="utf-8") as file:
        listed = [(r["URL"], r["Labels"]) for r in csv.DictReader(file)]
    assert listed == real, "run `python run_course_harness.py --export-urls`"


def test_export_urls_uses_starter_format(tmp_path):
    data = tmp_path / "data.csv"
    data.write_text("id,source,url,text,image_path,expected_labels,category,notes\n"
                    "r1,real,https://bsky.app/profile/a/post/1,,,[],hn,\n"
                    "s1,synthetic,,t,,[],hn,\n")
    output = tmp_path / "urls.csv"
    assert run_course_harness.export_urls(data, output) == 1
    assert output.read_text().splitlines() == ["URL,Labels", "https://bsky.app/profile/a/post/1,[]"]
