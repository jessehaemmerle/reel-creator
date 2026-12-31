"""Reel idea generation: rule-based by default, Claude when available."""

from __future__ import annotations

from typing import Callable

from ..models import ReelIdea, TrendReport
from .heuristic import generate_ideas as heuristic_ideas

__all__ = ["suggest", "heuristic_ideas"]


def suggest(report: TrendReport, count: int = 5, mode: str = "auto", language: str = "de",
            notes: str = "", progress: Callable[[str], None] | None = None) -> tuple[list[ReelIdea], str]:
    """Return (ideas, note). ``mode``: auto | claude | heuristic.

    In auto mode Claude is used when the SDK and credentials are present;
    any failure falls back to the rule-based generator and says so in the note.
    """
    say = progress or (lambda _msg: None)
    if mode in ("auto", "claude"):
        from . import llm

        ok, reason = llm.available()
        if ok:
            try:
                say("Claude entwickelt Ideen aus den Trenddaten …")
                return llm.generate_ideas(report, count=count, language=language, notes=notes), ""
            except llm.LLMError as exc:
                if mode == "claude":
                    raise
                reason = str(exc)
        elif mode == "claude":
            raise llm.LLMError(reason)
        note = f"Claude nicht genutzt ({reason}) – Vorschläge stammen aus den eingebauten Vorlagen."
        return heuristic_ideas(report, count), note
    return heuristic_ideas(report, count), ""
