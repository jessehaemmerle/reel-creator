"""Shared plumbing for trend providers: HTTP, hashtag handling, normalisation."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable

from ..models import Post

USER_AGENT = "reel-creator/0.1"

HASHTAG_RE = re.compile(r"#([\w\u00c0-\u024f]+)", re.UNICODE)


class ProviderError(RuntimeError):
    """A provider could not deliver data. The message is shown to the user."""


def clean_hashtag(tag: str) -> str:
    tag = tag.strip().lstrip("#").lower()
    return re.sub(r"[^\w\u00c0-\u024f]", "", tag, flags=re.UNICODE)


def extract_hashtags(caption: str) -> list[str]:
    seen: list[str] = []
    for tag in HASHTAG_RE.findall(caption or ""):
        tag = tag.lower()
        if tag not in seen:
            seen.append(tag)
    return seen


def hashtags_for_topic(topic: str, limit: int = 3) -> list[str]:
    """Derive hashtags to query from a free-text topic.

    "Kaffee Barista" -> kaffeebarista, kaffee, barista. The joined form comes
    first because it is the most specific; the list is capped because the
    official API only allows 30 distinct hashtags per week.
    """
    explicit = [clean_hashtag(t) for t in HASHTAG_RE.findall(topic)]
    words = [clean_hashtag(w) for w in re.split(r"[\s,;/]+", HASHTAG_RE.sub(" ", topic))]
    words = [w for w in words if len(w) >= 3]
    candidates = list(explicit)
    if len(words) > 1:
        candidates.append("".join(words))
    candidates.extend(words)
    out: list[str] = []
    for tag in candidates:
        if tag and tag not in out:
            out.append(tag)
    return out[:limit]


def http_json(
    url: str,
    *,
    method: str = "GET",
    params: dict | None = None,
    body: Any = None,
    headers: dict | None = None,
    timeout: float = 60,
) -> Any:
    """Small JSON-over-HTTP helper on top of urllib (keeps the app dependency-free).

    Raises ``ProviderError`` carrying the HTTP status and the decoded error
    payload (as ``.status`` / ``.payload``) so providers can explain it.
    """
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    data = None
    req_headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    req_headers.update(headers or {})
    request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            payload = {"raw": raw.decode("utf-8", "replace")[:500]}
        error = ProviderError(f"HTTP {exc.code}")
        error.status = exc.code  # type: ignore[attr-defined]
        error.payload = payload  # type: ignore[attr-defined]
        raise error from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        error = ProviderError(f"Netzwerkfehler: {reason}")
        error.status = 0  # type: ignore[attr-defined]
        error.payload = {}  # type: ignore[attr-defined]
        raise error from None
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ProviderError("Antwort war kein gültiges JSON.") from None


# --- normalisation ---------------------------------------------------------


def _first(item: dict, *keys: str) -> Any:
    for key in keys:
        cur: Any = item
        for part in key.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                cur = None
                break
        if cur not in (None, ""):
            return cur
    return None


def _to_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    # Scrapers report hidden like counts as -1.
    return number if number >= 0 else None


def _to_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def parse_timestamp(value: Any) -> str:
    """Return an ISO 8601 UTC timestamp, or "" if the value is unusable."""
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)):
        seconds = float(value)
        if seconds > 1e12:  # milliseconds
            seconds /= 1000
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat(timespec="seconds")
        except (OverflowError, OSError, ValueError):
            return ""
    text = str(value).strip()
    if text.isdigit():
        return parse_timestamp(int(text))
    # Graph API uses +0000 without a colon, others use Z.
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text.replace("Z", "+00:00"))
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def _media_type(item: dict, url: str) -> str:
    raw = str(_first(item, "media_type", "type", "mediaType") or "").lower()
    product = str(_first(item, "productType", "media_product_type", "product_type") or "").lower()
    if product in ("clips", "reels", "reel") or "/reel/" in url or raw in ("reel", "reels", "clips"):
        return "reel"
    if raw in ("video", "graphvideo"):
        return "video"
    if raw in ("carousel_album", "sidecar", "carousel", "graphsidecar", "album"):
        return "carousel"
    if raw in ("image", "photo", "graphimage"):
        return "image"
    return "unknown"


def normalize_item(item: dict, source_hashtag: str = "") -> Post | None:
    """Map one raw record to a ``Post``.

    Accepts our own format, the Instagram Graph API media shape and the
    field names used by the common Apify Instagram actors. Unknown shapes
    yield ``None`` instead of a half-empty post.
    """
    if not isinstance(item, dict):
        return None
    url = str(_first(item, "url", "permalink", "postUrl", "link") or "")
    short = _first(item, "shortCode", "shortcode", "code")
    if not url and short:
        url = f"https://www.instagram.com/p/{short}/"
    post_id = str(_first(item, "id", "pk", "shortCode", "shortcode") or url)
    caption_raw = _first(item, "caption", "text", "description")
    if isinstance(caption_raw, dict):
        caption_raw = caption_raw.get("text")
    caption = str(caption_raw or "")
    if not post_id or (not caption and not url):
        return None

    tags = item.get("hashtags")
    if isinstance(tags, str):
        tags = re.split(r"[\s,;]+", tags)
    hashtags = [clean_hashtag(str(t)) for t in tags] if isinstance(tags, list) else []
    hashtags = [t for t in hashtags if t] or extract_hashtags(caption)

    original = _first(item, "original_audio", "musicInfo.uses_original_audio", "music_info.uses_original_audio")
    if isinstance(original, str):
        original = original.strip().lower() in ("1", "true", "yes", "ja")
    return Post(
        id=post_id,
        url=url,
        caption=caption,
        hashtags=hashtags,
        likes=_to_int(_first(item, "likes", "like_count", "likesCount", "likes_count")),
        comments=_to_int(_first(item, "comments", "comments_count", "commentsCount")),
        views=_to_int(
            _first(item, "views", "videoPlayCount", "video_play_count", "playCount", "videoViewCount", "view_count")
        ),
        duration=_to_float(_first(item, "duration", "videoDuration", "video_duration")),
        timestamp=parse_timestamp(_first(item, "timestamp", "takenAt", "taken_at", "takenAtTimestamp", "created_at")),
        owner=str(_first(item, "ownerUsername", "username", "owner.username", "owner") or ""),
        media_type=_media_type(item, url),
        audio_title=str(_first(item, "audio_title", "musicInfo.song_name", "music_info.song_name") or ""),
        audio_artist=str(_first(item, "audio_artist", "musicInfo.artist_name", "music_info.artist_name") or ""),
        audio_id=str(_first(item, "audio_id", "musicInfo.audio_id", "music_info.audio_id") or ""),
        original_audio=original if isinstance(original, bool) else None,
        source_hashtag=str(item.get("source_hashtag") or source_hashtag or ""),
    )


def dedupe(posts: list[Post]) -> list[Post]:
    seen: set[str] = set()
    out: list[Post] = []
    for post in posts:
        key = post.url or post.id
        if key in seen:
            continue
        seen.add(key)
        out.append(post)
    return out


class TrendProvider:
    """Interface every provider implements."""

    name = "base"
    label = ""

    def available(self) -> tuple[bool, str]:
        """(usable right now?, reason if not)."""
        return True, ""

    def fetch(self, hashtags: list[str], limit: int, progress: Callable[[str], None] | None = None,
              topic: str = "") -> list[Post]:
        raise NotImplementedError
