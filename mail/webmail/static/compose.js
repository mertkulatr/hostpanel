"use strict";
/* İleti yazma penceresi: imza, taslak, ek, planlı gönderim, gönderimi geri alma */
const re = (p, s) => new RegExp("^\\s*" + p + "\\s*:", "i").test(s) ? s : p + ": " + s;
function fromFor(m) { const all = [...m.to, ...m.cc].map(a => a.email.toLowerCase()); return S.me.from.find(f => all.includes(f)) || S.me.user; }
function quoteBox(m, head) { const b = h("blockquote"); b.innerHTML = m.quote; return [h("p", {}, h("br")), h("p", {}, head), b]; }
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
    in_reply_to: refs.at(-1) || "", references: m.references, plain: !m.html ? m.text : null, body: [...b.childNodes], nosig: true, priority: m.priority, receipt: m.receipt});
});
const COLORS = ["#000000", "#666666", "#c0392b", "#d35400", "#b7950b", "#1e8449", "#1f6fb2", "#7d3c98"];
const EMOJI = "😀 😂 😊 😍 😉 😎 🤔 😢 😡 👍 👎 👏 🙏 💪 👋 ❤️ 🎉 🔥 ⭐ ✅ ❌ ⚠️ 📎 📅 📞 📧 💡 🚀 ☕ 🎂".split(" ");
const local = d => new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);

