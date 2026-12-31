"""Write a Kdenlive project (document version 1.1, Kdenlive 23.04 and newer).

A .kdenlive file is MLT XML plus ``kdenlive:*`` properties. The layout
produced here mirrors what Kdenlive itself saves:

* bin clips (``main_bin`` playlist) with a ``kdenlive:id`` each,
* one tractor per timeline track, each holding two playlists,
* a sequence tractor (the timeline) that is itself a bin clip,
* a final ``kdenlive:projectTractor`` wrapping the sequence.

Tracks, bottom to top:  A2 music · A1 clip sound · V1 footage · V2 text.
Shots without footage become a dark placeholder with the shot instructions
on it, and every shot gets a timeline guide, so the project can be opened
and understood before a single clip exists.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path

from . import __version__, textlayout
from .media import MediaInfo, have, probe
from .project import Project
from .suggest.formats import ROLE_NAMES
from .timeline import Segment, Timeline, plan

MLT_VERSION = "7.22.0"
PLACEHOLDER_COLOR = "0x23212bff"
GUIDE_FILLED, GUIDE_OPEN = 2, 8  # Kdenlive's default categories: teal / red

GUIDE_CATEGORIES = [
    ("#9b59b6", "Category 1"), ("#3daee9", "Category 2"), ("#1abc9c", "Gefüllt"), ("#1cdc9a", "Category 4"),
    ("#c9ce3b", "Category 5"), ("#fdbc4b", "Category 6"), ("#f39c1f", "Category 7"), ("#f47750", "Category 8"),
    ("#da4453", "Clip fehlt"),
]


def kdenlive_version() -> tuple[int, int] | None:
    """(major, minor) of the installed Kdenlive, if any."""
    if not have("kdenlive"):
        return None
    try:
        out = subprocess.run(["kdenlive", "--version"], capture_output=True, text=True, timeout=20,
                             env={"QT_QPA_PLATFORM": "offscreen", "PATH": "/usr/bin:/bin:/usr/local/bin",
                                  "HOME": str(Path.home())}).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"(\d+)\.(\d+)", out)
    return (int(match.group(1)), int(match.group(2))) if match else None


def file_hash(path: Path) -> str:
    """Kdenlive's clip hash: MD5 of the file, or of its first and last megabyte if it is larger than 2 MB."""
    size = path.stat().st_size
    with path.open("rb") as fh:
        if size > 2_000_000:
            data = fh.read(1_000_000)
            fh.seek(size - 1_000_000)
            data += fh.read()
        else:
            data = fh.read()
    return hashlib.md5(data).hexdigest()


