"use strict";
/* Hostpanel webmail arayüzü. Sunucudan gelen metin yalnızca textContent ile yazılır; innerHTML sadece sunucunun
   editor_html() süzgecinden geçmiş alıntı ve imzada kullanılır. İleti gövdesi ayrı, betiksiz çerçevededir. */
const root = document.getElementById("root");
const S = {me: null, folders: [], folder: "INBOX", page: 1, q: "", filter: "", list: null, sel: new Set(), msg: null, comp: null};
let poll = null, seq = 0;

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
function icon(n) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"), u = document.createElementNS(s.namespaceURI, "use");
  s.setAttribute("class", "i"); s.setAttribute("aria-hidden", "true"); u.setAttribute("href", "#i-" + n); s.append(u);
  return s;
}
const btn = (ic, text, on, cls = "ghost", title) =>
  h("button", {type: "button", class: "btn " + cls, onclick: on, title: title || text, "aria-label": title || text}, ic && icon(ic), text && title !== text ? text : null);
const ib = (ic, title, on, cls = "ghost") => btn(ic, "", on, cls, title);
function toast(t, bad) {
  const e = h("div", {class: "toast" + (bad ? " bad" : "")}, t);
  document.getElementById("toasts").append(e);
  setTimeout(() => e.remove(), bad ? 7000 : 3500);
}
async function api(path, data, raw) {
  const o = {headers: {"X-Webmail": "1"}, credentials: "same-origin"};
  if (raw) { o.method = "POST"; o.body = raw; }
  else if (data !== undefined) { o.method = "POST"; o.body = JSON.stringify(data); o.headers["Content-Type"] = "application/json"; }
  let r, j;
  try { r = await fetch(path, o); } catch { throw new Error("Bağlantı kurulamadı."); }
  try { j = await r.json(); } catch { j = {error: r.status === 429 ? "Çok fazla istek, biraz bekle." : r.status === 413 ? "Dosya çok büyük." : "Sunucu hatası (" + r.status + ")."}; }
  if (j.login) { login(S.me ? j.error : ""); }
  if (!r.ok) throw Object.assign(new Error(j.error || "Hata"), {login: j.login});
  return j;
}
const guard = fn => async (...a) => { try { return await fn(...a); } catch (e) { if (!e.login) toast(e.message, true); } };
const NAMES = {inbox: "Gelen Kutusu", drafts: "Taslaklar", sent: "Gönderilenler", archive: "Arşiv", junk: "Gereksiz", trash: "Çöp Kutusu"};
const fname = f => NAMES[f.role] || f.name.split("/").pop();
const roleOf = n => (S.folders.find(f => f.name === n) || {}).role || "";
const size = b => b < 1024 ? b + " B" : b < 1048576 ? (b / 1024).toFixed(0) + " KB" : b < 1073741824 ? (b / 1048576).toFixed(1) + " MB" : (b / 1073741824).toFixed(1) + " GB";
const who = p => p ? p.name || p.email : "(bilinmiyor)";
const full = p => p.name ? `${p.name} <${p.email}>` : p.email;
const addr = p => p.name ? `"${p.name.replace(/["\\]/g, "")}" <${p.email}>` : p.email;
function when(ts, long) {
  if (!ts) return "";
  const d = new Date(ts * 1000), n = new Date();
  if (long) return d.toLocaleString("tr-TR", {dateStyle: "long", timeStyle: "short"});
  if (d.toDateString() === n.toDateString()) return d.toLocaleTimeString("tr-TR", {hour: "2-digit", minute: "2-digit"});
  return d.toLocaleDateString("tr-TR", d.getFullYear() === n.getFullYear() ? {day: "numeric", month: "short"} : {day: "numeric", month: "short", year: "numeric"});
}
function theme(t) { t === "light" || t === "dark" ? document.documentElement.dataset.theme = t : delete document.documentElement.dataset.theme; }

/* ---- giriş ---- */
function login(msg) {
  clearInterval(poll); S.me = null; S.comp = null; document.title = "Webmail";
  const err = h("div", {class: "err", role: "alert", hidden: !msg}, msg || "");
  const user = h("input", {type: "email", autocomplete: "username", required: true, name: "user"});
  const pw = h("input", {type: "password", autocomplete: "current-password", required: true, name: "password"});
  const rem = h("input", {type: "checkbox"}), go = h("button", {class: "btn pri"}, "Giriş yap");
  root.replaceChildren(h("div", {class: "login"}, h("form", {onsubmit: async e => {
    e.preventDefault(); go.disabled = true; err.hidden = true;
    try { await api("/login", {user: user.value, password: pw.value, remember: rem.checked}); await start(); }
    catch (x) { err.textContent = x.message; err.hidden = false; go.disabled = false; pw.select(); }
  }}, h("img", {src: "/static/icon.svg", alt: ""}), h("h1", {}, "Webmail"), h("p", {class: "muted"}, "E-posta hesabınla giriş yap"), err,
    h("label", {}, "E-posta adresi", user), h("label", {}, "Şifre", pw), h("label", {class: "ck"}, rem, "Bu cihazda oturumum açık kalsın"), go)));
  user.focus();
}

