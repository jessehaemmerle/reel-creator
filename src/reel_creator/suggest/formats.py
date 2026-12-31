"""Library of proven Reel structures ("formats").

Each format is a sequence of beats. A beat says what the shot has to do for
the viewer (its role), how it should be framed, and what on-screen text goes
with it. Text in [brackets] is for the creator to fill in. Beats marked
``repeat`` are expanded once per list item.

``weight`` is the beat's share of the running time before expansion; the
generator scales the weights to the target duration found in the trend data.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Beat:
    role: str
    weight: float
    framing: str
    description: str
    text: str = ""
    voiceover: str = ""
    tip: str = ""
    repeat: bool = False


@dataclass
class ReelFormat:
    key: str
    name: str
    summary: str
    works_because: str
    min_duration: float
    max_duration: float
    default_duration: float
    beats: list[Beat]
    # hook pattern key -> hook line; the generator picks the pattern that performs best in the data
    hooks: dict[str, str] = field(default_factory=dict)
    title: str = ""
    items: tuple[int, int] = (3, 3)  # (items for short cuts, items for longer cuts)
    prior: float = 1.0  # used when the data says nothing about the format


FORMATS: dict[str, ReelFormat] = {}


def _add(fmt: ReelFormat) -> None:
    FORMATS[fmt.key] = fmt


_add(ReelFormat(
    key="listicle", name="Liste (z. B. „3 Tipps“)", prior=1.15,
    title="{n} Tipps für {topic}",
    summary="Mehrere kurze, konkrete Tipps hintereinander – jeder Tipp ein eigenes Bild.",
    works_because="Die Zahl verspricht einen klaren Umfang, jeder Schnitt liefert etwas Neues, "
                  "und Listen werden überdurchschnittlich oft gespeichert.",
    min_duration=12, max_duration=45, default_duration=22, items=(3, 5),
    hooks={
        "number": "{n} Tipps für {topic}, die ich gern früher gekannt hätte",
        "secret": "{n} Dinge über {topic}, die dir niemand sagt",
        "negative": "{topic}: Diese {n} Dinge machst du wahrscheinlich nicht – solltest du aber",
        "question": "Kennst du diese {n} Tipps für {topic}?",
        "command": "Speicher dir diese {n} Tipps für {topic}",
        "statement": "{n} Tipps für {topic}, die sofort etwas ändern",
    },
    beats=[
        Beat("hook", 0.14, "Nah, frontal, Blick in die Kamera – oder das stärkste Bild des Reels",
             "Hook sprechen oder zeigen. In den ersten 2 Sekunden muss klar sein, worum es geht.",
             text="{hook}", voiceover="{hook}",
             tip="Bewegung im ersten Bild (auf die Kamera zugehen, etwas ins Bild halten) stoppt den Daumen."),
        Beat("value", 0.24, "Wechselnd: Detail / Nahaufnahme / Halbtotale",
             "Tipp {i} zeigen – die Handlung selbst, nicht das Reden darüber.",
             text="{i}. [Tipp {i} in 3–5 Wörtern]", voiceover="[Tipp {i} in einem Satz]",
             tip="Jeden Tipp aus einer anderen Perspektive filmen, damit jeder Schnitt neu wirkt.", repeat=True),
        Beat("cta", 0.14, "Wie Hook oder Ergebnisbild",
             "Abschluss mit klarer Aufforderung.",
             text="Speichern für später 📌", voiceover="Speicher dir das Reel, damit du es wiederfindest.",
             tip="Kurz halten – viele springen beim CTA ab."),
    ],
))

_add(ReelFormat(
    key="mistakes", name="Fehler, die du vermeiden solltest", prior=1.2,
    title="{n} Fehler bei {topic}",
    summary="Typische Fehler zeigen und direkt daneben, wie es richtig geht.",
    works_because="Verlustangst zieht stärker als ein Versprechen: Niemand will der sein, der es falsch macht. "
                  "Falsch/Richtig-Paare sind außerdem sofort verständlich, auch ohne Ton.",
    min_duration=12, max_duration=40, default_duration=20, items=(2, 3),
    hooks={
        "negative": "Hör auf, {topic} so zu machen",
        "number": "{n} Fehler bei {topic}, die fast jeder macht",
        "secret": "Diesen Fehler bei {topic} sagt dir niemand",
        "question": "Machst du diesen Fehler bei {topic} auch?",
        "statement": "Diese {n} Fehler bei {topic} kosten dich Zeit und Nerven",
    },
    beats=[
        Beat("hook", 0.14, "Nah, frontal – oder direkt der Fehler im Bild",
             "Hook mit Nachdruck. Den häufigsten Fehler sofort andeuten.",
             text="{hook}", voiceover="{hook}",
             tip="Ein rotes ✗ als Sticker in der App verstärkt das Signal."),
        Beat("problem", 0.11, "Detail / Nahaufnahme",
             "Fehler {i} zeigen – genau so, wie ihn die meisten machen.",
             text="✗ [Fehler {i}]", voiceover="[Was hier falsch läuft]",
             tip="Bewusst etwas unschön filmen: gleiche Perspektive wie beim Richtig-Bild.", repeat=True),
        Beat("value", 0.16, "Gleiche Perspektive wie der Fehler",
             "Die richtige Variante zu Fehler {i} zeigen.",
             text="✓ [So geht es richtig]", voiceover="[Warum das besser ist – ein Satz]",
             tip="Gleicher Bildausschnitt wie beim Fehler ergibt einen sauberen Match Cut.", repeat=True),
        Beat("cta", 0.12, "Frontal oder Ergebnisbild",
             "Abschluss: Wer muss das sehen?",
             text="Schick das jemandem, der das wissen muss", voiceover="Schick das Reel jemandem, der das wissen muss.",
             tip="Teilen ist das stärkste Signal für Reichweite."),
    ],
))

_add(ReelFormat(
    key="tutorial", name="Tutorial / Schritt für Schritt", prior=1.1,
    title="{topic} Schritt für Schritt",
    summary="Erst das Ergebnis zeigen, dann den Weg dorthin in klaren Schritten.",
    works_because="Das Ergebnis am Anfang beantwortet „Lohnt sich das?“. Nummerierte Schritte halten "
                  "die Zuschauer bis zum Ende, weil sie den letzten Schritt nicht verpassen wollen.",
    min_duration=15, max_duration=60, default_duration=30, items=(3, 4),
    hooks={
        "command": "So gelingt dir {topic} – Schritt für Schritt",
        "number": "{topic} in {n} einfachen Schritten",
        "question": "Wie geht {topic} eigentlich richtig?",
        "secret": "{topic}: der Trick, den dir niemand zeigt",
        "negative": "{topic} klappt bei dir nicht? Versuch es so",
        "statement": "So geht {topic} – einfacher als gedacht",
    },
    beats=[
        Beat("hook", 0.12, "Ergebnis groß im Bild, leichte Kamerabewegung",
             "Das fertige Ergebnis zeigen – der Beweis, dass sich das Dranbleiben lohnt.",
             text="{hook}", voiceover="{hook}",
             tip="Ergebnis zuerst: Wer das Ziel kennt, schaut den Weg."),
        Beat("setup", 0.10, "Draufsicht (Top-Shot)",
             "Alles zeigen, was man braucht: Material, Werkzeug, Zutaten.",
             text="Du brauchst: [Liste]", voiceover="Du brauchst nur [Liste].",
             tip="Dinge nacheinander ins Bild legen – wirkt lebendiger als ein Standbild."),
        Beat("value", 0.19, "Nahaufnahme der Hände / des Geschehens",
             "Schritt {i} ausführen. Nur der entscheidende Moment, kein Leerlauf.",
             text="Schritt {i}: [Was passiert]", voiceover="[Schritt {i} in einem Satz]",
             tip="Länger filmen und später kürzen; der Schnitt sitzt am besten mitten in der Bewegung.",
             repeat=True),
        Beat("payoff", 0.12, "Wie die Hook, aber näher",
             "Das Ergebnis noch einmal in Ruhe zeigen.",
             text="Fertig ✨", voiceover="Und so sieht es am Ende aus.",
             tip="Ein langsamer Schwenk oder Zoom gibt dem Ergebnis Gewicht."),
        Beat("cta", 0.09, "Frontal",
             "Zum Nachmachen auffordern.",
             text="Speichern & nachmachen", voiceover="Speicher dir das Reel und probier es aus.",
             tip="Frage nach dem Ergebnis in den Kommentaren bringt Antworten."),
    ],
))

_add(ReelFormat(
    key="before_after", name="Vorher / Nachher", prior=1.15,
    title="{topic}: vorher / nachher",
    summary="Ausgangszustand, schneller Zusammenschnitt der Arbeit, großer Moment der Enthüllung.",
    works_because="Der Kontrast ist ohne Ton und ohne Sprache verständlich, und die offene Frage "
                  "„Wie sieht es am Ende aus?“ trägt bis zum letzten Bild.",
    min_duration=8, max_duration=30, default_duration=14,
    hooks={
        "statement": "{topic}: vorher vs. nachher",
        "question": "Hättest du gedacht, dass {topic} so aussehen kann?",
        "negative": "So sah {topic} vorher aus. Kein Witz",
        "secret": "{topic}: Was eine kleine Veränderung ausmacht",
        "number": "30 Tage {topic} – das Ergebnis",
    },
    beats=[
        Beat("hook", 0.20, "Statisch, festes Stativ – Bildausschnitt merken!",
             "Der Vorher-Zustand, ehrlich und ungeschönt.",
             text="{hook}", voiceover="",
             tip="Position von Kamera und Motiv markieren: Das Nachher-Bild braucht exakt denselben Ausschnitt."),
        Beat("process", 0.12, "Nahaufnahme, Bewegung",
             "Arbeitsschritt {i} – kurz und dynamisch.",
             text="", voiceover="",
             tip="Zeitraffer oder sehr kurze Clips (unter 2 s) im Takt der Musik.", repeat=True),
        Beat("payoff", 0.30, "Exakt wie das Vorher-Bild",
             "Die Enthüllung: der Nachher-Zustand im selben Bildausschnitt.",
             text="Nachher ✨", voiceover="",
             tip="Den Schnitt auf einen Beat oder eine Handbewegung (Hand vor die Linse) legen."),
        Beat("cta", 0.14, "Langsame Kamerafahrt über das Ergebnis",
             "Details des Ergebnisses zeigen.",
             text="Was sagst du? 👇", voiceover="",
             tip="Offene Frage statt „Like“ – Kommentare zählen mehr."),
    ],
))

_add(ReelFormat(
    key="pov", name="POV / Relatable", prior=0.95,
    title="POV: {topic}",
    summary="Eine Situation, in der sich die Zielgruppe wiedererkennt – kurz, pointiert, als Schleife.",
    works_because="Wiedererkennen löst Teilen aus („Das bist so du“). Sehr kurze Reels werden mehrfach "
                  "angesehen, was die Wiedergabezeit pro Aufruf über 100 % heben kann.",
    min_duration=6, max_duration=15, default_duration=9, items=(1, 1),
    hooks={
        "pov": "POV: Du wolltest nur kurz {topic} ausprobieren",
        "question": "Kennst du das bei {topic}?",
        "statement": "Jeder, der {topic} liebt, kennt diesen Moment",
        "negative": "Niemand: … Ich bei {topic}:",
    },
    beats=[
        Beat("hook", 0.34, "Halbnah, aus der Sicht der Zuschauer",
             "Die Situation aufbauen – der Text trägt die Pointe, das Bild zeigt die Lage.",
             text="{hook}", voiceover="",
             tip="Text so lange stehen lassen, dass man ihn zweimal lesen kann."),
        Beat("payoff", 0.38, "Nahaufnahme Gesicht",
             "Die Reaktion: übertrieben, aber ehrlich.",
             text="[Pointe in wenigen Wörtern]", voiceover="",
             tip="Mimik schlägt Text. Lieber drei Varianten filmen und die beste nehmen."),
        Beat("cta", 0.28, "Wie das erste Bild",
             "Zurück in die Ausgangslage, damit das Reel nahtlos von vorn beginnt.",
             text="", voiceover="",
             tip="Letztes Bild = erstes Bild ergibt eine Schleife, die unbemerkt weiterläuft."),
    ],
))

_add(ReelFormat(
    key="myth", name="Mythos vs. Fakt", prior=1.0,
    title="Mythos über {topic}",
    summary="Eine verbreitete Annahme aufgreifen, widerlegen und zeigen, was stattdessen stimmt.",
    works_because="Widerspruch erzeugt Aufmerksamkeit und Kommentare. Wer einen Irrtum aufklärt, "
                  "wird als Fachperson wahrgenommen.",
    min_duration=15, max_duration=45, default_duration=24,
    hooks={
        "negative": "Das stimmt nicht: der größte Irrtum über {topic}",
        "question": "Stimmt das wirklich, was man über {topic} hört?",
        "secret": "Die Wahrheit über {topic}, die kaum jemand kennt",
        "statement": "Mythos oder Fakt? {topic} im Check",
    },
    beats=[
        Beat("hook", 0.15, "Frontal, nah",
             "Den Mythos aussprechen – so, wie man ihn überall hört.",
             text="Mythos: [Behauptung]", voiceover="{hook}",
             tip="Den Mythos wörtlich zitieren, damit sich Leute ertappt fühlen."),
        Beat("problem", 0.17, "B-Roll: die Situation, in der der Mythos auftaucht",
             "Zeigen, wo und warum sich der Irrtum hält.",
             text="Das hört man überall …", voiceover="[Warum das so viele glauben]",
             tip="B-Roll über den gesprochenen Text legen, statt nur zu reden."),
        Beat("value", 0.28, "Frontal, anderer Bildausschnitt als die Hook",
             "Die Richtigstellung, klar und in einem Satz.",
             text="Fakt: [Richtigstellung]", voiceover="[Was tatsächlich stimmt]",
             tip="Eine Quelle oder Zahl einblenden erhöht die Glaubwürdigkeit."),
        Beat("proof", 0.25, "Nahaufnahme / Demonstration",
             "Der Beweis: vormachen, messen, vergleichen.",
             text="[Beweis in Stichworten]", voiceover="[Was man hier sieht]",
             tip="Zeigen schlägt Behaupten."),
        Beat("cta", 0.15, "Frontal",
             "Nach weiteren Mythen fragen.",
             text="Welchen Mythos soll ich als Nächstes prüfen?", voiceover="Welchen Mythos soll ich als Nächstes prüfen?",
             tip="Die Antworten liefern Themen für die nächsten Reels."),
    ],
))

_add(ReelFormat(
    key="day_in_life", name="Tagesablauf / Behind the Scenes", prior=0.9,
    title="Ein Tag mit {topic}",
    summary="Mitnehmen in den Alltag: Uhrzeiten als Text, kurze Momente, ein Höhepunkt.",
    works_because="Nähe schafft Bindung. Uhrzeiten geben dem Reel einen roten Faden, "
                  "auch wenn die einzelnen Bilder wenig miteinander zu tun haben.",
    min_duration=20, max_duration=60, default_duration=35, items=(3, 4),
    hooks={
        "statement": "Ein Tag mit {topic} – komm mit",
        "question": "Wie sieht ein Tag mit {topic} wirklich aus?",
        "secret": "Was bei {topic} hinter den Kulissen passiert",
        "pov": "POV: Dein Alltag dreht sich um {topic}",
    },
    beats=[
        Beat("hook", 0.14, "Der schönste oder überraschendste Moment des Tages",
             "Vorgeschmack auf den Höhepunkt, dann beginnt der Tag.",
             text="{hook}", voiceover="{hook}",
             tip="Den besten Moment nach vorn ziehen – der Rest erklärt, wie es dazu kam."),
        Beat("setup", 0.14, "Weit, ruhig",
             "Der Start in den Tag: Ort und Stimmung zeigen.",
             text="07:30", voiceover="[Wie der Tag beginnt]",
             tip="Morgenlicht nutzen; ein ruhiger Einstieg lässt die späteren Schnitte schneller wirken."),
        Beat("value", 0.16, "Wechsel aus Detail und Halbtotale",
             "Moment {i}: eine typische Tätigkeit, kurz angeschnitten.",
             text="[Uhrzeit] – [Was passiert]", voiceover="[Ein Satz dazu]",
             tip="Pro Moment zwei bis drei Sekunden B-Roll aus verschiedenen Winkeln sammeln.", repeat=True),
        Beat("payoff", 0.14, "Nah, warmes Licht",
             "Das Ergebnis oder der Feierabend-Moment.",
             text="[Uhrzeit] – geschafft", voiceover="[Fazit des Tages]",
             tip="Ein ruhiges Schlussbild lässt das Reel ausklingen."),
        Beat("cta", 0.10, "Frontal oder Schlussbild",
             "Einladung, weiter mitzukommen.",
             text="Folgen für mehr Einblicke", voiceover="Folge mir, wenn du öfter mitkommen willst.",
             tip=""),
    ],
))

_add(ReelFormat(
    key="review", name="Test / Review / Vergleich", prior=0.95,
    title="{topic} im Test",
    summary="Eine klare Frage, sichtbare Tests, ein ehrliches Urteil.",
    works_because="Kaufentscheidungen sind ein starkes Motiv: Wer vor einer Entscheidung steht, "
                  "schaut bis zum Urteil und speichert das Reel.",
    min_duration=20, max_duration=60, default_duration=32, items=(2, 3),
    hooks={
        "question": "Lohnt sich {topic} wirklich?",
        "negative": "Kauf {topic} nicht, bevor du das gesehen hast",
        "statement": "{topic} im ehrlichen Test",
        "secret": "{topic}: Was in keiner Werbung gesagt wird",
        "number": "{topic}: mein Fazit nach 30 Tagen",
    },
    beats=[
        Beat("hook", 0.13, "Produkt/Thema groß im Bild, in der Hand",
             "Die Frage stellen, die das Reel beantwortet.",
             text="{hook}", voiceover="{hook}",
             tip="Das Urteil andeuten, aber noch nicht verraten."),
        Beat("setup", 0.12, "Draufsicht oder Detail",
             "Was getestet wird – Auspacken, Aufbau, erster Eindruck.",
             text="Erster Eindruck", voiceover="[Was auffällt]",
             tip="Geräusche (Auspacken, Klicken) im Originalton lassen."),
        Beat("proof", 0.20, "Nahaufnahme im Einsatz",
             "Test {i}: eine konkrete Situation aus dem Alltag.",
             text="Test {i}: [Was geprüft wird]", voiceover="[Ergebnis von Test {i}]",
             tip="Zeigen, nicht erzählen: Das Bild muss das Ergebnis sichtbar machen.", repeat=True),
        Beat("value", 0.17, "Frontal",
             "Vorteile und Nachteile gegenüberstellen.",
             text="👍 [Pro]\n👎 [Contra]", voiceover="[Pro und Contra in zwei Sätzen]",
             tip="Mindestens einen echten Nachteil nennen – das macht das Urteil glaubwürdig."),
        Beat("cta", 0.18, "Frontal, nah",
             "Das Urteil und für wen es sich lohnt.",
             text="Fazit: [Urteil]", voiceover="[Urteil und Empfehlung]",
             tip="„Für wen lohnt es sich?“ beantwortet die Frage besser als eine Punktzahl."),
    ],
))

_add(ReelFormat(
    key="story", name="Storytime", prior=0.85,
    title="Meine Geschichte mit {topic}",
    summary="Eine persönliche Geschichte mit Tiefpunkt, Wendepunkt und Erkenntnis.",
    works_because="Geschichten werden zu Ende geschaut, wenn am Anfang etwas auf dem Spiel steht. "
                  "Persönliches schafft Vertrauen, das reine Tipps nicht erreichen.",
    min_duration=25, max_duration=75, default_duration=40,
    hooks={
        "negative": "Fast hätte ich mit {topic} aufgehört",
        "secret": "Was mir vor {topic} niemand gesagt hat",
        "question": "Wie ich zu {topic} gekommen bin?",
        "statement": "Wie {topic} bei mir alles verändert hat",
    },
    beats=[
        Beat("hook", 0.12, "Frontal, nah, ruhig",
             "Mit dem Tiefpunkt oder dem überraschenden Ergebnis einsteigen.",
             text="{hook}", voiceover="{hook}",
             tip="Erst der Konflikt, dann die Vorgeschichte."),
        Beat("setup", 0.20, "B-Roll oder alte Fotos/Videos",
             "Die Ausgangslage: Wo standest du, was wolltest du?",
             text="[Damals …]", voiceover="[Ausgangslage in zwei Sätzen]",
             tip="Altes Material wirkt authentischer als nachgestellte Szenen."),
        Beat("problem", 0.22, "Frontal, anderer Ort oder Ausschnitt",
             "Das Problem, der Rückschlag, der Zweifel.",
             text="[Das Problem]", voiceover="[Was schiefging]",
             tip="Konkret werden: eine Szene statt einer Zusammenfassung."),
        Beat("value", 0.26, "B-Roll der Veränderung",
             "Der Wendepunkt: Was hast du anders gemacht?",
             text="[Der Wendepunkt]", voiceover="[Was sich geändert hat]",
             tip="Hier liegt der Nutzen für die Zuschauer – nicht abkürzen."),
        Beat("cta", 0.20, "Frontal, nah",
             "Die Erkenntnis in einem Satz und eine Frage an die Community.",
             text="[Die Erkenntnis]", voiceover="[Erkenntnis] – wie war das bei dir?",
             tip="Die Frage am Ende lädt zu eigenen Geschichten in den Kommentaren ein."),
    ],
))

ROLE_NAMES = {
    "hook": "Hook", "setup": "Einstieg", "problem": "Problem", "value": "Inhalt", "process": "Ablauf",
    "proof": "Beweis", "payoff": "Auflösung", "cta": "Abschluss / CTA",
}

FALLBACK_ORDER = ["listicle", "mistakes", "tutorial", "before_after", "pov", "myth", "review", "day_in_life",
                  "story"]
