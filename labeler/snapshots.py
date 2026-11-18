"""Committed snapshots of real posts: cache/posts/<id>/ (plan §6.1).

On a real post's first successful live load we save everything Stage 1 and
Stage 2 see (text, facets, links, alt texts, link-card / quoted text, images).
If the live post later disappears (scam posts get deleted), or no Bluesky
login is available, the loader rebuilds the identical Post from the snapshot,
so its content fingerprint and cached verdict still match.
"""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from labeler.loader import ORIGIN_SNAPSHOT, SOURCE_REAL, Post, image_mime_type

SNAPSHOT_DIR = Path("cache/posts")
POST_FILE = "post.json"
IMAGE_EXTENSIONS = {"image/png": "png", "image/gif": "gif", "image/webp": "webp", "image/jpeg": "jpg"}
SNAPSHOT_FORMAT = 1


def safe_name(source_id: str) -> str:
    """Folder name for an id (row ids are already safe; at:// URIs are not)."""
    return re.sub(r"[^A-Za-z0-9._-]+", "_", source_id).strip("_")


class PostSnapshots:
    """Save and load post snapshots under one directory."""

    def __init__(self, directory: Path = SNAPSHOT_DIR):
        self.directory = Path(directory)

    def folder(self, source_id: str) -> Path:
        return self.directory / safe_name(source_id)

    def exists(self, source_id: str) -> bool:
        return (self.folder(source_id) / POST_FILE).is_file()

    def save(self, post: Post) -> Path:
        """Write post.json plus one file per image; returns the folder."""
        folder = self.folder(post.source_id)
        folder.mkdir(parents=True, exist_ok=True)
        images = []
        for index, (image, alt) in enumerate(zip(post.images, post.alt_texts), start=1):
            name = f"image_{index}.{IMAGE_EXTENSIONS[image_mime_type(image)]}"
            (folder / name).write_bytes(image)
            images.append({"file": name, "alt": alt, "sha256": hashlib.sha256(image).hexdigest()})
        data = {
            "format": SNAPSHOT_FORMAT,
            "source_id": post.source_id,
            "url": post.url,
            "author_handle": post.author_handle,
            "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "text": post.text,
            "facets": post.facets,
            "links": post.links,
            "embedded_texts": post.embedded_texts,
            "has_video": post.has_video,
            "images": images,
        }
        (folder / POST_FILE).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return folder

    def load(self, source_id: str) -> Post:
        """Rebuild the Post exactly as it was saved (origin = snapshot)."""
        folder = self.folder(source_id)
        data = json.loads((folder / POST_FILE).read_text(encoding="utf-8"))
        images = [(folder / image["file"]).read_bytes() for image in data["images"]]
        return Post(
            source_id=data["source_id"],
            text=data["text"],
            source=SOURCE_REAL,
            author_handle=data["author_handle"],
            images=images,
            alt_texts=[image["alt"] for image in data["images"]],
            links=data["links"],
            embedded_texts=data["embedded_texts"],
            has_video=data["has_video"],
            url=data["url"],
            origin=ORIGIN_SNAPSHOT,
            facets=data["facets"],
        )
