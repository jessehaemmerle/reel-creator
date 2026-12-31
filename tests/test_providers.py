import json

import pytest

from reel_creator.providers import ProviderError, get_provider, hashtags_for_topic
from reel_creator.providers import apify as apify_mod
from reel_creator.providers import graph_api as graph_mod
from reel_creator.providers.base import normalize_item, parse_timestamp
from reel_creator.providers.file_import import load_posts


def test_hashtags_from_topic():
    assert hashtags_for_topic("Kaffee Barista") == ["kaffeebarista", "kaffee", "barista"]
    assert hashtags_for_topic("#LatteArt zu Hause")[0] == "latteart"
    assert hashtags_for_topic("Öl & Essig") == ["essig"]  # two-letter words are dropped


def test_normalize_graph_api_item():
    post = normalize_item({
        "id": "178", "caption": "3 Tipps für Latte Art #latteart #Kaffee", "comments_count": 12, "like_count": 340,
        "media_type": "VIDEO", "permalink": "https://www.instagram.com/reel/Cabc/",
        "timestamp": "2026-12-01T10:00:00+0000",
    })
    assert post.media_type == "reel"
    assert (post.likes, post.comments, post.views) == (340, 12, None)
    assert post.hashtags == ["latteart", "kaffee"]
    assert post.timestamp == "2026-12-01T10:00:00+00:00"


def test_normalize_apify_item_and_hidden_likes():
    post = normalize_item({
        "shortCode": "Cxyz", "caption": "POV", "likesCount": -1, "commentsCount": 4, "videoPlayCount": 9000,
        "videoDuration": 12.5, "timestamp": "2026-12-02T08:00:00.000Z", "ownerUsername": "someone",
        "productType": "clips", "hashtags": ["Reels", "#Kaffee"],
        "musicInfo": {"song_name": "Tune", "artist_name": "Band", "audio_id": "9", "uses_original_audio": False},
    })
    assert post.likes is None, "hidden like counts (-1) must not be read as zero"
    assert post.views == 9000 and post.duration == 12.5 and post.media_type == "reel"
    assert post.url == "https://www.instagram.com/p/Cxyz/"
    assert (post.audio_title, post.audio_artist, post.original_audio) == ("Tune", "Band", False)
    assert post.hashtags == ["reels", "kaffee"]


def test_normalize_rejects_garbage():
    assert normalize_item({"foo": "bar"}) is None
    assert normalize_item("text") is None


@pytest.mark.parametrize("value,expected", [
    (1767225600, "2026-01-01T00:00:00+00:00"), (1767225600000, "2026-01-01T00:00:00+00:00"),
    ("2026-01-01T00:00:00Z", "2026-01-01T00:00:00+00:00"), ("kaputt", ""), (None, ""),
])
def test_parse_timestamp(value, expected):
    assert parse_timestamp(value) == expected


def test_file_import_json_and_csv(tmp_path):
    data = [{"url": "https://www.instagram.com/reel/A/", "caption": "Hallo #x", "likes": 5, "comments": 1}]
    json_file = tmp_path / "posts.json"
    json_file.write_text(json.dumps({"items": data}))
    assert load_posts(json_file)[0].likes == 5
    csv_file = tmp_path / "posts.csv"
    csv_file.write_text("url,caption,likesCount,videoDuration\nhttps://www.instagram.com/reel/B/,Test,7,9.5\n")
    post = load_posts(csv_file)[0]
    assert post.likes == 7 and post.duration == 9.5
    empty = tmp_path / "empty.json"
    empty.write_text("[]")
    with pytest.raises(ProviderError):
        load_posts(empty)


def test_demo_is_deterministic_and_labelled():
    first = get_provider("demo").fetch(["kaffee"], 30, topic="Kaffee")
    second = get_provider("demo").fetch(["kaffee"], 30, topic="Kaffee")
    assert [p.id for p in first] == [p.id for p in second]
    assert all(p.id.startswith("demo-") for p in first)


def test_auto_falls_back_to_demo_without_credentials():
    assert get_provider("auto").name == "demo"
    assert get_provider("auto", cfg={"apify_token": "x"}).name == "apify"
    assert get_provider("auto", cfg={"ig_access_token": "x", "ig_user_id": "1"}).name == "graph"


def test_graph_api_paginates_and_caches_hashtag_ids(monkeypatch):
    calls = []

    def fake(url, params=None, **_kwargs):
        calls.append((url.rsplit("/", 1)[-1], dict(params)))
        if url.endswith("ig_hashtag_search"):
            return {"data": [{"id": "h1"}]}
        if params.get("after"):
            return {"data": [{"id": "2", "caption": "b", "permalink": "https://www.instagram.com/reel/2/"}]}
        return {"data": [{"id": "1", "caption": "a", "permalink": "https://www.instagram.com/reel/1/"}],
                "paging": {"cursors": {"after": "c1"}, "next": "https://graph.facebook.com/next"}}

    monkeypatch.setattr(graph_mod, "http_json", fake)
    provider = graph_mod.GraphApiProvider({"ig_access_token": "tok", "ig_user_id": "42"})
    posts = provider.fetch(["kaffee"], 20)
    assert {p.id for p in posts} == {"1", "2"}
    assert all(params["access_token"] == "tok" for _, params in calls)
    provider.fetch(["kaffee"], 20)
    assert sum(1 for name, _ in calls if name == "ig_hashtag_search") == 1, "hashtag ids count against a weekly quota"


def test_graph_api_error_is_explained(monkeypatch):
    def fake(*_args, **_kwargs):
        error = ProviderError("HTTP 400")
        error.status, error.payload = 400, {"error": {"message": "Invalid OAuth access token.", "code": 190}}
        raise error

    monkeypatch.setattr(graph_mod, "http_json", fake)
    with pytest.raises(ProviderError, match="abgelaufen"):
        graph_mod.GraphApiProvider({"ig_access_token": "t", "ig_user_id": "1"}).fetch(["x"], 10)


def test_apify_retries_with_posts_when_reels_mode_is_rejected(monkeypatch):
    bodies = []

    def fake(url, body=None, headers=None, **_kwargs):
        bodies.append(dict(body))
        assert headers["Authorization"] == "Bearer tok" and "tok" not in url
        if body["resultsType"] == "reels":
            error = ProviderError("HTTP 400")
            error.status, error.payload = 400, {"error": {"type": "invalid-input", "message": "bad"}}
            raise error
        return [{"shortCode": "A", "caption": "x", "likesCount": 3}]

    monkeypatch.setattr(apify_mod, "http_json", fake)
    posts = apify_mod.ApifyProvider({"apify_token": "tok"}).fetch(["kaffee"], 20)
    assert [b["resultsType"] for b in bodies] == ["reels", "posts"]
    assert posts[0].likes == 3
