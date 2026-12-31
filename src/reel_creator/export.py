"""Render the finished Reel with ffmpeg (1080x1920, H.264/AAC, ready for upload).

Each shot is rendered to its own intermediate file with identical encoder
settings, then the pieces are joined without re-encoding the picture and the
sound is mixed in one final pass. Rendering shot by shot keeps errors local
("shot 4 failed") and lets a broken clip be replaced without redoing the rest.

Shots without footage are rendered as placeholder cards with the shooting
instructions, so an animatic exists from the first minute.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Callable

from . import textlayout
from .media import have
from .project import Project
from .suggest.formats import ROLE_NAMES
from .timeline import Segment, Timeline, plan

Progress = Callable[[float, str], None]

PLACEHOLDER_COLOR = "0x23212b"
ASS_SIZE_FACTOR = 1.12  # ASS sizes include line gap; this matches the Kdenlive titles visually


class ExportError(RuntimeError):
    pass


def _run(cmd: list[str], cwd: Path, what: str) -> None:
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        tail = "\n".join(result.stderr.strip().splitlines()[-6:])
        raise ExportError(f"{what} fehlgeschlagen:\n{tail}")


def _ass_time(seconds: float) -> str:
    centis = round(seconds * 100)
    hours, centis = divmod(centis, 360000)
    minutes, centis = divmod(centis, 6000)
    secs, centis = divmod(centis, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{centis:02d}"


def _ass_escape(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", "\\N")


def ass_document(timeline: Timeline, text: str, size: int, center_y: float, duration: float, fade: bool) -> str:
    """One subtitle file per shot: centred, outlined text inside the Instagram safe area."""
    width, height = timeline.width, timeline.height
    margin = int(width * textlayout.SAFE_SIDE)
    font = textlayout.pick_font()
    ass_size = int(size * ASS_SIZE_FACTOR)
    outline = max(3, size // 14)
    lines = textlayout.wrap(text, size, width - 2 * margin)
    block = len(lines) * size * 1.28
    y = max(height * textlayout.SAFE_TOP + block / 2, center_y)
    tags = f"{{\\an5\\pos({width // 2},{y:.0f})" + ("\\fad(120,0)" if fade else "") + "}"
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 2",
        "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Main,{font},{ass_size},&H00FFFFFF,&H000000FF,&H00000000,&H78000000,-1,0,0,0,100,100,0,0,1,"
        f"{outline},{max(2, size // 24)},5,{margin},{margin},0,1", "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 0,{_ass_time(0)},{_ass_time(duration + 1)},Main,,0,0,0,,{tags}"
        + "\\N".join(_ass_escape(line) for line in lines),
        "",
    ])


def _segment_text(seg: Segment, timeline: Timeline) -> tuple[str, int, float]:
    """(text, font size, vertical centre) for a shot, mirroring the Kdenlive titles."""
    width, height = timeline.width, timeline.height
    if seg.kind == "placeholder":
        parts = [f"SHOT {seg.index} · {ROLE_NAMES.get(seg.shot.role, seg.shot.role).upper()}"]
        if seg.shot.description:
            parts.append(seg.shot.description)
        if seg.shot.framing:
            parts.append(f"Einstellung: {seg.shot.framing}")
        if seg.text:
            parts.append(f"Text: „{seg.text}“")
        return "\n".join(parts), int(46 * width / 1080), height * 0.45
    if seg.text:
        return seg.text, textlayout.font_size(seg.text, width, seg.shot.role), height * 0.30
    return "", 0, 0.0


def _segment_command(seg: Segment, timeline: Timeline, out: Path, ass: str | None, draft: bool,
                     safe_zones: bool) -> list[str]:
    width, height, fps = timeline.width, timeline.height, timeline.fps
    duration = seg.frames / fps
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    has_audio = seg.kind == "video" and seg.info.has_audio and timeline.clip_audio

    if seg.kind == "video":
        cmd += ["-ss", f"{seg.in_frame / fps:.3f}", "-t", f"{duration + 0.5:.3f}", "-i", str(seg.source)]
    elif seg.kind == "image":
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{duration + 0.5:.3f}", "-i", str(seg.source)]
    else:
        cmd += ["-f", "lavfi", "-i", f"color=c={PLACEHOLDER_COLOR}:s={width}x{height}:r={fps}:d={duration + 0.5:.3f}"]
    if not has_audio:
        cmd += ["-f", "lavfi", "-t", f"{duration:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]

    # Fill the vertical frame: scale until both sides cover it, then crop the centre.
    video = [f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos",
             f"crop={width}:{height}", "setsar=1", f"fps={fps}", "format=yuv420p"]
    if ass:
        video.append(f"ass={ass}")
    if safe_zones:
        top, bottom = int(height * textlayout.SAFE_TOP), int(height * textlayout.SAFE_BOTTOM)
        video += [f"drawbox=x=0:y=0:w=iw:h={top}:color=red@0.25:t=fill",
                  f"drawbox=x=0:y=ih-{bottom}:w=iw:h={bottom}:color=red@0.25:t=fill"]
    audio_in = "0:a:0" if has_audio else "1:a:0"
    graph = (f"[0:v:0]{','.join(video)}[v];"
             f"[{audio_in}]aresample=48000,aformat=sample_fmts=s16:channel_layouts=stereo,"
             f"apad,atrim=0:{duration:.6f},asetpts=N/SR/TB[a]")
    cmd += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-frames:v", str(seg.frames),
            "-c:v", "libx264", "-preset", "veryfast" if draft else "medium", "-crf", "27" if draft else "18",
            "-pix_fmt", "yuv420p", "-r", str(fps), "-g", str(fps * 2), "-c:a", "pcm_s16le", str(out)]
    return cmd


def render(project: Project, output: str | Path | None = None, draft: bool = False, safe_zones: bool = False,
           progress: Progress | None = None) -> tuple[Path, Timeline]:
    if not have("ffmpeg"):
        raise ExportError("ffmpeg nicht gefunden (sudo apt install ffmpeg).")
    say = progress or (lambda _fraction, _message: None)
    timeline = plan(project)
    if not timeline.segments:
        raise ExportError("Das Projekt enthält keine Shots.")

    work = project.path / ".cache" / "render"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        count = len(timeline.segments)
        names = []
        for number, seg in enumerate(timeline.segments):
            say(number / (count + 1), f"Shot {seg.index} von {count} wird gerendert …")
            text, size, center = _segment_text(seg, timeline)
            ass = None
            if text:
                ass = f"seg_{seg.index:02d}.ass"
                (work / ass).write_text(
                    ass_document(timeline, text, size, center, seg.frames / timeline.fps, fade=number > 0),
                    encoding="utf-8")
            name = f"seg_{seg.index:02d}.mkv"
            _run(_segment_command(seg, timeline, work / name, ass, draft, safe_zones), work, f"Shot {seg.index}")
            names.append(name)

        say(count / (count + 1), "Shots werden zusammengefügt, Ton wird gemischt …")
        (work / "list.txt").write_text("".join(f"file '{name}'\n" for name in names), encoding="utf-8")
        suffix = "-entwurf" if draft else ""
        target = Path(output).expanduser() if output else project.export_dir / f"{project.slug}{suffix}.mp4"
        target.parent.mkdir(parents=True, exist_ok=True)
        duration = timeline.duration
        has_sound = timeline.music is not None or any(
            s.kind == "video" and s.info.has_audio and timeline.clip_audio for s in timeline.segments)

        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt"]
        if timeline.music is not None:
            cmd += ["-i", str(timeline.music)]
            fade = min(1.5, duration / 4)
            # Music ducks under the original sound, fades out at the end; the mix is levelled for Instagram.
            graph = (f"[0:a]asplit[orig][key];"
                     f"[1:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                     f"volume={timeline.music_volume:.3f},atrim=0:{duration:.3f},"
                     f"afade=t=out:st={max(duration - fade, 0):.3f}:d={fade:.3f}[music];"
                     f"[music][key]sidechaincompress=threshold=0.02:ratio=5:attack=30:release=500[ducked];"
                     f"[orig][ducked]amix=inputs=2:duration=first:normalize=0,"
                     f"loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]")
            cmd += ["-filter_complex", graph, "-map", "0:v:0", "-map", "[a]"]
        elif has_sound:
            cmd += ["-filter_complex", "[0:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]",
                    "-map", "0:v:0", "-map", "[a]"]
        else:
            cmd += ["-map", "0:v:0", "-map", "0:a:0"]
        cmd += ["-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", f"{duration:.3f}",
                "-movflags", "+faststart", str(target.resolve())]
        _run(cmd, work, "Zusammenfügen")
        say(1.0, "Fertig.")
        return target, timeline
    finally:
        shutil.rmtree(work, ignore_errors=True)
