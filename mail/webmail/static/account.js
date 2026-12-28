"use strict";
/* Hesap güvenliği: iki adımlı doğrulama, yedek adres, uygulama şifreleri, ilk giriş kurulumu, şifre sıfırlama, uyarı zili */

/* Güvenlik işlemi: girişten 15 dakika sonra sunucu şifreyi yeniden ister; yazılan şifre aynı akışta tekrar sorulmaz */
const askPw = why => new Promise(ok => { let r = null; const i = h("input", {type: "password", autocomplete: "current-password", required: true, "aria-label": "Kutu şifresi"}); dialog("Şifreni doğrula", [h("p", {class: "muted"}, why), i], [{t: "Vazgeç"}, {t: "Devam", main: true, on: () => { r = i.value; return !!r; }}], "sm").addEventListener("close", () => ok(r)); });
function secureOp(path = "/api/security") {
  let pw = "";
  return async d => {
    for (;;) {
      try { const r = await api(path, {...d, ...(pw ? {current: pw} : {})}); if (r.sec) { S.me.sec = r.sec; drawBell(); } return r; }
      catch (e) { if (!e.confirm) { if (e.message === "Şifre yanlış.") pw = ""; throw e; } pw = await askPw("Güvenliğin için kutu şifreni yeniden yaz."); if (!pw) throw Object.assign(new Error("Vazgeçildi."), {quiet: true}); }
    }
  };
}
const quietly = fn => async (...a) => { try { return await fn(...a); } catch (e) { if (!e.login && !e.quiet) toast(e.message, true); } };
const codeIn = (props = {}) => h("input", {class: "code", inputMode: "numeric", autocomplete: "one-time-code", required: true, maxLength: 12, placeholder: "000000", "aria-label": "Doğrulama kodu", ...props});
const busyForm = (fn, ...k) => { const f = h("form", {onsubmit: async e => { e.preventDefault(); const b = f.querySelector("button:not([type=button])"); b.disabled = true; await quietly(fn)(); b.disabled = false; }}, k); return f; };
function saveText(name, text) { const a = h("a", {href: URL.createObjectURL(new Blob([text], {type: "text/plain"})), download: name}); a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); }
const copyText = guard(async t => { await navigator.clipboard.writeText(t); toast("Kopyalandı"); });

/* ---- bölge saati ---- */
const myZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "Europe/Istanbul";
function zonePick(cur) {
  const all = new Set(Intl.supportedValuesOf ? Intl.supportedValuesOf("timeZone") : []); all.add(myZone()); if (cur) all.add(cur);
  const off = z => { try { return new Intl.DateTimeFormat("en", {timeZone: z, timeZoneName: "shortOffset"}).formatToParts().find(p => p.type === "timeZoneName").value; } catch { return ""; } };
  return pickSel(cur, [["", `Cihaza göre (${myZone()})`], ...[...all].sort().map(z => [z, `${z.replace(/_/g, " ")} (${off(z)})`])]);
}

