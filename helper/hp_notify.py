"""E-posta bildirimleri: gönderen adresleri, test, olay bildirimleri ve saatlik sağlık kontrolleri.

Üç kanal vardır, her birinin göndereni ayrı seçilir:
  admin     sunucu yöneticisine giden uyarılar (yalnızca "Alıcılar" listesine)
  customer  hizmet sahibine giden uyarılar: SSL, disk, posta kutusu doluluğu, gönderim sınırı
  security  posta kutusu sahibine giden doğrulama kodları ve şifre sıfırlama bağlantıları
Gönderilen (ya da gönderilemeyen) her ileti hp_events'teki "sistem" kaydına yazılır; kod ve bağlantı hiçbir kayda girmez.

Ayarlar /var/lib/hostpanel-helper/notify.json (600) içinde; SMTP şifresi panele hiç geri gönderilmez.
Aynı sorun için en fazla günde bir e-posta gönderilir (notify-state.json).
"""
import json
import os
import re
import smtplib
import socket
import ssl
import threading
import time
import traceback
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from email.utils import formataddr, formatdate, make_msgid

from pathlib import Path as _P

from hp_core import (
    CONF, PANEL_DOMAIN, STATE_ROOT, HelperError, all_states, atomic, cert_end, check_bool, check_int,
    installed_php, run,
)
CONF_DIR = _P(os.environ.get("HP_CONF_DIR", str(STATE_ROOT)))

CONF_FILE = CONF_DIR / "notify.json"
STATE_FILE = CONF_DIR / "notify-state.json"
LOG_FILE = CONF_DIR / "notify-log.json"
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}")
HOST_RE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
EVENTS = {
    "ssl": "SSL sertifikası 14 günden az kaldığında",
    "disk": "Disk alanı azaldığında",
    "site": "Bir site art arda üç denetimde (15 dakika) açılmadığında ve düzeldiğinde",
    "service": "Bir servis durduğunda",
    "usage": "Bir alan adı ya da sunucu CPU, bellek veya ağ sınırını aştığında (sınırlar Görev yöneticisi sayfasında)",
    "memory": "Ana makine (VMware) sunucunun belleğinin önemli bir kısmını geri aldığında",
    "backup": "Otomatik veya uzak yedek başarısız olduğunda",
    "quota": "Bir site disk kotasına yaklaştığında veya dolduğunda",
    "mail": "Bir posta kutusu veya alan adı günlük gönderim sınırına yaklaştığında",
    "spam": "Bir posta kutusundan kısa sürede çok sayıda ileti çıktığında (spam şüphesi) ya da iletileri art arda geri döndüğünde",
    "attack": "Bir site saldırı altındayken",
    "logarc": "İmzalı log arşivi paketlenemediğinde, damgalanamadığında veya bozulduğunda",
    "update": "Yeni Hostpanel sürümü çıktığında",
    "login": "Panele her giriş yapıldığında",
}
CUSTOMER_EVENTS = {
    "ssl": "SSL sertifikasının süresi dolmak üzereyken",
    "quota": "Sitenin disk kotası dolmak üzereyken veya dolduğunda",
    "mailbox": "Bir posta kutusu %90 ve %100 dolduğunda",
    "site": "Sitesi 15 dakikadır açılmadığında ve düzeldiğinde",
    "maillimit": "Bir posta kutusu günlük gönderim sınırına ulaştığında ya da gönderimi kısıtlandığında",
}
CHANNELS = {"admin": "Yönetici", "customer": "Müşteri", "security": "Şifre ve doğrulama"}
# same: yönetici bildirimlerinin göndereni, box: bu sunucudaki bir posta kutusu (şifre gerekmez), smtp: ayrı sunucu,
# domain: her kutunun kendi alan adından no-reply@ (yalnızca güvenlik iletileri)
MODES = {"admin": ("smtp", "box"), "customer": ("same", "box", "smtp"), "security": ("same", "box", "smtp", "domain")}
SMTP0 = {"host": "", "port": 587, "security": "starttls", "user": "", "password": "", "from": "", "verify": True}
DEFAULTS = {"enabled": False, "to": [], "events": {k: k != "login" for k in EVENTS}, "disk_pct": 10,
            "mode": "smtp", "box": "", "name": "", "smtp": SMTP0,
            "customer": {"enabled": False, "events": {k: k != "site" for k in CUSTOMER_EVENTS}, "mode": "same", "box": "", "name": "", "smtp": SMTP0},
            "security": {"mode": "same", "box": "", "name": "", "smtp": SMTP0}}
