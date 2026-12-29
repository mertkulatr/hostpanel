"""E-posta bildirimleri: SMTP ayarları, test, olay bildirimleri ve saatlik sağlık kontrolleri.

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
from email.utils import formatdate, make_msgid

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
    "service": "Bir servis durduğunda",
    "usage": "Bir alan adı ya da sunucu CPU, bellek veya ağ sınırını aştığında (sınırlar Görev yöneticisi sayfasında)",
    "memory": "Ana makine (VMware) sunucunun belleğinin önemli bir kısmını geri aldığında",
    "backup": "Otomatik veya uzak yedek başarısız olduğunda",
    "quota": "Bir site disk kotasına yaklaştığında veya dolduğunda (site sahibine de gider)",
    "mail": "Bir posta kutusu veya alan adı günlük gönderim sınırına yaklaştığında",
    "attack": "Bir site saldırı altındayken",
    "logarc": "İmzalı log arşivi paketlenemediğinde, damgalanamadığında veya bozulduğunda",
    "update": "Yeni Hostpanel sürümü çıktığında",
    "login": "Panele her giriş yapıldığında",
}
DEFAULTS = {"enabled": False, "to": [], "events": {k: k != "login" for k in EVENTS}, "disk_pct": 10,
            "smtp": {"host": "", "port": 587, "security": "starttls", "user": "", "password": "",
                     "from": "", "verify": True}}
_LOCK = threading.Lock()


def load_conf():
    try:
        c = json.loads(CONF_FILE.read_text())
    except (OSError, ValueError):
        c = {}
    out = json.loads(json.dumps(DEFAULTS))
    out.update({k: v for k, v in c.items() if k in out and k not in ("smtp", "events")})
    out["smtp"].update(c.get("smtp") or {})
    out["events"].update(c.get("events") or {})
    return out


def _jload(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _host():
    return PANEL_DOMAIN or socket.gethostname()


# ---------------- gönderim ----------------

def _send(cfg, subject, body, to=None, footer=None):
    s = cfg["smtp"]
    to = to or cfg.get("to")
    if not s.get("host") or not to:
        raise HelperError("SMTP sunucusu veya alıcı tanımlı değil")
    ctx = ssl.create_default_context()
    if not s.get("verify", True):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    msg = EmailMessage()
    msg["Subject"] = f"[Hostpanel {_host()}] {subject}"
    msg["From"] = s.get("from") or s.get("user")
    msg["To"] = ", ".join(to)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=(s.get("from") or "hostpanel@localhost").split("@")[-1])
    url = f"https://{PANEL_DOMAIN}/" if PANEL_DOMAIN else ""
    if footer is None:
        footer = "Bu bildirimleri panelde Ayarlar > Bildirimler bölümünden değiştirebilirsin.\n"
    msg.set_content(f"{body}\n\n--\nHostpanel · {_host()}\n{url}\n{footer}")
    try:
        if s.get("security") == "ssl":
            cli = smtplib.SMTP_SSL(s["host"], int(s["port"]), timeout=20, context=ctx)
        else:
            cli = smtplib.SMTP(s["host"], int(s["port"]), timeout=20)
            cli.ehlo()
            if s.get("security") == "starttls":
                cli.starttls(context=ctx)
                cli.ehlo()
        try:
            if s.get("user"):
                cli.login(s["user"], s.get("password", ""))
            cli.send_message(msg)
        finally:
            try:
                cli.quit()
            except (smtplib.SMTPException, OSError):
                pass
    except smtplib.SMTPAuthenticationError:
        raise HelperError("SMTP kullanıcı adı veya şifresi hatalı")
    except (smtplib.SMTPException, ssl.SSLError, OSError) as e:
        raise HelperError(f"SMTP hatası: {type(e).__name__}: {e}"[:300])


def _record(kind, subject, ok, error=""):
    with _LOCK:
        log = _jload(LOG_FILE, [])
        log.append({"ts": int(time.time()), "kind": kind, "subject": subject, "ok": ok, "error": error})
        atomic(LOG_FILE, json.dumps(log[-50:]), 0o600)


def send(kind, subject, body, cfg=None):
    """Ayarlara göre gönderir; hata yükseltmez (sonuç geçmişe yazılır)."""
    cfg = cfg or load_conf()
    if not cfg.get("enabled") or not cfg["events"].get(kind, False):
        return False
    try:
        _send(cfg, subject, body)
        _record(kind, subject, True)
        return True
    except HelperError as e:
        _record(kind, subject, False, str(e))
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
    """Belirli alıcılara (ör. site sahibi müşteri) gönderir; SMTP ve olay açık olmalı. Hata yükseltmez."""
    cfg = load_conf()
    to = [x for x in (to or []) if isinstance(x, str) and EMAIL_RE.fullmatch(x)]
    if not to or not cfg.get("enabled") or not cfg["events"].get(kind, False):
        return False
    try:
        _send(cfg, subject, body, to=to, footer=footer)
        _record(kind, f"{subject} -> {', '.join(to)}", True)
        return True
    except HelperError as e:
        _record(kind, f"{subject} -> {', '.join(to)}", False, str(e))
        return False


def send_once(kind, key, to, subject, body):
    """send_to, aynı anahtar için bir kez."""
    with _LOCK:
        if key in _jload(STATE_FILE, {}):
            return False
    if not send_to(kind, to, subject, body, footer="Bu e-posta barındırma panelinizin SSL hatırlatmasıdır.\n"):
        return False
    with _LOCK:
        st = _jload(STATE_FILE, {})
        st[key] = int(time.time())
        atomic(STATE_FILE, json.dumps(st), 0o600)
    return True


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
    has_pw = bool(c["smtp"].get("password"))
    c["smtp"]["password"] = ""
    c["smtp"]["has_password"] = has_pw
    return {"conf": c, "events": EVENTS, "log": list(reversed(_jload(LOG_FILE, [])))[:30]}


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
    s = p.get("smtp") or {}
    host = str(s.get("host", "")).strip()
    if host and not HOST_RE.fullmatch(host):
        raise HelperError("SMTP sunucusu geçersiz")
    if c["enabled"] and not host:
        raise HelperError("SMTP sunucusu gerekli")
    sec = s.get("security", "starttls")
    if sec not in ("starttls", "ssl", "none"):
        raise HelperError("gecersiz guvenlik")
    frm = str(s.get("from", "")).strip()
    if frm and not EMAIL_RE.fullmatch(frm):
        raise HelperError("gönderen adresi geçersiz")
    user = str(s.get("user", "")).strip()[:200]
    if c["enabled"] and not (frm or EMAIL_RE.fullmatch(user or "")):
        raise HelperError("gönderen adresi gerekli")
    pw = s.get("password")
    smtp = {"host": host, "port": check_int(s.get("port", 587), 1, 65535, "port"), "security": sec,
            "user": user, "from": frm, "verify": bool(s.get("verify", True)),
            "password": c["smtp"].get("password", "")}
    if isinstance(pw, str) and pw:
        smtp["password"] = pw[:500]
    if s.get("clear_password"):
        smtp["password"] = ""
    c["smtp"] = smtp
    atomic(CONF_FILE, json.dumps(c), 0o600)
    return {"saved": True}


def a_notify_test(p):
    c = load_conf()
    subject = "Test bildirimi"
    try:
        _send(c, subject, "Bu bir test e-postasıdır. Bildirim ayarların çalışıyor.")
    except HelperError as e:
        _record("test", subject, False, str(e))
        raise
    _record("test", subject, True)
    return {"sent_to": c["to"]}


def a_notify_check(p):
    return run_checks()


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
}