/* ---- iskelet ---- */
let app, side, panes, listEl, readEl;
async function start() {
  S.me = await api("/api/me"); theme(S.me.settings.theme);
  const q = h("input", {type: "search", placeholder: "Ara (konu: kimden: kime: de yazabilirsin)", "aria-label": "Ara"});
  side = h("nav", {class: "side", "aria-label": "Klasörler"}); panes = h("main", {class: "panes"});
  listEl = h("section", {class: "list"}); readEl = h("section", {class: "read"});
  app = h("div", {class: "app"}, h("header", {class: "top"},
    btn("menu", "", () => app.classList.toggle("open"), "ghost menu", "Klasörler"),
    h("div", {class: "brand"}, h("img", {src: "/static/icon.svg", alt: ""}), h("span", {}, "Webmail")),
    h("form", {onsubmit: e => { e.preventDefault(); S.q = q.value.trim(); S.page = 1; S.filter = ""; if (isPage()) location.hash = "#/" + encodeURIComponent(S.folder); else { S.msg = null; load(); } }}, icon("search"), q),
    h("span", {class: "who"}, S.me.user), ib("logout", "Çıkış", guard(async () => { await api("/logout", {}); login(); }))), side, panes);
  S.search = q; root.replaceChildren(app);
  await loadFolders(); await route();
  clearInterval(poll); poll = setInterval(tick, 45000);
}
const isPage = () => /^#(contacts|rules|settings)$/.test(location.hash);
async function tick() {
  if (document.hidden || !S.me) return;
  try {
    const old = (S.folders.find(f => f.name === "INBOX") || {}).unseen || 0;
    await loadFolders();
    const now = (S.folders.find(f => f.name === "INBOX") || {}).unseen || 0;
    if (now > old) toast("Yeni ileti geldi");
    if (!isPage() && !S.sel.size && S.page === 1) await load(true);
  } catch { /* bir sonraki turda yeniden denenir */ }
}
async function loadFolders() {
  S.folders = (await api("/api/folders")).folders; drawSide();
}
function drawSide() {
  const cur = isPage() ? location.hash : S.folder, inbox = S.folders.find(f => f.name === "INBOX");
  document.title = (inbox && inbox.unseen ? `(${inbox.unseen}) ` : "") + "Webmail";
  const link = (href, ic, text, on, n, cls) => h("a", {href, class: (on ? "on " : "") + (cls || ""), title: text, onclick: () => app.classList.remove("open")}, icon(ic), h("span", {}, text), n ? h("b", {}, String(n)) : null);
  const m = S.me, kids = [btn("plus", "Yeni ileti", () => compose({}), "pri")];
  for (const f of S.folders) if (!f.noselect)
    kids.push(link("#/" + encodeURIComponent(f.name), f.role || "folder", fname(f), f.name === cur, f.role === "drafts" ? f.total : ["trash", "sent"].includes(f.role) ? 0 : f.unseen, f.role ? "" : "d" + Math.min(3, f.name.split("/").length - 1)));
  kids.push(btn("plus", "Yeni klasör", guard(async () => {
    const n = prompt("Klasör adı (alt klasör için Üst/Alt):"); if (!n) return;
    await api("/api/folders", {op: "create", name: n.trim()}); await loadFolders();
  })), h("hr"), link("#contacts", "users", "Kişiler", cur === "#contacts"), link("#rules", "rules", "Kurallar ve otomatik yanıt", cur === "#rules"), link("#settings", "settings", "Ayarlar", cur === "#settings"));
  const st = h("div", {class: "stat"});
  if (m.quota && m.quota.total) st.append(`Depolama: ${size(m.quota.used)} / ${size(m.quota.total)}`, h("progress", {max: 100, value: Math.min(100, 100 * m.quota.used / m.quota.total)}));
  if (m.limit) st.append(h("span", {class: m.sent_today >= m.limit * .8 ? "hot" : ""}, `Bugünkü gönderim: ${m.sent_today} / ${m.limit} alıcı`), h("progress", {max: m.limit, value: Math.min(m.limit, m.sent_today)}));
  side.replaceChildren(...kids, st);
}
const route = guard(async () => {
  if (!S.me) return;
  if (isPage()) { drawSide(); return ({"#contacts": contactsPage, "#rules": rulesPage, "#settings": settingsPage})[location.hash](); }
  let [, f, uid] = location.hash.split("/");
  try { f = decodeURIComponent(f || "INBOX"); } catch { f = "INBOX"; }
  const same = f === S.folder && S.list && panes.contains(listEl);
  if (f !== S.folder) { S.page = 1; S.q = ""; S.filter = ""; S.search.value = ""; }
  S.folder = f; drawSide();
  if (!panes.contains(listEl)) panes.replaceChildren(listEl, readEl);
  if (!same) { S.sel.clear(); await load(); }
  if (uid) await open(+uid); else { S.msg = null; panes.classList.remove("r"); drawRead(); drawList(); }
});
window.addEventListener("hashchange", route);
const nav = uid => { location.hash = "#/" + encodeURIComponent(S.folder) + (uid ? "/" + uid : ""); };