_LOCK = threading.Lock()


def load_conf():
    try:
        c = json.loads(CONF_FILE.read_text())
    except (OSError, ValueError):
        c = {}
    out = json.loads(json.dumps(DEFAULTS))
    out.update({k: v for k, v in c.items() if k in out and k not in ("smtp", "events", "customer", "security")})
    out["smtp"].update(c.get("smtp") or {})
    out["events"].update({k: v for k, v in (c.get("events") or {}).items() if k in EVENTS})
    for ch in ("customer", "security"):
        x = c.get(ch) or {}
        out[ch].update({k: v for k, v in x.items() if k in out[ch] and k not in ("smtp", "events")})
        out[ch]["smtp"].update(x.get("smtp") or {})
    if "customer" in c:
        out["customer"]["events"].update(c["customer"].get("events") or {})
    else:   # 2.26 ve öncesi: müşteriye giden uyarılar yönetici ayarlarına bağlıydı, seçim olduğu gibi sürer
        out["customer"]["enabled"] = out["enabled"]
        out["customer"]["events"].update({k: out["events"][k] for k in ("ssl", "quota")})
    return out


def _jload(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _host():
    return PANEL_DOMAIN or socket.gethostname()


# ---------------- gönderim ----------------

def sender(cfg, ch):
    """Kanalın göndereni: {mode: smtp|box|domain|"", addr, name, smtp}. Ayarlanmamışsa mode boştur."""
    own = cfg if ch == "admin" else cfg[ch]
    name = own.get("name") or ""
    if own["mode"] == "same":
        r = sender(cfg, "admin")
        if not r["mode"] and ch == "security":     # hiç gönderen ayarlanmamış: şifre sıfırlama yine de çalışsın
            return {"mode": "domain", "addr": "", "name": name, "smtp": None}
        return {**r, "name": name or r["name"]}
    if own["mode"] == "domain":
        return {"mode": "domain", "addr": "", "name": name, "smtp": None}
    if own["mode"] == "box":
        return {"mode": "box" if own["box"] else "", "addr": own["box"], "name": name, "smtp": None}
    m = own["smtp"]
    addr = m.get("from") or m.get("user") or ""
    return {"mode": "smtp" if m.get("host") and addr else "", "addr": addr, "name": name, "smtp": m}


def boxes():
    """Gönderen olarak seçilebilecek, bu sunucudaki etkin adresler."""
    import hp_mailown as own
    try:
        s = own.load()
    except HelperError:
        return []
    if not s["active"]:
        return []
    ok = {d for d, x in s["domains"].items() if x.get("active", True) and not x.get("pending")}
    live = {a for a, b in s["boxes"].items() if b.get("active", True) and a.partition("@")[2] in ok}
    live |= {a["address"] for a in s["aliases"] if a.get("active", True) and not a["address"].startswith("@") and a["address"].partition("@")[2] in ok}
    return sorted(live)


class NotConnected(HelperError):
    """Sunucuya hiç bağlanılamadı: ileti gitmedi, yeniden denemek çift gönderim yapmaz."""


RETRY = (1, 3, 6)      # saniye; posta servisi yeniden yüklenirken uyarı kaybolmasın


def deliver(frm, to, subject, text, auto=False):
    """İletiyi verilen gönderenle yollar, Message-ID döner. Teslim edilemezse geri dönüş bildirimi istenmez: içinde kod
    olabilen ileti başka bir kutuya düşmemeli."""
    if not frm["mode"] or not to:
        raise HelperError("SMTP sunucusu veya alıcı tanımlı değil")
    msg = EmailMessage(policy=SMTP_POLICY.clone(max_line_length=900))
    msg["From"] = formataddr((frm["name"], frm["addr"])) if frm["name"] else frm["addr"]
    msg["To"] = ", ".join(to)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    mid = msg["Message-ID"] = make_msgid(domain=(frm["addr"] or "hostpanel@localhost").split("@")[-1])
    msg["Auto-Submitted"] = "auto-generated"
    if auto:
        msg["X-Auto-Response-Suppress"] = "All"
    msg.set_content(text, cte="base64")
    if frm["mode"] == "box":
        import hp_mailsec
        if frm["addr"] not in boxes():
            raise HelperError(f"gönderen adresi bu sunucuda yok ya da kapalı: {frm['addr']}")
        hp_mailsec.inject(frm["addr"], to, msg.as_bytes())
        return mid
    s = frm["smtp"]
    ctx = ssl.create_default_context()
    if not s.get("verify", True):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    try:
        if s.get("security") == "ssl":
            cli = smtplib.SMTP_SSL(s["host"], int(s["port"]), timeout=20, context=ctx)
        else:
            cli = smtplib.SMTP(s["host"], int(s["port"]), timeout=20)
    except ConnectionRefusedError as e:
        raise NotConnected(f"SMTP hatası: {type(e).__name__}: {e}"[:300])
    except (smtplib.SMTPException, ssl.SSLError, OSError) as e:
        raise HelperError(f"SMTP hatası: {type(e).__name__}: {e}"[:300])
    try:
        try:
            cli.ehlo()
            if s.get("security") == "starttls":
                cli.starttls(context=ctx)
                cli.ehlo()
            if s.get("user"):
                cli.login(s["user"], s.get("password", ""))
            bad = cli.sendmail(frm["addr"], to, msg.as_bytes(), rcpt_options=["NOTIFY=NEVER"] if auto and cli.has_extn("dsn") else [])
        finally:
            try:
                cli.quit()
            except (smtplib.SMTPException, OSError):
                pass
    except smtplib.SMTPAuthenticationError:
        raise HelperError("SMTP kullanıcı adı veya şifresi hatalı")
    except smtplib.SMTPRecipientsRefused as e:
        code, why = next(iter(e.recipients.values()))
        raise HelperError(f"alıcı kabul edilmedi: {code} {why.decode('utf-8', 'replace') if isinstance(why, bytes) else why}"[:300])
    except (smtplib.SMTPException, ssl.SSLError, OSError) as e:
        raise HelperError(f"SMTP hatası: {type(e).__name__}: {e}"[:300])
    if bad:
        raise HelperError("şu alıcılar kabul edilmedi: " + ", ".join(bad)[:250])
    return mid


def _send(cfg, subject, body, to=None, footer=None, ch="admin"):
    """(Message-ID, gönderen adresi)"""
    frm = sender(cfg, ch)
    url = f"https://{PANEL_DOMAIN}/" if PANEL_DOMAIN else ""
    if ch == "admin":
        subject = f"[Hostpanel {_host()}] {subject}"
        footer = footer or "Bu bildirimleri panelde Ayarlar > Bildirimler bölümünden değiştirebilirsin."
        tail = f"Hostpanel · {_host()}\n{url}\n{footer}"
    else:
        tail = "\n".join(x for x in ((footer or "").strip(), f"Barındırma paneli: {url}" if url else "", "Bu ileti otomatik gönderildi.") if x)
    return deliver(frm, to or cfg.get("to"), subject, f"{body}\n\n--\n{tail}\n"), frm["addr"]


def _record(kind, subject, ok, error="", ch="admin", to=(), frm="", msgid=""):
    """Son bildirimler listesi ve bir yıl saklanan arama kaydı. `subject` kod ya da bağlantı içermez."""
    row = {"ts": int(time.time()), "kind": kind, "subject": subject, "ok": ok, "error": error, "ch": ch, "to": list(to)[:5], "from": frm}
    with _LOCK:
        log = _jload(LOG_FILE, [])
        log.append(row)
        atomic(LOG_FILE, json.dumps(log[-100:]), 0o600)
    try:
        import hp_events
        hp_events.system_mail(row, msgid)
    except Exception:  # noqa: BLE001 - kayıt yazılamadı diye bildirim başarısız sayılmaz
        traceback.print_exc()


def _go(kind, cfg, ch, to, subject, body, footer=None, retry=()):
    """Gönderir ve sonucu kaydeder; hatayı yükseltir."""
    try:
        for wait in (*retry, None):
            try:
                mid, frm = _send(cfg, subject, body, to=to, footer=footer, ch=ch)
                break
            except NotConnected:
                if wait is None:
                    raise
                time.sleep(wait)
    except HelperError as e:
        _record(kind, subject, False, str(e), ch, to, sender(cfg, ch)["addr"])
        raise
    _record(kind, subject, True, "", ch, to, frm, mid)


def send(kind, subject, body, cfg=None):
    """Ayarlara göre gönderir; hata yükseltmez (sonuç geçmişe yazılır)."""
    cfg = cfg or load_conf()
    if not cfg.get("enabled") or not cfg["events"].get(kind, False):
        return False
    try:
        _go(kind, cfg, "admin", cfg["to"], subject, body, retry=RETRY)
        return True
    except HelperError as e:
        print(f"bildirim gonderilemedi: {e}", flush=True)
        return False


def alert(kind, key, subject, body, every=86400):
    """Aynı sorun (key) için en fazla `every` saniyede bir bildirim."""
    with _LOCK:
        st = _jload(STATE_FILE, {})
        if time.time() - st.get(key, 0) < every:
            return False
    sent = send(kind, subject, body)
    if sent:
        with _LOCK:
            st = _jload(STATE_FILE, {})
            st[key] = int(time.time())
            st = {k: v for k, v in st.items() if time.time() - v < 30 * 86400}
            atomic(STATE_FILE, json.dumps(st), 0o600)
    return sent


def send_to(kind, to, subject, body, footer=""):
    """Hizmet sahibine (müşteriye) gönderir; müşteri bildirimleri ve olay açık olmalı. Hata yükseltmez."""
    cfg = load_conf()
    c = cfg["customer"]
    to = [x for x in (to or []) if isinstance(x, str) and EMAIL_RE.fullmatch(x)]
    if not to or not c["enabled"] or not c["events"].get(kind, False):
        return False
    try:
        _go(kind, cfg, "customer", to, subject, body, footer, RETRY)
        return True
    except HelperError as e:
        print(f"musteri bildirimi gonderilemedi: {e}", flush=True)
        return False


def send_once(kind, key, to, subject, body, footer="Bu e-posta barındırma panelinizin SSL hatırlatmasıdır.\n"):
    """send_to, aynı anahtar için bir kez."""
    with _LOCK:
        if key in _jload(STATE_FILE, {}):
            return False
    if not send_to(kind, to, subject, body, footer=footer):
        return False
    with _LOCK:
        st = _jload(STATE_FILE, {})
        st[key] = int(time.time())
        atomic(STATE_FILE, json.dumps(st), 0o600)
    return True


def owner_emails(kind, name):
    """Kaynağın ("site" ya da "maildomain") sahibinin ve varsa bayisinin e-posta adresleri; yöneticinin kendi kaynağında boş."""
    import sqlite3
    db = os.environ.get("HP_TEST_DB") or "/opt/hostpanel/data/panel.db"
    out = []
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)
    except sqlite3.Error:
        return out
    try:
        r = c.execute("SELECT account_id FROM owned WHERE kind=? AND name=?", (kind, name)).fetchone()
        aid, seen = r[0] if r else None, set()
        while aid and aid not in seen:
            seen.add(aid)
            a = c.execute("SELECT email, role, parent_id FROM admins WHERE id=?", (aid,)).fetchone()
            if not a or (a[1] or "admin") == "admin":
                break
            if a[0] and a[0] not in out:
                out.append(a[0])
            aid = a[2]
    except sqlite3.Error:
        pass
    finally:
        c.close()
    return out[:5]


