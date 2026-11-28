"""Pure helpers behind the demo dashboard (scripts/dashboard.py), kept separate so they are unit-tested.

Nothing here calls an API or Streamlit: it loads posts from disk, builds posts from uploads,
and turns pipeline results into the rows and words the dashboard shows.
"""

import hashlib
from pathlib import Path
from typing import List, Optional, Tuple

from labeler import LABEL
from labeler.cache import JudgmentCache
from labeler.loader import ORIGIN_LOCAL, SOURCE_REAL, Post, extract_links, post_from_row
from labeler.metrics import OUTCOME_ERROR
from labeler.snapshots import PostSnapshots
from labeler.signals import SKIP_NO_IMAGE, Stage1Result

UPLOAD_SOURCE = "upload"

# Demo picks shown first in the post menu: (row id, why it's worth showing).
DEMO_PICKS = (
    ("syn-pos-024", "scam: Obama in a fake meme-coin promo, never named in the text"),
    ("real-011", "tricky negative: real news post showing a scam ad stamped FAKE"),
    ("real-009", "our one false positive: a real scam warning"),
)

# The judge's four yes/no answers, in plain words (criterion 1 is split into a and b).
CRITERIA_QUESTIONS = (
    ("depicts_political_figure", "1a · Shows a real political figure?"),
    ("likely_manipulated_or_fabricated", "1b · Image fabricated or manipulated?"),
    ("financial_ask", "2 · Investment pitch + call to action?"),
    ("claims_endorsement", "3 · False endorsement by the figure?"),
)


class ReadOnlyCache:
    """Reads the committed LLM cache but never writes to it, so demo calls leave cache/ untouched."""

    def __init__(self, cache: Optional[JudgmentCache] = None):
        self.cache = cache or JudgmentCache()

    def get(self, key: str) -> Optional[dict]:
        return self.cache.get(key)

    def put(self, key: str, entry: dict) -> None:
        """Deliberately a no-op."""


def row_menu_label(row: dict) -> str:
    """One line per data.csv row for the post picker."""
    expected = "scam" if LABEL in row["expected_labels"] else "not a scam"
    return f"{row['id']} · {row['source']} · {row['category']} · {expected} · {row['split']}"


def ordered_rows(rows: List[dict]) -> List[dict]:
    """Demo picks first (in DEMO_PICKS order), then every other row in data.csv order."""
    by_id = {row["id"]: row for row in rows}
    picks = [by_id[row_id] for row_id, _ in DEMO_PICKS if row_id in by_id]
    pick_ids = {row["id"] for row in picks}
    return picks + [row for row in rows if row["id"] not in pick_ids]


def demo_pick_note(row_id: str) -> Optional[str]:
    """Why a demo pick is interesting, or None for other rows."""
    return dict(DEMO_PICKS).get(row_id)


def load_row_offline(row: dict, snapshots: PostSnapshots, base_dir: Path = Path(".")) -> Post:
    """A data.csv row as a Post without any network: synthetic from disk, real from its saved snapshot."""
    if row["source"] == SOURCE_REAL:
        return snapshots.load(row["id"])
    return post_from_row(row, base_dir)


def post_from_upload(image: bytes, text: str, alt_text: str = "") -> Post:
    """A post built from an uploaded image and typed text (links found the same way as synthetic rows)."""
    digest = hashlib.sha256(image + text.encode("utf-8")).hexdigest()[:10]
    return Post(
        source_id=f"upload-{digest}",
        text=text,
        source=UPLOAD_SOURCE,
        images=[image],
        alt_texts=[alt_text],
        links=extract_links(text),
        origin=ORIGIN_LOCAL,
    )


def upload_key(image: Optional[bytes], text: str) -> str:
    """Stable key for one upload, so a Streamlit rerun reuses its result instead of calling the model again."""
    return hashlib.sha256((image or b"") + b"\0" + text.encode("utf-8")).hexdigest()


def stage1_verdict(stage1: Stage1Result) -> Tuple[str, str]:
    """(status, sentence) for the keyword filter: status is 'skip', 'pass' or 'stop'."""
    if stage1.skip_reason:
        reason = "it has no image" if stage1.skip_reason == SKIP_NO_IMAGE else "it only has a video"
        return "skip", f"Out of scope: {reason}, so no label and no model call."
    if stage1.flagged:
        return "pass", f"Flagged ({', '.join(stage1.flag_reasons)}): sent to the AI judge."
    return "stop", "No scam signals in the text: no label, and the model is never called."


def stage1_signal_rows(stage1: Stage1Result) -> List[Tuple[str, str]]:
    """(signal, what matched) rows for the keyword filter table; '-' when nothing matched."""
    wallets = [f"{wallet.chain} {wallet.address[:12]}…" for wallet in stage1.wallets]
    links = [shorten(link) for link in stage1.links]
    signals = (
        ("Political figures", stage1.political_figures),
        ("Money / investment words", stage1.financial_terms),
        ("Scam lure phrases", stage1.lure_terms),
        ("Crypto wallets", wallets),
        ("Calls to action", stage1.calls_to_action),
        ("Links", links),
    )
    return [(name, ", ".join(matches) if matches else "-") for name, matches in signals]


def shorten(text: str, limit: int = 48) -> str:
    """Cut long strings (links) so table cells stay one line on screen."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def criteria_rows(judgment: dict) -> List[Tuple[str, bool]]:
    """(plain question, answer) for each criterion the judge answered."""
    return [(question, bool(judgment[key])) for key, question in CRITERIA_QUESTIONS]


def label_sentence(labels: List[str]) -> str:
    """The final output in words."""
    return f"Labeled: {LABEL}" if LABEL in labels else "No label: []"


def matches_expected(labels: List[str], row: dict) -> bool:
    """Whether the labeler's output agrees with our ground-truth label for the row."""
    return (LABEL in labels) == (LABEL in row["expected_labels"])


def tally_outcomes(records: List[dict]) -> dict:
    """Count TP / FP / TN / FN / ERROR outcomes in evaluate.py records."""
    counts = {"TP": 0, "FP": 0, "TN": 0, "FN": 0, OUTCOME_ERROR: 0}
    for record in records:
        counts[record["outcome"]] = counts.get(record["outcome"], 0) + 1
    return counts


def percent(value: Optional[float]) -> str:
    """0.9677 -> '96.8%'; None (undefined rate) -> 'n/a'."""
    return "n/a" if value is None else f"{value * 100:.1f}%"
