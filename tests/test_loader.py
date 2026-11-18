"""Offline tests for labeler.loader (no network: Bluesky calls are faked)."""

import math
from types import SimpleNamespace
from pathlib import Path

import pytest
import requests
from atproto import models
from atproto_client.models.blob_ref import BlobRef, IpldLink

from labeler import loader
from labeler.loader import (
    SOURCE_REAL,
    Post,
    SOURCE_SYNTHETIC,
    cdn_image_url,
    cell,
    did_from_at_uri,
    extract_links,
    handle_from_post_url,
    image_refs_from_embed,
    links_from_embed,
    links_from_facets,
    load_post,
    post_from_bluesky_url,
    post_from_row,
    resolve_author_handle,
    split_image_paths,
)

DID = "did:plc:abc123"
AT_URI = f"at://{DID}/app.bsky.feed.post/3kxyz"
POST_URL = "https://bsky.app/profile/someone.bsky.social/post/3kxyz"
CID = "bafkreigh2akiscaildcqabsyg3dfr6chu3fgpregiymsck7e7aqa4s52zy"


# --- fixtures: real atproto models, so attribute names are checked too ------


def make_blob() -> BlobRef:
    """A blob reference in the JSON form the API returns."""
    return BlobRef(mime_type="image/jpeg", size=1000, ref=IpldLink(link=CID))


def make_images_embed(*alts: str) -> models.AppBskyEmbedImages.Main:
    """An images embed with one image per alt text (default: one, "a chart")."""
    return models.AppBskyEmbedImages.Main(
        images=[
            models.AppBskyEmbedImages.Image(image=make_blob(), alt=alt)
            for alt in (alts or ("a chart",))
        ]
    )


def make_external_embed(uri: str) -> models.AppBskyEmbedExternal.Main:
    """A link-card embed."""
    return models.AppBskyEmbedExternal.Main(
        external=models.AppBskyEmbedExternal.External(uri=uri, title="t", description="d")
    )


def make_link_facet(uri: str) -> models.AppBskyRichtextFacet.Main:
    """A rich-text facet that marks a link."""
    return models.AppBskyRichtextFacet.Main(
        index=models.AppBskyRichtextFacet.ByteSlice(byte_start=0, byte_end=5),
        features=[models.AppBskyRichtextFacet.Link(uri=uri)],
    )


def make_record_with_media(media) -> models.AppBskyEmbedRecordWithMedia.Main:
    """A quote post that also carries media."""
    quoted = models.ComAtprotoRepoStrongRef.Main(uri=AT_URI, cid=CID)
    return models.AppBskyEmbedRecordWithMedia.Main(
        record=models.AppBskyEmbedRecord.Main(record=quoted), media=media
    )


# --- URL / URI parsing ------------------------------------------------------


def test_handle_from_post_url():
    assert handle_from_post_url(POST_URL) == "someone.bsky.social"
    assert handle_from_post_url(POST_URL + "/") == "someone.bsky.social"


def test_did_from_at_uri():
    assert did_from_at_uri(AT_URI) == DID


def test_cdn_image_url():
    assert cdn_image_url(DID, CID) == (
        f"https://cdn.bsky.app/img/feed_fullsize/plain/{DID}/{CID}@jpeg"
    )


# --- facets and embeds ------------------------------------------------------


def test_links_from_facets():
    facets = [make_link_facet("https://a.example"), make_link_facet("https://b.example")]
    assert links_from_facets(facets) == ["https://a.example", "https://b.example"]


def test_links_from_facets_handles_none():
    assert links_from_facets(None) == []


def test_links_from_external_embed():
    assert links_from_embed(make_external_embed("https://card.example")) == ["https://card.example"]


def test_links_from_embed_ignores_images():
    assert links_from_embed(make_images_embed()) == []


def test_image_refs_from_images_embed():
    assert image_refs_from_embed(make_images_embed("a chart", "")) == [(CID, "a chart"), (CID, "")]


def test_image_refs_unwraps_quote_post_media():
    embed = make_record_with_media(make_images_embed("x"))
    assert image_refs_from_embed(embed) == [(CID, "x")]


def test_image_refs_none_for_link_card_or_no_embed():
    assert image_refs_from_embed(make_external_embed("https://card.example")) == []
    assert image_refs_from_embed(None) == []


# --- post_from_bluesky_url with a fake client and CDN -----------------------


class FakeResponse:
    """Stand-in for requests.Response."""

    def __init__(self, content: bytes = b"", status_code: int = 200):
        self.content = content
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def fake_get_record(embed, facets=None):
    """Return a function that mimics pylabel.post_from_url."""
    record = models.AppBskyFeedPost.Record(
        text="hello", created_at="2026-11-01T00:00:00Z", embed=embed, facets=facets
    )
    response = models.AppBskyFeedPost.GetRecordResponse(uri=AT_URI, cid=CID, value=record)
    return lambda _client, _url: response


class FakeClient:
    """Answers profile lookups like client.app.bsky.actor.get_profile."""

    def __init__(self, handles=None):
        self.handles = handles or {}
        self.app = SimpleNamespace(bsky=SimpleNamespace(actor=SimpleNamespace(get_profile=self.get_profile)))

    def get_profile(self, params):
        if params["actor"] not in self.handles:
            raise RuntimeError("profile not found")
        return SimpleNamespace(handle=self.handles[params["actor"]])


