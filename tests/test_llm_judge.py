"""Tests for Stage 2: prompt, output parsing, decision, cache, retries and fallback.

A scripted fake backend stands in for Gemini/Ollama, so no network is used.
"""

import json

import pytest

from labeler.cache import JudgmentCache, cache_key, post_fingerprint
from labeler.llm_judge import (
    PROMPT_VERSION,
    BackendError,
    Judge,
    JudgmentParseError,
    ModelResponse,
    build_prompt,
    image_mime_type,
    meets_all_criteria,
    parse_judgment,
)
from labeler.loader import SOURCE_SYNTHETIC, Post

VALID = {
    "depicts_political_figure": True,
    "figure_name": "Elizabeth Warren",
    "likely_manipulated_or_fabricated": True,
    "financial_ask": True,
    "claims_endorsement": True,
    "confidence": 0.9,
    "rationale": "Fake broadcast with a presale ask.",
}


def make_post(text="Send ETH now", source_id="syn-001", images=(b"\x89PNG...",)) -> Post:
    return Post(
        source_id=source_id, text=text, source=SOURCE_SYNTHETIC,
        images=list(images), alt_texts=[""] * len(images), links=["https://x.invalid"],
    )


class ScriptedBackend:
    """Returns (or raises) the scripted outcomes in order and records each call."""

    provider = "fake"

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def generate(self, model, prompt, images):
        self.calls.append(model)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return ModelResponse(text=outcome, model=model, input_tokens=100, output_tokens=20, thought_tokens=5)


def make_judge(backend, tmp_path=None, fallback="lite", sleeps=None) -> Judge:
    cache = JudgmentCache(tmp_path / "cache") if tmp_path else None
    return Judge(
        backend, model="flash", fallback_model=fallback, cache=cache,
        sleep=(sleeps.append if sleeps is not None else (lambda _s: None)),
    )


# --- prompt and parsing -----------------------------------------------------


def test_build_prompt_includes_all_post_text():
    post = Post(
        source_id="x", text="body text", source=SOURCE_SYNTHETIC, images=[b"a", b"b"],
        alt_texts=["first alt", ""], links=["https://x.invalid"], embedded_texts=["card title"],
    )
    prompt = build_prompt(post)
    for expected in ("body text", "IMAGES: 2", "Image 1 alt text: first alt", "Image 2 alt text: (none)",
                     "card title", "https://x.invalid"):
        assert expected in prompt


def test_parse_valid_judgment():
    assert parse_judgment(json.dumps(VALID)) == VALID


def test_parse_strips_code_fence():
    assert parse_judgment("```json\n" + json.dumps(VALID) + "\n```") == VALID


@pytest.mark.parametrize(
    "change",
    [
        {"financial_ask": "yes"},  # not a boolean
        {"confidence": 1.5},
        {"confidence": True},
        {"figure_name": 7},
        {"rationale": None},
    ],
)
def test_parse_rejects_schema_violations(change):
    with pytest.raises(JudgmentParseError):
        parse_judgment(json.dumps({**VALID, **change}))


def test_parse_rejects_non_json_and_missing_fields():
    with pytest.raises(JudgmentParseError):
        parse_judgment("I think this is a scam")
    with pytest.raises(JudgmentParseError):
        parse_judgment(json.dumps({k: v for k, v in VALID.items() if k != "claims_endorsement"}))


def test_label_needs_all_four_criteria():
    assert meets_all_criteria(VALID)
    for field_name in ("depicts_political_figure", "likely_manipulated_or_fabricated",
                       "financial_ask", "claims_endorsement"):
        assert not meets_all_criteria({**VALID, field_name: False})


def test_image_mime_type():
    assert image_mime_type(b"\x89PNG\r\n") == "image/png"
    assert image_mime_type(b"\xff\xd8\xff") == "image/jpeg"
    assert image_mime_type(b"RIFF\x00\x00\x00\x00WEBP") == "image/webp"


# --- judging, retries, fallback ---------------------------------------------


def test_judge_success():
    backend = ScriptedBackend(json.dumps(VALID))
    result = make_judge(backend).judge(make_post())
    assert result.meets_all_criteria
    assert result.model_used == "flash"
    assert result.attempts == 1 and not result.fallback_used and not result.cache_hit
    assert (result.input_tokens, result.output_tokens, result.thought_tokens) == (100, 20, 5)


