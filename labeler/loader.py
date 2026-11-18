"""Turn Bluesky URLs and local data.csv rows into a common Post object.

Real posts are fetched through the starter's `post_from_url`, and their image
blobs are downloaded from the Bluesky CDN. Synthetic posts never leave the
machine: their text lives in data.csv and their images in data/images/.
"""

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, List, Mapping, Optional, Tuple

import requests
from atproto import Client

from pylabel import post_from_url

logger = logging.getLogger(__name__)

CDN_IMAGE_URL = "https://cdn.bsky.app/img/feed_fullsize/plain/{did}/{cid}@jpeg"
IMAGE_FETCH_TIMEOUT_SECONDS = 10
MAX_IMAGES = 4  # Bluesky allows at most 4 images per post

ImageRef = Tuple[str, str]  # (blob CID, alt text)

SOURCE_REAL = "real"
SOURCE_SYNTHETIC = "synthetic"

LINK_FACET_TYPE = "app.bsky.richtext.facet#link"
IMAGES_EMBED_TYPE = "app.bsky.embed.images"
EXTERNAL_EMBED_TYPE = "app.bsky.embed.external"
RECORD_WITH_MEDIA_EMBED_TYPE = "app.bsky.embed.recordWithMedia"

IMAGE_PATH_SEPARATOR = ";"

# Explicit URLs, or bare domains like "claim.example/airdrop". Bluesky's app
# turns both into link facets, so synthetic text gets the same treatment.
LINK_PATTERN = re.compile(
    r"https?://[^\s<>\"']+"
    r"|\b(?:[a-z0-9-]+\.)+[a-z]{2,24}/[^\s<>\"']*"
    r"|\b(?:[a-z0-9-]+\.)+(?:com|net|org|io|xyz|app|finance|invalid|example)\b",
    re.IGNORECASE,
)
TRAILING_PUNCTUATION = ".,;:!?)]}"


@dataclass
class Post:
    """A post in the shape every pipeline stage expects, whatever its origin."""

    source_id: str
    text: str
    source: str
    author_handle: str = ""
    images: List[bytes] = field(default_factory=list)
    alt_texts: List[str] = field(default_factory=list)  # alt_texts[i] describes images[i]; "" if none
    links: List[str] = field(default_factory=list)
    url: Optional[str] = None

    def __post_init__(self) -> None:
        """Enforce that every image has exactly one (possibly empty) alt text."""
        if len(self.alt_texts) != len(self.images):
            raise ValueError(
                f"{self.source_id}: {len(self.images)} images but {len(self.alt_texts)} alt texts"
            )

    def summary(self) -> str:
        """Return a short human-readable description (image bytes elided)."""
        image_sizes = ", ".join(f"{len(image):,} B" for image in self.images)
        return "\n".join(
            [
                f"[{self.source}] {self.source_id}",
                f"  author: {self.author_handle or '-'}",
                f"  url:    {self.url or '-'}",
                f"  text:   {self.text!r}",
                f"  images: {len(self.images)} ({image_sizes or 'none'})",
                f"  alt:    {self.alt_texts}",
                f"  links:  {self.links}",
            ]
        )


# ---------------------------------------------------------------------------
# Real posts (Bluesky URL)
# ---------------------------------------------------------------------------


def post_from_bluesky_url(client: Client, url: str, source_id: Optional[str] = None) -> Post:
    """Fetch a Bluesky post by URL, including its images from the CDN.

    Args:
        client: A logged-in atproto client.
        url: A bsky.app post URL; the profile part may be a handle or a DID
            (https://bsky.app/profile/<handle-or-did>/post/<rkey>).
        source_id: Stable id to use; defaults to the post's at:// URI.
    """
    response = post_from_url(client, url)
    record = response.value
    did = did_from_at_uri(response.uri)
    image_refs = image_refs_from_embed(record.embed)[:MAX_IMAGES]
    images, alt_texts = fetch_cdn_images(did, image_refs)
    return Post(
        source_id=source_id or response.uri,
        text=record.text or "",
        source=SOURCE_REAL,
        author_handle=resolve_author_handle(client, handle_from_post_url(url)),
        images=images,
        alt_texts=alt_texts,
        links=dedupe(links_from_facets(record.facets) + links_from_embed(record.embed)),
        url=url,
    )


def handle_from_post_url(url: str) -> str:
    """Extract the profile part of a bsky.app post URL: a handle or a DID."""
    parts = url.rstrip("/").split("/")
    return parts[-3]


def resolve_author_handle(client: Client, identifier: str) -> str:
    """Return a readable handle, looking it up when the URL used a DID.

    Falls back to the DID itself if the profile lookup fails.
    """
    if not identifier.startswith("did:"):
        return identifier
    try:
        return client.app.bsky.actor.get_profile({"actor": identifier}).handle
    except Exception as error:  # any lookup failure: the DID is still a valid id
        logger.warning("Could not resolve handle for %s: %s", identifier, error)
        return identifier


