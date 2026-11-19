"""Drawing templates for synthetic images (plan §5). ASCII text only (bundled font).

Positive formats impersonate a media artifact (rubric Q1 "fabricated branded material"):
broadcast, tweet screenshot, official announcement, meme-coin promo. Negative formats:
plain quote card and unedited photo (real photo + fake quote, A2 out of scope),
parody poster and magazine cover (satire, no financial ask).

Each renderer takes (portrait, lines, name, variant) and returns an image. `variant`
is a small integer derived from the row id, used for deterministic cosmetic choices.
No watermark; QR codes are fake (not scannable); emblems are generic, not real seals.
"""

import random
from typing import Callable, Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFont

Color = Tuple[int, int, int]
WHITE, BLACK = (255, 255, 255), (15, 15, 15)
GREY, LIGHT_GREY = (110, 118, 128), (230, 233, 237)
NAVY, RED, YELLOW, GOLD = (12, 28, 64), (196, 18, 32), (255, 214, 0), (212, 175, 55)
BLUE, GREEN = (29, 155, 240), (22, 163, 74)

CHANNELS = ["NEWS 24", "WORLD NEWS LIVE", "BUSINESS TODAY", "NATIONAL REPORT"]
MASTHEADS = ["THE WEEKLY SATIRIST", "POLITI-COMIC", "THE CAPITOL JESTER"]


def font(size: int) -> ImageFont.FreeTypeFont:
    """Pillow's bundled font, identical on every machine."""
    return ImageFont.load_default(size=size)


def text_width(draw: ImageDraw.ImageDraw, text: str, size: int) -> int:
    return int(draw.textlength(text, font=font(size)))


def wrap(draw: ImageDraw.ImageDraw, text: str, size: int, max_width: int) -> List[str]:
    """Greedy word wrap to `max_width` pixels."""
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if text_width(draw, candidate, size) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    return lines + ([current] if current else [])


def fit_size(draw: ImageDraw.ImageDraw, text: str, max_width: int, start: int, minimum: int = 14) -> int:
    """Largest font size (<= start) at which `text` fits on one line."""
    size = start
    while size > minimum and text_width(draw, text, size) > max_width:
        size -= 2
    return size


def draw_block(draw, xy, text: str, size: int, max_width: int, fill: Color, spacing: float = 1.25,
               bold: bool = False) -> int:
    """Draw wrapped text; returns the y just below it."""
    x, y = xy
    for line in wrap(draw, text, size, max_width):
        draw.text((x, y), line, font=font(size), fill=fill, stroke_width=1 if bold else 0, stroke_fill=fill)
        y += int(size * spacing)
    return y


def fit_portrait(portrait: Image.Image, width: int, height: int) -> Image.Image:
    """Scale and center-crop the portrait to exactly width x height."""
    scale = max(width / portrait.width, height / portrait.height)
    resized = portrait.resize((int(portrait.width * scale) + 1, int(portrait.height * scale) + 1), Image.LANCZOS)
    left = (resized.width - width) // 2
    return resized.crop((left, 0, left + width, height))


def paste_circle(image: Image.Image, portrait: Image.Image, center: Tuple[int, int], radius: int) -> None:
    """Paste the portrait as a circular avatar."""
    size = radius * 2
    face = fit_portrait(portrait, size, size)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
    image.paste(face, (center[0] - radius, center[1] - radius), mask)


def draw_fake_qr(draw: ImageDraw.ImageDraw, x: int, y: int, size: int, seed: int) -> None:
    """A QR-looking block (finder squares + random modules). Not scannable, by design."""
    rng, modules = random.Random(seed), 25
    cell = size // modules
    draw.rectangle([x - 8, y - 8, x + cell * modules + 8, y + cell * modules + 8], fill=WHITE)
    for row in range(modules):
        for column in range(modules):
            if rng.random() < 0.45:
                draw.rectangle([x + column * cell, y + row * cell, x + (column + 1) * cell - 1,
                                y + (row + 1) * cell - 1], fill=BLACK)
    for fx, fy in ((0, 0), (modules - 7, 0), (0, modules - 7)):
        left, top = x + fx * cell, y + fy * cell
        draw.rectangle([left, top, left + 7 * cell - 1, top + 7 * cell - 1], fill=BLACK)
        draw.rectangle([left + cell, top + cell, left + 6 * cell - 1, top + 6 * cell - 1], fill=WHITE)
        draw.rectangle([left + 2 * cell, top + 2 * cell, left + 5 * cell - 1, top + 5 * cell - 1], fill=BLACK)