/* ---- liste ---- */
async function load(quiet) {
  const n = ++seq;
  if (!quiet) listEl.replaceChildren(h("div", {class: "empty"}, "Yükleniyor…"));
  const r = await api("/api/messages?" + new URLSearchParams({folder: S.folder, page: S.page, q: S.q, filter: S.filter}));
  if (n !== seq) return;
  S.list = r; S.page = r.page; S.sel = new Set([...S.sel].filter(u => r.messages.some(m => m.uid === u)));
  drawList(); if (!S.msg) drawRead();
}
const act = guard(async (op, uids, extra) => {
  if (!uids.length) return;
  await api("/api/action", {op, uids, folder: S.folder, ...extra});
  const gone = !["read", "unread", "flag", "unflag"].includes(op);
  for (const m of S.list.messages) if (uids.includes(m.uid)) {
    if (op === "read") m.seen = true; if (op === "unread") m.seen = false;
    if (op === "flag") m.flagged = true; if (op === "unflag") m.flagged = false;
  }
  if (gone) {
    toast({delete: "Silindi", archive: "Arşivlendi", spam: "Gereksiz olarak işaretlendi", notspam: "Gelen kutusuna taşındı", move: "Taşındı"}[op]);
    S.sel.clear();
    if (S.msg && uids.includes(S.msg.uid)) { S.msg = null; nav(); }
    await load(true);
  } else drawList();
  loadFolders().catch(() => {});
});
function moveSel(getUids) {
  const s = h("select", {"aria-label": "Klasöre taşı", onchange: () => { if (s.value) act("move", getUids(), {target: s.value}); s.value = ""; }},
    h("option", {value: ""}, "Taşı…"), S.folders.filter(f => f.name !== S.folder && !f.noselect).map(f => h("option", {value: f.name}, f.role ? fname(f) : f.name)));
  return s;
}
function drawList() {
  if (!S.list) return;
  const L = S.list, role = roleOf(S.folder), out = ["sent", "drafts"].includes(role), sel = () => [...S.sel], top = listEl.querySelector(".rows")?.scrollTop || 0;
  const all = h("input", {type: "checkbox", "aria-label": "Hepsini seç", checked: L.messages.length > 0 && S.sel.size === L.messages.length, onchange: e => { S.sel = new Set(e.target.checked ? L.messages.map(m => m.uid) : []); drawList(); }});
  const bar = h("div", {class: "bar"}, all);
  if (S.sel.size) bar.append(h("b", {class: "small"}, S.sel.size + " seçili"), ib("mail", "Okundu yap", () => act("read", sel())), btn("", "Okunmadı", () => act("unread", sel())),
    ib("star", "Yıldızla", () => act("flag", sel())), ib("archive", "Arşivle", () => act("archive", sel())),
    role === "junk" ? btn("", "Gereksiz değil", () => act("notspam", sel())) : ib("junk", "Gereksiz", () => act("spam", sel())), ib("trash", "Sil", () => act("delete", sel()), "ghost dan"), moveSel(sel));
  else {
    bar.append(h("b", {}, S.q ? "Arama: " + S.q : fname(S.folders.find(f => f.name === S.folder) || {name: S.folder})), h("span", {class: "sp"}));
    if (S.q) bar.append(ib("x", "Aramayı kapat", guard(async () => { S.q = S.search.value = ""; S.page = 1; await load(); })));
    if (["trash", "junk"].includes(role) && L.total) bar.append(btn("", "Boşalt", guard(async () => {
      if (!confirm("Bu klasördeki bütün iletiler kalıcı olarak silinsin mi?")) return;
      await api("/api/folders", {op: "empty", name: S.folder}); S.msg = null; nav(); await load(); await loadFolders();
    }), "ghost dan"));
    if (!role) bar.append(ib("drafts", "Klasörü yeniden adlandır", guard(async () => {
      const n = prompt("Yeni ad:", S.folder); if (!n || n === S.folder) return;
      await api("/api/folders", {op: "rename", name: S.folder, to: n.trim()}); await loadFolders(); location.hash = "#/" + encodeURIComponent(n.trim());
    })), ib("trash", "Klasörü sil", guard(async () => {
      if (!confirm(S.folder + " klasörü silinsin mi?")) return;
      await api("/api/folders", {op: "delete", name: S.folder}); await loadFolders(); location.hash = "#/INBOX";
    })));
    bar.append(h("select", {"aria-label": "Süz", value: S.filter, onchange: guard(async e => { S.filter = e.target.value; S.page = 1; await load(); })}, h("option", {value: ""}, "Hepsi"), h("option", {value: "unseen"}, "Okunmamış"), h("option", {value: "flagged"}, "Yıldızlı")),
      ib("refresh", "Yenile", guard(async () => { await loadFolders(); await load(); })));
    bar.querySelector("select").value = S.filter;
  }
  const rows = h("ul", {class: "rows"}, L.messages.map(m => {
    const p = out ? m.to : m.from, open = () => role === "drafts" ? editDraft(m.uid) : nav(m.uid);
    return h("li", {class: "row" + (m.seen ? "" : " un") + (S.msg && S.msg.uid === m.uid ? " on" : ""), tabIndex: 0, onclick: open, onkeydown: e => { if (e.key === "Enter" && e.target === e.currentTarget) open(); }},
      h("input", {type: "checkbox", checked: S.sel.has(m.uid), "aria-label": "Seç", onclick: e => e.stopPropagation(), onchange: e => { e.target.checked ? S.sel.add(m.uid) : S.sel.delete(m.uid); drawList(); }}),
      h("div", {class: "f"}, (out ? "Kime: " : "") + (p.length ? p.map(who).join(", ") : "—")),
      h("div", {class: "t"}, m.attach ? icon("clip") : null, " ", m.answered ? "↩ " : "", when(m.ts)),
      h("div", {class: "s"}, m.subject || "(konu yok)"),
      h("button", {type: "button", class: "st" + (m.flagged ? " y" : ""), title: "Yıldız", "aria-label": "Yıldız", onclick: e => { e.stopPropagation(); act(m.flagged ? "unflag" : "flag", [m.uid]); }}, icon("star")),
      h("div", {class: "p"}, m.preview));
  }));
  const pg = d => guard(async () => { S.page += d; S.sel.clear(); await load(); });
  listEl.replaceChildren(bar, L.messages.length ? rows : h("div", {class: "empty rows"}, S.q || S.filter ? "Eşleşen ileti yok." : "Bu klasör boş."),
    L.pages > 1 ? h("div", {class: "bar"}, h("button", {class: "btn", disabled: L.page <= 1, onclick: pg(-1)}, "Önceki"), h("span", {class: "sp small muted"}, `${L.page} / ${L.pages} · ${L.total} ileti`), h("button", {class: "btn", disabled: L.page >= L.pages, onclick: pg(1)}, "Sonraki")) : "");
  rows.scrollTop = top;
}