class _Builder:
    def __init__(self, project: Project, timeline: Timeline, bold_weight: int):
        self.project = project
        self.tl = timeline
        self.fps = timeline.fps
        self.bold = bold_weight
        self.uuid = "{" + str(uuid.uuid4()) + "}"
        self.root = ET.Element("mlt", {"LC_NUMERIC": "C", "producer": "main_bin", "version": MLT_VERSION,
                                       "root": str(project.path)})
        self.bin_entries: list[tuple[str, int]] = []  # (producer id, length in frames)
        self.next_id = 4  # 2 = "Sequences" folder, 3 = the sequence itself
        self.counter = {"producer": 0, "chain": 0, "playlist": 0, "tractor": 0, "filter": 0, "transition": 0}
        self.font = textlayout.pick_font()
        self.folders = {"clips": 0, "text": 0, "placeholder": 0}
        self.simple_ids: dict[str, int] = {}  # producer id -> bin id

    # -- small helpers ----------------------------------------------------

    def tc(self, frames: int) -> str:
        ms = round(max(frames, 0) * 1000 / self.fps)
        seconds, ms = divmod(ms, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{ms:03d}"

    def smpte(self, frames: int) -> str:
        seconds, frame = divmod(frames, self.fps)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{frame:02d}"

    def uid(self, kind: str) -> str:
        value = f"{kind}{self.counter[kind]}"
        self.counter[kind] += 1
        return value

    @staticmethod
    def prop(parent: ET.Element, name: str, value) -> None:
        element = ET.SubElement(parent, "property", {"name": name})
        if value not in (None, ""):
            element.text = str(value)

    def props(self, parent: ET.Element, values: dict) -> None:
        for name, value in values.items():
            self.prop(parent, name, value)

    def new_bin_id(self) -> int:
        value = self.next_id
        self.next_id += 1
        return value

    def folder(self, key: str) -> int:
        if not self.folders[key]:
            self.folders[key] = self.new_bin_id()
        return self.folders[key]

    # -- bin clips --------------------------------------------------------

    def av_props(self, path: Path, info: MediaInfo, bin_id: int, length: int) -> dict:
        return {
            "length": length, "eof": "pause", "resource": str(path), "mlt_service": "avformat-novalidate",
            "seekable": 1, "kdenlive:clipname": "", "kdenlive:clip_type": 3 if info.has_audio and info.kind == "video"
            else (1 if info.kind == "audio" else 2), "kdenlive:folderid": self.folder("clips"),
            "kdenlive:id": bin_id, "mute_on_pause": 0, "kdenlive:file_size": path.stat().st_size,
            "kdenlive:file_hash": file_hash(path),
        }

    def add_av(self, path: Path, info: MediaInfo) -> dict:
        """Register a video/audio file: one bin chain plus track-specific copies made on demand."""
        length = max(1, int(info.duration * self.fps))
        bin_id = self.new_bin_id()
        chain = ET.SubElement(self.root, "chain", {"id": self.uid("chain"), "out": self.tc(length - 1)})
        self.props(chain, self.av_props(path, info, bin_id, length))
        self.bin_entries.append((chain.get("id"), length))
        return {"path": path, "info": info, "bin_id": bin_id, "length": length, "copies": {}}

    def av_copy(self, clip: dict, kind: str) -> str:
        """Timeline instance of an AV clip: video tracks mute the audio, audio tracks blank the image."""
        if kind not in clip["copies"]:
            chain = ET.Element("chain", {"id": self.uid("chain"), "out": self.tc(clip["length"] - 1)})
            self.props(chain, self.av_props(clip["path"], clip["info"], clip["bin_id"], clip["length"]))
            self.props(chain, {"set.test_audio": 0 if kind == "audio" else 1,
                               "set.test_image": 1 if kind == "audio" else 0})
            clip["copies"][kind] = chain
        return clip["copies"][kind].get("id")

    def add_simple(self, values: dict, length: int, name: str, clip_type: int, folder: str) -> str:
        """Colour, image and title clips: one producer shared by bin and timeline."""
        producer = ET.SubElement(self.root, "producer", {"id": self.uid("producer"), "in": self.tc(0),
                                                         "out": self.tc(length - 1)})
        base = {"length": length, "eof": "pause", "aspect_ratio": 1}
        base.update(values)
        folder_id = self.folder(folder)
        bin_id = self.new_bin_id()
        base.update({"kdenlive:clipname": name, "kdenlive:duration": self.smpte(length),
                     "kdenlive:folderid": folder_id, "kdenlive:id": bin_id, "kdenlive:clip_type": clip_type})
        self.props(producer, base)
        self.simple_ids[producer.get("id")] = bin_id
        self.bin_entries.append((producer.get("id"), length))
        return producer.get("id")

    def title_xml(self, text: str, size: int, length: int, center_y: float) -> str:
        """Kdenlive title clip content: centred, outlined text. Lines are wrapped here."""
        width, height = self.tl.width, self.tl.height
        box_x, _, box_w, _ = textlayout.safe_box(width, height)
        lines = textlayout.wrap(text, size, box_w)
        line_height = size * 1.28
        box_h = line_height * len(lines) + size * 0.3
        y = max(height * textlayout.SAFE_TOP, center_y - box_h / 2)
        root = ET.Element("kdenlivetitle", {"duration": str(length), "LC_NUMERIC": "C", "width": str(width),
                                            "height": str(height), "out": str(length - 1)})
        item = ET.SubElement(root, "item", {"type": "QGraphicsTextItem", "z-index": "0"})
        position = ET.SubElement(item, "position", {"x": str(box_x), "y": f"{y:.0f}"})
        ET.SubElement(position, "transform").text = "1,0,0,0,1,0,0,0,1"
        content = ET.SubElement(item, "content", {
            "font": self.font, "font-weight": str(self.bold), "font-pixel-size": str(size), "font-italic": "0",
            "font-underline": "0", "letter-spacing": "0", "font-color": "255,255,255,255",
            "font-outline": str(max(3, size // 14)), "font-outline-color": "0,0,0,255",
            "shadow": f"1;#b4000000;{max(4, size // 12)};0;{max(3, size // 18)}", "typewriter": "0;2;1;0;0",
            "alignment": "4", "box-width": f"{box_w}", "box-height": f"{box_h:.0f}",
        })
        content.text = "\n".join(lines)
        ET.SubElement(root, "startviewport", {"rect": f"0,0,{width},{height}"})
        ET.SubElement(root, "endviewport", {"rect": f"0,0,{width},{height}"})
        ET.SubElement(root, "background", {"color": "0,0,0,0"})
        return ET.tostring(root, encoding="unicode")

    def add_title(self, text: str, size: int, length: int, name: str, center_y: float, folder: str) -> str:
        return self.add_simple({
            "resource": "", "mlt_service": "kdenlivetitle", "xmldata": self.title_xml(text, size, length, center_y),
            "meta.media.width": self.tl.width, "meta.media.height": self.tl.height, "force_reload": 0,
            "kdenlive:transparency": 1,
        }, length, name, 6, folder)

    # -- timeline ---------------------------------------------------------

    def cover_filter(self, info: MediaInfo) -> ET.Element | None:
        """Transform effect that scales footage to fill the vertical frame (centre crop)."""
        width, height = self.tl.width, self.tl.height
        if not info.width or not info.height:
            return None
        if abs(info.width / info.height - width / height) < 0.01:
            return None
        scale = max(width / info.width, height / info.height)
        w, h = info.width * scale, info.height * scale
        rect = f"{(width - w) / 2:.2f} {(height - h) / 2:.2f} {w:.2f} {h:.2f} 1.000000"
        element = ET.Element("filter", {"id": self.uid("filter")})
        self.props(element, {"rotate_center": 1, "mlt_service": "qtblend", "kdenlive_id": "qtblend",
                             "compositing": 0, "distort": 0, "rect": f"00:00:00.000={rect}", "rotation": 0,
                             "kdenlive:collapsed": 0})
        return element

    def entry(self, playlist: ET.Element, producer: str, in_frame: int, frames: int, bin_id: int | str) -> ET.Element:
        element = ET.SubElement(playlist, "entry", {"producer": producer, "in": self.tc(in_frame),
                                                    "out": self.tc(in_frame + frames - 1)})
        self.prop(element, "kdenlive:id", bin_id)
        return element

    def audio_filters(self, parent: ET.Element, with_level: bool = True) -> None:
        volume = ET.SubElement(parent, "filter", {"id": self.uid("filter")})
        self.props(volume, {"window": 75, "max_gain": "20dB", "mlt_service": "volume", "internal_added": 237,
                            "disable": 1})
        panner = ET.SubElement(parent, "filter", {"id": self.uid("filter")})
        self.props(panner, {"channel": -1, "mlt_service": "panner", "internal_added": 237, "start": 0.5,
                            "disable": 1})
        if with_level:
            level = ET.SubElement(parent, "filter", {"id": self.uid("filter")})
            self.props(level, {"iec_scale": 0, "mlt_service": "audiolevel", "peak": 1, "disable": 1})

    def track(self, playlist: ET.Element, audio: bool, name: str) -> str:
        """Wrap a filled playlist and an empty partner playlist into a track tractor."""
        partner = ET.Element("playlist", {"id": self.uid("playlist")})
        if audio:
            self.prop(playlist, "kdenlive:audio_track", 1)
            self.prop(partner, "kdenlive:audio_track", 1)
        self.root.append(playlist)
        self.root.append(partner)
        tractor = ET.SubElement(self.root, "tractor", {"id": self.uid("tractor"), "in": self.tc(0),
                                                       "out": self.tc(max(self.tl.frames - 1, 0))})
        if audio:
            self.prop(tractor, "kdenlive:audio_track", 1)
        self.props(tractor, {"kdenlive:trackheight": 67, "kdenlive:timeline_active": 1, "kdenlive:collapsed": 0,
                             "kdenlive:track_name": name, "kdenlive:thumbs_format": None, "kdenlive:audio_rec": None})
        hide = "video" if audio else "audio"
        ET.SubElement(tractor, "track", {"hide": hide, "producer": playlist.get("id")})
        ET.SubElement(tractor, "track", {"hide": hide, "producer": partner.get("id")})
        if audio:
            self.audio_filters(tractor)
        return tractor.get("id")

    def build(self) -> ET.Element:
        tl, fps = self.tl, self.fps
        width, height = tl.width, tl.height
        total = max(tl.frames, 1)

        ET.SubElement(self.root, "profile", {
            "frame_rate_num": str(fps), "frame_rate_den": "1", "width": str(width), "height": str(height),
            "progressive": "1", "sample_aspect_num": "1", "sample_aspect_den": "1",
            "display_aspect_num": str(width // math.gcd(width, height)),
            "display_aspect_den": str(height // math.gcd(width, height)), "colorspace": "709",
            "description": f"Vertical {width}x{height} {fps} fps",
        })

        # ---- bin clips ---------------------------------------------------
        av_clips: dict[Path, dict] = {}
        images: dict[Path, str] = {}
        for seg in tl.segments:
            if seg.kind == "video" and seg.source not in av_clips:
                av_clips[seg.source] = self.add_av(seg.source, seg.info)
            elif seg.kind == "image" and seg.source not in images:
                images[seg.source] = self.add_simple(
                    {"resource": str(seg.source), "mlt_service": "qimage", "ttl": 25,
                     "kdenlive:file_hash": file_hash(seg.source), "kdenlive:file_size": seg.source.stat().st_size},
                    max(seg.frames, fps * 5), seg.source.name, 5, "clips")
        music = None
        if tl.music is not None:
            music = self.add_av(tl.music, probe(tl.music))

        placeholder = None
        if tl.placeholders:
            placeholder = self.add_simple({"resource": PLACEHOLDER_COLOR, "mlt_service": "color",
                                           "mlt_image_format": "rgba"},
                                          max(s.frames for s in tl.segments), "Platzhalter (Clip fehlt)", 4,
                                          "placeholder")

        # ---- playlists ---------------------------------------------------
        video_pl = ET.Element("playlist", {"id": self.uid("playlist")})
        text_pl = ET.Element("playlist", {"id": self.uid("playlist")})
        sound_pl = ET.Element("playlist", {"id": self.uid("playlist")})
        music_pl = ET.Element("playlist", {"id": self.uid("playlist")})
        groups, guides = [], []
        sound_gap = text_gap = 0
        for seg in tl.segments:
            label = f"{seg.index:02d} {ROLE_NAMES.get(seg.shot.role, seg.shot.role)}"
            has_sound = False
            if seg.kind == "video":
                clip = av_clips[seg.source]
                element = self.entry(video_pl, self.av_copy(clip, "video"), seg.in_frame, seg.frames, clip["bin_id"])
                cover = self.cover_filter(seg.info)
                if cover is not None:
                    element.append(cover)
                has_sound = tl.clip_audio and seg.info.has_audio
                if has_sound:
                    if sound_gap:
                        ET.SubElement(sound_pl, "blank", {"length": self.tc(sound_gap)})
                        sound_gap = 0
                    self.entry(sound_pl, self.av_copy(clip, "audio"), seg.in_frame, seg.frames, clip["bin_id"])
                    # Keep picture and sound together when the clip is moved (A1 is track 1, V1 track 2).
                    groups.append({"type": "AVSplit", "children": [
                        {"data": f"2:{seg.start}", "leaf": "clip", "type": "Leaf"},
                        {"data": f"1:{seg.start}", "leaf": "clip", "type": "Leaf"}]})
            elif seg.kind == "image":
                element = self.entry(video_pl, images[seg.source], 0, seg.frames,
                                     self.simple_ids[images[seg.source]])
                cover = self.cover_filter(seg.info)
                if cover is not None:
                    element.append(cover)
            else:
                self.entry(video_pl, placeholder, 0, seg.frames, self.simple_ids[placeholder])
            if not has_sound:
                sound_gap += seg.frames

            # text track: the planned overlay, or shooting instructions on placeholders
            title = None
            if seg.kind == "placeholder":
                parts = [f"SHOT {seg.index} · {ROLE_NAMES.get(seg.shot.role, seg.shot.role).upper()}"]
                if seg.shot.description:
                    parts.append(seg.shot.description)
                if seg.shot.framing:
                    parts.append(f"Einstellung: {seg.shot.framing}")
                if seg.text:
                    parts.append(f"Text: „{seg.text}“")
                title = self.add_title("\n\n".join(parts), int(46 * width / 1080), seg.frames,
                                       f"Platzhalter {label}", height * 0.45, "placeholder")
            elif seg.text:
                size = textlayout.font_size(seg.text, width, seg.shot.role)
                title = self.add_title(seg.text, size, seg.frames, f"Text {label}", height * 0.30, "text")
            if title:
                if text_gap:
                    ET.SubElement(text_pl, "blank", {"length": self.tc(text_gap)})
                    text_gap = 0
                self.entry(text_pl, title, 0, seg.frames, self.simple_ids[title])
            else:
                text_gap += seg.frames
            guides.append({"comment": label + (" – CLIP FEHLT" if seg.kind == "placeholder" else ""),
                           "pos": seg.start, "type": GUIDE_OPEN if seg.kind == "placeholder" else GUIDE_FILLED})

        if music is not None:
            frames = min(music["length"], total)
            element = self.entry(music_pl, self.av_copy(music, "audio"), 0, frames, music["bin_id"])
            gain = min(max(tl.music_volume, 0.01), 2.0)
            volume = ET.SubElement(element, "filter", {"id": self.uid("filter")})
            self.props(volume, {"window": 75, "max_gain": "20dB", "level": f"00:00:00.000={20 * math.log10(gain):.2f}",
                                "mlt_service": "volume", "kdenlive_id": "volume", "kdenlive:collapsed": 0})

        # Timeline copies of AV clips have to be defined before the playlists that use them.
        for clip in list(av_clips.values()) + ([music] if music else []):
            for chain in clip["copies"].values():
                self.root.append(chain)

        black = ET.SubElement(self.root, "producer", {"id": self.uid("producer"), "in": self.tc(0),
                                                      "out": self.tc(total - 1)})
        self.props(black, {"length": 2147483647, "eof": "continue", "resource": "black", "aspect_ratio": 1,
                           "mlt_service": "color", "kdenlive:playlistid": "black_track", "mlt_image_format": "rgba",
                           "set.test_audio": 0})

        tracks = [
            self.track(music_pl, True, "Musik"),
            self.track(sound_pl, True, "Originalton"),
            self.track(video_pl, False, "Clips"),
            self.track(text_pl, False, "Text"),
        ]

        # ---- sequence (the timeline) ------------------------------------
        sequence = ET.SubElement(self.root, "tractor", {"id": self.uid("tractor"), "in": self.tc(0),
                                                        "out": self.tc(total - 1)})
        self.props(sequence, {
            "kdenlive:duration": self.smpte(total), "kdenlive:maxduration": total,
            "kdenlive:clipname": self.project.name[:80] or "Reel", "kdenlive:description": None,
            "kdenlive:uuid": self.uuid, "kdenlive:producer_type": 17, "kdenlive:id": 3, "kdenlive:clip_type": 0,
            "kdenlive:folderid": 2,
            "kdenlive:sequenceproperties.activeTrack": 2, "kdenlive:sequenceproperties.audioChannels": 2,
            "kdenlive:sequenceproperties.audioTarget": 1, "kdenlive:sequenceproperties.disablepreview": 0,
            "kdenlive:sequenceproperties.documentuuid": self.uuid, "kdenlive:sequenceproperties.hasAudio": 1,
            "kdenlive:sequenceproperties.hasVideo": 1, "kdenlive:sequenceproperties.position": 0,
            "kdenlive:sequenceproperties.scrollPos": 0, "kdenlive:sequenceproperties.tracks": len(tracks),
            "kdenlive:sequenceproperties.tracksCount": len(tracks), "kdenlive:sequenceproperties.verticalzoom": 1,
            "kdenlive:sequenceproperties.videoTarget": 2, "kdenlive:sequenceproperties.zonein": 0,
            "kdenlive:sequenceproperties.zoneout": 75,
            # timeline zoom: short reels open zoomed in far enough to read the clip names
            "kdenlive:sequenceproperties.zoom": 5 if total <= 15 * fps else 6 if total <= 45 * fps else 7,
            "kdenlive:sequenceproperties.groups": json.dumps(groups, indent=4) + "\n",
            "kdenlive:sequenceproperties.guides": json.dumps(guides, indent=4, ensure_ascii=False) + "\n",
        })
        ET.SubElement(sequence, "track", {"producer": black.get("id")})
        for track in tracks:
            ET.SubElement(sequence, "track", {"producer": track})
        for index in (1, 2):  # audio tracks are mixed down
            transition = ET.SubElement(sequence, "transition", {"id": self.uid("transition")})
            self.props(transition, {"a_track": 0, "b_track": index, "mlt_service": "mix", "kdenlive_id": "mix",
                                    "internal_added": 237, "always_active": 1, "accepts_blanks": 1, "sum": 1})
        for index in (3, 4):  # video tracks are composited over what lies below
            transition = ET.SubElement(sequence, "transition", {"id": self.uid("transition")})
            self.props(transition, {"a_track": 0, "b_track": index, "compositing": 0, "distort": 0,
                                    "rotate_center": 0, "mlt_service": "qtblend", "kdenlive_id": "qtblend",
                                    "internal_added": 237, "always_active": 1})
        self.audio_filters(sequence, with_level=False)

        # ---- bin ---------------------------------------------------------
        main_bin = ET.SubElement(self.root, "playlist", {"id": "main_bin"})
        self.prop(main_bin, "kdenlive:folder.-1.2", "Sequences")
        for key, name in (("clips", "Clips"), ("text", "Texte"), ("placeholder", "Platzhalter")):
            if self.folders[key]:
                self.prop(main_bin, f"kdenlive:folder.-1.{self.folders[key]}", name)
        categories = [{"color": color, "comment": comment, "index": i}
                      for i, (color, comment) in enumerate(GUIDE_CATEGORIES)]
        self.props(main_bin, {
            "kdenlive:docproperties.activetimeline": self.uuid, "kdenlive:docproperties.audioChannels": 2,
            "kdenlive:docproperties.binsort": 100, "kdenlive:docproperties.compositing": 1,
            "kdenlive:docproperties.documentid": int(uuid.uuid4().int % 10**13),
            "kdenlive:docproperties.enableTimelineZone": 0, "kdenlive:docproperties.enableexternalproxy": 0,
            "kdenlive:docproperties.enableproxy": 0, "kdenlive:docproperties.externalproxyparams": None,
            "kdenlive:docproperties.generateimageproxy": 0, "kdenlive:docproperties.generateproxy": 0,
            "kdenlive:docproperties.guidesCategories": json.dumps(categories, indent=4, ensure_ascii=False) + "\n",
            "kdenlive:docproperties.kdenliveversion": "23.08.5",
            "kdenlive:docproperties.opensequences": self.uuid,
            "kdenlive:docproperties.previewextension": None, "kdenlive:docproperties.previewparameters": None,
            "kdenlive:docproperties.profile": f"vertical_hd_{fps}" if (width, height) == (1080, 1920)
            and fps in (30, 60) else "custom",
            "kdenlive:docproperties.proxyextension": None, "kdenlive:docproperties.proxyimageminsize": 2000,
            "kdenlive:docproperties.proxyimagesize": 800, "kdenlive:docproperties.proxyminsize": 1000,
            "kdenlive:docproperties.proxyparams": None, "kdenlive:docproperties.proxyresize": 640,
            "kdenlive:docproperties.seekOffset": 30000, "kdenlive:docproperties.uuid": self.uuid,
            "kdenlive:docproperties.version": "1.1", "kdenlive:expandedFolders": None, "kdenlive:binZoom": 4,
            "kdenlive:documentnotes": f"Erzeugt mit reel-creator {__version__}. Shotlist: shotlist.html",
            "xml_retain": 1,
        })
        for producer_id, length in self.bin_entries:
            ET.SubElement(main_bin, "entry", {"producer": producer_id, "in": self.tc(0), "out": self.tc(length - 1)})
        ET.SubElement(main_bin, "entry", {"producer": sequence.get("id"), "in": self.tc(0),
                                          "out": self.tc(total - 1)})

        project_tractor = ET.SubElement(self.root, "tractor", {"id": self.uid("tractor"), "in": self.tc(0),
                                                               "out": self.tc(total - 1)})
        self.prop(project_tractor, "kdenlive:projectTractor", 1)
        ET.SubElement(project_tractor, "track", {"producer": sequence.get("id"), "in": self.tc(0),
                                                 "out": self.tc(total - 1)})
        return self.root


def build_xml(project: Project, timeline: Timeline | None = None, bold_weight: int | None = None) -> str:
    timeline = timeline or plan(project)
    if bold_weight is None:
        # Title clips store Qt font weights: Qt 5 (Kdenlive up to 23.08) uses 0-99, Qt 6 uses 100-900.
        version = kdenlive_version()
        bold_weight = 700 if version and version >= (24, 2) else 75
    root = _Builder(project, timeline, bold_weight).build()
    ET.indent(root, space=" ")
    return "<?xml version='1.0' encoding='utf-8'?>\n" + ET.tostring(root, encoding="unicode") + "\n"


def write_project(project: Project, output: str | Path | None = None, bold_weight: int | None = None
                  ) -> tuple[Path, Timeline]:
    timeline = plan(project)
    target = Path(output).expanduser() if output else project.path / f"{project.slug}.kdenlive"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(build_xml(project, timeline, bold_weight), encoding="utf-8")
    return target, timeline
