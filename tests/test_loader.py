"""Offline tests for labeler.loader (no network: Bluesky calls are faked)."""

import math
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from atproto import models
from atproto_client.models.blob_ref import BlobRef, IpldLink

from labeler import loader
from labeler.loader import (
    SOURCE_REAL,
    SOURCE_SYNTHETIC,
    BlobImage,
    Post,
    cdn_image_url,
    cell,
    content_from_embed,
    did_from_at_uri,
    extract_links,
    handle_from_post_url,
    links_from_facets,
    load_post,
    post_from_bluesky_url,
    post_from_row,
    quoted_post_uri,
    resolve_author_handle,
    split_image_paths,
)

DID = "did:plc:abc123"
QUOTED_DID = "did:plc:quoted999"
AT_URI = f"at://{DID}/app.bsky.feed.post/3kxyz"
QUOTED_URI = f"at://{QUOTED_DID}/app.bsky.feed.post/3kqqq"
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


def make_link_card(uri: str, with_thumb: bool = False) -> models.AppBskyEmbedExternal.Main:
    """A link-card embed, optionally with a thumbnail image."""
    card = models.AppBskyEmbedExternal.External(
        uri=uri, title="Card title", description="", thumb=make_blob() if with_thumb else None
    )
    return models.AppBskyEmbedExternal.Main(external=card)


def make_video_embed(alt: str = "") -> models.AppBskyEmbedVideo.Main:
    """A video embed."""
    video = BlobRef(mime_type="video/mp4", size=1000, ref=IpldLink(link=CID))
    return models.AppBskyEmbedVideo.Main(video=video, alt=alt or None)


def make_quote(uri: str = QUOTED_URI) -> models.AppBskyEmbedRecord.Main:
    """A plain quote-post embed."""
    return models.AppBskyEmbedRecord.Main(record=models.ComAtprotoRepoStrongRef.Main(uri=uri, cid=CID))


def make_quote_with_media(media, uri: str = QUOTED_URI) -> models.AppBskyEmbedRecordWithMedia.Main:
    """A quote post that also carries its own media."""
    return models.AppBskyEmbedRecordWithMedia.Main(record=make_quote(uri), media=media)


def make_link_facet(uri: str) -> models.AppBskyRichtextFacet.Main:
    """A rich-text facet that marks a link."""
    return models.AppBskyRichtextFacet.Main(
        index=models.AppBskyRichtextFacet.ByteSlice(byte_start=0, byte_end=5),
        features=[models.AppBskyRichtextFacet.Link(uri=uri)],
    )


def make_record(text: str = "hello", embed=None, facets=None) -> models.AppBskyFeedPost.Record:
    """A post record."""
    return models.AppBskyFeedPost.Record(
        text=text, created_at="2026-11-01T00:00:00Z", embed=embed, facets=facets
    )


def fake_get_record(embed, facets=None):
    """Return a function that mimics pylabel.post_from_url."""
    response = models.AppBskyFeedPost.GetRecordResponse(
        uri=AT_URI, cid=CID, value=make_record(embed=embed, facets=facets)
    )
    return lambda _client, _url: response


class FakeClient:
    """Answers profile lookups and quoted-post fetches like an atproto Client."""

    def __init__(self, handles=None, posts=None):
        self.handles = handles or {}
        self.posts = posts or {}  # at:// URI -> Record
        actor = SimpleNamespace(get_profile=self.get_profile)
        self.app = SimpleNamespace(bsky=SimpleNamespace(actor=actor))

    def get_profile(self, params):
        if params["actor"] not in self.handles:
            raise RuntimeError("profile not found")
        return SimpleNamespace(handle=self.handles[params["actor"]])

    def get_post(self, rkey, repo):
        uri = f"at://{repo}/app.bsky.feed.post/{rkey}"
        if uri not in self.posts:
            raise RuntimeError("post not found")
        return SimpleNamespace(value=self.posts[uri])


class FakeResponse:
    """Stand-in for requests.Response."""

    def __init__(self, content: bytes = b"", status_code: int = 200):
        self.content = content
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")


def fake_cdn(responses, requested=None):
    """Return a requests.get stand-in serving FakeResponses in order, recording URLs."""
    queue = list(responses)

    def get(url, timeout):
        if requested is not None:
            requested.append(url)
        return queue.pop(0)

    return get


