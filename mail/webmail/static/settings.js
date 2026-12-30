"use strict";
/* Ayarlar: bölümler sol menüde, her bölümde kendi Kaydet düğmesi */
const SECT = {account: "Hesap", security: "Güvenlik", webmail: "Webmail", sigs: "İmzalar", auto: "Oto cevaplayıcı", forward: "Yönlendirme", move: "Posta taşıma", filters: "İçerik filtreleme", senders: "Spam filtreleme", cats: "Kategoriler", calendar: "Takvim"};
const card = (t, ...k) => h("div", {class: "card"}, h("h2", {}, t), k);
/* Kaydet düğmesi; fn() false dönerse kaydedilmemiş sayılır. Kaydederken yazılmaya devam edilirse uyarı sürer */
const saveBar = (fn, ...more) => {
  const save = async () => { const E = S.edit, n = E && E.n; if (await fn() === false) return false; if (E && E.n === n) E.n = 0; return true; }, b = h("div", {class: "bar"}, btn("", "Kaydet", guard(save), "pri"), more);
  b.save = save; return b;
};
const touch = () => { if (S.edit) S.edit.n++; };  // düğmeyle yapılan değişiklik (satır ekle, sil, sırala)
const getRules = async () => (await api("/api/rules")).rules;
const putRules = async d => { await api("/api/rules", {...await getRules(), ...d}); toast("Kaydedildi"); };
const settingsPage = guard(async () => {
  const k = location.hash.split("/")[1] || "account", key = SECT[k] ? k : "account";
  sideList(h("div", {class: "tree"}, Object.entries(SECT).map(([x, t]) => h("a", {href: "#settings/" + x, class: "d0" + (x === key ? " on" : ""), onclick: closeSide}, h("span", {}, t)))));
  const E = S.edit = {n: 0, form: false, save: null, hash: location.hash}, out = await SETS[key](S.me.settings);
  if (mod() !== "settings" || S.edit !== E) return;
  const page = h("div", {class: "full"}, out); E.save = page.querySelector(":scope > .bar")?.save || null;
  const seen = e => { if (e.target.closest("form")) E.form = true; else if (E.save) E.n++; };
  page.addEventListener("input", seen); page.addEventListener("change", seen); page.addEventListener("submit", () => { E.form = false; });
  panes.replaceChildren(page);
});
const SETS = {
  security: () => securityPage(),
  account(s) {
    const name = h("input", {value: s.name, maxLength: 100}), pw = n => h("input", {type: "password", autocomplete: n, required: true}), a = pw("current-password"), b = pw("new-password"), c = pw("new-password"), m = S.me;
    return [saveBar(async () => { await saveSettings({name: name.value}); toast("Kaydedildi"); }), h("div", {class: "cols"}, card("Kullanıcı", h("label", {}, "Görünen ad", name), h("p", {}, h("span", {class: "muted"}, "Gönderebildiğin adresler: "), m.from.join(", ")), m.limit ? h("p", {}, h("span", {class: "muted"}, "Bugünkü gönderim: "), `${m.sent_today} / ${m.limit} alıcı`) : null),
      card("Parolayı değiştir", h("form", {onsubmit: guard(async e => { e.preventDefault(); if (b.value !== c.value) throw new Error("Yeni şifreler aynı değil."); await api("/api/password", {current: a.value, password: b.value}); a.value = b.value = c.value = ""; toast("Şifre değişti; öbür cihazlardaki oturumlar kapandı"); if (S.me.sec.twofa) S.me.sec.apps = []; })}, h("label", {}, "Mevcut şifre", a), h("label", {}, "Yeni şifre (en az 10 karakter, harf ve rakam)", b), h("label", {}, "Yeni şifre (tekrar)", c), h("button", {class: "btn"}, "Şifreyi değiştir"))),
      card("Telefon ve e-posta programı", h("p", {}, "Gelen (IMAP): ", h("b", {}, location.hostname), ", port 993, SSL"), h("p", {}, "Giden (SMTP): ", h("b", {}, location.hostname), ", port 465, SSL"), h("p", {class: "muted small"}, "Kullanıcı adı e-posta adresinin tamamıdır. " + (m.sec.twofa ? "Şifre olarak Güvenlik bölümünden aldığın uygulama şifresini yaz." : "Şifre kutu şifrendir."))))];
  },
  webmail(s) {
    const tz = zonePick(s.tz), th = pickSel(s.theme, [["auto", "Cihaza göre"], ["light", "Açık"], ["dark", "Koyu"]]), pg = pickSel(s.page, [25, 50, 100].map(x => [x, x])), de = pickSel(s.delay, [[0, "Hemen gönder"], [5, "5 saniye"], [10, "10 saniye"], [30, "30 saniye"]]), v = {preview: s.preview, images: s.images, receipt: s.receipt, notify: s.notify}, t = (k, x, fn) => sw(v[k], x, e => { v[k] = e.target.checked; fn && fn(e); });
    return [saveBar(async () => { await saveSettings({tz: tz.value, theme: th.value, page: +pg.value, delay: +de.value, ...v}); S.list = null; toast("Kaydedildi"); }), h("div", {class: "cols"}, card("Görünüm", h("label", {}, "Tema", th), h("label", {}, "Bölge saati", tz), h("label", {}, "Sayfadaki ileti sayısı", pg), t("preview", "Önizleme bölmesini göster")),
      card("Okuma ve yazma", h("label", {}, "Gönderimi geciktir (bu sürede geri alınabilir)", de), t("receipt", "Varsayılan olarak okundu bilgisi iste"), t("images", "Uzak görselleri her zaman yükle (gönderen okuduğunu anlayabilir)")),
      card("Bildirimler", t("notify", "Yeni ileti ve hatırlatmalarda tarayıcı bildirimi göster", async e => { if (e.target.checked && (!("Notification" in window) || await Notification.requestPermission() !== "granted")) { e.target.checked = v.notify = false; toast("Tarayıcı bildirime izin vermedi.", true); } }), h("p", {class: "muted small"}, "Webmail açık bir sekmede dururken çalışır.")))];
  },
  sigs(s) {
    const list = s.sigs.map(x => ({...x})), box = h("div"), draw = () => box.replaceChildren(...list.map((x, i) => { const ed = h("div", {class: "sig", contentEditable: "true", role: "textbox", "aria-label": "İmza", oninput: () => { x.html = ed.innerHTML; }}); ed.innerHTML = x.html; return card(i ? "İmza" : "Varsayılan imza", h("label", {}, "Ad", h("input", {value: x.name, maxLength: 60, oninput: e => { x.name = e.target.value; }})), ed, h("div", {class: "chips"}, i ? btn("up", "Varsayılan yap", () => { list.unshift(...list.splice(i, 1)); touch(); draw(); }) : null, btn("trash", "Sil", () => { list.splice(i, 1); touch(); draw(); }, "dan"))); }), h("p", {}, btn("plus", "Yeni imza", () => { list.push({name: "İmza " + (list.length + 1), html: ""}); touch(); draw(); }))); draw();
    return [saveBar(async () => { await saveSettings({sigs: list}); toast("Kaydedildi"); await settingsPage(); }), h("div", {class: "cols"}, box)];
  },
  async auto() {
    const V = (await getRules()).vacation, on = h("input", {type: "checkbox", checked: V.on}), vs = h("input", {value: V.subject}), vt = h("textarea", {rows: 7}), a = h("input", {type: "date", value: V.from}), b = h("input", {type: "date", value: V.until}); vt.value = V.text;
    return [saveBar(() => putRules({vacation: {on: on.checked, subject: vs.value, text: vt.value, from: a.value, until: b.value}})), h("div", {class: "cols"}, card("Oto cevaplayıcı", h("label", {class: "sw"}, on, h("i"), h("span", {}, "Otomatik yanıtlayıcıyı etkinleştir")), h("label", {}, "Konu (boşsa otomatik)", vs), h("label", {}, "Yanıt metni", vt), h("div", {class: "two"}, h("label", {}, "Başlangıç", a), h("label", {}, "Bitiş", b)), h("p", {class: "small muted"}, "Aynı kişiye günde en fazla bir kez gönderilir.")))];
  },
  async forward() {
    const F = (await getRules()).forward, on = h("input", {type: "checkbox", checked: F.on}), ke = h("input", {type: "checkbox", checked: F.keep}), to = h("input", {value: F.to.join(", "), placeholder: "baska@adres.com"});
    return [saveBar(async () => { try { await secureOp("/api/rules")({...await getRules(), forward: {on: on.checked, to: to.value, keep: ke.checked}}); toast("Kaydedildi"); } catch (e) { if (!e.quiet) throw e; return false; } }), h("div", {class: "cols"}, card("Yönlendirme", h("label", {class: "sw"}, on, h("i"), h("span", {}, "Gelen iletileri başka adrese yönlendir")), h("label", {}, "Adresler (en fazla 3)", to), h("label", {class: "sw"}, ke, h("i"), h("span", {}, "Bir kopyası bu kutuda kalsın"))))];
  },
  async move() { const {job} = await api("/api/move"); return moveBox(job); },
  async filters() {
    const R = await getRules(), rows = R.filters.map(f => ({...f})), box = h("div");
    const FL = {from: "Gönderen", to: "Alıcı", subject: "Konu"}, OP = {contains: "içeriyorsa", is: "tam olarak"}, AC = {move: "Klasöre taşı", read: "Okundu yap", flag: "Bayrakla", delete: "Çöpe at"}, FO = Object.fromEntries(S.folders.filter(x => !x.noselect).map(x => [x.name, fpath(x)]));
    if (V.newFilter) { rows.push(V.newFilter); V.newFilter = null; touch(); }
    const bind = (r, k, o) => { if (k === "folder" && r.folder && !o[r.folder]) o = {...o, [r.folder]: r.folder}; if (!r[k]) r[k] = Object.keys(o)[0]; return pickSel(r[k], Object.entries(o), {"aria-label": k, onchange: e => { r[k] = e.target.value; draw(); }}); };
    const draw = () => box.replaceChildren(rows.length ? h("div", {class: "tbl"}, h("table", {class: "ft"}, h("thead", {}, h("tr", {}, ["Sıra", "Etkin", "Alan", "Koşul", "Metin", "Eylem", "Klasör", ""].map(t => h("th", {}, t)))), h("tbody", {}, rows.map((r, i) => h("tr", {}, h("td", {}, ib("up", "Yukarı", () => { if (i) { rows.splice(i - 1, 0, ...rows.splice(i, 1)); touch(); draw(); } }, "ghost"), ib("dn", "Aşağı", () => { if (i < rows.length - 1) { rows.splice(i + 1, 0, ...rows.splice(i, 1)); touch(); draw(); } }, "ghost")), h("td", {}, h("input", {type: "checkbox", checked: r.on !== false, "aria-label": "Etkin", onchange: e => { r.on = e.target.checked; }})), h("td", {}, bind(r, "field", FL)), h("td", {}, bind(r, "op", OP)), h("td", {}, h("input", {value: r.value, placeholder: "metin", "aria-label": "Metin", oninput: e => { r.value = e.target.value; }})), h("td", {}, bind(r, "action", AC)), h("td", {}, r.action === "move" ? bind(r, "folder", {...FO}) : "—"), h("td", {}, ib("trash", "Sil", () => { rows.splice(i, 1); touch(); draw(); }, "dan"))))))) : blank("rules", "Filtre yok", "Gelen iletileri kendiliğinden klasöre taşımak, bayraklamak veya silmek için filtre ekle.")); draw();
    return [saveBar(() => putRules({filters: rows}), btn("plus", "Yeni filtre", () => { rows.push({field: "from", op: "contains", value: "", action: "move", folder: "", on: true}); touch(); draw(); })), h("div", {class: "scroll"}, box)];
  },
  async senders() {
    const R = await getRules(), a = h("textarea", {rows: 9}), b = h("textarea", {rows: 9}); a.value = R.trusted.join("\n"); b.value = R.blocked.join("\n");
    return [saveBar(() => putRules({trusted: a.value, blocked: b.value})), h("div", {class: "cols"}, card("Güvenilir göndericiler", h("p", {class: "small muted"}, "Her satıra bir adres veya @alanadi.com. Kimliği doğrulanmış (DMARC) iletilerinde görseller otomatik gösterilir."), a), card("Engellenen göndericiler", h("p", {class: "small muted"}, "Her satıra bir adres veya @alanadi.com. İletileri doğrudan Gereksiz klasörüne gider."), b))];
  },
  cats(s) {
    const i = Object.fromEntries(Object.keys(CATS).map(c => [c, h("input", {value: s.cats[c] || "", placeholder: CATS[c] + " kategori", maxLength: 40, "aria-label": CATS[c]})]));
    return [saveBar(async () => { await saveSettings({cats: Object.fromEntries(Object.entries(i).map(([c, e]) => [c, e.value]))}); toast("Kaydedildi"); }), h("div", {class: "cols"}, card("Kategoriler", h("p", {class: "small muted"}, "Renklere istediğin adı ver; iletileri İşaretle menüsünden kategorilere ayır."), Object.entries(i).map(([c, e]) => h("div", {class: "catrow"}, h("i", {class: "dot k-" + c}), e))))];
  },
  calendar(s) {
    const c = s.cal, hr = v => pickSel(v, Array.from({length: 25}, (_, i) => [i, pad(i) + ":00"])), a = hr(c.from), b = hr(c.to), re = pickSel(c.remind, RM), vi = pickSel(c.view, [["month", "Ay"], ["week", "Hafta"], ["day", "Gün"], ["agenda", "Gündem"]]); let we = c.weekend;
    return [saveBar(async () => { await saveSettings({cal: {view: vi.value, from: +a.value, to: +b.value, remind: +re.value, weekend: we}}); toast("Kaydedildi"); }), h("div", {class: "cols"}, card("Seçenekler", h("label", {}, "Varsayılan görünüm", vi), h("label", {}, "Varsayılan hatırlatma", re), sw(we, "Hafta sonlarını göster", e => { we = e.target.checked; })), card("İş saatleri", h("div", {class: "two"}, h("label", {}, "Başlangıç", a), h("label", {}, "Bitiş", b))))];
  },
};
function newFilter(m) { V.newFilter = {field: "from", op: "contains", value: m.from[0]?.email || "", action: "move", folder: "", on: true}; if (location.hash === "#settings/filters") settingsPage(); else location.hash = "#settings/filters"; }