/* ---- okuma ---- */
async function open(uid) {
  const m = await api("/api/message?" + new URLSearchParams({folder: S.folder, uid}));
  S.msg = m; m.show = S.me.settings.images;
  const r = S.list && S.list.messages.find(x => x.uid === uid);
  if (r && !r.seen) { r.seen = true; const f = S.folders.find(x => x.name === S.folder); if (f && f.unseen) f.unseen--; drawSide(); }
  panes.classList.add("r"); drawList(); drawRead();
}
function drawRead() {
  const m = S.msg;
  if (!m) return readEl.replaceChildren(h("div", {class: "empty"}, "Okumak için bir ileti seç."));
  const qs = o => "?" + new URLSearchParams({folder: m.folder, uid: m.uid, ...o}), junk = roleOf(m.folder) === "junk";
  const fr = h("iframe", {class: "frame", title: "İleti içeriği", sandbox: "allow-same-origin allow-popups allow-popups-to-escape-sandbox", src: "/api/view" + qs({images: m.show ? 1 : 0})});
  const fit = () => { try { fr.style.height = Math.max(120, fr.contentDocument.documentElement.scrollHeight + 6) + "px"; } catch { fr.style.height = "70vh"; } };
  fr.addEventListener("load", () => { fit(); fr.contentDocument?.querySelectorAll("img").forEach(i => i.addEventListener("load", fit)); });
  addEventListener("resize", fit, {signal: (drawRead.ctl?.abort(), drawRead.ctl = new AbortController()).signal});
  const line = (t, ps) => ps.length ? h("div", {class: "small muted"}, t + ": " + ps.map(full).join(", ")) : null;
  readEl.replaceChildren(h("div", {class: "bar"}, ib("back", "Listeye dön", () => nav(), "ghost only-m"), btn("reply", "Yanıtla", () => reply(m)), ib("all", "Tümünü yanıtla", () => reply(m, true)), ib("fwd", "İlet", () => forward(m)),
      h("span", {class: "sp"}), ib("archive", "Arşivle", () => act("archive", [m.uid])), junk ? btn("", "Gereksiz değil", () => act("notspam", [m.uid])) : ib("junk", "Gereksiz", () => act("spam", [m.uid])),
      ib("mail", "Okunmadı yap", async () => { await act("unread", [m.uid]); nav(); }), ib("trash", "Sil", () => act("delete", [m.uid]), "ghost dan"), moveSel(() => [m.uid])),
    h("article", {class: "msg"}, h("h1", {}, m.subject || "(konu yok)"),
      h("div", {class: "meta"}, h("div", {class: "av", "aria-hidden": "true"}, (who(m.from[0])[0] || "?").toLocaleUpperCase("tr")),
        h("div", {}, h("b", {}, m.from[0]?.name || m.from[0]?.email || "(bilinmiyor)"), " ", h("span", {class: "muted"}, m.from[0]?.name ? `<${m.from[0].email}>` : ""),
          line("Kime", m.to), line("Bilgi", m.cc), line("Yanıt adresi", m.reply_to.filter(a => a.email !== m.from[0]?.email)),
          h("div", {}, ["spf", "dkim", "dmarc"].filter(k => m.auth[k]).map(k => h("span", {class: "tag " + (m.auth[k] === "pass" ? "ok" : m.auth[k] === "fail" ? "bad" : ""), title: "Gönderen doğrulaması"}, k.toUpperCase() + ": " + ({pass: "geçti", fail: "başarısız", none: "yok"}[m.auth[k]] || m.auth[k]))))),
        h("div", {class: "small muted"}, when(m.ts, true), h("br"), h("a", {href: "/api/raw" + qs({}), download: ""}, "Kaynağı indir"))),
      m.auth.dmarc === "fail" ? h("div", {class: "note"}, "Bu iletinin gerçekten yazan adresten geldiği doğrulanamadı. Bağlantılara ve isteklere dikkat et.") : null,
      m.blocked && !m.show ? h("div", {class: "note"}, "Gizliliğin için uzak görseller yüklenmedi.", btn("", "Görselleri göster", () => { m.show = true; drawRead(); }, "")) : null,
      m.attachments.length ? h("div", {class: "files"}, m.attachments.map(a => h("a", {class: "btn", href: "/api/attachment" + qs({part: a.part}), download: ""}, icon("down"), h("span", {}, a.name), h("small", {class: "muted"}, size(a.size))))) : null, fr));
  readEl.scrollTop = 0;
}

