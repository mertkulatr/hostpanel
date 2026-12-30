"use strict";
/* Takvim, görevler, notlar, kişiler */
const pad = n => String(n).padStart(2, "0"), ymd = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, hm = d => pad(d.getHours()) + ":" + pad(d.getMinutes());
const day0 = (d, add = 0) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + add), asDate = s => new Date(s.length === 10 ? s + "T00:00" : s);
const monday = d => day0(d, -((d.getDay() + 6) % 7)), DN = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"], dfmt = (d, o) => d.toLocaleDateString("tr-TR", o);
const EV = {blue: "Mavi", green: "Yeşil", red: "Kırmızı", orange: "Turuncu", purple: "Mor", gray: "Gri"}, RP = [["", "Yinelenmez"], ["daily", "Her gün"], ["weekly", "Her hafta"], ["monthly", "Her ay"], ["yearly", "Her yıl"]];
const RM = [[-1, "Yok"], [0, "Başlayınca"], [5, "5 dakika önce"], [15, "15 dakika önce"], [30, "30 dakika önce"], [60, "1 saat önce"], [1440, "1 gün önce"]];
const C = {date: day0(new Date()), tasks: true, hideDone: true};
async function loadPim() { const [e, t] = await Promise.all([api("/api/items?kind=event"), api("/api/items?kind=task")]); S.events = e.items; S.tasks = t.items; remind(); }
/* Verilen aralığa ([a, b)) düşen tekrarlar */
function occur(a, b) {
  const out = [];
  for (const e of S.events) {
    const s = asDate(e.start), len = asDate(e.end) - s, lim = e.until ? day0(asDate(e.until), 1) : null;
    const put = d => { const z = new Date(+d + len), stop = e.allday ? day0(z, 1) : z; if (d < b && (stop > a || (+stop === +d && d >= a))) out.push({e, s: d, z, stop}); };
    if (!e.repeat) { put(s); continue; }
    const at = i => e.repeat === "daily" ? new Date(s.getFullYear(), s.getMonth(), s.getDate() + i, s.getHours(), s.getMinutes()) : e.repeat === "weekly" ? new Date(s.getFullYear(), s.getMonth(), s.getDate() + 7 * i, s.getHours(), s.getMinutes()) : e.repeat === "monthly" ? new Date(s.getFullYear(), s.getMonth() + i, s.getDate(), s.getHours(), s.getMinutes()) : new Date(s.getFullYear() + i, s.getMonth(), s.getDate(), s.getHours(), s.getMinutes());
    const step = {daily: 1, weekly: 7, monthly: 31, yearly: 366}[e.repeat] * 864e5;
    for (let i = Math.max(0, Math.floor((a - s - len) / step) - 1), n = 0; n < 800; i++, n++) { const d = at(i); if (d >= b || (lim && d >= lim)) break; if (d.getDate() !== s.getDate() && ["monthly", "yearly"].includes(e.repeat)) continue; put(d); }
  }
  return out.sort((x, y) => x.s - y.s);
}
function remind() {
  const now = +zoned(); let seen; try { seen = JSON.parse(sessionStorage.getItem("wm-rem") || "{}"); } catch { seen = {}; }
  for (const o of occur(day0(zoned(), -1), day0(zoned(), 3))) {
    if (o.e.remind < 0) continue; const t = o.s - o.e.remind * 60000, k = o.e.id + ":" + +o.s;
    if (now >= t && now < +o.s + 600000 && !seen[k]) { seen[k] = 1; notify("Hatırlatma", `${o.e.title} · ${o.e.allday ? dfmt(o.s, {day: "numeric", month: "long"}) : hm(o.s)}${o.e.location ? " · " + o.e.location : ""}`); }
  }
  try { sessionStorage.setItem("wm-rem", JSON.stringify(seen)); } catch { /* kapalı olabilir */ }
}
const sideList = (...rows) => setSide(rows);
const cbx = (cls, on, text, fn) => h("label", {class: "cbx"}, h("input", {type: "checkbox", checked: on, onchange: fn, class: cls}), h("span", {}, text));

