"""Probe media files with ffprobe."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic"}
VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mts", ".3gp", ".mpg", ".mpeg"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}
MEDIA_EXT = IMAGE_EXT | VIDEO_EXT


class MediaError(RuntimeError):
    pass


@dataclass(frozen=True)
class MediaInfo:
    path: str
    kind: str  # video | image | audio
    duration: float  # seconds; 0 for images
    width: int  # display size, rotation already applied
    height: int
    fps: float
    has_audio: bool
    rotation: int = 0


def have(tool: str) -> bool:
    return shutil.which(tool) is not None


def _fraction(text: str) -> float:
    try:
        num, _, den = text.partition("/")
        return float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return 0.0


def probe(path: str | Path) -> MediaInfo:
    path = Path(path)
    if not path.is_file():
        raise MediaError(f"Datei nicht gefunden: {path}")
    stat = path.stat()
    return _probe(str(path), stat.st_mtime_ns, stat.st_size)


@lru_cache(maxsize=512)
def _probe(path: str, _mtime: int, _size: int) -> MediaInfo:
    if not have("ffprobe"):
        raise MediaError("ffprobe nicht gefunden (sudo apt install ffmpeg).")
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path],
        capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise MediaError(f"Datei nicht lesbar: {Path(path).name} ({result.stderr.strip()[:200]})")
    data = json.loads(result.stdout or "{}")
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})
    duration = float(fmt.get("duration") or 0) if fmt.get("duration") not in (None, "N/A") else 0.0
    suffix = Path(path).suffix.lower()

    if video is None:
        if audio is None:
            raise MediaError(f"Keine Bild- oder Tonspur in {Path(path).name}.")
        return MediaInfo(path, "audio", duration, 0, 0, 0.0, True)

    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    rotation = 0
    for side in video.get("side_data_list", []) or []:
        if "rotation" in side:
            rotation = int(round(float(side["rotation"])))
    if not rotation and video.get("tags", {}).get("rotate"):
        rotation = int(video["tags"]["rotate"])
    if abs(rotation) % 180 == 90:
        width, height = height, width
    frames = video.get("nb_frames")
    is_image = suffix in IMAGE_EXT or (fmt.get("format_name", "").endswith("_pipe")) or \
        (fmt.get("format_name") == "image2" and str(frames) in ("1", "None", "N/A"))
    if is_image:
        return MediaInfo(path, "image", 0.0, width, height, 0.0, False, rotation)
    if not duration and video.get("duration") not in (None, "N/A"):
        duration = float(video["duration"])
    fps = _fraction(video.get("avg_frame_rate") or "") or _fraction(video.get("r_frame_rate") or "")
    return MediaInfo(path, "video", duration, width, height, fps, audio is not None, rotation)
