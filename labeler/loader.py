"""Turn Bluesky URLs and local data.csv rows into a common Post object.

Real posts are fetched through the starter's `post_from_url`; every image the
post shows (attachments, link-card thumbnail, quoted post images) is
downloaded from the Bluesky CDN. Synthetic posts never leave the
machine: their text lives in data.csv and their images in data/images/.
"""

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, List, Mapping, Optional, Tuple

import requests
from atproto import Client

from pylabel import post_from_url

if TYPE_CHECKING:  # snapshots.py imports Post from here
    from labeler.snapshots import PostSnapshots

logger = logging.getLogger(__name__)

CDN_IMAGE_URL = "https://cdn.bsky.app/img/feed_fullsize/plain/{did}/{cid}@jpeg"
IMAGE_FETCH_TIMEOUT_SECONDS = 10
MAX_IMAGES = 4  # images handed to stage 2; Bluesky allows 4 attachments per post

SOURCE_REAL = "real"
SOURCE_SYNTHETIC = "synthetic"

# Where a Post's content came from (recorded per post in each run manifest).
ORIGIN_LIVE = "live"  # fetched from Bluesky just now
ORIGIN_SNAPSHOT = "snapshot"  # read from cache/posts/<id>/ (live post gone or no client)
ORIGIN_LOCAL = "local"  # synthetic row: text in data.csv, images in data/images/

LINK_FACET_TYPE = "app.bsky.richtext.facet#link"
IMAGES_EMBED_TYPE = "app.bsky.embed.images"
EXTERNAL_EMBED_TYPE = "app.bsky.embed.external"
VIDEO_EMBED_TYPE = "app.bsky.embed.video"
QUOTE_EMBED_TYPE = "app.bsky.embed.record"
RECORD_WITH_MEDIA_EMBED_TYPE = "app.bsky.embed.recordWithMedia"
POST_COLLECTION = "app.bsky.feed.post"

IMAGE_PATH_SEPARATOR = ";"

# Top-level domains recognized without "https://" or a path: common ones plus
# TLDs popular with scam sites, and the reserved ones our synthetic data uses.
BARE_DOMAIN_TLDS = (
    "com", "net", "org", "io", "co", "xyz", "app", "finance", "buzz", "site", "online",
    "top", "live", "club", "vip", "pro", "info", "shop", "fun", "cc", "invalid", "example",
)

# Explicit URLs, or bare domains like "claim.example/airdrop". Bluesky's app
# turns both into link facets, so synthetic text gets the same treatment.
LINK_PATTERN = re.compile(
    r"https?://[^\s<>\"']+"
    r"|\b(?:[a-z0-9-]+\.)+[a-z]{2,24}/[^\s<>\"']*"
    r"|\b(?:[a-z0-9-]+\.)+(?:" + "|".join(BARE_DOMAIN_TLDS) + r")\b",
    re.IGNORECASE,
)
TRAILING_PUNCTUATION = ".,;:!?)]}"


