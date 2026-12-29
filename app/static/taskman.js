(function () {
  "use strict";
  const root = document.querySelector("[data-taskman]");
  if (!root) return;
  const $ = (s) => root.querySelector(s), $$ = (s) => Array.from(root.querySelectorAll(s));
  const N = 60, STEP = 2000;
  const hist = { cpu: [], mem: [], net: [], net2: [], disk: [] };
  const sort = { sites: ["cpu", -1], services: ["cpu", -1], procs: ["cpu", -1] };
  let last = null, tab = "sites", timer = 0;

  const size = (n) => { n = n || 0; for (const u of ["B", "KB", "MB", "GB"]) { if (n < 1024) return (u === "B" ? n.toFixed(0) : n.toFixed(1)) + " " + u; n /= 1024; } return n.toFixed(1) + " TB"; };
  const bit = (n) => { n = (n || 0) * 8; for (const u of ["bit/s", "Kbit/s", "Mbit/s"]) { if (n < 1000) return (u === "bit/s" ? n.toFixed(0) : n.toFixed(1)) + " " + u; n /= 1000; } return n.toFixed(1) + " Gbit/s"; };
  const pct = (n) => "%" + (n || 0).toFixed(1);
  const text = (k, v) => { const e = $('[data-tm="' + k + '"]'); if (e) e.textContent = v; };

  function chart(k, max, area) {
    const p = hist[k], off = N - p.length;
    const pts = p.map((v, i) => ((off + i) * 300 / (N - 1)).toFixed(1) + " " + (59 - 57 * Math.min(1, v / (max || 1))).toFixed(1));
    const d = pts.length > 1 ? "M" + pts.join("L") : "";
    const line = $('[data-line="' + k + '"]'), fill = $('[data-area="' + k + '"]');
    if (line) line.setAttribute("d", d);
    if (fill && area) fill.setAttribute("d", d ? d + "L300 60L" + (off * 300 / (N - 1)).toFixed(1) + " 60Z" : "");
  }
  const heat = (p) => p >= 50 ? "h4" : p >= 20 ? "h3" : p >= 5 ? "h2" : p >= 1 ? "h1" : "";

  // Sütunlar: [anahtar, metin, ısı yüzdesi]
  const total = () => last.mem.total || 1;
  const COLS = {
    sites: [["d"], ["cpu", (r) => pct(r.cpu), (r) => r.cpu], ["db", (r) => pct(r.db), (r) => r.db], ["mem", (r) => size(r.mem), (r) => 100 * r.mem / total()],
      ["tx", (r) => bit(r.tx), (r) => r.tx * 8 / 1e6], ["rx", (r) => bit(r.rx), (r) => r.rx * 8 / 1e6], ["req", (r) => r.req.toFixed(1), () => 0], ["out", (r) => bit(r.out), (r) => r.out * 8 / 1e6],
      ["disk", (r) => r.disk ? size(r.disk.sum) : "-", (r) => r.disk ? 100 * r.disk.sum / (last.disk.total || 1) : 0]],
    services: [["n"], ["cpu", (r) => pct(r.cpu), (r) => r.cpu], ["mem", (r) => size(r.mem), (r) => 100 * r.mem / total()], ["io", (r) => size(r.io) + "/s", (r) => r.io / 1e6]],
    procs: [["n"], ["u", (r) => r.u], ["pid", (r) => r.pid], ["cpu", (r) => pct(r.cpu), (r) => r.cpu], ["mem", (r) => size(r.mem), (r) => 100 * r.mem / total()]],
  };
  const val = (r, k) => k === "disk" ? (r.disk ? r.disk.sum : 0) : r[k];

  function table(name) {
    const pane = $('[data-pane="' + name + '"]'), body = pane.querySelector("tbody"), heads = Array.from(pane.querySelectorAll("th"));
    const [k, dir] = sort[name];
    heads.forEach((h) => { h.setAttribute("aria-sort", h.dataset.k === k ? (dir < 0 ? "descending" : "ascending") : "none"); });
    const id = COLS[name][0][0];
    const rows = last[name].slice().sort((a, b) => {
      const x = val(a, k), y = val(b, k);
      return (typeof x === "string" ? x.localeCompare(y, "tr") : x - y) * dir || b.mem - a.mem || String(a[id]).localeCompare(String(b[id]), "tr");
    });
    const out = rows.map((r) => {
      const tr = document.createElement("tr");
      COLS[name].forEach(([key, fmt, hot], i) => {
        const td = document.createElement("td");
        td.dataset.label = heads[i].textContent;
        if (heads[i].classList.contains("r")) td.className = "r nowrap " + (hot ? heat(hot(r)) : "");
        if (name === "sites" && !i) { const a = document.createElement("a"); a.href = "/sites/" + encodeURIComponent(r.d); a.textContent = r.d; td.append(a); }
        else td.textContent = fmt ? fmt(r) : r[key];
        if (name === "sites" && key === "disk" && r.disk) td.title = "Dosyalar " + size(r.disk.files) + ", veritabanı " + size(r.disk.dbs) + ", yedekler " + size(r.disk.backups);
        tr.append(td);
      });
      return tr;
    });
    if (!out.length) {
      const tr = document.createElement("tr"), td = document.createElement("td");
      td.colSpan = heads.length; td.className = "empty"; td.textContent = name === "sites" ? "Bu sunucuda henüz site yok." : "Kayıt yok.";
      tr.append(td); out.push(tr);
    }
    body.replaceChildren(...out);
  }

  function show(s) {
    last = s;
    const m = s.mem, used = m.total - m.avail, push = (k, v) => { hist[k].push(v); if (hist[k].length > N) hist[k].shift(); };
    push("cpu", s.cpu); push("mem", 100 * used / (m.total || 1)); push("net", s.net.rx); push("net2", s.net.tx); push("disk", s.disk.busy);
    text("cpu", pct(s.cpu));
    text("cpu-f", s.ncpu + " çekirdek (" + s.cores.map((c) => "%" + Math.round(c)).join(", ") + "), yük " + s.load[0].toFixed(2) + (s.steal >= 1 ? ", ana makinede bekleme " + pct(s.steal) : ""));
    text("mem", pct(100 * used / (m.total || 1)));
    text("mem-f", size(used) + " / " + size(m.total) + (m.host ? ", programlar " + size(Math.max(0, used - m.host)) + ", VMware " + size(m.host) : "") + ", önbellek " + size(m.cached) + (m.swap_total ? ", swap " + size(m.swap_used) : ""));
    text("net", bit(s.net.rx + s.net.tx));
    text("net-f", "gelen " + bit(s.net.rx) + ", giden " + bit(s.net.tx));
    text("disk", pct(s.disk.busy));
    text("disk-f", "okuma " + size(s.disk.read) + "/s, yazma " + size(s.disk.write) + "/s, " + size(s.disk.free) + " boş / " + size(s.disk.total));
    chart("cpu", 100, true); chart("mem", 100, true); chart("disk", 100, true);
    const top = Math.max(12500, ...hist.net, ...hist.net2);
    chart("net", top, true); chart("net2", top);
    $("[data-tm-note]").textContent = s.sites.length + " alan adı, " + s.nproc + " süreç";
    table(tab);
  }

  function tick() {
    clearTimeout(timer);
    if (document.hidden) return;
    const err = $("[data-tm-err]");
    fetch(root.dataset.taskman, { credentials: "same-origin" }).then((r) => { if (r.redirected) { location.reload(); throw new Error("oturum"); } return r.json(); })
      .then((s) => { if (s.error) throw new Error(s.error); err.hidden = true; show(s); timer = setTimeout(tick, STEP); })
      .catch((e) => { err.textContent = "Ölçüm alınamadı: " + e.message + ". Yeniden deneniyor."; err.hidden = false; timer = setTimeout(tick, 5000); });
  }

  $$("[data-tab]").forEach((b) => b.addEventListener("click", () => {
    tab = b.dataset.tab;
    $$("[data-tab]").forEach((x) => x.setAttribute("aria-selected", x === b));
    $$("[data-pane]").forEach((p) => { p.hidden = p.dataset.pane !== tab; });
    if (last) table(tab);
  }));
  $$("[data-pane]").forEach((p) => p.querySelectorAll("th").forEach((h) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = h.textContent; h.replaceChildren(b);
    b.addEventListener("click", () => {
      const s = sort[p.dataset.pane], k = h.dataset.k;
      sort[p.dataset.pane] = [k, s[0] === k ? -s[1] : ["d", "n", "u"].includes(k) ? 1 : -1];
      if (last) table(p.dataset.pane);
    });
  }));
  document.addEventListener("visibilitychange", tick);
  tick();
})();
