"""Text placement shared by the Kdenlive titles and the ffmpeg render.

Instagram covers the top and bottom of a Reel with its own interface
(account row, caption, buttons). Text has to stay inside the safe area or it
ends up underneath them.
"""

from __future__ import annotations

import shutil
import subprocess
from functools import lru_cache

# Fractions of the frame that the Instagram interface may cover.
SAFE_TOP = 0.14
SAFE_BOTTOM = 0.24
SAFE_SIDE = 0.08

FONT_CANDIDATES = ["Inter", "Ubuntu", "Noto Sans", "Open Sans", "Liberation Sans", "DejaVu Sans"]
CHAR_WIDTH = 0.56  # average glyph width of a bold sans, relative to the font size


@lru_cache(maxsize=1)
def pick_font() -> str:
    """First installed font from the candidate list (falls back to DejaVu Sans)."""
    if shutil.which("fc-list"):
        try:
            out = subprocess.run(["fc-list", ":", "family"], capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        families = {name.strip().lower() for line in out.splitlines() for name in line.split(",")}
        for font in FONT_CANDIDATES:
            if font.lower() in families:
                return font
    return "DejaVu Sans"


def font_size(text: str, width: int, role: str = "") -> int:
    """Pixel size for on-screen text: hooks larger, long texts smaller."""
    base = width / 1080
    length = len(text.replace("\n", " "))
    size = 86 if role == "hook" else 76
    if length > 70:
        size = 58
    elif length > 42:
        size = 66
    return int(size * base)


def wrap(text: str, size: int, max_width: float) -> list[str]:
    """Greedy word wrap by estimated width; explicit line breaks are kept."""
    limit = max(8, int(max_width / (size * CHAR_WIDTH)))
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        current = ""
        for word in paragraph.split():
            if current and len(current) + 1 + len(word) > limit:
                lines.append(current)
                current = word
            else:
                current = f"{current} {word}".strip()
        lines.append(current)
    return [line for line in lines if line] or [""]


def safe_box(width: int, height: int) -> tuple[int, int, int, int]:
    """(x, y, w, h) of the area that stays visible in the Instagram app."""
    x = int(width * SAFE_SIDE)
    y = int(height * SAFE_TOP)
    return x, y, width - 2 * x, int(height * (1 - SAFE_TOP - SAFE_BOTTOM))