/* ---- takvim ---- */
const calendarPage = guard(async () => { await loadPim(); drawCal(); });
function drawCal() {
  if (mod() !== "calendar") return;
  const cal = S.me.settings.cal, narrow = matchMedia("(max-width:700px)").matches, v = narrow && cal.view === "week" ? "day" : cal.view, d = C.date;  // dar ekrana hafta sığmaz: gün gün gezilir
  const setView = guard(async x => { await saveSettings({cal: {...cal, view: x}}); drawCal(); }), go = n => { C.date = v === "month" ? new Date(d.getFullYear(), d.getMonth() + n, 1) : day0(d, v === "week" ? 7 * n : v === "agenda" ? 30 * n : n); drawCal(); };
  const ws = monday(d), we = day0(ws, 6), title = v === "month" ? dfmt(d, {month: "long", year: "numeric"}) : v === "day" ? dfmt(d, {day: "numeric", month: "long", year: "numeric", weekday: "long"}) : v === "agenda" ? `${dfmt(d, {day: "numeric", month: "long"})} sonrası 30 gün` : `${dfmt(ws, {day: "numeric", month: "short"})} – ${dfmt(we, {day: "numeric", month: "short", year: "numeric"})}`;
  const VT = {month: "Ay", week: "Hafta", day: "Gün", agenda: "Gündem"}, m1 = new Date(d.getFullYear(), d.getMonth(), 1), g0 = monday(m1), busy = new Set(occur(g0, day0(g0, 42)).map(o => ymd(o.s)));
  sideList(h("div", {class: "mini"}, h("header", {}, ib("lt", "Önceki ay", () => { C.date = new Date(d.getFullYear(), d.getMonth() - 1, 1); drawCal(); }, "ghost"), h("b", {}, dfmt(d, {month: "long", year: "numeric"})), ib("rt", "Sonraki ay", () => { C.date = new Date(d.getFullYear(), d.getMonth() + 1, 1); drawCal(); }, "ghost")), h("div", {class: "days"}, DN.map(x => h("small", {}, x)), Array.from({length: 42}, (_, i) => { const x = day0(g0, i); return h("button", {type: "button", class: (x.getMonth() !== d.getMonth() ? "o " : "") + (ymd(x) === ymd(zoned()) ? "t " : "") + (ymd(x) === ymd(d) ? "on " : "") + (busy.has(ymd(x)) ? "b" : ""), onclick: () => { C.date = x; drawCal(); }}, String(x.getDate())); }))),
    h("hr"), cbx("", C.tasks, "Görevleri göster", e => { C.tasks = e.target.checked; drawCal(); }), cbx("", cal.weekend, "Hafta sonunu göster", guard(async e => { await saveSettings({cal: {...cal, weekend: e.target.checked}}); drawCal(); })));
  const bar = h("div", {class: "bar"}, mb("cal", VT[v], () => Object.entries(VT).filter(([k]) => !narrow || k !== "week").map(([k, t]) => ({t, check: k === v, on: () => setView(k)})), "Görünüm"), mb("dots", "", () => [{t: "İçe aktar (.ics)", ic: "in", on: () => importFile("event")}, {t: "Dışa aktar (.ics)", ic: "down", on: () => { location.href = "/api/export?kind=event"; }}, {t: "Takvim ayarları", ic: "settings", on: () => { location.hash = "#settings/calendar"; }}], "İşlemler"), h("h2", {class: "ct"}, title), ib("lt", "Geri", () => go(-1)), btn("", "Bugün", () => { C.date = day0(zoned()); drawCal(); }), ib("rt", "İleri", () => go(1)));
  panes.replaceChildren(h("div", {class: "cal"}, bar, v === "month" ? monthView(d, g0, cal) : v === "agenda" ? agenda(d) : grid(v === "day" ? [d] : Array.from({length: cal.weekend ? 7 : 5}, (_, i) => day0(ws, i)), cal)));
  const sc = panes.querySelector(".hours"); if (sc) sc.scrollTop = Math.max(0, cal.from - .5) * 48;
}
const dueOn = d => C.tasks ? S.tasks.filter(t => t.due === ymd(d) && !t.done) : [];
const chip = o => h("button", {type: "button", class: "ev e-" + o.e.color, title: o.e.title + (o.e.location ? " · " + o.e.location : ""), onclick: e => { e.stopPropagation(); eventForm(o.e); }}, o.e.allday ? null : h("b", {}, hm(o.s) + " "), o.e.title);
const tchip = t => h("button", {type: "button", class: "ev e-task", title: "Görev: " + t.title, onclick: e => { e.stopPropagation(); taskForm(t); }}, "☐ " + t.title);
function monthView(d, g0, cal) {
  const all = occur(g0, day0(g0, 42)), n = cal.weekend ? 7 : 5;
  return h("div", {class: "month n" + n}, DN.slice(0, n).map(x => h("div", {class: "dh"}, x)), Array.from({length: 42}, (_, i) => day0(g0, i)).filter((_, i) => i % 7 < n).map(x => {
    const it = [...all.filter(o => o.s < day0(x, 1) && (o.stop > x || +o.s === +x)).map(chip), ...dueOn(x).map(tchip)];
    return h("div", {class: "cell" + (x.getMonth() !== d.getMonth() ? " o" : "") + (ymd(x) === ymd(zoned()) ? " t" : ""), onclick: () => eventForm({start: ymd(x), end: ymd(x), allday: true})}, h("button", {type: "button", class: "dn", onclick: e => { e.stopPropagation(); C.date = x; guard(async () => { await saveSettings({cal: {...cal, view: "day"}}); drawCal(); })(); }}, String(x.getDate())), it.slice(0, 4), it.length > 4 ? h("small", {class: "muted"}, `+${it.length - 4} daha`) : null);
  }));
}
function grid(days, cal) {
  const col = d => {
    const list = occur(d, day0(d, 1)).filter(o => !o.e.allday && o.stop - o.s < 864e5), lanes = [];
    for (const o of list) { let i = lanes.findIndex(z => z <= +o.s); if (i < 0) i = lanes.length; lanes[i] = Math.max(+o.stop, +o.s + 1500000); o.lane = i; }
    const c = h("div", {class: "col" + (ymd(d) === ymd(zoned()) ? " t" : ""), onclick: e => { const y = e.clientY - c.getBoundingClientRect().top, m = Math.floor(y / 24) * 30, s = new Date(+d + m * 60000), z = new Date(+s + 3600000); eventForm({start: `${ymd(s)}T${hm(s)}`, end: `${ymd(z)}T${hm(z)}`}); }}, Array.from({length: 24}, (_, i) => h("div", {class: "hr" + (i < cal.from || i >= cal.to || d.getDay() % 6 === 0 ? " off" : "")})),
      list.map(o => { const a = Math.max(0, (o.s - d) / 3600000), z = Math.min(24, (o.stop - d) / 3600000), b = chip(o); b.style.top = a * 48 + "px"; b.style.height = Math.max(22, (z - a) * 48 - 2) + "px"; b.style.left = 100 * o.lane / lanes.length + "%"; b.style.width = `calc(${100 / lanes.length}% - 3px)`; if (o.e.location) b.append(h("small", {}, o.e.location)); return b; }));
    if (ymd(d) === ymd(zoned())) { const n = h("div", {class: "now"}), t = zoned(); n.style.top = (t.getHours() + t.getMinutes() / 60) * 48 + "px"; c.append(n); }
    return c;
  };
  const g = h("div", {class: "week"}, h("div", {class: "wh"}, h("div", {class: "gut"}), days.map(d => h("div", {class: "dh" + (ymd(d) === ymd(zoned()) ? " t" : "")}, `${pad(d.getDate())}/${pad(d.getMonth() + 1)} ${DN[(d.getDay() + 6) % 7]}`))),
    h("div", {class: "wh ad"}, h("div", {class: "gut"}, "Tüm gün"), days.map(d => h("div", {class: "cell", onclick: () => eventForm({start: ymd(d), end: ymd(d), allday: true})}, occur(d, day0(d, 1)).filter(o => o.e.allday || o.stop - o.s >= 864e5).map(chip), dueOn(d).map(tchip)))),
    h("div", {class: "hours"}, h("div", {class: "gut"}, Array.from({length: 24}, (_, i) => h("div", {class: "hr"}, i ? pad(i) + ":00" : ""))), days.map(col)));
  return g;
}
function agenda(d) {
  const out = [];
  for (let i = 0; i < 30; i++) { const x = day0(d, i), it = [...occur(x, day0(x, 1)).map(chip), ...dueOn(x).map(tchip)]; if (it.length) out.push(h("div", {class: "ag"}, h("b", {}, dfmt(x, {day: "numeric", month: "long", weekday: "long"})), h("div", {}, it))); }
  return h("div", {class: "agenda"}, out.length ? out : blank("cal", "Takvim", "Bu tarihlerde randevu yok."));
}
function eventForm(e) {
  const n = zoned(); n.setMinutes(n.getMinutes() < 30 ? 30 : 60, 0, 0); const z = new Date(+n + 3600000), cal = S.me.settings.cal;
  const ad = h("input", {type: "checkbox", checked: !!e.allday, onchange: () => vis()}), s0 = e.start || `${ymd(n)}T${hm(n)}`, e0 = e.end || `${ymd(z)}T${hm(z)}`;
  const f = {title: h("input", {value: e.title || "", required: true, maxLength: 200, autofocus: true}), location: h("input", {value: e.location || "", maxLength: 200}), sd: h("input", {type: "date", required: true, value: s0.slice(0, 10)}), st: h("input", {type: "time", value: s0.slice(11) || "09:00", "aria-label": "Başlangıç saati"}), ed: h("input", {type: "date", required: true, value: e0.slice(0, 10)}), et: h("input", {type: "time", value: e0.slice(11) || "10:00", "aria-label": "Bitiş saati"}),
    color: pickSel(e.color || "blue", Object.entries(EV)), repeat: pickSel(e.repeat || "", RP, {onchange: () => vis()}), until: h("input", {type: "date", value: e.until || ""}), remind: pickSel(e.remind ?? cal.remind, RM), notes: h("textarea", {rows: 4})}; f.notes.value = e.notes || "";
  const ul = h("label", {}, "Yineleme bitişi (boşsa sürekli)", f.until), vis = () => { f.st.hidden = f.et.hidden = ad.checked; ul.hidden = !f.repeat.value; };
  f.sd.addEventListener("change", () => { if (f.ed.value < f.sd.value) f.ed.value = f.sd.value; }); vis();
  dialog(e.id ? "Randevuyu düzenle" : "Yeni randevu", [h("label", {}, "Başlık", f.title), h("label", {}, "Konum", f.location), h("label", {class: "sw"}, ad, h("i"), h("span", {}, "Tüm gün")), h("div", {class: "two"}, h("label", {}, "Başlangıç", h("div", {class: "dt"}, f.sd, f.st)), h("label", {}, "Bitiş", h("div", {class: "dt"}, f.ed, f.et)), h("label", {}, "Yineleme", f.repeat), h("label", {}, "Hatırlatma", f.remind), h("label", {}, "Renk", f.color), ul), h("label", {}, "Notlar", f.notes)],
    [e.id && {t: "Sil", cls: "dan left", on: async () => { if (!await sure(e.repeat ? "Randevu bütün tekrarlarıyla silinsin mi?" : "Randevu silinsin mi?", "Sil")) return false; await api("/api/items/delete", {kind: "event", ids: [e.id]}); await loadPim(); drawCal(); }}, {t: "Vazgeç"}, {t: "Kaydet", main: true, on: async () => {
      const x = (d, t) => ad.checked ? d.value : `${d.value}T${t.value}`;
      await api("/api/items", {kind: "event", id: e.id || 0, title: f.title.value, location: f.location.value, allday: ad.checked, start: x(f.sd, f.st), end: x(f.ed, f.et), color: f.color.value, repeat: f.repeat.value, until: f.repeat.value ? f.until.value : "", remind: +f.remind.value, notes: f.notes.value}); toast("Randevu kaydedildi"); await loadPim(); drawCal(); }}].filter(Boolean), "ask");
}
const importText = guard(async (kind, text) => { const r = await api("/api/import", {kind, text}); toast(`${r.added} kayıt eklendi` + (r.same ? `, ${r.same} zaten vardı` : "") + (r.skipped ? `, ${r.skipped} okunamadı` : "") + (r.simplified ? `, ${r.simplified} karmaşık yineleme tek seferlik eklendi` : "")); if (kind === "event") { await loadPim(); drawCal(); } else await route(); });
const importFile = guard(async kind => { const f = await pickFile(kind === "event" ? ".ics,text/calendar" : ".vcf,.csv,text/vcard,text/csv"); if (f) await importText(kind, await f.text()); });

