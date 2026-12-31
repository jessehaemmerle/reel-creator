"""Run a research job end to end and keep its results on disk."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Callable

from . import config
from .analysis import analyze
from .models import ReelIdea, TrendReport
from .providers import ProviderError, get_provider, hashtags_for_topic
from .providers.base import clean_hashtag

Progress = Callable[[str], None]


def run_research(topic: str, hashtags: list[str] | None = None, provider: str = "auto", limit: int = 60,
                 input_path: str | None = None, progress: Progress | None = None) -> tuple[TrendReport, Path]:
    say = progress or (lambda _msg: None)
    topic = topic.strip()
    tags = [t for t in (clean_hashtag(h) for h in (hashtags or [])) if t] or hashtags_for_topic(topic)
    if not tags and not input_path:
        raise ProviderError("Bitte ein Thema oder mindestens einen Hashtag angeben.")
    source = get_provider(provider, input_path)
    say(f"Datenquelle: {source.label}")
    posts = source.fetch(tags, limit, progress=say, topic=topic)
    if not posts:
        raise ProviderError("Die Datenquelle hat keine Beiträge geliefert.")

    notes: list[str] = []
    if source.name == "demo":
        notes.append("DEMO-DATEN: Diese Beiträge sind erfunden und dienen nur zum Ausprobieren. Für echte Trends "
                     "eine Datenquelle einrichten (siehe „reel-creator doctor“).")
    # Reels behave differently from photos; mixing them would blur every comparison.
    reels = [p for p in posts if p.media_type in ("reel", "video")]
    if len(reels) >= max(15, int(0.4 * len(posts))) and len(reels) < len(posts):
        notes.append(f"{len(posts) - len(reels)} Foto-/Karussell-Beiträge wurden ausgeklammert; "
                     "ausgewertet werden nur Videos.")
        posts = reels
    elif len(reels) < len(posts):
        notes.append("Die Daten enthalten auch Fotos und Karussells (zu wenige Videos für eine reine "
                     "Video-Auswertung).")

    say(f"{len(posts)} Beiträge werden ausgewertet …")
    report = analyze(posts, topic or tags[0], tags, source.name)
    report.warnings = notes + report.warnings
    path = save_report(report)
    return report, path


def report_id(report: TrendReport) -> str:
    stamp = report.fetched_at[:19].replace(":", "").replace("-", "").replace("T", "-")
    return f"{stamp}-{config.slugify(report.topic, 'thema')}"


def save_report(report: TrendReport) -> Path:
    folder = config.research_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{report_id(report)}.json"
    path.write_text(json.dumps(report.to_dict(), indent=1, ensure_ascii=False), encoding="utf-8")
    return path


def _resolve(folder: Path, ref: str | Path | None) -> Path:
    """A file path, a stored id, or nothing (= the most recent file)."""
    if ref:
        path = Path(ref).expanduser()
        if path.is_file():
            return path
        candidate = folder / (Path(str(ref)).name.removesuffix(".json") + ".json")
        if candidate.is_file():
            return candidate
        raise FileNotFoundError(f"Nicht gefunden: {ref}")
    files = sorted(folder.glob("*.json")) if folder.is_dir() else []
    if not files:
        raise FileNotFoundError("Noch keine Recherche vorhanden – zuerst „reel-creator research <Thema>“ ausführen.")
    return files[-1]


def load_report(ref: str | Path | None = None) -> tuple[TrendReport, Path]:
    path = _resolve(config.research_dir(), ref)
    return TrendReport.from_dict(json.loads(path.read_text(encoding="utf-8"))), path


def list_reports() -> list[dict]:
    folder = config.research_dir()
    out = []
    for path in sorted(folder.glob("*.json"), reverse=True) if folder.is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"id": path.stem, "topic": data.get("topic", ""), "provider": data.get("provider", ""),
                    "fetched_at": data.get("fetched_at", ""), "post_count": data.get("post_count", 0),
                    "hashtags": data.get("hashtags", []), "has_ideas": (config.ideas_dir() / path.name).is_file()})
    return out


def save_ideas(ref: str, ideas: list[ReelIdea], note: str = "") -> Path:
    folder = config.ideas_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{ref}.json"
    payload = {"report": ref, "created": datetime.now().isoformat(timespec="seconds"), "note": note,
               "ideas": [idea.to_dict() for idea in ideas]}
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    return path


def load_ideas(ref: str | Path | None = None) -> tuple[list[ReelIdea], dict, Path]:
    try:
        path = _resolve(config.ideas_dir(), ref)
    except FileNotFoundError:
        raise FileNotFoundError("Noch keine Ideen vorhanden – zuerst „reel-creator ideas“ ausführen.") from None
    data = json.loads(path.read_text(encoding="utf-8"))
    return [ReelIdea.from_dict(item) for item in data.get("ideas", [])], data, path
