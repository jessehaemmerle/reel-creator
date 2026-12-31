"""Import posts from a JSON or CSV file.

Works with exports from scraping tools (Apify dataset JSON/CSV and similar)
and with hand-collected lists. Column names are matched loosely.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Callable

from ..models import Post
from .base import ProviderError, TrendProvider, dedupe, normalize_item


def load_posts(path: str | Path) -> list[Post]:
    path = Path(path).expanduser()
    if not path.is_file():
        raise ProviderError(f"Datei nicht gefunden: {path}")
    try:
        if path.suffix.lower() == ".csv":
            with path.open(newline="", encoding="utf-8-sig") as fh:
                records = list(csv.DictReader(fh))
        else:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                # our own report file, or {"data": [...]} / {"items": [...]}
                data = data.get("posts") or data.get("data") or data.get("items") or []
            records = data
    except (OSError, ValueError, csv.Error) as exc:
        raise ProviderError(f"Datei konnte nicht gelesen werden: {exc}") from None
    if not isinstance(records, list):
        raise ProviderError("Datei enthält keine Liste von Beiträgen.")
    posts = [p for p in (normalize_item(r) for r in records) if p]
    if not posts:
        raise ProviderError(
            "Keine Beiträge erkannt. Erwartet werden Spalten/Felder wie url, caption, likes, comments, "
            "views, duration, timestamp."
        )
    return dedupe(posts)


class FileProvider(TrendProvider):
    name = "file"
    label = "Datei-Import (JSON/CSV)"

    def __init__(self, path: str | Path):
        self.path = path

    def fetch(self, hashtags: list[str], limit: int, progress: Callable[[str], None] | None = None,
              topic: str = "") -> list[Post]:
        posts = load_posts(self.path)
        return posts[:limit] if limit else posts
