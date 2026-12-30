(function () {
  "use strict";
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  // Onay isteyen formlar ve düğmeler
  document.addEventListener("submit", (e) => {
    const f = e.target;
    const btn = e.submitter;
    const msg = (btn && btn.dataset.confirm) || f.dataset.confirm;
    if (msg && !confirm(msg)) { e.preventDefault(); return; }
    if (btn && !f.dataset.noLock) setTimeout(() => { btn.disabled = true; }, 0);
  }, true);

  // Mobil menü
  $$("[data-open-side]").forEach((b) => b.addEventListener("click", () => document.body.classList.add("side-open")));
  $$("[data-close-side]").forEach((b) => b.addEventListener("click", () => document.body.classList.remove("side-open")));

  // Açılır pencereler (details.pop): ortada sabit pencere; başlık + kapat düğmesi, Esc ile kapanır,
  // aynı anda tek pencere açık kalır.
  $$("details.pop").forEach((d) => {
    const body = $(".pop-body", d), sum = $("summary", d);
    if (!body || !sum) return;
    if (!$(".pop-h", body)) {
      const h = document.createElement("div"); h.className = "pop-h";
      const b = document.createElement("b");
      b.textContent = d.dataset.title || sum.getAttribute("title") || sum.textContent.trim() || "İşlem";
      const x = document.createElement("button"); x.type = "button"; x.className = "pop-x";
      x.setAttribute("aria-label", "Kapat"); x.textContent = "×";
      x.addEventListener("click", () => d.removeAttribute("open"));
      h.append(b, x); body.prepend(h);
    }
    body.setAttribute("role", "dialog");
    d.addEventListener("toggle", () => {
      if (!d.open) return;
      $$("details.pop[open]").forEach((o) => { if (o !== d) o.removeAttribute("open"); });
      const f = $("input:not([type=hidden]):not([type=checkbox]),select,textarea", body);
      if (f) setTimeout(() => f.focus(), 30);
    });
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { $$("details.pop[open]").forEach((d) => d.removeAttribute("open")); document.body.classList.remove("side-open"); }
  });
  document.addEventListener("click", (e) => {
    $$("details.pop[open]").forEach((d) => { if (!d.contains(e.target)) d.removeAttribute("open"); });
  });

  // Panoya kopyala
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-copy]");
    if (!b) return;
    const text = b.dataset.copy;
    const done = () => { b.classList.add("copied"); b.title = "Kopyalandı"; setTimeout(() => b.classList.remove("copied"), 1200); };
    if (navigator.clipboard) navigator.clipboard.writeText(text).then(done);
    else { const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select(); document.execCommand("copy"); t.remove(); done(); }
  });

  // Şifre üret
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-genpw]");
    if (!b) return;
    const input = b.parentElement.querySelector("[data-pw]");
    const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789";
    const arr = new Uint32Array(20); crypto.getRandomValues(arr);
    input.value = Array.from(arr, (n) => chars[n % chars.length]).join("");
    input.type = "text";
  });

  // Tablo filtresi
  $$("[data-filter]").forEach((inp) => {
    const table = $(inp.dataset.filter);
    if (!table) return;
    inp.addEventListener("input", () => {
      const q = inp.value.toLowerCase();
      $$("tbody tr", table).forEach((tr) => { tr.hidden = q && !tr.textContent.toLowerCase().includes(q); });
    });
  });

  // Sekmeler (sayfa içi)
  $$("[data-tabs]").forEach((nav) => {
    const show = (id) => {
      $$("a", nav).forEach((a) => a.classList.toggle("active", a.getAttribute("href") === id));
      $$(".tab-panel").forEach((p) => { p.hidden = "#" + p.id !== id; });
    };
    $$("a", nav).forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); show(a.getAttribute("href")); history.replaceState(null, "", a.getAttribute("href")); }));
    if (location.hash && $(location.hash)) show(location.hash);
  });

  // Cron ön ayarı
  $$("[data-cron-preset]").forEach((sel) => {
    const custom = $("[data-cron-custom]");
    const upd = () => { custom.hidden = sel.value !== "custom"; };
    sel.addEventListener("change", upd); upd();
  });

  // Log sonuna kaydır
  $$("[data-scroll-end]").forEach((p) => { p.scrollTop = p.scrollHeight; });

  // Editör: Tab girintisi, Ctrl+S, imleç konumu
  $$("textarea[data-tab]").forEach((ta) => {
    ta.addEventListener("keydown", (e) => {
      if (e.key === "Tab" && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        const s = ta.selectionStart, en = ta.selectionEnd;
        ta.setRangeText("    ", s, en, "end");
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        const f = ta.form; if (f) f.requestSubmit ? f.requestSubmit() : f.submit();
      }
    });
    const pos = $("[data-pos]");
    if (pos) {
      const upd = () => {
        const before = ta.value.slice(0, ta.selectionStart).split("\n");
        pos.textContent = "Satır " + before.length + ", Sütun " + (before[before.length - 1].length + 1);
      };
      ["keyup", "click", "input"].forEach((ev) => ta.addEventListener(ev, upd));
    }
    let dirty = false;
    ta.addEventListener("input", () => { dirty = true; });
    if (ta.form) ta.form.addEventListener("submit", () => { dirty = false; });
    window.addEventListener("beforeunload", (e) => { if (dirty) { e.preventDefault(); e.returnValue = ""; } });
  });

  // Dosya seçimi (toplu işlemler)
  const selall = $("[data-selall]");
  const bar = $("[data-bulkbar]");
  const updSel = () => {
    const n = $$("[data-sel]:checked").length;
    if (bar) {
      bar.classList.toggle("idle", n === 0);
      $("[data-selcount]", bar).textContent = n ? n + " seçili" : "Seçim yok";
      $$("button,input", bar).forEach((el) => { el.disabled = n === 0; });
    }
  };
  if (selall) selall.addEventListener("change", () => { $$("[data-sel]").forEach((c) => { c.checked = selall.checked; }); updSel(); });
  $$("[data-sel]").forEach((c) => c.addEventListener("change", updSel));
  if (bar) updSel();

  // Aktarım listelerinde tablodaki alınabilir satırların tümünü seç / bırak
  $$("[data-pick-all]").forEach((all) => {
    const boxes = $$("tbody input[type=checkbox]:not(:disabled)", all.closest("table"));
    const upd = () => { const n = boxes.filter((b) => b.checked).length; all.checked = n > 0 && n === boxes.length; all.indeterminate = n > 0 && n < boxes.length; };
    all.disabled = !boxes.length;
    all.addEventListener("change", () => { boxes.forEach((b) => { b.checked = all.checked; }); });
    boxes.forEach((b) => b.addEventListener("change", upd));
    upd();
  });

  // Yükleme: ilerleme çubuğu + sürükle bırak
  const up = $("[data-upload]");
  if (up) {
    const input = $("input[type=file]", up);
    const prog = $(".up-prog", up), msg = $(".up-msg", up);
    const send = (files) => {
      if (!files.length) return;
      const fd = new FormData(up);
      fd.delete("files");
      Array.from(files).forEach((f) => fd.append("files", f, f.name));
      const xhr = new XMLHttpRequest();
      xhr.open("POST", up.action);
      xhr.setRequestHeader("X-Requested-With", "fetch");
      prog.hidden = false; prog.value = 0;
      msg.textContent = files.length + " dosya yükleniyor...";
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) prog.value = Math.round(100 * e.loaded / e.total); };
      xhr.onload = () => {
        let r = null; try { r = JSON.parse(xhr.responseText); } catch (_) { }
        const path = (new FormData(up)).get("path") || "";
        const q = new URLSearchParams({ path: path });
        if (r && r.done && r.done.length) q.set("ok", r.done.length + " dosya yüklendi");
        if (r && r.errors && r.errors.length) q.set("err", r.errors.join("; ").slice(0, 380));
        if (!r) q.set("err", "Yükleme başarısız (HTTP " + xhr.status + ")");
        location.href = location.pathname + "?" + q.toString();
      };
      xhr.onerror = () => { msg.textContent = "Bağlantı hatası"; prog.hidden = true; };
      xhr.send(fd);
    };
    input.addEventListener("change", () => send(input.files));
    const dz = $("[data-dropzone]");
    let depth = 0;
    document.addEventListener("dragenter", (e) => { if (e.dataTransfer && Array.from(e.dataTransfer.types).includes("Files")) { depth++; dz.hidden = false; } });
    document.addEventListener("dragleave", () => { depth = Math.max(0, depth - 1); if (!depth) dz.hidden = true; });
    document.addEventListener("dragover", (e) => { e.preventDefault(); });
    document.addEventListener("drop", (e) => { e.preventDefault(); depth = 0; dz.hidden = true; if (e.dataTransfer.files.length) send(e.dataTransfer.files); });
  }

  // Arka plan işi takibi
  const job = $("[data-job]");
  if (job && job.dataset.status === "running") {
    const log = $("[data-job-log]", job), st = $("[data-job-state]", job);
    const tick = () => {
      fetch("/jobs/" + job.dataset.job + ".json", { credentials: "same-origin" })
        .then((r) => r.json()).then((j) => {
          log.textContent = (j.log || []).join("\n");
          log.scrollTop = log.scrollHeight;
          if (j.status !== "running") { location.reload(); return; }
          setTimeout(tick, 1500);
        }).catch(() => setTimeout(tick, 4000));
    };
    setTimeout(tick, 1000);
    if (st) st.setAttribute("aria-live", "polite");
  }

  // Canlı istatistikler (genel bakış)
  const live = $("[data-live]");
  if (live) {
    const set = (k, v) => { const el = $('[data-k="' + k + '"]', live); if (el) { if (el.tagName === "PROGRESS") el.value = v; else el.textContent = v; } };
    setInterval(() => {
      if (document.hidden) return;
      fetch(live.dataset.live, { credentials: "same-origin" }).then((r) => r.json()).then((s) => {
        if (s.error) return;
        set("cpu", s.cpu); set("cpu-bar", s.cpu); set("load", s.load[0].toFixed(2));
        const mem = Math.round(100 * (s.mem_total - s.mem_avail) / s.mem_total);
        set("mem", mem); set("mem-bar", mem);
      }).catch(() => { });
    }, 5000);
  }

  // Seçince hemen gönderilen formlar (tema seçici); temayı anında önizle
  $$("form[data-autosubmit]").forEach((f) => {
    f.addEventListener("change", (e) => {
      if (e.target.name === "theme") document.documentElement.dataset.theme = e.target.value;
      if (f.requestSubmit) f.requestSubmit(); else f.submit();
    });
  });

  // Uzak yedek: hedef türüne göre alanları göster
  const rtypes = $$("[data-remote-type]");
  if (rtypes.length) {
    const upd = () => {
      const cur = (rtypes.find((r) => r.checked) || rtypes[0]).value;
      $$("[data-remote-for]").forEach((el) => { el.hidden = el.dataset.remoteFor !== cur; });
    };
    rtypes.forEach((r) => r.addEventListener("change", upd)); upd();
  }

  // Bildirimler: gönderen türüne göre alanları göster
  $$("[data-sender]").forEach((box) => {
    const m = $("[data-sender-mode]", box);
    m.addEventListener("change", () => $$("[data-sender-for]", box).forEach((el) => { el.hidden = el.dataset.senderFor !== m.value; }));
  });

  // Panel güncellemesi: kaydı canlı izle, bitince sayfayı yenile
  const ul = $("[data-update-log]");
  if (ul) {
    const pre = $("[data-update-pre]", ul), state = $("[data-update-state]", ul);
    let wasRunning = ul.dataset.running === "1", misses = 0;
    const tick = () => {
      fetch("/settings/update/log.json", { credentials: "same-origin" }).then((r) => {
        if (r.redirected || r.url.indexOf("/login") >= 0) { location.reload(); return null; }
        return r.json();
      }).then((d) => {
        if (!d) return;
        if (d.error) { misses++; state.innerHTML = '<span class="badge info"><span class="spin"></span> panel yeniden başlıyor</span>'; setTimeout(tick, 2000); return; }
        misses = 0;
        pre.textContent = d.log.length ? d.log.join("\n") : "Henüz güncelleme yapılmadı.";
        pre.scrollTop = pre.scrollHeight;
        if (d.running) {
          wasRunning = true;
          state.innerHTML = '<span class="badge info"><span class="spin"></span> çalışıyor</span>';
          setTimeout(tick, 2000);
        } else if (d.exit !== null && d.exit !== undefined) {
          state.innerHTML = d.exit === 0 ? '<span class="badge ok">tamamlandı · ' + d.version + "</span>" : '<span class="badge danger">başarısız (önceki sürüm korundu)</span>';
          $("[data-update-done]", ul).hidden = false;
          if (wasRunning) setTimeout(() => { location.href = "/settings/update"; }, 2500);
        } else if (wasRunning) {
          setTimeout(tick, 2000);
        } else { state.textContent = ""; }
      }).catch(() => { misses++; if (wasRunning && misses < 120) setTimeout(tick, 2000); });
    };
    tick();
  }
})();

