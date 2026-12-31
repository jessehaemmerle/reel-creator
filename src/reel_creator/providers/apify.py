"""Apify hashtag scraper (third-party, pay per result).

Delivers what the official API lacks: play counts, reel duration, audio and
author. The actor's exact schema is not under our control, so the input is
kept minimal and every output field is read defensively (see
``base.normalize_item``).
"""

from __future__ import annotations

from typing import Callable

from .. import config
from ..models import Post
from .base import ProviderError, TrendProvider, dedupe, http_json, normalize_item


class ApifyProvider(TrendProvider):
    name = "apify"
    label = "Apify Instagram Hashtag Scraper"

    def __init__(self, cfg: dict | None = None):
        self.cfg = cfg or config.load_config()
        self.token = self.cfg.get("apify_token", "")
        self.actor = self.cfg.get("apify_actor", "apify~instagram-hashtag-scraper")

    def available(self) -> tuple[bool, str]:
        if not self.token:
            return False, "APIFY_TOKEN fehlt."
        return True, ""

    def _run(self, payload: dict) -> list:
        url = f"https://api.apify.com/v2/acts/{self.actor}/run-sync-get-dataset-items"
        return http_json(
            url,
            method="POST",
            body=payload,
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=330,  # synchronous runs are cut off by Apify after 300 s
        )

    @staticmethod
    def _explain(exc: ProviderError) -> str:
        status = getattr(exc, "status", 0)
        payload = getattr(exc, "payload", {}) or {}
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        message = error.get("message") or str(exc)
        if status == 401:
            return "Apify: Token ungültig."
        if status == 402:
            return "Apify: Guthaben aufgebraucht."
        if status == 408:
            return "Apify: Lauf dauerte länger als 300 s – bitte weniger Hashtags oder ein kleineres Limit wählen."
        if status == 429:
            return "Apify: Rate-Limit erreicht – später erneut versuchen."
        return f"Apify: {message}"

    def fetch(self, hashtags: list[str], limit: int, progress: Callable[[str], None] | None = None,
              topic: str = "") -> list[Post]:
        ok, reason = self.available()
        if not ok:
            raise ProviderError(reason)
        say = progress or (lambda _msg: None)
        per_tag = max(5, limit // max(len(hashtags), 1))
        payload = {"hashtags": hashtags, "resultsType": "reels", "resultsLimit": per_tag}
        say(f"Apify-Lauf für {', '.join('#' + t for t in hashtags)} (kann 1–3 Minuten dauern) …")
        try:
            items = self._run(payload)
        except ProviderError as exc:
            if getattr(exc, "status", 0) != 400:
                raise ProviderError(self._explain(exc)) from None
            # The actor rejected the input; "posts" is the documented baseline.
            say("Reels-Modus abgelehnt, versuche Beiträge …")
            payload["resultsType"] = "posts"
            try:
                items = self._run(payload)
            except ProviderError as exc2:
                raise ProviderError(self._explain(exc2)) from None
        if not isinstance(items, list):
            raise ProviderError("Apify: unerwartete Antwort (keine Liste).")
        posts = [p for p in (normalize_item(item) for item in items) if p]
        return dedupe(posts)
