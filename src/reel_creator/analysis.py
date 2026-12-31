"""Turn a pile of posts into a trend report.

Engagement on social platforms is heavy-tailed: a handful of posts collect
most of the interactions. So everything here works with medians and ratios
("this format gets 1.8x the median"), never with means, and every ratio is
shrunk towards 1.0 by its sample size so that a single viral post cannot
masquerade as a trend. Sample sizes are reported next to every number.
"""

from __future__ import annotations

import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone

from .models import Post, TrendReport

# Format detection: first match wins, most specific patterns first.
FORMAT_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("before_after", re.compile(
        r"vorher\s*[/&|\-–]?\s*(und\s+)?nachher|before\s*(and|&|/|vs\.?|-)?\s*after|transformation|glow[\s-]?up|"
        r"makeover|verwandlung|umstyling", re.I)),
    ("myth", re.compile(
        r"\b(mythos|mythen|myths?|irrtum|irrtümer|stimmt (das )?nicht|wahrheit über|truth about|fact ?check|"
        r"faktencheck|gelogen|lüge|misconception)", re.I)),
    ("mistakes", re.compile(
        r"\b(fehler|mistakes?|vermeide|avoid|hör auf|höre auf|stop doing|mach das nicht|niemals|never do|"
        r"don'?t do|das solltest du nicht)\b", re.I)),
    ("listicle", re.compile(
        r"\b(\d{1,2}|zwei|drei|vier|fünf|sechs|sieben|zehn|two|three|four|five|six|seven|ten)\s+(\w+\s+){0,2}"
        r"(tipps?|tricks?|gründe|dinge|ideen|hacks?|wege|arten|tips|things|ways|reasons|ideas|tools|apps|"
        r"fakten|facts|schritte|steps|lektionen|lessons|zeichen|signs|produkte|products)\b", re.I)),
    ("tutorial", re.compile(
        r"\b(so geht|so gelingt|anleitung|tutorial|schritt für schritt|step by step|how to|how i|so machst du|"
        r"so funktioniert|diy|rezept|recipe|guide|lerne|learn how|erklärt|explained)\b", re.I)),
    ("day_in_life", re.compile(
        r"day in (my|the) life|ein tag (als|im|in|mit|bei)|tagesablauf|behind the scenes|hinter den kulissen|"
        r"\bvlog\b|come with me|komm(t)? mit|\bditl\b|morgenroutine|abendroutine|morning routine|\broutine\b|"
        r"\bbts\b", re.I)),
    ("review", re.compile(
        r"\b(im test|getestet|review|im vergleich|lohnt sich|worth it|ehrliche meinung|honest review|unboxing|"
        r"mein fazit|erfahrungsbericht|tested)\b|\bvs\.?\b", re.I)),
    ("story", re.compile(
        r"storytime|story time|die geschichte|wie ich\b|how i (got|went|became|built|lost|quit)|so habe ich|"
        r"was dann passiert|ich habe gekündigt|mein weg", re.I)),
    ("pov", re.compile(r"\bpov\b|wenn du\b|when you\b|that moment when|kennt ihr das|kennst du das|relatable", re.I)),
]

FORMAT_NAMES = {
    "tutorial": "Tutorial / Schritt für Schritt",
    "listicle": "Liste (z. B. „3 Tipps“)",
    "mistakes": "Fehler, die du vermeiden solltest",
    "before_after": "Vorher / Nachher",
    "pov": "POV / Relatable",
    "myth": "Mythos vs. Fakt",
    "day_in_life": "Tagesablauf / Behind the Scenes",
    "review": "Test / Review / Vergleich",
    "story": "Storytime",
    "other": "Sonstiges",
}

