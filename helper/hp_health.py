"""Site erişim denetimi: her site 5 dakikada bir sunucunun içinden açılır, durum kodu ve süresi 24 saat tutulur.

Art arda FAILS denetimde açılmayan (yanıt yok ya da 5xx) site için yöneticiye, müşteri bildirimlerinde açıksa sahibine
bir kez haber verilir; düzelince bir kez de düzeldiği yazılır. 4xx yanıt (şifreli sayfa, boş site) sitenin çalıştığını gösterir.
Denetimin kendi istekleri site istatistiğine girmez (UA).
"""
import json
import os
import re
import threading
import time
import traceback
from pathlib import Path

from hp_core import STATE_ROOT, HelperError, all_states, atomic, check_domain, load, run
from hp_siteext import HEALTH_UA as UA

FILE = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT))) / "health.json"
STEP, KEEP, FAILS = 300, 86400, 3
_LOCK = threading.Lock()      # dosya
_RUN = threading.Lock()       # aynı anda tek denetim turu


def _read():
    try:
        d = json.loads(FILE.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def probe(st):
    """(durum kodu, süre ms); hiç yanıt yoksa kod 0. İstek dışarı çıkmaz, DNS'e bakılmaz."""
    d, tls = st["domain"], bool(st.get("ssl"))
    rc, out = run(["curl", "-sk", "-m", "15", "-A", UA, "--resolve", f"{d}:{443 if tls else 80}:127.0.0.1", "-o", "/dev/null",
                   "-w", "%{http_code} %{time_total}", f"{'https' if tls else 'http'}://{d}/"], timeout=25)
    m = re.search(r"(\d{3}) (\d+)[.,](\d{3})\d*\s*$", out)
    return (int(m[1]), int(m[2]) * 1000 + int(m[3])) if m else (0, 0)


def bad(code):
    return code == 0 or code >= 500


def reason(code):
    return {0: "site 15 saniye içinde yanıt vermedi", 500: "sayfayı üreten PHP kodu hata veriyor (HTTP 500)",
            502: "PHP süreci yanıt vermeden kapandı (HTTP 502)", 503: "site geçici olarak hizmet vermiyor (HTTP 503)",
            504: "PHP kodu çok uzun sürdü (HTTP 504)"}.get(code, f"sunucu hatası (HTTP {code})")


def _span(sec):
    h, m = divmod(max(1, int(sec) // 60), 60)
    return (f"{h} saat " if h else "") + (f"{m} dakika" if m or not h else "")


def _tell(st, rec, now, up):
    import hp_notify as N
    d = st["domain"]
    if up:
        subject = f"{d} yeniden açılıyor"
        body = f"{d} sitesi yeniden yanıt veriyor. Kesinti yaklaşık {_span(now - rec['down']).strip()} sürdü."
    else:
        subject = f"{d} açılmıyor"
        body = (f"{d} sitesi art arda {FAILS} denetimde açılmadı: {reason(rec['h'][-1][1])}.\n"
                f"İlk hata: {time.strftime('%d.%m.%Y %H:%M', time.localtime(rec['down']))}\n\n"
                f"Hatanın ayrıntısı panelde Siteler > {d} > Loglar sayfasındadır.")
    # aynı site gün içinde sürekli gidip geliyorsa posta kutusu dolmasın
    N.alert("site", f"site:{'acik' if up else 'kapali'}:{d}", subject, body, every=3 * 3600)
    to = N.owner_emails("site", d)
    if to:
        N.send_to("site", to, subject, body, footer="Bu e-posta barındırma panelinizin site denetimidir.")


def record(st, code, ms, now=None):
    """Sonucu yazar; açıldı/kapandı geçişinde bildirim gönderir. Yeni kaydı döndürür."""
    now, d, say = int(now or time.time()), st["domain"], None
    with _LOCK:
        data = _read()
        rec = data.setdefault(d, {"h": [], "down": 0, "told": False})
        rec["h"] = [x for x in rec["h"] if now - x[0] < KEEP and x[0] >= (st.get("created") or 0)] + [[now, code, ms]]
        if bad(code):
            rec["down"] = rec["down"] or now
            tail = rec["h"][-FAILS:]
            if not rec["told"] and len(tail) == FAILS and all(bad(x[1]) for x in tail):
                rec["told"], say = True, False
        elif rec["down"]:
            old, say = {**rec}, True if rec["told"] else None
            rec.update(down=0, told=False)
        atomic(FILE, json.dumps(data), 0o600)
        snap = old if say else {**rec}
    if say is not None:
        _tell(st, snap, now, say)
    return rec


def tick():
    """Bütün siteler sırayla denetlenir; aynı anda tek istek, sunucuya yük bindirmez."""
    if run(["systemctl", "is-active", "--quiet", "nginx"])[0]:
        return    # web sunucusunun kendisi kapalı: servis uyarısı zaten gider, her site için ayrı ayrı yazılmaz
    with _RUN:
        states = [s for s in all_states() if not s["domain"].endswith(".invalid")]
        for st in states:
            if st.get("suspended"):
                continue
            code, ms = probe(st)
            try:
                st = load(st["domain"])    # tur sürerken silinmiş ya da askıya alınmış olabilir
            except HelperError:
                continue
            if not st.get("suspended"):
                record(st, code, ms)
        live = {s["domain"] for s in states if not s.get("suspended")}
        with _LOCK:
            data = _read()
            if set(data) - live:
                atomic(FILE, json.dumps({k: v for k, v in data.items() if k in live}), 0o600)


def view(rec):
    h = rec["h"]
    good = [x for x in h if not bad(x[1])]
    return {"ts": h[-1][0], "code": h[-1][1], "ms": h[-1][2], "ok": not bad(h[-1][1]), "down": rec["down"], "why": reason(h[-1][1]) if bad(h[-1][1]) else "",
            "firm": bool(rec["down"]) and len(h) >= FAILS and all(bad(x[1]) for x in h[-FAILS:]),
            "up": round(100 * len(good) / len(h), 1), "avg": round(sum(x[2] for x in good) / len(good)) if good else 0, "n": len(h)}


def a_health_get(p):
    """Tek site ({... , bars}) ya da bütün sitelerin özeti ({alan adı: özet})."""
    data = _read()
    if p.get("domain") is None:
        return {d: view(r) for d, r in data.items() if r.get("h")}
    d = check_domain(p["domain"])
    st, r = load(d), data.get(d)
    h = [x for x in (r or {}).get("h", []) if x[0] >= (st.get("created") or 0)]
    if not h:
        return None
    now, n = int(time.time()), 48
    bars = []
    for i in range(n):    # yarım saatlik dilimler
        a = now - KEEP + i * KEEP // n
        x = [y for y in h if a < y[0] <= a + KEEP // n]
        b = sum(bad(y[1]) for y in x)
        bars.append({"t": a, "s": "" if not x else "bad" if b == len(x) else "part" if b else "ok"})
    return {**view({**r, "h": h}), "bars": bars}


def a_health_check(p):
    st = load(check_domain(p.get("domain")))
    if st.get("suspended"):
        raise HelperError("site askıda, denetlenmiyor")
    code, ms = probe(st)
    r = _read().get(st["domain"], {}).get("h") or [[0]]
    if time.time() - r[-1][0] > STEP / 2:    # art arda basmak "üç denetim" sayılıp erken uyarı göndermesin
        record(st, code, ms)
    return {"code": code, "ms": ms, "ok": not bad(code), "why": reason(code) if bad(code) else ""}


def loop():
    time.sleep(180)     # açılışta servisler otursun
    while True:
        try:
            tick()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(STEP)


ACTIONS = {
    "health_get": (a_health_get, "free"),
    "health_check": (a_health_check, "free"),
}
