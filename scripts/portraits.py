"""Public-domain portraits from Wikimedia Commons for the synthetic images.

Every file is checked against Commons' license metadata (only "Public domain"
is accepted) before it is downloaded. Portraits and their metadata are cached
in data/images/portraits/ (committed); data/images/SOURCES.md (committed)
records title, link, license, author and source for each.
"""

import io
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
from PIL import Image

IMAGE_DIR = Path("data/images")
PORTRAIT_DIR = IMAGE_DIR / "portraits"
METADATA_FILE = PORTRAIT_DIR / "metadata.json"
SOURCES_FILE = IMAGE_DIR / "SOURCES.md"

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = {"User-Agent": "cs5342-a3-team4-labeler/0.1 (https://github.com/guillebasterra/cs5342-a3-team4; Cornell course project) python-requests"}
PORTRAIT_WIDTH = 960
ALLOWED_LICENSES = {"Public domain"}
RETRY_WAITS = (10, 30, 60, 120)
DOWNLOAD_PAUSE_SECONDS = 5  # space out file downloads to stay under upload.wikimedia.org limits  # Commons rate-limits bursts with non-JSON / 429 responses

Box = Tuple[float, float, float, float]  # left, top, right, bottom as fractions of width/height


@dataclass(frozen=True)
class Portrait:
    """A Commons file and the head-and-shoulders crop to use from it."""

    key: str
    commons_title: str
    crop: Box = (0.0, 0.0, 1.0, 0.72)  # official portraits: full width, top ~70%


PORTRAITS: Dict[str, Portrait] = {p.key: p for p in [
    Portrait("warren", "File:Elizabeth Warren, official portrait, 114th Congress.jpg"),
    Portrait("trump", "File:Donald Trump official portrait.jpg"),
    Portrait("biden", "File:Joe Biden official portrait 2013 (cropped).jpg"),
    Portrait("harris", "File:Kamala Harris Vice Presidential Portrait.jpg"),
    Portrait("vance", "File:January 2025 Official Vice Presidential Portrait of JD Vance (3x4 close cropped).jpg"),
    Portrait("obama", "File:Barack Obama 2012 (4x5).png"),
    Portrait("sanders", "File:Bernie Sanders.jpg"),
    Portrait("aoc", "File:Alexandria Ocasio-Cortez, official portrait, 116th Congress.jpg"),
    Portrait("pelosi", "File:Nancy Pelosi, official photo portrait, 111th Congress.jpg"),
    Portrait("desantis", "File:Gov Ron DeSantis Portrait.jpg"),
    Portrait("greene", "File:Marjorie Taylor Greene 117th Congress portrait.jpeg"),
    Portrait("rfk", "File:RFK Jr. Portrait (cropped).jpg"),
    Portrait("carney", "File:Mark Carney portrait May 2025.jpg"),
    Portrait("trudeau", "File:Justin Trudeau November 2015.jpg"),
    Portrait("starmer", "File:Keir Starmer 2020.jpg"),
    Portrait("macron", "File:Emmanuel Macron.jpg"),
    Portrait("zelensky", "File:Volodymyr Zelensky June 2019.jpg"),
    Portrait("modi", "File:Narendra Modi Prime Minister of India at the White House in Washington, D.C. on 13 February 2025 (cropped).jpg"),
    Portrait("sheinbaum", "File:Claudia Sheinbaum (cropped, centered).jpg"),
    Portrait("buffett", "File:Warren Buffett at the 2015 SelectUSA Investment Summit (cropped).jpg"),
    Portrait("oprah", "File:Oprah Winfrey 2016 (cropped).jpg"),
    Portrait("hanks", "File:TomHanksJan2009 (cropped).jpg"),
]}


def commons_get(params: dict) -> dict:
    """GET the Commons API, waiting and retrying when rate-limited."""
    for wait in (0, *RETRY_WAITS):
        time.sleep(wait)
        response = requests.get(COMMONS_API, params=params, headers=USER_AGENT, timeout=30)
        if response.ok and response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
    raise RuntimeError(f"Commons API kept refusing requests ({response.status_code})")


