"""Write the shotlist in three forms: Markdown, CSV and a printable HTML page."""

from __future__ import annotations

import csv
import html
import io
from pathlib import Path

from .config import slugify
from .project import Project
from .suggest.formats import ROLE_NAMES


def _tc(seconds: float) -> str:
    minutes, rest = divmod(max(seconds, 0), 60)
    return f"{int(minutes)}:{rest:04.1f}".replace(".", ",")


def _sec(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".").replace(".", ",") + " s"


def clip_filename(shot) -> str:
    """Suggested file name; clips named like this are picked up automatically."""
    return f"{shot.index:02d}_{slugify(ROLE_NAMES.get(shot.role, shot.role), 'shot')}.mp4"


def rows(project: Project) -> list[dict]:
    out, start = [], 0.0
    for shot in project.idea.shots:
        out.append({
            "nr": shot.index, "start": _tc(start), "dauer": _sec(shot.duration),
            "rolle": ROLE_NAMES.get(shot.role, shot.role), "einstellung": shot.framing,
            "inhalt": shot.description, "text": shot.on_screen_text, "voiceover": shot.voiceover,
            "tipp": shot.tip, "datei": clip_filename(shot), "clip": shot.clip,
        })
        start += shot.duration
    return out


def to_markdown(project: Project) -> str:
    idea = project.idea
    lines = [
        f"# {project.name}", "",
        f"**Format:** {idea.format_name}  ", f"**Länge:** {_sec(idea.duration)} · {len(idea.shots)} Shots · "
        f"{project.width}×{project.height}, {project.fps} fps  ", f"**Hook:** {idea.hook}", "",
        idea.concept, "",
    ]
    if idea.why:
        lines += ["## Warum dieses Reel", "", idea.why, ""]
    lines += ["## Shotlist", ""]
    for row, shot in zip(rows(project), idea.shots):
        lines += [f"### Shot {row['nr']} – {row['rolle']} ({row['dauer']}, ab {row['start']})", ""]
        lines += [f"- [ ] **Gedreht** → speichern als `clips/{row['datei']}`"]
        if shot.framing:
            lines.append(f"- **Einstellung:** {shot.framing}")
        if shot.description:
            lines.append(f"- **Was passiert:** {shot.description}")
        if shot.on_screen_text:
            lines.append("- **Text im Bild:** " + shot.on_screen_text.replace("\n", " / "))
        if shot.voiceover:
            lines.append(f"- **Voiceover:** {shot.voiceover}")
        if shot.tip:
            lines.append(f"- **Tipp:** {shot.tip}")
        lines.append("")
    if idea.audio:
        lines += ["## Audio", "", idea.audio, ""]
    if idea.caption:
        lines += ["## Caption", "", "```", idea.caption, "```", ""]
    lines += [
        "## So geht es weiter", "",
        "1. Shots filmen (Hochformat 9:16) und nach dem Schema oben in den Ordner `clips/` legen.",
        f"2. `reel-creator kdenlive \"{project.path}\"` erzeugt das Kdenlive-Projekt,",
        f"   `reel-creator export \"{project.path}\"` rendert das fertige Reel.", "",
    ]
    return "\n".join(lines)


def to_csv(project: Project) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Nr", "Start", "Dauer", "Rolle", "Einstellung", "Was passiert", "Text im Bild", "Voiceover",
                     "Tipp", "Dateiname", "Gedreht"])
    for row in rows(project):
        writer.writerow([row["nr"], row["start"], row["dauer"], row["rolle"], row["einstellung"], row["inhalt"],
                         row["text"], row["voiceover"], row["tipp"], row["datei"], "x" if row["clip"] else ""])
    return buffer.getvalue()


