"""Tests for the end-to-end decision in policy_proposal_labeler.py (fake Stage 2)."""

from pathlib import Path

import pytest

from labeler import LABEL
from labeler.llm_judge import JudgeResult
from labeler.loader import SOURCE_SYNTHETIC, Post
from labeler.signals import SKIP_NO_IMAGE
from policy_proposal_labeler import PolicyProposalLabeler

REPO_ROOT = Path(__file__).resolve().parent.parent
SCAM_TEXT = "Senator Warren backs $WARREN! Send ETH to 0x1234567890abcdef1234567890abcdef12345678"
VERDICT = {
    "depicts_political_figure": True, "figure_name": "Elizabeth Warren",
    "likely_manipulated_or_fabricated": True, "financial_ask": True, "claims_endorsement": True,
    "confidence": 0.9, "rationale": "fake broadcast",
}


class FakeJudge:
    """Returns a fixed verdict (or error) and counts calls."""

    provider, model, fallback_model = "fake", "fake-model", None

    def __init__(self, judgment=None, error=None):
        self.judgment, self.error, self.calls = judgment, error, 0

    def judge(self, post):
        self.calls += 1
        return JudgeResult(
            judgment=self.judgment, provider="fake", model_requested="fake-model",
            model_used=None if self.error else "fake-model", prompt_version="v1", error=self.error,
        )


def make_post(text=SCAM_TEXT, images=1) -> Post:
    return Post(source_id="t", text=text, source=SOURCE_SYNTHETIC, images=[b"img"] * images,
                alt_texts=[""] * images)


def make_labeler(judge=None, use_llm=True) -> PolicyProposalLabeler:
    return PolicyProposalLabeler(None, REPO_ROOT / "labeler-inputs", judge=judge, use_llm=use_llm)


def test_flagged_post_with_all_criteria_gets_label():
    judge = FakeJudge(VERDICT)
    decision = make_labeler(judge).decide(make_post())
    assert decision.labels == [LABEL]
    assert decision.reached_stage2 and judge.calls == 1
    assert set(decision.latency_s) == {"stage1", "stage2"}


def test_stage2_rejection_means_no_label():
    decision = make_labeler(FakeJudge({**VERDICT, "claims_endorsement": False})).decide(make_post())
    assert decision.labels == []


def test_stage2_error_means_no_label():
    decision = make_labeler(FakeJudge(error="503 forever")).decide(make_post())
    assert decision.labels == []
    assert "ERROR" in decision.explain()


def test_unflagged_post_never_calls_llm():
    judge = FakeJudge(VERDICT)
    decision = make_labeler(judge).decide(make_post(text="lovely weather today"))
    assert decision.labels == [] and judge.calls == 0 and not decision.reached_stage2


def test_no_image_post_never_calls_llm():
    judge = FakeJudge(VERDICT)
    decision = make_labeler(judge).decide(make_post(images=0))
    assert decision.labels == [] and judge.calls == 0
    assert decision.stage1.skip_reason == SKIP_NO_IMAGE


def test_stage1_only_mode_labels_every_flag():
    decision = make_labeler(use_llm=False).decide(make_post())
    assert decision.labels == [LABEL] and not decision.reached_stage2


def test_moderate_record_and_explain():
    labeler = make_labeler(FakeJudge(VERDICT))
    assert labeler.moderate_record(make_post()) == [LABEL]
    assert "rationale: fake broadcast" in labeler.explain(make_post())


def test_moderate_post_keeps_starter_signature(monkeypatch):
    import policy_proposal_labeler as module

    monkeypatch.setattr(module, "post_from_bluesky_url", lambda client, url: make_post())
    assert make_labeler(FakeJudge(VERDICT)).moderate_post("https://bsky.app/profile/x/post/y") == [LABEL]


@pytest.mark.parametrize("use_llm", [True, False])
def test_constructor_accepts_starter_arguments(use_llm):
    labeler = PolicyProposalLabeler(None, str(REPO_ROOT / "labeler-inputs"), judge=FakeJudge(), use_llm=use_llm)
    assert labeler.lexicon is not None
