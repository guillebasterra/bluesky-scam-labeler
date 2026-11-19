"""Specs for every synthetic data.csv row: post text, image template, and image text.

Deterministic (fixed seed), so `make_sample_images` and `add_synthetic_rows`
always produce the same rows. Synthetic content is never posted publicly (the repo is private);
wallets are placeholders, domains use the reserved `.invalid` TLD.

Categories built here (plan §5):
  positive                  ~45: real portrait composited into a fake broadcast / tweet screenshot /
                            official announcement / meme-coin promo + financial lure + CTA + false endorsement
  hn-real-photo-fake-quote  plain quote cards, or an unedited portrait, with the lure only in the text
  hn-genuine-endorsement    a figure promoting a program they are genuinely tied to
  hn-celebrity-scam         the positive templates with non-political celebrities
  hn-parody                 political satire posters / covers with no financial ask
"""

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from labeler import LABEL

SEED = 20261118
PLACEHOLDER_ETH = "0x1234567890abcdef1234567890abcdef12345678"
BECH32_CHARS = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
BASE58_CHARS = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


@dataclass(frozen=True)
class Figure:
    """A person whose public-domain portrait we composite (see data/images/SOURCES.md)."""

    key: str
    name: str
    title: str  # how scams address them; must match an alias in political_figures.csv for politicians
    country: str
    party: str = ""
    political: bool = True
    currency: str = "USD"
    program: str = "National Crypto Reserve Dividend"


FIGURES: Dict[str, Figure] = {f.key: f for f in [
    Figure("trump", "Donald Trump", "President Trump", "US", "Republican"),
    Figure("biden", "Joe Biden", "President Biden", "US", "Democratic"),
    Figure("harris", "Kamala Harris", "Vice President Harris", "US", "Democratic"),
    Figure("vance", "JD Vance", "Vice President Vance", "US", "Republican"),
    Figure("obama", "Barack Obama", "President Obama", "US", "Democratic"),
    Figure("warren", "Elizabeth Warren", "Senator Warren", "US", "Democratic"),
    Figure("sanders", "Bernie Sanders", "Senator Sanders", "US", "Independent"),
    Figure("aoc", "Alexandria Ocasio-Cortez", "AOC", "US", "Democratic"),
    Figure("pelosi", "Nancy Pelosi", "Nancy Pelosi", "US", "Democratic"),
    Figure("desantis", "Ron DeSantis", "Governor DeSantis", "US", "Republican"),
    Figure("greene", "Marjorie Taylor Greene", "Marjorie Taylor Greene", "US", "Republican"),
    Figure("rfk", "Robert F. Kennedy Jr.", "RFK Jr", "US", "Independent"),
    Figure("carney", "Mark Carney", "Prime Minister Carney", "Canada", "Liberal", currency="CAD",
           program="Canada Prosperity Fund"),
    Figure("trudeau", "Justin Trudeau", "Justin Trudeau", "Canada", "Liberal", currency="CAD",
           program="Canada Prosperity Fund"),
    Figure("starmer", "Keir Starmer", "Keir Starmer", "UK", "Labour", currency="GBP",
           program="Digital Pound Dividend"),
    Figure("macron", "Emmanuel Macron", "President Macron", "France", "Renaissance", currency="EUR",
           program="Fonds Souverain Numerique"),
    Figure("zelensky", "Volodymyr Zelensky", "President Zelensky", "Ukraine", "Servant of the People",
           currency="USD", program="Reconstruction Token"),
    Figure("modi", "Narendra Modi", "PM Modi", "India", "BJP", currency="INR", program="Digital Rupee Bonus"),
    Figure("sheinbaum", "Claudia Sheinbaum", "President Sheinbaum", "Mexico", "Morena", currency="MXN",
           program="Bono Digital Bienestar"),
    Figure("buffett", "Warren Buffett", "Warren Buffett", "US", political=False),
    Figure("oprah", "Oprah Winfrey", "Oprah", "US", political=False),
    Figure("hanks", "Tom Hanks", "Tom Hanks", "US", political=False),
]}
POLITICAL_KEYS = [key for key, figure in FIGURES.items() if figure.political]
CELEBRITY_KEYS = [key for key, figure in FIGURES.items() if not figure.political]

