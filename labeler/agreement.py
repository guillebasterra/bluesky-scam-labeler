"""Inter-annotator agreement (plan §5): Cohen's kappa and answer normalization."""

from collections import Counter
from typing import List, Optional

YES, NO = "yes", "no"
YES_WORDS = {"yes", "y", "true", "1"}
NO_WORDS = {"no", "n", "false", "0"}


def normalize_answer(value: str) -> Optional[str]:
    """'Y', 'yes', 'TRUE', '1' -> 'yes'; 'n', 'no', ... -> 'no'; anything else -> None."""
    cleaned = (value or "").strip().lower()
    if cleaned in YES_WORDS:
        return YES
    if cleaned in NO_WORDS:
        return NO
    return None


def percent_agreement(first: List[str], second: List[str]) -> Optional[float]:
    """Share of items where both annotators gave the same answer."""
    if not first:
        return None
    return round(sum(a == b for a, b in zip(first, second)) / len(first), 4)


def cohen_kappa(first: List[str], second: List[str]) -> Optional[float]:
    """Cohen's kappa for two annotators' answers on the same items.

    Returns None when kappa is undefined: no items, or chance agreement is 1
    (both annotators gave one identical answer to everything). Report percent
    agreement alongside it in that case.
    """
    if len(first) != len(second):
        raise ValueError("annotators must answer the same items")
    total = len(first)
    if total == 0:
        return None
    observed = sum(a == b for a, b in zip(first, second)) / total
    counts_a, counts_b = Counter(first), Counter(second)
    expected = sum(counts_a[label] * counts_b[label] for label in set(first) | set(second)) / total**2
    if expected == 1:
        return None
    return round((observed - expected) / (1 - expected), 4)