/* ---- parçalar: kurulum ekranı ve ayarlar aynı akışları kullanır ---- */
function codesBox(codes, done) {
  const text = codes.join("\n");
  return [h("p", {}, h("b", {}, "Kurtarma kodların. "), "Telefonunu kaybedersen her biri bir kez giriş kodu yerine geçer. Bu kodlar bir daha gösterilmez; güvenli bir yerde sakla."), h("pre", {class: "codes"}, text),
    h("div", {class: "chips"}, btn("down", "İndir", () => saveText("kurtarma-kodlari.txt", `${S.me.user} kurtarma kodları\n\n${text}\n`)), btn("", "Kopyala", () => copyText(text)), btn("check", "Sakladım", done, "pri"))];
}
function twofaSetup(box, done) {
  const op = secureOp();
  const begin = quietly(async () => {
    const r = await op({op: "2fa_begin"}), c = codeIn({autofocus: true});
    box.replaceChildren(h("ol", {class: "steps"}, h("li", {}, "Telefonuna bir doğrulama uygulaması kur (Google Authenticator, Microsoft Authenticator, Aegis…)."), h("li", {}, "Uygulamada kodu okut ya da anahtarı elle yaz.")),
      h("div", {class: "qr"}, h("img", {src: r.qr, alt: "İki adımlı doğrulama karekodu"}), h("div", {}, h("small", {class: "muted"}, "Anahtar"), h("code", {}, r.secret.match(/.{1,4}/g).join(" ")), btn("", "Kopyala", () => copyText(r.secret)))),
      busyForm(async () => { const x = await op({op: "2fa_on", code: c.value}); toast("İki adımlı doğrulama açıldı"); box.replaceChildren(...codesBox(x.codes, done)); }, h("label", {}, "Uygulamadaki 6 haneli kod", c), h("button", {class: "btn pri"}, "Doğrula ve aç")));
    c.focus();
  });
  box.replaceChildren(h("p", {}, "Girişte şifrenin yanında telefonundaki uygulamanın ürettiği kod da istenir. Şifren çalınsa bile kutuna girilemez."),
    h("p", {class: "note"}, "Açınca telefon ve Outlook gibi programlar kutu şifrenle bağlanamaz; her biri için Ayarlar > Güvenlik bölümünden uygulama şifresi alırsın."), h("p", {}, btn("shield", "Kurulumu başlat", begin, "pri")));
}
function recoverySetup(box, done) {
  const op = secureOp(), a = h("input", {type: "email", required: true, placeholder: "baska@adres.com", autocomplete: "email", value: ""});
  box.replaceChildren(h("p", {}, "Şifreni unutursan sıfırlama bağlantısı bu adrese gönderilir. Başka bir yerdeki, senin eriştiğin bir adres yaz."),
    busyForm(async () => {
      await op({op: "rec_send", address: a.value}); const c = codeIn();
      box.replaceChildren(h("p", {}, h("b", {}, a.value), " adresine 6 haneli bir kod gönderildi. Gelmediyse gereksiz klasörüne de bak."),
        busyForm(async () => { await op({op: "rec_set", code: c.value}); toast("Yedek adres kaydedildi"); done(); }, h("label", {}, "Doğrulama kodu", c), h("div", {class: "chips"}, h("button", {class: "btn pri"}, "Doğrula"), btn("", "Adresi değiştir", () => recoverySetup(box, done)))));
      c.focus();
    }, h("label", {}, "Yedek e-posta adresi", a), h("button", {class: "btn pri"}, "Kod gönder")));
}

/* ---- Ayarlar > Güvenlik ---- */
function securityPage() {
  const out = h("div", {class: "cols"}), op = secureOp(), redo = () => out.replaceChildren(...draw());
  const draw = () => {
    const x = S.me.sec, two = h("div"), rec = h("div"), nag = sw(x.nag, "Eksik güvenlik ayarlarını ayda bir hatırlat", quietly(async e => { await op({op: "nag", on: e.target.checked}); }));
    if (!x.twofa) twofaSetup(two, redo); else two.replaceChildren(h("p", {class: "good"}, icon("check"), " Açık. Girişte doğrulama kodu isteniyor."), h("p", {class: x.codes < 3 ? "hot" : "muted"}, `Kullanılmamış kurtarma kodu: ${x.codes}`),
      h("div", {class: "chips"}, btn("refresh", "Yeni kurtarma kodları", quietly(async () => { if (!await sure("Eski kurtarma kodların geçersiz olacak.", "Yenile", false)) return; const r = await op({op: "codes"}); two.replaceChildren(...codesBox(r.codes, redo)); })),
        btn("x", "Kapat", () => { const p = h("input", {type: "password", autocomplete: "current-password", required: true}), c = codeIn(); dialog("İki adımlı doğrulamayı kapat", [h("p", {class: "muted"}, "Kutun yalnızca şifreyle korunacak ve uygulama şifrelerin silinecek."), h("label", {}, "Kutu şifren", p), h("label", {}, "Doğrulama ya da kurtarma kodu", c)], [{t: "Vazgeç"}, {t: "Kapat", main: true, cls: "dan", on: async () => { const r = await api("/api/security", {op: "2fa_off", current: p.value, code: c.value}); S.me.sec = r.sec; drawBell(); redo(); toast("İki adımlı doğrulama kapandı"); }}], "sm"); }, "dan")));
    if (x.recovery) rec.replaceChildren(h("p", {class: "good"}, icon("check"), " ", x.recovery), h("div", {class: "chips"}, btn("", "Değiştir", () => recoverySetup(rec, redo)), btn("trash", "Kaldır", quietly(async () => { if (await sure("Yedek adres kaldırılsın mı? Şifreni unutursan kendin sıfırlayamazsın.", "Kaldır")) { await op({op: "rec_del"}); redo(); } }), "dan"))); else recoverySetup(rec, redo);
    const add = () => { const n = h("input", {required: true, maxLength: 40, placeholder: "örn. Telefon, Outlook"}); dialog("Yeni uygulama şifresi", h("label", {}, "Hangi uygulama için?", n), [{t: "Vazgeç"}, {t: "Oluştur", main: true, on: quietly2(async () => { const r = await op({op: "app_add", name: n.value}); redo(); setTimeout(() => dialog("Uygulama şifresi hazır", [h("p", {}, `"${n.value}" programında kutu şifren yerine bunu yaz. Bir daha gösterilmez.`), h("pre", {class: "codes one"}, r.password)], [{t: "Kopyala", on: async () => { await copyText(r.password); return false; }}, {t: "Tamam", main: true}], "sm")); })}], "sm"); };
    return [card("İki adımlı doğrulama (2FA)", two), card("Yedek e-posta adresi", rec),
      x.twofa ? card("Uygulama şifreleri", h("p", {class: "muted"}, "Telefon ve masaüstü posta programları kod soramaz; her birine ayrı şifre ver. Cihazı kaybedersen yalnızca onunkini sil."),
        x.apps.map(a => h("div", {class: "approw"}, h("span", {}, h("b", {}, a.name), h("small", {class: "muted"}, " · " + when(a.created))), ib("trash", "Sil", quietly(async () => { if (await sure(`"${a.name}" şifresi silinsin mi? O program artık bağlanamaz.`, "Sil")) { await op({op: "app_del", id: a.id}); redo(); } }), "dan"))), h("p", {}, btn("plus", "Yeni uygulama şifresi", add))) : null,
      card("Hatırlatmalar", nag, h("p", {class: "small muted"}, "Gönderim sınırına yaklaşınca, kutun dolmaya başlayınca ve güvenlik ayarların değişince her zaman bildirim alırsın."))].filter(Boolean);
  };
  redo(); return out;
}
/* Pencere düğmesi için: vazgeçilen şifre sorusu hata göstermez, pencere açık kalır */
const quietly2 = fn => async () => { try { await fn(); } catch (e) { if (!e.quiet) throw e; return false; } };

