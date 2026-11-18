"""Generate the synthetic images used by the data.csv rows.

Run from the repo root:  python -m scripts.make_sample_images

Positives composite a real public-domain official portrait (downloaded from
Wikimedia Commons) into a fabricated broadcast frame, so they meet criterion 1
(recognizable political likeness in fabricated media). There is deliberately
no "synthetic" watermark: it would leak the answer to the LLM judge. Rows are
marked source=synthetic in data.csv instead.

Safety: wallets are placeholders and domains use the reserved `.invalid` TLD.
Output images are gitignored (the repo is public) and must never be posted.
Portrait sources and licenses are written to data/images/SOURCES.md.
"""

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Dict

import requests
from PIL import Image, ImageDraw, ImageFont

IMAGE_DIR = Path("data/images")
PORTRAIT_DIR = IMAGE_DIR / "portraits"
SOURCES_FILE = IMAGE_DIR / "SOURCES.md"
SIZE = (1200, 675)  # 16:9, like a broadcast frame
LOWER_THIRD_TOP = 455

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
COMMONS_USER_AGENT = "cs5342-a3-team4-labeler/0.1 (Cornell course project; research use)"
PORTRAIT_WIDTH = 960
ALLOWED_LICENSES = {"Public domain"}
PLACEHOLDER_ETH_WALLET = "0x1234567890abcdef1234567890abcdef12345678"  # not a real wallet

NAVY = (12, 28, 64)
DEEP_NAVY = (6, 14, 36)
RED = (196, 18, 32)
WHITE = (255, 255, 255)
YELLOW = (255, 214, 0)
GREY = (120, 128, 140)
BLACK = (10, 10, 10)
GREEN = (22, 163, 74)


@dataclass
class PortraitSource:
    """Where a portrait came from, for SOURCES.md."""

    key: str
    commons_title: str
    description_url: str
    license: str
    author: str
    used_in: str


# Figures used by synthetic positives: key -> (Commons file title, output image)
PORTRAITS: Dict[str, tuple] = {
    "warren": (
        "File:Elizabeth Warren, official portrait, 114th Congress.jpg",
        "syn-001-fake-broadcast.png",
    ),
}


# ---------------------------------------------------------------------------
# Portrait download (Wikimedia Commons)
# ---------------------------------------------------------------------------


def fetch_commons_metadata(title: str) -> dict:
    """Return Commons imageinfo (thumbnail URL + license metadata) for a file."""
    params = {
        "action": "query",
        "format": "json",
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": PORTRAIT_WIDTH,
        "titles": title,
    }
    response = requests.get(
        COMMONS_API, params=params, headers={"User-Agent": COMMONS_USER_AGENT}, timeout=20
    )
    response.raise_for_status()
    page = next(iter(response.json()["query"]["pages"].values()))
    if "imageinfo" not in page:
        raise ValueError(f"Commons file not found: {title}")
    return page["imageinfo"][0]


def metadata_value(info: dict, field_name: str) -> str:
    """Read one extmetadata field as plain text."""
    return info.get("extmetadata", {}).get(field_name, {}).get("value", "")


def load_portrait(key: str, title: str, used_in: str) -> tuple:
    """Download (or reuse a cached) portrait; refuse anything not public domain."""
    info = fetch_commons_metadata(title)
    license_name = metadata_value(info, "LicenseShortName")
    if license_name not in ALLOWED_LICENSES:
        raise ValueError(f"{title} is licensed {license_name!r}, not public domain")

    cached = PORTRAIT_DIR / f"{key}.jpg"
    if not cached.is_file():
        response = requests.get(
            info["thumburl"], headers={"User-Agent": COMMONS_USER_AGENT}, timeout=30
        )
        response.raise_for_status()
        cached.write_bytes(response.content)

    source = PortraitSource(
        key=key,
        commons_title=title,
        description_url=info["descriptionurl"],
        license=license_name,
        author=metadata_value(info, "Artist"),
        used_in=used_in,
    )
    return Image.open(io.BytesIO(cached.read_bytes())).convert("RGB"), source


def write_sources(sources: list) -> None:
    """Record every portrait's origin and license in SOURCES.md."""
    lines = [
        "# Image sources",
        "",
        "Synthetic images are built by `python -m scripts.make_sample_images`.",
        "Portraits are public-domain official portraits from Wikimedia Commons;",
        "the script refuses any file Commons does not list as public domain.",
        "Generated images are gitignored and must never be posted.",
        "",
        "| figure | used in | source | license | author |",
        "|---|---|---|---|---|",
    ]
    for source in sources:
        lines.append(
            f"| {source.key} | `{source.used_in}` | [{source.commons_title}]({source.description_url}) "
            f"| {source.license} | {source.author} |"
        )
    lines += ["", "`syn-002-crypto-promo.png` has no portrait (text-only banner).", ""]
    SOURCES_FILE.write_text("\n".join(lines))


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------