/* ---- görevler ---- */
const PR = {high: "Yüksek", normal: "Normal", low: "Düşük"}; const V = {tasks: "", tq: "", notes: new Set(), nq: "", cq: "", csrc: "saved", cview: store.get("cview") || "card", csel: new Set()};
const headBar = (left, q, set) => h("div", {class: "bar"}, left, h("span", {class: "sp"}), h("label", {class: "srch"}, icon("search"), h("input", {type: "search", value: q, placeholder: "Ara", "aria-label": "Ara", oninput: e => set(e.target.value)})));
const tasksPage = guard(async () => { await loadPim(); drawTasks(); });
function drawTasks() {
  if (mod() !== "tasks") return;
  const today = ymd(zoned()), F = {"": ["Açık görevler", t => !t.done], today: ["Bugün", t => !t.done && t.due && t.due <= today], late: ["Geciken", t => !t.done && t.due && t.due < today], done: ["Tamamlanan", t => t.done], all: ["Tümü", () => true]};
  sideList(h("div", {class: "tree"}, Object.entries(F).map(([k, [t, fn]]) => { const n = S.tasks.filter(fn).length; return h("button", {type: "button", class: "d0" + (V.tasks === k ? " on" : ""), onclick: () => { V.tasks = k; closeSide(); drawTasks(); }}, h("span", {}, t), n ? h("b", {class: k === "late" ? "hotb" : ""}, String(n)) : null); })));
  const body = h("div", {class: "scroll"}), draw = () => {
    const q = V.tq.toLocaleLowerCase("tr"), w = {high: 0, normal: 1, low: 2}, L = S.tasks.filter(F[V.tasks][1]).filter(t => (t.title + t.notes).toLocaleLowerCase("tr").includes(q)).sort((a, b) => (a.due || "9").localeCompare(b.due || "9") || w[a.priority] - w[b.priority]);
    body.replaceChildren(L.length ? h("ul", {class: "tasks"}, L.map(t => h("li", {class: t.done ? "done" : ""}, h("input", {type: "checkbox", checked: t.done, "aria-label": "Tamamlandı", onchange: guard(async e => { await api("/api/items", {...t, kind: "task", done: e.target.checked, percent: 0}); await loadPim(); drawTasks(); })}), h("button", {type: "button", class: "tt", onclick: () => taskForm(t)}, h("b", {}, t.title), t.notes ? h("small", {class: "muted"}, t.notes) : null), t.percent && !t.done ? h("progress", {max: 100, value: t.percent, title: `%${t.percent}`}) : null, t.priority !== "normal" ? h("span", {class: "chip " + (t.priority === "high" ? "hot" : "")}, PR[t.priority]) : null, t.due ? h("time", {class: !t.done && t.due < today ? "hot" : ""}, dfmt(asDate(t.due), {day: "numeric", month: "short", year: "numeric"})) : null))) : blank("task", "Görevler", "Gösterilecek öğe yok"));
  };
  panes.replaceChildren(h("div", {class: "full"}, headBar([h("h2", {}, F[V.tasks][0]), V.tasks === "done" && S.tasks.some(t => t.done) ? btn("trash", "Tamamlananları sil", guard(async () => { const ids = S.tasks.filter(t => t.done).map(t => t.id); if (!await sure(`${ids.length} tamamlanmış görev silinsin mi?`, "Sil")) return; await api("/api/items/delete", {kind: "task", ids}); await loadPim(); drawTasks(); }), "dan") : null], V.tq, v => { V.tq = v; draw(); }), body)); draw();
}
function taskForm(t) {
  const f = {title: h("input", {value: t.title || "", required: true, maxLength: 200, autofocus: true}), due: h("input", {type: "date", value: t.due || ""}), priority: pickSel(t.priority || "normal", Object.entries(PR)), percent: pickSel(t.done ? 0 : t.percent || 0, [0, 10, 25, 50, 75, 90].map(x => [x, "%" + x])), notes: h("textarea", {rows: 5}), done: h("input", {type: "checkbox", checked: !!t.done})}; f.notes.value = t.notes || "";
  const done = async () => { await loadPim(); drawTasks(); drawCal(); };
  dialog(t.id ? "Görevi düzenle" : "Yeni görev", [h("label", {}, "Başlık", f.title), h("div", {class: "two"}, h("label", {}, "Bitiş tarihi", f.due), h("label", {}, "Öncelik", f.priority), h("label", {}, "İlerleme", f.percent), h("label", {class: "sw"}, f.done, h("i"), h("span", {}, "Tamamlandı"))), h("label", {}, "Notlar", f.notes)],
    [t.id && {t: "Sil", cls: "dan left", on: async () => { if (!await sure("Görev silinsin mi?", "Sil")) return false; await api("/api/items/delete", {kind: "task", ids: [t.id]}); await done(); }}, {t: "Vazgeç"}, {t: "Kaydet", main: true, on: async () => { await api("/api/items", {kind: "task", id: t.id || 0, title: f.title.value, due: f.due.value, priority: f.priority.value, percent: +f.percent.value, notes: f.notes.value, done: f.done.checked}); toast("Görev kaydedildi"); await done(); }}].filter(Boolean), "ask");
}