@dataclass
class Post:
    """A post in the shape every pipeline stage expects, whatever its origin.

    `images` holds every image the post shows: attached images, a link card's
    thumbnail, and a quoted post's images, in that order (capped at MAX_IMAGES).
    `embedded_texts` holds text the post shows outside its own body: link-card
    titles/descriptions, quoted post text, and video alt text.
    """

    source_id: str
    text: str
    source: str
    author_handle: str = ""
    images: List[bytes] = field(default_factory=list)
    alt_texts: List[str] = field(default_factory=list)  # alt_texts[i] describes images[i]; "" if none
    links: List[str] = field(default_factory=list)
    embedded_texts: List[str] = field(default_factory=list)
    has_video: bool = False
    url: Optional[str] = None
    origin: str = ""  # ORIGIN_LIVE / ORIGIN_SNAPSHOT / ORIGIN_LOCAL
    facets: List[dict] = field(default_factory=list)  # raw rich-text facets (real posts), kept for snapshots

    def __post_init__(self) -> None:
        """Enforce that every image has exactly one (possibly empty) alt text."""
        if len(self.alt_texts) != len(self.images):
            raise ValueError(
                f"{self.source_id}: {len(self.images)} images but {len(self.alt_texts)} alt texts"
            )

    def all_text(self) -> str:
        """Every piece of text a reader of the post would see, newline-joined."""
        return "\n".join(part for part in [self.text, *self.alt_texts, *self.embedded_texts] if part)

    def summary(self) -> str:
        """Return a short human-readable description (image bytes elided)."""
        image_sizes = ", ".join(f"{len(image):,} B" for image in self.images)
        return "\n".join(
            [
                f"[{self.source}] {self.source_id}",
                f"  author: {self.author_handle or '-'}",
                f"  url:    {self.url or '-'}",
                f"  text:   {self.text!r}",
                f"  images: {len(self.images)} ({image_sizes or 'none'})  video: {self.has_video}",
                f"  alt:    {self.alt_texts}",
                f"  embed:  {self.embedded_texts}",
                f"  links:  {self.links}",
            ]
        )


@dataclass(frozen=True)
class BlobImage:
    """An image blob to fetch from the CDN: whose repo it lives in, and its alt text."""

    did: str
    cid: str
    alt: str = ""


@dataclass
class EmbedContent:
    """What an embed contributes to a post: images, text, links, video presence."""

    images: List[BlobImage] = field(default_factory=list)
    texts: List[str] = field(default_factory=list)
    links: List[str] = field(default_factory=list)
    has_video: bool = False

    def merge(self, other: "EmbedContent") -> "EmbedContent":
        """Combine two contents, keeping this one's items first."""
        return EmbedContent(
            images=self.images + other.images,
            texts=self.texts + other.texts,
            links=self.links + other.links,
            has_video=self.has_video or other.has_video,
        )


# ---------------------------------------------------------------------------
# Real posts (Bluesky URL)
# ---------------------------------------------------------------------------


