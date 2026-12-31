"""Resolve a project into a concrete, frame-accurate timeline.

Both outputs (the Kdenlive project and the ffmpeg render) are built from
this one plan, so they cannot drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .media import MediaError, MediaInfo, probe
from .models import Shot
from .project import Project

MIN_FRAMES = 6


@dataclass
class Segment:
    index: int
    shot: Shot
    start: int  # first frame on the timeline
    frames: int
    kind: str  # video | image | placeholder
    source: Path | None = None
    in_frame: int = 0  # offset inside the source, in timeline frames
    info: MediaInfo | None = None
    text: str = ""

    @property
    def end(self) -> int:
        return self.start + self.frames


@dataclass
class Timeline:
    width: int
    height: int
    fps: int
    segments: list[Segment] = field(default_factory=list)
    music: Path | None = None
    music_volume: float = 0.5
    clip_audio: bool = True
    warnings: list[str] = field(default_factory=list)

    @property
    def frames(self) -> int:
        return sum(s.frames for s in self.segments)

    @property
    def duration(self) -> float:
        return self.frames / self.fps

    @property
    def placeholders(self) -> int:
        return sum(1 for s in self.segments if s.kind == "placeholder")


def plan(project: Project) -> Timeline:
    fps = project.fps
    timeline = Timeline(project.width, project.height, fps, music_volume=project.music_volume,
                        clip_audio=project.clip_audio)
    cursor = 0
    for shot in project.idea.shots:
        frames = max(MIN_FRAMES, round(shot.duration * fps))
        kind, source, info, in_frame = "placeholder", None, None, 0
        path = project.resolve(shot.clip)
        if path is not None:
            try:
                info = probe(path)
            except MediaError as exc:
                timeline.warnings.append(f"Shot {shot.index}: {exc} – Platzhalter verwendet.")
            else:
                if info.kind == "audio":
                    timeline.warnings.append(f"Shot {shot.index}: {path.name} ist eine Audiodatei – Platzhalter.")
                    info = None
                elif info.kind == "image":
                    kind, source = "image", path
                else:
                    kind, source = "video", path
                    total = int(info.duration * fps)
                    in_frame = max(0, round(shot.clip_in * fps))
                    if in_frame >= total - MIN_FRAMES:
                        in_frame = 0
                        timeline.warnings.append(
                            f"Shot {shot.index}: Startpunkt liegt hinter dem Clip-Ende – Clip beginnt von vorn.")
                    available = total - in_frame
                    if available < frames:
                        # A frozen last frame looks broken; a shorter shot does not.
                        timeline.warnings.append(
                            f"Shot {shot.index}: Clip ist kürzer als geplant ({available / fps:.1f} s statt "
                            f"{frames / fps:.1f} s) – Shot wird entsprechend gekürzt.")
                        frames = max(1, available)
        text = shot.on_screen_text.strip() if project.text_overlays else ""
        timeline.segments.append(Segment(shot.index, shot, cursor, frames, kind, source, in_frame, info, text))
        cursor += frames

    music = project.resolve(project.music)
    if music is not None:
        try:
            music_info = probe(music)
            if not music_info.has_audio:
                raise MediaError(f"{music.name} enthält keine Tonspur.")
            timeline.music = music
            if music_info.duration and music_info.duration < timeline.duration - 0.5:
                timeline.warnings.append(
                    f"Musik ist kürzer als das Reel ({music_info.duration:.0f} s) – der Rest bleibt ohne Musik.")
        except MediaError as exc:
            timeline.warnings.append(f"Musik: {exc}")
    return timeline
