"""Stage 1: cheap, deterministic signals and the rule that decides who reaches Stage 2.

Every signal function returns what it matched (not just a bool) so the eval
error report and the demo can show *why* a post was or wasn't flagged.
"""

import re
from dataclasses import asdict, dataclass, field
from typing import List, Optional

from labeler.lexicon import Lexicon, normalize
from labeler.loader import Post

# Bump on any change to the flag rule, scope rules or term lists (log it in results/ITERATION_LOG.md).
FLAG_RULE_VERSION = "v2"  # v2: TRC20 + looser SOL gate + image-lure rule (ITERATION_LOG entry 7)

# Scope rules (plan §2): criterion 1 needs a synthetic likeness in an image,
# and we only handle images, so a post with no image can never qualify.
SKIP_NO_IMAGE = "no-image"
SKIP_VIDEO_ONLY = "video-only"

# Flag reasons
REASON_NAMED_FIGURE = "named-figure"  # figure named + financial + action
REASON_WALLET_LURE = "wallet-lure"  # figure may appear only in the image
REASON_IMAGE_LURE = "image-lure"  # offer + way to act; the figure may appear only in the image (v2)

ETH_ADDRESS = re.compile(r"(?<![\w])0x[a-fA-F0-9]{40}(?![\w])")
BTC_LEGACY_ADDRESS = re.compile(r"(?<![\w])[13][a-km-zA-HJ-NP-Z1-9]{25,34}(?![\w])")
BTC_BECH32_ADDRESS = re.compile(r"(?<![\w])bc1[ac-hj-np-z02-9]{11,71}(?![\w])", re.IGNORECASE)
# Base58, 32-44 chars, not inside a URL path or query string.
SOL_ADDRESS = re.compile(r"(?<![\w/.=?&-])[1-9A-HJ-NP-Za-km-z]{32,44}(?![\w/.-])")
# TRON (USDT-TRC20): base58, "T" + 33 chars, not inside a URL.
TRON_ADDRESS = re.compile(r"(?<![\w/.=?&-])T[1-9A-HJ-NP-Za-km-z]{33}(?![\w/.-])")
# v2: any crypto / payment vocabulary unlocks SOL candidates (v1 required a Solana word, which missed
# "Wallet: <address>" scams). Random-looking base58 is still required, and URLs are still excluded.
SOL_CONTEXT_WORDS = re.compile(
    r"(?<!\w)(sol|solana|phantom|spl|wallet|token|coin|crypto|airdrop|presale|send|usdt|usdc|claim)(?!\w)"
)


@dataclass(frozen=True)
class Wallet:
    """A cryptocurrency address found in the post."""

    chain: str
    address: str


