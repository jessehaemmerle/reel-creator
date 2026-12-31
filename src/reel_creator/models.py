"""Plain data model shared by every stage of the pipeline.

Everything is a dataclass that round-trips through JSON, because the stages
(research -> ideas -> project -> timeline) hand files to each other and the
user is allowed to edit those files by hand.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
from typing import Any


def _known(cls, data: dict) -> dict:
    """Drop unknown keys so files written by a newer version still load."""
    names = {f.name for f in fields(cls)}
    return {k: v for k, v in data.items() if k in names}


@dataclass
class Post:
    """One Instagram post as returned by a trend provider.

    Counts are ``None`` when the source does not expose them (the official
    Graph API has no view counts and hides likes if the owner hides them);
    analysis must treat ``None`` as "unknown", never as zero.
    """

    id: str
    url: str = ""
    caption: str = ""
    hashtags: list[str] = field(default_factory=list)
    likes: int | None = None
    comments: int | None = None
    views: int | None = None
    duration: float | None = None  # seconds, videos only
    timestamp: str = ""  # ISO 8601, UTC
    owner: str = ""
    media_type: str = "unknown"  # reel | video | image | carousel | unknown
    audio_title: str = ""
    audio_artist: str = ""
    audio_id: str = ""
    original_audio: bool | None = None
    source_hashtag: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Post":
        return cls(**_known(cls, data))


@dataclass
class Shot:
    """One row of the shotlist: what to film, how long, what text goes on it."""

    index: int
    role: str  # hook | setup | value | proof | payoff | cta | ...
    duration: float  # planned seconds
    framing: str = ""  # e.g. "Nahaufnahme, Hochformat"
    description: str = ""  # what happens in the shot
    on_screen_text: str = ""
    voiceover: str = ""
    tip: str = ""
    clip: str = ""  # path to the user's footage, empty = placeholder
    clip_in: float = 0.0  # start offset inside the clip, seconds

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Shot":
        return cls(**_known(cls, data))


@dataclass
class ReelIdea:
    id: str
    title: str
    format: str  # key of the format template
    format_name: str
    hook: str
    concept: str
    why: str  # the trend evidence this idea is built on
    shots: list[Shot] = field(default_factory=list)
    caption: str = ""
    hashtags: list[str] = field(default_factory=list)
    audio: str = ""
    score: float = 0.0
    source: str = "heuristic"  # heuristic | claude

    @property
    def duration(self) -> float:
        return round(sum(s.duration for s in self.shots), 2)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["duration"] = self.duration
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "ReelIdea":
        data = dict(data)
        shots = [Shot.from_dict(s) for s in data.pop("shots", [])]
        return cls(shots=shots, **_known(cls, {k: v for k, v in data.items() if k != "shots"}))


@dataclass
class TrendReport:
    """Result of analysing a set of posts for one topic."""

    topic: str
    hashtags: list[str]
    provider: str
    fetched_at: str
    post_count: int
    summary: dict[str, Any] = field(default_factory=dict)
    formats: list[dict] = field(default_factory=list)
    hooks: list[dict] = field(default_factory=list)
    hook_patterns: list[dict] = field(default_factory=list)
    related_hashtags: list[dict] = field(default_factory=list)
    audio: list[dict] = field(default_factory=list)
    durations: dict[str, Any] = field(default_factory=dict)
    timing: dict[str, Any] = field(default_factory=dict)
    top_posts: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    posts: list[dict] = field(default_factory=list)  # raw data, kept for re-analysis

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "TrendReport":
        return cls(**_known(cls, data))