def fake_cdn(responses):
    """Return a requests.get stand-in that serves FakeResponses in order."""
    queue = list(responses)
    return lambda url, timeout: queue.pop(0)


def test_post_from_bluesky_url_builds_post(monkeypatch):
    facets = [make_link_facet("https://news.example/story")]
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(make_images_embed(), facets))
    requested = []
    monkeypatch.setattr(
        loader.requests, "get", lambda url, timeout: requested.append(url) or FakeResponse(b"JPEG")
    )

    post = post_from_bluesky_url(FakeClient(), url=POST_URL)

    assert post.source_id == AT_URI
    assert post.source == SOURCE_REAL
    assert post.text == "hello"
    assert post.author_handle == "someone.bsky.social"
    assert post.images == [b"JPEG"]
    assert post.alt_texts == ["a chart"]
    assert post.links == ["https://news.example/story"]
    assert requested == [cdn_image_url(DID, CID)]


def test_alt_texts_align_with_images_including_empty_alt(monkeypatch):
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(make_images_embed("first", "", "third")))
    cdn = fake_cdn([FakeResponse(b"1"), FakeResponse(b"2"), FakeResponse(b"3")])
    monkeypatch.setattr(loader.requests, "get", cdn)

    post = post_from_bluesky_url(FakeClient(), url=POST_URL)

    assert post.images == [b"1", b"2", b"3"]
    assert post.alt_texts == ["first", "", "third"]


def test_failed_image_is_dropped_with_its_alt_text(monkeypatch):
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(make_images_embed("first", "second")))
    monkeypatch.setattr(loader.requests, "get", fake_cdn([FakeResponse(status_code=404), FakeResponse(b"2")]))

    post = post_from_bluesky_url(FakeClient(), url=POST_URL, source_id="real-001")

    assert post.source_id == "real-001"
    assert post.images == [b"2"]
    assert post.alt_texts == ["second"]


def test_post_from_did_url_resolves_handle(monkeypatch):
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(embed=None))
    did_url = f"https://bsky.app/profile/{DID}/post/3kxyz"

    post = post_from_bluesky_url(FakeClient({DID: "someone.bsky.social"}), url=did_url)

    assert post.author_handle == "someone.bsky.social"


def test_handle_from_did_url():
    assert handle_from_post_url(f"https://bsky.app/profile/{DID}/post/3kxyz") == DID


def test_resolve_author_handle_passes_handles_through():
    assert resolve_author_handle(FakeClient(), "someone.bsky.social") == "someone.bsky.social"


def test_resolve_author_handle_falls_back_to_did():
    assert resolve_author_handle(FakeClient(), DID) == DID


def test_post_rejects_misaligned_alt_texts():
    with pytest.raises(ValueError):
        Post(source_id="x", text="", source=SOURCE_REAL, images=[b"1", b"2"], alt_texts=["only one"])


# --- data.csv rows ----------------------------------------------------------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("claim at https://x.invalid/claim.", ["https://x.invalid/claim"]),
        ("visit moonvault-airdrop.invalid now", ["moonvault-airdrop.invalid"]),
        ("go to scam.example/airdrop?ref=1", ["scam.example/airdrop?ref=1"]),
        ("see www.coin.com and www.coin.com", ["www.coin.com"]),
        ("the U.S. economy, e.g. jobs", []),
        ("no links here", []),
    ],
)
def test_extract_links(text, expected):
    assert extract_links(text) == expected


def test_cell_treats_missing_and_nan_as_empty():
    assert cell({"a": " x "}, "a") == "x"
    assert cell({"a": math.nan}, "a") == ""
    assert cell({}, "a") == ""


def test_split_image_paths():
    assert split_image_paths("a.png; b.png;") == ["a.png", "b.png"]
    assert split_image_paths("") == []


def write_image(directory: Path, name: str, content: bytes) -> str:
    """Create an image file under directory and return its relative path."""
    (directory / "images").mkdir(exist_ok=True)
    (directory / "images" / name).write_bytes(content)
    return f"images/{name}"


def test_post_from_row_reads_text_images_and_links(tmp_path):
    first = write_image(tmp_path, "one.png", b"one")
    second = write_image(tmp_path, "two.png", b"two")
    row = {
        "id": "syn-001",
        "source": "synthetic",
        "text": "Send now: https://gift.invalid/claim",
        "image_path": f"{first};{second}",
    }

    post = post_from_row(row, base_dir=tmp_path)

    assert post.source_id == "syn-001"
    assert post.source == SOURCE_SYNTHETIC
    assert post.images == [b"one", b"two"]
    assert post.alt_texts == ["", ""]
    assert post.links == ["https://gift.invalid/claim"]
    assert post.url is None


def test_post_from_row_missing_image_raises(tmp_path):
    row = {"id": "syn-x", "source": "synthetic", "text": "t", "image_path": "nope.png"}
    with pytest.raises(FileNotFoundError):
        post_from_row(row, base_dir=tmp_path)


def test_load_post_real_row_requires_client():
    row = {"id": "real-001", "source": "real", "url": POST_URL}
    with pytest.raises(ValueError):
        load_post(None, row)


def test_load_post_dispatches_real_rows_by_url(monkeypatch):
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(embed=None))
    row = {"id": "real-001", "source": "real", "url": POST_URL, "text": ""}

    post = load_post(client=FakeClient(), row=row)

    assert post.source_id == "real-001"
    assert post.url == POST_URL