// Mobilde tablolar kart görünümüne geçer: her hücreye sütun başlığı etiket olarak eklenir.
(function () {
  document.querySelectorAll("table.table").forEach(function (t) {
    if (t.classList.contains("fm-table") || t.classList.contains("no-stack")) return;
    var heads = Array.prototype.map.call(t.querySelectorAll("thead th"), function (th) { return th.textContent.trim(); });
    if (!heads.length) return;
    t.classList.add("stack");
    t.querySelectorAll("tbody tr").forEach(function (tr) {
      Array.prototype.forEach.call(tr.children, function (td, i) {
        if (!td.hasAttribute("data-label")) td.setAttribute("data-label", heads[i] || "");
      });
    });
  });
})();

// Güvenlik anahtarı (FIDO2 / Windows Hello): ekleme ve giriş
(function () {
  "use strict";
  const add = document.querySelector("form[data-key-add]");
  const login = document.querySelector("form[data-key-login]");
  if (!add && !login) return;
  const dec = (s) => Uint8Array.from(atob(s.replace(/-/g, "+").replace(/_/g, "/")), (c) => c.charCodeAt(0));
  const enc = (b) => btoa(Array.from(new Uint8Array(b), (x) => String.fromCharCode(x)).join(""))
    .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const ids = (l) => (l || []).map((c) => Object.assign({}, c, { id: dec(c.id) }));
  const reason = (e) => ({
    NotAllowedError: "İşlem iptal edildi ya da süre doldu. Tekrar dene.",
    InvalidStateError: "Bu anahtar zaten kayıtlı.",
    SecurityError: "Bu adreste güvenlik anahtarı kullanılamaz; paneli kendi alan adıyla aç.",
  })[e.name] || e.message || "Anahtar kullanılamadı.";
  const run = (form, msg, work) => form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = form.querySelector("button");
    if (btn.disabled) return;
    if (!window.PublicKeyCredential) { msg.textContent = "Bu tarayıcı güvenlik anahtarını desteklemiyor."; return; }
    btn.disabled = true;
    msg.textContent = "Anahtar bekleniyor…";
    try {
      const c = await work();
      const r = { clientDataJSON: enc(c.response.clientDataJSON) };
      ["attestationObject", "authenticatorData", "signature", "userHandle"].forEach((k) => {
        if (c.response[k]) r[k] = enc(c.response[k]);
      });
      form.elements.credential.value = JSON.stringify({ id: c.id, rawId: enc(c.rawId), type: c.type, response: r, clientExtensionResults: {} });
      if (form.elements.current) form.elements.current.disabled = true;  // şifre ilk adımda doğrulandı
      form.submit();
    } catch (err) { msg.textContent = reason(err); btn.disabled = false; }
  });
  if (login) {
    run(login, login.querySelector("[data-key-msg]"), () => {
      const o = JSON.parse(login.dataset.options);
      return navigator.credentials.get({ publicKey: Object.assign({}, o, { challenge: dec(o.challenge), allowCredentials: ids(o.allowCredentials) }) });
    });
  }
  if (add) {
    run(add, add.parentNode.querySelector("[data-key-msg]"), async () => {
      const res = await fetch("/account/keys/start", { method: "POST", body: new FormData(add), headers: { "X-Requested-With": "fetch" } });
      const d = await res.json().catch(() => ({}));
      if (!d.options) throw new Error(d.error || (d.errors || [])[0] || "Oturum kapanmış olabilir. Sayfayı yenile.");
      const o = d.options;
      return navigator.credentials.create({ publicKey: Object.assign({}, o, {
        challenge: dec(o.challenge), user: Object.assign({}, o.user, { id: dec(o.user.id) }), excludeCredentials: ids(o.excludeCredentials),
      }) });
    });
  }
})();