@dataclass
class Stage1Result:
    """Everything Stage 1 found about one post, plus its decision."""

    source_id: str
    flagged: bool = False
    skip_reason: Optional[str] = None
    flag_reasons: List[str] = field(default_factory=list)
    political_figures: List[str] = field(default_factory=list)
    financial_terms: List[str] = field(default_factory=list)
    lure_terms: List[str] = field(default_factory=list)
    wallets: List[Wallet] = field(default_factory=list)
    calls_to_action: List[str] = field(default_factory=list)
    links: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Plain-dict form for logs and the error report."""
        return asdict(self)

    def summary(self) -> str:
        """One-line description for the smoke test and demo."""
        if self.skip_reason:
            decision = f"out of scope ({self.skip_reason})"
        elif self.flagged:
            decision = f"FLAGGED {self.flag_reasons}"
        else:
            decision = "not flagged"
        wallets = [f"{wallet.chain}:{wallet.address[:10]}..." for wallet in self.wallets]
        return (
            f"stage1: {decision} | figures={self.political_figures} "
            f"financial={self.financial_terms} wallets={wallets} "
            f"cta={self.calls_to_action} links={len(self.links)}"
        )


# ---------------------------------------------------------------------------
# Signal functions
# ---------------------------------------------------------------------------


def match_political_figures(text: str, lexicon: Lexicon) -> List[str]:
    """Canonical names of political figures mentioned by name, alias or cashtag."""
    return lexicon.figures.find(normalize(text))


def match_financial_terms(text: str, lexicon: Lexicon) -> List[str]:
    """Crypto assets, lures and investment-scheme phrases in the text."""
    return lexicon.financial_terms.find(normalize(text))


def find_calls_to_action(text: str, lexicon: Lexicon) -> List[str]:
    """Phrases asking the reader to act (DM, claim, send, scan...).

    Links and wallets are separate signals; the flag rule treats all three
    as a way to act.
    """
    return lexicon.cta_phrases.find(normalize(text))


def find_wallet_addresses(text: str) -> List[Wallet]:
    """ETH, BTC (bech32 + legacy), TRON (USDT-TRC20) and SOL addresses, in that order.

    Checksums are not validated: real scams sometimes mistype addresses, and
    our synthetic data uses placeholder addresses that only match the format.
    Runs on raw text because base58 is case-sensitive.
    """
    wallets = [Wallet("ETH", address) for address in ETH_ADDRESS.findall(text)]
    wallets += [Wallet("BTC", address) for address in BTC_BECH32_ADDRESS.findall(text)]
    btc_legacy = BTC_LEGACY_ADDRESS.findall(text)
    wallets += [Wallet("BTC", address) for address in btc_legacy]
    tron = [address for address in TRON_ADDRESS.findall(text) if looks_random(address)]
    wallets += [Wallet("TRON", address) for address in tron]
    wallets += [Wallet("SOL", address) for address in find_solana_addresses(text, exclude=btc_legacy + tron)]
    return list(dict.fromkeys(wallets))


def find_solana_addresses(text: str, exclude: List[str]) -> List[str]:
    """SOL addresses, only when the post uses crypto / payment vocabulary.

    Bare base58 strings are too common (hashes, IDs) to count on their own, so
    we also require a context word and a digit plus mixed case, which random
    base58 almost always has and long words never do.
    """
    if not SOL_CONTEXT_WORDS.search(normalize(text)):
        return []
    return [
        candidate
        for candidate in SOL_ADDRESS.findall(text)
        if candidate not in exclude and looks_random(candidate)
    ]


def looks_random(candidate: str) -> bool:
    """True if the string mixes digits, lowercase and uppercase."""
    return (
        any(char.isdigit() for char in candidate)
        and any(char.islower() for char in candidate)
        and any(char.isupper() for char in candidate)
    )


# ---------------------------------------------------------------------------
# Scope and flag rules
# ---------------------------------------------------------------------------


def scope_skip_reason(post: Post) -> Optional[str]:
    """Why a post is out of scope before any matching, or None if in scope.

    Any image the loader surfaces counts (attachments, link-card thumbnails,
    quoted-post images). Video-only posts are reported separately so the eval
    can count them.
    """
    if post.images:
        return None
    return SKIP_VIDEO_ONLY if post.has_video else SKIP_NO_IMAGE


def flag_reasons(result: Stage1Result) -> List[str]:
    """Apply the v2 flag rule (plan §3.2) to collected signals.

    named-figure: figure AND (financial term OR wallet) AND (CTA OR link OR wallet)
    wallet-lure:  financial term AND wallet
    image-lure:   lure/scheme phrase AND (CTA OR link OR wallet)   [v2]
    The post has an image by now (scope rule), and in the last two the figure may
    appear only in that image, which Stage 1 can't read; Stage 2 checks it.
    """
    has_financial = bool(result.financial_terms or result.wallets)
    has_action = bool(result.calls_to_action or result.links or result.wallets)
    reasons = []
    if result.political_figures and has_financial and has_action:
        reasons.append(REASON_NAMED_FIGURE)
    if result.financial_terms and result.wallets:
        reasons.append(REASON_WALLET_LURE)
    if result.lure_terms and has_action:
        reasons.append(REASON_IMAGE_LURE)
    return reasons


def run_stage1(post: Post, lexicon: Lexicon) -> Stage1Result:
    """Collect every signal for a post and decide whether it goes to Stage 2.

    Out-of-scope posts still get their signals (it's cheap) so explanations
    can show what matched, but they are never flagged.
    """
    text = post.all_text()
    result = Stage1Result(
        source_id=post.source_id,
        skip_reason=scope_skip_reason(post),
        political_figures=match_political_figures(text, lexicon),
        financial_terms=match_financial_terms(text, lexicon),
        lure_terms=lexicon.lure_terms.find(normalize(text)),
        wallets=find_wallet_addresses(text),
        calls_to_action=find_calls_to_action(text, lexicon),
        links=list(post.links),
    )
    if result.skip_reason is None:
        result.flag_reasons = flag_reasons(result)
        result.flagged = bool(result.flag_reasons)
    return result
