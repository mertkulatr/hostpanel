"use strict";
/* Webmail demosu: sunucu yerine geçen, yalnızca bu sekmenin belleğinde yaşayan örnek posta kutusu. Sayfa yenilenince baştan başlar. */
(() => {
  const D = "ornekmagaza.example", ME = "elif@" + D, now = () => Math.floor(Date.now() / 1000), T0 = now(), pad = n => String(n).padStart(2, "0");
  const day = (n, t = "") => { const d = new Date(); d.setDate(d.getDate() + n); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}${t && "T" + t}`; };
  const esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const strip = s => new DOMParser().parseFromString(s, "text/html").body.textContent.replace(/\s+/g, " ").trim();
  const P = (name, email) => ({name, email}), elif = P("Elif Örnek", ME);
  let next = 100;
  const make = (box, from, to, subject, min, text, o = {}) => ({uid: ++next, box, from: [from], to: [].concat(to), cc: [], bcc: [], subject, ts: T0 - min * 60, text, html: "", seen: true, flagged: false, answered: false, forwarded: false, cats: [], priority: "", files: [], ...o});
  const kahve = P("Kahve Durağı", "siparis@kahveduragi.example"), ege = P("Ege Mimarlık", "proje@egemimarlik.example"), atlas = P("Atlas Yazılım", "destek@atlasyazilim.example"), kitap = P("Mavi Kitap", "bilgi@mavikitap.example"),
    doga = P("Doğa Rotası", "iletisim@dogarotasi.example"), lezzet = P("Lezzet Defteri", "merhaba@lezzetdefteri.example"), minik = P("Minik Atölye", "atolye@minikatolye.example"), sis = P("Örnek Hosting", "bildirim@hosting.example");
  const M = [
    make("INBOX", kahve, elif, "Aralık siparişi onaylandı", 35, "Merhaba Elif,\n\nAralık siparişin onaylandı, yarın kargoya veriyoruz. Takip numarasını ayrıca göndereceğiz.\n\nSevgiler,\nKahve Durağı", {seen: false}),
    make("INBOX", ege, elif, "Mağaza yenileme planı", 70, "Merhaba Elif Hanım,\n\nMağaza yenileme planının son hâlini ekte bulabilirsiniz. Vitrin ölçülerini güncelledik, aydınlatma için iki seçenek ekledik.\n\nUygun olduğunuz bir saatte üzerinden birlikte geçelim.\n\nİyi çalışmalar,\nEge Mimarlık", {seen: false, cats: ["blue"], files: [["magaza-plani.pdf", 1843200], ["aydinlatma.xlsx", 48200]]}),
    make("INBOX", atlas, elif, "Stok entegrasyonu hazır", 190, "", {seen: false, html: "<p>Merhaba,</p><p>Stok entegrasyonu <b>test ortamında</b> hazır. Denemek için:</p><ul><li>Bir ürünün stok sayısını değiştir</li><li>Mağazada aynı ürünü aç</li><li>Sayının birkaç saniyede güncellendiğini kontrol et</li></ul><p>Sorun görürsen bu iletiyi yanıtlaman yeterli.</p>"}),
    make("INBOX", kitap, elif, "Ortak kampanya önerisi", 320, "Merhaba,\n\nOcak ayı için ortak bir kampanya öneriyoruz: her alışverişte bir kitap ayracı ve %10 indirim kodu.\n\nNe dersiniz?", {answered: true, cats: ["purple"]}),
    make("INBOX", doga, [elif, P("", "siparis@" + D)], "Yılbaşı hediye paketleri", 1500, "Merhaba,\n\nHediye paketleri için fiyat listemiz ekte. 50 adet ve üzeri siparişte kargo bizden.", {flagged: true, files: [["fiyat-listesi.pdf", 312000]]}),
    make("INBOX", lezzet, elif, "Fotoğraf çekimi tarihi", 1720, "Merhaba,\n\nÇekim için perşembe saat 14.00 uygun mu? Ürünleri sabah almamız yeterli."),
    make("INBOX", minik, elif, "Yeni ürün görselleri", 3000, "Merhaba,\n\nYeni ürünlerin görselleri ekte. Web için küçültülmüş hâlleri de klasörde.", {files: [["gorseller.zip", 8214000]]}),
    make("INBOX", sis, elif, "SSL sertifikan yenilendi", 4400, "Merhaba,\n\nornekmagaza.example için SSL sertifikası yenilendi. Senin yapman gereken bir şey yok."),
    make("Sent", elif, kitap, "Re: Ortak kampanya önerisi", 300, "Merhaba,\n\nFikir çok güzel, ocak ayının ikinci haftası bize uyar.\n\nElif"),
    make("Sent", elif, lezzet, "Ürün listesi", 1900, "Merhaba,\n\nÇekilecek ürünlerin listesi ekte.\n\nElif", {files: [["urunler.xlsx", 22100]]}),
    make("Drafts", elif, ege, "Re: Mağaza yenileme planı", 50, "Merhaba, plan için teşekkürler. Aydınlatmada ikinci seçenek"),
    make("Junk", P("Hediye Merkezi", "kazandiniz@reklam.example"), elif, "Tebrikler, kazandınız!!!", 2600, "Ödülünüzü almak için hemen tıklayın.", {seen: false, spam: true}),
    make("Archive", atlas, elif, "Bakım planı", 20000, "Merhaba,\n\nBakım bu gece 02.00 ile 02.30 arasında yapılacak."),
    make("Faturalar", P("Tedarik AŞ", "fatura@tedarik.example"), elif, "Kasım faturası", 12000, "Merhaba,\n\nKasım ayı faturanız ektedir.", {files: [["fatura-kasim.pdf", 96400]]}),
    make("Faturalar", sis, elif, "Barındırma faturası", 26000, "Merhaba,\n\nBarındırma paketinizin faturası ektedir.", {files: [["fatura.pdf", 51200]]})];
  const ROLES = {INBOX: "inbox", Drafts: "drafts", Sent: "sent", Archive: "archive", Junk: "junk", Trash: "trash"};
  let boxes = ["INBOX", "Drafts", "Sent", "Archive", "Junk", "Trash", "Faturalar", "Faturalar/2025", "Tedarikçiler"], jobs = [], uploads = {}, n = 50;
  let settings = {name: "Elif Örnek", signature: "", page: 50, images: false, theme: "auto", sigs: [{name: "İmza", html: "<p>Elif Örnek<br>Örnek Mağaza</p>"}], preview: true, delay: 5, receipt: false, notify: false, sort: "date", asc: false, cats: {blue: "Proje", purple: "Kampanya"}, tz: "",
    cal: {view: "week", from: 8, to: 18, weekend: true, remind: 15}};
  let rules = {vacation: {on: false, subject: "", text: "", from: "", until: ""}, forward: {on: false, to: [], keep: true}, blocked: ["kazandiniz@reklam.example"], trusted: ["bilgi@mavikitap.example"],
    filters: [{field: "from", op: "contains", value: "tedarik.example", action: "move", folder: "Faturalar", on: true}]};
  const sec = {twofa: false, codes: 0, recovery: "elif@posta.example", nag: false, apps: []};
  const items = {
    event: [{id: 1, title: "Mağaza planı görüşmesi", location: "Ege Mimarlık ofisi", notes: "", allday: false, start: day(0, "11:00"), end: day(0, "12:00"), color: "blue", repeat: "", until: "", remind: 15},
      {id: 2, title: "Haftalık stok sayımı", location: "Depo", notes: "", allday: false, start: day(-6, "09:00"), end: day(-6, "10:30"), color: "green", repeat: "weekly", until: "", remind: -1},
      {id: 3, title: "Ürün fotoğraf çekimi", location: "", notes: "Ürünler sabah alınacak", allday: false, start: day(1, "14:00"), end: day(1, "16:30"), color: "orange", repeat: "", until: "", remind: -1},
      {id: 4, title: "Ocak kampanyası", location: "", notes: "", allday: true, start: day(2), end: day(4), color: "purple", repeat: "", until: "", remind: -1}],
    task: [{id: 5, title: "Aydınlatma seçeneğini bildir", notes: "İkinci seçenek", due: day(1), priority: "high", percent: 0, done: false}, {id: 6, title: "Kampanya görsellerini hazırla", notes: "", due: day(4), priority: "normal", percent: 40, done: false},
      {id: 7, title: "Kargo sözleşmesini yenile", notes: "", due: "", priority: "low", percent: 0, done: false}, {id: 8, title: "Kasım faturalarını arşivle", notes: "", due: day(-3), priority: "normal", percent: 100, done: true}],
    note: [{id: 9, title: "Vitrin ölçüleri", text: "Genişlik 320 cm\nYükseklik 240 cm\nDerinlik 60 cm", color: "yellow"}, {id: 10, title: "Hediye paketi fikirleri", text: "Kahve + ayraç\nMum seti\nKüçük defter", color: "green"}]};
  let people = [kahve, ege, atlas, kitap, doga, lezzet, minik].map((p, i) => ({...p, used: 9 - i, saved: 1, phone: "", company: p.name, title: "", address: "", notes: ""}));

  const fail = (text, status = 400) => { throw {status, text}; }, KAPALI = "Bu işlem demoda kapalı.";
  const box = b => M.filter(m => m.box === b), size = m => 1400 + (m.text + m.html).length * 2 + m.files.reduce((a, f) => a + f[1], 0), body = m => m.text || strip(m.html);
  const find = (f, u) => M.find(m => m.box === f && m.uid === +u) || fail("İleti bulunamadı.");
  const row = m => ({uid: m.uid, seen: m.seen, flagged: m.flagged, answered: m.answered, draft: m.box === "Drafts", forwarded: m.forwarded, cats: m.cats, priority: m.priority, from: m.from, to: m.to, subject: m.subject, ts: m.ts, size: size(m), preview: body(m).replace(/\s+/g, " ").slice(0, 200), attach: m.files.length > 0});
  const parse = v => String(v || "").split(/[,;\n]+/).map(x => x.trim()).filter(Boolean).map(x => { const k = /^"?([^"<]*?)"?\s*<([^>]+)>$/.exec(x); return k ? P(k[1], k[2].toLowerCase()) : P("", x.toLowerCase()); });
  const order = Object.keys(ROLES);
  function list(q) {
    const g = k => q.get(k) || "", f = g("filter"), s = g("sort") || "date", low = x => x.toLocaleLowerCase("tr"), names = a => a.map(p => p.name + " " + p.email).join(" ");
    const words = [...g("q").matchAll(/(?:(konu|subject|kimden|from|kime|to|metin|body):)?(?:"([^"]*)"|(\S+))/g)].map(x => [x[1], low(x[2] ?? x[3])]);
    const F = {unseen: m => !m.seen, seen: m => m.seen, answered: m => m.answered, unanswered: m => !m.answered, flagged: m => m.flagged, attach: m => m.files.length, nocat: m => !m.cats.length};
    let r = box(g("folder") || "INBOX").filter(m => (!f || (F[f] || (x => x.cats.includes(f.replace("cat:", ""))))(m)) && words.every(([k, w]) => {
      const t = {konu: m.subject, subject: m.subject, kimden: names(m.from), from: names(m.from), kime: names(m.to), to: names(m.to), metin: body(m), body: body(m)}; return low(k ? t[k] : m.subject + " " + names(m.from) + " " + names(m.to) + " " + body(m)).includes(w); })
      && (!g("since") || m.ts >= new Date(g("since")) / 1000) && (!g("before") || m.ts < new Date(g("before")) / 1000 + 86400));
    const key = {date: m => m.ts, from: m => low(m.from[0].name || m.from[0].email), subject: m => low(m.subject), size}[s] || (m => m.ts);
    r.sort((a, b) => { const x = key(a), y = key(b); return (typeof x === "string" ? x.localeCompare(y, "tr") : x - y) * (g("asc") === "1" ? 1 : -1) || b.ts - a.ts; });
    const per = settings.page, pages = Math.max(1, Math.ceil(r.length / per)), page = Math.min(Math.max(1, +g("page") || 1), pages);
    return {messages: r.slice((page - 1) * per, page * per).map(row), total: r.length, page, pages, size: per};
  }
  function message(q) {
    const m = find(q.get("folder"), q.get("uid")), ok = m.spam ? "fail" : "pass"; m.seen = true;
    return {...row(m), folder: m.box, trusted: rules.trusted.includes(m.from[0].email), receipt: false, cc: m.cc, bcc: m.bcc, reply_to: [], message_id: `<${m.uid}@demo.example>`, references: "", flags: ["\\seen", ...(m.flagged ? ["\\flagged"] : [])],
      attachments: m.files.map((f, i) => ({part: i + 1, name: f[0], type: "application/octet-stream", size: f[1]})), blocked: 0, auth: {spf: ok, dkim: ok, dmarc: ok}, html: !!m.html, quote: m.html || esc(m.text).replace(/\n/g, "<br>"), text: body(m)};
  }
  const compose = (d, b) => { const m = make(b, P(settings.name, d.from || ME), parse(d.to), d.subject || "", 0, d.plain ? d.text || "" : "", {cc: parse(d.cc), bcc: parse(d.bcc), html: d.plain ? "" : d.html || "", ts: now(), priority: d.priority || "", files: (d.attachments || []).map(t => uploads[t]).filter(Boolean)});
    if (d.draft) drop(+d.draft); return m; };
  const drop = u => { const i = M.findIndex(m => m.uid === u); if (i >= 0) M.splice(i, 1); };
  function send(d) {
    const to = [...parse(d.to), ...parse(d.cc), ...parse(d.bcc)]; if (!to.length) fail("Alıcı yaz.");
    const bad = to.find(p => !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(p.email)); if (bad) fail("Geçersiz adres: " + (bad.email || bad.name));
    if (d.at) { const m = compose(d, "~"); jobs.push({id: "j" + m.uid, at: d.at, subject: m.subject, rcpt: to.map(p => p.email), state: "wait", error: "", m}); return {ok: true, warning: "", scheduled: d.at}; }
    M.push(compose(d, "Sent")); sent += to.length;
    if (d.source) { const s = M.find(m => m.uid === d.source.uid); if (s) s[d.source.kind === "forward" ? "forwarded" : "answered"] = true; }
    if (to.some(p => p.email === ME)) setTimeout(() => { M.push({...M.findLast(m => m.box === "Sent"), uid: ++next, box: "INBOX", seen: false, ts: now()}); }, 3000);
    for (const p of to) if (!people.some(x => x.email === p.email)) people.push({...p, used: 1, saved: 0, phone: "", company: "", title: "", address: "", notes: ""});
    return {ok: true, warning: ""};
  }
  let sent = 12;
  const under = (f, b) => b === f || b.startsWith(f + "/");
  function folders(d) {
    if (d) {
      const f = d.name, to = d.to;
      if (d.op === "create") { if (boxes.includes(f)) fail("Bu adda bir klasör var."); boxes.push(f); }
      else if (ROLES[f] && ["rename", "delete"].includes(d.op)) fail("Bu klasör değiştirilemez.");
      else if (d.op === "rename") { M.forEach(m => { if (under(f, m.box)) m.box = to + m.box.slice(f.length); }); boxes = boxes.map(b => under(f, b) ? to + b.slice(f.length) : b); }
      else if (d.op === "delete") { M.forEach(m => { if (under(f, m.box)) m.box = "Trash"; }); boxes = boxes.filter(b => !under(f, b)); }
      else if (d.op === "empty") box(f).forEach(m => drop(m.uid));
      return {ok: true};
    }
    const rank = b => { const r = order.indexOf(b.split("/")[0]); return r < 0 ? order.length : r; };
    return {folders: [...boxes].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b, "tr")).map(b => ({name: b, role: ROLES[b] || "", total: box(b).length, unseen: box(b).filter(m => !m.seen).length, next: Math.max(0, ...box(b).map(m => m.uid)) + 1, noselect: false}))};
  }
  function action(d) {
    const L = d.all ? box(d.folder) : M.filter(m => m.box === d.folder && d.uids.includes(m.uid)), move = t => L.forEach(m => { m.box = t; });
    const o = {read: m => { m.seen = true; }, unread: m => { m.seen = false; }, flag: m => { m.flagged = true; }, unflag: m => { m.flagged = false; }, cat: m => { m.cats = [...new Set([...m.cats, d.cat])]; }, uncat: m => { m.cats = m.cats.filter(c => c !== d.cat); }}[d.op];
    if (o) L.forEach(o); else if (d.op === "move") move(d.target); else if (d.op === "archive") move("Archive"); else if (d.op === "spam") move("Junk"); else if (d.op === "notspam") move("INBOX");
    else if (d.op === "delete") { if (["Trash", "Junk", "Drafts"].includes(d.folder)) L.forEach(m => drop(m.uid)); else move("Trash"); } else fail(KAPALI);
    return {ok: true};
  }
  const R = {
    "/api/me": () => ({user: ME, from: [ME, "magaza@" + D], sent_today: sent, limit: 300, quota: {used: 2.16 * 2 ** 30, total: 5 * 2 ** 30}, settings, max_attach: 25 * 2 ** 20, sec, setup: false, support: null}),
    "/api/folders": (q, d) => folders(d), "/api/messages": list, "/api/message": message, "/api/action": (q, d) => action(d), "/api/send": (q, d) => send(d),
    "/api/headers": q => { const m = find(q.get("folder"), q.get("uid")); return {text: `From: ${m.from[0].name} <${m.from[0].email}>\nTo: ${m.to.map(p => p.email).join(", ")}\nSubject: ${m.subject}\nDate: ${new Date(m.ts * 1000).toUTCString()}\nMessage-ID: <${m.uid}@demo.example>\nAuthentication-Results: posta.hosting.example; dkim=${m.spam ? "fail" : "pass"}; spf=${m.spam ? "fail" : "pass"}; dmarc=${m.spam ? "fail" : "pass"}`}; },
    "/api/draft": (q, d) => { const m = compose(d, "Drafts"); M.push(m); return {uid: m.uid}; }, "/api/draft/delete": (q, d) => { drop(+d.uid); return {ok: true}; },
    "/api/upload": (q, d, raw) => { const f = raw.get("file"), token = "u" + ++n; uploads[token] = [f.name, f.size]; return {token, name: f.name, size: f.size}; },  // dosyanın kendisi okunmaz, yalnızca adı ve boyutu
    "/api/upload/from": (q, d) => ({files: find(d.folder, d.uid).files.map(f => { const token = "u" + ++n; uploads[token] = f; return {token, name: f[0], size: f[1]}; })}), "/api/upload/delete": () => ({ok: true}),
    "/api/scheduled": (q, d) => {
      if (!d) return {jobs: jobs.map(({m, ...j}) => j)};
      const j = jobs.find(x => x.id === d.id) || fail("İleti bulunamadı."); jobs = jobs.filter(x => x !== j);
      if (d.op === "now") M.push({...j.m, box: "Sent", ts: now()}); if (d.op === "edit") M.push({...j.m, box: "Drafts"});
      return {ok: true, uid: d.op === "edit" ? j.m.uid : 0};
    },
    "/api/contacts": (q, d) => {
      if (!d) { const s = (q.get("q") || "").toLocaleLowerCase("tr"); return {contacts: people.filter(p => (p.name + " " + p.email).toLocaleLowerCase("tr").includes(s)).slice(0, +q.get("limit") || 500)}; }
      const e = String(d.email || "").trim().toLowerCase(), old = people.find(p => p.email === e); if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(e)) fail("Geçersiz e-posta adresi.");
      people = people.filter(p => p !== old); if (d.delete !== true) people.push({used: 0, phone: "", company: "", title: "", address: "", notes: "", ...old, ...d, email: e, saved: 1});
      return {ok: true};
    },
    "/api/items": (q, d) => {
      if (!d) return {items: items[q.get("kind")]};
      const {kind, ...x} = d, L = items[kind]; if (!x.title && !x.text) fail("Başlık yaz."); if (kind === "event" && x.end < x.start) fail("Bitiş, başlangıçtan önce olamaz.");
      if (x.id) L[L.findIndex(i => i.id === x.id)] = x; else L.push({...x, id: x.id = ++n});
      return {item: x};
    },
    "/api/items/delete": (q, d) => { items[d.kind] = items[d.kind].filter(i => !d.ids.includes(i.id)); return {ok: true}; },
    "/api/settings": (q, d) => { settings = {...settings, ...d}; return {settings}; }, "/api/rules": (q, d) => { if (d) rules = {...rules, ...d}; return {rules}; },
    "/api/sender": (q, d) => { for (const k of ["trusted", "blocked"]) rules[k] = rules[k].filter(a => a !== d.email); if (d.op !== "clear") rules[d.op === "trust" ? "trusted" : "blocked"].push(d.email); return {rules}; },
    "/api/security": (q, d) => { if (d.op === "nag") { sec.nag = d.on; return {sec}; } fail(KAPALI); }, "/api/move": (q, d) => d ? fail(KAPALI) : {job: null}, "/api/setup": () => ({ok: true}),
    "/logout": () => { location.href = "/demo/"; return new Promise(() => {}); }
  };
  window.demoFetch = async (path, o) => {
    const u = new URL(path, location.origin), fn = R[u.pathname], raw = o.body instanceof FormData ? o.body : null;
    let status = 200, d;
    await new Promise(r => setTimeout(r, 60));
    try { d = fn ? await fn(u.searchParams, raw || !o.body ? undefined : JSON.parse(o.body), raw) : fail(KAPALI); } catch (e) { if (!e.status) throw e; status = e.status; d = {error: e.text}; }
    return {ok: status === 200, status, json: async () => JSON.parse(JSON.stringify(d))};
  };
  /* İleti gövdesi: gerçek webmaildeki gibi betiksiz, kum havuzlu çerçevede */
  window.demoGoster = m => {
    const x = M.find(y => y.uid === m.uid) || {text: ""}, css = "html{overflow:hidden}body{margin:0;padding:12px;font:15px/1.55 system-ui,'Segoe UI',Roboto,sans-serif;color:#1c2430;background:#fff;overflow-wrap:anywhere}.plain{white-space:pre-wrap}";
    return URL.createObjectURL(new Blob([`<!doctype html><html lang="tr"><head><meta charset="utf-8"><style>${css}</style></head><body>${x.html && !m.astext ? x.html : `<div class="plain">${esc(body(x))}</div>`}</body></html>`], {type: "text/html"}));
  };
  Object.defineProperty(window, "demoKapat", {set() { toast("İndirme demoda kapalı."); }});
  addEventListener("click", e => { if (e.target.closest?.('a[href^="/api/"]')) { e.preventDefault(); e.stopImmediatePropagation(); toast("İndirme demoda kapalı."); } }, true);
  setTimeout(() => M.push(make("INBOX", P("Deniz Müşteri", "deniz@musteri.example"), elif, "Siparişim ne zaman gelir?", 0, "Merhaba,\n\nDün verdiğim sipariş ne zaman kargoya verilir?\n\nTeşekkürler,\nDeniz", {seen: false, ts: now()})), 25000);  // yeni ileti bildirimi görülsün
})();