/* ---- ilk giriş kurulumu ---- */
function wizard() {
  return new Promise(ok => {
    const box = h("div", {class: "wz"}), dots = h("div", {class: "dots", "aria-hidden": "true"}), head = h("h1"), tz = zonePick(S.me.settings.tz || myZone());
    const finish = guard(async () => { await api("/api/setup", {}); S.me.setup = false; ok(); });
    const steps = [["Bölge saatini seç", () => { box.replaceChildren(h("p", {}, "İleti tarihleri, takvim ve planlı gönderim bu saate göre çalışır."), busyForm(async () => { await saveSettings({tz: tz.value}); go(1); }, h("label", {}, "Bölge saati", tz), h("button", {class: "btn pri"}, "Kaydet ve devam et"))); }],
      ["Yedek e-posta adresi ekle", () => S.me.sec.recovery ? go(2) : recoverySetup(box, () => go(2))], ["İki adımlı doğrulamayı aç", () => S.me.sec.twofa ? go(3) : twofaSetup(box, () => go(3))],
      ["Kurulum tamam", () => { const x = S.me.sec; skip.hidden = all.hidden = true; box.replaceChildren(h("ul", {class: "sum"}, [["Yedek e-posta adresi", x.recovery], ["İki adımlı doğrulama", x.twofa]].map(([t, on]) => h("li", {class: on ? "good" : "muted"}, icon(on ? "check" : "clock"), ` ${t}: ${on ? "hazır" : "sonraya kaldı"}`))), h("p", {class: "muted"}, "Hepsini istediğin zaman Ayarlar > Güvenlik bölümünden ekleyip değiştirebilirsin."), btn("mail", "Posta kutuma git", finish, "pri")); }]];
    let at = 0; const skip = btn("", "Bu adımı atla", () => go(at + 1), "ghost"), all = btn("", "Tümünü atla", finish, "ghost");
    function go(i) { at = i; head.textContent = steps[i][0]; dots.replaceChildren(...steps.slice(0, 3).map((_, n) => h("i", {class: n < i ? "ok" : n === i ? "on" : ""}))); steps[i][1](); }
    root.replaceChildren(h("div", {class: "login"}, h("section", {class: "box wide2"}, h("p", {class: "muted small"}, "Hoş geldin, " + S.me.user), head, dots, box, h("footer", {}, skip, all)))); go(0);
  });
}