def plain(html: str) -> str:
    """Strip HTML tags from a Commons metadata value."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html or "")).strip()


def fetch_metadata(titles: List[str]) -> Dict[str, dict]:
    """License, author, source and thumbnail URL for each title, in one batched request."""
    data = commons_get({
        "action": "query", "format": "json", "titles": "|".join(titles), "prop": "imageinfo",
        "iiprop": "url|extmetadata", "iiurlwidth": PORTRAIT_WIDTH,
    })
    normalized = {item["to"]: item["from"] for item in data["query"].get("normalized", [])}
    metadata = {}
    for page in data["query"]["pages"].values():
        title = normalized.get(page["title"], page["title"])
        if "imageinfo" not in page:
            raise ValueError(f"Commons file not found: {title}")
        info = page["imageinfo"][0]
        meta = info.get("extmetadata", {})
        metadata[title] = {
            "license": plain(meta.get("LicenseShortName", {}).get("value")),
            "author": plain(meta.get("Artist", {}).get("value")),
            "credit": plain(meta.get("Credit", {}).get("value"))[:160],
            "description_url": info["descriptionurl"],
            "thumb_url": info["thumburl"],
        }
    return metadata


def load_metadata() -> Dict[str, dict]:
    """Cached metadata for every registered portrait (fetched once, then reused)."""
    cached = json.loads(METADATA_FILE.read_text()) if METADATA_FILE.is_file() else {}
    missing = [p.commons_title for p in PORTRAITS.values() if p.commons_title not in cached]
    if missing:
        cached.update(fetch_metadata(missing))
        PORTRAIT_DIR.mkdir(parents=True, exist_ok=True)
        METADATA_FILE.write_text(json.dumps(cached, indent=2, ensure_ascii=False))
    return cached


def check_license(title: str, metadata: dict) -> None:
    """Refuse anything Commons does not list as public domain."""
    if metadata["license"] not in ALLOWED_LICENSES:
        raise ValueError(f"{title} is licensed {metadata['license']!r}, not public domain")


def download(url: str, path: Path) -> None:
    """Download one file, honoring Retry-After when upload.wikimedia.org rate-limits us."""
    for attempt, fallback_wait in enumerate((*RETRY_WAITS, 300)):
        response = requests.get(url, headers=USER_AGENT, timeout=60)
        if response.ok:
            path.write_bytes(response.content)
            return
        retry_after = response.headers.get("Retry-After", "")
        wait = int(retry_after) if retry_after.isdigit() else fallback_wait
        print(f"  {response.status_code} for {path.name}; waiting {wait}s")
        time.sleep(wait)
    raise RuntimeError(f"Could not download {url} ({response.status_code})")


def load_raw_portrait(key: str, metadata: Optional[Dict[str, dict]] = None) -> Image.Image:
    """The license-checked portrait as downloaded (uncropped)."""
    metadata = metadata or load_metadata()
    portrait = PORTRAITS[key]
    meta = metadata[portrait.commons_title]
    check_license(portrait.commons_title, meta)
    path = PORTRAIT_DIR / f"{key}.jpg"
    if not path.is_file():
        download(meta["thumb_url"], path)
        time.sleep(DOWNLOAD_PAUSE_SECONDS)
    return Image.open(io.BytesIO(path.read_bytes())).convert("RGB")


def load_portraits(keys: Optional[List[str]] = None) -> Dict[str, Image.Image]:
    """License-checked, cropped head-and-shoulders portraits, keyed by figure key."""
    metadata = load_metadata()
    return {key: crop(load_raw_portrait(key, metadata), PORTRAITS[key].crop) for key in keys or list(PORTRAITS)}


def crop(image: Image.Image, box: Box) -> Image.Image:
    """Crop by fractional box."""
    width, height = image.size
    left, top, right, bottom = box
    return image.crop((int(left * width), int(top * height), int(right * width), int(bottom * height)))


def write_sources(used_in: Dict[str, List[str]]) -> None:
    """Record every portrait's origin and license in data/images/SOURCES.md."""
    metadata = load_metadata()
    lines = [
        "# Image sources",
        "",
        "Synthetic images are built by `python -m scripts.make_sample_images` and committed (the repo is private;",
        "never post them anywhere public), so cached verdicts reproduce byte-for-byte. Portraits are files Wikimedia Commons lists",
        "as **public domain**, mostly official US government portraits and US government photographers;",
        "the script refuses anything else. No image carries a watermark; `source=synthetic` in data.csv marks them.",
        "",
        "| figure | Commons file | license | author | source / credit | used in |",
        "|---|---|---|---|---|---|",
    ]
    for key, portrait in PORTRAITS.items():
        meta = metadata[portrait.commons_title]
        uses = used_in.get(key, [])
        used = f"{len(uses)} image(s): " + ", ".join(f"`{u}`" for u in uses[:4]) + (" ..." if len(uses) > 4 else "")
        lines.append(f"| {key} | [{portrait.commons_title[5:]}]({meta['description_url']}) | {meta['license']} "
                     f"| {meta['author'].replace('|', '/')} | {meta['credit'].replace('|', '/')} | {used} |")
    lines += ["", "`syn-002-crypto-promo.png` has no portrait (text-only banner).", ""]
    SOURCES_FILE.write_text("\n".join(lines), encoding="utf-8")