def send_async(kind, subject, body):
    threading.Thread(target=send, args=(kind, subject, body), daemon=True, name="notify").start()


# ---------------- kontroller ----------------

def _days_left(cert):
    ts = cert_end(cert)
    return int((ts - time.time()) // 86400) if ts else None


def checks(cfg=None):
    """Sorunları listeler: [(kind, key, subject, body)]"""
    cfg = cfg or load_conf()
    found = []
    from hp_sites import cert_dir
    paid = {st["domain"] for st in all_states() if (st.get("ssl") or {}).get("custom")}
    certs = [(st["domain"], str(cert_dir(st) / "fullchain.pem"))
             for st in all_states() if st.get("ssl")]
    if PANEL_DOMAIN and CONF.get("PANEL_CERT", "letsencrypt") == "letsencrypt":
        certs.append((PANEL_DOMAIN, f"/etc/letsencrypt/live/{PANEL_DOMAIN}/fullchain.pem"))
    for d, cert in certs:
        left = _days_left(cert)
        if left is not None and left < 14:
            found.append(("ssl", f"ssl:{d}", f"{d} SSL sertifikası {max(left, 0)} gün içinde bitiyor",
                          f"{d} için SSL sertifikasının bitmesine {left} gün kaldı.\n"
                          "Bu ücretli bir sertifika, kendiliğinden yenilenmez. Firmasından yenileyip sitenin SSL sekmesinden yükle."
                          if d in paid else
                          f"{d} için SSL sertifikasının bitmesine {left} gün kaldı.\n"
                          "Otomatik yenileme çalışmamış olabilir (DNS hâlâ bu sunucuyu gösteriyor mu?).\n"
                          "Panelde sitenin Genel sekmesinden sertifikayı yeniden alabilirsin."))
    pct = int(cfg.get("disk_pct") or 10)
    mounts, devs = [], set()
    for m in ("/", "/var/backups", "/var/www"):
        try:
            dev = os.stat(m).st_dev
        except OSError:
            continue
        if dev not in devs:
            devs.add(dev)
            mounts.append(m)
    for mount in mounts:
        s = os.statvfs(mount)
        total, free = s.f_blocks * s.f_frsize, s.f_bavail * s.f_frsize
        if total and free * 100 / total < pct:
            found.append(("disk", f"disk:{mount}", f"Disk alanı azaldı ({mount}: %{free * 100 // total} boş)",
                          f"{mount} bölümünde {free // 1024 ** 3} GB boş alan kaldı "
                          f"(toplam {total // 1024 ** 3} GB).\nEski yedekleri ve logları temizlemeyi düşün."))
    import hp_logarc
    for key, text in hp_logarc.problems():
        found.append(("logarc", f"logarc:{key}", f"Log arşivi: {text}"[:150],
                      f"İmzalı log arşivinde sorun var: {text}\n\nPanelde Log arşivi sayfasından bakabilirsin."))
    units = ["nginx", "mariadb", "hostpanel"] + [f"php{v}-fpm" for v in installed_php()]
    for extra in ("fail2ban", "docker", "postfix", "dovecot", "rspamd", "hostpanel-mailpolicy", "hostpanel-webmail",
                  "hostpanel-mailimport", "hostpanel-ftp"):
        rc, _ = run(["systemctl", "is-enabled", "--quiet", extra])
        if rc == 0:
            units.append(extra)
    import hp_system
    total, taken = hp_system._meminfo().get("MemTotal", 0), hp_system.ballooned()
    if hp_system.balloon_high(total, taken):
        found.append(("memory", "memory:balloon", f"VMware sunucunun belleğinin {taken / 1024 ** 3:.1f} GB'ını geri aldı",
                      f"Sunucunun {total / 1024 ** 3:.1f} GB belleğinin {taken / 1024 ** 3:.1f} GB'ını, üzerinde çalıştığı VMware ana makinesi geri almış.\n"
                      "Bu bellek programlarda değil; ana makinede bellek yetmiyor demektir ve sunucuyu yavaşlatabilir.\n"
                      "Çözüm ana makinede: bu sanal makineye bellek rezervasyonu tanımla ya da sağlayıcından iste."))
    rc, out = run(["systemctl", "is-active"] + units)
    states = list(zip(units, out.splitlines()))
    if hp_system.stopped_site_units():
        time.sleep(8)   # site o an siliniyor ya da yeniden başlıyor olabilir; geçici durum bildirilmez
        states += hp_system.stopped_site_units()
    for name, state in states:
        if state.strip() not in ("active", "reloading", "activating"):
            found.append(("service", f"svc:{name}", f"{name} servisi çalışmıyor ({state.strip()})",
                          f"{name} servisi şu an '{state.strip()}' durumunda.\n"
                          f"Panelde Sistem sayfasından yeniden başlatabilir veya sunucuda\n"
                          f"  journalctl -u {name} -n 50\nkomutuyla nedenine bakabilirsin."))
    return found


def run_checks():
    cfg = load_conf()
    found = checks(cfg)
    sent = 0
    if cfg.get("enabled"):
        for kind, key, subject, body in found:
            sent += alert(kind, key, subject, body, **({"every": 7 * 86400} if kind == "memory" else {}))
    try:
        import hp_update
        up = hp_update.check()
        if up.get("available"):
            sent += alert("update", f"update:{up.get('remote_head')}",
                          f"Yeni Hostpanel sürümü: {up.get('remote_version') or up.get('remote_head')}",
                          f"Kurulu sürüm: {up.get('version')}\nYeni değişiklikler:\n"
                          + "\n".join(f"  - {c['subject']}" for c in up.get("commits", [])[:15])
                          + "\n\nPanelde Ayarlar > Güncelleme bölümünden tek tıkla güncelleyebilirsin.",
                          every=10 * 365 * 86400)
    except Exception:  # noqa: BLE001 - güncelleme kontrolü bildirimleri durdurmasın
        traceback.print_exc()
    return {"problems": [{"kind": k, "subject": s} for k, _, s, _ in found], "sent": sent}


def loop():
    time.sleep(int(os.environ.get("HP_NOTIFY_DELAY", "300")))
    while True:
        try:
            run_checks()
            import hp_cert
            hp_cert.remind()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(3600)


# ---------------- işlemler ----------------

def a_notify_get(p):
    c = load_conf()
    for x in (c, c["customer"], c["security"]):
        x["smtp"]["has_password"] = bool(x["smtp"].get("password"))
        x["smtp"]["password"] = ""
    return {"conf": c, "events": EVENTS, "customer_events": CUSTOMER_EVENTS, "boxes": boxes(), "channels": CHANNELS,
            "senders": {k: {x: v for x, v in sender(load_conf(), k).items() if x in ("mode", "addr")} for k in CHANNELS},
            "log": list(reversed(_jload(LOG_FILE, [])))[:30]}


def _check_sender(p, old, ch, on):
    """Formdaki gönderen bölümünü denetler. `on`: kanal açık, eksik ayar kabul edilmez."""
    who = "" if ch == "admin" else {"customer": "Müşteri bildirimleri: ", "security": "Şifre ve doğrulama iletileri: "}[ch]
    mode = p.get("mode") or old["mode"]
    if mode not in MODES[ch]:
        raise HelperError(who + "gönderen türü geçersiz")
    name = re.sub(r'[\x00-\x1f\x7f<>"\\]', "", str(p.get("name", old["name"]))).strip()[:60]
    box = str(p.get("box", old["box"]) or "").strip().lower()
    if mode == "box" and on and not box:
        raise HelperError(who + "gönderen posta kutusunu seç")
    if mode == "box" and box and box not in boxes():
        raise HelperError(who + f"{box} bu sunucuda etkin bir adres değil")
    s = p.get("smtp") or {}
    host = str(s.get("host", "")).strip()
    if host and not HOST_RE.fullmatch(host):
        raise HelperError(who + "SMTP sunucusu geçersiz")
    need = on and mode == "smtp"
    if need and not host:
        raise HelperError(who + "SMTP sunucusu gerekli")
    sec = s.get("security", "starttls")
    if sec not in ("starttls", "ssl", "none"):
        raise HelperError(who + "gecersiz guvenlik")
    frm = str(s.get("from", "")).strip()
    if frm and not EMAIL_RE.fullmatch(frm):
        raise HelperError(who + "gönderen adresi geçersiz")
    user = str(s.get("user", "")).strip()[:200]
    if need and not (frm or EMAIL_RE.fullmatch(user or "")):
        raise HelperError(who + "gönderen adresi gerekli")
    pw = s.get("password")
    smtp = {"host": host, "port": check_int(s.get("port") or 587, 1, 65535, "port"), "security": sec,
            "user": user, "from": frm, "verify": bool(s.get("verify", True)),
            "password": old["smtp"].get("password", "")}
    if isinstance(pw, str) and pw:
        smtp["password"] = pw[:500]
    if s.get("clear_password"):
        smtp["password"] = ""
    return {"mode": mode, "box": box if mode == "box" or box in boxes() else "", "name": name, "smtp": smtp}


def a_notify_save(p):
    c = load_conf()
    c["enabled"] = check_bool(p.get("enabled"), "enabled")
    to = [t.strip() for t in re.split(r"[,\s;]+", str(p.get("to", ""))) if t.strip()]
    if len(to) > 5 or any(not EMAIL_RE.fullmatch(t) for t in to):
        raise HelperError("alıcı adresleri geçersiz (en fazla 5, virgülle ayır)")
    if c["enabled"] and not to:
        raise HelperError("en az bir alıcı e-posta adresi gir")
    c["to"] = to
    ev = p.get("events") or {}
    if not isinstance(ev, dict):
        raise HelperError("gecersiz olaylar")
    c["events"] = {k: bool(ev.get(k)) for k in EVENTS}
    c["disk_pct"] = check_int(p.get("disk_pct", 10), 1, 50, "disk eşiği")
    c.update(_check_sender(p, c, "admin", c["enabled"]))
    x = p.get("customer")
    if isinstance(x, dict):
        on = check_bool(x.get("enabled"), "enabled")
        ev = x.get("events") or {}
        c["customer"] = {"enabled": on, "events": {k: bool(ev.get(k)) for k in CUSTOMER_EVENTS}, **_check_sender(x, c["customer"], "customer", on)}
        if on and not sender(c, "customer")["mode"]:
            raise HelperError("Müşteri bildirimleri: yönetici göndereni ayarlanmamış; onu ayarla ya da başka bir gönderen seç")
    x = p.get("security")
    if isinstance(x, dict):
        c["security"] = _check_sender(x, c["security"], "security", True)
    atomic(CONF_FILE, json.dumps(c), 0o600)
    return {"saved": True}


def a_notify_test(p):
    """Seçilen kanalın göndereniyle yönetici alıcılarına deneme iletisi."""
    ch = p.get("channel") or "admin"
    if ch not in CHANNELS:
        raise HelperError("gecersiz kanal")
    c = load_conf()
    if not c["to"]:
        raise HelperError("deneme iletisi için önce yönetici alıcılarını kaydet")
    frm = sender(c, ch)
    if frm["mode"] == "domain":
        raise HelperError("bu iletiler her kutunun kendi alan adından gider; denemek için webmail'den şifre sıfırlama iste")
    _go("test", c, ch, c["to"], "Test bildirimi" if ch == "admin" else f"Test: {CHANNELS[ch]} iletileri", "Bu bir test e-postasıdır. Gönderen ayarın çalışıyor.")
    return {"sent_to": c["to"], "from": frm["addr"]}


def a_notify_check(p):
    return run_checks()


def account_sender(c):
    """Panel hesabı iletilerinin (şifre sıfırlama) göndereni: müşteri kanalı, ayarlı değilse yöneticininki. Yoksa None."""
    return next((ch for ch in ("customer", "admin") if sender(c, ch)["mode"]), None)


def a_account_mail(p):
    """Panel hesabına şifre sıfırlama bağlantısı. `check`: gönderilebilir mi? Bağlantı kayda girmez."""
    c = load_conf()
    ch = account_sender(c)
    if p.get("check"):
        return {"ready": bool(ch and PANEL_DOMAIN)}
    to, url, user = str(p.get("to", "")), str(p.get("url", "")), str(p.get("user", ""))
    if not EMAIL_RE.fullmatch(to) or not re.fullmatch(r"[a-z0-9_.-]{2,40}", user) or not url.startswith(f"https://{PANEL_DOMAIN}/login/reset#"):
        raise HelperError("gecersiz istek")
    if not ch:
        raise HelperError("gönderen ayarlı değil")
    _go("sifirlama", c, ch, [to], "Barındırma paneli şifre sıfırlama",
        f"Merhaba,\n\n{user} kullanıcı adlı barındırma paneli hesabı için şifre sıfırlama istendi. Yeni şifre belirlemek için:\n\n{url}\n\n"
        "Bağlantı 30 dakika geçerlidir ve bir kez kullanılır. İsteği sen yapmadıysan bu iletiyi yok say; şifren değişmez.",
        "Bu ileti panelin giriş sayfasındaki istek üzerine gönderildi.", RETRY)
    return {"sent": True}


def a_notify_event(p):
    """Panelden gelen olaylar (şimdilik yalnızca giriş)."""
    if p.get("kind") != "login":
        raise HelperError("gecersiz olay")
    user = re.sub(r"[^A-Za-z0-9_.-]", "", str(p.get("user", "")))[:64]
    ip = re.sub(r"[^0-9A-Fa-f.:]", "", str(p.get("ip", "")))[:64]
    if not ip:   # nginx'ten gelen her girişin adresi vardır; adressiz giriş yalnızca root'un çalıştırdığı canlı doğrulamadır
        return {"queued": False}
    ua = re.sub(r"[\r\n]", " ", str(p.get("ua", "")))[:200]
    send_async("login", f"Panele giriş: {user} ({ip})",
               f"Kullanıcı : {user}\nIP adresi : {ip}\nTarayıcı  : {ua}\n"
               f"Zaman     : {time.strftime('%d.%m.%Y %H:%M:%S')}\n\n"
               "Bu girişi sen yapmadıysan hemen şifreni ve 2FA anahtarını değiştir,\n"
               "Güvenlik sayfasından açık oturumları kapat.")
    return {"queued": True}


ACTIONS = {
    "notify_get": (a_notify_get, "free"),
    "notify_save": (a_notify_save, "lock"),
    "notify_test": (a_notify_test, "free"),
    "notify_check": (a_notify_check, "free"),
    "notify_event": (a_notify_event, "free"),
    "account_mail": (a_account_mail, "free"),
}
