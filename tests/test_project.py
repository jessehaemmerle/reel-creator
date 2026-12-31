import csv
import io
import shutil

from reel_creator.project import Project, list_projects
from reel_creator.shotlist import to_csv, to_html, to_markdown
from reel_creator.timeline import plan


def test_create_writes_folder_and_shotlists(project):
    for name in ("project.json", "shotlist.md", "shotlist.csv", "shotlist.html", "clips", "export"):
        assert (project.path / name).exists()
    loaded = Project.load(project.path)
    assert loaded.to_dict() == project.to_dict()
    assert Project.load(project.slug).path == project.path, "projects can be addressed by folder name"
    assert [p.slug for p in list_projects()] == [project.slug]


def test_shotlist_content(project):
    project.idea.shots[1].on_screen_text = "Tipp <1> & mehr"
    markdown, html = to_markdown(project), to_html(project)
    assert "clips/01_hook.mp4" in markdown and project.idea.hook in markdown
    assert "Tipp &lt;1&gt; &amp; mehr" in html and "<1>" not in html
    rows = list(csv.reader(io.StringIO(to_csv(project))))
    assert len(rows) == len(project.idea.shots) + 1 and rows[1][0] == "1"


def test_numbered_files_in_clips_folder_are_assigned(project, media):
    shutil.copy(media / "landscape.mp4", project.clips_dir / "02_milch.mp4")
    shutil.copy(media / "silent.mp4", project.clips_dir / "shot3.mp4")
    shutil.copy(media / "photo.jpg", project.clips_dir / "99_zuviel.jpg")
    shutil.copy(media / "photo.jpg", project.clips_dir / "ohne_nummer.jpg")
    messages = project.scan_clips()
    shots = project.idea.shots
    assert shots[1].clip == "clips/02_milch.mp4" and shots[2].clip == "clips/shot3.mp4"
    assert not shots[0].clip
    assert any("kein Shot 99" in m for m in messages)
    (project.clips_dir / "02_milch.mp4").unlink()
    assert any("Datei fehlt" in m for m in project.scan_clips()) and not shots[1].clip


def test_timeline_shortens_shots_and_keeps_placeholders(project, media):
    project.idea.shots[0].duration = 3.0
    project.assign_clip(1, media / "short_portrait.mp4")  # 1.2 s of footage for a 3 s shot
    project.assign_clip(2, media / "photo.jpg")
    project.music = str(media / "music.mp3")
    timeline = plan(project)
    first, second, third = timeline.segments[:3]
    assert first.kind == "video" and first.frames == 36, "a short clip shortens the shot instead of freezing"
    assert second.kind == "image" and second.frames == round(project.idea.shots[1].duration * 30)
    assert third.kind == "placeholder" and third.start == first.frames + second.frames
    assert any("kürzer als geplant" in w for w in timeline.warnings)
    assert timeline.music is not None and timeline.frames == sum(s.frames for s in timeline.segments)


def test_broken_clip_becomes_placeholder_with_warning(project, tmp_path):
    bad = tmp_path / "kaputt.mp4"
    bad.write_bytes(b"not a video")
    project.idea.shots[0].clip = str(bad)
    timeline = plan(project)
    assert timeline.segments[0].kind == "placeholder" and "Shot 1" in timeline.warnings[0]
