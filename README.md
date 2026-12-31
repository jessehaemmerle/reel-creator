# Reel Creator

Ein Programm für Ubuntu, das vom Thema bis zum fertigen Reel führt:

1. **Trends recherchieren** – wertet aktuelle Instagram-Beiträge zu einem Thema aus: welche Formate, Einstiege,
   Längen, Sounds und Hashtags überdurchschnittlich laufen.
2. **Reels vorschlagen** – leitet daraus konkrete Reel-Ideen ab, jede mit Begründung aus den Daten.
3. **Vorlagen und Shotlists** – legt pro Idee einen Projektordner mit Shotlist (HTML zum Drucken, Markdown, CSV)
   an. Du filmst nur noch die Shots und legst die Clips hinein.
4. **Kdenlive-Projekt oder fertiges Video** – erzeugt eine `.kdenlive`-Datei zum Weiterbearbeiten oder rendert
   das Reel direkt als MP4 (1080 × 1920, 30 fps, H.264/AAC).

![Projektansicht mit Timeline, Shotlist und Export](docs/oberflaeche-projekt.png)

## Installation

```bash
sudo apt install python3 python3-venv ffmpeg     # kdenlive optional
git clone https://github.com/jessehaemmerle/reel-creator.git
cd reel-creator
./install.sh            # mit Claude-Unterstützung: ./install.sh --ai
```

Das Skript installiert für den aktuellen Benutzer (kein `sudo`), legt den Befehl `reel-creator` in `~/.local/bin`
und einen Eintrag „Reel Creator“ im Anwendungsmenü an. `reel-creator doctor` zeigt, was eingerichtet ist.

Voraussetzungen: Ubuntu 22.04 oder neuer, Python ≥ 3.10, ffmpeg. Das Programm selbst hat keine weiteren
Python-Abhängigkeiten.

## Benutzung

### Oberfläche

```bash
reel-creator gui
```

öffnet die Oberfläche im Browser (läuft nur lokal auf `127.0.0.1`). Thema eingeben → Trends ansehen →
„Ideen entwickeln“ → „Dieses Reel umsetzen“ → Clips auf die Shots ziehen → „Reel rendern“ oder „In Kdenlive öffnen“.

![Trend-Auswertung und Ideen](docs/oberflaeche-recherche.png)

### Kommandozeile

```bash
reel-creator research "Latte Art"          # Trends recherchieren
reel-creator ideas --count 5               # Ideen aus der letzten Recherche
reel-creator new 2                         # Projekt aus Idee 2 anlegen
#   … Shots filmen und als 01_hook.mp4, 02_….mp4 nach <Projekt>/clips/ legen …
reel-creator status   <Projekt>            # was fehlt noch?
reel-creator kdenlive <Projekt> --open     # Kdenlive-Projekt erzeugen und öffnen
reel-creator export   <Projekt>            # fertiges MP4 (--draft für einen schnellen Entwurf)
```

`<Projekt>` ist der Ordnername oder -pfad; `reel-creator status` listet alle Projekte.
Weitere Optionen: `reel-creator <befehl> --help`.

## Woher die Trend-Daten kommen

Instagram bietet keine öffentliche Schnittstelle für „Trends“. Reel Creator kann vier Quellen nutzen und nimmt
automatisch die beste eingerichtete:

| Quelle | Liefert | Voraussetzung |
|---|---|---|
| **Apify** (`apify/instagram-hashtag-scraper`) | Likes, Kommentare, Aufrufe, Videolänge, Sound, Autor | Apify-Konto und API-Token; kostenpflichtig je abgerufenem Beitrag |
| **Instagram Graph API** (offiziell) | Likes, Kommentare, Text, Zeitpunkt – keine Aufrufe, keine Sounds | Business-/Creator-Konto mit Facebook-Seite, App mit `instagram_basic` und „Instagram Public Content Access“; max. 30 verschiedene Hashtags pro Woche |
| **Datei-Import** | was die Datei enthält | JSON oder CSV mit Feldern wie `url`, `caption`, `likes`, `comments`, `views`, `duration`, `timestamp` |
| **Demo-Daten** | erfundene Beiträge zum Ausprobieren | nichts |

Einrichten in der Oberfläche unter „Einstellungen“ oder per Befehl bzw. Umgebungsvariable:

```bash
reel-creator config --set apify_token=…                          # oder APIFY_TOKEN
reel-creator config --set ig_access_token=… --set ig_user_id=…   # oder IG_ACCESS_TOKEN / IG_USER_ID
```

Tokens liegen nur lokal in `~/.config/reel-creator/config.json` (Dateirechte 600).

**Stand der Erprobung:** Die Anbindungen an Apify und die Graph API sind nach deren Dokumentation geschrieben und
mit nachgestellten Antworten getestet, aber noch nicht gegen die echten Dienste gelaufen (bei der Entwicklung
standen keine Zugangsdaten zur Verfügung). Die Feldnamen des Apify-Scrapers werden deshalb tolerant gelesen.
Wenn der erste echte Abruf scheitert, zeigt die Fehlermeldung, woran es liegt.

Automatisiertes Abrufen von Instagram-Seiten ohne Schnittstelle ist bewusst nicht eingebaut; es verstößt gegen
die Nutzungsbedingungen.

## Wie die Auswertung rechnet

Interaktionen sind extrem ungleich verteilt – wenige Beiträge sammeln fast alles ein. Deshalb:

- Verglichen wird mit dem **Median**, nicht mit dem Durchschnitt. „Faktor 1,8×“ heißt: Der mittlere Beitrag
  dieses Formats erzielt 1,8-mal so viele Interaktionen (Likes + 2 × Kommentare) wie der mittlere Beitrag insgesamt.
