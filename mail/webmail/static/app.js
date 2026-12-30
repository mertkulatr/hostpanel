"use strict";
/* Hostpanel webmail: ortak parçalar ve posta görünümü. Sunucudan gelen metin yalnızca textContent ile yazılır;
   innerHTML sadece sunucunun editor_html() süzgecinden geçmiş alıntı ve imzada kullanılır. İleti gövdesi betiksiz çerçevededir. */
const root = document.getElementById("root");
const S = {me: null, folders: [], folder: "INBOX", page: 1, q: "", adv: {}, filter: "", list: null, sel: new Set(), last: 0, msg: null, comp: null, pending: null, events: [], tasks: [], jobs: 0};
const POP = new URLSearchParams(location.search).has("pop");
let poll = null, seq = 0;
const live = {at: 0, full: 0, sig: "", next: 0, busy: false};  // kendiliğinden yenileme

/* ---- ortak parçalar ---- */
function h(tag, props, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "class") e.className = v;
    else if (k in e && k !== "list" && typeof v !== "string") e[k] = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  if ("value" in (props || {}) && "value" in e) e.value = props.value;
  e.append(...kids.flat(9).filter(x => x != null && x !== false));
  return e;
}
function icon(n, cls = "") {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), u = document.createElementNS(s.namespaceURI, "use");
  s.setAttribute("class", "i " + cls); s.setAttribute("aria-hidden", "true"); u.setAttribute("href", "#i-" + n); s.append(u);
  return s;
}
const btn = (ic, text, on, cls = "", title) =>
  h("button", {type: "button", class: "btn " + cls, onclick: on, title: title || text, "aria-label": title || text}, ic && icon(ic), text ? h("span", {}, text) : null);
