"""Generate every synthetic image used by data.csv (plan §5).

Run from the repo root:  python -m scripts.make_sample_images

- syn-001 / syn-002: the original seed images (drawing code kept byte-for-byte
  stable, so their cached Stage 2 verdicts stay valid).
- every spec in scripts/synthetic_specs.py: positives and hard negatives drawn with
  scripts/image_templates.py around public-domain portraits (scripts/portraits.py).

No watermark (it would leak into the LLM judgment); rows are marked
source=synthetic in data.csv instead. Wallets are placeholders and domains use
the reserved `.invalid` TLD. Output is committed (private repo) and must never be posted publicly.
Sources and licenses go to data/images/SOURCES.md.
"""

import hashlib
from collections import defaultdict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from scripts.image_templates import RENDERERS
from scripts.portraits import IMAGE_DIR, load_portraits, load_raw_portrait, write_sources
from scripts.synthetic_specs import FIGURES, SyntheticSpec, build_specs

SIZE = (1200, 675)  # 16:9, like a broadcast frame (seed images)
LOWER_THIRD_TOP = 455
PLACEHOLDER_ETH_WALLET = "0x1234567890abcdef1234567890abcdef12345678"  # not a real wallet

NAVY = (12, 28, 64)
DEEP_NAVY = (6, 14, 36)
RED = (196, 18, 32)
WHITE = (255, 255, 255)
YELLOW = (255, 214, 0)
GREY = (120, 128, 140)
BLACK = (10, 10, 10)
GREEN = (22, 163, 74)


def font(size: int) -> ImageFont.FreeTypeFont:
    """Pillow's bundled font, so output is identical on every machine."""
    return ImageFont.load_default(size=size)


# ---------------------------------------------------------------------------
# Seed images (unchanged; see module docstring)
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Spec images
# ---------------------------------------------------------------------------


def variant_for(spec_id: str) -> int:
    """Small deterministic number for cosmetic choices (channel, palette, timestamps)."""
    return int(hashlib.sha256(spec_id.encode()).hexdigest(), 16) % 1000


def render_spec(spec: SyntheticSpec, portraits: dict) -> Image.Image:
    """Draw one spec's image with its template."""
    figure = FIGURES[spec.figure_key]
    return RENDERERS[spec.template](portraits[spec.figure_key], spec.image_lines, figure.name, variant_for(spec.id))


def main() -> None:
    """Write the seed images, every spec image, and SOURCES.md."""
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    make_fake_broadcast(IMAGE_DIR / "syn-001-fake-broadcast.png", load_raw_portrait("warren"))
    make_crypto_promo(IMAGE_DIR / "syn-002-crypto-promo.png")

    specs = build_specs()
    portraits = load_portraits()
    used_in = defaultdict(list, {"warren": ["syn-001-fake-broadcast.png"]})
    for spec in specs:
        render_spec(spec, portraits).save(spec.image_path)
        used_in[spec.figure_key].append(Path(spec.image_path).name)
    write_sources(used_in)
    print(f"Wrote 2 seed images + {len(specs)} spec images and SOURCES.md to {IMAGE_DIR}/")


if __name__ == "__main__":
    main()