/* ---- yazma ---- */
const re = (p, s) => new RegExp("^\\s*" + p + "\\s*:", "i").test(s) ? s : p + ": " + s;
function fromFor(m) { const all = [...m.to, ...m.cc].map(a => a.email.toLowerCase()); return S.me.from.find(f => all.includes(f)) || S.me.user; }
function quoteBox(m, head) {
  const b = h("blockquote"); b.innerHTML = m.quote;
  return [h("p", {}, h("br")), h("p", {}, head), b];
}
function reply(m, all) {
  const mine = new Set(S.me.from), base = m.reply_to.length ? m.reply_to : m.from, own = m.from.some(a => mine.has(a.email.toLowerCase()));
  const to = own ? m.to : base, seen = new Set([...mine, ...to.map(a => a.email.toLowerCase())]);
  const cc = all ? [...(own ? [] : m.to), ...m.cc].filter(a => { const e = a.email.toLowerCase(); if (seen.has(e)) return false; seen.add(e); return true; }) : [];
  compose({title: "Yanıtla", from: fromFor(m), to: to.map(addr).join(", "), cc: cc.map(addr).join(", "), subject: re("Re", m.subject), in_reply_to: m.message_id, references: m.references,
    source: {folder: m.folder, uid: m.uid, kind: "reply"}, body: quoteBox(m, `${when(m.ts, true)} tarihinde ${m.from[0] ? full(m.from[0]) : ""} yazdı:`)});
}
const forward = guard(async m => {
  const files = m.attachments.length ? (await api("/api/upload/from", {folder: m.folder, uid: m.uid})).files : [];
  compose({title: "İlet", from: fromFor(m), subject: re("Fwd", m.subject), files, source: {folder: m.folder, uid: m.uid, kind: "forward"},
    body: quoteBox(m, `İletilen ileti · Kimden: ${m.from.map(full).join(", ")} · Tarih: ${when(m.ts, true)} · Konu: ${m.subject} · Kime: ${m.to.map(full).join(", ")}`)});
});
const editDraft = guard(async uid => {
  const m = await api("/api/message?" + new URLSearchParams({folder: S.folder, uid}));
  const files = m.attachments.length ? (await api("/api/upload/from", {folder: m.folder, uid})).files : [];
  const b = h("div"); b.innerHTML = m.quote; const refs = m.references.split(" ");
  compose({title: "Taslak", from: m.from[0]?.email.toLowerCase(), to: m.to.map(addr).join(", "), cc: m.cc.map(addr).join(", "), bcc: m.bcc.map(addr).join(", "), subject: m.subject, files, draft: uid,
    in_reply_to: refs.at(-1) || "", references: m.references, plain: !m.html ? m.text : null, body: [...b.childNodes], nosig: true});
});
function compose(o) {
  if (S.comp && !S.comp.closeOk()) return;
  app.classList.remove("open");
  const files = [...(o.files || [])]; let draft = o.draft || 0, dirty = false, busy = false, saving = null, plain = o.plain != null, timer = null, closed = false;
  const mark = () => { dirty = true; clearTimeout(timer); timer = setTimeout(() => save().catch(() => {}), 6000); };
  const inp = (v, n) => h("input", {value: v || "", oninput: mark, "aria-label": n, autocomplete: "off"});
  const to = inp(o.to, "Kime"), cc = inp(o.cc, "Bilgi"), bcc = inp(o.bcc, "Gizli"), subj = inp(o.subject, "Konu");
  const from = h("select", {"aria-label": "Kimden", onchange: mark}, S.me.from.map(f => h("option", {value: f}, f))); from.value = S.me.from.includes(o.from) ? o.from : S.me.user;
  const state = h("span", {class: "muted small"}), fl = h("div", {class: "files"});
  const ed = h("div", {class: "ed", contentEditable: "true", role: "textbox", "aria-label": "İleti", "aria-multiline": "true", oninput: mark, onpaste: e => {
    if (e.clipboardData.files.length) { e.preventDefault(); add(e.clipboardData.files); return; }
    e.preventDefault(); document.execCommand("insertText", false, e.clipboardData.getData("text/plain"));
  }}), ta = h("textarea", {class: "ed", oninput: mark, "aria-label": "İleti", hidden: true});
  const sig = !o.nosig && S.me.settings.signature ? h("div") : null; if (sig) sig.innerHTML = S.me.settings.signature;
  ed.append(...(o.nosig ? [] : [h("p", {}, h("br"))]), ...(sig ? [h("div", {}, "-- "), sig] : []), ...(o.body || []));
  const cmd = (c, v) => () => { ed.focus(); document.execCommand(c, false, v); mark(); };
  const tools = h("div", {class: "tools"}, [["B", "Kalın", "bold"], ["I", "Eğik", "italic"], ["U", "Altı çizili", "underline"], ["S", "Üstü çizili", "strikeThrough"], ["•", "Liste", "insertUnorderedList"], ["1.", "Numaralı liste", "insertOrderedList"], ["❝", "Alıntı", "formatBlock", "blockquote"], ["T×", "Biçimi temizle", "removeFormat"]].map(([t, n, c, v]) => {
    const b = h("button", {type: "button", class: "btn ghost", title: n, "aria-label": n, onclick: cmd(c, v)}, t); b.addEventListener("mousedown", e => e.preventDefault()); return b; }),
    h("button", {type: "button", class: "btn ghost", onmousedown: e => e.preventDefault(), onclick: () => { const u = prompt("Bağlantı adresi:", "https://"); if (u && /^(https?:|mailto:)/i.test(u)) cmd("createLink", u)(); }}, "Bağlantı"));
  const mode = btn("", "Düz metin", () => setPlain(!plain));
  function setPlain(p, keep) {
    if (p && !keep) ta.value = ed.innerText; if (!p && !keep) { ed.textContent = ""; ta.value.split("\n").forEach(l => ed.append(h("div", {}, l || h("br")))); }
    plain = p; ed.hidden = tools.hidden = p; ta.hidden = !p; mode.textContent = p ? "Biçimli" : "Düz metin";
  }
  if (plain) ta.value = o.plain;
  const drawFiles = () => fl.replaceChildren(...files.map(f => h("span", {class: "btn"}, icon("clip"), h("span", {}, f.name), h("small", {class: "muted"}, f.token ? size(f.size) : "yükleniyor…"), f.token ? ib("x", "Eki kaldır", () => { files.splice(files.indexOf(f), 1); drawFiles(); mark(); api("/api/upload/delete", {token: f.token}).catch(() => {}); }) : null)));
  const add = guard(async list => {
    for (const x of [...list]) {
      if (files.reduce((a, f) => a + f.size, 0) + x.size > S.me.max_attach) throw new Error("Ekler toplamda en fazla 25 MB olabilir.");
      const f = {name: x.name || "ek", size: x.size}; files.push(f); drawFiles();
      try { const d = new FormData(); d.append("file", x, f.name); Object.assign(f, await api("/api/upload", undefined, d)); mark(); } catch (e) { files.splice(files.indexOf(f), 1); throw e; } finally { drawFiles(); }
    }
  });
  const data = () => ({from: from.value, to: to.value, cc: cc.value, bcc: bcc.value, subject: subj.value, plain, text: plain ? ta.value : "", html: plain ? "" : ed.innerHTML,
    attachments: files.filter(f => f.token).map(f => f.token), in_reply_to: o.in_reply_to, references: o.references, source: o.source, draft});
  async function save() {
    clearTimeout(timer); if (saving) await saving.catch(() => {});
    if (!dirty || busy || closed) return;
    dirty = false; state.textContent = "Kaydediliyor…";
    saving = api("/api/draft", data()).then(r => { draft = r.uid; state.textContent = "Taslak kaydedildi"; }, e => { dirty = true; state.textContent = "Taslak kaydedilemedi"; throw e; });
    try { await saving; } finally { saving = null; }
  }
  const close = () => { closed = true; clearTimeout(timer); box.remove(); S.comp = null; loadFolders().catch(() => {}); if (roleOf(S.folder) === "drafts" && !isPage()) load(true).catch(() => {}); };
  const send = guard(async () => {
    if (files.some(f => !f.token)) return toast("Ekler hâlâ yükleniyor.", true);
    if (!subj.value.trim() && !confirm("Konu boş. Yine de gönderilsin mi?")) return;
    if (busy) return; busy = true; go.disabled = true; clearTimeout(timer); state.textContent = "Gönderiliyor…";
    try {
      if (saving) await saving.catch(() => {});
      const r = await api("/api/send", data()); toast(r.warning || "Gönderildi", !!r.warning); close(); S.me = {...S.me, ...await api("/api/me")}; drawSide();
    } catch (e) { state.textContent = ""; dirty = true; throw e; } finally { busy = false; go.disabled = false; }
  });
  const go = h("button", {type: "button", class: "btn pri", onclick: send}, icon("sent"), "Gönder");
  const pick = h("input", {type: "file", multiple: true, hidden: true, onchange: () => { add(pick.files).then(() => { pick.value = ""; }); }});
  const fld = (n, el, x) => h("div", {class: "fld"}, h("span", {}, n), el, x);
  const fcc = fld("Bilgi", cc), fbcc = fld("Gizli", bcc); fcc.hidden = !o.cc; fbcc.hidden = !o.bcc;
  const box = h("section", {class: "comp", role: "dialog", "aria-label": "İleti yaz"}, h("header", {}, h("span", {}, o.title || "Yeni ileti"), ib("x", "Kapat (taslak kalır)", guard(async () => { await save(); close(); }))),
    S.me.from.length > 1 ? fld("Kimden", from) : null, fld("Kime", to, btn("", "Bilgi/Gizli", () => { fcc.hidden = fbcc.hidden = false; cc.focus(); })), fcc, fbcc, fld("Konu", subj), tools, ed, ta, fl,
    h("footer", {}, go, ib("clip", "Dosya ekle", () => pick.click()), pick, mode, ib("trash", "Taslağı sil", guard(async () => {
      if (!confirm("Bu ileti silinsin mi?")) return; clearTimeout(timer); if (saving) await saving.catch(() => {}); if (draft) await api("/api/draft/delete", {uid: draft}); close(); }), "ghost dan"), state));
  for (const f of [to, cc, bcc]) suggest(f);
  for (const t of ["dragover", "dragleave", "drop"]) box.addEventListener(t, e => { e.preventDefault(); box.classList.toggle("drop", t === "dragover"); if (t === "drop" && e.dataTransfer.files.length) add(e.dataTransfer.files); });
  box.addEventListener("keydown", e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(); });
  S.comp = {closeOk: () => { if (dirty && !confirm("Açık bir ileti var ve son değişiklikler kaydedilmedi. Kapatılsın mı?")) return false; closed = true; clearTimeout(timer); box.remove(); S.comp = null; return true; }, dirty: () => dirty};
  setPlain(plain, true); drawFiles(); app.append(box); (o.to ? ed : to).focus();
}
addEventListener("beforeunload", e => { if (S.comp && S.comp.dirty()) e.preventDefault(); });
function suggest(input) {
  const box = h("div", {class: "sug", hidden: true}); let n = 0, items = [], cur = 0; input.after(box);
  const last = () => input.value.split(/[,;]/).pop().trim();
  const use = c => { const p = input.value.split(/[,;]/); p.pop(); input.value = [...p.map(x => x.trim()), addr(c)].join(", ") + ", "; box.hidden = true; input.focus(); };
  const draw = () => { box.hidden = !items.length; box.replaceChildren(...items.map((c, i) => h("button", {type: "button", class: i === cur ? "on" : "", onmousedown: e => { e.preventDefault(); use(c); }}, full(c)))); };
  input.addEventListener("input", async () => { const q = last(), k = ++n; if (q.length < 2) { items = []; return draw(); } try { const r = await api("/api/contacts?limit=6&q=" + encodeURIComponent(q)); if (k === n) { items = r.contacts; cur = 0; draw(); } } catch { /* öneri şart değil */ } });
  input.addEventListener("keydown", e => { if (box.hidden) return; if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); cur = (cur + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length; draw(); } else if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); use(items[cur]); } else if (e.key === "Escape") box.hidden = true; });
  input.addEventListener("blur", () => { box.hidden = true; });
}

