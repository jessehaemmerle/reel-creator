"""Local web interface: a small JSON API plus a static single-page app.

The server only listens on 127.0.0.1. Because any web page the user visits
could try to talk to a local port, every API call must carry a random
session token (issued in the served page) and a Host header naming this
machine; that blocks cross-site requests and DNS rebinding.
"""

from __future__ import annotations

import json
import mimetypes
import re
import secrets
import shutil
import subprocess
import threading
import traceback
import urllib.parse
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .. import __version__, config
from ..export import render
from ..kdenlive import kdenlive_version, write_project
from ..media import AUDIO_EXT, MEDIA_EXT, MediaError, have, probe
from ..models import Shot
from ..project import Project, ProjectError, list_projects
from ..providers import provider_status
from ..research import list_reports, load_ideas, load_report, run_research, save_ideas
from ..shotlist import clip_filename, write_shotlists
from ..suggest import llm, suggest
from ..suggest.formats import ROLE_NAMES
from ..timeline import plan

STATIC = Path(__file__).parent / "static"
MAX_UPLOAD = 8 * 1024**3
CHUNK = 1024 * 256


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# -- background jobs --------------------------------------------------------


class Jobs:
    """Long tasks (research, idea generation, rendering) run in threads and are polled."""

    def __init__(self) -> None:
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(self, kind: str, func) -> str:
        job_id = uuid.uuid4().hex[:12]
        job = {"id": job_id, "kind": kind, "status": "running", "messages": [], "progress": None,
               "result": None, "error": ""}
        with self._lock:
            self._jobs[job_id] = job

        def say(message: str) -> None:
            with self._lock:
                job["messages"].append(message)

        def set_progress(fraction: float, message: str) -> None:
            with self._lock:
                job["progress"] = round(fraction, 3)
                if not job["messages"] or job["messages"][-1] != message:
                    job["messages"].append(message)

        def run() -> None:
            try:
                result = func(say, set_progress)
                with self._lock:
                    job.update(status="done", result=result, progress=1.0)
            except Exception as exc:  # noqa: BLE001 - every failure must reach the user
                expected = isinstance(exc, (RuntimeError, FileNotFoundError, ValueError))
                if not expected:
                    traceback.print_exc()
                with self._lock:
                    job.update(status="error", error=str(exc) or exc.__class__.__name__)

        threading.Thread(target=run, daemon=True, name=f"job-{kind}").start()
        return job_id

    def get(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise ApiError("Auftrag nicht gefunden.", 404)
            return json.loads(json.dumps(job))


JOBS = Jobs()
PROJECT_LOCKS: dict[str, threading.Lock] = {}


def project_lock(slug: str) -> threading.Lock:
    return PROJECT_LOCKS.setdefault(slug, threading.Lock())


# -- serialisation ----------------------------------------------------------


REF_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def stored(folder: Path, ref: str) -> Path:
    """Path of a stored report/ideas file. Only names inside ``folder`` are accepted, never paths."""
    if not REF_RE.fullmatch(ref or ""):
        raise ApiError("Ungültige Recherche.", 404)
    path = folder / f"{ref}.json"
    if not path.is_file():
        raise ApiError("Recherche nicht gefunden.", 404)
    return path


def report_payload(ref: str) -> dict:
    report, path = load_report(stored(config.research_dir(), ref))
    data = report.to_dict()
    data.pop("posts", None)
    data["id"] = path.stem
    return data


def ideas_payload(ref: str) -> dict:
    try:
        ideas, data, _ = load_ideas(stored(config.ideas_dir(), ref))
    except ApiError:
        return {"ideas": [], "note": ""}
    return {"ideas": [i.to_dict() for i in ideas], "note": data.get("note", ""), "created": data.get("created", "")}


def safe_name(name: str, allowed: set[str]) -> str:
    name = Path(urllib.parse.unquote(name or "")).name
    suffix = Path(name).suffix.lower()
    if suffix not in allowed:
        raise ApiError(f"Dateityp „{suffix or name}“ wird nicht unterstützt.")
    return config.slugify(Path(name).stem, "datei") + suffix


def get_project(slug: str) -> Project:
    if not re.fullmatch(r"[A-Za-z0-9._-]+", slug) or slug.startswith("."):
        raise ApiError("Ungültiger Projektname.", 404)
    try:
        return Project.load(config.projects_dir() / slug)
    except ProjectError as exc:
        raise ApiError(str(exc), 404) from None


def project_summary(project: Project) -> dict:
    filled, total = project.progress()
    return {"slug": project.slug, "name": project.name, "topic": project.topic, "created": project.created,
            "filled": filled, "shots": total, "duration": project.idea.duration,
            "format_name": project.idea.format_name}


def project_payload(project: Project) -> dict:
    timeline = plan(project)
    segments = {seg.index: seg for seg in timeline.segments}
    shots = []
    for shot in project.idea.shots:
        seg = segments[shot.index]
        data = shot.to_dict()
        data.update({
            "role_name": ROLE_NAMES.get(shot.role, shot.role), "kind": seg.kind,
            "actual_duration": round(seg.frames / timeline.fps, 2), "start": round(seg.start / timeline.fps, 2),
            "suggested_file": clip_filename(shot), "clip_name": Path(shot.clip).name if shot.clip else "",
            "clip_duration": round(seg.info.duration, 2) if seg.info and seg.info.kind == "video" else None,
            "clip_size": f"{seg.info.width}×{seg.info.height}" if seg.info else "",
        })
        shots.append(data)
    exports = []
    if project.export_dir.is_dir():
        for file in sorted(project.export_dir.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True):
            exports.append({"name": file.name, "path": f"export/{file.name}", "size": file.stat().st_size,
                            "modified": file.stat().st_mtime})
    kdenlive_files = [f.name for f in sorted(project.path.glob("*.kdenlive"))]
    data = project_summary(project)
    data.update({
        "path": str(project.path), "clips_dir": str(project.clips_dir), "idea": project.idea.to_dict(),
        "shots": shots, "width": project.width, "height": project.height, "fps": project.fps,
        "music": Path(project.music).name if project.music else "", "music_volume": project.music_volume,
        "clip_audio": project.clip_audio, "text_overlays": project.text_overlays,
        "timeline_duration": round(timeline.duration, 2), "warnings": timeline.warnings,
        "placeholders": timeline.placeholders, "exports": exports, "kdenlive_files": kdenlive_files,
        "roles": ROLE_NAMES,
    })
    return data


def app_state() -> dict:
    ok, reason = llm.available()
    version = kdenlive_version()
    return {
        "version": __version__, "config": config.public_config(), "providers": provider_status(),
        "reports": list_reports(), "projects": [project_summary(p) for p in list_projects()],
        "tools": {"ffmpeg": have("ffmpeg"), "kdenlive": f"{version[0]}.{version[1]:02d}" if version else "",
                  "claude": ok, "claude_reason": reason},
        "data_home": str(config.data_home()),
    }


# -- request handling ---------------------------------------------------------


class Handler(BaseHTTPRequestHandler):
    server_version = "reel-creator"
    token = ""
    port = 0

    def log_message(self, *_args) -> None:  # keep the terminal quiet
        pass

    # ---- plumbing --------------------------------------------------------

    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data, status: int = 200) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _body_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 5 * 1024**2:
            raise ApiError("Anfrage zu groß.", 413)
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except ValueError:
            raise ApiError("Ungültiges JSON.") from None
        if not isinstance(data, dict):
            raise ApiError("Ungültige Anfrage.")
        return data

    def _receive_file(self, target: Path) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            raise ApiError("Leere Datei.")
        if length > MAX_UPLOAD:
            raise ApiError("Datei ist zu groß (max. 8 GB).", 413)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".part")
        remaining = length
        try:
            with tmp.open("wb") as fh:
                while remaining > 0:
                    chunk = self.rfile.read(min(CHUNK, remaining))
                    if not chunk:
                        raise ApiError("Übertragung abgebrochen.")
                    fh.write(chunk)
                    remaining -= len(chunk)
            tmp.replace(target)
        finally:
            tmp.unlink(missing_ok=True)

    def _authorised(self, query: dict) -> bool:
        host = (self.headers.get("Host") or "").lower()
        if host not in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            return False
        supplied = self.headers.get("X-Token") or (query.get("t") or [""])[0]
        return secrets.compare_digest(supplied, self.token)

    def _serve_file(self, path: Path) -> None:
        """Send a file, honouring single Range requests (needed to seek in the video player)."""
        size = path.stat().st_size
        start, end = 0, size - 1
        status = 200
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if match and (match.group(1) or match.group(2)):
            if match.group(1):
                start = int(match.group(1))
                end = min(int(match.group(2)), size - 1) if match.group(2) else size - 1
            else:
                start = max(size - int(match.group(2)), 0)
            if start > end or start >= size:
                self._send(416, b"", "text/plain", {"Content-Range": f"bytes */{size}"})
                return
            status = 206
        self.send_response(status)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as fh:
            fh.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = fh.read(min(CHUNK, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                remaining -= len(chunk)

    # ---- dispatch --------------------------------------------------------

    def _handle(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if not path.startswith("/api/"):
                if self.command not in ("GET", "HEAD"):
                    raise ApiError("Nicht erlaubt.", 405)
                return self._static(path)
            if not self._authorised(query):
                raise ApiError("Sitzung ungültig – bitte die Seite neu laden.", 403)
            parts = [p for p in path[5:].split("/") if p]
            self._api(self.command, parts, query)
        except ApiError as exc:
            self._drain()
            self._json({"error": str(exc)}, exc.status)
        except (ProjectError, MediaError, FileNotFoundError, ValueError) as exc:
            self._drain()
            self._json({"error": str(exc)}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._json({"error": f"Interner Fehler: {exc}"}, 500)

    def _drain(self) -> None:
        """After rejecting a request with a body, drop the connection instead of reading gigabytes."""
        if int(self.headers.get("Content-Length") or 0) > 0:
            self.close_connection = True

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = _handle

    def _static(self, path: str) -> None:
        if path in ("/", "/index.html"):
            html = (STATIC / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", self.token)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8", {
                "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; "
                                           "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'",
                "Referrer-Policy": "no-referrer"})
        name = Path(path).name
        file = STATIC / name
        if path != f"/static/{name}" or not file.is_file():
            raise ApiError("Nicht gefunden.", 404)
        self._send(200, file.read_bytes(), mimetypes.guess_type(name)[0] or "application/octet-stream")

    def _api(self, method: str, parts: list[str], query: dict) -> None:
        head = parts[0] if parts else ""

        if head == "state" and method == "GET":
            return self._json(app_state())

        if head == "jobs" and len(parts) == 2 and method == "GET":
            return self._json(JOBS.get(parts[1]))

        if head == "config" and method == "POST":
            data = self._body_json()
            allowed = {"provider", "language", "apify_token", "ig_access_token", "ig_user_id", "apify_actor",
                       "graph_api_version", "claude_model"}
            config.save_config({k: str(v).strip() for k, v in data.items() if k in allowed})
            return self._json(app_state())

        if head == "import" and method == "PUT":
            name = safe_name((query.get("name") or [""])[0], {".json", ".csv"})
            target = config.data_home() / "import" / name
            self._receive_file(target)
            return self._json({"path": str(target), "name": name})

        if head == "research" and method == "POST":
            data = self._body_json()
            topic = str(data.get("topic") or "").strip()
            tags = [t for t in re.split(r"[\s,#]+", str(data.get("hashtags") or "")) if t]
            provider = str(data.get("provider") or "auto")
            input_path = str(data.get("input") or "") or None
            if input_path and config.data_home() / "import" not in Path(input_path).resolve().parents:
                raise ApiError("Ungültige Importdatei.")
            limit = min(max(int(data.get("limit") or 60), 10), 500)
            if not topic and not tags:
                raise ApiError("Bitte ein Thema eingeben.")

            def job(say, _progress):
                report, path = run_research(topic, tags, provider, limit, input_path, say)
                return {"report": path.stem}

            return self._json({"job": JOBS.start("research", job)})

        if head == "reports" and len(parts) >= 2:
            ref = parts[1]
            if not REF_RE.fullmatch(ref):
                raise ApiError("Ungültige Recherche.", 404)
            if len(parts) == 2 and method == "GET":
                return self._json({"report": report_payload(ref), **ideas_payload(ref)})
            if len(parts) == 2 and method == "DELETE":
                for folder in (config.research_dir(), config.ideas_dir()):
                    (folder / f"{ref}.json").unlink(missing_ok=True)
                return self._json({"ok": True})
            if len(parts) == 3 and parts[2] == "ideas" and method == "POST":
                data = self._body_json()
                count = min(max(int(data.get("count") or 5), 1), 9)
                mode = data.get("mode") if data.get("mode") in ("auto", "claude", "heuristic") else "auto"
                notes = str(data.get("notes") or "")[:2000]

                source = stored(config.research_dir(), ref)

                def job(say, _progress):
                    report, path = load_report(source)
                    ideas, note = suggest(report, count, mode, config.load_config().get("language", "de"), notes, say)
                    save_ideas(path.stem, ideas, note)
                    return {"report": path.stem}

                return self._json({"job": JOBS.start("ideas", job)})

        if head == "projects":
            if len(parts) == 1 and method == "POST":
                data = self._body_json()
                ideas, meta, _ = load_ideas(stored(config.ideas_dir(), str(data.get("report") or "")))
                idea = next((i for i in ideas if i.id == data.get("idea")), None)
                if idea is None:
                    raise ApiError("Idee nicht gefunden.", 404)
                topic = ""
                try:
                    topic = load_report(stored(config.research_dir(), str(meta.get("report") or "")))[0].topic
                except (ApiError, FileNotFoundError, ValueError):
                    pass
                project = Project.create(idea, topic=topic)
                return self._json(project_payload(project))
            if len(parts) >= 2:
                return self._project(method, parts[1], parts[2:], query)

        raise ApiError("Nicht gefunden.", 404)

    # ---- project endpoints ----------------------------------------------

    def _project(self, method: str, slug: str, rest: list[str], query: dict) -> None:
        project = get_project(slug)
        action = rest[0] if rest else ""

        if not rest and method == "GET":
            return self._json(project_payload(project))

        if not rest and method == "DELETE":
            shutil.rmtree(project.path)
            return self._json({"ok": True})

        if not rest and method == "PUT":
            data = self._body_json()
            with project_lock(slug):
                self._update_project(project, data)
                project.save()
                write_shotlists(project)
            return self._json(project_payload(project))

        if action == "shots" and len(rest) == 3 and rest[2] == "clip":
            index = int(rest[1])
            project.shot(index)
            with project_lock(slug):
                if method == "PUT":
                    name = safe_name((query.get("name") or [""])[0], MEDIA_EXT)
                    target = project.clips_dir / f"{index:02d}_{name}"
                    self._receive_file(target)
                    try:
                        probe(target)
                    except MediaError as exc:
                        target.unlink(missing_ok=True)
                        raise ApiError(str(exc)) from None
                    project.assign_clip(index, target)
                elif method == "DELETE":
                    project.clear_clip(index)
                else:
                    raise ApiError("Nicht erlaubt.", 405)
                project.save()
            return self._json(project_payload(project))

        if action == "music":
            with project_lock(slug):
                if method == "PUT":
                    name = safe_name((query.get("name") or [""])[0], AUDIO_EXT | {".mp4", ".mov", ".m4v"})
                    target = project.path / f"musik_{name}"
                    self._receive_file(target)
                    try:
                        if not probe(target).has_audio:
                            raise MediaError("Die Datei enthält keine Tonspur.")
                    except MediaError as exc:
                        target.unlink(missing_ok=True)
                        raise ApiError(str(exc)) from None
                    project.music = project._store(target)
                elif method == "DELETE":
                    project.music = ""
                else:
                    raise ApiError("Nicht erlaubt.", 405)
                project.save()
            return self._json(project_payload(project))

        if action == "rescan" and method == "POST":
            with project_lock(slug):
                messages = project.scan_clips()
                project.save()
            payload = project_payload(project)
            payload["messages"] = messages
            return self._json(payload)

        if action == "kdenlive" and method == "POST":
            data = self._body_json()
            with project_lock(slug):
                path, timeline = write_project(project)
            opened = False
            if data.get("open") and have("kdenlive"):
                subprocess.Popen(["kdenlive", str(path)], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                opened = True
            payload = project_payload(project)
            payload["kdenlive"] = {"path": str(path), "opened": opened, "placeholders": timeline.placeholders}
            return self._json(payload)

        if action == "export" and method == "POST":
            data = self._body_json()
            draft, zones = bool(data.get("draft")), bool(data.get("safe_zones"))

            def job(_say, progress):
                with project_lock(slug):
                    path, timeline = render(get_project(slug), draft=draft, safe_zones=zones, progress=progress)
                return {"file": f"export/{path.name}", "duration": timeline.duration,
                        "placeholders": timeline.placeholders, "warnings": timeline.warnings}

            return self._json({"job": JOBS.start("export", job)})

        if action == "open" and method == "POST":
            if have("xdg-open"):
                subprocess.Popen(["xdg-open", str(project.path)], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return self._json({"path": str(project.path)})

        if action == "thumb" and len(rest) == 2 and method in ("GET", "HEAD"):
            return self._thumb(project, int(rest[1]))

        if action == "file" and len(rest) >= 2 and method in ("GET", "HEAD"):
            target = (project.path / "/".join(rest[1:])).resolve()
            allowed_roots = (project.export_dir.resolve(),)
            if target.parent not in allowed_roots and target.parent != project.path.resolve():
                raise ApiError("Nicht gefunden.", 404)
            if not target.is_file() or target.suffix.lower() not in {".mp4", ".html", ".md", ".csv", ".kdenlive"}:
                raise ApiError("Nicht gefunden.", 404)
            return self._serve_file(target)

        raise ApiError("Nicht gefunden.", 404)

    @staticmethod
    def _update_project(project: Project, data: dict) -> None:
        if "name" in data and str(data["name"]).strip():
            project.name = str(data["name"]).strip()[:120]
        if "music_volume" in data:
            project.music_volume = min(max(float(data["music_volume"]), 0.0), 1.5)
        for key in ("clip_audio", "text_overlays"):
            if key in data:
                setattr(project, key, bool(data[key]))
        if isinstance(data.get("shots"), list):
            previous = {shot.index: shot for shot in project.idea.shots}
            shots: list[Shot] = []
            for item in data["shots"]:
                if not isinstance(item, dict):
                    continue
                # A shot keeps its footage when rows are reordered: "index" names the shot it used to be.
                old = previous.get(int(item.get("index") or 0))
                shot = Shot(index=len(shots) + 1, role=old.role if old else "value", duration=old.duration if old else 3.0,
                            framing=old.framing if old else "", description=old.description if old else "",
                            on_screen_text=old.on_screen_text if old else "", voiceover=old.voiceover if old else "",
                            tip=old.tip if old else "", clip=old.clip if old else "",
                            clip_in=old.clip_in if old else 0.0)
                if item.get("role") in ROLE_NAMES:
                    shot.role = item["role"]
                if "duration" in item:
                    shot.duration = min(max(round(float(item["duration"]) * 10) / 10, 0.5), 120.0)
                if "clip_in" in item:
                    shot.clip_in = max(float(item["clip_in"]), 0.0)
                for key in ("framing", "description", "on_screen_text", "voiceover", "tip"):
                    if key in item:
                        setattr(shot, key, str(item[key])[:600])
                shots.append(shot)
            if not shots:
                raise ApiError("Ein Projekt braucht mindestens einen Shot.")
            project.idea.shots = shots

    def _thumb(self, project: Project, index: int) -> None:
        shot = project.shot(index)
        source = project.resolve(shot.clip)
        if source is None or not source.is_file():
            raise ApiError("Kein Clip.", 404)
        stat = source.stat()
        cache = project.path / ".cache" / "thumbs"
        thumb = cache / f"{index:02d}-{stat.st_mtime_ns}-{int(shot.clip_in * 10)}.jpg"
        if not thumb.is_file():
            cache.mkdir(parents=True, exist_ok=True)
            for old in cache.glob(f"{index:02d}-*.jpg"):
                old.unlink(missing_ok=True)
            info = probe(source)
            seek = ["-ss", f"{shot.clip_in + min(0.5, info.duration / 2):.2f}"] if info.kind == "video" else []
            result = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *seek, "-i", str(source), "-frames:v", "1",
                 "-vf", "scale=180:320:force_original_aspect_ratio=increase,crop=180:320", "-q:v", "5", str(thumb)],
                capture_output=True, timeout=60)
            if result.returncode != 0 or not thumb.is_file():
                raise ApiError("Vorschaubild konnte nicht erzeugt werden.", 404)
        self._serve_file(thumb)


def make_server(port: int = 8765, attempts: int = 20) -> ThreadingHTTPServer | None:
    """Bind to the first free port from ``port`` on (0 = any) and arm the session token."""
    server = None
    for candidate in ([0] if port == 0 else range(port, port + attempts)):
        try:
            server = ThreadingHTTPServer(("127.0.0.1", candidate), Handler)
            break
        except OSError:
            continue
    if server is None:
        return None
    Handler.token = secrets.token_urlsafe(24)
    Handler.port = server.server_address[1]
    server.daemon_threads = True
    return server


def serve(port: int = 8765, open_browser: bool = True) -> int:
    server = make_server(port)
    if server is None:
        print(f"Kein freier Port zwischen {port} und {port + 19}.")
        return 1
    url = f"http://127.0.0.1:{Handler.port}/"
    print(f"reel-creator läuft unter {url}  (Beenden mit Strg+C)")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBeendet.")
    finally:
        server.server_close()
    return 0
