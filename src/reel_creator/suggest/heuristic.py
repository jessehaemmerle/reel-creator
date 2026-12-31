"""Rule-based idea generator: works offline, no API key needed.

It ranks the format library against the trend report and instantiates the
best-fitting formats as concrete shotlists. Every idea carries the numbers
it is based on, so the creator can judge how solid the suggestion is.
"""

from __future__ import annotations

from ..config import slugify
from ..models import ReelIdea, Shot, TrendReport
from .formats import FALLBACK_ORDER, FORMATS, Beat, ReelFormat

MIN_SHOT = 1.5
MIN_EVIDENCE = 5  # posts a format needs before its numbers rank an idea first


def _num(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "–"
    text = f"{value:.{digits}f}".rstrip("0").rstrip(".") if digits else f"{value:.0f}"
    return text.replace(".", ",")


def _round_half(value: float) -> float:
    return max(MIN_SHOT, round(value * 2) / 2)


def target_duration(fmt: ReelFormat, stats: dict | None, report: TrendReport) -> float:
    """Length to aim for: what works for this format in the data, else for the topic, else the default."""
    value = None
    if stats and stats.get("median_duration") and stats.get("count", 0) >= 3:
        value = stats["median_duration"]
    elif report.durations.get("count"):
        rec = report.durations.get("recommended") or {}
        if rec.get("min") is not None and rec.get("max") is not None:
            value = (rec["min"] + min(rec["max"], 90)) / 2
    if value is None:
        value = fmt.default_duration
    return float(min(max(value, fmt.min_duration), fmt.max_duration))


def item_count(fmt: ReelFormat, duration: float) -> int:
    """How many list items / steps fit: the smaller count for short cuts, the larger for long ones."""
    midpoint = (fmt.min_duration + fmt.max_duration) / 2
    return fmt.items[0] if duration <= midpoint else fmt.items[1]


def build_shots(fmt: ReelFormat, topic: str, hook: str, duration: float) -> list[Shot]:
    n = item_count(fmt, duration)

    # Expand runs of repeat-beats once per item: [problem, value] x 3.
    expanded: list[tuple[Beat, int]] = []
    i = 0
    beats = fmt.beats
    while i < len(beats):
        if beats[i].repeat:
            j = i
            while j < len(beats) and beats[j].repeat:
                j += 1
            for item in range(1, n + 1):
                expanded.extend((beat, item) for beat in beats[i:j])
            i = j
        else:
            expanded.append((beats[i], 0))
            i += 1

    total_weight = sum(beat.weight for beat, _ in expanded)
    values = {"topic": topic, "hook": hook, "n": n}
    shots = []
    for index, (beat, item) in enumerate(expanded, start=1):
        fill = dict(values, i=item)
        shots.append(Shot(
            index=index, role=beat.role, duration=_round_half(duration * beat.weight / total_weight),
            framing=beat.framing, description=beat.description.format(**fill),
            on_screen_text=beat.text.format(**fill), voiceover=beat.voiceover.format(**fill), tip=beat.tip,
        ))
    return shots


def pick_hashtags(report: TrendReport, limit: int | None = None) -> list[str]:
    """Queried tags, then the niche tags that co-occur with strong posts, then a little reach."""
    median = report.summary.get("median_hashtags") or 8
    limit = limit or int(min(max(median, 5), 12))
    tags = list(report.hashtags)
    niche = sorted((t for t in report.related_hashtags if not t["generic"]),
                   key=lambda t: ((t["lift_adjusted"] or 1) * min(t["count"], 10)), reverse=True)
    generic = [t for t in report.related_hashtags if t["generic"]]
    for tag in niche:
        if len(tags) >= limit - min(2, len(generic)):
            break
        if tag["tag"] not in tags:
            tags.append(tag["tag"])
    for tag in generic[:2]:
        if len(tags) < limit and tag["tag"] not in tags:
            tags.append(tag["tag"])
    return tags[:limit]


def pick_audio(report: TrendReport) -> str:
    if report.audio and report.audio[0]["count"] >= 3:
        top = report.audio[0]
        name = " – ".join(x for x in (top["title"], top["artist"]) if x)
        return (f"Trend-Sound „{name}“ (in {top['count']} von {report.post_count} Beiträgen). "
                "In der Instagram-App beim Veröffentlichen auswählen.")
    share = report.summary.get("original_audio_share")
    if share is not None and share >= 0.5:
        return (f"Originalton oder eigenes Voiceover ({_num(share * 100, 0)} % der Beiträge nutzen Originalton); "
                "optional leise Musik darunter.")
    return "Aktuellen Trend-Sound in der Instagram-App wählen (Reels-Tab → Audio), Musik beim Veröffentlichen hinzufügen."


def _hook_order(report: TrendReport) -> list[str]:
    solid = [h for h in report.hook_patterns if h["count"] >= 3 and (h["lift_adjusted"] or 0) >= 1.0]
    solid.sort(key=lambda h: h["lift_adjusted"], reverse=True)
    return [h["key"] for h in solid]


def _why(fmt: ReelFormat, stats: dict | None, hook_stats: dict | None, duration: float, report: TrendReport) -> str:
    parts = []
    n = report.post_count
    if stats and stats.get("count"):
        line = f"Format „{fmt.name}“: {stats['count']} von {n} Beiträgen ({_num(stats['share'] * 100, 0)} %)"
        if stats.get("lift") is not None:
            line += f", {_num(stats['lift'])}× die mittleren Interaktionen (Sicherheit: {stats['confidence']})"
        parts.append(line + ".")
    else:
        parts.append(f"Format „{fmt.name}“ kommt in den {n} analysierten Beiträgen kaum vor – "
                     "Vorschlag aus bewährten Reel-Strukturen, nicht aus den Daten.")
    if hook_stats:
        parts.append(f"Hook-Muster „{hook_stats['name']}“: {_num(hook_stats['lift'])}× bei "
                     f"{hook_stats['count']} Beiträgen.")
    rec = report.durations.get("recommended", {})
    if stats and stats.get("median_duration") and stats.get("count", 0) >= 3:
        parts.append(f"Länge {_num(duration, 0)} s – so lang sind die Beiträge dieses Formats im Mittel "
                     f"({_num(stats['median_duration'], 0)} s).")
    elif rec.get("label"):
        parts.append(f"Länge {_num(duration, 0)} s (im Thema bewährt: {rec['label']}).")
    parts.append(fmt.works_because)
    return " ".join(parts)


def _caption(hook: str, fmt: ReelFormat, report: TrendReport, hashtags: list[str]) -> str:
    cta = "Speicher dir das Reel für später 📌"
    lift = report.summary.get("cta_lift")
    if lift is not None and lift < 0.95:
        cta = "Was ist deine Erfahrung? Schreib es in die Kommentare 👇"
    return (f"{hook}\n\n[2–3 Sätze: Was nimmt man aus dem Reel mit? Der wichtigste Punkt zuerst.]\n\n{cta}\n.\n"
            + " ".join("#" + t for t in hashtags))


def generate_ideas(report: TrendReport, count: int = 5) -> list[ReelIdea]:
    topic = report.topic.strip() or (report.hashtags[0] if report.hashtags else "dein Thema")
    stats_by_key = {f["key"]: f for f in report.formats}
    hook_stats = {h["key"]: h for h in report.hook_patterns}
    hook_order = _hook_order(report)

    scored: list[tuple[float, ReelFormat, dict | None]] = []
    for key in FALLBACK_ORDER:
        fmt = FORMATS[key]
        stats = stats_by_key.get(key)
        if stats and stats.get("lift_adjusted"):
            raw = stats["lift_adjusted"] * (0.5 + stats["share"])
            if stats["count"] < MIN_EVIDENCE:
                # A format seen in a handful of posts may rest on one viral outlier: do not lead with it.
                raw *= 0.6
        else:
            raw = 0.5 * fmt.prior  # no evidence: neutral lift, no share
            stats = stats if stats and stats.get("count") else None
        scored.append((raw, fmt, stats))
    scored.sort(key=lambda item: item[0], reverse=True)
    best = scored[0][0] or 1.0

    hashtags = pick_hashtags(report)
    audio = pick_audio(report)
    ideas: list[ReelIdea] = []
    for rank, (raw, fmt, stats) in enumerate(scored[:max(count, 1)]):
        # Rotate through the strongest hook patterns so the ideas do not all open the same way.
        candidates = [k for k in hook_order if k in fmt.hooks] or list(fmt.hooks)
        pattern = candidates[rank % min(len(candidates), 3)]
        duration = target_duration(fmt, stats, report)
        n = item_count(fmt, duration)
        hook = fmt.hooks[pattern].format(topic=topic, n=n)
        shots = build_shots(fmt, topic, hook, duration)
        title = fmt.title.format(topic=topic, n=n)
        ideas.append(ReelIdea(
            id=f"{rank + 1:02d}-{slugify(fmt.key + '-' + topic)}", title=title, format=fmt.key,
            format_name=fmt.name, hook=hook, concept=fmt.summary,
            why=_why(fmt, stats, hook_stats.get(pattern) if pattern in hook_order else None, duration, report),
            shots=shots, caption=_caption(hook, fmt, report, hashtags), hashtags=hashtags, audio=audio,
            score=round(100 * raw / best, 0), source="heuristic",
        ))
    return ideas
