"""Command line interface: ``reel-creator <befehl>``."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, config
from .models import TrendReport

RULE = "─" * 72


def _num(value, digits: int = 0) -> str:
    if value is None:
        return "–"
    if isinstance(value, float) and digits == 0:
        value = round(value)
    text = f"{value:,.{digits}f}" if isinstance(value, float) else f"{value:,}"
    return text.replace(",", "\u202f").replace(".", ",") if digits else text.replace(",", ".")


def _lift(value) -> str:
    return "  –  " if value is None else f"{value:4.1f}×".replace(".", ",")


def _status(message: str) -> None:
    print(f"  · {message}", file=sys.stderr, flush=True)


def print_report(report: TrendReport) -> None:
    s = report.summary
    print(f"\nTrend-Recherche: {report.topic}")
    print(RULE)
    print(f"Hashtags: {' '.join('#' + t for t in report.hashtags)}   Quelle: {report.provider}   "
          f"Beiträge: {report.post_count}")
    if s.get("from"):
        print(f"Zeitraum: {s['from'][:10]} bis {s['to'][:10]}")
    print(f"Median: {_num(s.get('median_likes'))} Likes · {_num(s.get('median_comments'))} Kommentare · "
          f"{_num(s.get('median_views'))} Aufrufe")
    for warning in report.warnings:
        print(f"  ! {warning}")

    print("\nFormate (Interaktionen im Verhältnis zum Median aller Beiträge)")
    print(f"  {'Format':<36}{'Anzahl':>7}{'Anteil':>8}{'Faktor':>8}  Sicherheit")
    for f in report.formats:
        print(f"  {f['name'][:35]:<36}{f['count']:>7}{f['share'] * 100:>7.0f}%{_lift(f['lift']):>8}  {f['confidence']}")

    if report.hook_patterns:
        print("\nHook-Muster")
        for h in report.hook_patterns:
            print(f"  {h['name'][:35]:<36}{h['count']:>7}{h['share'] * 100:>7.0f}%{_lift(h['lift']):>8}  "
                  f"z. B. „{h['example'][:60]}“")

    d = report.durations
    if d.get("count"):
        print(f"\nLänge: Median {_num(d['median'], 1)} s (mittlere Hälfte {_num(d['p25'], 1)}–{_num(d['p75'], 1)} s), "
              f"am stärksten: {d['recommended']['label']}")
    if report.audio:
        print("\nSounds")
        for a in report.audio[:5]:
            name = " – ".join(x for x in (a["title"], a["artist"]) if x)
            print(f"  {name[:50]:<52}{a['count']:>3}×  {_lift(a['lift'])}")
    tags = [t for t in report.related_hashtags if not t["generic"]][:8]
    if tags:
        print("\nVerwandte Hashtags: " + "  ".join(f"#{t['tag']} ({t['count']})" for t in tags))
    if report.timing:
        days = ", ".join(x["day"] for x in report.timing["weekdays"])
        hours = ", ".join(f"{x['from']}–{x['to']} Uhr" for x in report.timing["hours"])
        print(f"\nStarke Beiträge erschienen häufig: {days} · {hours}")

    print("\nGerade besonders stark")
    for post in report.top_posts[:6]:
        momentum = f"{post['momentum']:.0f}× Tempo".replace(".", ",") if post.get("momentum") else ""
        print(f"  {_lift(post['lift'])}  {post['hook'][:64]}")
        print(f"         {post['format_name']} · {_num(post['likes'])} Likes · {momentum} · {post['url']}")
    print()


def print_ideas(ideas, note: str = "") -> None:
    if note:
        print(f"  ! {note}")
    for idea in ideas:
        print(f"\n[{idea.id}]  {idea.title}   ({idea.format_name}, {idea.duration:.0f} s, "
              f"{len(idea.shots)} Shots, Passung {idea.score:.0f})")
        print(RULE)
        print(f"Hook:  {idea.hook}")
        print(f"Idee:  {idea.concept}")
        print(f"Warum: {idea.why}")
        for shot in idea.shots:
            text = shot.on_screen_text.replace("\n", " / ")
            print(f"  {shot.index:>2}. {shot.duration:>4.1f} s  {shot.description[:70]}")
            if text:
                print(f"               Text: {text[:70]}")
    print("\nWeiter mit:  reel-creator new <id>\n")


# -- commands -------------------------------------------------------------


def cmd_research(args) -> int:
    from .research import run_research

    tags = [t for t in (args.hashtags or "").replace("#", " ").replace(",", " ").split() if t]
    report, path = run_research(args.topic, tags, args.provider, args.limit, args.input, _status)
    print_report(report)
    print(f"Gespeichert: {path}\nWeiter mit:  reel-creator ideas\n")
    return 0


def cmd_ideas(args) -> int:
    from .research import load_report, save_ideas
    from .suggest import suggest

    report, path = load_report(args.report)
    mode = "heuristic" if args.no_ai else ("claude" if args.ai else "auto")
    ideas, note = suggest(report, args.count, mode, args.language or config.load_config().get("language", "de"),
                          args.notes or "", _status)
    saved = save_ideas(path.stem, ideas, note)
    print_ideas(ideas, note)
    print(f"Gespeichert: {saved}")
    return 0


def _find_idea(ref: str, ideas_ref: str | None):
    from .research import load_ideas

    ideas, data, _path = load_ideas(ideas_ref)
    for idea in ideas:
        if idea.id == ref or idea.id.startswith(ref.zfill(2) + "-") or idea.id.startswith(ref):
            return idea, data
    raise SystemExit(f"Idee „{ref}“ nicht gefunden. Vorhanden: {', '.join(i.id for i in ideas)}")


def cmd_new(args) -> int:
    from .project import Project
    from .research import load_report

    idea, data = _find_idea(args.idea, args.ideas)
    topic = ""
    try:
        topic = load_report(data.get("report"))[0].topic
    except (FileNotFoundError, ValueError):
        pass
    project = Project.create(idea, topic=topic, base_dir=args.dir, name=args.name)
    print(f"\nProjekt angelegt: {project.path}")
    print(f"  Shotlist:  {project.path / 'shotlist.html'}  (auch als .md und .csv)")
    print(f"  Clips nach: {project.clips_dir}/  – benannt nach Shot-Nummer, z. B. 01_hook.mp4")
    print(f"\nDanach:  reel-creator kdenlive \"{project.path}\"   oder   reel-creator export \"{project.path}\"\n")
    return 0


def _load_project(ref: str):
    from .project import Project

    project = Project.load(ref)
    for message in project.scan_clips():
        _status(message)
    project.save()
    return project


def cmd_status(args) -> int:
    from .project import list_projects
    from .timeline import plan

    if not args.project:
        projects = list_projects()
        if not projects:
            print("Noch keine Projekte. Anlegen mit: reel-creator new <idee>")
        for project in projects:
            filled, total = project.progress()
            print(f"  {project.slug:<54} {filled}/{total} Clips")
        return 0
    project = _load_project(args.project)
    timeline = plan(project)
    print(f"\n{project.name}  ({timeline.duration:.1f} s, {project.width}×{project.height})")
    print(RULE)
    for seg in timeline.segments:
        mark = "✓" if seg.kind != "placeholder" else "·"
        source = seg.source.name if seg.source else "– noch kein Clip –"
        print(f"  {mark} {seg.index:>2}  {seg.frames / timeline.fps:>4.1f} s  {source[:34]:<36}{seg.shot.description[:44]}")
    for warning in timeline.warnings:
        print(f"  ! {warning}")
    print()
    return 0


def cmd_clip(args) -> int:
    project = _load_project(args.project)
    for item in args.assign:
        index, _, path = item.partition("=")
        if not index.isdigit() or not path:
            raise SystemExit(f"Ungültige Zuordnung „{item}“ – erwartet wird NUMMER=DATEI, z. B. 1=~/Videos/hook.mp4")
        stored = project.assign_clip(int(index), path, copy=args.copy)
        print(f"  Shot {index}: {stored}")
    if args.music is not None:
        project.music = project._store(Path(args.music).expanduser()) if args.music else ""
    project.save()
    return 0


def cmd_shotlist(args) -> int:
    from .shotlist import write_shotlists

    project = _load_project(args.project)
    for path in write_shotlists(project):
        print(f"  {path}")
    return 0


def cmd_kdenlive(args) -> int:
    from .kdenlive import write_project

    project = _load_project(args.project)
    path, timeline = write_project(project, args.output)
    for warning in timeline.warnings:
        print(f"  ! {warning}")
    print(f"\nKdenlive-Projekt: {path}")
    print(f"  {len(timeline.segments)} Shots, {timeline.duration:.1f} s, "
          f"{timeline.placeholders} Platzhalter (rote Markierungen in der Timeline)")
    if args.open:
        if shutil.which("kdenlive"):
            subprocess.Popen(["kdenlive", str(path)], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            print("  Kdenlive ist nicht installiert (sudo apt install kdenlive).")
    return 0


def cmd_export(args) -> int:
    from .export import render

    project = _load_project(args.project)
    path, timeline = render(project, args.output, draft=args.draft, safe_zones=args.safe_zones,
                            progress=lambda fraction, message: _status(f"{fraction * 100:3.0f} %  {message}"))
    for warning in timeline.warnings:
        print(f"  ! {warning}")
    if timeline.placeholders:
        print(f"  ! {timeline.placeholders} Shot(s) ohne Clip – im Video stehen dort Platzhalter-Karten.")
    print(f"\nReel exportiert: {path}  ({timeline.duration:.1f} s)")
    return 0


def cmd_gui(args) -> int:
    from .web.server import serve

    return serve(port=args.port, open_browser=not args.no_browser)


def cmd_config(args) -> int:
    values = {}
    for item in args.set or []:
        key, sep, value = item.partition("=")
        if not sep:
            raise SystemExit(f"Erwartet wird SCHLÜSSEL=WERT, bekam „{item}“.")
        values[key.strip()] = value.strip()
    if values:
        print(f"Gespeichert in {config.save_config(values)}")
    for key, value in sorted(config.public_config().items()):
        print(f"  {key:<22} {value}")
    return 0


def cmd_doctor(_args) -> int:
    from .kdenlive import kdenlive_version
    from .providers import provider_status
    from .suggest import llm

    def line(ok: bool, name: str, detail: str) -> None:
        print(f"  {'✓' if ok else '✗'} {name:<42} {detail}")

    print(f"\nreel-creator {__version__}\n{RULE}")
    print("Werkzeuge")
    line(bool(shutil.which("ffmpeg")), "ffmpeg / ffprobe", "für Export und Clip-Analyse" if shutil.which("ffmpeg")
         else "fehlt: sudo apt install ffmpeg")
    version = kdenlive_version()
    line(version is not None, "Kdenlive", f"Version {version[0]}.{version[1]:02d}" if version
         else "nicht installiert (optional): sudo apt install kdenlive")
    print("\nDatenquellen")
    for status in provider_status():
        line(status["available"], status["label"], status["reason"] or "bereit")
    print("\nIdeen")
    ok, reason = llm.available()
    line(ok, "Claude", "bereit" if ok else f"{reason} – es werden die eingebauten Vorlagen genutzt")
    print(f"\nDaten liegen in: {config.data_home()}\nEinstellungen:   {config.config_path()}\n")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="reel-creator",
        description="Instagram-Trends recherchieren, Reel-Ideen mit Shotlists erzeugen, "
                    "Kdenlive-Projekt schreiben oder das fertige Reel rendern.",
        epilog="Typischer Ablauf: research → ideas → new → Clips in den Ordner legen → kdenlive / export. "
               "Oder alles in der Oberfläche: reel-creator gui",
    )
    parser.add_argument("--version", action="version", version=f"reel-creator {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="BEFEHL")

    p = sub.add_parser("research", help="Trends zu einem Thema recherchieren")
    p.add_argument("topic", help="Thema, z. B. \"Latte Art\"")
    p.add_argument("--hashtags", help="Hashtags selbst festlegen (durch Komma getrennt)")
    p.add_argument("--provider", default="auto", choices=["auto", "apify", "graph", "demo"],
                   help="Datenquelle (Standard: beste verfügbare)")
    p.add_argument("--input", help="Beiträge aus einer JSON-/CSV-Datei laden statt online abzurufen")
    p.add_argument("--limit", type=int, default=60, help="Anzahl Beiträge (Standard: 60)")
    p.set_defaults(func=cmd_research)

    p = sub.add_parser("ideas", help="Reel-Ideen aus einer Recherche ableiten")
    p.add_argument("report", nargs="?", help="Recherche (Datei oder ID); Standard: die letzte")
    p.add_argument("--count", type=int, default=5, help="Anzahl Ideen (Standard: 5)")
    p.add_argument("--notes", help="Hinweise zu dir und deinem Ziel (nur mit Claude genutzt)")
    p.add_argument("--language", help="Sprache der Texte, z. B. de oder en (nur mit Claude; Vorlagen sind deutsch)")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--ai", action="store_true", help="Claude verlangen (Fehler, wenn nicht verfügbar)")
    group.add_argument("--no-ai", action="store_true", help="nur die eingebauten Vorlagen nutzen")
    p.set_defaults(func=cmd_ideas)

    p = sub.add_parser("new", help="Projekt mit Shotlist aus einer Idee anlegen")
    p.add_argument("idea", help="ID oder Nummer der Idee")
    p.add_argument("--ideas", help="Ideen-Datei; Standard: die letzte")
    p.add_argument("--dir", help="Zielordner (Standard: ~/ReelCreator/projekte)")
    p.add_argument("--name", help="Projektname")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("status", help="Projekte auflisten oder den Stand eines Projekts zeigen")
    p.add_argument("project", nargs="?")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("clip", help="Clips oder Musik einem Projekt zuordnen")
    p.add_argument("project")
    p.add_argument("assign", nargs="*", metavar="NR=DATEI", help="z. B. 1=~/Videos/hook.mp4")
    p.add_argument("--copy", action="store_true", help="Dateien in den Projektordner kopieren")
    p.add_argument("--music", help="Musikdatei (leer lassen zum Entfernen)")
    p.set_defaults(func=cmd_clip)

    p = sub.add_parser("shotlist", help="Shotlist-Dateien neu schreiben")
    p.add_argument("project")
    p.set_defaults(func=cmd_shotlist)

    p = sub.add_parser("kdenlive", help="Kdenlive-Projektdatei erzeugen")
    p.add_argument("project")
    p.add_argument("-o", "--output")
    p.add_argument("--open", action="store_true", help="danach in Kdenlive öffnen")
    p.set_defaults(func=cmd_kdenlive)

    p = sub.add_parser("export", help="Reel als MP4 rendern")
    p.add_argument("project")
    p.add_argument("-o", "--output")
    p.add_argument("--draft", action="store_true", help="schneller Entwurf in geringerer Qualität")
    p.add_argument("--safe-zones", action="store_true",
                   help="Bereiche einblenden, die die Instagram-Oberfläche verdeckt (nur zur Kontrolle)")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("gui", help="Grafische Oberfläche im Browser starten")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(func=cmd_gui)

    p = sub.add_parser("config", help="Einstellungen anzeigen oder setzen")
    p.add_argument("--set", action="append", metavar="SCHLÜSSEL=WERT",
                   help="z. B. apify_token=…, ig_access_token=…, ig_user_id=…, provider=apify")
    p.set_defaults(func=cmd_config)

    p = sub.add_parser("doctor", help="Prüfen, was installiert und eingerichtet ist")
    p.set_defaults(func=cmd_doctor)
    return parser


def main(argv: list[str] | None = None) -> int:
    from .export import ExportError
    from .media import MediaError
    from .project import ProjectError
    from .providers import ProviderError
    from .suggest.llm import LLMError

    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except (ProviderError, ProjectError, ExportError, MediaError, LLMError, FileNotFoundError) as exc:
        print(f"Fehler: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
