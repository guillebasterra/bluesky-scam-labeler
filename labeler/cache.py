"""Disk cache for Stage 2 judgments, committed to git (plan §6.1).

One JSON file per entry (cache/llm/<sha256>.json), so teammates' runs merge
without conflicts and a cached run reproduces without an API key. The key is
the model that actually answered + prompt version + a fingerprint of the post
content. At temperature 0 those determine the verdict, so identical content
reached by row id (eval) or by URL (course harness) shares one entry, and
editing a synthetic row (or its image) invalidates it.
"""

import hashlib
import json
from pathlib import Path
from typing import Optional

from labeler.loader import Post

DEFAULT_CACHE_DIR = Path("cache/llm")


def post_fingerprint(post: Post) -> str:
    """SHA-256 over everything Stage 2 sees: text, alt/embedded text, links, image bytes."""
    digest = hashlib.sha256()
    for part in [post.text, *post.alt_texts, *post.embedded_texts, *post.links]:
        digest.update(part.encode("utf-8"))
        digest.update(b"\x00")
    for image in post.images:
        digest.update(hashlib.sha256(image).digest())
    return digest.hexdigest()


def cache_key(post: Post, model: str, prompt_version: str) -> str:
    """Stable key for one post's content judged by one model with one prompt version."""
    raw = "|".join([model, prompt_version, post_fingerprint(post)])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class JudgmentCache:
    """Read and write cached judgments as individual JSON files."""

    def __init__(self, directory: Path = DEFAULT_CACHE_DIR):
        self.directory = Path(directory)

    def path_for(self, key: str) -> Path:
        """File that holds the entry for `key`."""
        return self.directory / f"{key}.json"

    def get(self, key: str) -> Optional[dict]:
        """Return the cached entry, or None on a miss."""
        path = self.path_for(key)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def put(self, key: str, entry: dict) -> None:
        """Store an entry (pretty-printed with sorted keys, so git diffs stay readable)."""
        self.directory.mkdir(parents=True, exist_ok=True)
        text = json.dumps(entry, indent=2, sort_keys=True, ensure_ascii=False)
        self.path_for(key).write_text(text + "\n", encoding="utf-8")