const ib = (ic, title, on, cls = "") => btn(ic, "", on, "sq " + cls, title);
/* Menü düğmesi: items çağrıldığında {t, ic, on, check, dot, off} listesi ("-" ayraç) döner */
const mb = (ic, text, items, title, cls = "") => {
  const b = btn(ic, text, () => menu(b, items()), cls + (text ? "" : " sq"), title); b.setAttribute("aria-haspopup", "menu");
  if (text || !ic) b.append(icon("dn", "car")); return b;
};
const split = (main, items, title) => h("span", {class: "split"}, main, (() => { const b = btn("dn", "", () => menu(b, items()), "sq " + main.className.replace("btn", ""), title); b.setAttribute("aria-haspopup", "menu"); return b; })());
let openMenu = null;
function menu(at, items) {
  const again = openMenu && openMenu.at === at; closeMenu(); if (again) return;
  const el = h("div", {class: "menu", role: "menu"}, items.filter(Boolean).map(i => i === "-" ? h("hr") : h("button", {type: "button", role: "menuitem", disabled: i.off, onclick: () => { closeMenu(); i.on(); }},
    h("i", {class: "ck"}, i.check ? icon("check") : i.ic ? icon(i.ic) : null), h("span", {}, i.t), i.dot ? h("i", {class: "dot k-" + i.dot}) : null)));
  document.body.append(el);
  const r = at.getBoundingClientRect ? at.getBoundingClientRect() : {left: at.x, bottom: at.y, top: at.y, right: at.x}, w = el.offsetWidth, hh = el.offsetHeight;
  el.style.left = Math.max(6, Math.min(r.left, innerWidth - w - 6)) + "px";
  el.style.top = (r.bottom + hh + 8 > innerHeight && r.top > hh ? r.top - hh - 2 : Math.max(6, Math.min(r.bottom + 2, innerHeight - hh - 6))) + "px";
  openMenu = {el, at}; el.querySelector("button")?.focus({preventScroll: true});
}
function closeMenu() { if (openMenu) { openMenu.el.remove(); openMenu = null; } }
addEventListener("mousedown", e => { if (openMenu && !openMenu.el.contains(e.target) && !(openMenu.at.contains && openMenu.at.contains(e.target))) closeMenu(); });
addEventListener("blur", closeMenu); addEventListener("resize", closeMenu);
addEventListener("keydown", e => {
  if (!openMenu) return;
  if (e.key === "Escape") { const a = openMenu.at; closeMenu(); a.focus?.(); e.stopPropagation(); }
  if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    const b = [...openMenu.el.querySelectorAll("button:not(:disabled)")], i = b.indexOf(document.activeElement);
    b[(i + (e.key === "ArrowDown" ? 1 : b.length - 1)) % b.length].focus(); e.preventDefault();
  }
}, true);
/* Pencere: içerik ve düğmeler; {t, cls, on} on() false dönerse açık kalır */
function dialog(title, body, buttons, cls = "") {
  const d = h("dialog", {class: "dlg " + cls, "aria-label": title, onclose: () => d.remove()});
  const run = b => guard(async () => { if (!b.on || await b.on() !== false) d.close(); });
  let touched = false; const quit = async () => { if (!touched || !cls.includes("ask") || await sure("Yazdıkların kaydedilmedi. Kaydetmeden kapatılsın mı?", "Kaydetmeden kapat")) d.close(); };
  d.addEventListener("input", () => { touched = true; }); d.addEventListener("cancel", e => { if (e.target === d && touched && cls.includes("ask")) { e.preventDefault(); quit(); } });
  d.append(h("form", {onsubmit: e => { e.preventDefault(); const p = buttons.find(b => b.main); if (p) run(p)(); }}, h("header", {}, h("b", {}, title), ib("x", "Kapat", quit, "ghost")), h("div", {class: "in"}, body),
    h("footer", {}, buttons.map(b => h("button", b.main ? {class: "btn " + (b.cls || "pri")} : {type: "button", class: "btn " + (b.cls || ""), onclick: run(b)}, b.t)))));
  document.body.append(d); d.showModal(); (d.querySelector("[autofocus]") || d.querySelector(".in input,.in textarea,.in select"))?.focus();
  return d;
}
const sure = (text, yes, danger = true) => new Promise(ok => { let r = false; dialog("Onay", h("p", {}, text), [{t: "Vazgeç"}, {t: yes, main: true, cls: danger ? "dan" : "pri", on: () => { r = true; }}], "sm").addEventListener("close", () => ok(r)); });
const ask = (title, value = "", hint = "") => new Promise(ok => { let r = null; const i = h("input", {value, required: true, "aria-label": title}); dialog(title, [i, hint && h("p", {class: "muted small"}, hint)], [{t: "Vazgeç"}, {t: "Tamam", main: true, on: () => { r = i.value.trim(); return !!r; }}], "sm").addEventListener("close", () => ok(r)); });
function toast(t, bad, action) {
  const e = h("div", {class: "toast" + (bad ? " bad" : "")}, h("span", {}, t), action && h("button", {type: "button", onclick: () => { e.remove(); action.on(); }}, action.t));
  document.getElementById("toasts").append(e);
  if (!(action && action.keep)) setTimeout(() => e.remove(), bad ? 7000 : 3500);
  return e;
}
async function api(path, data, raw) {
  const o = {headers: {"X-Webmail": "1"}, credentials: "same-origin"};
  if (raw) { o.method = "POST"; o.body = raw; }
  else if (data !== undefined) { o.method = "POST"; o.body = JSON.stringify(data); o.headers["Content-Type"] = "application/json"; }
  let r, j;
  try { r = await fetch(path, o); } catch { throw new Error("Bağlantı kurulamadı."); }
  try { j = await r.json(); } catch { j = {error: r.status === 429 ? "Çok fazla istek, biraz bekle." : r.status === 413 ? "Dosya çok büyük." : "Sunucu hatası (" + r.status + ")."}; }
  if (j.login) { login(S.me ? j.error : ""); }
  if (!r.ok) throw Object.assign(new Error(j.error || "Hata"), {login: j.login, confirm: j.confirm, code: j.code});
  return j;
}
const guard = fn => async (...a) => { try { return await fn(...a); } catch (e) { if (!e.login) toast(e.message, true); } };
const NAMES = {inbox: "Gelen Kutusu", drafts: "Taslaklar", sent: "Gönderilenler", archive: "Arşiv", junk: "Gereksiz E-posta", trash: "Çöp Kutusu"};
const CATS = {red: "Kırmızı", blue: "Mavi", purple: "Mor", yellow: "Sarı", orange: "Turuncu", green: "Yeşil"};
const catName = c => S.me.settings.cats[c] || CATS[c] + " kategori";
const fname = f => NAMES[f.role] || f.name.split("/").pop();
const fpath = f => f.name.split("/").map((p, i, a) => { const x = S.folders.find(y => y.name === a.slice(0, i + 1).join("/")); return x ? fname(x) : p; }).join(" / ");
const folderOpts = (keep = () => true) => S.folders.filter(keep).map(f => h("option", {value: f.name}, "\u00a0".repeat(4 * (f.name.split("/").length - 1)) + fname(f)));
const roleOf = n => (S.folders.find(f => f.name === n) || {}).role || "";
const size = b => b < 1024 ? b + " B" : b < 1048576 ? (b / 1024).toFixed(1).replace(".", ",") + " KB" : b < 1073741824 ? (b / 1048576).toFixed(1).replace(".", ",") + " MB" : (b / 1073741824).toFixed(1).replace(".", ",") + " GB";
const who = p => p ? p.name || p.email : "(bilinmiyor)";
const full = p => p.name ? `${p.name} <${p.email}>` : p.email;
const addr = p => p.name ? `"${p.name.replace(/["\\]/g, "")}" <${p.email}>` : p.email;
function avatar(p, cls = "") {
  const t = who(p), k = (p && p.email) || t; let n = 0; for (const c of k) n = (n * 31 + c.codePointAt(0)) >>> 0;
  return h("span", {class: `av c${n % 10} ${cls}`, "aria-hidden": "true"}, ([...t.replace(/^[^\p{L}\p{N}]+/u, "")][0] || "?").toLocaleUpperCase("tr"));
}
/* Seçilen bölgenin duvar saatini yerel alanlarında taşıyan tarih; bölge seçilmemişse cihazın saati. unzone tersini yapar. */
function zoned(d = new Date()) {
  const z = S.me && S.me.settings.tz; if (!z) return new Date(d);
  try { const p = Object.fromEntries(new Intl.DateTimeFormat("en-US", {timeZone: z, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric"}).formatToParts(d).map(x => [x.type, +x.value])); return new Date(p.year, p.month - 1, p.day, p.hour, p.minute, p.second); }
  catch { return new Date(d); }
}
const unzone = w => { let t = +w; for (let i = 0; i < 2; i++) t += +w - +zoned(new Date(t)); return new Date(t); };
function when(ts, long) {
  if (!ts) return "";
  const d = zoned(new Date(ts * 1000)), n = zoned();
  if (long) return d.toLocaleString("tr-TR", {dateStyle: "long", timeStyle: "short"});
  if (d.toDateString() === n.toDateString()) return d.toLocaleTimeString("tr-TR", {hour: "2-digit", minute: "2-digit"});
  return d.toLocaleDateString("tr-TR", {day: "numeric", month: "2-digit", year: "numeric"});
}
function theme(t) { t === "light" || t === "dark" ? document.documentElement.dataset.theme = t : delete document.documentElement.dataset.theme; }
const isDark = () => S.me.settings.theme === "dark" || (S.me.settings.theme !== "light" && matchMedia("(prefers-color-scheme:dark)").matches);
const saveSettings = async d => { S.me.settings = (await api("/api/settings", d)).settings; theme(S.me.settings.theme); };
const pickSel = (v, o, props = {}) => { const e = h("select", props, o.map(([k, t]) => h("option", {value: String(k)}, t))); e.value = String(v); return e; };
const sw = (on, text, fn) => h("label", {class: "sw"}, h("input", {type: "checkbox", checked: on, onchange: fn}), h("i"), h("span", {}, text));
const pickFile = accept => new Promise(ok => { const i = h("input", {type: "file", accept, onchange: () => ok(i.files[0])}); i.click(); });
const store = {get: k => { try { return localStorage.getItem("wm-" + k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem("wm-" + k, v); } catch { /* kapalı olabilir */ } }};

/* ---- giriş ---- */
function login(msg, good) {
  clearInterval(poll); Object.assign(S, {me: null, edit: null, comp: null, pending: null, list: null, msg: null, events: [], tasks: []}); S.sel.clear(); document.title = "Webmail"; closeMenu(); document.querySelectorAll("dialog").forEach(d => d.close());
  const err = h("div", {class: "err", role: "alert", hidden: !msg}, msg || "");
  const user = h("input", {type: "email", autocomplete: "username", required: true, name: "user"});
  const pw = h("input", {type: "password", autocomplete: "current-password", required: true, name: "password"});
  const rem = h("input", {type: "checkbox"}), go = h("button", {class: "btn pri"}, "Giriş Yap");
  const code = codeIn({maxLength: 20, inputMode: "text"}), first = h("div"), second = h("div", {hidden: true}, h("label", {}, "Doğrulama uygulamasındaki kod", code), h("p", {class: "muted small"}, "Telefonun yanında değilse kurtarma kodlarından birini yazabilirsin.")); code.required = false;
  root.replaceChildren(h("div", {class: "login"}, h("form", {onsubmit: async e => {
    e.preventDefault(); go.disabled = true; err.hidden = true;
    try {
      const r = await api("/login", {user: user.value, password: pw.value, remember: rem.checked, code: second.hidden ? "" : code.value});
      if (r.code) { first.hidden = true; second.hidden = false; code.required = true; go.disabled = false; code.focus(); return; }
      await start();
    } catch (x) { err.textContent = x.message; err.hidden = false; go.disabled = false; if (x.code) code.select(); else { second.hidden = true; first.hidden = false; code.value = ""; code.required = false; pw.select(); } }
  }}, h("img", {src: "/static/icon.svg", alt: ""}), h("h1", {}, "Webmail"), h("p", {class: "muted"}, "E-posta hesabınla giriş yap"), good ? h("div", {class: "note okn", role: "status"}, good) : null, err, first, second, h("div", {class: "ends"}, h("button", {type: "button", class: "lnk", onclick: () => forgotPage(user.value)}, "Şifremi unuttum"), go))));
  first.append(h("label", {}, "E-posta adresi", user), h("label", {}, "Şifre", pw), h("label", {class: "sw"}, rem, h("i"), h("span", {}, "Beni hatırla")));
  user.focus();
}

/* ---- iskelet ---- */
const MODS = [["mail", "E-posta", "mail"], ["calendar", "Takvim", "cal"], ["contacts", "Kişiler", "users"], ["tasks", "Görevler", "task"], ["notes", "Notlar", "note"], ["settings", "Ayarlar", "settings"]];
let app, side, panes, listEl, readEl, mods;
const NEW = () => [{t: "E-posta", ic: "mail", on: () => compose({})}, {t: "Randevu", ic: "cal", on: () => eventForm({})}, {t: "Kişi", ic: "users", on: () => contactForm({})}, {t: "Görev", ic: "task", on: () => taskForm({})}, {t: "Not", ic: "note", on: () => noteForm({})}];
async function start() {
  S.me = await api("/api/me"); theme(S.me.settings.theme); C.date = day0(zoned());
  if (S.me.setup && !POP) await wizard();
  side = h("nav", {class: "side", "aria-label": "Yan menü"}); panes = h("main", {class: "panes"});
  listEl = h("section", {class: "list", "aria-label": "İletiler"}); readEl = h("section", {class: "read", "aria-label": "İleti"});
  mods = h("nav", {class: "mods", "aria-label": "Bölümler"});
  const neu = btn("plus", "Yeni", () => ({calendar: () => eventForm({}), contacts: () => contactForm({}), tasks: () => taskForm({}), notes: () => noteForm({})}[mod()] || (() => compose({})))(), "new");
  const me = h("button", {type: "button", class: "me", title: S.me.user, "aria-label": "Hesap menüsü", onclick: () => menu(me, [
    {t: S.me.user, ic: "mail", on: () => { location.hash = "#settings"; }}, "-", {t: isDark() ? "Açık temaya geç" : "Koyu temaya geç", ic: "moon", on: guard(() => saveSettings({theme: isDark() ? "light" : "dark"}))},
    {t: "Kısayollar", ic: "keys", on: keysHelp}, {t: "Ayarlar", ic: "settings", on: () => { location.hash = "#settings"; }}, "-", {t: "Çıkış yap", ic: "logout", on: guard(async () => { if (!await leave()) return; if (S.pending) await S.pending.flush(); await api("/logout", {}); login(); })}])}, avatar({email: S.me.user, name: S.me.settings.name || S.me.user}));
  app = h("div", {class: "app" + (POP ? " pop" : "") + (store.get("side") === "0" ? " noside" : "")}, h("header", {class: "top"},
    ib("panel", "Yan menüyü aç / kapat", () => { if (matchMedia("(max-width:1000px)").matches) app.classList.toggle("open"); else store.set("side", app.classList.toggle("noside") ? "0" : "1"); }, "tb"), mods, split(neu, NEW, "Yeni öğe türü"), h("span", {class: "sp"}),
    ib("keys", "Klavye kısayolları", keysHelp, "tb wide"), ib("search", "Gelişmiş arama", advanced, "tb"), makeBell(), me), S.me.support && h("div", {class: "sup", role: "status"}, icon("shield"), h("span", {}, h("b", {}, "Yönetici oturumu: "), `${S.me.user} kutusundasın. İleti gönderilemez, kalıcı silinemez, şifre ve güvenlik değiştirilemez. ${new Date(S.me.support.until * 1000).toLocaleTimeString("tr-TR", {hour: "2-digit", minute: "2-digit"})} olunca kapanır.`),
    btn("logout", "Oturumu kapat", guard(async () => { if (!await leave()) return; await api("/logout", {}); login("", "Yönetici oturumu kapandı. Bu sekmeyi kapatabilirsin."); }))), side, panes);
  app.classList.toggle("support", !!S.me.support);
  root.replaceChildren(app); const w = store.get("list"); if (w) panes.style.setProperty("--list", w + "px");
  await loadFolders(); await route();
  live.next = (S.folders.find(f => f.name === "INBOX") || {}).next || 0; live.sig = ""; live.at = live.full = Date.now(); clearInterval(poll); poll = setInterval(tick, 10000);
  loadPim().catch(() => {});
}
function mod() { const m = /^#(calendar|contacts|tasks|notes|settings)\b/.exec(location.hash); return m ? m[1] : "mail"; }
/* 10 saniyede bir (sekme arkadayken 30) yalnızca klasör sayıları sorulur; liste, klasör değiştiyse ya da 2 dakikada bir (başka cihazdaki bayrak vb.) yenilenir */
async function tick() {
  const bg = document.hidden;
  if (!S.me || live.busy || (bg && Date.now() - live.at < 29000)) return;
  live.busy = true; live.at = Date.now();
  try {
    remind();
    await loadFolders(true, bg); if (!bg) await refreshMe();
    const box = S.folders.find(f => f.name === "INBOX"), cur = S.folders.find(f => f.name === S.folder), old = live.next;
    if (box) live.next = box.next;
    if (old && box && box.next > old && box.unseen && !POP) fresh(old, bg).catch(() => {});
    if (bg || POP || mod() !== "mail" || !cur || S.busy || S.drag || openMenu) return;  // açık menü ve sürükleme bozulmaz; sonraki turda yenilenir
    const sig = [cur.name, cur.next, cur.total, cur.unseen].join("|"), full = Date.now() - live.full > 120000;
    if (sig === live.sig && !full) return;
    await load(true); live.sig = sig; if (full) live.full = Date.now();
  } catch { /* bir sonraki turda yeniden denenir */ } finally { live.busy = false; }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
addEventListener("online", () => tick());
async function fresh(since, bg) {
  const r = await api("/api/messages?" + new URLSearchParams({folder: "INBOX", filter: "unseen", ...(bg ? {bg: 1} : {})})), n = r.messages.filter(m => m.uid >= since);
  if (n.length) notify(n.length > 1 ? n.length + " yeni ileti" : "Yeni ileti", n.length > 1 ? n.slice(0, 3).map(m => who(m.from[0])).join(", ") : `${who(n[0].from[0])} · ${n[0].subject || "(konu yok)"}`);
}
function notify(title, body) {
  toast(title + (body ? ": " + body : ""));
  if (S.me.settings.notify && document.hidden && "Notification" in window && Notification.permission === "granted") { const n = new Notification(title, {body, icon: "/static/icon.svg"}); n.onclick = () => { window.focus(); n.close(); }; }
}
async function loadFolders(quiet, bg) {
  const q = bg ? "?bg=1" : "", was = JSON.stringify([S.folders, S.jobs, S.jobsBad]);
  const [f, j] = await Promise.all([api("/api/folders" + q), api("/api/scheduled" + q)]); S.folders = f.folders; S.jobs = j.jobs.length; S.jobsBad = j.jobs.some(x => x.state === "failed");
  if (quiet && was === JSON.stringify([S.folders, S.jobs, S.jobsBad])) return;
  drawMods(); if (mod() === "mail") drawSide();
}
function drawMods() {
  const inbox = S.folders.find(f => f.name === "INBOX"), n = inbox ? inbox.unseen : 0, cur = mod();
  document.title = (n ? `(${n}) ` : "") + (S.msg && POP ? S.msg.subject : S.me.user);
  mods.replaceChildren(...MODS.map(([k, t, ic]) => h("a", {href: k === "mail" ? "#/" + encodeURIComponent(S.folder) : "#" + k, class: k === cur ? "on" : "", title: t, "aria-current": k === cur ? "page" : null}, icon(ic), h("span", {}, t), k === "mail" && n ? h("b", {}, n > 99 ? "99+" : String(n)) : null)));
}
const quotaBar = () => { const m = S.me, q = m.quota, out = h("div", {class: "foot"});
  if (m.limit) out.append(h("span", {class: m.sent_today >= m.limit * .8 ? "hot" : "", title: "Bugün gönderilen / günlük sınır (alıcı)"}, `Gönderim ${m.sent_today}/${m.limit}`));
  if (q && q.total) out.append(h("span", {class: "sp"}), h("span", {class: q.used > q.total * .9 ? "hot" : "", title: `${size(q.used)} / ${size(q.total)}`}, `${size(q.used)} (%${Math.round(100 * q.used / q.total)})`)); return out; };
const setSide = (...k) => side.replaceChildren(h("div", {class: "sidein"}, k), quotaBar());
const closeSide = () => app.classList.remove("open");
function drawSide() {
  const shut = new Set((store.get("shut") || "").split("\n")), names = S.folders.map(f => f.name), top = side.querySelector(".sidein")?.scrollTop || 0;
  const drop = f => ({ondragover: e => { if (S.drag && f.name !== S.folder) { e.preventDefault(); e.currentTarget.classList.add("drop"); } }, ondragleave: e => e.currentTarget.classList.remove("drop"), ondrop: e => { e.preventDefault(); e.currentTarget.classList.remove("drop"); if (S.drag) act("move", S.drag, {target: f.name}); }});
  const row = f => {
    const kids = names.some(n => n.startsWith(f.name + "/")), depth = f.name.split("/").length - 1, n = f.role === "drafts" ? f.total : ["trash", "sent"].includes(f.role) ? 0 : f.unseen;
    const a = h("a", {href: "#/" + encodeURIComponent(f.name), class: "d" + Math.min(4, depth) + (f.name === S.folder ? " on" : ""), title: fpath(f), onclick: e => { if (f.noselect) { e.preventDefault(); fold(f.name); } else closeSide(); }, ...(f.noselect ? {} : drop(f)), oncontextmenu: e => { e.preventDefault(); menu({x: e.clientX, y: e.clientY}, folderMenu(f)); }},
      kids ? h("button", {type: "button", class: "tw", "aria-label": "Alt klasörler", "aria-expanded": String(!shut.has(f.name)), onclick: e => { e.preventDefault(); e.stopPropagation(); fold(f.name); }}, icon(shut.has(f.name) ? "rt" : "dn")) : null,
      h("span", {}, fname(f)), n ? h("b", {}, String(n)) : null);
    return a;
  };
  const vis = f => !f.name.split("/").slice(0, -1).some((_, i, p) => shut.has(p.slice(0, i + 1).join("/")));
  const under = f => roleOf(f.name.split("/")[0]), sys = S.folders.filter(f => under(f) && vis(f)), own = S.folders.filter(f => !under(f) && vis(f)), cur = S.folders.find(f => f.name === S.folder);
  setSide(h("div", {class: "bar"}, ib("plus", "Yeni klasör", () => newFolder(cur)), mb("dots", "", () => folderMenu(cur), "Klasör işlemleri")),
    h("div", {class: "tree"}, sys.map(row), h("a", {href: "#/~planned", class: "d0" + (S.folder === "~planned" ? " on" : ""), onclick: closeSide}, h("span", {}, "Planlandı"), S.jobs ? h("b", {class: S.jobsBad ? "hotb" : ""}, String(S.jobs)) : null), own.length ? h("hr") : null, own.map(row)));
  side.querySelector(".sidein").scrollTop = top;
}
function fold(name, open) {
  const shut = new Set((store.get("shut") || "").split("\n").filter(Boolean));
  if (open) name.split("/").forEach((_, i, a) => shut.delete(a.slice(0, i + 1).join("/"))); else shut.has(name) ? shut.delete(name) : shut.add(name);
  store.set("shut", [...shut].join("\n")); drawSide();
}
/* Klasör adı ve üst klasörü; tamamlanınca tam ad ("Üst/Alt") ile on() çağrılır */
function folderDlg(title, leaf, parent, skip, on) {
  const n = h("input", {value: leaf, required: true, maxLength: 100, autofocus: true}), up = h("select", {}, h("option", {value: ""}, "(En üst düzey)"), folderOpts(f => !skip || (f.name !== skip && !f.name.startsWith(skip + "/"))));
  up.value = parent; if (up.selectedIndex < 0) up.value = "";
  dialog(title, [h("label", {}, "Klasör adı", n), h("label", {}, "Şunun altında", up)], [{t: "Vazgeç"}, {t: "Kaydet", main: true, on: async () => { const v = n.value.trim(); if (!v) return false; await on((up.value ? up.value + "/" : "") + v); }}], "sm");
}
const newFolder = f => folderDlg("Yeni klasör", "", f ? f.name : "", "", async n => { await api("/api/folders", {op: "create", name: n}); await loadFolders(); if (n.includes("/")) fold(n.slice(0, n.lastIndexOf("/")), true); toast("Klasör oluşturuldu"); });
const editFolder = f => folderDlg("Yeniden adlandır / taşı", f.name.split("/").pop(), f.name.split("/").slice(0, -1).join("/"), f.name, async n => {
  if (n === f.name) return;
  await api("/api/folders", {op: "rename", name: f.name, to: n}); await loadFolders(); if (n.includes("/")) fold(n.slice(0, n.lastIndexOf("/")), true);
  if (S.folder === f.name || S.folder.startsWith(f.name + "/")) location.hash = "#/" + encodeURIComponent(n + S.folder.slice(f.name.length));
});
const folderMenu = f => [f && {t: "Altına klasör oluştur", ic: "plus", on: () => newFolder(f)}, {t: "Yeni ana klasör", ic: "folder", on: () => newFolder()}, f && "-", f && {t: "Tümünü okundu yap", ic: "mail", off: !f.unseen, on: guard(async () => { await api("/api/action", {op: "read", all: true, folder: f.name}); await loadFolders(); if (f.name === S.folder) await load(true); })},
  f && !f.role && {t: "Yeniden adlandır / taşı", ic: "drafts", on: () => editFolder(f)},
  f && f.role !== "trash" && {t: "Klasördekilerin tümünü sil", ic: "trash", off: !f.total, on: guard(async () => { const gone = ["junk", "drafts"].includes(f.role); if (!await sure(`"${fname(f)}" klasöründeki ${f.total} ileti ${gone ? "kalıcı olarak silinsin" : "çöp kutusuna taşınsın"} mi?`, "Tümünü sil")) return; await api("/api/action", {op: "delete", all: true, folder: f.name}); S.msg = null; await loadFolders(); if (f.name === S.folder) { nav(); await load(); } })},
  f && ["trash", "junk"].includes(f.role) && {t: "Klasörü boşalt (kalıcı)", ic: "trash", off: !f.total, on: guard(async () => { if (!await sure(`"${fname(f)}" içindeki ${f.total} ileti kalıcı olarak silinsin mi?`, "Boşalt")) return; await api("/api/folders", {op: "empty", name: f.name}); S.msg = null; await loadFolders(); if (f.name === S.folder) { nav(); await load(); } })},
  f && !f.role && {t: "Klasörü sil", ic: "trash", on: guard(async () => { if (!await sure(`"${fpath(f)}" klasörü silinsin mi?`, "Sil")) return; await api("/api/folders", {op: "delete", name: f.name}); if (S.folder === f.name) location.hash = "#/INBOX"; await loadFolders(); })},
  "-", {t: "Başka sunucudan posta taşı", ic: "in", on: () => { location.hash = "#settings/move"; }}];
const route = guard(async () => {
  if (!S.me) return;
  closeMenu(); drawMods(); const m = mod(); app.dataset.mod = m;
  if (m !== "mail") { S.msg = null; panes.classList.remove("r"); return ({calendar: calendarPage, contacts: contactsPage, tasks: tasksPage, notes: notesPage, settings: settingsPage})[m](); }
  let [, f, uid] = location.hash.split("/");
  try { f = decodeURIComponent(f || "INBOX"); } catch { f = "INBOX"; }
  const same = f === S.folder && S.list && !S.list.bad && panes.contains(listEl);
  if (f !== S.folder) { S.list = null; S.findOpen = false; S.page = 1; S.q = ""; S.adv = {}; S.filter = ""; }
  S.folder = f; drawSide();
  if (f === "~planned") return plannedPage();
  if (!panes.contains(listEl)) panes.replaceChildren(listEl, h("div", {class: "grip", onmousedown: resize, title: "Genişliği ayarla"}), readEl);
  panes.classList.toggle("nopv", !S.me.settings.preview);
  if (!same && !POP) { S.sel.clear(); if (!uid) { S.msg = null; panes.classList.remove("r"); drawRead(); } await load(); }
  if (uid) await open(+uid); else { S.msg = null; panes.classList.remove("r"); drawRead(); drawList(); }
});
/* Ayarlarda kaydedilmemiş değişiklik (S.edit) varken başka bölüme geçilirse sorulur; "devam et" denirse sayfa ve yazılanlar olduğu gibi kalır */
const unsaved = () => !!(S.me && S.edit && (S.edit.n || S.edit.form));
let asking = null;
const leave = () => !unsaved() ? Promise.resolve(true) : asking || (asking = new Promise(ok => {
  const E = S.edit; let go = false;
  dialog("Kaydedilmemiş değişiklik var", h("p", {}, "Bu sayfada başladığın işlemi kaydetmedin. Çıkarsan yaptığın değişiklikler kaybolur."), [
    {t: "Kaydetmeden çık", cls: "dan left", on: () => { go = true; }}, {t: "Düzenlemeye devam et", main: !E.save || E.form, cls: !E.save || E.form ? "pri" : ""},
    E.save && !E.form && {t: "Kaydet ve çık", main: true, on: async () => { try { go = await E.save() !== false; } catch (e) { if (!e.login) toast(e.message, true); } }}].filter(Boolean), "sm leave")
    .addEventListener("close", () => { asking = null; if (go) S.edit = null; ok(go); });
}));
window.addEventListener("hashchange", () => {
  const to = location.hash;
  if (!unsaved() || to === S.edit.hash) { if (!unsaved()) S.edit = null; return route(); }
  history.replaceState(null, "", S.edit.hash || "#settings"); closeMenu();
  leave().then(ok => { if (ok && S.me) { if (location.hash === to) route(); else location.hash = to; } });
});
/* Bağlantıya basınca adres hiç değişmeden sorulur; geçmişte boş adım kalmaz */
addEventListener("click", e => {
  const a = e.target.closest?.('a[href^="#"]'); if (!a || !unsaved() || e.ctrlKey || e.metaKey || e.shiftKey) return;
  e.preventDefault(); e.stopPropagation(); closeSide(); const to = a.getAttribute("href"); if (to !== S.edit.hash) leave().then(ok => { if (ok && S.me) location.hash = to; });
}, true);
addEventListener("beforeunload", e => { if (unsaved()) e.preventDefault(); });
const nav = uid => { location.hash = "#/" + encodeURIComponent(S.folder) + (uid ? "/" + uid : ""); };
function resize(e) {
  e.preventDefault(); const x0 = e.clientX, w0 = listEl.offsetWidth; document.body.classList.add("dragging");
  const mv = m => panes.style.setProperty("--list", Math.max(260, Math.min(panes.offsetWidth - 360, w0 + m.clientX - x0)) + "px");
  addEventListener("mousemove", mv); addEventListener("mouseup", () => { removeEventListener("mousemove", mv); document.body.classList.remove("dragging"); store.set("list", listEl.offsetWidth); }, {once: true});
}

/* ---- liste ---- */
const NOLIST = {messages: [], total: 0, page: 1, pages: 1};
async function load(quiet) {
  const n = ++seq, st = S.me.settings;
  if (!quiet) { if (!S.list || S.list.bad) S.list = {...NOLIST}; S.busy = true; drawList(); }  // düğmeler yerinde kalır, yalnızca satırlar beklenir
  let r;
  try { r = await api("/api/messages?" + new URLSearchParams({folder: S.folder, page: S.page, q: S.q, filter: S.filter, since: S.adv.since || "", before: S.adv.before || "", sort: st.sort, asc: st.asc ? 1 : 0})); }
  catch (e) { if (n === seq && S.busy) { S.busy = false; S.list = {...NOLIST, bad: true}; drawList(); } throw e; }
  if (n !== seq) return;
  S.busy = false;
  S.list = r; S.page = r.page; S.sel = new Set([...S.sel].filter(u => r.messages.some(m => m.uid === u)));
  drawList(); if (!S.msg) drawRead();
}
const act = guard(async (op, uids, extra) => {
  if (!uids.length) return;
  await api("/api/action", {op, uids, folder: S.folder, ...extra});
  const rows = [...(S.list ? S.list.messages : []), ...(S.msg ? [S.msg] : [])];
  for (const m of rows) if (uids.includes(m.uid)) {
    if (op === "read") m.seen = true; if (op === "unread") m.seen = false;
    if (op === "flag") m.flagged = true; if (op === "unflag") m.flagged = false;
    if (op === "cat") m.cats = [...new Set([...m.cats, extra.cat])]; if (op === "uncat") m.cats = m.cats.filter(c => c !== extra.cat);
  }
  if (["read", "unread", "flag", "unflag", "cat", "uncat"].includes(op)) { drawList(); if (S.msg && uids.includes(S.msg.uid) && !["read", "unread"].includes(op)) drawMark(); }
  else {
    toast({delete: "Silindi", archive: "Arşivlendi", spam: "Gereksiz olarak işaretlendi", notspam: "Gelen kutusuna taşındı", move: "Taşındı"}[op]);
    let next = 0; const L = S.list ? S.list.messages : [];
    if (S.msg && uids.includes(S.msg.uid)) { const i = L.findIndex(m => m.uid === S.msg.uid); next = (L.slice(i + 1).find(m => !uids.includes(m.uid)) || L.slice(0, Math.max(0, i)).reverse().find(m => !uids.includes(m.uid)) || {}).uid || 0; S.msg = null; if (POP) return window.close(); nav(matchMedia("(max-width:1000px)").matches ? 0 : next); }
    S.sel.clear(); await load(true);
  }
  loadFolders().catch(() => {});
});
const moveDlg = uids => { const s = h("select", {size: 12, "aria-label": "Klasör"}, folderOpts(f => !f.noselect).map(o => { o.disabled = o.value === S.folder; return o; })); dialog("Klasöre taşı", s, [{t: "Vazgeç"}, {t: "Taşı", main: true, on: () => { if (!s.value) return false; act("move", uids, {target: s.value}); }}], "sm"); };
const pickRows = uids => [...(S.list ? S.list.messages : []), ...(S.msg ? [S.msg] : [])].filter(m => uids.includes(m.uid));
const getMsg = async uid => S.msg && S.msg.uid === uid && S.msg.folder === S.folder ? S.msg : api("/api/message?" + new URLSearchParams({folder: S.folder, uid}));
const catMenu = uids => { const r = pickRows(uids); return [...Object.keys(CATS).map(c => { const all = r.length && r.every(m => m.cats.includes(c)); return {t: catName(c), dot: c, check: all, on: () => act(all ? "uncat" : "cat", uids, {cat: c})}; }), "-", {t: "Kategorileri yönet", ic: "tag", on: () => { location.hash = "#settings/cats"; }}]; };
const markMenu = uids => { const r = pickRows(uids), fl = r.length && r.every(m => m.flagged), un = r.length && r.every(m => m.seen); return [{t: fl ? "Bayrağı kaldır" : "Bayrak", ic: "flag", on: () => act(fl ? "unflag" : "flag", uids)}, {t: un ? "Okunmadı olarak işaretle" : "Okundu olarak işaretle", ic: "mail", on: async () => { await act(un ? "unread" : "read", uids); }}, "-", ...catMenu(uids)]; };
const senderOp = guard(async (m, op) => { const a = m.from[0]?.email; if (!a) return; if (op === "block" && !await sure(`${a} adresinden gelecek iletiler Gereksiz klasörüne taşınsın mı?`, "Engelle")) return; await api("/api/sender", {email: a, op}); toast(op === "trust" ? "Göndericiye güvenildi; görselleri otomatik gösterilir" : "Gönderici engellendi"); if (op === "trust" && S.msg) { S.msg.show = true; drawRead(); } });
function msgMenu(uids) {
  const one = uids.length === 1 ? pickRows(uids)[0] : null, junk = roleOf(S.folder) === "junk", u = one && one.uid, qs = one && "?" + new URLSearchParams({folder: S.folder, uid: u});
  return [one && {t: "Yanıtla", ic: "reply", on: guard(async () => reply(await getMsg(u)))}, one && {t: "Tümünü yanıtla", ic: "all", on: guard(async () => reply(await getMsg(u), true))}, one && {t: "İlet", ic: "fwd", on: guard(async () => forward(await getMsg(u)))}, one && "-",
    {t: "Taşı…", ic: "folder", on: () => moveDlg(uids)}, {t: "Arşivle", ic: "archive", on: () => act("archive", uids)}, ...markMenu(uids).slice(0, 2), {t: "Kategori…", ic: "tag", on: () => setTimeout(() => menu(menuAt(), catMenu(uids)))}, {t: junk ? "Spam değil" : "Spam", ic: "junk", on: () => act(junk ? "notspam" : "spam", uids)}, "-",
    one && {t: "Göndericiye güven", ic: "shield", on: () => senderOp(one, "trust")}, one && {t: "Göndericiyi engelle", ic: "block", on: () => senderOp(one, "block")}, one && {t: "Filtre oluştur", ic: "rules", on: () => newFilter(one)}, one && {t: "Görev ekle", ic: "task", on: () => taskForm({title: one.subject, notes: `${one.from.map(full).join(", ")} · ${when(one.ts, true)}`})}, one && {t: "Randevu oluştur", ic: "cal", on: () => eventForm({title: one.subject, notes: `${one.from.map(full).join(", ")} · ${when(one.ts, true)}`})}, one && "-",
    one && {t: "EML'yi indir", ic: "down", on: () => { location.href = "/api/raw" + qs; }}, one && {t: "Başlığı görüntüle", ic: "note", on: () => showHeaders(u)}, "-", {t: "Sil", ic: "trash", on: () => act("delete", uids)}];
}
let lastAt = {x: 100, y: 100}; addEventListener("mousedown", e => { lastAt = {x: e.clientX, y: e.clientY}; }, true); const menuAt = () => ({...lastAt});
const showHeaders = guard(async uid => { const r = await api("/api/headers?" + new URLSearchParams({folder: S.folder, uid})); dialog("İleti başlıkları", h("pre", {class: "raw"}, r.text), [{t: "Kapat", main: true}], "lg"); });
const FILTERS = [["", "Tümü"], ["unseen", "Okunmamış"], ["seen", "Okunmuş"], ["answered", "Yanıtlanmış"], ["unanswered", "Yanıtlanmamış"], ["flagged", "Bayraklı"], ["attach", "Ekli"]];
const SORT = [["date", "Tarih"], ["from", "Gönderen"], ["subject", "Konu"], ["size", "Boyut"]];
const refilter = guard(async f => { S.filter = f; S.page = 1; await load(); });
const resort = guard(async d => { await saveSettings(d); S.page = 1; await load(); });
function toggleSel(uid, e) {
  const L = S.list.messages.map(m => m.uid);
  if (e && e.shiftKey && S.last) { const [a, b] = [L.indexOf(S.last), L.indexOf(uid)].sort((x, y) => x - y); if (a >= 0) L.slice(a, b + 1).forEach(u => S.sel.add(u)); }
  else S.sel.has(uid) ? S.sel.delete(uid) : S.sel.add(uid);
  S.last = uid; drawList();
}
function drawList() {
  if (!S.list || POP) return;
  const L = S.list, role = roleOf(S.folder), out = ["sent", "drafts"].includes(role), st = S.me.settings, uids = () => S.sel.size ? [...S.sel] : S.msg ? [S.msg.uid] : [], top = listEl.querySelector(".rows")?.scrollTop || 0;
  const all = L.messages.map(m => m.uid), cur = S.folders.find(f => f.name === S.folder), find = S.q || S.adv.since || S.adv.before;
  const old = listEl.querySelector(".find input"), typing = old && document.activeElement === old && [old.selectionStart, old.selectionEnd], showFind = S.findOpen || S.q;
  const bar = h("div", {class: "bar"}, mb("", S.sel.size ? S.sel.size + " seçili" : "Seç", () => [{t: "Tümünü seç", on: () => { S.sel = new Set(all); drawList(); }}, {t: "Seçimi kaldır", off: !S.sel.size, on: () => { S.sel.clear(); drawList(); }}, "-", {t: "Okunmamışları seç", on: () => { S.sel = new Set(L.messages.filter(m => !m.seen).map(m => m.uid)); drawList(); }}, {t: "Bayraklıları seç", on: () => { S.sel = new Set(L.messages.filter(m => m.flagged).map(m => m.uid)); drawList(); }}], "Seç", S.sel.size ? "act" : ""), h("span", {class: "sp"}),
    S.sel.size ? [ib("mail", "Okundu / okunmadı", () => { const r = pickRows(uids()); act(r.every(m => m.seen) ? "unread" : "read", uids()); }), ib("trash", "Sil", () => act("delete", uids()), "dan")] : [ib("search", "Ara", () => { S.findOpen = !showFind; drawList(); listEl.querySelector(".find input")?.focus(); }, showFind ? "act" : ""),
      mb("sort", "", () => [...SORT.map(([k, t]) => ({t, check: st.sort === k, on: () => resort({sort: k})})), "-", {t: "Ters sıra", check: st.asc, on: () => resort({asc: !st.asc})}], "Sırala"),
      mb("rules", "", () => [...FILTERS.map(([k, t]) => ({t, check: S.filter === k, on: () => refilter(k)})), "-", {t: "Kategorisiz", check: S.filter === "nocat", on: () => refilter("nocat")}, ...Object.keys(CATS).map(c => ({t: catName(c), dot: c, check: S.filter === "cat-" + c, on: () => refilter("cat-" + c)})), "-", {t: "Kategorileri yönet", ic: "tag", on: () => { location.hash = "#settings/cats"; }}], "Süz", S.filter ? "act" : "")],
    mb("dots", "", () => [...(uids().length ? msgMenu(uids()) : []), "-", {t: "Yenile", ic: "refresh", on: guard(async () => { await loadFolders(); await load(); })}, ...folderMenu(cur)], "İşlemler"));
  const fi = h("input", {type: "search", value: old ? old.value : S.q, placeholder: "Ara… (konu: kimden: kime: metin:)", "aria-label": "Ara"});
  const rows = h("ul", {class: "rows", inert: !!S.busy}, L.messages.map(m => {
    const p = out ? m.to : m.from, on = S.sel.has(m.uid), open = () => role === "drafts" ? editDraft(m.uid) : nav(m.uid);
    return h("li", {class: "row" + (m.seen ? "" : " un") + (S.msg && S.msg.uid === m.uid ? " on" : "") + (on ? " sel" : ""), tabIndex: 0, draggable: true, "data-uid": m.uid, onclick: e => e.ctrlKey || e.metaKey || e.shiftKey ? toggleSel(m.uid, e) : open(), onkeydown: e => { if (e.key === "Enter" && e.target === e.currentTarget) open(); },
      ondragstart: e => { S.drag = on ? [...S.sel] : [m.uid]; e.dataTransfer.setData("text/plain", m.subject); e.dataTransfer.effectAllowed = "move"; }, ondragend: () => { S.drag = null; }, oncontextmenu: e => { e.preventDefault(); lastAt = {x: e.clientX, y: e.clientY}; menu({x: e.clientX, y: e.clientY}, msgMenu(on ? [...S.sel] : [m.uid])); }},
      h("button", {type: "button", class: "pick", role: "checkbox", "aria-checked": String(on), "aria-label": "Seç", title: "Seç", onclick: e => { e.stopPropagation(); toggleSel(m.uid, e); }}, on ? h("span", {class: "av ok"}, icon("check")) : avatar(p[0])),
      h("div", {class: "f"}, h("span", {}, (out && p.length ? "Alıcı: " : "") + (p.length ? p.map(who).join(", ") : out ? "(alıcı yok)" : "(bilinmiyor)")), h("time", {}, when(m.ts))),
      h("div", {class: "s"}, m.priority === "high" ? h("b", {class: "pr", title: "Yüksek öncelik"}, "!") : null, m.answered ? icon("reply", "mut") : m.forwarded ? icon("fwd", "mut") : null, h("span", {}, m.subject || "(konu yok)")),
      h("div", {class: "p"}, h("small", {class: "chip"}, size(m.size)), m.attach ? icon("clip", "mut") : null, m.cats.map(c => h("i", {class: "dot k-" + c, title: catName(c)})), h("span", {}, m.preview),
        h("button", {type: "button", class: "fl" + (m.flagged ? " y" : ""), title: "Bayrak", "aria-label": "Bayrak", "aria-pressed": String(m.flagged), onclick: e => { e.stopPropagation(); act(m.flagged ? "unflag" : "flag", [m.uid]); }}, icon("flag"))));
  }));
  const pg = d => guard(async () => { S.page += d; S.sel.clear(); await load(); }), clear = guard(async () => { S.q = ""; S.adv = {}; S.filter = ""; S.findOpen = false; S.page = 1; await load(); });
  listEl.replaceChildren(bar, showFind ? h("form", {class: "find", onsubmit: guard(async e => { e.preventDefault(); S.q = fi.value.trim(); S.page = 1; await load(); })}, icon("search"), fi) : "", find || S.filter ? h("div", {class: "crumb"}, h("span", {}, (S.busy ? "Aranıyor…" : `${L.total} sonuç`) + (S.filter ? " · " + ((FILTERS.find(f => f[0] === S.filter) || [])[1] || (S.filter === "nocat" ? "Kategorisiz" : catName(S.filter.slice(4)))) : "") + (S.q ? " · " + S.q : "")), h("button", {type: "button", class: "lnk", onclick: clear}, "Temizle")) : "",
    h("div", {class: "wait" + (S.busy ? " on" : ""), role: "status", "aria-label": S.busy ? "Yükleniyor" : ""}),
    L.messages.length ? rows : S.busy ? h("div", {class: "rows"}) : L.bad ? h("div", {class: "empty rows"}, h("p", {}, "İletiler yüklenemedi."), h("p", {}, btn("refresh", "Tekrar dene", guard(() => load())))) : h("div", {class: "empty rows"}, icon("mail", "big"), h("p", {}, find || S.filter ? "Eşleşen ileti yok." : "Bu klasör boş.")),
    h("div", {class: "foot"}, L.pages > 1 ? [ib("lt", "Önceki sayfa", pg(-1), "ghost" + (L.page <= 1 ? " off" : "")), h("span", {}, `${L.page}/${L.pages}`), ib("rt", "Sonraki sayfa", pg(1), "ghost" + (L.page >= L.pages ? " off" : ""))] : null, h("span", {class: "sp"}), h("span", {}, `${cur ? cur.unseen : 0} okunmamış / ${S.busy && cur && !find && !S.filter ? cur.total : L.total} öğe`)));
  rows.scrollTop = top; if (typing) { fi.focus(); fi.setSelectionRange(...typing); }
}
function advanced() {
  const i = (n, t = "text") => h("input", {type: t, "aria-label": n}), f = {from: i("Kimden"), to: i("Kime"), subject: i("Konu"), body: i("Metin")}, a = i("Başlangıç", "date"), b = i("Bitiş", "date");
  const fo = h("select", {}, folderOpts(x => !x.noselect)), fl = pickSel("", FILTERS); fo.value = S.folders.some(x => x.name === S.folder) ? S.folder : "INBOX";
  dialog("Gelişmiş arama", h("div", {class: "two"}, h("label", {}, "Klasör", fo), h("label", {}, "Durum", fl), h("label", {}, "Kimden", f.from), h("label", {}, "Kime", f.to), h("label", {}, "Konu", f.subject), h("label", {}, "İleti metni", f.body), h("label", {}, "Şu tarihten sonra", a), h("label", {}, "Şu tarihten önce", b)), [{t: "Vazgeç"}, {t: "Ara", main: true, on: async () => {
    const q = Object.entries(f).filter(([, e]) => e.value.trim()).map(([k, e]) => `${k}:"${e.value.trim().replace(/"/g, "")}"`).join(" "), go = {q, adv: {since: a.value, before: b.value}, filter: fl.value, page: 1};
    S.folder = fo.value; Object.assign(S, go); S.msg = null; S.list = null; const t = "#/" + encodeURIComponent(fo.value); if (location.hash === t) await route(); else location.hash = t;
  }}]);
}

/* ---- okuma ---- */
async function open(uid) {
  const m = await api("/api/message?" + new URLSearchParams({folder: S.folder, uid})), r = S.list && S.list.messages.find(x => x.uid === uid);
  S.msg = m; m.show = S.me.settings.images || m.trusted; m.flagged = m.flags.includes("\\flagged"); m.seen = true;
  if (r && !r.seen) { r.seen = true; const f = S.folders.find(x => x.name === S.folder); if (f && f.unseen) f.unseen--; drawSide(); drawMods(); }
  panes.classList.add("r"); drawList(); drawRead(); if (POP) drawMods();
  listEl.querySelector(".row.on")?.scrollIntoView({block: "nearest"});
}
const step = d => { if (!S.list || !S.msg) return; const L = S.list.messages, i = L.findIndex(m => m.uid === S.msg.uid) + d; if (L[i]) nav(L[i].uid); };
function drawMark() {
  const m = S.msg, el = readEl.querySelector(".marks"); if (!el) return;
  el.replaceChildren(...m.cats.map(c => h("span", {class: "cat k-" + c}, catName(c))), h("button", {type: "button", class: "fl" + (m.flagged ? " y" : ""), title: "Bayrak", "aria-label": "Bayrak", onclick: () => act(m.flagged ? "unflag" : "flag", [m.uid])}, icon("flag")));
}
function drawRead() {
  const m = S.msg;
  if (!m) return readEl.replaceChildren(h("div", {class: "empty"}, icon("mail", "big"), h("p", {}, "Okumak için bir ileti seç.")));
  const qs = o => "?" + new URLSearchParams({folder: m.folder, uid: m.uid, ...o}), junk = roleOf(m.folder) === "junk", u = [m.uid];
  const fr = h("iframe", {class: "frame", title: "İleti içeriği", sandbox: "allow-same-origin allow-popups allow-popups-to-escape-sandbox", src: "/api/view" + qs({images: m.show ? 1 : 0, text: m.astext ? 1 : 0})});
  const fit = () => { try { fr.style.height = Math.max(120, fr.contentDocument.documentElement.scrollHeight + 6) + "px"; } catch { fr.style.height = "70vh"; } };
  fr.addEventListener("load", () => { fit(); fr.contentDocument?.querySelectorAll("img").forEach(i => i.addEventListener("load", fit)); fr.contentDocument?.addEventListener("mousedown", closeMenu); });
  addEventListener("resize", fit, {signal: (drawRead.ctl?.abort(), drawRead.ctl = new AbortController()).signal});
  const person = p => h("button", {type: "button", class: "lnk", title: full(p), onclick: e => menu(e.currentTarget, [{t: p.email, ic: "mail", on: () => compose({to: addr(p)})}, {t: "Kişilere ekle", ic: "users", on: () => contactForm({email: p.email, name: p.name})}, {t: "Bu adresle ara", ic: "search", on: guard(async () => { S.q = p.email; S.page = 1; nav(); await load(); })}])}, who(p));
  const line = (t, ps) => ps.length ? h("div", {}, h("span", {class: "muted"}, t + " "), ps.map((p, i) => [i ? ", " : null, person(p)])) : null;
  const A = m.auth, good = A.dmarc === "pass" || (A.dkim === "pass" && A.spf === "pass"), ics = m.attachments.filter(a => /\.ics$/i.test(a.name) || a.type === "text/calendar");
  readEl.replaceChildren(h("div", {class: "bar"}, ib("back", "Listeye dön", () => nav(), "only-m"), split(btn("", "Yanıtla", () => reply(m)), () => [{t: "Yanıtla", ic: "reply", on: () => reply(m)}, {t: "Tümünü yanıtla", ic: "all", on: () => reply(m, true)}, {t: "İlet", ic: "fwd", on: () => forward(m)}], "Yanıt seçenekleri"),
      btn("", "Sil", () => act("delete", u), "dan"), split(btn("", junk ? "Spam değil" : "Spam", () => act(junk ? "notspam" : "spam", u)), () => [{t: "Spam", on: () => act("spam", u), off: junk}, {t: "Spam değil", on: () => act("notspam", u), off: m.folder === "INBOX"}, "-", {t: "Göndericiyi engelle", ic: "block", on: () => senderOp(m, "block")}], "Spam seçenekleri"),
      mb("", "İşaretle", () => markMenu(u), "İşaretle", "wide"), mb("dots", "", () => [{t: "Yazdır", ic: "print", on: () => print()}, {t: "HTML olarak görüntüle", check: !m.astext, on: () => { m.astext = false; drawRead(); }}, {t: "Metin olarak görüntüle", check: !!m.astext, on: () => { m.astext = true; drawRead(); }}, "-", ...msgMenu(u).slice(4)], "İşlemler"), h("span", {class: "sp"}),
      POP ? null : [ib("up", "Önceki ileti", () => step(-1), "wide"), ib("dn", "Sonraki ileti", () => step(1), "wide"), ib("pop", "Yeni pencerede aç", () => window.open("/?pop=1" + location.hash, "_blank", "width=900,height=720"), "wide")]),
    h("article", {class: "msg"}, h("div", {class: "subj"}, h("h1", {}, m.priority === "high" ? h("b", {class: "pr", title: "Yüksek öncelik"}, "! ") : null, m.subject || "(konu yok)"), h("div", {class: "marks"})),
      h("div", {class: "meta"}, avatar(m.from[0], "lg"),
        h("div", {}, h("div", {}, h("span", {class: "muted"}, "Gönderen "), m.from.map(person), m.from[0]?.name ? h("span", {class: "muted"}, ` <${m.from[0].email}>`) : null, " ", h("span", {class: "auth " + (good ? "ok" : A.dmarc === "fail" ? "bad" : ""), title: `Gönderen doğrulaması — SPF: ${A.spf || "yok"}, DKIM: ${A.dkim || "yok"}, DMARC: ${A.dmarc || "yok"}`}, icon("shield"))),
          line("Alıcı", m.to), line("Bilgi", m.cc), line("Yanıt adresi", m.reply_to.filter(a => a.email !== m.from[0]?.email))), h("time", {}, when(m.ts, true))),
      A.dmarc === "fail" ? h("div", {class: "note bad"}, "Bu iletinin gerçekten yazan adresten geldiği doğrulanamadı. Bağlantılara ve isteklere dikkat et.") : null,
      m.receipt ? h("div", {class: "note"}, "Gönderen okundu bilgisi istemiş. Gizliliğin için otomatik gönderilmez.") : null,
      m.blocked && !m.show && !m.astext ? h("div", {class: "note"}, h("span", {}, "Gizliliğin için uzak görseller yüklenmedi."), btn("", "Görselleri göster", () => { m.show = true; drawRead(); }), btn("", "Göndericiye güven", () => senderOp(m, "trust"))) : null,
      m.attachments.length ? h("div", {class: "files"}, m.attachments.map(a => h("a", {class: "btn", href: "/api/attachment" + qs({part: a.part}), download: ""}, icon("down"), h("span", {}, a.name), h("small", {class: "muted"}, size(a.size)))), ics.map(a => btn("cal", "Takvime ekle", guard(async () => { const t = await (await fetch("/api/attachment" + qs({part: a.part}))).text(); await importText("event", t); })))) : null, fr));
  drawMark(); readEl.scrollTop = 0;
}

/* ---- planlı iletiler ---- */
async function plannedPage() {
  const {jobs} = await api("/api/scheduled"); S.jobs = jobs.length;
  const op = (j, o) => guard(async () => { if (o === "delete" && !await sure("Bu planlı ileti silinsin mi?", "Sil")) return; const r = await api("/api/scheduled", {id: j.id, op: o}); await loadFolders(); if (o === "edit") { const d = S.folders.find(f => f.role === "drafts"); S.folder = d.name; await editDraft(r.uid); location.hash = "#/" + encodeURIComponent(d.name); } else { toast(o === "now" ? "Birkaç saniye içinde gönderilecek" : "Silindi"); await plannedPage(); } });
  page(h("h2", {}, "Planlanan iletiler"), jobs.length ? h("div", {class: "tbl"}, h("table", {}, h("thead", {}, h("tr", {}, ["Gönderim zamanı", "Alıcı", "Konu", "Durum", ""].map(t => h("th", {}, t)))), h("tbody", {}, jobs.map(j => h("tr", {}, h("td", {}, when(j.at, true)), h("td", {}, j.rcpt.join(", ")), h("td", {}, j.subject || "(konu yok)"), h("td", {class: j.state === "failed" ? "hot" : ""}, {wait: j.error ? "Yeniden denenecek: " + j.error : "Bekliyor", sending: "Gönderiliyor", held: "Taşınıyor", failed: j.error}[j.state]), h("td", {}, ib("sent", "Şimdi gönder", op(j, "now")), ib("drafts", "Düzenle (Taslaklara al)", op(j, "edit")), ib("trash", "Sil", op(j, "delete"), "dan"))))))) : blank("clock", "Planlandı", "Zamanı gelince gönderilecek ileti yok. Yazarken Gönder'in yanındaki oktan planlayabilirsin."));
}
const page = (...k) => { panes.classList.remove("r"); panes.replaceChildren(h("div", {class: "page"}, k)); };
const blank = (ic, t, d) => h("div", {class: "empty"}, icon(ic, "big"), h("h3", {}, t), h("p", {}, d));

/* ---- kısayollar ---- */
const KEYS = [["N", "Yeni öğe"], ["R", "Yanıtla"], ["A", "Tümünü yanıtla"], ["F", "İlet"], ["J / K", "Sonraki / önceki ileti"], ["S", "Bayrak"], ["U", "Okunmadı yap"], ["E", "Arşivle"], ["!", "Spam"], ["M", "Klasöre taşı"], ["Delete", "Sil"], ["/", "Ara"], ["Ctrl+A", "Tümünü seç"], ["Ctrl+Enter", "Gönder (yazarken)"], ["Esc", "Seçimi kaldır / listeye dön"]];
const keysHelp = () => dialog("Klavye kısayolları", h("dl", {class: "keys"}, KEYS.map(([k, t]) => [h("dt", {}, k), h("dd", {}, t)])), [{t: "Kapat", main: true}], "sm");
addEventListener("keydown", e => {
  if (!S.me || openMenu || e.altKey || document.querySelector("dialog[open]") || e.target.closest?.("input,textarea,select,[contenteditable=true]")) return;
  const m = S.msg, u = S.sel.size ? [...S.sel] : m ? [m.uid] : [], mail = mod() === "mail" && S.folder !== "~planned", k = e.key;
  if (e.ctrlKey || e.metaKey) { if (k.toLowerCase() === "a" && mail && S.list) { e.preventDefault(); S.sel = new Set(S.list.messages.map(x => x.uid)); drawList(); } return; }
  const f = {n: () => app.querySelector(".new").click(), "?": keysHelp, ...(mail ? {r: () => m && reply(m), a: () => m && reply(m, true), f: () => m && forward(m), j: () => m ? step(1) : S.list?.messages[0] && nav(S.list.messages[0].uid), k: () => step(-1), s: () => { const r = pickRows(u); act(r.every(x => x.flagged) ? "unflag" : "flag", u); }, u: () => act("unread", u), e: () => act("archive", u), "!": () => act("spam", u), m: () => u.length && moveDlg(u), Delete: () => act("delete", u), "/": () => { S.findOpen = true; drawList(); listEl.querySelector(".find input")?.focus(); }, Escape: () => { if (S.sel.size) { S.sel.clear(); drawList(); } else if (m) nav(); }} : {})}[k.length === 1 ? k.toLowerCase() : k];
  if (f) { e.preventDefault(); f(); }
});
/* Panelden gelen tek kullanımlık yönetici bağlantısı */
async function supportPage(token) {
  history.replaceState(null, "", "/"); root.replaceChildren(h("div", {class: "login"}, h("form", {}, h("h1", {}, "Kutu açılıyor"), h("p", {class: "muted"}, "Yönetici oturumu hazırlanıyor, birkaç saniye sürer."))));
  try { await api("/destek", {token}); } catch (e) { return login(e.message); }
  await start();
}
addEventListener("DOMContentLoaded", () => location.hash.startsWith("#destek/") ? supportPage(location.hash.slice(8)).catch(e => { if (!root.firstChild) login(e.message); }) : location.hash.startsWith("#reset/") ? resetPage(location.hash.slice(7)) : start().catch(e => { if (!root.firstChild) login(e.login ? "" : e.message); }));
