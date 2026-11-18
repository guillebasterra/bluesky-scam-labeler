"""Bluesky labeler for political deepfake investment scams (CS 5342 A3, Team 4).

Label: `potential-political-investment-scam`, applied only when all three A2
criteria hold (synthetic political likeness, financial lure + call to action,
false endorsement). Pipeline (plan §3):

    loader -> Stage 1 (cheap signals + scope rules) -> Stage 2 (LLM judge, flagged posts only)

`PolicyProposalLabeler` keeps the starter's `__init__(client, input_dir)` and
`moderate_post(url) -> List[str]` signatures so the course `test_labeler.py`
can drive it. `decide` returns the full decision trail used by the eval and demo.
"""

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from atproto import Client

from labeler import LABEL
from labeler.lexicon import Lexicon
from labeler.llm_judge import Judge, JudgeResult
from labeler.loader import Post, post_from_bluesky_url
from labeler.signals import Stage1Result, run_stage1


@dataclass
class Decision:
    """Labels for one post plus every intermediate result that produced them."""

    labels: List[str]
    stage1: Stage1Result
    stage2: Optional[JudgeResult] = None
    latency_s: dict = field(default_factory=dict)  # stage name -> seconds (this run)

    @property
    def reached_stage2(self) -> bool:
        return self.stage2 is not None

    def explain(self) -> str:
        """Human-readable reason for the labels."""
        lines = [f"labels: {self.labels or '[]'}", self.stage1.summary()]
        if self.stage2 is None:
            lines.append("stage2: not run")
        elif self.stage2.error:
            lines.append(f"stage2: ERROR {self.stage2.error} -> no label")
        else:
            verdict = {k: v for k, v in self.stage2.judgment.items() if k != "rationale"}
            lines.append(f"stage2 ({self.stage2.model_used}, cache_hit={self.stage2.cache_hit}): {verdict}")
            lines.append(f"rationale: {self.stage2.judgment['rationale']}")
        return "\n".join(lines)


class PolicyProposalLabeler:
    """Labels posts that potentially match the political deepfake investment scam policy."""

    def __init__(
        self,
        client: Client,
        input_dir,
        judge: Optional[Judge] = None,
        use_llm: bool = True,
    ):
        """
        Args:
            client: Logged-in atproto client (used to fetch posts by URL).
            input_dir: Directory with the Stage 1 term lists (labeler-inputs/).
            judge: Stage 2 judge; built from .env when omitted.
            use_llm: False runs Stage 1 only (the ablation): flagged posts get the label.
        """
        self.client = client
        self.lexicon = Lexicon.from_dir(Path(input_dir))
        self.use_llm = use_llm
        self.judge = judge if judge is not None or not use_llm else Judge.from_env()

    def moderate_post(self, url: str) -> List[str]:
        """Apply moderation to the post specified by the given url."""
        return self.moderate_record(post_from_bluesky_url(self.client, url))

    def moderate_record(self, post: Post) -> List[str]:
        """Apply moderation to an already-loaded post (e.g. a local data.csv row)."""
        return self.decide(post).labels

    def explain(self, post: Post) -> str:
        """Signals fired and LLM rationale for one post."""
        return self.decide(post).explain()

    def decide(self, post: Post) -> Decision:
        """Run the pipeline and keep every intermediate result."""
        start = time.perf_counter()
        stage1 = run_stage1(post, self.lexicon)
        latency = {"stage1": time.perf_counter() - start}
        if not stage1.flagged:
            return Decision(labels=[], stage1=stage1, latency_s=latency)
        if not self.use_llm:
            return Decision(labels=[LABEL], stage1=stage1, latency_s=latency)

        start = time.perf_counter()
        stage2 = self.judge.judge(post)
        latency["stage2"] = time.perf_counter() - start
        labels = [LABEL] if stage2.meets_all_criteria else []
        return Decision(labels=labels, stage1=stage1, stage2=stage2, latency_s=latency)
