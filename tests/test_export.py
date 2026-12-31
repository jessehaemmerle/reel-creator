import subprocess

import pytest

from reel_creator import export
from reel_creator.timeline import plan


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-show_entries",
                          "stream=codec_type,codec_name,width,height,nb_read_frames,sample_rate", "-of", "json",
                          str(path)], capture_output=True, text=True, check=True).stdout
    import json

    streams = json.loads(out)["streams"]
    return ({s["codec_type"]: s for s in streams})


def mean_volume(path):
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "volumedetect", "-vn", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return float(out.split("mean_volume:")[1].split("dB")[0])


def test_render_mixed_project(project, media):
    project.assign_clip(1, media / "landscape.mp4")
    project.assign_clip(2, media / "short_portrait.mp4")
    project.assign_clip(3, media / "photo.jpg")
    project.music = str(media / "music.mp3")
    project.save()
    messages = []
    path, timeline = export.render(project, draft=True, progress=lambda f, m: messages.append((f, m)))
    streams = probe(path)
    video, audio = streams["video"], streams["audio"]
    assert (video["codec_name"], video["width"], video["height"]) == ("h264", 1080, 1920)
    assert int(video["nb_read_frames"]) == timeline.frames == plan(project).frames
    assert audio["codec_name"] == "aac" and audio["sample_rate"] == "48000"
    assert mean_volume(path) > -40, "music and clip sound are audible"
    assert path.name.endswith("-entwurf.mp4") and path.parent == project.export_dir
    assert messages[0][0] == 0 and messages[-1][0] == 1.0
    assert not (project.path / ".cache" / "render").exists(), "intermediate files are cleaned up"


def test_render_storyboard_without_any_footage(project):
    path, timeline = export.render(project, draft=True, safe_zones=True)
    streams = probe(path)
    assert int(streams["video"]["nb_read_frames"]) == timeline.frames
    assert timeline.placeholders == len(project.idea.shots)
    assert mean_volume(path) < -80, "no sound sources means silence"


def test_text_survives_special_characters(project):
    project.idea.shots[0].on_screen_text = "50% {besser}: 'ja' \\ nein\nZeile 2; a=b, [x]"
    path, _ = export.render(project, draft=True)
    assert path.stat().st_size > 10_000


def test_failing_shot_is_named(project, media, monkeypatch):
    project.assign_clip(1, media / "landscape.mp4")
    real = export._segment_command

    def broken(seg, *args, **kwargs):
        cmd = real(seg, *args, **kwargs)
        return cmd[:-1] + ["/nonexistent-dir/out.mkv"] if seg.index == 2 else cmd

    monkeypatch.setattr(export, "_segment_command", broken)
    with pytest.raises(export.ExportError, match="Shot 2"):
        export.render(project, draft=True)
    assert not (project.path / ".cache" / "render").exists()