/* ---- notlar ---- */
const NC = {white: "Beyaz", yellow: "Sarı", pink: "Pembe", green: "Yeşil", blue: "Mavi"};
const notesPage = guard(async () => { const {items} = await api("/api/items?kind=note"); S.notes = items; drawNotes(); });
function drawNotes() {
  if (mod() !== "notes") return;
  sideList(Object.entries(NC).map(([k, t]) => cbx("n-" + k, !V.notes.has(k), t, e => { e.target.checked ? V.notes.delete(k) : V.notes.add(k); drawNotes(); })));
  const body = h("div", {class: "scroll"}), draw = () => { const q = V.nq.toLocaleLowerCase("tr"), L = S.notes.filter(n => !V.notes.has(n.color) && (n.title + n.text).toLocaleLowerCase("tr").includes(q)).sort((a, b) => b.updated - a.updated); body.replaceChildren(L.length ? h("div", {class: "cards"}, L.map(n => h("button", {type: "button", class: "nt n-" + n.color, onclick: () => noteForm(n)}, n.title ? h("b", {}, n.title) : null, h("p", {}, n.text), h("small", {}, when(n.updated))))) : blank("note", "Notlar", "Gösterilecek öğe yok")); };
  panes.replaceChildren(h("div", {class: "full"}, headBar(h("h2", {}, "Notlar"), V.nq, v => { V.nq = v; draw(); }), body)); draw();
}
function noteForm(n) {
  const t = h("input", {value: n.title || "", maxLength: 200, "aria-label": "Başlık", placeholder: "Başlık (isteğe bağlı)"}), x = h("textarea", {rows: 10, autofocus: true, "aria-label": "Not"}), c = pickSel(n.color || "yellow", Object.entries(NC)); x.value = n.text || "";
  dialog(n.id ? "Notu düzenle" : "Yeni not", [t, x, h("label", {}, "Renk", c)], [n.id && {t: "Sil", cls: "dan left", on: async () => { if (!await sure("Not silinsin mi?", "Sil")) return false; await api("/api/items/delete", {kind: "note", ids: [n.id]}); if (mod() === "notes") await notesPage(); }}, {t: "Vazgeç"}, {t: "Kaydet", main: true, on: async () => { await api("/api/items", {kind: "note", id: n.id || 0, title: t.value, text: x.value, color: c.value}); toast("Not kaydedildi"); if (mod() === "notes") await notesPage(); }}].filter(Boolean), "ask");
}

