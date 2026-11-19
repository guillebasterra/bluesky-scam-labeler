"""Judge one Bluesky post with a LIVE, uncached LLM call (for the video demo).

    python -m scripts.judge_live <bsky.app post URL>

Loads the post, runs Stage 1, then calls Gemini directly with the cache bypassed,
so the call really happens (and is counted in cache/usage.json), but nothing is
written to the committed cache. Prints the Stage 1 signals, the call's latency
and tokens, and the verdict. Stage 2 runs even if Stage 1 wouldn't flag the post,
so the call is always shown.
"""

import argparse
import os
from pathlib import Path

from atproto import Client
from dotenv import load_dotenv

from labeler import LABEL
from labeler.lexicon import Lexicon
from labeler.llm_judge import Judge
from labeler.loader import post_from_bluesky_url
from labeler.signals import run_stage1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="One live, uncached LLM judgment of a Bluesky post.")
    parser.add_argument("url", help="https://bsky.app/profile/<handle>/post/<rkey>")
    parser.add_argument("--inputs", type=Path, default=Path("labeler-inputs"))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    load_dotenv(Path(".env"), override=True)
    client = Client()
    client.login(os.getenv("USERNAME"), os.getenv("PW"))
    post = post_from_bluesky_url(client, args.url)
    print(f"post: {post.text[:200]!r}")
    print(f"images: {len(post.images)}  links: {post.links}")
    stage1 = run_stage1(post, Lexicon.from_dir(args.inputs))
    print(stage1.summary())

    judge = Judge.from_env()
    judge.cache = None  # bypass the cache: this call really goes to the model
    result = judge.judge(post)
    if result.error:
        print(f"LLM call failed ({result.error[:120]}); with no verdict the labeler applies no label.")
        return
    verdict = {key: value for key, value in result.judgment.items() if key != "rationale"}
    print(f"\nLIVE call to {result.provider}:{result.model_used}: {result.call_latency_s}s API time, "
          f"{result.attempts} attempt(s), tokens in/out {result.input_tokens}/{result.output_tokens}")
    print(f"verdict: {verdict}")
    print(f"rationale: {result.judgment['rationale']}")
    label = [LABEL] if stage1.flagged and result.meets_all_criteria else []
    print(f"labeler output: {label}" + ("" if stage1.flagged else "  (Stage 1 wouldn't have sent it to the LLM)"))


if __name__ == "__main__":
    main()