# --- URL / URI parsing ------------------------------------------------------


def test_handle_from_post_url():
    assert handle_from_post_url(POST_URL) == "someone.bsky.social"
    assert handle_from_post_url(POST_URL + "/") == "someone.bsky.social"


def test_handle_from_did_url():
    assert handle_from_post_url(f"https://bsky.app/profile/{DID}/post/3kxyz") == DID


def test_did_from_at_uri():
    assert did_from_at_uri(AT_URI) == DID


def test_cdn_image_url():
    assert cdn_image_url(DID, CID) == (
        f"https://cdn.bsky.app/img/feed_fullsize/plain/{DID}/{CID}@jpeg"
    )


def test_resolve_author_handle_passes_handles_through():
    assert resolve_author_handle(FakeClient(), "someone.bsky.social") == "someone.bsky.social"


def test_resolve_author_handle_falls_back_to_did():
    assert resolve_author_handle(FakeClient(), DID) == DID


# --- facets and embeds ------------------------------------------------------


def test_links_from_facets():
    facets = [make_link_facet("https://a.example"), make_link_facet("https://b.example")]
    assert links_from_facets(facets) == ["https://a.example", "https://b.example"]


def test_links_from_facets_handles_none():
    assert links_from_facets(None) == []


def test_content_from_images_embed():
    content = content_from_embed(make_images_embed("a chart", ""), DID)
    assert content.images == [BlobImage(DID, CID, "a chart"), BlobImage(DID, CID, "")]
    assert not content.has_video


def test_content_from_link_card_with_thumbnail():
    content = content_from_embed(make_link_card("https://card.example", with_thumb=True), DID)
    assert content.images == [BlobImage(DID, CID, "")]
    assert content.links == ["https://card.example"]
    assert content.texts == ["Card title"]  # empty description is dropped


def test_content_from_link_card_without_thumbnail():
    assert content_from_embed(make_link_card("https://card.example"), DID).images == []


def test_content_from_video_embed():
    content = content_from_embed(make_video_embed(alt="a speech"), DID)
    assert content.has_video
    assert content.images == []
    assert content.texts == ["a speech"]


def test_content_unwraps_quote_post_media():
    content = content_from_embed(make_quote_with_media(make_images_embed("x")), DID)
    assert content.images == [BlobImage(DID, CID, "x")]


def test_content_from_no_embed_or_plain_quote():
    assert content_from_embed(None, DID).images == []
    assert content_from_embed(make_quote(), DID).images == []


def test_quoted_post_uri():
    assert quoted_post_uri(make_quote()) == QUOTED_URI
    assert quoted_post_uri(make_quote_with_media(make_images_embed())) == QUOTED_URI
    assert quoted_post_uri(make_images_embed()) is None
    assert quoted_post_uri(None) is None


def test_quoted_post_uri_ignores_non_post_records():
    feed_uri = f"at://{DID}/app.bsky.feed.generator/hot"
    assert quoted_post_uri(make_quote(feed_uri)) is None


# --- post_from_bluesky_url with a fake client and CDN -----------------------


def test_post_from_bluesky_url_builds_post(monkeypatch):
    facets = [make_link_facet("https://news.example/story")]
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(make_images_embed(), facets))
    requested = []
    monkeypatch.setattr(loader.requests, "get", fake_cdn([FakeResponse(b"JPEG")], requested))

    post = post_from_bluesky_url(FakeClient(), url=POST_URL)

    assert post.source_id == AT_URI
    assert post.source == SOURCE_REAL
    assert post.text == "hello"
    assert post.author_handle == "someone.bsky.social"
    assert post.images == [b"JPEG"]
    assert post.alt_texts == ["a chart"]
    assert post.links == ["https://news.example/story"]
    assert not post.has_video
    assert requested == [cdn_image_url(DID, CID)]


def test_alt_texts_align_with_images_including_empty_alt(monkeypatch):
    embed = make_images_embed("first", "", "third")
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(embed))
    cdn = fake_cdn([FakeResponse(b"1"), FakeResponse(b"2"), FakeResponse(b"3")])
    monkeypatch.setattr(loader.requests, "get", cdn)

    post = post_from_bluesky_url(FakeClient(), url=POST_URL)

    assert post.images == [b"1", b"2", b"3"]
    assert post.alt_texts == ["first", "", "third"]


