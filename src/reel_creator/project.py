"""A project is a folder: project.json, a clips/ directory, shotlist files, exports.

The folder is the interface for the creator: drop footage into clips/ named
after the shot number ("03_milch.mp4") and it is picked up automatically.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import config
from .media import AUDIO_EXT, MEDIA_EXT
from .models import ReelIdea

PROJECT_FILE = "project.json"
NUMBER_RE = re.compile(r"^(?:shot|clip|szene|s)?[\s_-]*0*(\d{1,3})(?!\d)", re.I)


class ProjectError(RuntimeError):
    pass


@dataclass
class Project:
    path: Path
    name: str
    idea: ReelIdea
    topic: str = ""
    created: str = ""
    width: int = 1080
    height: int = 1920
    fps: int = 30
    music: str = ""
    music_volume: float = 0.5
    clip_audio: bool = True  # keep the original sound of the footage
    text_overlays: bool = True
    notes: str = ""
    extra: dict = field(default_factory=dict)

    # -- persistence ------------------------------------------------------

    @property
    def clips_dir(self) -> Path:
        return self.path / "clips"

    @property
    def export_dir(self) -> Path:
        return self.path / "export"

    @property
    def slug(self) -> str:
        return self.path.name

    def to_dict(self) -> dict:
        return {
            "name": self.name, "topic": self.topic, "created": self.created, "width": self.width,
            "height": self.height, "fps": self.fps, "music": self.music, "music_volume": self.music_volume,
            "clip_audio": self.clip_audio, "text_overlays": self.text_overlays, "notes": self.notes,
            "idea": self.idea.to_dict(),
        }

    def save(self) -> None:
        self.path.mkdir(parents=True, exist_ok=True)
        self.clips_dir.mkdir(exist_ok=True)
        self.export_dir.mkdir(exist_ok=True)
        for i, shot in enumerate(self.idea.shots, start=1):
            shot.index = i
        tmp = self.path / (PROJECT_FILE + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path / PROJECT_FILE)

    @classmethod
    def load(cls, path: str | Path) -> "Project":
        path = Path(path).expanduser()
        if path.is_file():
            path = path.parent
        file = path / PROJECT_FILE
        if not file.is_file():
            # allow addressing a project by its folder name
            candidate = config.projects_dir() / str(path)
            if (candidate / PROJECT_FILE).is_file():
                path, file = candidate, candidate / PROJECT_FILE
            else:
                raise ProjectError(f"Kein Projekt gefunden: {path}")
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProjectError(f"project.json nicht lesbar: {exc}") from None
        idea = ReelIdea.from_dict(data.get("idea") or {"id": "x", "title": data.get("name", ""), "format": "other",
                                                      "format_name": "", "hook": "", "concept": "", "why": ""})
        return cls(
            path=path.resolve(), name=data.get("name") or idea.title, idea=idea, topic=data.get("topic", ""),
            created=data.get("created", ""), width=int(data.get("width", 1080)), height=int(data.get("height", 1920)),
            fps=int(data.get("fps", 30)), music=data.get("music", ""),
            music_volume=float(data.get("music_volume", 0.5)), clip_audio=bool(data.get("clip_audio", True)),
            text_overlays=bool(data.get("text_overlays", True)), notes=data.get("notes", ""),
        )

    @classmethod
    def create(cls, idea: ReelIdea, topic: str = "", base_dir: str | Path | None = None,
               name: str | None = None) -> "Project":
        base = Path(base_dir).expanduser() if base_dir else config.projects_dir()
        stem = f"{datetime.now():%Y-%m-%d}-{config.slugify(name or idea.title)}"
        path = base / stem
        counter = 2
        while path.exists():
            path = base / f"{stem}-{counter}"
            counter += 1
        project = cls(path=path.resolve(), name=name or idea.title, idea=idea, topic=topic,
                      created=datetime.now().isoformat(timespec="seconds"))
        project.save()
        from .shotlist import write_shotlists

        write_shotlists(project)
        return project

    # -- clips ------------------------------------------------------------

    def resolve(self, value: str) -> Path | None:
        """Absolute path for a stored clip/music reference."""
        if not value:
            return None
        path = Path(value).expanduser()
        return path if path.is_absolute() else (self.path / path)

    def _store(self, path: Path) -> str:
        """Paths inside the project are stored relative, so the folder can be moved."""
        try:
            return str(path.resolve().relative_to(self.path.resolve()))
        except ValueError:
            return str(path.resolve())

    def assign_clip(self, index: int, source: str | Path, copy: bool = False) -> str:
        shot = self.shot(index)
        source = Path(source).expanduser()
        if not source.is_file():
            raise ProjectError(f"Datei nicht gefunden: {source}")
        if source.suffix.lower() not in MEDIA_EXT:
            raise ProjectError(f"Dateityp nicht unterstützt: {source.suffix or source.name}")
        if copy and self.clips_dir.resolve() not in source.resolve().parents:
            self.clips_dir.mkdir(parents=True, exist_ok=True)
            target = self.clips_dir / f"{index:02d}_{config.slugify(source.stem, 'clip')}{source.suffix.lower()}"
            shutil.copy2(source, target)
            source = target
        shot.clip = self._store(source)
        shot.clip_in = 0.0
        return shot.clip

    def clear_clip(self, index: int) -> None:
        shot = self.shot(index)
        shot.clip = ""
        shot.clip_in = 0.0

    def shot(self, index: int):
        if not 1 <= index <= len(self.idea.shots):
            raise ProjectError(f"Shot {index} gibt es nicht (1–{len(self.idea.shots)}).")
        return self.idea.shots[index - 1]

    def scan_clips(self) -> list[str]:
        """Assign numbered files from clips/ ("03_name.mp4" -> shot 3). Returns messages."""
        messages: list[str] = []
        if not self.clips_dir.is_dir():
            return messages
        for shot in self.idea.shots:  # forget references to files that vanished
            target = self.resolve(shot.clip)
            if shot.clip and (target is None or not target.is_file()):
                messages.append(f"Shot {shot.index}: Datei fehlt, Zuordnung entfernt ({shot.clip}).")
                shot.clip = ""
        files = sorted(p for p in self.clips_dir.iterdir() if p.is_file() and p.suffix.lower() in MEDIA_EXT)
        for file in files:
            match = NUMBER_RE.match(file.name)
            if not match:
                continue
            index = int(match.group(1))
            if not 1 <= index <= len(self.idea.shots):
                messages.append(f"{file.name}: kein Shot {index} vorhanden.")
                continue
            shot = self.idea.shots[index - 1]
            stored = self._store(file)
            if shot.clip != stored and not shot.clip:
                shot.clip = stored
                shot.clip_in = 0.0
                messages.append(f"Shot {index}: {file.name} zugeordnet.")
        if not self.music:
            for file in sorted(self.path.iterdir()):
                if file.is_file() and file.suffix.lower() in AUDIO_EXT:
                    self.music = self._store(file)
                    messages.append(f"Musik: {file.name} übernommen.")
                    break
        return messages

    def progress(self) -> tuple[int, int]:
        filled = sum(1 for s in self.idea.shots if s.clip)
        return filled, len(self.idea.shots)


def list_projects() -> list[Project]:
    base = config.projects_dir()
    projects: list[Project] = []
    if base.is_dir():
        for folder in sorted(base.iterdir(), reverse=True):
            if (folder / PROJECT_FILE).is_file():
                try:
                    projects.append(Project.load(folder))
                except ProjectError:
                    continue
    return projects