/* ---- şifremi unuttum ---- */
const outer = (title, ...k) => { root.replaceChildren(h("div", {class: "login"}, h("section", {class: "box"}, h("img", {src: "/static/icon.svg", alt: ""}), h("h1", {}, title), k))); root.querySelector("input")?.focus(); };
function forgotPage(mail = "") {
  const u = h("input", {type: "email", autocomplete: "username", required: true, value: mail}), back = btn("back", "Girişe dön", () => login(), "ghost");
  outer("Şifremi unuttum", h("p", {class: "muted"}, "Kutuna daha önce yedek adres eklediysen oraya sıfırlama bağlantısı göndeririz."), busyForm(async () => {
    await api("/forgot", {user: u.value}); outer("Yedek adresini kontrol et", h("p", {}, "Bu kutunun yedek adresi varsa sıfırlama bağlantısı oraya gönderildi. Bağlantı 30 dakika geçerli; gelmediyse gereksiz klasörüne de bak."), h("p", {class: "muted"}, "Yedek adres eklenmemişse yeni şifreyi ancak e-posta yöneticin verebilir."), btn("back", "Girişe dön", () => login(), "ghost"));
  }, h("label", {}, "E-posta adresin", u), h("div", {class: "ends"}, back, h("button", {class: "btn pri"}, "Bağlantı gönder"))));
}
function resetPage(token) {
  history.replaceState(null, "", "/"); // bağlantı adres çubuğunda ve geçmişte kalmasın
  const a = h("input", {type: "password", autocomplete: "new-password", required: true, minLength: 10}), b = h("input", {type: "password", autocomplete: "new-password", required: true});
  outer("Yeni şifre belirle", busyForm(async () => {
    if (a.value !== b.value) throw new Error("Şifreler aynı değil."); await api("/reset", {token, password: a.value}); login("", "Şifren değişti. Yeni şifrenle giriş yap.");
  }, h("label", {}, "Yeni şifre (en az 10 karakter, harf ve rakam)", a), h("label", {}, "Yeni şifre (tekrar)", b), h("div", {class: "ends"}, btn("back", "Vazgeç", () => login(), "ghost"), h("button", {class: "btn pri"}, "Şifreyi değiştir"))));
}

/* ---- uyarı zili ---- */
function alerts() {
  const m = S.me, q = m.quota, out = [], qp = q && q.total ? Math.floor(100 * q.used / q.total) : 0, sp = m.limit ? Math.floor(100 * m.sent_today / m.limit) : 0;
  if (qp >= 75) out.push({t: qp >= 100 ? "Kutun doldu, yeni ileti gelmiyor" : `Kutunun %${qp} kadarı dolu`, ic: "archive", k: "q" + [75, 90, 95, 100].filter(x => qp >= x).pop(), on: () => { location.hash = "#/Trash"; }});
  if (sp >= 75) out.push({t: sp >= 100 ? "Günlük gönderim sınırına ulaştın" : `Günlük gönderim sınırının %${sp} kadarı kullanıldı`, ic: "sent", k: "s" + [75, 90, 100].filter(x => sp >= x).pop(), on: () => { location.hash = "#settings/account"; }});
  const sec = () => { if (location.hash === "#settings/security") settingsPage(); else location.hash = "#settings/security"; };
  if (m.sec.nag && !m.sec.twofa) out.push({t: "İki adımlı doğrulama kapalı", ic: "shield", k: "2", on: sec});
  if (m.sec.nag && !m.sec.recovery) out.push({t: "Yedek e-posta adresi eklenmemiş", ic: "users", k: "r", on: sec});
  if (m.sec.twofa && m.sec.codes < 3) out.push({t: "Kurtarma kodların bitmek üzere", ic: "keys", k: "c", on: sec});
  return out;
}
let bell = null;
function drawBell() {
  if (!bell || !S.me) return;
  const n = alerts().length; bell.hidden = !n; bell.querySelector("b").textContent = n; bell.title = `${n} uyarı`; bell.setAttribute("aria-label", bell.title);
}
const makeBell = () => { bell = h("button", {type: "button", class: "btn sq tb bell", "aria-haspopup": "menu", onclick: () => menu(bell, alerts())}, icon("bell"), h("b")); drawBell(); return bell; };
/* Sınırlar sayfa açıkken de izlenir; yeni eşik aşılınca bir kez haber verilir */
let meAt = Date.now();
async function refreshMe() {
  if (Date.now() - meAt < 240000) return;
  meAt = Date.now(); const old = new Set(alerts().map(a => a.k)), m = await api("/api/me"); Object.assign(S.me, {quota: m.quota, sent_today: m.sent_today, limit: m.limit, sec: m.sec}); drawBell();
  for (const a of alerts()) if (!old.has(a.k) && /^[qs]/.test(a.k)) notify(a.t);
}
