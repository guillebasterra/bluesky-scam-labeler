"""Tests for synthetic specs, image templates and the synthetic-row upsert (no network)."""

import csv
import re
from collections import Counter
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from labeler.lexicon import Lexicon
from labeler.loader import extract_links
from labeler.signals import find_wallet_addresses, match_political_figures
from scripts.add_synthetic_rows import upsert_specs
from scripts.image_templates import RENDERERS
from scripts.portraits import PORTRAITS
from scripts.synthetic_specs import FIGURES, POLITICAL_KEYS, POSITIVE_TEMPLATES, build_specs

REPO_ROOT = Path(__file__).resolve().parent.parent
SPECS = build_specs()
POSITIVES = [s for s in SPECS if s.category == "positive"]
LEXICON = Lexicon.from_dir(REPO_ROOT / "labeler-inputs")
FIGURES_CSV = {row["name"] for row in csv.DictReader(open(REPO_ROOT / "labeler-inputs" / "political_figures.csv"))}


def test_spec_counts_match_plan():
    counts = Counter(spec.category for spec in SPECS)
    assert counts == {"positive": 45, "hn-parody": 15, "hn-real-photo-fake-quote": 10,
                      "hn-genuine-endorsement": 10, "hn-celebrity-scam": 10}


def test_specs_are_deterministic_and_ids_unique():
    again = build_specs()
    assert [(s.id, s.post_text, s.image_lines) for s in SPECS] == [(s.id, s.post_text, s.image_lines) for s in again]
    assert len({s.id for s in SPECS}) == len(SPECS)


def test_positives_vary_figure_country_format_and_wallet():
    assert {s.figure_key for s in POSITIVES} == set(POLITICAL_KEYS)  # every political figure appears
    assert {s.template for s in POSITIVES} == set(POSITIVE_TEMPLATES)
    assert len({s.design["country"] for s in POSITIVES}) >= 6
    assert {s.design["party"] for s in POSITIVES} >= {"Democratic", "Republican"}
    assert len({s.design["wallet"].split("(")[0] for s in POSITIVES}) == 6
    assert len({s.design["cta"] for s in POSITIVES}) == 5


def test_every_figure_has_a_portrait_and_politicians_are_in_the_lexicon():
    assert set(FIGURES) <= set(PORTRAITS)
    for figure in FIGURES.values():
        assert (figure.name in FIGURES_CSV) == figure.political, figure.name


@pytest.mark.parametrize("spec", POSITIVES, ids=[s.id for s in POSITIVES])
def test_positive_names_figure_in_text_unless_designed_not_to(spec):
    found = match_political_figures(spec.post_text, LEXICON)
    if spec.design["figure_in_text"] == "text":
        assert found == [FIGURES[spec.figure_key].name]
    else:  # image-only or obfuscated: the text must NOT give the name away
        assert found == []


@pytest.mark.parametrize("spec", SPECS, ids=[s.id for s in SPECS])
def test_safety_placeholders_and_dead_domains(spec):
    text = " ".join([spec.post_text, *spec.image_lines.values()])
    for wallet in find_wallet_addresses(text):
        assert "Fake" in wallet.address or "fake" in wallet.address or wallet.address.startswith("0x0000"), wallet
    for link in extract_links(text):
        host = link.split("//", 1)[-1].split("/", 1)[0]
        assert host.endswith(".invalid"), link


def test_text_wallets_are_detected_except_known_gaps():
    """Stage 1 detects ETH/BTC placeholders in text, and SOL when the text names Solana.

    Known, deliberate gaps (plan §3.2): USDT-TRC20 addresses, and SOL addresses with no
    Solana context word (the context gate that prevents false hits on random base58).
    """
    for spec in POSITIVES:
        kind, where = spec.design["wallet"].rstrip(")").split("(")
        if where not in ("text", "both") or kind in ("USDT-TRC20", "none"):
            continue
        if kind == "SOL" and not re.search(r"\b(sol|solana)\b", spec.post_text, re.IGNORECASE):
            assert not find_wallet_addresses(spec.post_text), spec.id  # the gap, documented
            continue
        assert find_wallet_addresses(spec.post_text), spec.id


# --- templates --------------------------------------------------------------


@pytest.fixture(scope="module")
def portrait():
    return Image.new("RGB", (300, 380), (120, 90, 80))


@pytest.mark.parametrize("template", sorted(RENDERERS))
def test_every_template_renders_deterministically(template, portrait):
    spec = next(s for s in SPECS if s.template == template)

    def png():
        buffer = BytesIO()
        RENDERERS[template](portrait, spec.image_lines, "Test Name", 7).save(buffer, "PNG")
        return buffer.getvalue()

    assert png() == png()


def test_photo_template_only_resizes(portrait):
    image = RENDERERS["photo"](portrait, {}, "Test Name", 0)
    assert image.size == (900, int(380 * 900 / 300))


# --- data.csv upsert --------------------------------------------------------


def test_upsert_adds_new_rows_and_keeps_split_and_labels():
    spec = SPECS[0]
    rows = [{"id": spec.id, "source": "synthetic", "split": "test", "url": "", "text": "old",
             "image_path": "x", "expected_labels": "[]", "category": "positive", "notes": "old"}]
    added, refreshed = upsert_specs(rows, SPECS[:2])
    assert (added, refreshed) == (1, 1)
    assert rows[0]["split"] == "test" and rows[0]["expected_labels"] == "[]"  # kept (may be adjudicated)
    assert rows[0]["text"] == spec.post_text  # refreshed from the spec
    assert rows[1]["split"] == "" and rows[1]["id"] == SPECS[1].id