HTML_STYLE = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body { font: 15px/1.45 "Inter", "Ubuntu", system-ui, sans-serif; color: #1c1b22; margin: 0; background: #f4f2ee; }
main { max-width: 880px; margin: 0 auto; padding: 32px 24px 64px; }
h1 { font-size: 28px; line-height: 1.15; margin: 0 0 6px; letter-spacing: -0.01em; }
h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .08em; color: #6b6777; margin: 28px 0 10px; }
.meta { color: #6b6777; margin: 0 0 18px; }
.hook { font-size: 19px; font-weight: 600; border-left: 4px solid #e4572e; padding: 4px 0 4px 14px; margin: 0 0 14px; }
.shot { background: #fff; border: 1px solid #dedad2; border-radius: 10px; padding: 14px 16px; margin: 0 0 10px;
        display: grid; grid-template-columns: 74px 1fr; gap: 4px 16px; break-inside: avoid; }
.num { font-size: 30px; font-weight: 700; line-height: 1; font-variant-numeric: tabular-nums; }
.time { color: #6b6777; font-size: 12px; margin-top: 6px; font-variant-numeric: tabular-nums; }
.role { font-weight: 600; }
.role span { font-weight: 400; color: #6b6777; }
dl { margin: 6px 0 0; display: grid; grid-template-columns: 108px 1fr; gap: 3px 10px; }
dt { color: #6b6777; }
dd { margin: 0; white-space: pre-line; }
.onscreen { font-weight: 600; }
.file { margin-top: 8px; font-size: 13px; color: #6b6777; display: flex; gap: 8px; align-items: center; }
.file code { background: #f4f2ee; border-radius: 4px; padding: 1px 6px; color: #1c1b22; }
.box { width: 15px; height: 15px; border: 1.5px solid #1c1b22; border-radius: 3px; display: inline-block; flex: none; }
.note { background: #fff; border: 1px solid #dedad2; border-radius: 10px; padding: 12px 16px; white-space: pre-line; }
@media print { body { background: #fff; } main { padding: 0; max-width: none; } .shot, .note { border-color: #999; } }
"""


def to_html(project: Project) -> str:
    idea = project.idea
    e = html.escape
    parts = [
        "<!doctype html><html lang='de'><head><meta charset='utf-8'>",
        f"<title>Shotlist – {e(project.name)}</title><style>{HTML_STYLE}</style></head><body><main>",
        f"<h1>{e(project.name)}</h1>",
        f"<p class='meta'>{e(idea.format_name)} · {_sec(idea.duration)} · {len(idea.shots)} Shots · "
        f"{project.width}×{project.height}</p>",
        f"<p class='hook'>{e(idea.hook)}</p><p>{e(idea.concept)}</p>",
        "<h2>Shotlist</h2>",
    ]
    for row, shot in zip(rows(project), idea.shots):
        fields = [("Einstellung", shot.framing, ""), ("Was passiert", shot.description, ""),
                  ("Text im Bild", shot.on_screen_text, "onscreen"), ("Voiceover", shot.voiceover, ""),
                  ("Tipp", shot.tip, "")]
        dl = "".join(f"<dt>{label}</dt><dd class='{cls}'>{e(value)}</dd>" for label, value, cls in fields if value)
        parts.append(
            f"<section class='shot'><div><div class='num'>{row['nr']:02d}</div>"
            f"<div class='time'>{row['start']}<br>{row['dauer']}</div></div>"
            f"<div><div class='role'>{e(row['rolle'])}</div><dl>{dl}</dl>"
            f"<div class='file'><span class='box'></span> gedreht · speichern als "
            f"<code>clips/{e(row['datei'])}</code></div></div></section>"
        )
    if idea.audio:
        parts.append(f"<h2>Audio</h2><div class='note'>{e(idea.audio)}</div>")
    if idea.caption:
        parts.append(f"<h2>Caption</h2><div class='note'>{e(idea.caption)}</div>")
    if idea.why:
        parts.append(f"<h2>Warum dieses Reel</h2><div class='note'>{e(idea.why)}</div>")
    parts.append("</main></body></html>")
    return "".join(parts)


def write_shotlists(project: Project) -> list[Path]:
    project.path.mkdir(parents=True, exist_ok=True)
    files = {
        "shotlist.md": to_markdown(project),
        "shotlist.csv": to_csv(project),
        "shotlist.html": to_html(project),
    }
    written = []
    for name, content in files.items():
        target = project.path / name
        target.write_text(content, encoding="utf-8")
        written.append(target)
    return written