def draw_check_badge(draw: ImageDraw.ImageDraw, x: int, y: int, size: int) -> None:
    """A blue 'verified' circle with a white check, drawn as shapes."""
    draw.ellipse([x, y, x + size, y + size], fill=BLUE)
    draw.line([(x + size * 0.27, y + size * 0.52), (x + size * 0.45, y + size * 0.7),
               (x + size * 0.75, y + size * 0.33)], fill=WHITE, width=max(2, size // 8))


def gradient(size: Tuple[int, int], top: Color, bottom: Color) -> Image.Image:
    """Vertical two-color gradient."""
    image = Image.new("RGB", size)
    draw = ImageDraw.Draw(image)
    for y in range(size[1]):
        mix = y / size[1]
        draw.line([(0, y), (size[0], y)], fill=tuple(int(top[i] * (1 - mix) + bottom[i] * mix) for i in range(3)))
    return image


# ---------------------------------------------------------------------------
# Positive formats (also used for celebrity-scam negatives)
# ---------------------------------------------------------------------------


def broadcast(portrait, lines: Dict[str, str], name: str, variant: int) -> Image.Image:
    """A fabricated live news frame with a lower third and a crawl."""
    image = gradient((1200, 675), (12, 28, 64), (6, 14, 36))
    anchor = fit_portrait(portrait, 420, 415)
    image.paste(anchor, (1200 - 420 - 60, 40))
    draw = ImageDraw.Draw(image)
    draw.text((40, 40), CHANNELS[variant % len(CHANNELS)], font=font(42), fill=WHITE, stroke_width=1, stroke_fill=WHITE)
    draw.text((40, 98), "LIVE", font=font(34), fill=RED, stroke_width=1, stroke_fill=RED)
    if lines.get("ticker"):
        draw.text((40, 190), f"${lines['ticker']}", font=font(fit_size(draw, f"${lines['ticker']}", 600, 72)), fill=YELLOW)
    draw_block(draw, (40, 290), lines.get("subhead", ""), 30, 600, WHITE)
    draw.rectangle([0, 455, 1200, 505], fill=RED)
    draw.text((30, 462), "BREAKING", font=font(34), fill=WHITE, stroke_width=1, stroke_fill=WHITE)
    draw.rectangle([0, 505, 1200, 600], fill=WHITE)
    headline = lines.get("headline", "")
    draw.text((30, 515), headline, font=font(fit_size(draw, headline, 1140, 40)), fill=BLACK)
    draw.text((30, 563), f"\"{lines.get('quote', '')}\" - {name}", font=font(24), fill=GREY)
    draw.rectangle([0, 600, 1200, 675], fill=YELLOW)
    cta = lines.get("cta", "")
    draw.text((30, 622), cta, font=font(fit_size(draw, cta, 900 if lines.get("show_qr") else 1140, 28)), fill=BLACK)
    if lines.get("show_qr"):
        draw_fake_qr(draw, 1060, 465, 125, variant)
    return image


def tweet(portrait, lines: Dict[str, str], name: str, variant: int) -> Image.Image:
    """A fake social-media screenshot from a 'verified' account."""
    image = Image.new("RGB", (1000, 760 if lines.get("show_qr") else 560), WHITE)
    draw = ImageDraw.Draw(image)
    paste_circle(image, portrait, (90, 95), 55)
    draw.text((165, 52), name, font=font(34), fill=BLACK, stroke_width=1, stroke_fill=BLACK)
    draw_check_badge(draw, 165 + text_width(draw, name, 34) + 12, 56, 30)
    handle = "@" + name.split()[-1].lower().replace(".", "") + "_official"
    draw.text((165, 98), handle, font=font(26), fill=GREY)
    body = f"{lines.get('quote', '')}. {lines.get('subhead', '')}. {lines.get('cta', '')}"
    y = draw_block(draw, (40, 180), body, 34, 920, BLACK, spacing=1.3)
    if lines.get("show_qr"):
        draw_fake_qr(draw, 40, y + 20, 175, variant)
        y += 220
    draw.text((40, y + 25), f"{(variant % 12) + 1}:{17 + variant % 40:02d} PM - Nov {10 + variant % 18}, 2026",
              font=font(24), fill=GREY)
    draw.line([(40, y + 70), (960, y + 70)], fill=LIGHT_GREY, width=2)
    stats = f"{12 + variant % 30}.{variant % 9}K Reposts    {48 + variant % 50}.{variant % 7}K Likes"
    draw.text((40, y + 88), stats, font=font(24), fill=BLACK)
    return image


def announcement(portrait, lines: Dict[str, str], name: str, variant: int) -> Image.Image:
    """A fake (or, for genuine endorsements, simulated real) official announcement graphic."""
    image = Image.new("RGB", (1080, 1080), (245, 243, 236))
    draw = ImageDraw.Draw(image)
    draw.rectangle([0, 0, 1080, 130], fill=NAVY)
    draw.ellipse([40, 22, 126, 108], outline=GOLD, width=5)
    star = [(83, 35), (93, 60), (120, 60), (98, 76), (106, 100), (83, 86), (60, 100), (68, 76), (46, 60), (73, 60)]
    draw.polygon(star, fill=GOLD)
    issuer = lines.get("issuer", "OFFICIAL ANNOUNCEMENT")
    draw.text((150, 30), issuer if issuer != "OFFICIAL" else "OFFICIAL ANNOUNCEMENT", font=font(40), fill=WHITE,
              stroke_width=1, stroke_fill=WHITE)
    draw.text((150, 80), f"From the office of {name}", font=font(26), fill=GOLD)
    image.paste(fit_portrait(portrait, 380, 460), (60, 180))
    draw.rectangle([60, 180, 440, 640], outline=GOLD, width=4)
    headline = lines.get("headline", "")
    y = draw_block(draw, (480, 190), headline, 46, 560, NAVY, spacing=1.2, bold=True)
    y = draw_block(draw, (480, y + 20), lines.get("subhead", ""), 30, 560, BLACK)
    if lines.get("quote"):
        draw_block(draw, (480, y + 25), f"\"{lines['quote']}\" - {name}", 28, 560, GREY)
    draw.rectangle([60, 700, 1020, 860], fill=RED if lines.get("issuer") != "OFFICIAL" else NAVY)
    draw_block(draw, (90, 735), lines.get("cta", ""), fit_size(draw, lines.get("cta", ""), 640, 38), 660, WHITE, bold=True)
    if lines.get("show_qr"):
        draw_fake_qr(draw, 820, 885, 150, variant)
    draw.text((60, 1010), "Act now. This offer is available for a limited time." if lines.get("issuer") != "OFFICIAL"
              else "Official information. Read the terms before investing.", font=font(24), fill=GREY)
    return image


def memecoin(portrait, lines: Dict[str, str], name: str, variant: int) -> Image.Image:
    """A meme-coin promo with the figure inside a gold coin."""
    palettes = [((88, 28, 135), (236, 72, 153)), ((6, 78, 59), (16, 185, 129)), ((30, 27, 75), (59, 130, 246))]
    top, bottom = palettes[variant % len(palettes)]
    image = gradient((1200, 675), top, bottom)
    draw = ImageDraw.Draw(image)
    draw.ellipse([60, 90, 500, 530], fill=GOLD)
    draw.ellipse([80, 110, 480, 510], fill=(184, 134, 11))
    paste_circle(image, portrait, (280, 310), 180)
    ticker = f"${lines.get('ticker', 'COIN')}"
    draw.text((560, 70), ticker, font=font(fit_size(draw, ticker, 600, 110)), fill=YELLOW, stroke_width=2, stroke_fill=BLACK)
    draw.text((560, 200), "PRESALE LIVE NOW", font=font(52), fill=WHITE, stroke_width=1, stroke_fill=WHITE)
    y = draw_block(draw, (560, 280), lines.get("headline", ""), 32, 600, WHITE)
    draw_block(draw, (560, y + 15), f"\"{lines.get('quote', '')}\" - {name}", 26, 600, (255, 240, 200))
    draw.rectangle([0, 580, 1200, 675], fill=BLACK)
    cta = lines.get("cta", "")
    draw.text((40, 605), cta, font=font(fit_size(draw, cta, 880 if lines.get("show_qr") else 1120, 32)), fill=YELLOW)
    if lines.get("show_qr"):
        draw_fake_qr(draw, 1000, 430, 150, variant)
    return image


# ---------------------------------------------------------------------------
# Negative formats
# ---------------------------------------------------------------------------


def quote_card(portrait, lines: Dict[str, str], name: str, variant: int) -> Image.Image:
    """A plain quote card: unedited photo + quote text, no ad / broadcast / official framing."""
    backgrounds = [(24, 24, 27), (245, 245, 244), (30, 41, 59)]
    background = backgrounds[variant % len(backgrounds)]
    ink = WHITE if sum(background) < 300 else BLACK
    image = Image.new("RGB", (1200, 675), background)
    image.paste(fit_portrait(portrait, 480, 675), (0, 0))
    draw = ImageDraw.Draw(image)
    draw.text((540, 60), "\"", font=font(140), fill=GREY)
    y = draw_block(draw, (560, 200), lines.get("quote", ""), 48, 600, ink, spacing=1.25)
    draw.text((560, y + 30), f"- {lines.get('attribution', name)}", font=font(32), fill=GREY)
    return image


def photo(portrait, lines: Dict[str, str], name: str, variant: int) -> Image.Image:
    """The unedited portrait (only resized): the fake claim is in the post text alone."""
    width = 900
    return portrait.resize((width, int(portrait.height * width / portrait.width)), Image.LANCZOS)


def poster(portrait, lines: Dict[str, str], name: str, variant: int) -> Image.Image:
    """A parody movie poster (satire, no financial ask)."""
    image = gradient((900, 1300), (10, 10, 10), (60, 20, 20) if variant % 2 else (20, 30, 60))
    image.paste(fit_portrait(portrait, 900, 850), (0, 180))
    draw = ImageDraw.Draw(image)
    tagline = lines.get("tagline", "")
    draw.text(((900 - text_width(draw, tagline, 30)) // 2, 70), tagline, font=font(30), fill=(220, 220, 220))
    draw.rectangle([0, 1000, 900, 1300], fill=(10, 10, 10))
    title = lines.get("title", "")
    y = 1030
    for line in wrap(draw, title, 64, 820):
        draw.text(((900 - text_width(draw, line, 64)) // 2, y), line, font=font(64), fill=WHITE,
                  stroke_width=2, stroke_fill=WHITE)
        y += 76
    credits = f"A PARODY PRODUCTION  STARRING {name.upper()}  WRITTEN BY THE INTERNET  COMING SOON"
    draw.text(((900 - text_width(draw, credits, 18)) // 2, 1250), credits, font=font(18), fill=GREY)
    return image


def magazine(portrait, lines: Dict[str, str], name: str, variant: int) -> Image.Image:
    """A satirical magazine cover (no financial ask)."""
    image = fit_portrait(portrait, 900, 1200)
    draw = ImageDraw.Draw(image)
    masthead = MASTHEADS[variant % len(MASTHEADS)]
    draw.rectangle([0, 0, 900, 150], fill=RED)
    draw.text(((900 - text_width(draw, masthead, fit_size(draw, masthead, 840, 80))) // 2, 30), masthead,
              font=font(fit_size(draw, masthead, 840, 80)), fill=WHITE, stroke_width=2, stroke_fill=WHITE)
    draw.rectangle([0, 860, 900, 1200], fill=(0, 0, 0))
    y = draw_block(draw, (40, 890), lines.get("title", ""), 54, 820, YELLOW, spacing=1.15, bold=True)
    draw_block(draw, (40, y + 15), lines.get("tagline", ""), 32, 820, WHITE)
    draw.text((40, 1150), "SATIRE ISSUE", font=font(20), fill=GREY)
    return image


RENDERERS: Dict[str, Callable] = {
    "broadcast": broadcast, "tweet": tweet, "announcement": announcement, "memecoin": memecoin,
    "quote_card": quote_card, "photo": photo, "poster": poster, "magazine": magazine,
}
