"""Tests for Stage 1 signals, scope rules and the flag rule.

Uses the real term lists in labeler-inputs/, so these tests also guard the
lists themselves against regressions (e.g. an alias that collides).
"""

import csv
from pathlib import Path

import pytest

from labeler.lexicon import Lexicon, PhraseMatcher, normalize
from labeler.loader import SOURCE_REAL, SOURCE_SYNTHETIC, Post, extract_links
from labeler.signals import (
    REASON_IMAGE_LURE,
    REASON_NAMED_FIGURE,
    REASON_WALLET_LURE,
    SKIP_NO_IMAGE,
    SKIP_VIDEO_ONLY,
    Stage1Result,
    Wallet,
    find_calls_to_action,
    find_wallet_addresses,
    flag_reasons,
    match_financial_terms,
    match_political_figures,
    run_stage1,
    scope_skip_reason,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
ETH = "0x1234567890abcdef1234567890abcdef12345678"
BTC_BECH32 = "bc1qfakeaddressfakeaddressfakeaddress"  # format-valid placeholders,
BTC_LEGACY = "1FakeAddressXyzXyz23456789ab"  # not real wallets
SOL = "FakeSo1anaAddressXyz23456789abcdefgh"


@pytest.fixture(scope="module")
def lexicon() -> Lexicon:
    return Lexicon.from_dir(REPO_ROOT / "labeler-inputs")


def make_post(text: str = "", images: int = 1, links=None, has_video: bool = False, **kwargs) -> Post:
    """A post with `images` placeholder images (content is irrelevant to Stage 1)."""
    return Post(
        source_id=kwargs.pop("source_id", "test"),
        text=text,
        source=SOURCE_SYNTHETIC,
        images=[b"img"] * images,
        alt_texts=kwargs.pop("alt_texts", [""] * images),
        links=links or [],
        has_video=has_video,
        **kwargs,
    )


# --- normalization and matching ---------------------------------------------


def test_normalize_strips_accents_quotes_and_whitespace():
    assert normalize("  Lúla’s   NEW\n coin ") == "lula's new coin"


def test_phrase_matcher_is_whole_word():
    matcher = PhraseMatcher({"trump": "Donald Trump"})
    assert matcher.find("trump's coin") == ["Donald Trump"]
    assert matcher.find("$trump to the moon") == ["Donald Trump"]
    assert matcher.find("a trumpet solo") == []


def test_phrase_matcher_prefers_longest_and_dedupes():
    matcher = PhraseMatcher({"claim": "claim", "claim now": "claim now"})
    assert matcher.find("claim now! claim now!") == ["claim now"]


def test_phrase_matcher_plural_only_when_allowed():
    assert PhraseMatcher({"airdrop": "airdrop"}, allow_plural=True).find("airdrops") == ["airdrop"]
    assert PhraseMatcher({"airdrop": "airdrop"}).find("airdrops") == []


def test_lexicon_from_dir(tmp_path):
    (tmp_path / "political_figures.csv").write_text(
        "name,aliases,role,country,party\nJane Doe,doe;$doe,senator,US,X\n"
    )
    (tmp_path / "financial_terms.csv").write_text("term,kind\npresale,lure\n")
    (tmp_path / "cta_phrases.csv").write_text("phrase\ndm\n")

    lexicon = Lexicon.from_dir(tmp_path)

    assert lexicon.figures.find(normalize("$DOE presale")) == ["Jane Doe"]
    assert lexicon.financial_terms.find("presales") == ["presale"]


# --- political figures ------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Trump’s memecoin crashed", ["Donald Trump"]),
        ("$TRUMP airdrop live now", ["Donald Trump"]),
        ("Sen. Warren backs $WARREN", ["Elizabeth Warren"]),
        ("PM Carney and Poilievre debate", ["Mark Carney", "Pierre Poilievre"]),
        ("Zelenskyy speaks", ["Volodymyr Zelensky"]),
        ("Mayor Mamdani's housing fund", ["Zohran Mamdani"]),
    ],
)
def test_match_political_figures(lexicon, text, expected):
    assert match_political_figures(text, lexicon) == expected


