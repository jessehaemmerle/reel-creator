"""Trend data sources."""

from __future__ import annotations

from .. import config
from .apify import ApifyProvider
from .base import ProviderError, TrendProvider, hashtags_for_topic
from .demo import DemoProvider
from .file_import import FileProvider
from .graph_api import GraphApiProvider

__all__ = ["ProviderError", "TrendProvider", "get_provider", "hashtags_for_topic", "provider_status"]


def get_provider(name: str = "auto", input_path: str | None = None, cfg: dict | None = None) -> TrendProvider:
    cfg = cfg or config.load_config()
    if input_path:
        return FileProvider(input_path)
    if name in ("", "auto", None):
        name = cfg.get("provider") or "auto"
    if name == "auto":
        # Prefer the source with the richest data (views, audio, duration).
        for candidate in (ApifyProvider(cfg), GraphApiProvider(cfg)):
            if candidate.available()[0]:
                return candidate
        return DemoProvider()
    if name == "apify":
        return ApifyProvider(cfg)
    if name == "graph":
        return GraphApiProvider(cfg)
    if name == "demo":
        return DemoProvider()
    if name == "file":
        raise ProviderError("Für den Datei-Import bitte eine Datei angeben (--input).")
    raise ProviderError(f"Unbekannte Datenquelle: {name}")


def provider_status(cfg: dict | None = None) -> list[dict]:
    cfg = cfg or config.load_config()
    out = []
    for provider in (ApifyProvider(cfg), GraphApiProvider(cfg), DemoProvider()):
        ok, reason = provider.available()
        out.append({"name": provider.name, "label": provider.label, "available": ok, "reason": reason})
    out.append({"name": "file", "label": FileProvider.label, "available": True, "reason": ""})
    return out