def post_from_bluesky_url(client: Client, url: str, source_id: Optional[str] = None) -> Post:
    """Fetch a Bluesky post by URL, including every image it shows.

    Args:
        client: A logged-in atproto client.
        url: A bsky.app post URL; the profile part may be a handle or a DID
            (https://bsky.app/profile/<handle-or-did>/post/<rkey>).
        source_id: Stable id to use; defaults to the post's at:// URI.
    """
    response = post_from_url(client, url)
    record = response.value
    content = content_from_embed(record.embed, did_from_at_uri(response.uri))
    quoted_uri = quoted_post_uri(record.embed)
    if quoted_uri:
        content = content.merge(content_from_quoted_post(client, quoted_uri))
    images, alt_texts = fetch_cdn_images(content.images[:MAX_IMAGES])
    return Post(
        source_id=source_id or response.uri,
        text=record.text or "",
        source=SOURCE_REAL,
        author_handle=resolve_author_handle(client, handle_from_post_url(url)),
        images=images,
        alt_texts=alt_texts,
        links=dedupe(links_from_facets(record.facets) + content.links),
        embedded_texts=content.texts,
        has_video=content.has_video,
        url=url,
        origin=ORIGIN_LIVE,
        facets=[facet.model_dump(mode="json", by_alias=True) for facet in record.facets or []],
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


def content_from_embed(embed: Any, did: str) -> EmbedContent:
    """Collect images, text, links and video presence from a post's own media.

    `did` is the repo that owns the blobs (the post's author). Quoted posts
    are handled separately by `content_from_quoted_post`.
    """
    media = media_from_embed(embed)
    if media is None:
        return EmbedContent()
    if media.py_type == IMAGES_EMBED_TYPE:
        return EmbedContent(
            images=[BlobImage(did, str(image.image.cid), image.alt or "") for image in media.images]
        )
    if media.py_type == EXTERNAL_EMBED_TYPE:
        return content_from_link_card(media.external, did)
    if media.py_type == VIDEO_EMBED_TYPE:
        return EmbedContent(texts=[media.alt] if media.alt else [], has_video=True)
    return EmbedContent()


def content_from_link_card(card: Any, did: str) -> EmbedContent:
    """A link card adds its URL, its title/description, and its thumbnail image."""
    thumb = [BlobImage(did, str(card.thumb.cid))] if card.thumb else []
    texts = [text for text in (card.title, card.description) if text]
    return EmbedContent(images=thumb, texts=texts, links=[card.uri])


def quoted_post_uri(embed: Any) -> Optional[str]:
    """Return the at:// URI of a quoted post, or None if nothing is quoted.

    Quotes of non-post records (feeds, lists, starter packs) are ignored.
    """
    if embed is None:
        return None
    if embed.py_type == QUOTE_EMBED_TYPE:
        uri = embed.record.uri
    elif embed.py_type == RECORD_WITH_MEDIA_EMBED_TYPE:
        uri = embed.record.record.uri
    else:
        return None
    return uri if f"/{POST_COLLECTION}/" in uri else None


def content_from_quoted_post(client: Client, at_uri: str) -> EmbedContent:
    """Fetch a quoted post (one level deep) and return its text, links and media.

    A quoted post that can't be fetched (deleted, blocked) is logged and skipped.
    """
    did = did_from_at_uri(at_uri)
    rkey = at_uri.rstrip("/").split("/")[-1]
    try:
        record = client.get_post(rkey, did).value
    except Exception as error:  # deleted or blocked quotes shouldn't sink the post
        logger.warning("Could not fetch quoted post %s: %s", at_uri, error)
        return EmbedContent()
    own = EmbedContent(
        texts=[record.text] if record.text else [], links=links_from_facets(record.facets)
    )
    return own.merge(content_from_embed(record.embed, did))


def cdn_image_url(did: str, cid: str) -> str:
    """Build the Bluesky CDN URL for a full-size image blob."""
    return CDN_IMAGE_URL.format(did=did, cid=cid)


def fetch_cdn_images(blob_images: List[BlobImage]) -> Tuple[List[bytes], List[str]]:
    """Download each image blob, returning aligned (images, alt_texts).

    An image that fails to download is logged and dropped together with its
    alt text, so the two lists always stay index-aligned.
    """
    images, alt_texts = [], []
    for blob in blob_images:
        image = fetch_image(cdn_image_url(blob.did, blob.cid))
        if image is not None:
            images.append(image)
            alt_texts.append(blob.alt)
    return images, alt_texts


def image_mime_type(image: bytes) -> str:
    """Sniff an image's MIME type from its magic bytes (CDN images are JPEG)."""
    if image.startswith(b"\x89PNG"):
        return "image/png"
    if image.startswith(b"GIF8"):
        return "image/gif"
    if image[:4] == b"RIFF" and image[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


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
        origin=ORIGIN_LOCAL,
    )


def load_post(
    client: Optional[Client],
    row: Mapping[str, Any],
    base_dir: Path = Path("."),
    snapshots: Optional["PostSnapshots"] = None,
) -> Post:
    """Load any data.csv row: real rows by URL, synthetic rows from disk.

    With `snapshots`, a real post's first successful live load is saved to
    cache/posts/<id>/, and that snapshot is used whenever the live post can't
    be loaded (deleted, network down, no Bluesky client). `post.origin` says
    which happened.
    """
    if cell(row, "source") != SOURCE_REAL:
        return post_from_row(row, base_dir)
    row_id = cell(row, "id")
    try:
        if client is None:
            raise ValueError(f"Row {row_id} is a real post and no Bluesky client is available")
        post = post_from_bluesky_url(client, cell(row, "url"), source_id=row_id)
    except Exception as error:  # any live failure: fall back to the snapshot if we have one
        if snapshots is None or not snapshots.exists(row_id):
            raise
        logger.warning("Using snapshot for %s (live load failed: %s)", row_id, error)
        return snapshots.load(row_id)
    if snapshots is not None and not snapshots.exists(row_id):
        snapshots.save(post)
    return post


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