// Şifre sıfırlama: anahtar adresin # kısmından alınır, adres çubuğunda ve geçmişte kalmaz
(function () {
  const f = document.querySelector("form[data-reset]");
  if (!f) return;
  const t = location.hash.slice(1);
  if (t) { f.elements.token.value = t; history.replaceState(null, "", location.pathname); }
})();

// Hızlı arama: Ctrl+K ya da üstteki düğme. Liste ilk açılışta bir kez alınır, süzme tarayıcıda yapılır.
(function () {
  "use strict";
  const btn = document.querySelector("[data-find]");
  if (!btn || !window.HTMLDialogElement) return;
  const icons = (document.querySelector(".side use") || { getAttribute: () => "/static/icons.svg#" }).getAttribute("href").split("#")[0];
  const low = (s) => s.toLocaleLowerCase("tr").normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/ı/g, "i");
  let d, inp, ul, none, data, cur = 0;
  const el = (n, a, ...c) => { const e = document.createElement(n); Object.entries(a).forEach(([k, v]) => e.setAttribute(k, v)); e.append(...c); return e; };
  const row = (x, i, sub) => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    svg.setAttribute("class", "i"); svg.setAttribute("aria-hidden", "true"); use.setAttribute("href", icons + "#" + x.i); svg.append(use);
    const t = el("span", {}); t.textContent = x.t;
    const g = el("small", {}); g.textContent = x.g || "";
    return el("li", { role: "option", id: "bul" + i, class: sub ? "sub" : "" }, el("a", { href: x.u, tabindex: "-1" }, svg, t, g));
  };
  const mark = (n) => {
    const l = ul.children; if (!l.length) { inp.removeAttribute("aria-activedescendant"); return; }
    cur = (n + l.length) % l.length;
    Array.from(l).forEach((x, i) => x.setAttribute("aria-selected", i === cur));
    l[cur].scrollIntoView({ block: "nearest" }); inp.setAttribute("aria-activedescendant", l[cur].id);
  };
  const draw = () => {
    const w = low(inp.value).split(/\s+/).filter(Boolean), out = [];
    (data || []).forEach((x) => {
      const name = low(x.t), hay = name + " " + low(x.k || "") + " " + low(x.g || "");
      if (w.every((q) => hay.includes(q))) {
        out.push([w.length && name.startsWith(w[0]) ? 0 : w.length && name.includes(w[0]) ? 1 : 2, x]);
      }
      // "ornek yedek": sitenin bölümüne doğrudan git
      (x.sub || []).forEach((s) => { const h2 = name + " " + low(s.t); if (w.length > 1 && w.every((q) => h2.includes(q)) && w.some((q) => low(s.t).includes(q))) out.push([0, { ...s, t: x.t + " · " + s.t, g: "Site" }]); });
    });
    out.sort((a, b) => a[0] - b[0]);
    const list = [];
    out.slice(0, 40).forEach(([, x]) => { list.push([x]); });
    if (w.length && list.length && list.length <= 3 && list[0][0].sub) list.splice(1, 0, ...list[0][0].sub.map((s) => [s, true]));
    ul.replaceChildren(...list.map(([x, sub], i) => row(x, i, sub)));
    none.hidden = !!list.length; none.textContent = data ? "Sonuç yok" : "Yükleniyor…";
    mark(0);
  };
  const open = () => {
    if (!d) {
      inp = el("input", { type: "search", placeholder: "Site, e-posta, müşteri veya sayfa ara", "aria-label": "Hızlı arama", role: "combobox", "aria-expanded": "true", "aria-controls": "bul", autocomplete: "off", autocapitalize: "none", spellcheck: "false" });
      ul = el("ul", { id: "bul", role: "listbox", "aria-label": "Sonuçlar" }); none = el("p", { role: "status" });
      d = el("dialog", { class: "find", "aria-label": "Hızlı arama" }, inp, ul, none);
      document.body.append(d);
      inp.addEventListener("input", draw);
      inp.addEventListener("keydown", (e) => {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); mark(cur + (e.key === "ArrowDown" ? 1 : -1)); }
        if (e.key === "Enter") { e.preventDefault(); const a = ul.children[cur] && ul.children[cur].querySelector("a"); if (a) a.click(); }
      });
      d.addEventListener("click", (e) => { if (e.target === d || e.target.closest("a")) d.close(); });
    }
    if (d.open) return;
    document.body.classList.remove("side-open");
    inp.value = ""; d.showModal(); draw(); inp.focus();
    if (!data) {
      fetch(btn.dataset.find, { credentials: "same-origin" }).then((r) => { if (r.redirected) { location.reload(); throw 0; } return r.json(); })
        .then((x) => { data = x; draw(); }).catch(() => { none.textContent = "Liste alınamadı, sayfayı yenile."; });
    }
  };
  btn.addEventListener("click", open);
  document.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "k") { e.preventDefault(); open(); } });
})();