/* ---- kişiler ---- */
const contactsPage = guard(async () => { S.people = (await api("/api/contacts?limit=2000")).contacts; V.csel.clear(); drawContacts(); });
function drawContacts() {
  if (mod() !== "contacts") return;
  const src = {saved: ["Kişilerim", c => c.saved], auto: ["Yazıştıklarım", c => !c.saved], all: ["Tümü", () => true]};
  sideList(h("div", {class: "tree"}, Object.entries(src).map(([k, [t, fn]]) => h("button", {type: "button", class: "d0" + (V.csrc === k ? " on" : ""), onclick: () => { V.csrc = k; V.csel.clear(); closeSide(); drawContacts(); }}, h("span", {}, t), h("b", {}, String(S.people.filter(fn).length))))));
  const del = guard(async list => { if (!await sure(list.length === 1 ? `${who(list[0])} silinsin mi?` : `${list.length} kişi silinsin mi?`, "Sil")) return; for (const c of list) await api("/api/contacts", {email: c.email, delete: true}); await contactsPage(); });
  const more = c => [{t: "E-posta yaz", ic: "mail", on: () => compose({to: addr(c)})}, {t: c.saved ? "Düzenle" : "Kişilere kaydet", ic: "drafts", on: () => contactForm(c)}, {t: "İletilerini ara", ic: "search", on: () => { S.q = c.email; S.adv = {}; S.filter = ""; S.page = 1; S.list = null; S.folder = "INBOX"; location.hash = "#/INBOX"; }}, "-", {t: "Sil", ic: "trash", on: () => del([c])}];
  const body = h("div", {class: "scroll"}), draw = () => {
    const q = V.cq.toLocaleLowerCase("tr"), L = S.people.filter(src[V.csrc][1]).filter(c => [c.name, c.email, c.company, c.phone, c.title].join(" ").toLocaleLowerCase("tr").includes(q)).sort((a, b) => who(a).localeCompare(who(b), "tr"));
    const pick = c => h("button", {type: "button", class: "pick", role: "checkbox", "aria-checked": String(V.csel.has(c.email)), "aria-label": "Seç", onclick: e => { e.stopPropagation(); V.csel.has(c.email) ? V.csel.delete(c.email) : V.csel.add(c.email); drawContacts(); }}, V.csel.has(c.email) ? h("span", {class: "av lg ok"}, icon("check")) : avatar(c, "lg")), dots = c => { const b = ib("dots", "İşlemler", e => { e.stopPropagation(); menu(b, more(c)); }, "ghost"); return b; };
    body.replaceChildren(!L.length ? blank("users", "Kişiler", V.csrc === "saved" ? "Henüz kişi eklemedin. Yazıştığın adresler “Yazıştıklarım” altında toplanır." : "Gösterilecek öğe yok") : V.cview === "card" ? h("div", {class: "cards"}, L.map(c => h("div", {class: "ct1", onclick: () => contactForm(c)}, pick(c), h("div", {}, h("b", {}, who(c)), h("div", {class: "small"}, c.email), h("small", {class: "muted"}, [c.title, c.company].filter(Boolean).join(" · ") || c.phone || "")), dots(c))))
      : h("div", {class: "tbl"}, h("table", {}, h("thead", {}, h("tr", {}, ["", "Ad", "E-posta", "Telefon", "Şirket", ""].map(t => h("th", {}, t)))), h("tbody", {}, L.map(c => h("tr", {onclick: () => contactForm(c)}, h("td", {}, pick(c)), h("td", {}, h("b", {}, c.name || "—")), h("td", {}, c.email), h("td", {}, c.phone || ""), h("td", {}, c.company || ""), h("td", {}, dots(c))))))));
  }, sel = () => S.people.filter(c => V.csel.has(c.email));
  panes.replaceChildren(h("div", {class: "full"}, headBar([mb(V.cview === "card" ? "panel" : "menu", V.cview === "card" ? "Kart görünümü" : "Liste görünümü", () => [["card", "Kart görünümü"], ["list", "Liste görünümü"]].map(([k, t]) => ({t, check: V.cview === k, on: () => { V.cview = k; store.set("cview", k); drawContacts(); }})), "Görünüm"), V.csel.size ? [btn("mail", `${V.csel.size} kişiye yaz`, () => compose({to: sel().map(addr).join(", ")})), btn("trash", "Sil", () => del(sel()), "dan")] : null,
    mb("dots", "", () => [{t: "İçe aktar (.vcf, .csv)", ic: "in", on: () => importFile("contact")}, {t: "Dışa aktar (.vcf)", ic: "down", on: () => { location.href = "/api/export?kind=contact"; }}], "İşlemler")], V.cq, v => { V.cq = v; draw(); }), body)); draw();
}
function contactForm(c) {
  const i = (k, t = "text", x = {}) => h("input", {type: t, value: c[k] || "", ...x}), f = {name: i("name", "text", {maxLength: 100, autofocus: true}), email: i("email", "email", {required: true}), phone: i("phone", "tel"), company: i("company"), title: i("title"), address: h("textarea", {rows: 2}), notes: h("textarea", {rows: 3})}; f.address.value = c.address || ""; f.notes.value = c.notes || "";
  dialog(c.saved ? "Kişiyi düzenle" : "Yeni kişi", h("div", {class: "two"}, h("label", {class: "span2"}, "Ad soyad", f.name), h("label", {}, "E-posta", f.email), h("label", {}, "Telefon", f.phone), h("label", {}, "Şirket", f.company), h("label", {}, "Unvan", f.title), h("label", {class: "span2"}, "Adres", f.address), h("label", {class: "span2"}, "Notlar", f.notes)), [{t: "Vazgeç"}, {t: "Kaydet", main: true, on: async () => {
    await api("/api/contacts", Object.fromEntries(Object.entries(f).map(([k, e]) => [k, e.value]))); if (c.saved && c.email !== f.email.value.trim().toLowerCase()) await api("/api/contacts", {email: c.email, delete: true}); toast("Kişi kaydedildi"); if (mod() === "contacts") await contactsPage(); }}], "ask");
}
