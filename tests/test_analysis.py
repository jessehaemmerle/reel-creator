from datetime import datetime, timedelta, timezone

import pytest

from reel_creator.analysis import analyze, detect_format, engagement, extract_hook, hook_pattern
from reel_creator.models import Post

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)


def make(i, caption="Etwas über Kaffee", likes=100, comments=5, hours=48, **extra):
    return Post(id=str(i), url=f"https://www.instagram.com/reel/{i}/", caption=caption, likes=likes,
                comments=comments, timestamp=(NOW - timedelta(hours=hours)).isoformat(), media_type="reel", **extra)


@pytest.mark.parametrize("caption,expected", [
    ("3 Tipps für besseren Kaffee", "listicle"), ("5 Fehler, die jeder macht", "mistakes"),
    ("Vorher / Nachher: meine Küche", "before_after"), ("POV: Montagmorgen", "pov"),
    ("So geht Latte Art Schritt für Schritt", "tutorial"), ("Der größte Mythos über Kaffee", "myth"),
    ("Ein Tag als Barista", "day_in_life"), ("Die neue Mühle im Test", "review"),
    ("Storytime: mein erster Tag", "story"), ("Sonntag ☀️", "other"), ("", "other"),
])
def test_detect_format(caption, expected):
    assert detect_format(caption) == expected


def test_extract_hook_takes_first_sentence_and_keeps_abbreviations():
    assert extract_hook("Lohnt sich das wirklich? Meine Meinung dazu.") == "Lohnt sich das wirklich?"
    assert extract_hook("Diese 3 Fehler macht jeder 🚫 Nr. 2 war teuer.\nMehr unten") == \
        "Diese 3 Fehler macht jeder 🚫 Nr. 2 war teuer."
    assert extract_hook("Kurz #a #b") == "Kurz"
    assert extract_hook("") == ""


def test_hook_patterns():
    assert hook_pattern("3 Dinge über Kaffee")[0] == "number"
    assert hook_pattern("Hör auf damit")[0] == "negative"
    assert hook_pattern("Warum schmeckt das so?")[0] == "question"
    assert hook_pattern("POV: Montag")[0] == "pov"
    assert hook_pattern("Schöner Tag")[0] == "statement"


def test_hidden_likes_are_unknown_not_zero():
    assert engagement(Post(id="1", likes=None, comments=10)) is None
    assert engagement(Post(id="1", likes=10, comments=5)) == 20


def test_one_viral_post_does_not_make_a_trend():
    posts = [make(i) for i in range(30)]
    posts += [make(100 + i, "3 Tipps für Kaffee", likes=200) for i in range(10)]  # solid: 10 posts at 2x
    posts.append(make(999, "Der größte Mythos über Kaffee", likes=50_000))  # one outlier at 500x
    report = analyze(posts, "Kaffee", ["kaffee"], "test", now=NOW)
    by_key = {f["key"]: f for f in report.formats}
    assert by_key["myth"]["lift"] > 100 and by_key["myth"]["confidence"] == "niedrig"
    assert by_key["myth"]["lift_adjusted"] < by_key["myth"]["lift"] / 20, "a single post must be shrunk hard"
    assert by_key["listicle"]["confidence"] == "hoch"
    assert 1.4 < by_key["listicle"]["lift_adjusted"] <= 2.0


def test_recent_strong_posts_rank_first_but_weak_ones_do_not():
    posts = [make(i, likes=100, hours=24 * 10) for i in range(20)]
    posts.append(make("old", "Alt aber groß", likes=3000, hours=24 * 20))
    posts.append(make("new", "Neu und stark", likes=1500, hours=30))
    posts.append(make("weak", "Neu und schwach", likes=20, hours=5))
    report = analyze(posts, "Kaffee", ["kaffee"], "test", now=NOW)
    order = [p["hook"] for p in report.top_posts]
    assert order[0] == "Neu und stark" and order[1] == "Alt aber groß"
    assert "Neu und schwach" not in order[:3], "below-median posts are not 'strong right now'"


def test_missing_data_produces_warnings_instead_of_errors():
    posts = [Post(id=str(i), caption="Hallo", likes=None if i % 2 else 10) for i in range(6)]
    report = analyze(posts, "x", ["x"], "test", now=NOW)
    text = " ".join(report.warnings)
    assert "Kleine Stichprobe" in text and "verborgen" in text and "Aufrufzahlen" in text
    assert report.durations["recommended"]["min"] == 15
    assert report.timing == {}


def test_related_hashtags_exclude_queried_and_flag_generic():
    posts = [make(i, hashtags=["kaffee", "barista", "reels"]) for i in range(10)]
    report = analyze(posts, "Kaffee", ["kaffee"], "test", now=NOW)
    tags = {t["tag"]: t for t in report.related_hashtags}
    assert "kaffee" not in tags and tags["reels"]["generic"] and not tags["barista"]["generic"]