function compose(o) {
  if (S.me.support) return toast("Yönetici oturumunda ileti yazılamaz.", true);
  if (S.pending) return S.pending.flush().then(() => compose(o));
  if (S.comp && !S.comp.leave()) { sure("Açık bir ileti var ve son değişiklikler kaydedilmedi. Kapatılsın mı?", "Kapat").then(y => { if (y && S.comp) { S.comp.kill(); compose(o); } }); return; }
  app.classList.remove("open");
  const st = S.me.settings, files = [...(o.files || [])];
  let draft = o.draft || 0, dirty = false, busy = false, saving = null, plain = o.plain != null, timer = null, closed = false, prio = o.priority || "", receipt = o.receipt ?? st.receipt;
  const mark = () => { dirty = true; clearTimeout(timer); timer = setTimeout(() => save().catch(() => {}), 6000); };
  const inp = (v, n) => h("input", {value: v || "", oninput: mark, "aria-label": n, autocomplete: "off"});
  const to = inp(o.to, "Kime"), cc = inp(o.cc, "Bilgi"), bcc = inp(o.bcc, "Gizli"), subj = inp(o.subject, "Konu");
  const from = h("select", {"aria-label": "Kimden", onchange: mark}, S.me.from.map(f => h("option", {value: f}, f))); from.value = S.me.from.includes(o.from) ? o.from : S.me.user;
  const state = h("span", {class: "muted small"}), fl = h("div", {class: "files"}), flags = h("span", {class: "small hot"});
  const ed = h("div", {class: "ed", contentEditable: "true", role: "textbox", "aria-label": "İleti", "aria-multiline": "true", oninput: mark, onpaste: e => {
    if (e.clipboardData.files.length) { e.preventDefault(); add(e.clipboardData.files); return; }
    e.preventDefault(); document.execCommand("insertText", false, e.clipboardData.getData("text/plain"));
  }}), ta = h("textarea", {class: "ed", oninput: mark, "aria-label": "İleti", hidden: true});
  const sigBox = h("div", {class: "sigbox"});
  const setSig = s => { sigBox.replaceChildren(); if (s) { const x = h("div"); x.innerHTML = s.html; sigBox.append(h("div", {}, "-- "), x); } };
  if (!o.nosig) setSig(st.sigs[0]);
  ed.append(...(o.nosig ? [] : [h("p", {}, h("br")), sigBox]), ...(o.body || []));
  const cmd = (c, v) => () => { ed.focus(); document.execCommand("styleWithCSS", false, false); document.execCommand(c, false, v); mark(); };
  const keep = b => { b.addEventListener("mousedown", e => e.preventDefault()); return b; };
  let range = null;
  const hold = fn => () => { const s = getSelection(); range = s.rangeCount && ed.contains(s.anchorNode) ? s.getRangeAt(0).cloneRange() : null; return fn(); };
  const back = fn => () => { ed.focus(); if (range) { const s = getSelection(); s.removeAllRanges(); s.addRange(range); } fn(); };
  const T = (t, n, c, v, cls = "") => keep(h("button", {type: "button", class: "btn ghost " + cls, title: n, "aria-label": n, onclick: cmd(c, v)}, t));
  const grid = (at, kids) => { menu(at, []); const m = openMenu.el; m.classList.add("grid"); m.append(...kids); };
  const colorB = keep(btn("", "A", hold(() => grid(colorB, COLORS.map((c, i) => h("button", {type: "button", class: "swatch w" + i, "aria-label": "Renk " + (i + 1), onclick: () => { closeMenu(); back(cmd("foreColor", c))(); }})))), "ghost tcol", "Yazı rengi"));
  const emoB = keep(btn("", "☺", hold(() => grid(emoB, EMOJI.map(c => h("button", {type: "button", onclick: () => { closeMenu(); back(cmd("insertText", c))(); }}, c)))), "ghost", "Emoji"));
  const sizeB = keep(btn("", "Boyut", hold(() => menu(sizeB, [["2", "Küçük"], ["3", "Normal"], ["5", "Büyük"], ["6", "Çok büyük"]].map(([v, t]) => ({t, on: back(cmd("fontSize", v))})))), "ghost", "Yazı boyutu"));
  const link = keep(btn("", "Bağlantı", hold(async () => { const u = await ask("Bağlantı adresi", "https://"); if (u && /^(https?:|mailto:)/i.test(u)) back(cmd("createLink", u))(); }), "ghost"));
  const tools = h("div", {class: "tools"}, T("B", "Kalın", "bold", null, "tb1"), T("I", "Eğik", "italic", null, "tb2"), T("U", "Altı çizili", "underline", null, "tb3"), T("S", "Üstü çizili", "strikeThrough", null, "tb4"), sizeB, colorB, T("•", "Liste", "insertUnorderedList"), T("1.", "Numaralı liste", "insertOrderedList"), T("❝", "Alıntı", "formatBlock", "blockquote"), link, emoB, T("T×", "Biçimi temizle", "removeFormat"));
  function setPlain(p, keepText) {
    if (p && !keepText) ta.value = ed.innerText; if (!p && !keepText) { ed.textContent = ""; ta.value.split("\n").forEach(l => ed.append(h("div", {}, l || h("br")))); }
    plain = p; ed.hidden = tools.hidden = p; ta.hidden = !p;
  }
  if (plain) ta.value = o.plain;
  const drawFlags = () => { flags.textContent = [prio === "high" ? "Yüksek öncelik" : prio === "low" ? "Düşük öncelik" : "", receipt ? "Okundu bilgisi istenecek" : ""].filter(Boolean).join(" · "); };
  const drawFiles = () => fl.replaceChildren(...files.map(f => h("span", {class: "btn"}, icon("clip"), h("span", {}, f.name), h("small", {class: "muted"}, f.token ? size(f.size) : "yükleniyor…"), f.token ? ib("x", "Eki kaldır", () => { files.splice(files.indexOf(f), 1); drawFiles(); mark(); api("/api/upload/delete", {token: f.token}).catch(() => {}); }, "ghost") : null)));
  const add = guard(async list => {
    for (const x of [...list]) {
      if (files.reduce((a, f) => a + f.size, 0) + x.size > S.me.max_attach) throw new Error("Ekler toplamda en fazla 25 MB olabilir.");
      const f = {name: x.name || "ek", size: x.size}; files.push(f); drawFiles();
      try { const d = new FormData(); d.append("file", x, f.name); Object.assign(f, await api("/api/upload", undefined, d)); mark(); } catch (e) { files.splice(files.indexOf(f), 1); throw e; } finally { drawFiles(); }
    }
  });
  const data = () => ({from: from.value, to: to.value, cc: cc.value, bcc: bcc.value, subject: subj.value, plain, text: plain ? ta.value : "", html: plain ? "" : ed.innerHTML, priority: prio, receipt,
    attachments: files.filter(f => f.token).map(f => f.token), in_reply_to: o.in_reply_to, references: o.references, source: o.source, draft});
  async function save() {
    clearTimeout(timer); if (saving) await saving.catch(() => {});
    if (!dirty || busy || closed) return;
    dirty = false; state.textContent = "Kaydediliyor…";
    saving = api("/api/draft", data()).then(r => { draft = r.uid; state.textContent = "Taslak kaydedildi"; }, e => { dirty = true; state.textContent = "Taslak kaydedilemedi"; throw e; });
    try { await saving; } finally { saving = null; }
  }
  const kill = () => { closed = true; clearTimeout(timer); box.remove(); S.comp = null; };
  const close = () => { kill(); loadFolders().catch(() => {}); if (mod() === "mail" && roleOf(S.folder) === "drafts") load(true).catch(() => {}); };
  async function deliver(at) {
    try {
      if (saving) await saving.catch(() => {});
      const r = await api("/api/send", {...data(), ...(at ? {at} : {})}); toast(r.warning || (at ? `Planlandı: ${when(at, true)}` : "Gönderildi"), !!r.warning); busy = false; close();
      const me = await api("/api/me"); S.me = {...me}; if (mod() === "mail") { drawSide(); if (S.folder === "~planned") await plannedPage(); }
    } catch (e) { box.hidden = false; state.textContent = ""; dirty = true; throw e; } finally { busy = false; go.disabled = false; }
  }
  const send = guard(async at => {
    if (busy) return;
    if (files.some(f => !f.token)) return toast("Ekler hâlâ yükleniyor.", true);
    if (![to, cc, bcc].some(x => x.value.trim())) { to.focus(); return toast("En az bir alıcı yaz.", true); }
    if (!subj.value.trim() && !await sure("Konu boş. Yine de gönderilsin mi?", "Gönder", false)) return;
    if (/\b(ekte|ekteki|ekli|ilişikte)\b/i.test(plain ? ta.value : [...ed.childNodes].filter(n => n.nodeName !== "BLOCKQUOTE" && n !== sigBox).map(n => n.textContent).join(" ")) && !files.length && !await sure("Metinde ekten söz ediyorsun ama ek yok. Yine de gönderilsin mi?", "Gönder", false)) return;
    busy = true; go.disabled = true; clearTimeout(timer); state.textContent = "Gönderiliyor…"; dirty = true;
    if (at || !st.delay) return deliver(at);
    box.hidden = true;
    const end = Date.now() + st.delay * 1000, left = h("b", {"aria-hidden": "true"}, String(st.delay));  // ekran okuyucu her saniyeyi okumasın
    const beat = setInterval(() => { left.textContent = String(Math.max(1, Math.ceil((end - Date.now()) / 1000))); }, 200), stop = () => { clearTimeout(t); clearInterval(beat); };
    const run = async () => { stop(); left.remove(); note.querySelector("button").remove(); S.pending = null; try { return await guard(deliver)(); } finally { note.remove(); } }, t = setTimeout(run, st.delay * 1000);
    const note = toast(["Gönderiliyor… ", left], false, {t: "Geri al", keep: true, on: () => { stop(); S.pending = null; busy = false; go.disabled = false; state.textContent = ""; box.hidden = false; mark(); ed.focus(); }});
    S.pending = {flush: run};
  });
  const plan = () => {
    const d = zoned(), at = (days, hr) => { const x = new Date(d); x.setDate(x.getDate() + days); x.setHours(hr, 0, 0, 0); return x; }, i = h("input", {type: "datetime-local", required: true, value: local(at(1, 9)), min: local(new Date(+d + 120000)), "aria-label": "Gönderim zamanı"});
    const quick = [["Bugün 18:00", at(0, 18)], ["Yarın 09:00", at(1, 9)], ["Pazartesi 09:00", at(((8 - d.getDay()) % 7) || 7, 9)]].filter(x => x[1] - d > 120000);
    dialog("Gönderimi planla", [h("div", {class: "chips"}, quick.map(([t, v]) => btn("clock", t, () => { i.value = local(v); }))), h("label", {}, "Tarih ve saat", i), h("p", {class: "small muted"}, "Zamanı gelince sen çevrimiçi olmasan da gönderilir. Bunun için kutu şifren, ileti gidene kadar sunucuda şifrelenmiş olarak saklanır.")], [{t: "Vazgeç"}, {t: "Planla", main: true, on: () => { send(Math.floor(unzone(new Date(i.value)) / 1000)); }}], "sm");
  };
  const go = h("button", {type: "button", class: "btn pri", onclick: () => send()}, icon("sent"), h("span", {}, "Gönder"));
  const file = h("input", {type: "file", multiple: true, hidden: true, onchange: () => { add(file.files).then(() => { file.value = ""; }); }});
  const fld = (n, el, x) => h("div", {class: "fld"}, h("span", {}, n), el, x), fcc = fld("Bilgi", cc), fbcc = fld("Gizli", bcc); fcc.hidden = !o.cc; fbcc.hidden = !o.bcc;
  const box = h("section", {class: "comp", role: "dialog", "aria-label": "İleti yaz"}, h("header", {}, h("span", {}, o.title || "Yeni ileti"), ib("max", "Büyüt / küçült", () => box.classList.toggle("maxi"), "ghost wide"), ib("x", "Kapat (taslak kalır)", guard(async () => { await save(); close(); }), "ghost")),
    h("div", {class: "bar"}, split(go, () => [{t: "Şimdi gönder", ic: "sent", on: () => send()}, {t: "Gönderimi planla…", ic: "clock", on: plan}], "Gönderim seçenekleri"), btn("clip", "Ek", () => file.click(), "", "Dosya ekle"), file, btn("", "Kaydet", guard(async () => { dirty = true; await save(); }), "wide", "Taslağı kaydet"),
      mb("dots", "", () => [{t: "Yüksek öncelik", check: prio === "high", on: () => { prio = prio === "high" ? "" : "high"; drawFlags(); mark(); }}, {t: "Düşük öncelik", check: prio === "low", on: () => { prio = prio === "low" ? "" : "low"; drawFlags(); mark(); }}, {t: "Okundu bilgisi iste", check: receipt, on: () => { receipt = !receipt; drawFlags(); mark(); }}, {t: "Düz metin", check: plain, on: () => { setPlain(!plain); mark(); }}, ...(!plain && !o.nosig ? ["-", ...S.me.settings.sigs.map(s => ({t: "İmza: " + s.name, on: () => { setSig(s); mark(); }})), {t: "İmzasız", on: () => { setSig(null); mark(); }}] : [])], "Seçenekler"),
      flags, h("span", {class: "sp"}), ib("trash", "Taslağı sil", guard(async () => { if (!await sure("Bu ileti silinsin mi?", "Sil")) return; clearTimeout(timer); if (saving) await saving.catch(() => {}); if (draft) await api("/api/draft/delete", {uid: draft}); close(); }), "dan")),
    S.me.from.length > 1 ? fld("Kimden", from) : null, fld("Kime", to, btn("", "Bilgi/Gizli", () => { fcc.hidden = fbcc.hidden = false; cc.focus(); }, "ghost")), fcc, fbcc, fld("Konu", subj), tools, ed, ta, fl, h("footer", {class: "foot"}, state));
  for (const f of [to, cc, bcc]) suggest(f);
  for (const t of ["dragover", "dragleave", "drop"]) box.addEventListener(t, e => { e.preventDefault(); box.classList.toggle("drop", t === "dragover"); if (t === "drop" && e.dataTransfer.files.length) add(e.dataTransfer.files); });
  box.addEventListener("keydown", e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send(); if (e.key.toLowerCase() === "s" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); dirty = true; guard(save)(); } });
  S.comp = {leave: () => { if (dirty) return false; kill(); return true; }, kill, dirty: () => dirty || busy};
  setPlain(plain, true); drawFiles(); drawFlags(); app.append(box); (o.to ? ed : to).focus();
}
addEventListener("beforeunload", e => { if (S.comp && S.comp.dirty()) e.preventDefault(); });
function suggest(input) {
  const box = h("div", {class: "sug", hidden: true}); let n = 0, items = [], cur = 0; input.after(box);
  const last = () => input.value.split(/[,;]/).pop().trim();
  const use = c => { const p = input.value.split(/[,;]/); p.pop(); input.value = [...p.map(x => x.trim()), addr(c)].join(", ") + ", "; box.hidden = true; input.focus(); };
  const draw = () => { box.hidden = !items.length; box.replaceChildren(...items.map((c, i) => h("button", {type: "button", class: i === cur ? "on" : "", onmousedown: e => { e.preventDefault(); use(c); }}, avatar(c, "sm"), h("span", {}, full(c))))); };
  input.addEventListener("input", async () => { const q = last(), k = ++n; if (q.length < 2) { items = []; return draw(); } try { const r = await api("/api/contacts?limit=6&q=" + encodeURIComponent(q)); if (k === n) { items = r.contacts; cur = 0; draw(); } } catch { /* öneri şart değil */ } });
  input.addEventListener("keydown", e => { if (box.hidden) return; if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); cur = (cur + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length; draw(); } else if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); use(items[cur]); } else if (e.key === "Escape") { box.hidden = true; e.stopPropagation(); } });
  input.addEventListener("blur", () => { box.hidden = true; });
}