- Jeder Faktor wird nach **Stichprobengröße** zur 1 hin gedämpft, und neben jeder Zahl steht, auf wie vielen
  Beiträgen sie beruht (Sicherheit hoch ab 10, mittel ab 5). Ein einzelner viraler Beitrag macht so keinen Trend.
- „Gerade besonders stark“ ordnet überdurchschnittliche Beiträge nach Interaktionen pro Tag seit Veröffentlichung.
- Verborgene Like-Zahlen gelten als unbekannt, nicht als null. Fehlen Aufrufe, Längen oder Sounds in der
  Datenquelle, sagt der Bericht das.

## Ideen: eingebaute Vorlagen oder Claude

Ohne weitere Einrichtung nutzt Reel Creator **neun eingebaute Reel-Strukturen** (Liste, Fehler, Tutorial,
Vorher/Nachher, POV, Mythos vs. Fakt, Tagesablauf, Test, Storytime) und wählt die aus, die in den Daten am
besten laufen. Die Shotlists sind Gerüste: Stellen in `[eckigen Klammern]` füllst du mit deinem Inhalt.

Mit **Claude** werden die Ideen themenspezifisch ausformuliert (konkrete Bilder, Texte, Captions):

```bash
./install.sh --ai
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

Verwendet wird `claude-opus-5-6` (änderbar mit `reel-creator config --set claude_model=…`; dieses Modell setzt
30 Tage Datenaufbewahrung im API-Konto voraus). Gesendet werden die zusammengefasste Auswertung und die
öffentlichen Einstiegszeilen der stärksten Beiträge – keine Kontonamen, keine Tokens, keine deiner Clips.
Scheitert der Aufruf, fällt das Programm auf die Vorlagen zurück und sagt das dazu.

## Der Projektordner

```
~/ReelCreator/projekte/2026-12-31-3-tipps-fuer-latte-art/
├── project.json          Shotlist, Einstellungen, Zuordnung der Clips
├── shotlist.html/.md/.csv
├── clips/                hier kommen deine Aufnahmen hinein
├── export/               gerenderte Videos
└── ….kdenlive            Kdenlive-Projekt
```

Clips werden automatisch zugeordnet, wenn der Dateiname mit der Shot-Nummer beginnt: `01_hook.mp4`,
`3-detail.mov`, `shot5.jpg`. Fotos sind erlaubt. Eine Audiodatei direkt im Projektordner wird als Musik übernommen.

- Querformat-Aufnahmen werden mittig auf 9:16 zugeschnitten.
- Ist ein Clip kürzer als der Shot, wird der Shot gekürzt (kein eingefrorenes Standbild).
- Shots ohne Clip erscheinen als dunkle Karte mit der Regieanweisung – so gibt es von Anfang an ein
  abspielbares Storyboard.

## Kdenlive-Projekt

![Das erzeugte Projekt in Kdenlive 23.08](docs/kdenlive-projekt.png)

Die Datei enthält vier Spuren – **Text** (bearbeitbare Titelclips), **Clips**, **Originalton**, **Musik** –,
sortierte Ordner im Projektinhalt und pro Shot eine Markierung in der Timeline (rot: Clip fehlt noch).
Bild und Ton eines Clips sind gruppiert; Querformat-Clips tragen einen Transform-Effekt, den du in Kdenlive
verschieben kannst, um den Bildausschnitt zu wählen.

Geprüft mit Kdenlive 23.08.5 / MLT 7.22 (Ubuntu 24.04): Projekt öffnen, aus Kdenlive heraus neu speichern und
mit `melt` rendern. Neuere Versionen lesen dieses Format (Dokumentversion 1.1) ebenfalls; mit ihnen ist es nicht
getestet. Kdenlive vor 23.04 (z. B. aus den Paketquellen von Ubuntu 22.04) kann die Datei nicht öffnen – dort
hilft das Kdenlive-AppImage oder der direkte MP4-Export.

## Direkter Export

`reel-creator export` rendert mit ffmpeg: 1080 × 1920, 30 fps, H.264 (CRF 18) und AAC 192 kbit/s, Lautheit auf
−14 LUFS eingepegelt. Musik wird unter dem Originalton automatisch leiser und am Ende ausgeblendet. Texte liegen
innerhalb des Bereichs, den die Instagram-Oberfläche frei lässt; `--safe-zones` blendet die verdeckten Zonen zur
Kontrolle ein.

Zur Musik: Trend-Sounds lassen sich nicht herunterladen und einbauen – die wählst du beim Veröffentlichen in der
Instagram-App. Eigene Musikdateien nur verwenden, wenn du die Rechte daran hast.

## Grenzen

- Ausgewertet werden Beitragstexte und Kennzahlen, nicht die Videos selbst. Das Format wird aus der Caption
  erkannt (Deutsch und Englisch); Reels ohne aussagekräftigen Text landen unter „Sonstiges“.
- Zusammenhänge sind keine Ursachen: Dass ein Format in der Stichprobe besser läuft, garantiert nichts für dein Reel.
- Die eingebauten Vorlagen und die Oberfläche sind deutsch.

## Entwicklung

```bash
pip install -e ".[dev,ai]"
pytest            # ffmpeg nötig; mit melt und xvfb-run wird zusätzlich das Kdenlive-Projekt gerendert
```

Aufbau: `providers/` (Datenquellen) → `analysis.py` (Auswertung) → `suggest/` (Ideen) → `project.py`,
`shotlist.py` → `timeline.py` (bildgenauer Ablaufplan) → `kdenlive.py` und `export.py`, die beide aus demselben
Ablaufplan erzeugt werden. `web/` enthält die Oberfläche.

## Lizenz

GPL-3.0-or-later, siehe [LICENSE](LICENSE).
