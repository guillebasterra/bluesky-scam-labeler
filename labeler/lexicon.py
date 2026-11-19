"""Term lists for Stage 1 and a fast whole-word phrase matcher.

The lists live in labeler-inputs/ (the `input_dir` the starter passes to the
labeler) so the team can tune them without touching code:
    political_figures.csv  name, aliases (';'-separated), role, country, party
    financial_terms.csv    term, kind (asset | lure | scheme)
    cta_phrases.csv        phrase
"""

import csv
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Mapping

FIGURES_FILE = "political_figures.csv"
FINANCIAL_TERMS_FILE = "financial_terms.csv"
CTA_PHRASES_FILE = "cta_phrases.csv"
LURE_KINDS = ("lure", "scheme")  # financial-term kinds that describe an offer (not just an asset name)
ALIAS_SEPARATOR = ";"

# Characters that NFKD leaves alone but people use interchangeably.
PUNCTUATION_EQUIVALENTS = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'})
WHITESPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lowercase, strip accents, unify curly quotes, and collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", text)
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    unified = without_accents.translate(PUNCTUATION_EQUIVALENTS).lower()
    return WHITESPACE.sub(" ", unified).strip()


class PhraseMatcher:
    """Find whole-word occurrences of many phrases in one regex pass.

    Each phrase maps to a label (e.g. alias "potus" -> "Donald Trump"), and
    `find` returns the labels in first-seen order without duplicates.
    """

    def __init__(self, phrase_to_label: Mapping[str, str], allow_plural: bool = False):
        self.labels: Dict[str, str] = {normalize(p): label for p, label in phrase_to_label.items()}
        # Longest first so "claim now" wins over "claim".
        alternatives = "|".join(re.escape(p) for p in sorted(self.labels, key=len, reverse=True))
        plural = "(?:s|es)?" if allow_plural else ""
        self.pattern = re.compile(rf"(?<!\w)({alternatives}){plural}(?!\w)")

    def find(self, normalized_text: str) -> List[str]:
        """Return the labels of every phrase found in already-normalized text."""
        found = (self.labels[match.group(1)] for match in self.pattern.finditer(normalized_text))
        return list(dict.fromkeys(found))


@dataclass
class Lexicon:
    """Compiled matchers for the three Stage 1 term lists."""

    figures: PhraseMatcher
    financial_terms: PhraseMatcher
    cta_phrases: PhraseMatcher
    lure_terms: PhraseMatcher  # the lure / scheme subset of financial_terms

    @classmethod
    def from_dir(cls, input_dir: Path) -> "Lexicon":
        """Load and compile every term list in `input_dir`."""
        input_dir = Path(input_dir)
        financial_rows = read_rows(input_dir / FINANCIAL_TERMS_FILE)
        return cls(
            figures=PhraseMatcher(figure_aliases(read_rows(input_dir / FIGURES_FILE))),
            financial_terms=PhraseMatcher(identity_map(row["term"] for row in financial_rows), allow_plural=True),
            cta_phrases=PhraseMatcher(
                identity_map(row["phrase"] for row in read_rows(input_dir / CTA_PHRASES_FILE)),
                allow_plural=True,
            ),
            lure_terms=PhraseMatcher(
                identity_map(row["term"] for row in financial_rows if row.get("kind", "").strip() in LURE_KINDS),
                allow_plural=True,
            ),
        )


def read_rows(path: Path) -> List[Dict[str, str]]:
    """Read a CSV file into a list of dicts."""
    with open(path, newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def figure_aliases(rows: Iterable[Mapping[str, str]]) -> Dict[str, str]:
    """Map every alias (and the full name) to the figure's canonical name."""
    aliases = {}
    for row in rows:
        name = row["name"].strip()
        aliases[name] = name
        for alias in row["aliases"].split(ALIAS_SEPARATOR):
            if alias.strip():
                aliases[alias.strip()] = name
    return aliases


def identity_map(phrases: Iterable[str]) -> Dict[str, str]:
    """Use each phrase as its own label."""
    return {phrase.strip(): phrase.strip() for phrase in phrases if phrase.strip()}