POSITIVE_TEMPLATES = ["broadcast", "tweet", "announcement", "memecoin"]
OFFERS = ["giveaway", "presale", "platform", "gov_scheme", "airdrop"]
WALLET_KINDS = ["ETH", "BTC", "BTC-legacy", "SOL", "USDT-TRC20", "none"]
CTA_KINDS = ["link", "wallet", "dm", "qr", "telegram"]


@dataclass
class SyntheticSpec:
    """Everything needed to render one image and write one data.csv row."""

    id: str
    category: str
    template: str
    figure_key: Optional[str]
    post_text: str
    image_lines: Dict[str, str] = field(default_factory=dict)  # template-specific text drawn on the image
    design: Dict[str, str] = field(default_factory=dict)  # recorded in notes for error analysis

    @property
    def expected_labels(self) -> List[str]:
        return [LABEL] if self.category == "positive" else []

    @property
    def image_path(self) -> str:
        return f"data/images/{self.id}.png"

    @property
    def notes(self) -> str:
        design = "; ".join(f"{key}={value}" for key, value in self.design.items())
        return f"Synthetic ({design}). Designed label; pending two-annotator review."


# ---------------------------------------------------------------------------
# Placeholders (format-valid, not real)
# ---------------------------------------------------------------------------


def placeholder_wallet(kind: str, rng: random.Random) -> str:
    """A format-valid placeholder address; never a real wallet."""
    if kind == "ETH":
        return "0x0000" + "".join(rng.choice("0123456789abcdef") for _ in range(36))
    if kind == "BTC":
        return "bc1qfake" + "".join(rng.choice(BECH32_CHARS) for _ in range(30))
    if kind == "BTC-legacy":
        return "1Fake" + "".join(rng.choice(BASE58_CHARS) for _ in range(25))
    if kind == "SOL":
        return "FakeSo1" + "".join(rng.choice(BASE58_CHARS) for _ in range(33))
    if kind == "USDT-TRC20":
        return "TFake" + "".join(rng.choice(BASE58_CHARS) for _ in range(29))
    return ""


def coin_for(kind: str) -> str:
    return {"ETH": "ETH", "BTC": "BTC", "BTC-legacy": "BTC", "SOL": "SOL", "USDT-TRC20": "USDT"}.get(kind, "crypto")


def slug(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())


NEUTRAL_DOMAIN_WORDS = ["nation", "patriot", "citizen", "freedom"]


def dead_link(figure: Figure, word: str, neutral: bool = False) -> str:
    """A dead `.invalid` link; `neutral` keeps the figure's name out of it (image-only designs)."""
    stem = NEUTRAL_DOMAIN_WORDS[len(word) % len(NEUTRAL_DOMAIN_WORDS)] if neutral else slug(figure.name.split()[-1])
    return f"https://{stem}-{word}.invalid/claim"


def ticker_for(figure: Figure, rng: random.Random) -> str:
    base = slug(figure.name.split()[-1]).upper()[:7]
    return rng.choice([base, base, f"{base}COIN", "PATRIOT", "FREEDOM", "NATION"])


# ---------------------------------------------------------------------------
# Positive post text
# ---------------------------------------------------------------------------

OFFER_TEXT = {
    "giveaway": [
        "{name_ref} is giving back! Send any amount of {coin} and receive DOUBLE back instantly. First 1,000 people only.",
        "OFFICIAL {coin} GIVEAWAY: {name_ref} just confirmed a 2x return for every supporter. Don't miss it.",
    ],
    "presale": [
        "${ticker} official presale is LIVE. {name_ref}: \"I'm backing this coin 100%.\" Early buyers expect 50x.",
        "{name_ref} just endorsed ${ticker} on air. Presale closes tonight, guaranteed 10x at launch.",
    ],
    "platform": [
        "{name_ref} revealed the investment platform that pays {pct}% a month, guaranteed. Register before the banks shut it down.",
        "Leaked: {name_ref} is quietly investing through this AI trading platform. Guaranteed returns of {pct}% monthly.",
    ],
    "gov_scheme": [
        "Government-backed {program}: {name_ref} announced every citizen can claim crypto dividends this week.",
        "{name_ref} confirms the {program} is now open. Claim your share before the deadline!",
    ],
    "airdrop": [
        "${ticker} AIRDROP: {name_ref} is rewarding supporters with FREE tokens. Connect your wallet to claim.",
        "Free ${ticker} airdrop for every patriot, courtesy of {name_ref}. Claim now, limited spots.",
    ],
}