HOOK_PATTERNS: list[tuple[str, str, re.Pattern]] = [
    ("pov", "POV-Einstieg", re.compile(r"^\W*pov\b", re.I)),
    ("number", "Zahl am Anfang", re.compile(r"^\W*(\d{1,3}|drei|vier|fünf|three|five)\b", re.I)),
    ("secret", "Geheimnis / „niemand sagt dir“", re.compile(
        r"niemand|keiner (sagt|erzählt|verrät)|geheim|nobody|no one tells|secret|wusstest du|did you know|"
        r"was dir keiner", re.I)),
    ("negative", "Warnung / Verneinung", re.compile(
        r"\b(nie|niemals|nicht|kein|stopp?|hör auf|fehler|falsch|never|don'?t|stop|wrong|mistake|avoid)\b", re.I)),
    ("question", "Frage", re.compile(
        r"\?\s*$|^\W*(wer|wie|was|warum|wieso|weshalb|wann|kennst|willst|hast du|why|how|what|who|ever|do you|"
        r"are you)\b", re.I)),
    ("command", "Aufforderung", re.compile(
        r"^\W*(speicher|probier|mach|schau|hör|lies|merk|teste|save|try|watch|read|stop|start|do this|use)\w*\b",
        re.I)),
]

GENERIC_TAGS = {
    "reels", "reel", "reelsinstagram", "instareels", "reelsvideo", "reelitfeelit", "viral", "viralreels",
    "viralvideos", "fyp", "foryou", "foryoupage", "fy", "explore", "explorepage", "trending", "trend", "instagram",
    "instagood", "insta", "love", "follow", "like", "likes", "followme", "photooftheday", "instadaily", "fürdich",
    "fuerdich", "viralpost", "reelsdeutschland", "explorepage✨", "trendingreels", "instagramreels",
}

CTA_RE = re.compile(
    r"\b(speicher\w*|save (this|it|for)|merk\w* dir|folg\w* (mir|uns)|follow (me|for|us)|link in (der )?bio|"
    r"kommentier\w*|comment|schreib\w* (mir|uns|es)|teile?n? (das|es|dies)|share (this|it)|markier\w*|tag (a|someone)|"
    r"abonnier\w*|schick\w* (das|es)|send this)\b", re.I)

DURATION_BUCKETS = [(0, 10, "unter 10 s"), (10, 20, "10–20 s"), (20, 35, "20–35 s"), (35, 60, "35–60 s"),
                    (60, 10_000, "über 60 s")]

WEEKDAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]

SHRINK = 6  # pseudo-observations at ratio 1.0


def engagement(post: Post) -> float | None:
    """Interactions with comments weighted double; None when likes are hidden."""
    if post.likes is None:
        return None
    return float(post.likes + 2 * (post.comments or 0))


def detect_format(caption: str) -> str:
    for key, pattern in FORMAT_PATTERNS:
        if pattern.search(caption or ""):
            return key
    return "other"


EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE0F\U0000200D]+")


def extract_hook(caption: str) -> str:
    """The first line or sentence of a caption, which is what people see first."""
    text = (caption or "").strip()
    if not text:
        return ""
    line = text.splitlines()[0].strip()
    line = re.sub(r"(\s*#[\w\u00c0-\u024f]+)+\s*$", "", line).strip()
    match = re.match(r"(.{12,140}?[.!?…]+)(\s+(?=[^\Wa-z\d]|\W)|$)", line)
    if match:
        line = match.group(1)
    if len(line) > 140:
        line = line[:137].rsplit(" ", 1)[0] + "…"
    return line.strip()


def hook_pattern(hook: str) -> tuple[str, str]:
    plain = EMOJI_RE.sub("", hook).strip()
    for key, label, pattern in HOOK_PATTERNS:
        if pattern.search(plain):
            return key, label
    return "statement", "Aussage"


def _median(values: list[float]) -> float | None:
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def _lift(values: list[float], baseline: float | None) -> tuple[float | None, float | None]:
    """(raw ratio of medians, ratio shrunk towards 1.0 by sample size)."""
    med = _median(values)
    if med is None or not baseline:
        return None, None
    raw = med / baseline
    n = len(values)
    # Ratios are multiplicative, so shrink in log space: n real observations against
    # SHRINK imaginary posts that perform exactly like the median.
    shrunk = math.exp(n * math.log(raw) / (n + SHRINK)) if raw > 0 else 0.0
    return round(raw, 2), round(shrunk, 2)