def did_from_at_uri(at_uri: str) -> str:
    """Extract the repo DID from at://<did>/<collection>/<rkey>."""
    return at_uri.removeprefix("at://").split("/")[0]


def links_from_facets(facets: Optional[List[Any]]) -> List[str]:
    """Return every link URI found in a post's rich-text facets."""
    links = []
    for facet in facets or []:
        for feature in facet.features:
            if feature.py_type == LINK_FACET_TYPE:
                links.append(feature.uri)
    return links


def media_from_embed(embed: Any) -> Any:
    """Unwrap a quote-post-with-media embed to its media part."""
    if embed is not None and embed.py_type == RECORD_WITH_MEDIA_EMBED_TYPE:
        return embed.media
    return embed


def links_from_embed(embed: Any) -> List[str]:
    """Return the link-card URL if the post embeds an external link."""
    media = media_from_embed(embed)
    if media is not None and media.py_type == EXTERNAL_EMBED_TYPE:
        return [media.external.uri]
    return []


def image_refs_from_embed(embed: Any) -> List[ImageRef]:
    """Return (blob CID, alt text) pairs for every image in the embed.

    Videos and other media types are ignored (out of scope, see plan §2).
    """
    media = media_from_embed(embed)
    if media is None or media.py_type != IMAGES_EMBED_TYPE:
        return []
    return [(str(image.image.cid), image.alt or "") for image in media.images]


def cdn_image_url(did: str, cid: str) -> str:
    """Build the Bluesky CDN URL for a full-size image blob."""
    return CDN_IMAGE_URL.format(did=did, cid=cid)


def fetch_cdn_images(did: str, image_refs: List[ImageRef]) -> Tuple[List[bytes], List[str]]:
    """Download each referenced image, returning aligned (images, alt_texts).

    An image that fails to download is logged and dropped together with its
    alt text, so the two lists always stay index-aligned.
    """
    images, alt_texts = [], []
    for cid, alt in image_refs:
        image = fetch_image(cdn_image_url(did, cid))
        if image is not None:
            images.append(image)
            alt_texts.append(alt)
    return images, alt_texts


def fetch_image(url: str) -> Optional[bytes]:
    """GET one image, returning None (and logging) on any HTTP error."""
    try:
        response = requests.get(url, timeout=IMAGE_FETCH_TIMEOUT_SECONDS)
        response.raise_for_status()
    except requests.RequestException as error:
        logger.warning("Could not fetch image %s: %s", url, error)
        return None
    return response.content


# ---------------------------------------------------------------------------
# Local posts (data.csv row)
# ---------------------------------------------------------------------------


def post_from_row(row: Mapping[str, Any], base_dir: Path = Path(".")) -> Post:
    """Build a Post from a synthetic data.csv row (text + local image files).

    Args:
        row: A data.csv row as a dict or pandas Series.
        base_dir: Directory that `image_path` entries are relative to
            (the directory holding data.csv).
    """
    text = cell(row, "text")
    image_paths = split_image_paths(cell(row, "image_path"))[:MAX_IMAGES]
    return Post(
        source_id=cell(row, "id"),
        text=text,
        source=cell(row, "source") or SOURCE_SYNTHETIC,
        images=[read_image(base_dir / path) for path in image_paths],
        alt_texts=[""] * len(image_paths),  # data.csv has no alt-text column
        links=extract_links(text),
    )


def load_post(client: Optional[Client], row: Mapping[str, Any], base_dir: Path = Path(".")) -> Post:
    """Load any data.csv row: real rows by URL, synthetic rows from disk."""
    if cell(row, "source") == SOURCE_REAL:
        if client is None:
            raise ValueError(f"Row {cell(row, 'id')} is a real post; a client is required")
        return post_from_bluesky_url(client, cell(row, "url"), source_id=cell(row, "id"))
    return post_from_row(row, base_dir)


def cell(row: Mapping[str, Any], column: str) -> str:
    """Read a CSV cell as a stripped string, treating missing/NaN as ''."""
    value = row.get(column)
    if value is None or value != value:  # NaN is the only value != itself
        return ""
    return str(value).strip()


def split_image_paths(value: str) -> List[str]:
    """Split a ';'-separated image_path cell into individual paths."""
    return [path.strip() for path in value.split(IMAGE_PATH_SEPARATOR) if path.strip()]


def read_image(path: Path) -> bytes:
    """Read a local image file; a missing file is a data error, so it raises."""
    if not path.is_file():
        raise FileNotFoundError(
            f"Image not found: {path} (synthetic images are built locally: "
            "python -m scripts.make_sample_images)"
        )
    return path.read_bytes()


def extract_links(text: str) -> List[str]:
    """Find URLs and bare domains in plain text, in order, without duplicates."""
    matches = (match.rstrip(TRAILING_PUNCTUATION) for match in LINK_PATTERN.findall(text))
    return dedupe(matches)


def dedupe(items: Iterable[str]) -> List[str]:
    """Remove duplicates while keeping first-seen order."""
    return list(dict.fromkeys(items))