def test_failed_image_is_dropped_with_its_alt_text(monkeypatch):
    embed = make_images_embed("first", "second")
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(embed))
    cdn = fake_cdn([FakeResponse(status_code=404), FakeResponse(b"2")])
    monkeypatch.setattr(loader.requests, "get", cdn)

    post = post_from_bluesky_url(FakeClient(), url=POST_URL, source_id="real-001")

    assert post.source_id == "real-001"
    assert post.images == [b"2"]
    assert post.alt_texts == ["second"]


def test_link_card_thumbnail_counts_as_image(monkeypatch):
    embed = make_link_card("https://scam.invalid", with_thumb=True)
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(embed))
    monkeypatch.setattr(loader.requests, "get", fake_cdn([FakeResponse(b"THUMB")]))

    post = post_from_bluesky_url(FakeClient(), url=POST_URL)

    assert post.images == [b"THUMB"]
    assert post.alt_texts == [""]
    assert post.embedded_texts == ["Card title"]
    assert post.links == ["https://scam.invalid"]


def test_quoted_post_images_and_text_are_included(monkeypatch):
    quoted = make_record(text="quoted scam text", embed=make_images_embed("quoted alt"))
    client = FakeClient(posts={QUOTED_URI: quoted})
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(make_quote()))
    requested = []
    monkeypatch.setattr(loader.requests, "get", fake_cdn([FakeResponse(b"Q")], requested))

    post = post_from_bluesky_url(client, url=POST_URL)

    assert post.images == [b"Q"]
    assert post.alt_texts == ["quoted alt"]
    assert post.embedded_texts == ["quoted scam text"]
    assert requested == [cdn_image_url(QUOTED_DID, CID)]  # blob lives in the quoted author's repo


def test_attached_images_come_before_quoted_images(monkeypatch):
    quoted = make_record(embed=make_images_embed("quoted"))
    client = FakeClient(posts={QUOTED_URI: quoted})
    embed = make_quote_with_media(make_images_embed("own"))
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(embed))
    monkeypatch.setattr(loader.requests, "get", fake_cdn([FakeResponse(b"A"), FakeResponse(b"B")]))

    post = post_from_bluesky_url(client, url=POST_URL)

    assert post.alt_texts == ["own", "quoted"]


def test_images_capped_at_max(monkeypatch):
    quoted = make_record(embed=make_images_embed("q1", "q2"))
    client = FakeClient(posts={QUOTED_URI: quoted})
    embed = make_quote_with_media(make_images_embed("a1", "a2", "a3", "a4"))
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(embed))
    monkeypatch.setattr(loader.requests, "get", lambda url, timeout: FakeResponse(b"x"))

    post = post_from_bluesky_url(client, url=POST_URL)

    assert post.alt_texts == ["a1", "a2", "a3", "a4"]


def test_missing_quoted_post_is_skipped(monkeypatch):
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(make_quote()))
    post = post_from_bluesky_url(FakeClient(), url=POST_URL)
    assert post.images == [] and post.embedded_texts == []


def test_video_only_post(monkeypatch):
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(make_video_embed()))
    post = post_from_bluesky_url(FakeClient(), url=POST_URL)
    assert post.has_video and post.images == []


def test_post_from_did_url_resolves_handle(monkeypatch):
    monkeypatch.setattr(loader, "post_from_url", fake_get_record(embed=None))
    did_url = f"https://bsky.app/profile/{DID}/post/3kxyz"

    post = post_from_bluesky_url(FakeClient({DID: "someone.bsky.social"}), url=did_url)

    assert post.author_handle == "someone.bsky.social"


# --- Post invariants --------------------------------------------------------


def test_post_rejects_misaligned_alt_texts():
    with pytest.raises(ValueError):
        Post(source_id="x", text="", source=SOURCE_REAL, images=[b"1", b"2"], alt_texts=["only one"])


def test_all_text_joins_body_alt_and_embedded_text():
    post = Post(
        source_id="x", text="body", source=SOURCE_REAL,
        images=[b"1", b"2"], alt_texts=["alt", ""], embedded_texts=["card"],
    )
    assert post.all_text() == "body\nalt\ncard"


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