def _confidence(n: int) -> str:
    return "hoch" if n >= 10 else "mittel" if n >= 5 else "niedrig"


def _parse_ts(value: str) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def _quantile(sorted_values: list[float], q: float) -> float:
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    low = int(pos)
    high = min(low + 1, len(sorted_values) - 1)
    return sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (pos - low)


def analyze(posts: list[Post], topic: str, hashtags: list[str], provider: str,
            now: datetime | None = None) -> TrendReport:
    now = now or datetime.now(timezone.utc)
    queried = {h.lower() for h in hashtags}
    warnings: list[str] = []

    rows = []
    for post in posts:
        eng = engagement(post)
        ts = _parse_ts(post.timestamp)
        age_days = max((now - ts).total_seconds() / 86400, 0.0) if ts else None
        # Per-day rate with a one-day floor: a post from three hours ago has
        # not had the time to show what it will do.
        velocity = eng / max(age_days, 1.0) if eng is not None and age_days is not None else None
        hook = extract_hook(post.caption)
        rows.append({
            "post": post, "eng": eng, "ts": ts, "age_days": age_days, "velocity": velocity,
            "format": detect_format(post.caption), "hook": hook, "hook_pattern": hook_pattern(hook),
        })

    with_eng = [r for r in rows if r["eng"] is not None]
    base_eng = _median([r["eng"] for r in with_eng])
    base_vel = _median([r["velocity"] for r in rows if r["velocity"] is not None])

    n = len(rows)
    if n < 30:
        warnings.append(f"Kleine Stichprobe ({n} Beiträge) – Aussagen sind entsprechend unsicher.")
    hidden = n - len(with_eng)
    if n and hidden / n > 0.2:
        warnings.append(f"Bei {hidden} von {n} Beiträgen sind die Likes verborgen; sie fehlen in den Vergleichen.")
    view_count = sum(1 for r in rows if r["post"].views is not None)
    if n and view_count == 0:
        warnings.append("Die Datenquelle liefert keine Aufrufzahlen – Ranking basiert auf Likes und Kommentaren.")
    ages = [r["age_days"] for r in rows if r["age_days"] is not None]
    if ages and statistics.median(ages) > 30:
        warnings.append("Die meisten Beiträge sind älter als 30 Tage – das Bild ist nicht mehr ganz aktuell.")

    # ---- formats ---------------------------------------------------------
    by_format: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_format[r["format"]].append(r)
    formats = []
    for key, items in by_format.items():
        raw, shrunk = _lift([r["eng"] for r in items if r["eng"] is not None], base_eng)
        durations = [r["post"].duration for r in items if r["post"].duration]
        best = max(items, key=lambda r: r["eng"] or 0)
        formats.append({
            "key": key, "name": FORMAT_NAMES.get(key, key), "count": len(items),
            "share": round(len(items) / n, 3) if n else 0,
            "lift": raw, "lift_adjusted": shrunk, "confidence": _confidence(len(items)),
            "median_duration": round(statistics.median(durations), 1) if durations else None,
            "example_url": best["post"].url, "example_hook": best["hook"],
        })
    formats.sort(key=lambda f: (f["lift_adjusted"] or 0, f["count"]), reverse=True)

    # ---- hooks -----------------------------------------------------------
    by_pattern: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        if r["hook"]:
            by_pattern[r["hook_pattern"]].append(r)
    hook_patterns = []
    for (key, label), items in by_pattern.items():
        raw, shrunk = _lift([r["eng"] for r in items if r["eng"] is not None], base_eng)
        best = max(items, key=lambda r: r["eng"] or 0)
        hook_patterns.append({
            "key": key, "name": label, "count": len(items), "share": round(len(items) / n, 3) if n else 0,
            "lift": raw, "lift_adjusted": shrunk, "confidence": _confidence(len(items)), "example": best["hook"],
        })
    hook_patterns.sort(key=lambda h: (h["lift_adjusted"] or 0, h["count"]), reverse=True)

    # "Strong right now": above-median posts first, ordered by how fast they collect interactions.
    ranked = sorted(rows, key=lambda r: (bool(base_eng and r["eng"] is not None and r["eng"] >= base_eng),
                                         r["velocity"] if r["velocity"] is not None else -1,
                                         r["eng"] if r["eng"] is not None else -1), reverse=True)
    hooks = []
    seen_hooks: set[str] = set()
    for r in ranked:
        if not r["hook"] or r["hook"].lower() in seen_hooks:
            continue
        seen_hooks.add(r["hook"].lower())
        hooks.append({
            "text": r["hook"], "pattern": r["hook_pattern"][1], "format": r["format"],
            "engagement": r["eng"], "url": r["post"].url,
            "lift": round(r["eng"] / base_eng, 1) if r["eng"] is not None and base_eng else None,
        })
        if len(hooks) >= 12:
            break

    # ---- hashtags --------------------------------------------------------
    tag_rows: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        for tag in set(r["post"].hashtags):
            if tag and tag not in queried:
                tag_rows[tag].append(r)
    related = []
    for tag, items in tag_rows.items():
        if len(items) < 2:
            continue
        raw, shrunk = _lift([r["eng"] for r in items if r["eng"] is not None], base_eng)
        related.append({
            "tag": tag, "count": len(items), "share": round(len(items) / n, 3), "lift": raw,
            "lift_adjusted": shrunk, "generic": tag in GENERIC_TAGS,
        })
    related.sort(key=lambda t: (t["count"] * (t["lift_adjusted"] or 1)), reverse=True)
    related = related[:25]

    # ---- audio -----------------------------------------------------------
    audio_rows: dict[tuple[str, str], list[dict]] = defaultdict(list)
    has_audio_info = False
    for r in rows:
        post = r["post"]
        if post.audio_title or post.original_audio is not None:
            has_audio_info = True
        if post.audio_title and not post.original_audio:
            audio_rows[(post.audio_title, post.audio_artist)].append(r)
    audio = []
    for (title, artist), items in audio_rows.items():
        raw, shrunk = _lift([r["eng"] for r in items if r["eng"] is not None], base_eng)
        audio.append({"title": title, "artist": artist, "count": len(items), "lift": raw, "lift_adjusted": shrunk,
                      "audio_id": items[0]["post"].audio_id})
    audio.sort(key=lambda a: (a["count"], a["lift_adjusted"] or 0), reverse=True)
    # A sound used once is not a trend; keep singles only if nothing recurs at all.
    audio = [a for a in audio if a["count"] >= 2][:10] or audio[:3]
    original = [r for r in rows if r["post"].original_audio]
    audio_summary = None
    if has_audio_info:
        known = [r for r in rows if r["post"].original_audio is not None]
        if known:
            audio_summary = round(len(original) / len(known), 3)
    else:
        warnings.append("Die Datenquelle liefert keine Audio-Infos – Sound-Trends bitte in der App prüfen.")

    # ---- durations -------------------------------------------------------
    timed = [r for r in rows if r["post"].duration]
    durations: dict = {"count": len(timed)}
    if timed:
        values = sorted(r["post"].duration for r in timed)
        durations.update({
            "median": round(_quantile(values, 0.5), 1),
            "p25": round(_quantile(values, 0.25), 1),
            "p75": round(_quantile(values, 0.75), 1),
        })
        buckets = []
        for low, high, label in DURATION_BUCKETS:
            items = [r for r in timed if low <= r["post"].duration < high]
            if not items:
                continue
            raw, shrunk = _lift([r["eng"] for r in items if r["eng"] is not None], base_eng)
            buckets.append({"label": label, "min": low, "max": min(high, 180), "count": len(items),
                            "share": round(len(items) / len(timed), 3), "lift": raw, "lift_adjusted": shrunk})
        durations["buckets"] = buckets
        solid = [b for b in buckets if b["count"] >= 3 and b["lift_adjusted"]]
        best = max(solid, key=lambda b: b["lift_adjusted"]) if solid else None
        durations["recommended"] = (
            {"label": best["label"], "min": best["min"], "max": best["max"]} if best
            else {"label": f"um {durations['median']:.0f} s", "min": durations["p25"], "max": durations["p75"]}
        )
    else:
        warnings.append("Keine Angaben zur Videolänge in den Daten – Empfehlung nutzt Richtwerte (15–30 s).")
        durations["recommended"] = {"label": "15–30 s (Richtwert)", "min": 15, "max": 30}

    # ---- timing ----------------------------------------------------------
    timing: dict = {}
    dated = [r for r in rows if r["ts"] is not None and r["eng"] is not None]
    if len(dated) >= 10 and base_eng:
        strong = [r for r in dated if r["eng"] >= base_eng]
        local = [r["ts"].astimezone() for r in strong]
        days = Counter(ts.weekday() for ts in local)
        blocks = Counter((ts.hour // 3) * 3 for ts in local)
        timing = {
            "basis": len(strong),
            "weekdays": [{"day": WEEKDAYS[d], "count": c} for d, c in days.most_common(3)],
            "hours": [{"from": h, "to": h + 3, "count": c} for h, c in blocks.most_common(3)],
            "note": "Veröffentlichungszeit der überdurchschnittlichen Beiträge (lokale Zeit); "
                    "Zusammenhang, keine Ursache.",
        }

    # ---- summary ---------------------------------------------------------
    cta = [r for r in rows if CTA_RE.search(r["post"].caption or "")]
    cta_raw, cta_shrunk = _lift([r["eng"] for r in cta if r["eng"] is not None], base_eng)
    timestamps = [r["ts"] for r in rows if r["ts"] is not None]
    summary = {
        "posts": n,
        "reels": sum(1 for r in rows if r["post"].media_type in ("reel", "video")),
        "median_likes": _median([r["post"].likes for r in rows if r["post"].likes is not None]),
        "median_comments": _median([r["post"].comments for r in rows if r["post"].comments is not None]),
        "median_views": _median([r["post"].views for r in rows if r["post"].views is not None]),
        "median_engagement": base_eng,
        "median_caption_length": _median([float(len(r["post"].caption)) for r in rows]),
        "median_hashtags": _median([float(len(r["post"].hashtags)) for r in rows]),
        "cta_share": round(len(cta) / n, 3) if n else 0,
        "cta_lift": cta_shrunk,
        "original_audio_share": audio_summary,
        "from": min(timestamps).isoformat(timespec="seconds") if timestamps else "",
        "to": max(timestamps).isoformat(timespec="seconds") if timestamps else "",
    }

    top_posts = []
    for r in ranked[:12]:
        post = r["post"]
        top_posts.append({
            "url": post.url, "owner": post.owner, "hook": r["hook"], "format": r["format"],
            "format_name": FORMAT_NAMES.get(r["format"], r["format"]),
            "likes": post.likes, "comments": post.comments, "views": post.views, "duration": post.duration,
            "age_days": round(r["age_days"], 1) if r["age_days"] is not None else None,
            "lift": round(r["eng"] / base_eng, 1) if r["eng"] is not None and base_eng else None,
            "momentum": round(r["velocity"] / base_vel, 1) if r["velocity"] is not None and base_vel else None,
            "audio": " – ".join(x for x in (post.audio_title, post.audio_artist) if x),
            "media_type": post.media_type,
        })

    return TrendReport(
        topic=topic, hashtags=list(hashtags), provider=provider,
        fetched_at=now.isoformat(timespec="seconds"), post_count=n, summary=summary, formats=formats,
        hooks=hooks, hook_patterns=hook_patterns, related_hashtags=related, audio=audio, durations=durations,
        timing=timing, top_posts=top_posts, warnings=warnings, posts=[p.to_dict() for p in posts],
    )
