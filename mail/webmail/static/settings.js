"use strict";
/* Ayarlar: bölümler sol menüde, her bölümde kendi Kaydet düğmesi */
const SECT = {account: "Hesap", webmail: "Webmail", sigs: "İmzalar", auto: "Oto cevaplayıcı", forward: "Yönlendirme", filters: "İçerik filtreleme", senders: "Spam filtreleme", cats: "Kategoriler", calendar: "Takvim"};
const card = (t, ...k) => h("div", {class: "card"}, h("h2", {}, t), k);
const saveBar = fn => h("div", {class: "bar"}, btn("", "Kaydet", guard(fn), "pri"));
const getRules = async () => (await api("/api/rules")).rules;
const putRules = async d => { await api("/api/rules", {...await getRules(), ...d}); toast("Kaydedildi"); };
const settingsPage = guard(async () => {
  const k = location.hash.split("/")[1] || "account", key = SECT[k] ? k : "account";
  sideList(h("div", {class: "tree"}, Object.entries(SECT).map(([x, t]) => h("a", {href: "#settings/" + x, class: "d0" + (x === key ? " on" : ""), onclick: closeSide}, h("span", {}, t)))));
  const out = await SETS[key](S.me.settings); if (mod() === "settings") panes.replaceChildren(h("div", {class: "full"}, out));
});
const SETS = {
  account(s) {
    const name = h("input", {value: s.name, maxLength: 100}), pw = n => h("input", {type: "password", autocomplete: n, required: true}), a = pw("current-password"), b = pw("new-password"), c = pw("new-password"), m = S.me;
    return [saveBar(async () => { await saveSettings({name: name.value}); toast("Kaydedildi"); }), h("div", {class: "cols"}, card("Kullanıcı", h("label", {}, "Görünen ad", name), h("p", {}, h("span", {class: "muted"}, "Gönderebildiğin adresler: "), m.from.join(", ")), m.limit ? h("p", {}, h("span", {class: "muted"}, "Bugünkü gönderim: "), `${m.sent_today} / ${m.limit} alıcı`) : null),
      card("Parolayı değiştir", h("form", {onsubmit: guard(async e => { e.preventDefault(); if (b.value !== c.value) throw new Error("Yeni şifreler aynı değil."); await api("/api/password", {current: a.value, password: b.value}); a.value = b.value = c.value = ""; toast("Şifre değişti; öbür cihazlardaki oturumlar kapandı"); })}, h("label", {}, "Mevcut şifre", a), h("label", {}, "Yeni şifre (en az 10 karakter, harf ve rakam)", b), h("label", {}, "Yeni şifre (tekrar)", c), h("button", {class: "btn"}, "Şifreyi değiştir"))),
      card("Telefon ve e-posta programı", h("p", {}, "Gelen (IMAP): ", h("b", {}, location.hostname), ", port 993, SSL"), h("p", {}, "Giden (SMTP): ", h("b", {}, location.hostname), ", port 465, SSL"), h("p", {class: "muted small"}, "Kullanıcı adı e-posta adresinin tamamıdır.")))];
  },
  webmail(s) {
    const th = pickSel(s.theme, [["auto", "Cihaza göre"], ["light", "Açık"], ["dark", "Koyu"]]), pg = pickSel(s.page, [25, 50, 100].map(x => [x, x])), de = pickSel(s.delay, [[0, "Hemen gönder"], [5, "5 saniye"], [10, "10 saniye"], [30, "30 saniye"]]), v = {preview: s.preview, images: s.images, receipt: s.receipt, notify: s.notify}, t = (k, x, fn) => sw(v[k], x, e => { v[k] = e.target.checked; fn && fn(e); });
    return [saveBar(async () => { await saveSettings({theme: th.value, page: +pg.value, delay: +de.value, ...v}); S.list = null; toast("Kaydedildi"); }), h("div", {class: "cols"}, card("Görünüm", h("label", {}, "Tema", th), h("label", {}, "Sayfadaki ileti sayısı", pg), t("preview", "Önizleme bölmesini göster")),
      card("Okuma ve yazma", h("label", {}, "Gönderimi geciktir (bu sürede geri alınabilir)", de), t("receipt", "Varsayılan olarak okundu bilgisi iste"), t("images", "Uzak görselleri her zaman yükle (gönderen okuduğunu anlayabilir)")),
      card("Bildirimler", t("notify", "Yeni ileti ve hatırlatmalarda tarayıcı bildirimi göster", async e => { if (e.target.checked && (!("Notification" in window) || await Notification.requestPermission() !== "granted")) { e.target.checked = v.notify = false; toast("Tarayıcı bildirime izin vermedi.", true); } }), h("p", {class: "muted small"}, "Webmail açık bir sekmede dururken çalışır.")))];
  },
  sigs(s) {
    const list = s.sigs.map(x => ({...x})), box = h("div"), draw = () => box.replaceChildren(...list.map((x, i) => { const ed = h("div", {class: "sig", contentEditable: "true", role: "textbox", "aria-label": "İmza", oninput: () => { x.html = ed.innerHTML; }}); ed.innerHTML = x.html; return card(i ? "İmza" : "Varsayılan imza", h("label", {}, "Ad", h("input", {value: x.name, maxLength: 60, oninput: e => { x.name = e.target.value; }})), ed, h("div", {class: "chips"}, i ? btn("up", "Varsayılan yap", () => { list.unshift(...list.splice(i, 1)); draw(); }) : null, btn("trash", "Sil", () => { list.splice(i, 1); draw(); }, "dan"))); }), h("p", {}, btn("plus", "Yeni imza", () => { list.push({name: "İmza " + (list.length + 1), html: ""}); draw(); }))); draw();
    return [saveBar(async () => { await saveSettings({sigs: list}); toast("Kaydedildi"); await settingsPage(); }), h("div", {class: "cols"}, box)];
  },
  async auto() {
    const V = (await getRules()).vacation, on = h("input", {type: "checkbox", checked: V.on}), vs = h("input", {value: V.subject}), vt = h("textarea", {rows: 7}), a = h("input", {type: "date", value: V.from}), b = h("input", {type: "date", value: V.until}); vt.value = V.text;
    return [saveBar(() => putRules({vacation: {on: on.checked, subject: vs.value, text: vt.value, from: a.value, until: b.value}})), h("div", {class: "cols"}, card("Oto cevaplayıcı", h("label", {class: "sw"}, on, h("i"), h("span", {}, "Otomatik yanıtlayıcıyı etkinleştir")), h("label", {}, "Konu (boşsa otomatik)", vs), h("label", {}, "Yanıt metni", vt), h("div", {class: "two"}, h("label", {}, "Başlangıç", a), h("label", {}, "Bitiş", b)), h("p", {class: "small muted"}, "Aynı kişiye günde en fazla bir kez gönderilir.")))];
  },
  async forward() {
    const F = (await getRules()).forward, on = h("input", {type: "checkbox", checked: F.on}), ke = h("input", {type: "checkbox", checked: F.keep}), to = h("input", {value: F.to.join(", "), placeholder: "baska@adres.com"});
    return [saveBar(() => putRules({forward: {on: on.checked, to: to.value, keep: ke.checked}})), h("div", {class: "cols"}, card("Yönlendirme", h("label", {class: "sw"}, on, h("i"), h("span", {}, "Gelen iletileri başka adrese yönlendir")), h("label", {}, "Adresler (en fazla 3)", to), h("label", {class: "sw"}, ke, h("i"), h("span", {}, "Bir kopyası bu kutuda kalsın"))))];
  },
  async filters() {
    const R = await getRules(), rows = R.filters.map(f => ({...f})), box = h("div");
    const FL = {from: "Gönderen", to: "Alıcı", subject: "Konu"}, OP = {contains: "içeriyorsa", is: "tam olarak"}, AC = {move: "Klasöre taşı", read: "Okundu yap", flag: "Bayrakla", delete: "Çöpe at"}, FO = Object.fromEntries(S.folders.filter(x => !x.noselect).map(x => [x.name, x.role ? fname(x) : x.name]));
    if (V.newFilter) { rows.push(V.newFilter); V.newFilter = null; }
    const bind = (r, k, o) => { if (k === "folder" && r.folder && !o[r.folder]) o = {...o, [r.folder]: r.folder}; if (!r[k]) r[k] = Object.keys(o)[0]; return pickSel(r[k], Object.entries(o), {"aria-label": k, onchange: e => { r[k] = e.target.value; draw(); }}); };
    const draw = () => box.replaceChildren(rows.length ? h("div", {class: "tbl"}, h("table", {class: "ft"}, h("thead", {}, h("tr", {}, ["Sıra", "Etkin", "Alan", "Koşul", "Metin", "Eylem", "Klasör", ""].map(t => h("th", {}, t)))), h("tbody", {}, rows.map((r, i) => h("tr", {}, h("td", {}, ib("up", "Yukarı", () => { if (i) { rows.splice(i - 1, 0, ...rows.splice(i, 1)); draw(); } }, "ghost"), ib("dn", "Aşağı", () => { if (i < rows.length - 1) { rows.splice(i + 1, 0, ...rows.splice(i, 1)); draw(); } }, "ghost")), h("td", {}, h("input", {type: "checkbox", checked: r.on !== false, "aria-label": "Etkin", onchange: e => { r.on = e.target.checked; }})), h("td", {}, bind(r, "field", FL)), h("td", {}, bind(r, "op", OP)), h("td", {}, h("input", {value: r.value, placeholder: "metin", "aria-label": "Metin", oninput: e => { r.value = e.target.value; }})), h("td", {}, bind(r, "action", AC)), h("td", {}, r.action === "move" ? bind(r, "folder", {...FO}) : "—"), h("td", {}, ib("trash", "Sil", () => { rows.splice(i, 1); draw(); }, "dan"))))))) : blank("rules", "Filtre yok", "Gelen iletileri kendiliğinden klasöre taşımak, bayraklamak veya silmek için filtre ekle.")); draw();
    return [h("div", {class: "bar"}, btn("", "Kaydet", guard(() => putRules({filters: rows})), "pri"), btn("plus", "Yeni filtre", () => { rows.push({field: "from", op: "contains", value: "", action: "move", folder: "", on: true}); draw(); })), h("div", {class: "scroll"}, box)];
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
