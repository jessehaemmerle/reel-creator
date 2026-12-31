import shutil
import subprocess

import pytest


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """Every test gets its own data and config directories and no credentials."""
    monkeypatch.setenv("REEL_CREATOR_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    for name in ("IG_ACCESS_TOKEN", "IG_USER_ID", "APIFY_TOKEN", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    """Small test footage: landscape with sound, short portrait, silent clip, photo, music."""
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    root = tmp_path_factory.mktemp("media")
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=4", "-f", "lavfi", "-i", "sine=f=440:d=4",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(root / "landscape.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=360x640:r=25:d=1.2", "-f", "lavfi", "-i", "sine=f=660:d=1.2",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(root / "short_portrait.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "smptebars=s=360x640:r=30:d=3", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", str(root / "silent.mp4"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc=s=800x600", "-frames:v", "1", str(root / "photo.jpg"))
    _ffmpeg("-f", "lavfi", "-i", "sine=f=220:d=30", "-c:a", "libmp3lame", str(root / "music.mp3"))
    return root


@pytest.fixture
def report():
    from reel_creator.analysis import analyze
    from reel_creator.providers import get_provider, hashtags_for_topic

    tags = hashtags_for_topic("Latte Art")
    posts = get_provider("demo").fetch(tags, 80, topic="Latte Art")
    return analyze(posts, "Latte Art", tags, "demo")


@pytest.fixture
def project(report):
    from reel_creator.project import Project
    from reel_creator.suggest.heuristic import generate_ideas

    idea = next(i for i in generate_ideas(report, 9) if i.format == "listicle")
    return Project.create(idea, topic="Latte Art")