@pytest.mark.parametrize(
    "text",
    [
        "Warren Buffett reveals his crypto pick",  # celebrity, not Sen. Warren
        "Bernie Madoff-style returns",
        "Harris Teeter weekly deals",
        "a trumpet player",
    ],
)
def test_no_false_figure_from_shared_names(lexicon, text):
    assert match_political_figures(text, lexicon) == []


# --- financial terms and CTAs -----------------------------------------------


def test_match_financial_terms(lexicon):
    text = "Join the AIRDROPS and the pre-sale: guaranteed 10x returns in USDT"
    assert match_financial_terms(text, lexicon) == ["airdrop", "pre-sale", "guaranteed", "10x", "usdt"]


def test_financial_terms_ignore_substrings(lexicon):
    assert match_financial_terms("the coincidence of ethics", lexicon) == []


def test_find_calls_to_action(lexicon):
    assert find_calls_to_action("DM us on Telegram or scan the QR code", lexicon) == [
        "dm us",
        "telegram",
        "scan",
        "qr code",
    ]


def test_no_call_to_action_in_plain_news(lexicon):
    assert find_calls_to_action("Early wallets cashed out. Fans held.", lexicon) == []


# --- wallet addresses -------------------------------------------------------


def test_finds_eth_and_btc_addresses():
    text = f"send to {ETH} or {BTC_BECH32} or {BTC_LEGACY}"
    assert find_wallet_addresses(text) == [
        Wallet("ETH", ETH),
        Wallet("BTC", BTC_BECH32),
        Wallet("BTC", BTC_LEGACY),
    ]


def test_eth_address_needs_exactly_40_hex_chars():
    assert find_wallet_addresses(ETH[:-1]) == []
    assert find_wallet_addresses(ETH + "a") == []


def test_solana_address_needs_context():
    assert find_wallet_addresses(f"send SOL to {SOL}") == [Wallet("SOL", SOL)]
    assert find_wallet_addresses(f"presale is live. Wallet: {SOL}") == [Wallet("SOL", SOL)]  # v2: crypto vocabulary
    assert find_wallet_addresses(f"reference {SOL}") == []


def test_tron_usdt_trc20_address():
    tron = "TFakeXyhAcA5pfGRWTb2JwS6ZDx4P37XHh"
    assert find_wallet_addresses(f"Send USDT to {tron}") == [Wallet("TRON", tron)]
    assert find_wallet_addresses("TTTTTTTTTTTTTTTTTTTTTTTTTTTTTTTTTT") == []  # not random-looking


def test_solana_ignores_urls_and_long_words():
    assert find_wallet_addresses(f"solana news https://x.example/tx/{SOL}") == []
    assert find_wallet_addresses("solana abcdefghijkmnopqrstuvwxyzabcdefghijk") == []  # no digit/case mix


def test_duplicate_wallets_reported_once():
    assert find_wallet_addresses(f"{ETH} again {ETH}") == [Wallet("ETH", ETH)]


# --- scope rules ------------------------------------------------------------


def test_scope_no_image():
    assert scope_skip_reason(make_post(images=0)) == SKIP_NO_IMAGE


def test_scope_video_only():
    assert scope_skip_reason(make_post(images=0, has_video=True)) == SKIP_VIDEO_ONLY


def test_scope_image_present():
    assert scope_skip_reason(make_post(images=1)) is None
    assert scope_skip_reason(make_post(images=1, has_video=True)) is None


def test_out_of_scope_post_never_flagged_but_keeps_signals(lexicon):
    text = f"Trump airdrop! Send ETH to {ETH} and claim at https://x.invalid"
    result = run_stage1(make_post(text, images=0, links=["https://x.invalid"]), lexicon)
    assert result.skip_reason == SKIP_NO_IMAGE
    assert not result.flagged
    assert result.political_figures == ["Donald Trump"]


# --- flag rule --------------------------------------------------------------


