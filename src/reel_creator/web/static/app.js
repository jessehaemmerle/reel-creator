"use strict";
// Single-page interface. All text coming from Instagram or from files is inserted with
// textContent (never innerHTML), because captions are written by strangers.

const TOKEN = document.querySelector('meta[name="session"]').content;
const app = document.getElementById("app");
const crumbs = document.getElementById("crumbs");
let state = null;
let pollTimer = null;

// ---- helpers ---------------------------------------------------------------

function h(tag, props, ...children) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "style") el.style.cssText = value;
    else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key in el && key !== "list") el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    el.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return el;
}

async function api(method, path, body) {
  const options = { method, headers: { "X-Token": TOKEN } };
  if (body instanceof Blob) options.body = body;
  else if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers["Content-Type"] = "application/json";
  }
  let response;
  try {
    response = await fetch("/api/" + path, options);
  } catch (error) {
    throw new Error("Keine Verbindung zum Programm. Läuft „reel-creator gui“ noch?");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Fehler ${response.status}`);
  return data;
}

// replaceChildren that accepts nested arrays and skips empty values, like h() does.
function put(el, ...children) {
  el.replaceChildren(...children.flat(2).filter((c) => c !== null && c !== undefined && c !== false && c !== ""));
}

function toast(message, isError) {
  const el = document.getElementById("toast");
  el.textContent = message;
  el.className = "show" + (isError ? " error" : "");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (el.className = ""), isError ? 7000 : 3200);
}

const fail = (error) => toast(error.message || String(error), true);
const nf = new Intl.NumberFormat("de-DE", { maximumFractionDigits: 0 });
const num = (value) => (value === null || value === undefined ? "–" : nf.format(value));
const dec = (value, digits = 1) =>
  value === null || value === undefined ? "–" : value.toLocaleString("de-DE", { minimumFractionDigits: digits, maximumFractionDigits: digits });
const secs = (value) => dec(value, value % 1 ? 1 : 0) + " s";
const factor = (value) => (value === null || value === undefined ? "–" : dec(value) + "×");
const day = (iso) => (iso ? new Date(iso).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" }) : "");
const fileUrl = (slug, path) => `/api/projects/${encodeURIComponent(slug)}/${path}${path.includes("?") ? "&" : "?"}t=${encodeURIComponent(TOKEN)}`;

function safeLink(url, text) {
  // Only real web links become clickable; anything else is shown as plain text.
  if (/^https:\/\//i.test(url || "")) return h("a", { href: url, target: "_blank", rel: "noopener noreferrer" }, text);
  return h("span", {}, text);
}

function setCrumbs(...items) {
  put(crumbs);
  items.forEach((item) => {
    crumbs.append(h("span", { class: "muted" }, "/"));
    crumbs.append(item.href ? h("a", { href: item.href }, item.label) : h("span", {}, item.label));
  });
}

function progressBox() {
  const fill = h("div", { class: "fill busy" });
  const label = h("div", { class: "hint" }, "Wird gestartet …");
  const box = h("div", { class: "progress", role: "status" }, h("div", { class: "track" }, fill), label);
  box.update = (job) => {
    if (job.messages.length) label.textContent = job.messages[job.messages.length - 1];
    if (job.progress !== null) {
      fill.classList.remove("busy");
      fill.style.width = Math.round(job.progress * 100) + "%";
    }
  };
  return box;
}

function runJob(jobId, box) {
  return new Promise((resolve, reject) => {
    const tick = async () => {
      try {
        const job = await api("GET", "jobs/" + jobId);
        if (box) box.update(job);
        if (job.status === "done") return resolve(job.result);
        if (job.status === "error") return reject(new Error(job.error));
        pollTimer = setTimeout(tick, 700);
      } catch (error) {
        reject(error);
      }
    };
    tick();
  });
}

function liftBar(value, confidence) {
  const bar = h("div", { class: "lift" + (confidence === "niedrig" ? " low" : ""), role: "img",
    "aria-label": value === null ? "keine Angabe" : `${dec(value)}-fach gegenüber dem Median` });
  if (value !== null && value !== undefined) {
    const width = Math.min(Math.abs(value - 1) / 2, 1) * 50;
    bar.append(h("i", { class: value >= 1 ? "up" : "down", style: `width:${Math.max(width, 1)}%` }));
  }
  return bar;
}

function strip(shots) {
  return h("div", { class: "strip", role: "img", "aria-label": `${shots.length} Shots` },
    shots.map((s) => h("i", { class: "r-" + s.role, style: `flex:${s.duration}`, title: `${s.index}. ${secs(s.duration)}` })));
}

// ---- start -----------------------------------------------------------------

async function viewStart() {
  setCrumbs();
  state = await api("GET", "state");
  const ready = state.providers.filter((p) => p.available && p.name !== "file");
  const best = ready.find((p) => p.name !== "demo") || ready[0];

  const topic = h("input", { type: "text", id: "topic", placeholder: "z. B. Latte Art, Zimmerpflanzen, Rennrad", autofocus: true });
  const hashtags = h("input", { type: "text", id: "hashtags", placeholder: "automatisch aus dem Thema" });
  const provider = h("select", { id: "provider" },
    state.providers.filter((p) => p.name !== "file").map((p) =>
      h("option", { value: p.name, disabled: !p.available, selected: best && p.name === best.name },
        p.label + (p.available ? "" : " – nicht eingerichtet"))));
  const limit = h("input", { type: "number", id: "limit", value: 60, min: 10, max: 500, step: 10 });
  const importFile = h("input", { type: "file", accept: ".json,.csv" });
  const go = h("button", { class: "primary", type: "submit" }, "Trends recherchieren");
  const slot = h("div");

  const form = h("form", { onsubmit: async (event) => {
    event.preventDefault();
    go.disabled = true;
    const box = progressBox();
    put(slot, box);
    try {
      let input = "";
      if (importFile.files.length) {
        const file = importFile.files[0];
        input = (await api("PUT", "import?name=" + encodeURIComponent(file.name), file)).path;
      }
      const { job } = await api("POST", "research", { topic: topic.value, hashtags: hashtags.value,
        provider: provider.value, limit: Number(limit.value), input });
      const result = await runJob(job, box);
      location.hash = "#/recherche/" + result.report;
    } catch (error) {
      put(slot, h("div", { class: "notice error" }, error.message));
      go.disabled = false;
    }
  } },
    h("div", { class: "ask" }, topic, go),
    h("div", { class: "options" },
      h("div", {}, h("label", { for: "provider" }, "Datenquelle"), provider),
      h("div", {}, h("label", { for: "hashtags" }, "Hashtags"), hashtags),
      h("div", {}, h("label", { for: "limit" }, "Beiträge"), limit)),
    h("details", { class: "more" }, h("summary", {}, "Beiträge aus einer Datei laden"),
      h("p", { class: "hint" }, "JSON oder CSV, zum Beispiel ein Export aus einem Scraping-Tool. Erkannt werden Felder wie url, caption, likes, comments, views, duration, timestamp."),
      importFile),
    slot);

  const demoOnly = best && best.name === "demo";
  put(app, 
    h("h1", {}, "Zu welchem Thema soll dein nächstes Reel sein?"),
    h("p", { class: "lead" }, "Reel Creator wertet aus, was bei dem Thema gerade funktioniert, schlägt passende Reels vor und baut dir daraus Shotlist, Kdenlive-Projekt und fertiges Video."),
    form,
    demoOnly && h("div", { class: "notice", style: "max-width:820px" },
      "Es ist noch keine Instagram-Datenquelle eingerichtet. Die Recherche läuft mit erfundenen Demo-Daten, damit du den Ablauf ausprobieren kannst. ",
      h("a", { href: "#/einstellungen" }, "Datenquelle einrichten")),
    h("div", { class: "two" },
      h("section", {}, h("h2", {}, "Projekte"),
        state.projects.length
          ? h("div", { class: "list" }, state.projects.map((p) =>
              h("a", { href: "#/projekt/" + p.slug }, h("strong", {}, p.name),
                h("span", { class: "muted num" }, `${p.filled} von ${p.shots} Clips`), h("span", { class: "muted num hide-narrow" }, day(p.created)))))
          : h("p", { class: "empty" }, "Noch kein Projekt. Ein Projekt entsteht, sobald du dich für eine Reel-Idee entscheidest.")),
      h("section", {}, h("h2", {}, "Recherchen"),
        state.reports.length
          ? h("div", { class: "list" }, state.reports.map((r) =>
              h("a", { href: "#/recherche/" + r.id }, h("strong", {}, r.topic),
                h("span", { class: "muted num" }, `${r.post_count} Beiträge`), h("span", { class: "muted num hide-narrow" }, day(r.fetched_at)))))
          : h("p", { class: "empty" }, "Noch keine Recherche. Gib oben ein Thema ein."))));
  topic.focus();
}

// ---- report ----------------------------------------------------------------

async function viewReport(id) {
  const data = await api("GET", "reports/" + encodeURIComponent(id));
  const r = data.report;
  setCrumbs({ label: r.topic });
  const s = r.summary;

  const formats = h("table", {},
    h("thead", {}, h("tr", {}, h("th", {}, "Format"), h("th", { class: "n" }, "Beiträge"), h("th", { class: "n" }, "Faktor"),
      h("th", {}, "gegenüber dem Median"), h("th", { class: "hide-narrow" }, "Sicherheit"))),
    h("tbody", {}, r.formats.map((f) => h("tr", {},
      h("td", {}, f.name), h("td", { class: "n" }, `${f.count} (${dec(f.share * 100, 0)} %)`),
      h("td", { class: "n" }, factor(f.lift)), h("td", {}, liftBar(f.lift, f.confidence)),
      h("td", { class: "muted hide-narrow" }, f.confidence)))));

  const hooks = h("table", {},
    h("thead", {}, h("tr", {}, h("th", {}, "Einstieg"), h("th", { class: "n" }, "Beiträge"), h("th", { class: "n" }, "Faktor"), h("th", {}, ""))),
    h("tbody", {}, r.hook_patterns.map((p) => h("tr", {},
      h("td", {}, p.name, h("div", { class: "quote" }, "„" + p.example + "“")),
      h("td", { class: "n" }, p.count), h("td", { class: "n" }, factor(p.lift)), h("td", {}, liftBar(p.lift, p.confidence))))));

  const d = r.durations;
  let lengths = h("p", { class: "muted" }, "Die Datenquelle liefert keine Videolängen.");
  if (d.count) {
    const max = Math.max(...d.buckets.map((b) => b.count));
    lengths = h("div", {},
      h("p", {}, `Median ${secs(d.median)}, die mittlere Hälfte liegt zwischen ${secs(d.p25)} und ${secs(d.p75)}. Am stärksten: `, h("strong", {}, d.recommended.label), "."),
      h("div", { class: "buckets" }, d.buckets.map((b) =>
        h("div", { class: b.label === d.recommended.label ? "best" : "" }, h("span", { class: "num" }, b.count),
          h("i", { style: `height:${(b.count / max) * 75}%` }), h("span", {}, b.label)))));
  }

  const niche = r.related_hashtags.filter((t) => !t.generic).slice(0, 14);
  const top = h("div", { class: "list" }, r.top_posts.slice(0, 8).map((p) =>
    h("div", {}, h("div", {}, safeLink(p.url, p.hook || "(ohne Text)"),
      h("div", { class: "quote" }, [p.format_name, p.duration ? secs(p.duration) : null, p.audio || null].filter(Boolean).join(", "))),
      h("span", { class: "muted num" }, num(p.likes) + " Likes"), h("span", { class: "num" }, factor(p.lift)))));

  const ideasSlot = h("div");
  const renderIdeas = (payload) => {
    put(ideasSlot, 
      payload.note && h("div", { class: "notice" }, payload.note),
      payload.ideas.map((idea) => ideaCard(idea, r.id)));
  };
  const count = h("input", { type: "number", value: 5, min: 1, max: 9, style: "width:72px", "aria-label": "Anzahl Ideen" });
  const notes = h("textarea", { rows: 2, placeholder: "Optional: Wer bist du, was willst du erreichen, was kannst du filmen? (wird nur von Claude genutzt)" });
  const make = h("button", { class: "primary" }, data.ideas.length ? "Neue Ideen entwickeln" : "Ideen entwickeln");
  const jobSlot = h("div");
  make.addEventListener("click", async () => {
    make.disabled = true;
    const box = progressBox();
    put(jobSlot, box);
    try {
      const { job } = await api("POST", `reports/${encodeURIComponent(r.id)}/ideas`, { count: Number(count.value), notes: notes.value });
      await runJob(job, box);
      renderIdeas(await api("GET", "reports/" + encodeURIComponent(r.id)));
      put(jobSlot);
    } catch (error) {
      put(jobSlot, h("div", { class: "notice error" }, error.message));
    }
    make.disabled = false;
  });

  put(app, 
    h("h1", {}, r.topic),
    h("p", { class: "lead" }, `${r.post_count} Beiträge zu ${r.hashtags.map((t) => "#" + t).join(" ")}` + (s.from ? `, veröffentlicht zwischen ${day(s.from)} und ${day(s.to)}.` : ".")),
    r.warnings.map((w) => h("div", { class: "notice" }, w)),
    h("div", { class: "facts" },
      h("div", {}, h("b", {}, num(s.median_likes)), "Likes im Median"),
      h("div", {}, h("b", {}, num(s.median_comments)), "Kommentare im Median"),
      s.median_views !== null && h("div", {}, h("b", {}, num(s.median_views)), "Aufrufe im Median"),
      d.count ? h("div", {}, h("b", {}, secs(d.median)), "Länge im Median") : null,
      h("div", {}, h("b", {}, dec(s.cta_share * 100, 0) + " %"), "mit Handlungsaufforderung")),
    h("section", {}, h("h2", {}, "Welche Formate funktionieren"),
      h("p", { class: "hint", style: "margin-bottom:10px" }, "Der Faktor vergleicht die Interaktionen eines Formats mit dem Median aller Beiträge. Bei wenigen Beiträgen ist er nur ein Hinweis."),
      formats),
    h("div", { class: "two" },
      h("section", {}, h("h2", {}, "Wie starke Reels einsteigen"), hooks),
      h("div", {},
        h("section", {}, h("h2", {}, "Wie lang"), lengths),
        r.audio.length ? h("section", {}, h("h2", {}, "Welche Sounds"),
          h("table", {}, h("tbody", {}, r.audio.slice(0, 6).map((a) => h("tr", {},
            h("td", {}, a.title, a.artist && h("span", { class: "muted" }, " – " + a.artist)),
            h("td", { class: "n" }, a.count + "×"), h("td", { class: "n" }, factor(a.lift))))))) : null)),
    niche.length ? h("section", {}, h("h2", {}, "Hashtags, die zusammen mit dem Thema auftauchen"),
      h("div", { class: "chips" }, niche.map((t) => h("span", { class: "chip" }, "#" + t.tag + " ", h("small", {}, t.count))))) : null,
    r.timing.weekdays ? h("section", {}, h("h2", {}, "Wann starke Beiträge erschienen sind"),
      h("p", {}, r.timing.weekdays.map((x) => x.day).join(", ") + "; " + r.timing.hours.map((x) => `${x.from}–${x.to} Uhr`).join(", ") + "."),
      h("p", { class: "hint" }, r.timing.note)) : null,
    h("section", {}, h("h2", {}, "Gerade besonders stark"), top),
    h("section", { id: "ideen" }, h("h2", {}, "Reel-Ideen"),
      h("div", { class: "row", style: "margin-bottom:10px;align-items:flex-start" }, h("div", { class: "grow" }, notes), count, make),
      jobSlot, ideasSlot));
  renderIdeas(data);
}

function ideaCard(idea, reportId) {
  const create = h("button", { class: "primary", onclick: async () => {
    create.disabled = true;
    try {
      const project = await api("POST", "projects", { report: reportId, idea: idea.id });
      location.hash = "#/projekt/" + project.slug;
    } catch (error) {
      fail(error);
      create.disabled = false;
    }
  } }, "Dieses Reel umsetzen");
  return h("article", { class: "idea" },
    h("header", {},
      h("div", { class: "grow" }, h("h3", {}, idea.title), h("p", { class: "hook" }, "„" + idea.hook + "“"), h("p", {}, idea.concept)),
      h("div", { class: "fit" }, `${idea.format_name}`, h("br"), `${secs(idea.duration)}, ${idea.shots.length} Shots`), create),
    strip(idea.shots),
    h("details", {}, h("summary", {}, "Begründung und Shotlist ansehen"),
      h("p", { style: "margin-top:8px" }, idea.why),
      h("ol", {}, idea.shots.map((s) => h("li", {}, h("span", { class: "num muted" }, secs(s.duration) + " "), s.description,
        s.on_screen_text && h("div", { class: "quote" }, "Text im Bild: " + s.on_screen_text.replace(/\n/g, " / "))))),
      idea.audio && h("p", { style: "margin-top:8px" }, h("strong", {}, "Audio: "), idea.audio)));
}

// ---- project ---------------------------------------------------------------

let project = null;
let saveTimer = null;

async function viewProject(slug) {
  project = await api("GET", "projects/" + encodeURIComponent(slug));
  renderProject();
}

function renderProject(keepScroll) {
  const scroll = window.scrollY;
  const p = project;
  setCrumbs({ label: p.name });
  const name = h("input", { type: "text", value: p.name, "aria-label": "Projektname", style: "font-size:1.6rem;font-weight:700;border-color:transparent;background:none;padding:2px 6px;margin-left:-6px",
    onchange: () => saveProject({ name: name.value }) });
  put(app, 
    name,
    h("p", { class: "muted" }, `${p.format_name}. Hook: „${p.idea.hook}“`),
    h("div", { id: "deck" }),
    h("div", { id: "warnings" }),
    h("div", { class: "project" },
      h("div", {}, h("div", { id: "shots" }, p.shots.map(shotRow)),
        h("button", { onclick: addShot }, "Shot hinzufügen")),
      h("aside", { class: "side", id: "side" })));
  refreshDeck();
  refreshSide();
  if (keepScroll) window.scrollTo(0, scroll);
}

function refreshDeck() {
  const p = project;
  const total = p.timeline_duration || 1;
  const deck = h("div", { class: "deck" },
    h("div", { class: "tracks" },
      h("span", {}, "Text"),
      h("div", { class: "lane thin" }, p.shots.map((s) =>
        h("div", { class: "t" + (s.on_screen_text && p.text_overlays ? "" : " none"), style: `flex:${s.actual_duration}` }))),
      h("span", {}, "Clips"),
      h("div", { class: "lane" }, p.shots.map((s) =>
        h("button", { class: "c" + (s.kind === "placeholder" ? " missing" : ""), style: `flex:${s.actual_duration}`,
          title: `Shot ${s.index}: ${s.role_name}, ${secs(s.actual_duration)}` + (s.kind === "placeholder" ? " – Clip fehlt" : ""),
          onclick: () => {
            const row = document.getElementById("shot-" + s.index);
            row.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
            row.classList.add("flash");
            setTimeout(() => row.classList.remove("flash"), 1200);
          } }, s.index))),
      h("span", {}, "Ton"),
      h("div", { class: "lane thin" }, p.music
        ? h("div", { class: "s", style: "flex:1" })
        : p.shots.map((s) => h("div", { class: "s" + (s.kind === "video" && p.clip_audio ? "" : " none"), style: `flex:${s.actual_duration}` })))),
    h("div", { class: "legend" },
      h("span", {}, h("b", { class: "num" }, secs(total)), " Gesamtlänge"),
      h("span", {}, h("b", { class: "num" }, `${p.filled} von ${p.shots.length}`), " Shots mit Clip"),
      p.placeholders ? h("span", {}, "Rot umrandet: Clip fehlt noch, im Export steht dort eine Karte mit der Regieanweisung.") : h("span", {}, "Alle Shots sind gefüllt.")));
  put(document.getElementById("deck"), deck);
  put(document.getElementById("warnings"), ...p.warnings.map((w) => h("div", { class: "notice" }, w)));
}

function shotRow(s) {
  const p = project;
  const upload = async (file) => {
    if (!file) return;
    toast(`„${file.name}“ wird übertragen …`);
    try {
      project = await api("PUT", `projects/${encodeURIComponent(p.slug)}/shots/${s.index}/clip?name=${encodeURIComponent(file.name)}`, file);
      renderProject(true);
      toast(`Shot ${s.index}: Clip zugeordnet.`);
    } catch (error) { fail(error); }
  };
  const picker = h("input", { type: "file", accept: "video/*,image/*", "aria-label": `Clip für Shot ${s.index} auswählen`, onchange: () => upload(picker.files[0]) });
  const slot = h("div", { class: "slot" + (s.clip ? "" : " missing") },
    h("span", { class: "no" }, s.index),
    s.clip ? h("img", { src: fileUrl(p.slug, `thumb/${s.index}?v=${encodeURIComponent(s.clip + s.clip_in)}`), alt: "", loading: "lazy" })
           : [h("span", {}, "Clip hierher ziehen"), h("span", {}, "oder klicken"), picker]);
  slot.addEventListener("dragover", (event) => { event.preventDefault(); slot.classList.add("over"); });
  slot.addEventListener("dragleave", () => slot.classList.remove("over"));
  slot.addEventListener("drop", (event) => { event.preventDefault(); slot.classList.remove("over"); upload(event.dataTransfer.files[0]); });

  const field = (key, label, rows, wide) => {
    const input = h("textarea", { rows, id: `f-${key}-${s.index}`, value: s[key] || "", onchange: () => { s[key] = input.value; saveShots(); } });
    return h("div", { class: wide ? "wide" : "" }, h("label", { for: input.id }, label), input);
  };
  const role = h("select", { "aria-label": "Rolle", onchange: () => { s.role = role.value; saveShots(); } },
    Object.entries(p.roles).map(([key, label]) => h("option", { value: key, selected: key === s.role }, label)));
  const duration = h("input", { type: "number", min: 0.5, max: 120, step: 0.5, value: s.duration, "aria-label": "Dauer in Sekunden",
    onchange: () => { s.duration = Number(duration.value) || s.duration; saveShots(); } });
  const meta = h("span", { class: "muted", id: "meta-" + s.index });
  const row = h("article", { class: "shot", id: "shot-" + s.index },
    slot,
    h("div", {},
      h("div", { class: "head" }, role, duration, h("span", { class: "muted" }, "Sekunden"), h("span", { class: "grow" }),
        h("button", { class: "quiet", title: "Nach oben", "aria-label": "Shot nach oben", disabled: s.index === 1, onclick: () => moveShot(s.index, -1) }, "↑"),
        h("button", { class: "quiet", title: "Nach unten", "aria-label": "Shot nach unten", disabled: s.index === p.shots.length, onclick: () => moveShot(s.index, 1) }, "↓"),
        h("button", { class: "quiet danger", title: "Shot löschen", "aria-label": "Shot löschen", disabled: p.shots.length === 1, onclick: () => removeShot(s.index) }, "✕")),
      h("div", { class: "fields" },
        field("description", "Was passiert", 2, true),
        field("on_screen_text", "Text im Bild", 2), field("framing", "Einstellung", 2),
        field("voiceover", "Voiceover", 1, true)),
      s.tip && h("p", { class: "tip" }, "Tipp: " + s.tip),
      h("div", { class: "file" }, meta,
        s.clip ? h("button", { class: "quiet danger", onclick: async () => {
          try { project = await api("DELETE", `projects/${encodeURIComponent(p.slug)}/shots/${s.index}/clip`); renderProject(true); } catch (error) { fail(error); }
        } }, "Clip entfernen") : null,
        s.clip && s.clip_duration ? clipInControl(s) : null)));
  setTimeout(() => updateMeta(s), 0);
  return row;
}

function clipInControl(s) {
  const input = h("input", { type: "number", min: 0, max: Math.max(s.clip_duration - 0.5, 0), step: 0.1, value: s.clip_in, style: "width:80px;padding:3px 6px",
    "aria-label": "Start im Clip in Sekunden", onchange: () => { s.clip_in = Math.max(Number(input.value) || 0, 0); saveShots(); } });
  return h("span", { class: "row", style: "gap:6px" }, "Start im Clip bei", input, "s");
}

function updateMeta(s) {
  const el = document.getElementById("meta-" + s.index);
  if (!el) return;
  if (!s.clip) el.textContent = `Noch kein Clip. Dateiname für den Ordner: ${s.suggested_file}`;
  else {
    let text = `${s.clip_name}` + (s.clip_size ? `, ${s.clip_size}` : "") + (s.clip_duration ? `, ${secs(s.clip_duration)} lang` : ", Foto");
    if (s.actual_duration < s.duration - 0.05) text += `. Clip ist zu kurz: Shot läuft nur ${secs(s.actual_duration)}`;
    el.textContent = text;
  }
}

function saveShots() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => saveProject({ shots: project.shots }), 250);
}

async function saveProject(change, rerender) {
  try {
    const fresh = await api("PUT", "projects/" + encodeURIComponent(project.slug), change);
    // Keep the objects the form fields are bound to; only take over computed values.
    if (rerender) { project = fresh; return renderProject(true); }
    fresh.shots.forEach((s, i) => Object.assign(project.shots[i], s));
    Object.assign(project, { ...fresh, shots: project.shots });
    project.shots.forEach(updateMeta);
    refreshDeck();
    refreshSide();
    setCrumbs({ label: project.name });
  } catch (error) { fail(error); }
}

function moveShot(index, delta) {
  const shots = project.shots.slice();
  const [item] = shots.splice(index - 1, 1);
  shots.splice(index - 1 + delta, 0, item);
  saveProject({ shots }, true);
}

function removeShot(index) {
  saveProject({ shots: project.shots.filter((s) => s.index !== index) }, true);
}

function addShot() {
  saveProject({ shots: [...project.shots, { index: 0, role: "value", duration: 3, description: "" }] }, true);
}

function refreshSide() {
  const p = project;
  const slug = encodeURIComponent(p.slug);
  const side = document.getElementById("side");
  if (!side) return;
  const jobSlot = h("div");
  const resultSlot = h("div");

  const showExports = () => {
    put(resultSlot);
    if (!project.exports.length) return;
    const latest = project.exports[0];
    resultSlot.append(
      h("video", { controls: true, preload: "metadata", src: fileUrl(project.slug, "file/" + latest.path + "?m=" + latest.modified) }),
      h("p", { class: "hint" }, `${latest.name}, ${dec(latest.size / 1048576)} MB`),
      h("a", { class: "button", href: fileUrl(project.slug, "file/" + latest.path), download: latest.name, style: "width:100%;justify-content:center;margin-top:8px" }, "Video speichern"));
  };

  const exportReel = async (draft) => {
    const box = progressBox();
    put(jobSlot, box);
    side.querySelectorAll("button").forEach((b) => (b.disabled = true));
    try {
      const { job } = await api("POST", `projects/${slug}/export`, { draft, safe_zones: zones.checked });
      const result = await runJob(job, box);
      project = await api("GET", "projects/" + slug);
      refreshSide();
      toast(result.placeholders ? `Exportiert. ${result.placeholders} Shots sind noch Platzhalter.` : "Reel exportiert.");
    } catch (error) {
      put(jobSlot, h("div", { class: "notice error" }, error.message));
      side.querySelectorAll("button").forEach((b) => (b.disabled = false));
    }
  };

  const zones = h("input", { type: "checkbox" });
  const musicPicker = h("input", { type: "file", accept: "audio/*,.mp3,.wav,.m4a,.ogg,.flac", "aria-label": "Musikdatei auswählen", onchange: async () => {
    const file = musicPicker.files[0];
    if (!file) return;
    toast(`„${file.name}“ wird übertragen …`);
    try { project = await api("PUT", `projects/${slug}/music?name=${encodeURIComponent(file.name)}`, file); refreshDeck(); refreshSide(); } catch (error) { fail(error); }
  } });
  const volume = h("input", { type: "range", min: 0, max: 1, step: 0.05, value: p.music_volume, "aria-label": "Lautstärke der Musik",
    onchange: () => saveProject({ music_volume: Number(volume.value) }) });
  const toggle = (key, label) => {
    const box = h("input", { type: "checkbox", checked: p[key], onchange: () => saveProject({ [key]: box.checked }) });
    return h("label", { class: "check" }, box, label);
  };

  put(side, 
    h("div", { class: "panel" }, h("h3", {}, "Clips"),
      h("div", { class: "stack" },
        h("p", { class: "hint", style: "margin:0" }, "Clips pro Shot hochladen, oder nach Shot-Nummer benannt (", h("code", {}, "01_hook.mp4"), ") in den Projektordner legen."),
        h("button", { onclick: async () => { try { await api("POST", `projects/${slug}/open`, {}); } catch (error) { fail(error); } } }, "Projektordner öffnen"),
        h("button", { onclick: async () => {
          try {
            project = await api("POST", `projects/${slug}/rescan`, {});
            renderProject(true);
            toast(project.messages.length ? project.messages.join(" ") : "Keine neuen Clips gefunden.");
          } catch (error) { fail(error); }
        } }, "Ordner neu einlesen"),
        h("a", { class: "button", style: "justify-content:center", href: fileUrl(p.slug, "file/shotlist.html"), target: "_blank", rel: "noopener" }, "Shotlist zum Drucken"))),
    h("div", { class: "panel" }, h("h3", {}, "Ton und Text"),
      h("div", { class: "stack" },
        p.music
          ? h("div", { class: "row" }, h("span", { class: "grow" }, p.music), h("button", { class: "quiet danger", style: "width:auto", onclick: async () => {
              try { project = await api("DELETE", `projects/${slug}/music`); refreshDeck(); refreshSide(); } catch (error) { fail(error); }
            } }, "Entfernen"))
          : h("div", {}, h("label", {}, "Musik"), musicPicker,
              h("p", { class: "hint" }, "Nur Musik verwenden, an der du die Rechte hast. Trend-Sounds fügst du beim Hochladen in der Instagram-App hinzu.")),
        p.music ? h("div", {}, h("label", {}, "Lautstärke der Musik"), volume) : null,
        toggle("clip_audio", "Originalton der Clips behalten"),
        toggle("text_overlays", "Texte ins Bild einblenden"))),
    h("div", { class: "panel" }, h("h3", {}, "Ausgabe"),
      h("div", { class: "stack" },
        h("button", { class: "primary", disabled: !state.tools.ffmpeg, onclick: () => exportReel(false) }, "Reel rendern"),
        h("button", { disabled: !state.tools.ffmpeg, onclick: () => exportReel(true) }, "Schnellen Entwurf rendern"),
        h("label", { class: "check" }, zones, "Von Instagram verdeckte Bereiche markieren"),
        !state.tools.ffmpeg && h("p", { class: "hint" }, "ffmpeg fehlt: ", h("code", {}, "sudo apt install ffmpeg")),
        h("button", { onclick: async () => {
          try {
            const result = await api("POST", `projects/${slug}/kdenlive`, { open: Boolean(state.tools.kdenlive) });
            project = result;
            refreshSide();
            toast(result.kdenlive.opened ? "Kdenlive-Projekt erzeugt und geöffnet." : "Kdenlive-Projekt erzeugt: " + result.kdenlive.path);
          } catch (error) { fail(error); }
        } }, state.tools.kdenlive ? "In Kdenlive öffnen" : "Kdenlive-Projekt erzeugen"),
        p.kdenlive_files.length ? h("p", { class: "hint", style: "margin:0" }, "Projektdatei: ", h("code", {}, p.kdenlive_files[0])) : null,
        jobSlot, resultSlot)),
    h("div", { class: "panel" }, h("h3", {}, "Beim Veröffentlichen"),
      h("p", { class: "hint", style: "margin:0 0 8px" }, p.idea.audio),
      h("textarea", { rows: 7, readOnly: true, value: p.idea.caption, "aria-label": "Caption" }),
      h("button", { style: "margin-top:8px", onclick: async () => {
        try { await navigator.clipboard.writeText(p.idea.caption); toast("Caption kopiert."); } catch (error) { toast("Kopieren nicht möglich. Text bitte markieren und kopieren.", true); }
      } }, "Caption kopieren")),
    h("button", { class: "quiet danger", onclick: async () => {
      if (!confirm(`Projekt „${p.name}“ mit allen hochgeladenen Clips und Exporten löschen?`)) return;
      try { await api("DELETE", "projects/" + slug); location.hash = "#/"; } catch (error) { fail(error); }
    } }, "Projekt löschen"));
  showExports();
}

// ---- settings --------------------------------------------------------------

async function viewSettings() {
  setCrumbs({ label: "Einstellungen" });
  state = await api("GET", "state");
  const c = state.config;
  const secret = (id, isSet) => h("input", { type: "password", id, autocomplete: "off", placeholder: isSet ? "gespeichert – leer lassen, um nichts zu ändern" : "" });
  const apify = secret("apify", c.apify_token_set);
  const igToken = secret("igtoken", c.ig_access_token_set);
  const igUser = h("input", { type: "text", id: "iguser", value: c.ig_user_id || "" });
  const mark = (ok) => h("span", { class: ok ? "ok" : "off", "aria-hidden": "true" }, ok ? "✓" : "–");

  put(app, 
    h("h1", {}, "Einstellungen"),
    h("form", { class: "settings", onsubmit: async (event) => {
      event.preventDefault();
      const values = { ig_user_id: igUser.value };
      if (apify.value) values.apify_token = apify.value;
      if (igToken.value) values.ig_access_token = igToken.value;
      try { await api("POST", "config", values); toast("Einstellungen gespeichert."); viewSettings(); } catch (error) { fail(error); }
    } },
      h("div", { class: "panel" }, h("h3", {}, "Was eingerichtet ist"),
        h("div", { class: "status" },
          state.providers.flatMap((p) => [mark(p.available), h("span", {}, p.label, p.reason && h("span", { class: "muted" }, " – " + p.reason))]),
          mark(state.tools.claude), h("span", {}, "Ideen mit Claude", !state.tools.claude && h("span", { class: "muted" }, ` – ${state.tools.claude_reason}; es werden die eingebauten Vorlagen genutzt`)),
          mark(state.tools.ffmpeg), h("span", {}, "ffmpeg für den Export"),
          mark(Boolean(state.tools.kdenlive)), h("span", {}, "Kdenlive", state.tools.kdenlive ? " " + state.tools.kdenlive : h("span", { class: "muted" }, " – nicht installiert")))),
      h("div", { class: "panel" }, h("h3", {}, "Apify"),
        h("p", { class: "hint", style: "margin:0 0 10px" }, "Liefert Aufrufe, Videolänge und Sounds. Kostenpflichtig je abgerufenem Beitrag; das Token findest du in der Apify-Konsole unter Integrations."),
        h("label", { for: "apify" }, "API-Token"), apify),
      h("div", { class: "panel" }, h("h3", {}, "Instagram Graph API"),
        h("p", { class: "hint", style: "margin:0 0 10px" }, "Offizielle Schnittstelle von Meta. Braucht ein Business- oder Creator-Konto mit verknüpfter Facebook-Seite und eine App mit der Berechtigung instagram_basic und dem Feature „Instagram Public Content Access“. Liefert Likes und Kommentare, aber keine Aufrufe und Sounds; höchstens 30 verschiedene Hashtags pro Woche."),
        h("label", { for: "igtoken" }, "Access-Token"), igToken,
        h("label", { for: "iguser", style: "margin-top:10px" }, "Instagram-Nutzer-ID"), igUser),
      h("div", {}, h("button", { class: "primary", type: "submit" }, "Einstellungen speichern")),
      h("p", { class: "hint" }, `Tokens werden nur auf diesem Rechner gespeichert. Projekte und Recherchen liegen in ${state.data_home}.`)));
}

// ---- router ----------------------------------------------------------------

async function route() {
  clearTimeout(pollTimer);
  clearTimeout(saveTimer);
  const parts = location.hash.replace(/^#\/?/, "").split("/").map(decodeURIComponent);
  try {
    if (!state) state = await api("GET", "state");
    if (parts[0] === "recherche" && parts[1]) await viewReport(parts[1]);
    else if (parts[0] === "projekt" && parts[1]) await viewProject(parts[1]);
    else if (parts[0] === "einstellungen") await viewSettings();
    else await viewStart();
    if (parts[0]) window.scrollTo(0, 0);
  } catch (error) {
    put(app, h("h1", {}, "Das hat nicht geklappt"), h("div", { class: "notice error" }, error.message),
      h("p", { style: "margin-top:14px" }, h("a", { href: "#/" }, "Zur Startseite")));
  }
}

window.addEventListener("hashchange", route);
route();
