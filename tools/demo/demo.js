/* Panel demosu: sayfalar düz HTML'dir. Bu dosya formları durdurur, bağlantıları demo içinde tutar, canlı ölçümleri örnek değerlerle besler.
   Hiçbir yere veri gönderilmez; yalnızca seçilen tema bu sekmede (sessionStorage) hatırlanır. */
(function () {
  "use strict";
  const ROOT = document.currentScript.dataset.kok, real = window.fetch.bind(window);
  const mem = { get: () => { try { return sessionStorage.getItem("demo-tema"); } catch { return null; } }, set: (v) => { try { sessionStorage.setItem("demo-tema", v); } catch { /* kapalı olabilir */ } } };
  const paint = (t) => {
    document.documentElement.dataset.theme = t;
    const m = document.querySelector('meta[name="color-scheme"]');
    if (m) m.content = t === "auto" ? "light dark" : ["dark", "gece"].includes(t) ? "dark" : "light";
  };
  if (mem.get()) paint(mem.get());

  let box, timer;
  function say(text) {
    if (!box) { box = document.createElement("div"); box.className = "demo-not"; box.setAttribute("role", "status"); document.body.append(box); }
    box.textContent = text; box.hidden = false;
    clearTimeout(timer); timer = setTimeout(() => { box.hidden = true; }, 4500);
  }
  const stop = (e) => { e.preventDefault(); e.stopImmediatePropagation(); };

  window.addEventListener("submit", (e) => {
    stop(e);
    const f = e.target, is = f.dataset.is || "", b = e.submitter;
    if (is === "/logout") { location.href = "/demo/"; return; }
    if (is === "/mailsrv/open") { location.href = "/demo/webmail/"; return; }
    if (/^\/customers\/\d+\/login$/.test(is)) { location.href = "/demo/musteri/"; return; }
    if (is === "/account/theme") {
      const t = new FormData(f).get("theme") || (b && b.value);
      if (t) { paint(t); mem.set(t); document.querySelectorAll("form[data-is='/account/theme'] .active").forEach((x) => x.classList.remove("active")); say("Tema değişti."); return; }
    }
    const name = b ? (b.textContent.trim() || b.title || "") : "";
    document.querySelectorAll("details.pop[open]").forEach((d) => d.removeAttribute("open"));
    say((name ? "“" + name + "” " : "Bu işlem ") + "demoda çalışmaz. Kendi kurduğun panelde kullanabilirsin.");
  }, true);

  window.addEventListener("click", (e) => {
    const a = e.target.closest && e.target.closest("a[href]");
    if (!a) return;
    if (a.hasAttribute("data-kapali")) { stop(e); say("Bu bağlantı demoda kapalı."); return; }
    const h = a.getAttribute("href");
    if (h[0] === "/" && h !== "/" && !h.startsWith("/demo")) { stop(e); location.href = ROOT + h.replace(/\/?$/, "/"); }  // betiğin sonradan eklediği bağlantılar
  }, true);
  // dosya seçme ve sürükleme yükleme başlatmasın
  window.addEventListener("change", (e) => { if (e.target.type === "file") { e.target.value = ""; stop(e); say("Dosya yükleme demoda kapalı."); } }, true);
  ["dragenter", "drop"].forEach((n) => window.addEventListener(n, stop, true));
  window.addEventListener("dragover", (e) => e.preventDefault(), true);

  const src = document.currentScript.src, data = () => real(new URL("canli.json", src)).then((r) => r.json());
  let cache, step = 0; const base = () => cache || (cache = data());
  const j = (n, w) => n * (1 - w + 2 * w * Math.random()), wave = () => 27 + 9 * Math.sin(++step / 7) + Math.random() * 6;
  const answer = (d) => ({ ok: true, status: 200, redirected: false, json: () => Promise.resolve(d) });
  window.fetch = async (url) => {
    const u = String(url);
    if (u.includes("/taskmanager/live.json") || u.endsWith("data-canli")) {
      const d = JSON.parse(JSON.stringify((await base()).gorev)), c = wave();
      d.cpu = c; d.cores = d.cores.map(() => Math.min(100, j(c, 0.45))); d.load = [j(1.1, 0.1), 0.9, 0.8];
      d.mem.avail += (Math.sin(Date.now() / 20000) * 2e8); ["rx", "tx"].forEach((k) => { d.net[k] = j(d.net[k], 0.35); });
      d.disk.read = j(d.disk.read, 0.6); d.disk.write = j(d.disk.write, 0.5); d.disk.busy = j(d.disk.busy, 0.5);
      d.sites.forEach((s) => ["cpu", "db", "rx", "tx", "req", "out"].forEach((k) => { s[k] = j(s[k], 0.25); }));
      d.services.concat(d.procs).forEach((s) => { s.cpu = j(s.cpu, 0.25); });
      return answer(d);
    }
    if (u.includes("/system/status.json")) {
      const d = { ...(await base()).durum };
      d.cpu = Math.round(wave()); d.load = [j(1.1, 0.1), 0.9, 0.8]; d.mem_avail = j(d.mem_avail, 0.01);
      return answer(d);
    }
    if (u.endsWith("/search.json") || u.endsWith("ara.json")) return answer(await real(new URL(ROOT.split("/").pop() + "-ara.json", src)).then((r) => r.json()));
    if (u.includes("/settings/update/log.json")) return answer({ log: [], running: false, exit: null });
    throw new Error("demoda kapalı");
  };
})();