/* ---- sayfalar ---- */
const page = (...k) => panes.replaceChildren(h("div", {class: "page"}, k));
async function contactsPage() {
  const {contacts} = await api("/api/contacts?limit=2000"), name = h("input", {"aria-label": "Ad", placeholder: "Ad"}), mail = h("input", {type: "email", required: true, "aria-label": "E-posta", placeholder: "ad@alan.com"});
  page(h("div", {class: "card"}, h("h2", {}, "Kişi ekle"), h("form", {class: "two", onsubmit: guard(async e => { e.preventDefault(); await api("/api/contacts", {email: mail.value, name: name.value}); toast("Kaydedildi"); await contactsPage(); })}, name, mail, h("p", {}, h("button", {class: "btn pri"}, "Kaydet")))),
    h("div", {class: "card"}, h("h2", {}, `Kişiler (${contacts.length})`), contacts.length ? h("table", {}, h("tbody", {}, contacts.map(c => h("tr", {}, h("td", {}, h("b", {}, c.name || "—")), h("td", {}, c.email), h("td", {}, ib("mail", "Yaz", () => compose({to: addr(c)})), ib("trash", "Sil", guard(async () => { await api("/api/contacts", {email: c.email, delete: true}); await contactsPage(); }), "ghost dan")))))) : h("p", {class: "muted"}, "Henüz kişi yok. Yazdığın adresler buraya kendiliğinden eklenir.")));
}
async function rulesPage() {
  const {rules: R} = await api("/api/rules"), V = R.vacation, F = R.forward;
  const ck = v => h("input", {type: "checkbox", checked: v}), von = ck(V.on), fon = ck(F.on), keep = ck(F.keep);
  const vs = h("input", {value: V.subject}), vt = h("textarea", {rows: 5}); vt.value = V.text;
  const vf = h("input", {type: "date", value: V.from}), vu = h("input", {type: "date", value: V.until}), ft = h("input", {value: F.to.join(", "), placeholder: "baska@adres.com"}), box = h("div"), rows = [];
  const opt = (v, o) => { const s = h("select", {}, Object.entries(o).map(([k, t]) => h("option", {value: k}, t))); s.value = v; return s; };
  const addRow = f => {
    const r = {field: opt(f.field, {from: "Gönderen", to: "Alıcı", subject: "Konu"}), op: opt(f.op, {contains: "içeriyorsa", is: "tam olarak"}), value: h("input", {value: f.value, placeholder: "metin"}), action: opt(f.action, {move: "Klasöre taşı", read: "Okundu yap", flag: "Yıldızla", delete: "Çöpe at"}), folder: opt(f.folder, Object.fromEntries(S.folders.map(x => [x.name, x.role ? fname(x) : x.name])))};
    const vis = () => { r.folder.hidden = r.action.value !== "move"; }; r.action.addEventListener("change", vis); vis();
    if (!r.folder.value) r.folder.selectedIndex = 0;
    const el = h("div", {class: "rule"}, r.field, r.op, r.value, r.action, h("div", {}, r.folder), ib("trash", "Süzgeci sil", () => { rows.splice(rows.indexOf(r), 1); el.remove(); }, "ghost dan")); rows.push(r); box.append(el);
  };
  R.filters.forEach(addRow);
  page(h("div", {class: "card"}, h("h2", {}, "Otomatik yanıt"), h("label", {class: "ck"}, von, "Uzaktayken otomatik yanıt gönder"), h("label", {}, "Konu (boşsa otomatik)", vs), h("label", {}, "Yanıt metni", vt), h("div", {class: "two"}, h("label", {}, "Başlangıç", vf), h("label", {}, "Bitiş", vu)), h("p", {class: "small muted"}, "Aynı kişiye günde en fazla bir kez gönderilir.")),
    h("div", {class: "card"}, h("h2", {}, "Yönlendirme"), h("label", {class: "ck"}, fon, "Gelen iletileri başka adrese yönlendir"), h("label", {}, "Adresler (en fazla 3)", ft), h("label", {class: "ck"}, keep, "Bir kopyası bu kutuda kalsın")),
    h("div", {class: "card"}, h("h2", {}, "Süzgeçler"), box, btn("plus", "Süzgeç ekle", () => addRow({field: "from", op: "contains", value: "", action: "move", folder: ""}), "")),
    btn("check", "Kaydet", guard(async () => {
      await api("/api/rules", {vacation: {on: von.checked, subject: vs.value, text: vt.value, from: vf.value, until: vu.value}, forward: {on: fon.checked, to: ft.value, keep: keep.checked}, filters: rows.map(r => Object.fromEntries(Object.entries(r).map(([k, e]) => [k, e.value])))});
      toast("Kurallar kaydedildi"); }), "pri"));
}
function settingsPage() {
  const s = S.me.settings, name = h("input", {value: s.name}), sig = h("div", {class: "sig", contentEditable: "true", role: "textbox", "aria-label": "İmza"}); sig.innerHTML = s.signature;
  const sel = (v, o) => { const e = h("select", {}, o.map(([k, t]) => h("option", {value: k}, t))); e.value = v; return e; };
  const pg = sel(String(s.page), [["25", "25"], ["50", "50"], ["100", "100"]]), th = sel(s.theme, [["auto", "Cihaza göre"], ["light", "Açık"], ["dark", "Koyu"]]), im = h("input", {type: "checkbox", checked: s.images});
  const pw = n => h("input", {type: "password", autocomplete: n, required: true}), a = pw("current-password"), b = pw("new-password"), c = pw("new-password");
  page(h("div", {class: "card"}, h("h2", {}, "Genel"), h("label", {}, "Görünen ad", name), h("b", {}, "İmza"), sig, h("div", {class: "two"}, h("label", {}, "Sayfadaki ileti", pg), h("label", {}, "Tema", th)), h("label", {class: "ck"}, im, "Uzak görselleri her zaman yükle (gönderen okuduğunu anlayabilir)"),
      btn("check", "Kaydet", guard(async () => { S.me.settings = (await api("/api/settings", {name: name.value, signature: sig.innerHTML, page: +pg.value, theme: th.value, images: im.checked})).settings; theme(th.value); S.list = null; toast("Kaydedildi"); }), "pri")),
    h("div", {class: "card"}, h("h2", {}, "Şifre değiştir"), h("form", {onsubmit: guard(async e => { e.preventDefault(); if (b.value !== c.value) throw new Error("Yeni şifreler aynı değil."); await api("/api/password", {current: a.value, password: b.value}); a.value = b.value = c.value = ""; toast("Şifre değişti; öbür cihazlardaki oturumlar kapandı"); })},
      h("label", {}, "Mevcut şifre", a), h("label", {}, "Yeni şifre (en az 10 karakter, harf ve rakam)", b), h("label", {}, "Yeni şifre (tekrar)", c), h("button", {class: "btn pri"}, "Şifreyi değiştir"))));
}
start().catch(e => { if (!root.firstChild) login(e.login ? "" : e.message); });