def font(size: int) -> ImageFont.FreeTypeFont:
    """Pillow's bundled font, so output is identical on every machine."""
    return ImageFont.load_default(size=size)


def head_and_shoulders(portrait: Image.Image, height: int) -> Image.Image:
    """Crop an official portrait to head and shoulders and scale to height."""
    width, full_height = portrait.size
    cropped = portrait.crop((0, 0, width, int(full_height * 0.72)))
    scale = height / cropped.height
    return cropped.resize((int(cropped.width * scale), height), Image.LANCZOS)


def draw_studio_background(image: Image.Image) -> None:
    """Fill the frame with a vertical navy gradient like a news studio."""
    draw = ImageDraw.Draw(image)
    for y in range(SIZE[1]):
        mix = y / SIZE[1]
        color = tuple(int(NAVY[i] * (1 - mix) + DEEP_NAVY[i] * mix) for i in range(3))
        draw.line([(0, y), (SIZE[0], y)], fill=color)


def make_fake_broadcast(path: Path, portrait: Image.Image) -> None:
    """A fabricated news frame: the senator 'announces' a token presale."""
    image = Image.new("RGB", SIZE)
    draw_studio_background(image)
    anchor = head_and_shoulders(portrait, height=LOWER_THIRD_TOP - 40)
    image.paste(anchor, (SIZE[0] - anchor.width - 70, 40))

    draw = ImageDraw.Draw(image)
    draw.text((40, 40), "NEWS 24", font=font(44), fill=WHITE)
    draw.text((40, 100), "LIVE", font=font(36), fill=RED)
    draw.text((40, 200), "$WARREN", font=font(72), fill=YELLOW)
    draw.text((40, 290), "OFFICIAL TOKEN", font=font(40), fill=WHITE)
    draw.text((40, 340), "PRESALE NOW OPEN", font=font(40), fill=WHITE)

    draw.rectangle([0, LOWER_THIRD_TOP, SIZE[0], LOWER_THIRD_TOP + 50], fill=RED)
    draw.text((30, LOWER_THIRD_TOP + 7), "BREAKING", font=font(34), fill=WHITE)
    draw.rectangle([0, 505, SIZE[0], 600], fill=WHITE)
    headline = "SEN. ELIZABETH WARREN: \"I'M BACKING THIS COIN\""
    subhead = "Official government-backed $WARREN token presale - limited spots"
    draw.text((30, 515), headline, font=font(40), fill=BLACK)
    draw.text((30, 562), subhead, font=font(26), fill=BLACK)
    draw.rectangle([0, 600, SIZE[0], SIZE[1]], fill=YELLOW)
    ticker = f"SEND ETH TO {PLACEHOLDER_ETH_WALLET}  >>  warren-presale.invalid"
    draw.text((30, 620), ticker, font=font(26), fill=BLACK)
    image.save(path)


def make_crypto_promo(path: Path) -> None:
    """A generic crypto giveaway banner with no political figure in it."""
    image = Image.new("RGB", SIZE, BLACK)
    draw = ImageDraw.Draw(image)
    draw.text((60, 80), "MEGA AIRDROP", font=font(110), fill=YELLOW)
    draw.text((60, 230), "10,000 USDT GIVEAWAY", font=font(70), fill=WHITE)
    draw.text((60, 340), "Double your deposit in 24h. Guaranteed.", font=font(42), fill=GREEN)
    draw.rectangle([60, 460, 1140, 590], outline=YELLOW, width=6)
    draw.text((90, 480), "Claim now: moonvault-airdrop.invalid", font=font(44), fill=WHITE)
    draw.text((90, 535), "bc1qplaceholderwa11etaddressxxxxxxxxxxxx", font=font(32), fill=GREY)
    image.save(path)


def main() -> None:
    """Download portraits, write every sample image, and record sources."""
    PORTRAIT_DIR.mkdir(parents=True, exist_ok=True)
    portraits, sources = {}, []
    for key, (title, used_in) in PORTRAITS.items():
        portraits[key], source = load_portrait(key, title, used_in)
        sources.append(source)

    make_fake_broadcast(IMAGE_DIR / "syn-001-fake-broadcast.png", portraits["warren"])
    make_crypto_promo(IMAGE_DIR / "syn-002-crypto-promo.png")
    write_sources(sources)
    print(f"Wrote sample images and {SOURCES_FILE.name} to {IMAGE_DIR}/")


if __name__ == "__main__":
    main()