/* ---- başka sunucudan posta taşıma: işi sunucu yürütür, bu sayfa yalnızca durumunu gösterir ---- */
const MV = {check: "Bağlanılıyor…", checking: "Bağlanılıyor, klasörler okunuyor…", wait: "Sırada", run: "Taşınıyor", done: "Taşıma tamamlandı", failed: "Taşıma durdu", stopped: "Taşıma durduruldu"};
function moveBox(job) {
  const box = h("div", {class: "scroll mv"}), num = n => n.toLocaleString("tr-TR"); let last = "", timer = 0;
  const send = guard(async d => { draw((await api("/api/move", d)).job); }), to = f => f.to.split("/").map((p, i) => i ? p : NAMES[{INBOX: "inbox", Sent: "sent", Drafts: "drafts", Junk: "junk", Trash: "trash", Archive: "archive"}[p]] || p).join(" / ");
  const form = j => {
    const lo = h("input", {value: j ? j.login : "", autocomplete: "off", placeholder: "ad@eskialanadi.com"}), pw = h("input", {type: "password", autocomplete: "off"}), ho = h("input", {value: j ? j.host : "", placeholder: "boşsa kendiliğinden bulunur", autocapitalize: "off"}),
      tl = pickSel(j ? j.tls : "ssl", [["ssl", "SSL/TLS (993)"], ["starttls", "STARTTLS (143)"]]); let loose = !!(j && j.loose);
    return h("form", {onsubmit: e => { e.preventDefault(); send({op: "connect", login: lo.value, password: pw.value, host: ho.value, tls: tl.value, loose}); }}, card("Eski posta kutun", h("p", {class: "muted"}, "Başka bir sunucudaki kutunun iletileri, klasör yapısı, tarihleri ve okundu / bayrak işaretleriyle bu kutuya kopyalanır. Eski kutudan hiçbir şey silinmez veya değişmez."),
      h("label", {}, "Kullanıcı adı (genellikle e-posta adresi)", lo), h("label", {}, "Şifre", pw), h("div", {class: "two"}, h("label", {}, "IMAP sunucusu", ho), h("label", {}, "Güvenlik", tl)),
      sw(loose, "Sertifikayı doğrulama (yalnızca güvendiğin eski sunucularda aç)", e => { loose = e.target.checked; }), h("p", {class: "small muted"}, "Gmail, Yandex, Yahoo ve iCloud normal şifre yerine uygulama şifresi ister. Şifre yalnızca taşıma bitene kadar sunucuda şifreli tutulur, sonra silinir."),
      h("button", {class: "btn pri"}, "Bağlan")));
  };
  const pickList = j => {
    const on = new Set(j.folders.map((f, i) => f.on ? i : -1).filter(i => i >= 0)), sum = h("p"), q = S.me.quota, cks = [];
    const say = () => { sum.textContent = `${on.size} klasör, ${num([...on].reduce((a, i) => a + j.folders[i].total, 0))} ileti seçili.` + (q && q.total ? ` Kutunda ${size(Math.max(0, q.total - q.used))} boş yer var.` : ""); };
    const all = h("input", {type: "checkbox", checked: on.size === j.folders.length, "aria-label": "Tümünü seç", onchange: e => { cks.forEach((c, i) => { c.checked = e.target.checked; e.target.checked ? on.add(i) : on.delete(i); }); say(); }});
    const out = card("Taşınacak klasörler", h("p", {class: "muted"}, `${j.login} · ${j.host}`), h("div", {class: "tbl"}, h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, all), ["Eski kutuda", "Burada", "İleti"].map(t => h("th", {}, t)))), h("tbody", {}, j.folders.map((f, i) => { const c = h("input", {type: "checkbox", checked: on.has(i), "aria-label": f.name, onchange: e => { e.target.checked ? on.add(i) : on.delete(i); say(); }}); cks.push(c);
      return h("tr", {}, h("td", {}, c), h("td", {}, f.name), h("td", {}, to(f), f.role === "all" ? h("small", {class: "muted"}, " (yalnızca başka klasörde olmayanlar)") : ["junk", "trash"].includes(f.role) ? h("small", {class: "muted"}, " (30 gün sonra kendiliğinden silinir)") : null), h("td", {}, num(f.total))); })))), sum,
      h("div", {class: "chips"}, btn("in", "Taşımayı başlat", () => send({op: "start", folders: [...on]}), "pri"), btn("", "Vazgeç", () => send({op: "clear"})))); say(); return out;
  };
  const result = j => {
    const fs = j.folders.filter(f => f.on), t = k => fs.reduce((a, f) => a + (f[k] || 0), 0), total = t("total"), did = t("copied") + t("same") + t("bad"), live = ["wait", "run"].includes(j.state), pc = total ? Math.min(100, Math.floor(100 * did / total)) : j.state === "done" ? 100 : 0;
    return card(MV[j.state] + (live ? ` (%${pc})` : ""), j.error ? h("div", {class: "note bad"}, j.error + (j.state === "wait" ? " Kendiliğinden yeniden denenecek." : "")) : null, h("p", {class: "muted"}, `${j.login} · ${j.host}`),
      fs.length ? [h("progress", {max: 100, value: pc, "aria-label": "İlerleme"}), h("p", {}, `${num(t("copied"))} ileti taşındı (${size(t("bytes"))})` + (t("same") ? `, ${num(t("same"))} ileti zaten vardı` : "") + (t("bad") ? `, ${num(t("bad"))} ileti taşınamadı` : "") + ` · toplam ${num(total)}`),
        h("div", {class: "tbl"}, h("table", {}, h("thead", {}, h("tr", {}, ["Klasör", "Durum", "İleti"].map(x => h("th", {}, x)))), h("tbody", {}, fs.map(f => h("tr", {}, h("td", {}, to(f)), h("td", {}, f.fin ? "Bitti" : f.now && live ? "Taşınıyor" : live ? "Bekliyor" : "Yarım kaldı"), h("td", {}, `${num(f.copied + f.same)} / ${num(f.total)}`))))))] : null,
      j.errors.length ? h("details", {}, h("summary", {}, `Taşınamayanlar (${j.errors.length}${j.errors.length === 100 ? "+" : ""})`), j.errors.map(e => h("p", {class: "small"}, h("b", {}, e.folder + (e.subject ? ": " + e.subject : "")), " ", e.why))) : null,
      h("div", {class: "chips"}, live ? [btn("x", "Durdur", guard(async () => { if (await sure("Taşıma durdurulsun mu? Taşınan iletiler burada kalır.", "Durdur")) await send({op: "stop"}); }), "dan"), h("span", {class: "muted small"}, "Sayfayı kapatabilirsin; taşıma sunucuda sürer.")] : null));
  };
  function draw(j) {
    const st = j ? j.state : "", wait = ["check", "checking"].includes(st), key = JSON.stringify(j);
    if (key !== last) {
      const keep = box.querySelector("details")?.open, top = box.scrollTop; last = key;
      box.replaceChildren(...(wait ? [card(MV[st], h("progress"), h("div", {class: "chips"}, btn("", "Vazgeç", () => send({op: "clear"}))))] : st === "ready" ? [pickList(j)] : ["wait", "run"].includes(st) ? [result(j)] : [j ? result(j) : null, form(j)].filter(Boolean)));
      if (keep) { const d = box.querySelector("details"); if (d) d.open = true; } box.scrollTop = top;
    }
    clearTimeout(timer); if (wait || ["wait", "run"].includes(st)) timer = setTimeout(poll1, wait ? 1000 : 2000);
  }
  let busy = false;
  async function poll1() {
    if (busy || !box.isConnected || !S.me) return;
    busy = true;
    try { const {job} = await api("/api/move"); busy = false; draw(job); if (job && ["done", "failed", "stopped"].includes(job.state)) { loadFolders().catch(() => {}); if (job.state === "done") toast("Posta taşıma tamamlandı"); } }
    catch { busy = false; timer = setTimeout(poll1, 5000); }
  }
  draw(job); return box;
}