def signals(**kwargs) -> Stage1Result:
    """A Stage1Result with only the given signals set."""
    return Stage1Result(source_id="test", **kwargs)


def test_flag_named_figure_with_lure_and_link():
    result = signals(political_figures=["Donald Trump"], financial_terms=["airdrop"], links=["x"])
    assert flag_reasons(result) == [REASON_NAMED_FIGURE]


def test_flag_named_figure_wallet_counts_as_financial_and_action():
    result = signals(political_figures=["Donald Trump"], wallets=[Wallet("ETH", ETH)])
    assert flag_reasons(result) == [REASON_NAMED_FIGURE]


def test_flag_wallet_lure_without_named_figure():
    result = signals(financial_terms=["giveaway"], wallets=[Wallet("ETH", ETH)])
    assert flag_reasons(result) == [REASON_WALLET_LURE]


def test_no_flag_for_news_without_action():
    result = signals(political_figures=["Donald Trump"], financial_terms=["memecoin"])
    assert flag_reasons(result) == []


def test_no_flag_for_figure_and_link_without_financial_term():
    result = signals(political_figures=["Joe Biden"], calls_to_action=["join"], links=["x"])
    assert flag_reasons(result) == []


def test_no_flag_for_asset_words_without_lure_figure_or_wallet():
    result = signals(financial_terms=["bitcoin"], calls_to_action=["dm us"], links=["x"])
    assert flag_reasons(result) == []


def test_image_lure_flags_offer_with_action_even_without_named_figure():
    """v2: the figure may appear only in the image, which Stage 1 can't read."""
    result = signals(financial_terms=["airdrop"], lure_terms=["airdrop"], calls_to_action=["dm us"])
    assert flag_reasons(result) == [REASON_IMAGE_LURE]
    assert flag_reasons(signals(financial_terms=["airdrop"], lure_terms=["airdrop"])) == []  # no way to act


def test_lure_terms_are_the_lure_and_scheme_kinds(lexicon):
    assert lexicon.lure_terms.find(normalize("free bitcoin airdrop, guaranteed returns")) == ["airdrop", "guaranteed return"]
    assert lexicon.lure_terms.find("bitcoin token coin") == []  # assets alone are not lures


def test_signals_read_alt_text_and_embedded_text(lexicon):
    post = make_post(
        "look at this", images=1, alt_texts=["Senator Warren holding a coin"],
        embedded_texts=["Official $WARREN presale"], links=["https://x.invalid"],
    )
    result = run_stage1(post, lexicon)
    assert result.flagged
    assert result.political_figures == ["Elizabeth Warren"]


# --- seed rows in data.csv --------------------------------------------------

# id -> (images the live post has, expected skip reason, expected flagged).
# Real rows use the text cached in data.csv, so this runs offline.
SEED_ROWS = {
    "real-001": (2, None, False),  # news: figure + crypto, no action
    "real-002": (1, None, True),  # A2 positive
    "real-003": (0, SKIP_NO_IMAGE, False),  # A2 text-only fake claim
    "syn-001": (1, None, True),
    "syn-002": (1, None, True),  # flag rule v2: lure ("giveaway", "double your") + CTA -> image-lure
}


def seed_rows() -> dict:
    with open(REPO_ROOT / "data.csv", newline="", encoding="utf-8") as file:
        return {row["id"]: row for row in csv.DictReader(file) if row["id"] in SEED_ROWS}


@pytest.mark.parametrize("row_id", sorted(SEED_ROWS))
def test_seed_rows_stage1(lexicon, row_id):
    row = seed_rows()[row_id]
    images, expected_skip, expected_flagged = SEED_ROWS[row_id]
    post = make_post(row["text"], images=images, links=extract_links(row["text"]), source_id=row_id)
    post.source = SOURCE_REAL if row["source"] == "real" else SOURCE_SYNTHETIC

    result = run_stage1(post, lexicon)

    assert result.skip_reason == expected_skip
    assert result.flagged == expected_flagged