def test_retries_503_with_backoff_then_succeeds():
    sleeps = []
    backend = ScriptedBackend(BackendError("overloaded", 503), BackendError("overloaded", 503), json.dumps(VALID))
    result = make_judge(backend, sleeps=sleeps).judge(make_post())
    assert result.meets_all_criteria
    assert result.attempts == 3
    assert sleeps == [2.0, 4.0]
    assert backend.calls == ["flash", "flash", "flash"]


def test_falls_back_after_exhausting_retries():
    errors = [BackendError("overloaded", 503)] * 3
    backend = ScriptedBackend(*errors, json.dumps(VALID))
    result = make_judge(backend).judge(make_post())
    assert result.fallback_used and result.model_used == "lite"
    assert result.attempts == 4


def test_daily_quota_goes_straight_to_fallback():
    quota = BackendError("429 RESOURCE_EXHAUSTED GenerateRequestsPerDayPerProjectPerModel-FreeTier", 429)
    backend = ScriptedBackend(quota, json.dumps(VALID))
    result = make_judge(backend).judge(make_post())
    assert backend.calls == ["flash", "lite"]
    assert result.fallback_used


def test_per_minute_429_is_retried():
    assert BackendError("429 rate limit per minute", 429).retryable
    assert not BackendError("bad request", 400).retryable


def test_total_failure_gives_error_and_no_label():
    backend = ScriptedBackend(BackendError("bad key", 403), BackendError("bad key", 403))
    result = make_judge(backend).judge(make_post())
    assert result.error and "bad key" in result.error
    assert result.judgment is None and not result.meets_all_criteria
    assert result.attempts == 2


def test_unparseable_output_is_an_error_not_a_verdict():
    result = make_judge(ScriptedBackend("not json")).judge(make_post())
    assert result.error.startswith("parse:")
    assert not result.meets_all_criteria
    assert result.raw_text == "not json"


# --- cache ------------------------------------------------------------------


def test_second_judgment_is_a_cache_hit(tmp_path):
    backend = ScriptedBackend(json.dumps(VALID))
    judge = make_judge(backend, tmp_path)
    first = judge.judge(make_post())
    second = judge.judge(make_post())
    assert not first.cache_hit and second.cache_hit
    assert second.judgment == first.judgment
    assert second.attempts == 0
    assert second.llm_latency_s == first.llm_latency_s  # original call latency is preserved
    assert (second.input_tokens, second.output_tokens) == (100, 20)
    assert len(backend.calls) == 1


def test_cache_works_without_any_backend_call(tmp_path):
    make_judge(ScriptedBackend(json.dumps(VALID)), tmp_path).judge(make_post())
    no_calls_left = ScriptedBackend()  # would raise IndexError if called
    assert make_judge(no_calls_left, tmp_path).judge(make_post()).cache_hit


def test_errors_are_not_cached(tmp_path):
    make_judge(ScriptedBackend("not json"), tmp_path).judge(make_post())
    assert list(tmp_path.rglob("*.json")) == []


def test_cache_key_changes_with_content_model_and_prompt_version():
    post = make_post()
    key = cache_key(post, "flash", PROMPT_VERSION)
    assert key == cache_key(make_post(), "flash", PROMPT_VERSION)
    assert key != cache_key(make_post(text="edited"), "flash", PROMPT_VERSION)
    assert key != cache_key(make_post(images=(b"other",)), "flash", PROMPT_VERSION)
    assert key != cache_key(post, "lite", PROMPT_VERSION)
    assert key != cache_key(post, "flash", "v999")


def test_fingerprint_ignores_source_id():
    assert post_fingerprint(make_post(source_id="a")) == post_fingerprint(make_post(source_id="b"))


def test_cache_entry_records_provenance(tmp_path):
    make_judge(ScriptedBackend(json.dumps(VALID)), tmp_path).judge(make_post())
    entry = json.loads(next((tmp_path / "cache").glob("*.json")).read_text())
    assert entry["source_id"] == "syn-001"
    assert entry["prompt_version"] == PROMPT_VERSION
    assert entry["model_used"] == "flash"
    assert "created_at" in entry and "cache_hit" not in entry
