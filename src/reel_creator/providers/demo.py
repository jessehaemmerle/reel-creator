"""Synthetic sample data so the whole workflow can be tried without API access.

The posts are invented (deterministically, from the topic) and are labelled
as such everywhere they surface. They follow the shape of real data: a
heavy-tailed engagement distribution, a mix of formats, recurring sounds.
"""

from __future__ import annotations

import hashlib
import random
from datetime import datetime, timedelta, timezone
from typing import Callable

from ..models import Post
from .base import TrendProvider

CAPTIONS = {
    "listicle": [
        "3 Tipps für {topic}, die ich gern früher gekannt hätte 👇\n1. Klein anfangen\n2. Dranbleiben\n3. Speichern für später!",
        "5 Dinge, die bei {topic} sofort einen Unterschied machen ✨ Speicher dir das Reel!",
        "7 Ideen rund um {topic} – welche probierst du zuerst? Kommentier die Zahl!",
    ],
    "mistakes": [
        "Diese 3 Fehler bei {topic} macht fast jeder 🚫 Nr. 2 hat mich Monate gekostet.",
        "Hör auf, {topic} so zu machen! Das ist der häufigste Fehler – und so geht es besser.",
    ],
    "tutorial": [
        "{topic} Schritt für Schritt erklärt 🙌 So geht es in unter einer Minute.",
        "So machst du {topic} richtig – die Anleitung zum Speichern.",
        "Tutorial: {topic} für Einsteiger. Folge mir für Teil 2!",
    ],
    "before_after": [
        "Vorher / Nachher 😳 {topic} in 30 Tagen. Ich kann es selbst kaum glauben.",
        "Die Transformation! {topic} – vorher vs. nachher.",
    ],
    "pov": [
        "POV: Du entdeckst {topic} und kommst nicht mehr davon los 😂",
        "Wenn du eigentlich nur kurz {topic} machen wolltest … kennt ihr das?",
    ],
    "myth": [
        "Mythos oder Wahrheit? Was über {topic} erzählt wird, stimmt nicht.",
        "Der größte Irrtum über {topic} – Faktencheck in 20 Sekunden.",
    ],
    "day_in_life": [
        "Ein Tag mit {topic} – komm mit hinter die Kulissen 🎬",
        "Meine Morgenroutine rund um {topic}. Ganz ehrlich und ungeschönt.",
    ],
    "review": [
        "{topic} im Test: Lohnt sich das wirklich? Meine ehrliche Meinung.",
        "Günstig vs. teuer bei {topic} – das Ergebnis hat mich überrascht.",
    ],
    "story": [
        "Storytime: Wie ich mit {topic} angefangen habe und fast aufgegeben hätte.",
    ],
    "other": [
        "{topic} 💛",
        "Sonntagsstimmung mit {topic}.",
        "Einfach nur {topic}. Mehr braucht es heute nicht.",
    ],
}

# (share, engagement multiplier, typical duration seconds)
FORMAT_MIX = {
    "listicle": (0.18, 1.6, 22), "mistakes": (0.10, 2.1, 19), "tutorial": (0.17, 1.3, 38),
    "before_after": (0.09, 1.9, 12), "pov": (0.10, 1.1, 9), "myth": (0.06, 1.5, 24),
    "day_in_life": (0.08, 0.9, 45), "review": (0.07, 0.8, 41), "story": (0.04, 1.0, 58),
    "other": (0.11, 0.5, 15),
}

SOUNDS = [
    ("Golden Hour (Sped Up)", "Studio Nord"), ("Soft Focus", "Lumen & Kai"), ("Tiny Wins", "The Daylights"),
    ("Montag Morgen", "Kollektiv 9"), ("Slow Zoom", "Aria Vale"), ("Paper Planes Lo-Fi", "Mellow Room"),
]

GENERIC = ["reels", "viral", "fyp", "explorepage", "trending", "reelsinstagram"]
NICHE_SUFFIX = ["tipps", "liebe", "community", "deutschland", "inspiration", "hacks", "anfaenger", "alltag"]


class DemoProvider(TrendProvider):
    name = "demo"
    label = "Demo-Daten (erfunden, zum Ausprobieren)"

    def fetch(self, hashtags: list[str], limit: int, progress: Callable[[str], None] | None = None,
              topic: str = "") -> list[Post]:
        tags = hashtags or ["thema"]
        label = (topic or tags[0]).strip()
        label = label[0].upper() + label[1:] if label else "Thema"
        topic = tags[0]
        seed = int(hashlib.sha256(",".join(tags).encode()).hexdigest()[:12], 16)
        rng = random.Random(seed)
        now = datetime.now(timezone.utc)
        keys = list(FORMAT_MIX)
        weights = [FORMAT_MIX[k][0] for k in keys]
        count = max(12, min(limit or 60, 200))
        posts: list[Post] = []
        for i in range(count):
            fmt = rng.choices(keys, weights)[0]
            _, boost, typical = FORMAT_MIX[fmt]
            # Log-normal base gives the long tail seen in real engagement data.
            likes = int(rng.lognormvariate(6.4, 1.15) * boost)
            comments = int(likes * rng.uniform(0.01, 0.06))
            views = int(likes * rng.uniform(12, 45))
            duration = round(max(5.0, rng.gauss(typical, typical * 0.25)), 1)
            age = timedelta(hours=rng.uniform(4, 24 * 21))
            original = rng.random() < 0.35
            sound = rng.choice(SOUNDS[:3] if rng.random() < 0.6 else SOUNDS)
            caption = rng.choice(CAPTIONS[fmt]).format(topic=label)
            extra = [topic] + [topic + s for s in rng.sample(NICHE_SUFFIX, 3)] + rng.sample(GENERIC, 3)
            if len(tags) > 1:
                extra.append(rng.choice(tags[1:]))
            caption += "\n.\n" + " ".join("#" + t for t in extra)
            code = hashlib.sha256(f"{seed}-{i}".encode()).hexdigest()[:11]
            posts.append(Post(
                id=f"demo-{code}", url=f"https://www.instagram.com/reel/DEMO{code}/", caption=caption,
                hashtags=extra, likes=likes, comments=comments, views=views, duration=duration,
                timestamp=(now - age).isoformat(timespec="seconds"), owner=f"demo_account_{rng.randint(1, 40)}",
                media_type="reel", audio_title="" if original else sound[0],
                audio_artist="" if original else sound[1],
                audio_id="" if original else hashlib.md5(sound[0].encode()).hexdigest()[:10],
                original_audio=original, source_hashtag=topic,
            ))
        return posts
