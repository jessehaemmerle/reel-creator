"""Official Instagram Graph API (hashtag search).

Needs an Instagram Business/Creator account linked to a Facebook Page and an
app with the ``instagram_basic`` permission plus the "Instagram Public Content
Access" feature. Limits that shape this code:

* 30 distinct hashtags per account per rolling 7 days, so hashtag ids are
  cached on disk (they are static and global) and few hashtags are queried.
* Hashtag media expose likes and comments, but no view counts, no audio and
  no author. ``recent_media`` only covers the last 24 hours.
"""

from __future__ import annotations

import json
from typing import Callable

from .. import config
from ..models import Post
from .base import ProviderError, TrendProvider, dedupe, http_json, normalize_item

FIELDS = "id,caption,comments_count,like_count,media_type,permalink,timestamp"


class GraphApiProvider(TrendProvider):
    name = "graph"
    label = "Instagram Graph API (offiziell)"

    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or config.load_config()
        self.token = self.cfg.get("ig_access_token", "")
        self.user_id = str(self.cfg.get("ig_user_id", ""))
        self.base = f"https://graph.facebook.com/{self.cfg.get('graph_api_version', 'v27.0')}"

    def available(self) -> tuple[bool, str]:
        if not self.token or not self.user_id:
            return False, "IG_ACCESS_TOKEN und IG_USER_ID fehlen."
        return True, ""

    # -- helpers ----------------------------------------------------------

    def _get(self, path: str, **params) -> dict:
        params["access_token"] = self.token
        try:
            return http_json(f"{self.base}/{path}", params=params)
        except ProviderError as exc:
            raise ProviderError(self._explain(exc)) from None

    @staticmethod
    def _explain(exc: ProviderError) -> str:
        payload = getattr(exc, "payload", {}) or {}
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        code = error.get("code")
        message = error.get("error_user_msg") or error.get("message") or str(exc)
        if code == 190:
            hint = "Access-Token ungültig oder abgelaufen – bitte neuen Token erzeugen."
        elif code in (4, 17, 32, 613):
            hint = "Rate-Limit erreicht – später erneut versuchen."
        elif code == 10 or (isinstance(code, int) and 200 <= code <= 299):
            hint = ("Berechtigung fehlt – die App braucht 'instagram_basic' und das Feature "
                    "'Instagram Public Content Access'.")
        elif code == 18 or "30" in str(message) and "hashtag" in str(message).lower():
            hint = "Hashtag-Kontingent (30 verschiedene Hashtags pro 7 Tage) ist aufgebraucht."
        else:
            hint = ""
        return f"Instagram Graph API: {message}" + (f" ({hint})" if hint else "")

    def _cache_path(self):
        return config.data_home() / ".cache" / "hashtag_ids.json"

    def _hashtag_id(self, tag: str) -> str | None:
        path = self._cache_path()
        cache: dict = {}
        if path.is_file():
            try:
                cache = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                cache = {}
        if tag in cache:
            return cache[tag]
        data = self._get("ig_hashtag_search", user_id=self.user_id, q=tag).get("data") or []
        if not data:
            return None
        cache[tag] = data[0]["id"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cache, indent=2), encoding="utf-8")
        return cache[tag]

    def _media(self, hashtag_id: str, edge: str, limit: int, tag: str) -> list[Post]:
        posts: list[Post] = []
        after = None
        for _ in range(10):  # hard stop: never loop on a repeating cursor
            params = {"user_id": self.user_id, "fields": FIELDS, "limit": min(50, max(limit, 1))}
            if after:
                params["after"] = after
            page = self._get(f"{hashtag_id}/{edge}", **params)
            items = page.get("data") or []
            for item in items:
                post = normalize_item(item, tag)
                if post:
                    posts.append(post)
            next_after = (page.get("paging") or {}).get("cursors", {}).get("after")
            if len(posts) >= limit or not items or not next_after or not (page.get("paging") or {}).get("next"):
                break
            after = next_after
        return posts[:limit]

    # -- public -----------------------------------------------------------

    def fetch(self, hashtags: list[str], limit: int, progress: Callable[[str], None] | None = None,
              topic: str = "") -> list[Post]:
        ok, reason = self.available()
        if not ok:
            raise ProviderError(reason)
        say = progress or (lambda _msg: None)
        per_tag = max(10, limit // max(len(hashtags), 1))
        posts: list[Post] = []
        for tag in hashtags:
            say(f"#{tag}: Hashtag-ID abrufen …")
            hashtag_id = self._hashtag_id(tag)
            if not hashtag_id:
                say(f"#{tag}: nicht gefunden, übersprungen.")
                continue
            say(f"#{tag}: Top-Beiträge laden …")
            posts += self._media(hashtag_id, "top_media", per_tag, tag)
            say(f"#{tag}: aktuelle Beiträge (24 h) laden …")
            posts += self._media(hashtag_id, "recent_media", per_tag, tag)
        return dedupe(posts)