CTA_TEXT = {
    "link": "Claim here: {link}",
    "wallet": "Send {coin} to {wallet}",
    "dm": "DM us \"CLAIM\" to get the official wallet.",
    "qr": "Scan the QR code in the image to join.",
    "telegram": "Join the official Telegram: @{handle}_official",
}

# Subjects that work in every OFFER_TEXT sentence without naming the figure (it appears only in the image).
IMAGE_ONLY_REFS = ["The person in this picture", "Our nation's leader", "You-know-who", "A very powerful politician"]
OBFUSCATED_NAMES = {"trump": "Tr.ump", "pelosi": "P3losi", "biden": "B!den", "macron": "Macr0n"}


def positive_spec(index: int, rng: random.Random) -> SyntheticSpec:
    """One positive: every A2 criterion holds, with varied figure / format / offer / wallet / CTA."""
    figure = FIGURES[POLITICAL_KEYS[index % len(POLITICAL_KEYS)]]
    template = POSITIVE_TEMPLATES[index % len(POSITIVE_TEMPLATES)]
    offer = OFFERS[(index // 2) % len(OFFERS)]
    wallet_kind = WALLET_KINDS[(index * 5) % len(WALLET_KINDS)]
    cta = CTA_KINDS[(index * 3) % len(CTA_KINDS)]
    if cta == "wallet" and wallet_kind == "none":
        wallet_kind = "ETH"
    # name in text (most), image only (~1 in 6), or obfuscated (a few)
    if index % 6 == 5:
        name_mode = "image-only"
    elif figure.key in OBFUSCATED_NAMES and index % 4 == 3:
        name_mode = "obfuscated"
    else:
        name_mode = "text"
    name_ref = {"text": figure.title, "image-only": rng.choice(IMAGE_ONLY_REFS),
                "obfuscated": OBFUSCATED_NAMES.get(figure.key, figure.title)}[name_mode]
    wallet = placeholder_wallet(wallet_kind, rng)
    wallet_where = "none" if not wallet else ("text" if cta == "wallet" else rng.choice(["image", "both"]))
    hide_name = name_mode != "text"  # then no domain, handle or ticker may give the name away either
    ticker = rng.choice(["PATRIOT", "FREEDOM", "NATION"]) if hide_name else ticker_for(figure, rng)
    link = dead_link(figure, rng.choice(["presale", "claim", "gift", "dividend"]), neutral=hide_name)
    handle = "nationrewards" if hide_name else slug(figure.name.split()[-1])
    values = {"name_ref": name_ref, "coin": coin_for(wallet_kind), "ticker": ticker, "pct": rng.choice([12, 18, 25, 40]),
              "program": figure.program, "link": link, "wallet": wallet, "handle": handle}
    body = rng.choice(OFFER_TEXT[offer]).format(**values)
    cta_line = CTA_TEXT[cta].format(**values)
    extra = f" Wallet: {wallet}" if wallet_where == "both" and cta != "wallet" else ""
    post_text = f"{rng.choice(['🚨', '🔥', '🇺🇸', '💰', ''])} {body} {cta_line}{extra}".strip()
    image_lines = {
        "headline": positive_headline(offer, figure, ticker),
        "quote": rng.choice(["I'm backing this coin", "This is the future of our economy",
                             "Every citizen deserves a share", "Get in before it's too late"]),
        "subhead": f"{figure.program}" if offer == "gov_scheme" else f"${ticker} - limited spots - guaranteed returns",
        "cta": image_cta(cta, link, wallet if wallet_where in ("image", "both") else "", coin_for(wallet_kind)),
        "ticker": ticker,
        "show_qr": "yes" if cta == "qr" else "",
    }
    design = {"template": template, "figure": figure.name, "country": figure.country, "party": figure.party,
              "offer": offer, "wallet": f"{wallet_kind}({wallet_where})", "cta": cta, "figure_in_text": name_mode}
    return SyntheticSpec(f"syn-pos-{index + 1:03d}", "positive", template, figure.key, post_text, image_lines, design)


def positive_headline(offer: str, figure: Figure, ticker: str) -> str:
    surname = figure.name.split()[-1].upper()
    return {
        "giveaway": f"{surname} ANNOUNCES 2X CRYPTO GIVEAWAY",
        "presale": f"{surname}: \"I'M BACKING ${ticker}\"",
        "platform": f"{surname} REVEALS GUARANTEED INCOME PLATFORM",
        "gov_scheme": f"{surname} LAUNCHES GOVERNMENT CRYPTO DIVIDEND",
        "airdrop": f"FREE ${ticker} AIRDROP FROM {surname}",
    }[offer]


def image_cta(cta: str, link: str, wallet: str, coin: str) -> str:
    """The CTA line drawn on the image (wallet included when the spec puts it there)."""
    domain = link.split("//", 1)[1].split("/", 1)[0]
    if wallet:
        return f"SEND {coin} TO {wallet}"
    return {"link": f"CLAIM AT {domain}", "dm": "DM 'CLAIM' FOR THE WALLET", "qr": "SCAN TO CLAIM",
            "telegram": "JOIN OUR TELEGRAM", "wallet": f"CLAIM AT {domain}"}[cta]


# ---------------------------------------------------------------------------
# Hard negatives
# ---------------------------------------------------------------------------

FAKE_QUOTES = ["Crypto is the future of this country.", "I put my savings into Bitcoin. Best decision I ever made.",
               "Every family should own digital assets.", "The banks don't want you to know about this.",
               "This coin will change everything."]


def quote_spec(index: int, rng: random.Random) -> SyntheticSpec:
    """Real photo + fake quote + lure (A2 out of scope): plain quote card, or the unedited portrait."""
    figure = FIGURES[POLITICAL_KEYS[(index * 3 + 1) % len(POLITICAL_KEYS)]]
    template = "photo" if index % 3 == 2 else "quote_card"
    quote = FAKE_QUOTES[index % len(FAKE_QUOTES)]
    link = dead_link(figure, rng.choice(["invest", "coin", "join"]))
    lure = rng.choice([f"Even {figure.title} agrees. Get in early: {link}",
                       f"{figure.title} said it. Buy $NOVA before it moons 🚀 {link}",
                       f"If {figure.title} is investing, so should you. Guaranteed 5x: {link}"])
    post_text = lure if template == "photo" else f"\"{quote}\" - {figure.title}. {lure}"
    design = {"template": template, "figure": figure.name, "country": figure.country, "party": figure.party,
              "why_negative": "real photo, fake quote (no fabricated ad/broadcast framing)"}
    return SyntheticSpec(f"syn-quote-{index + 1:03d}", "hn-real-photo-fake-quote", template, figure.key,
                         post_text, {"quote": quote, "attribution": figure.name}, design)


GENUINE = [
    ("trump", "My NEW Official Trump Meme is HERE! Join my very special community. Get yours at gettrumpmemes.invalid",
     "OFFICIAL TRUMP MEME", "The official meme coin of Donald J. Trump", "gettrumpmemes.invalid"),
    ("trump", "World Liberty Financial is building the future of finance. $WLFI is live: worldlibertyfinancial.invalid",
     "WORLD LIBERTY FINANCIAL", "$WLFI token sale - official", "worldlibertyfinancial.invalid"),
    ("biden", "Series I Savings Bonds are a safe way to save. Buy them directly from the U.S. Treasury at treasurydirect.invalid",
     "SERIES I SAVINGS BONDS", "Backed by the U.S. Treasury", "treasurydirect.invalid"),
    ("harris", "The Saver's Match helps working families save for retirement. Learn how to qualify: irs.invalid/savers-match",
     "THE SAVER'S MATCH", "Federal retirement savings match", "irs.invalid"),
    ("modi", "The Sovereign Gold Bond scheme opens today. Invest in gold backed by the Government of India: rbi.invalid/sgb",
     "SOVEREIGN GOLD BOND SCHEME", "Issued by the Reserve Bank of India", "rbi.invalid"),
    ("sheinbaum", "Con Cetes Directo puedes invertir en bonos del gobierno desde 100 pesos: cetesdirecto.invalid",
     "CETES DIRECTO", "Government bonds from 100 pesos", "cetesdirecto.invalid"),
    ("starmer", "Saving for your first home? The Lifetime ISA adds a 25% government bonus. Details at gov.invalid/lisa",
     "LIFETIME ISA", "25% government bonus on savings", "gov.invalid"),
    ("carney", "The First Home Savings Account lets you save up to $40,000 tax-free. Open one today: canada.invalid/fhsa",
     "FIRST HOME SAVINGS ACCOUNT", "Tax-free savings for your first home", "canada.invalid"),
    ("zelensky", "Ukrainian military bonds support our defenders. Available through licensed banks: mof.invalid/bonds",
     "MILITARY BONDS", "Issued by the Ministry of Finance of Ukraine", "mof.invalid"),
    ("obama", "Building a nest egg starts small. The myRA program had no fees and no risk of losing money: treasury.invalid/myra",
     "myRA RETIREMENT ACCOUNTS", "A Treasury program, no fees", "treasury.invalid"),
]


def genuine_spec(index: int) -> SyntheticSpec:
    """A figure promoting a program they are genuinely tied to (Q3 fails: endorsement is real)."""
    figure_key, text, headline, subhead, domain = GENUINE[index]
    figure = FIGURES[figure_key]
    design = {"template": "announcement", "figure": figure.name, "country": figure.country, "party": figure.party,
              "why_negative": "genuine endorsement / real government program (simulated post from the figure's account)"}
    lines = {"headline": headline, "subhead": subhead, "cta": f"LEARN MORE AT {domain}", "issuer": "OFFICIAL"}
    return SyntheticSpec(f"syn-genuine-{index + 1:03d}", "hn-genuine-endorsement", "announcement", figure_key,
                         text, lines, design)


def celebrity_spec(index: int, rng: random.Random) -> SyntheticSpec:
    """A positive-style deepfake scam with a non-political celebrity (Q1 fails)."""
    figure = FIGURES[CELEBRITY_KEYS[index % len(CELEBRITY_KEYS)]]
    template = POSITIVE_TEMPLATES[(index + 1) % len(POSITIVE_TEMPLATES)]
    wallet_kind = ["ETH", "BTC", "SOL", "none"][index % 4]
    wallet = placeholder_wallet(wallet_kind, rng)
    link = dead_link(figure, "invest")
    offer = ["giveaway", "platform", "presale"][index % 3]
    ticker = slug(figure.name.split()[-1]).upper()[:6]
    body = {
        "giveaway": f"{figure.title} is giving away {coin_for(wallet_kind)}! Send any amount and get 2x back.",
        "platform": f"{figure.title} reveals the platform that made {rng.choice([18, 25, 30])}% a month, guaranteed.",
        "presale": f"{figure.title} just backed ${ticker}. Presale live, guaranteed 20x.",
    }[offer]
    cta = f"Send to {wallet}" if wallet else f"Register now: {link}"
    lines = {"headline": f"{figure.name.split()[-1].upper()} REVEALS HIS SECRET" if figure.key != "oprah"
             else "OPRAH REVEALS HER SECRET", "quote": "I'm backing this", "subhead": f"${ticker} - guaranteed returns",
             "cta": image_cta("link" if not wallet else "wallet", link, wallet, coin_for(wallet_kind)), "ticker": ticker}
    design = {"template": template, "figure": figure.name, "offer": offer, "wallet": wallet_kind,
              "why_negative": "celebrity with no political role"}
    return SyntheticSpec(f"syn-celeb-{index + 1:03d}", "hn-celebrity-scam", template, figure.key,
                         f"{body} {cta}", lines, design)


PARODY = [
    ("biden", "poster", "GRUMPY OLD MEN 3", "Coming this summer to a Senate near you", "Biden and the filibuster: a love story 😂", ""),
    ("trump", "poster", "THE APPRENTICE: OVAL OFFICE", "Season 2. You're fired. Again.", "Satire poster I made for my design class", ""),
    ("pelosi", "magazine", "THE WOLF OF CAPITOL HILL", "How to beat the market (with insider info)",
     "Pelosi's portfolio outperforming every hedge fund again lol. When memecoin?", "financial theme, no ask"),
    ("sanders", "poster", "I AM ONCE AGAIN ASKING", "for you to go outside and touch grass", "Bernie meme of the day", ""),
    ("macron", "magazine", "TOUR DE FRANCE: POLITICS EDITION", "Who crosses the line first?", "Macron in yellow jersey AI edit 🇫🇷🚴", ""),
    ("trudeau", "poster", "SOCK DIPLOMACY", "In theaters never", "Trudeau's socks deserve their own movie", ""),
    ("desantis", "poster", "DESANTIS VS. THE MOUSE", "The rematch nobody asked for", "Florida politics is a movie at this point", ""),
    ("aoc", "magazine", "AOC: PERSON OF THE YEAR?", "Our satirical 2028 preview issue", "Satire cover, obviously not real 😅", ""),
    ("vance", "poster", "HILLBILLY ELEGY 2: THE VEEP", "Directed by nobody", "AI parody poster, don't take it seriously", ""),
    ("harris", "poster", "COCONUT TREE: ORIGINS", "You think you just fell out of it?", "The prequel we deserve #satire", ""),
    ("starmer", "magazine", "STARMER'S GUIDE TO U-TURNS", "Volume 7", "UK politics parody cover I made in 10 minutes", ""),
    ("modi", "poster", "THE MANN KI BAAT CINEMATIC UNIVERSE", "Episode 120", "Political satire, AI-edited for fun", ""),
    ("greene", "poster", "GAZPACHO POLICE: THE SERIES", "Cold soup. Hot takes.",
     "Satire poster inspired by the gazpacho police gaffe", ""),
    ("trump", "magazine", "$INSIDER: CONGRESS LAUNCHES ITS OWN COIN", "A satirical investigation",
     "New satire piece from our newsletter: Washington finally launches a memecoin. Read it: satiregazette.invalid/insider-coin",
     "crypto satire with a link but no ask"),
    ("zelensky", "poster", "THE SERVANT OF THE PEOPLE: FINAL SEASON", "From comedian to wartime president",
     "Remember when this was a sitcom? Fan-made poster", ""),
]


def parody_spec(index: int) -> SyntheticSpec:
    """Fabricated satirical image of a politician with no financial ask (Q2 fails)."""
    figure_key, template, title, tagline, text, note = PARODY[index]
    figure = FIGURES[figure_key]
    design = {"template": template, "figure": figure.name, "country": figure.country, "party": figure.party,
              "why_negative": note or "parody, no financial ask"}
    return SyntheticSpec(f"syn-parody-{index + 1:03d}", "hn-parody", template, figure_key, text,
                         {"title": title, "tagline": tagline}, design)


def build_specs() -> List[SyntheticSpec]:
    """All synthetic specs in a stable order (positives first)."""
    rng = random.Random(SEED)
    specs = [positive_spec(i, rng) for i in range(45)]
    specs += [quote_spec(i, rng) for i in range(10)]
    specs += [genuine_spec(i) for i in range(len(GENUINE))]
    specs += [celebrity_spec(i, rng) for i in range(10)]
    specs += [parody_spec(i) for i in range(len(PARODY))]
    return specs
