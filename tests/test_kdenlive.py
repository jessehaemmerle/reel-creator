import json
import shutil
import subprocess
import xml.etree.ElementTree as ET

import pytest

from reel_creator import kdenlive
from reel_creator.timeline import plan


def props(element):
    return {p.get("name"): p.text or "" for p in element.findall("property")}


def frames(clock: str, fps: int = 30) -> int:
    hours, minutes, seconds = clock.split(":")
    return round((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * fps)


@pytest.fixture
def filled(project, media):
    project.assign_clip(1, media / "landscape.mp4")
    project.assign_clip(2, media / "short_portrait.mp4")
    project.assign_clip(3, media / "photo.jpg")
    project.assign_clip(4, media / "silent.mp4")
    project.music = str(media / "music.mp3")
    project.idea.shots[3].on_screen_text = "Scharf & <heiß>"
    project.save()
    return project


def test_document_structure(filled):
    timeline = plan(filled)
    root = ET.fromstring(kdenlive.build_xml(filled, timeline, bold_weight=75))
    assert root.tag == "mlt" and root.get("producer") == "main_bin"
    profile = root.find("profile")
    assert (profile.get("width"), profile.get("height"), profile.get("frame_rate_num")) == ("1080", "1920", "30")

    # every reference points to something defined earlier in the file (MLT reads top to bottom)
    defined = set()
    for element in root:
        for ref in element.iter():
            if ref.tag in ("entry", "track") and ref.get("producer"):
                assert ref.get("producer") in defined, f"{ref.get('producer')} used before definition"
        if element.get("id"):
            defined.add(element.get("id"))

    main_bin = root.find("playlist[@id='main_bin']")
    bin_props = props(main_bin)
    assert bin_props["kdenlive:docproperties.version"] == "1.1"
    sequence = next(t for t in root.findall("tractor") if "kdenlive:uuid" in props(t))
    seq = props(sequence)
    assert seq["kdenlive:uuid"] == bin_props["kdenlive:docproperties.activetimeline"]
    assert len(sequence.findall("track")) == 5  # black + 2 audio + 2 video
    last = root.findall("tractor")[-1]
    assert props(last)["kdenlive:projectTractor"] == "1"
    assert last.find("track").get("producer") == sequence.get("id")

    # bin ids are unique and every timeline entry refers to an existing bin clip
    bin_ids = [props(el)["kdenlive:id"] for el in root if el.tag in ("producer", "chain")
               and "kdenlive:id" in props(el) and "set.test_audio" not in props(el)]
    assert len(bin_ids) == len(set(bin_ids))
    for playlist in root.findall("playlist"):
        if playlist.get("id") == "main_bin":
            continue
        for entry in playlist.findall("entry"):
            assert props(entry)["kdenlive:id"] in bin_ids

    guides = json.loads(seq["kdenlive:sequenceproperties.guides"])
    assert [g["pos"] for g in guides] == [s.start for s in timeline.segments]
    assert guides[-1]["comment"].endswith("CLIP FEHLT") and guides[-1]["type"] == 8
    groups = json.loads(seq["kdenlive:sequenceproperties.groups"])
    assert len(groups) == 2, "the two clips with sound are grouped with their audio"


def test_tracks_match_the_timeline(filled):
    timeline = plan(filled)
    root = ET.fromstring(kdenlive.build_xml(filled, timeline, bold_weight=75))
    tracks = {props(t)["kdenlive:track_name"]: t for t in root.findall("tractor") if "kdenlive:track_name" in props(t)}
    playlists = {p.get("id"): p for p in root.findall("playlist")}

    def length(name):
        total = 0
        for item in playlists[tracks[name].find("track").get("producer")]:
            if item.tag == "entry":
                total += frames(item.get("out")) - frames(item.get("in")) + 1
            elif item.tag == "blank":
                total += frames(item.get("length"))
        return total

    assert length("Clips") == timeline.frames
    assert length("Text") == timeline.frames
    assert length("Musik") == timeline.frames
    clips = playlists[tracks["Clips"].find("track").get("producer")].findall("entry")
    assert len(clips) == len(timeline.segments)
    services = [[props(f).get("mlt_service") for f in entry.findall("filter")] for entry in clips]
    assert services[0] == ["qtblend"], "landscape footage gets a fill transform"
    assert services[1] == [], "9:16 footage needs none"
    rect = props(clips[0].find("filter"))["rect"].split("=")[1].split()
    assert float(rect[3]) == 1920 and float(rect[2]) > 1080 and float(rect[0]) < 0

    titles = [el for el in root.findall("producer") if props(el).get("mlt_service") == "kdenlivetitle"]
    assert len(titles) == len(timeline.segments)
    inner = ET.fromstring(next(props(t)["xmldata"] for t in titles if "Scharf" in props(t)["xmldata"]))
    assert inner.find("item/content").text == "Scharf & <heiß>"
    assert inner.find("item/content").get("font-weight") == "75"


def test_empty_project_still_opens_as_storyboard(project):
    path, timeline = kdenlive.write_project(project, bold_weight=700)
    root = ET.parse(path).getroot()
    assert timeline.placeholders == len(project.idea.shots)
    colors = [el for el in root.findall("producer") if props(el).get("kdenlive:clipname", "").startswith("Platzhalter (")]
    assert len(colors) == 1
    assert "font-weight=\"700\"" in path.read_text(encoding="utf-8").replace("&quot;", '"')


@pytest.mark.skipif(not (shutil.which("melt") and shutil.which("xvfb-run")), reason="melt/xvfb not installed")
def test_melt_renders_the_project(filled, tmp_path):
    path, timeline = kdenlive.write_project(filled, bold_weight=75)
    out = tmp_path / "melt.mp4"
    result = subprocess.run(["xvfb-run", "-a", "melt", str(path), "-consumer", f"avformat:{out}", "vcodec=libx264",
                             "preset=ultrafast", "acodec=aac"], capture_output=True, text=True, timeout=600)
    assert out.is_file(), result.stderr[-800:]
    assert "failed to load" not in result.stderr
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                            "stream=nb_read_frames,width,height", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True)
    width, height, count = probe.stdout.strip().split(",")
    assert (width, height) == ("1080", "1920")
    assert abs(int(count) - timeline.frames) <= 1
