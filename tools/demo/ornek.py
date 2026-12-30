"""Canlı demonun örnek verileri. Helper'ın yerine geçer: gerçek sunucudan hiçbir şey okunmaz.

Alan adları .example (RFC 2606), IP adresleri belgeleme aralıklarındandır (RFC 5737); kimseye ait değildir.
"""
import datetime as dt
import hashlib
import math
import random
import time

random.seed(7)
NOW = int(time.time())
G, M, H, D = 1024 ** 3, 1024 ** 2, 3600, 86400
IP, IP2, HOST, PANEL, POSTA = "203.0.113.10", "203.0.113.11", "sunucu1.hosting.example", "panel.hosting.example", "posta.hosting.example"
SITES = [f"{x}.example" for x in ("ornekmagaza", "kahveduragi", "egemimarlik", "minikatolye", "lezzetdefteri", "dogarotasi", "atlasyazilim", "mavikitap")]
DISK = [2310, 840, 1260, 420, 1910, 960, 610, 1480]
CPU = [14.2, 6.1, 2.3, 0.8, 8.7, 1.6, 3.4, 2.9]
OWNER = ["elif", "kahve", "ege", "elif", "lezzet", "doga", "atlas", None]
WP = {0, 1, 4, 5, 7}
IPS = ["198.51.100.24", "198.51.100.61", "192.0.2.15", "192.0.2.88", "198.51.100.140", "192.0.2.201"]
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/141.0 Safari/537.36"
short = lambda d: d.split(".")[0]  # noqa: E731
idx = lambda d: SITES.index(d) if d in SITES else 0  # noqa: E731
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()  # noqa: E731


def dbs(i):
    names = [f"{short(SITES[i])[:12]}_{'wp' if i in WP else 'app'}"] + ([f"{short(SITES[i])[:12]}_stok"] if i % 3 == 0 else [])
    return [{"name": n, "user": n, "size": DISK[i] * M // (9 + 20 * k), "tables": 42 - 25 * k, "site": SITES[i]} for k, n in enumerate(names)]


def site(i):
    d = SITES[i]
    return {"domain": d, "php": ["8.4", "8.3"][i % 2], "ssl": i != 3, "ssl_expires": NOW + (84 - i * 9) * D if i != 3 else None, "disk": DISK[i] * M,
            "dbs": len(dbs(i)), "ftp": [2, 1, 1, 0, 1, 0, 2, 0][i], "created": NOW - (200 - i * 9) * D, "auto_backup": i != 6, "suspended": False,
            "aliases": int(i == 0), "alias_names": ["magaza.example"] if i == 0 else [], "quota_mb": [10240, 2560, 5120, 2048, 5120, 5120, 5120, 0][i],
            "usage": DISK[i] * M, "over_quota": False}


def site_get(p):
    i = idx(p["domain"])
    s, d = site(i), SITES[i]
    names = [d, "www." + d]
    return {**s, "user": "s_" + sha(d)[:10], "ini": {"memory_limit": "256M", "upload_max_filesize": "64M"} if i == 0 else {}, "block_exec": True,
            "ssl": {"san": names, "www": True, "issuer": "Let's Encrypt (R12)"} if s["ssl"] else None,
            "custom": "client_max_body_size 64m;\n", "versions": ["8.1", "8.2", "8.3", "8.4"], "dbs": [{"name": x["name"], "user": x["user"]} for x in dbs(i)],
            "backup": {"auto": s["auto_backup"], "keep": 7},
            "cron": [{"id": "c1", "schedule": "*/5 * * * *", "sched": "*/5 * * * *", "command": f"php{s['php']} /public_html/wp-cron.php", "enabled": True, "note": "WordPress görevleri"},
                     {"id": "c2", "schedule": "30 3 * * *", "sched": "30 3 * * *", "command": f"php{s['php']} /public_html/rapor.php", "enabled": True, "note": "Gece raporu"}] if i in WP else [],
            "aliases": [{"name": a, "mode": "alias", "ssl": True} for a in s["alias_names"]], "usage_parts": {"files": int(DISK[i] * M * .7), "dbs": sum(x["size"] for x in dbs(i)), "backups": int(DISK[i] * M * .18)},
            "quota_level": 0, "suspended_at": None, "suspend_note": "", "protected": [{"id": "k1", "path": "/yonetim", "users": ["editor", "muhasebe"]}] if i == 0 else [],
            "pool": {"max_children": 8, "idle_timeout": 20, "max_requests": 500, "request_timeout": 0}, "cert_names": names if s["ssl"] else [],
            "web": {"gzip": True, "cache": True, "headers": True, "hsts": s["ssl"]}}


SERVICES = ["nginx", "mariadb", "php8.3-fpm", "php8.4-fpm", "hostpanel", "hostpanel-helper", "fail2ban", "ssh", "cron", "ufw", "postfix", "dovecot", "rspamd", "hostpanel-webmail", "hostpanel-ftp"]
UPD = {"count": 3, "security": 1, "packages": [{"name": "openssl", "security": True}, {"name": "libgd3", "security": False}, {"name": "tzdata", "security": False}], "reboot": False}


def status(p):
    return {"hostname": HOST, "os": "Ubuntu 24.04 LTS", "kernel": "6.8.0-generic", "uptime": 47 * D + 6 * H, "load": [0.84, 0.71, 0.66], "cpus": 8, "cpu": 18.0,
            "mem_total": 16 * G, "mem_avail": int(9.3 * G), "mem_host": 0, "mem_host_high": False, "swap_total": 2 * G, "swap_free": 2 * G, "disk_total": 480 * G,
            "disk_free": 331 * G, "services": [{"name": n, "state": "active", "actions": [] if n in ("ssh", "ufw", "hostpanel-helper") else ["reload", "restart"] if n in ("nginx", "php8.3-fpm", "php8.4-fpm") else ["restart"]} for n in SERVICES],
            "updates": UPD, "containers": None, "time": NOW}


def metrics(p):
    week = p.get("range") == "7d"
    n, span = (168, 7 * D) if week else (144, D)
    pts = []
    for i in range(n):
        x = i / (n - 1)
        day = 0.5 + 0.5 * math.sin((x * (7 if week else 1) - 0.3) * 2 * math.pi)
        r = random.random()
        pts.append({"t": NOW - span + i * span // n, "cpu": 7 + 16 * day + 7 * r, "cpu_max": 30, "mem": 37 + 5 * day + r, "disk": 30.4 + 0.6 * x, "load": 0.5 + day * .6,
                    "rx": (1.1 + 3.2 * day + 1.3 * r) * 1e5, "tx": (4 + 13 * day + 4 * random.random()) * 1e5})
    s = {k: {"avg": sum(q[k] for q in pts) / n, "max": max(q[k] for q in pts), "last": pts[-1][k]} for k in ("cpu", "mem", "disk", "load", "rx", "tx")}
    return {"range": p.get("range", "24h"), "start": NOW - span, "end": NOW, "points": pts, "summary": s, "samples": n * 2, "step": span // n}


JOBS = [("ssl", "SSL sertifikası: mavikitap.example", 7, 9), ("backup", "Yedek: ornekmagaza.example", 0, 64), ("transfer", "Aktarım: egemimarlik.example", 2, 150),
        ("wp", "WordPress kurulumu: lezzetdefteri.example", 4, 300), ("backup", "Yedek: kahveduragi.example", 1, 420), ("clone", "Kopyalama: atlasyazilim.example", 6, 900),
        ("ssl", "SSL sertifikası: dogarotasi.example", 5, 1500), ("backup", "Yedek: lezzetdefteri.example", 4, 1860), ("ssl", "SSL sertifikası: kahveduragi.example", 1, 4300)]
LOG = {"ssl": ["alan adı {d} -> " + IP, "Let's Encrypt doğrulaması başladı", "sertifika alındı: {d}, www.{d}", "nginx yeniden yüklendi", "tamam"],
       "backup": ["{d} dosyaları paketleniyor", "veritabanları dışa aktarılıyor", "yedek yazıldı", "7 yedekten eskisi silindi", "tamam"],
       "wp": ["veritabanı oluşturuldu", "WordPress indirildi", "sağlama toplamı doğrulandı", "yönetici hesabı açıldı", "tamam"]}


def jobs(p=None):
    return [{"id": sha(t)[:16], "kind": k, "title": t, "domain": SITES[i], "status": "done", "started": NOW - m * 60, "finished": NOW - m * 60 + 14 + i * 5} for k, t, i, m in JOBS]


def job(p):
    j = next(x for x in jobs() if x["id"] == p["id"])
    lines = LOG.get(j["kind"]) or ["kaynak hazırlanıyor", "dosyalar kopyalanıyor", "veritabanı kopyalanıyor", "ayarlar uygulanıyor", "tamam"]
    return {**j, "log": [time.strftime("%H:%M:%S ", time.localtime(j["started"] + n * 3)) + x.format(d=j["domain"]) for n, x in enumerate(lines)], "result": {}}


def live(p=None):
    s = [{"d": d, "cpu": CPU[i], "db": round(CPU[i] * .35, 1), "mem": int((40 + CPU[i] * 17) * M), "mem_pct": 1, "rx": int(CPU[i] * 9000), "tx": int(CPU[i] * 61000), "req": round(CPU[i] * 2.6, 1),
          "out": int(CPU[i] * 700), "io": 0, "procs": 2, "disk": {"files": DISK[i] * M, "dbs": DISK[i] * M // 9, "backups": DISK[i] * M // 2, "sum": int(DISK[i] * M * 1.6)}} for i, d in enumerate(SITES)]
    sv = [("mariadb", 6.4, 1480, 9e5), ("php8.4-fpm", 14.1, 910, 2e5), ("php8.3-fpm", 5.2, 520, 1e5), ("nginx", 1.9, 96, 6e5), ("rspamd", 0.7, 210, 2e4), ("dovecot", 0.5, 88, 9e4), ("postfix", 0.2, 34, 4e4),
          ("hostpanel", 0.4, 120, 1e4), ("hostpanel-webmail", 0.3, 74, 1e4), ("fail2ban", 0.1, 42, 0)]
    pr = [("mariadbd", "mysql", 1204), ("php-fpm: ornekmagaza", "s_ornek", 48211), ("php-fpm: lezzetdefteri", "s_lezzet", 48307), ("nginx: worker", "www-data", 981), ("rspamd", "_rspamd", 1410), ("uvicorn", "hostpanel", 1522), ("dovecot/imap", "vmail", 50211)]
    return {"t": NOW, "ncpu": 8, "cpu": 27.0, "steal": 0.0, "cores": [27] * 8, "load": [1.12, .9, .8], "mem": {"total": 16 * G, "avail": int(9.2 * G), "cached": 5 * G, "host": 0, "host_high": False, "swap_total": 2 * G, "swap_used": 0},
            "net": {"rx": 700000, "tx": 3200000}, "disk": {"read": 2000000, "write": 5000000, "busy": 9, "total": 480 * G, "free": 331 * G}, "sites": s,
            "services": [{"n": n, "cpu": c, "mem": m * M, "io": int(io)} for n, c, m, io in sv],
            "procs": [{"n": n, "u": u, "pid": pid, "cpu": round(13.1 / (k + 1), 1), "mem": (1480 >> k) * M} for k, (n, u, pid) in enumerate(pr)], "nproc": 214}


def usage(p):
    k = 7 if p.get("range") == "7d" else 1
    return {"limits": {"cpu": 50, "mem": 30, "mbit": 50, "minutes": 15, "server_cpu": 90, "server_mem": 90},
            "history": [{"d": d, "cpu": CPU[i] * .7, "cpu_max": CPU[i] * 3, "mem": (40 + CPU[i] * 14) * M, "mem_max": (60 + CPU[i] * 22) * M, "rx": int(CPU[i] * 3e7) * k, "tx": int(CPU[i] * 4e8) * k,
                         "out": int(CPU[i] * 4e6) * k, "req": int(CPU[i] * 9100) * k} for i, d in enumerate(SITES)], "events": [], "notify": True, "sites": 8, "ready": True}


def firewall(p):
    return {"mode": "auto", "level": "normal", "counters": {"engelli": 48210, "hiz": 9134, "baglanti": 1720, "bozuk": 312}, "allow": [{"net": "198.51.100.0/24", "show": "198.51.100.0/24", "note": "ofis", "ts": NOW}], "trust": [],
            "deny": [{"net": "203.0.113.77/32", "show": "203.0.113.77", "note": "spam gönderiyordu", "ts": NOW, "until": 0}],
            "auto": [{"net": f"{a}/32", "show": a, "until": NOW + m * 60} for a, m in (("192.0.2.44", 10), ("192.0.2.118", 55), ("203.0.113.9", 8))], "auto_count": 36,
            "sites": {SITES[0]: {"since": NOW - 240, "until": 0, "by": "auto"}},
            "events": [{"ts": NOW - 240, "kind": "site", "text": f"{SITES[0]} saldırı altında (412 istek/sn); tarayıcı doğrulaması açıldı"}, {"ts": NOW - 200, "kind": "ban", "text": "192.0.2.44 10 dk engellendi (30 sn içinde 80 aşırı istek)"}],
            "live": {"rps": 438, "sites": {SITES[0]: 412, SITES[1]: 14, SITES[4]: 9, SITES[7]: 3}, "top": [["192.0.2.44", 812], ["192.0.2.118", 640], ["203.0.113.9", 388]], "error": "", "ts": NOW},
            "ports": [{"port": x, "proto": "tcp", "action": "ALLOW", "src": "", "note": n, "locked": True} for x, n in (("22", "SSH"), ("80", "HTTP"), ("443", "HTTPS"), ("25", "SMTP"), ("587", "Posta gönderimi"), ("993", "IMAP"))],
            "limits": {"req": 30, "burst": 200, "conn": 150, "newconn": 50, "nburst": 200, "open": 250, "site": 150}, "names": SITES}


def logarc(p):
    days = []
    for i in range(1, 15):
        d = (dt.date.today() - dt.timedelta(days=i)).isoformat()
        days.append({"day": d, "sha": sha(d), "size": int((41 + i * 1.7) * M), "lines": 812344 - i * 21877, "warn": 0, "stamp": {"ts": NOW - (i - 1) * D - H * 5, "serial": "1", "ok": True, "err": ""}, "remote": NOW - (i - 1) * D - H * 4, "cover": None})
    return {"conf": {"enabled": True, "keep_days": 730, "remote": True, "tsa": {"enabled": True, "user": "100000", "has_password": True}}, "keep_min": 365, "keep_max": 730, "days": days, "problems": [], "size": int(9.4 * G), "total": 214,
            "remote": {"type": "sftp", "host": "yedek.hosting.example", "path": "/yedek-log"}, "errors": {}, "verify": {"ts": NOW - 3 * H, "days": 214, "stamped": 214, "full": True, "bad": []},
            "first": (dt.date.today() - dt.timedelta(days=214)).isoformat(), "off": "", "today": 38 * M, "pending": 0}


# ---------------- e-posta ----------------

MAILS = SITES[:3] + [SITES[4], SITES[6]]
BOX = {0: [("elif", "Elif Örnek", 2210, 8412, 38), ("siparis", "Sipariş", 910, 5120, 121), ("muhasebe", "Muhasebe", 430, 1904, 12), ("destek", "Müşteri Destek", 1705, 6031, 64)],
       1: [("merhaba", "Kahve Durağı", 320, 1480, 9), ("rezervasyon", "Rezervasyon", 96, 612, 21)], 2: [("proje", "Proje Ofisi", 1820, 3310, 17), ("info", "Bilgi", 74, 402, 3)],
       4: [("yazi", "Yazı İşleri", 640, 2205, 26), ("reklam", "Reklam", 118, 530, 247)], 6: [("info", "Atlas Yazılım", 512, 1988, 14), ("faturalar", "Faturalar", 260, 940, 5)]}


def boxes(d):
    return [{"username": f"{u}@{d}", "name": n, "active": True, "quota": 5 * G, "quota_used": q * M, "messages": m, "last_login": NOW - 700 * (k + 1), "daily_limit": 0, "sent_today": s, "limit": 300, "held": False,
             "twofa": k == 0, "recovery": k < 2} for k, (u, n, q, m, s) in enumerate(BOX.get(idx(d), []))]


def mail_domains(p=None):
    return [{"domain": d, "active": True, "mailboxes": len(boxes(d)), "pending": False, "max_mailboxes": 10, "aliases": len(aliases({"domain": d})), "quota_used": sum(b["quota_used"] for b in boxes(d)), "quota": 20 * G,
             "def_quota": 2 * G, "max_quota_mbox": 10 * G, "daily_limit": 0, "description": ""} for d in MAILS]


def aliases(p):
    b = boxes(p["domain"])
    return [{"id": 1, "address": "iletisim@" + p["domain"], "goto": b[0]["username"], "active": True}] if len(b) > 1 else []


def mail_dns(p):
    d = p["domain"]
    r = [("A", POSTA, IP), ("MX", d, "10 " + POSTA), ("TXT", d, f"v=spf1 mx a:{POSTA} -all"), ("TXT", "hp._domainkey." + d, "v=DKIM1; k=rsa; p=ORNEK-DEMO-ANAHTARI"), ("TXT", "_dmarc." + d, "v=DMARC1; p=quarantine"),
         ("CNAME", "autodiscover." + d, POSTA), ("CNAME", "autoconfig." + d, POSTA)]
    return {"records": [{"type": t, "name": n, "value": v, "current": v, "ok": True} for t, n, v in r], "dkim": True, "hostname": POSTA}


LIM = {"box_daily": 300, "box_hourly": 100, "domain_daily": 2000, "warn_pct": 80, "burst_rcpt": 60, "burst_min": 10, "burst_hold": 60}


def usage_row(b, k):
    t = b["sent_today"]
    return {"box": b["username"], "today": t, "hour": t // 9, "msgs": int(t * .8), "blocked": 0, "week": [int(t * x) for x in (.7, .9, 1.1, .4, .3, 1.2, 1)], "limit": 300, "pct": 100 * t // 300, "level": int(t > 240), "hold": None, "trusted": False}


def mail_usage(p=None):
    bs = [usage_row(b, 0) for d in MAILS for b in boxes(d)]
    ds = []
    for d in MAILS:
        t = sum(b["today"] for b in bs if b["box"].endswith("@" + d))
        ds.append({"domain": d, "today": t, "hour": t // 9, "msgs": int(t * .8), "blocked": 0, "week": [int(t * x) for x in (.7, .9, 1.1, .4, .3, 1.2, 1)], "limit": 2000, "pct": t // 20, "level": 0})
    return {"boxes": sorted(bs, key=lambda b: -b["today"]), "domains": ds, "limits": LIM}


def mail_rows(d=None):
    out = []
    for k in range(40):
        dm = MAILS[(k * 3) % len(MAILS)] if not d else d
        b = boxes(dm)[k % len(boxes(dm))]["username"]
        ext = ["ayse@musteri.example", "bilgi@tedarik.example", "deniz@posta.example", "can@ajans.example"][k % 4]
        inn = k % 3 == 1
        st, dsn, det, why = ("sent", "2.0.0", "250 2.0.0 OK queued", None)
        if k == 6:
            st, dsn, det, why = ("deferred", "4.4.1", "connect to mx.tedarik.example: Connection timed out", {"title": "Karşı sunucuya ulaşılamıyor", "tip": "Kendiliğinden yeniden denenir; 5 gün içinde ulaşamazsa gönderene geri döner."})
        if k == 13:
            st, dsn, det, why = ("bounced", "5.1.1", "550 5.1.1 User unknown", {"title": "Alıcı adresi yok", "tip": "Adres yanlış yazılmış ya da kutu kapatılmış."})
        out.append({"ts": NOW - 300 - k * 1370, "qid": "4d" + sha(f"q{k}")[:12].upper(), "from": ext if inn else b, "to": b if inn else ext, "orig": "", "user": "" if inn else b, "client": IPS[k % 6], "size": 4200 + k * 3170,
                    "relay": "dovecot-lmtp" if inn else "mx." + ext.split("@")[1], "dsn": dsn, "status": st, "detail": det, "dir": "in" if inn else "out", "why": why})
    return out


def mail_log(p):
    r = [x for x in mail_rows(p.get("domain")) if not p.get("status") or x["status"] == p["status"]]
    a = mail_rows(p.get("domain"))
    return {"rows": r, "total": len(r), "counts": {s: sum(x["status"] == s for x in a) for s in ("sent", "deferred", "bounced", "rejected")}, "hours": p.get("hours", 24)}


def problems(p):
    r = [("reklam@lezzetdefteri.example", "ileti", "alici-yok", "gonderen", "Alıcı adresi yok", "Adres yanlış yazılmış ya da kutu kapatılmış. Listeden çıkar; tekrarlarsa adresin itibarı düşer.", 4, "550 5.1.1 User unknown"),
         ("muhasebe@ornekmagaza.example", "giris", "yanlis-sifre", "kutu", "Şifre yanlış", "Telefondaki posta uygulamasında eski şifre kayıtlı kalmış olabilir. Uygulamadaki şifreyi güncelle.", 11, "Password mismatch"),
         ("info@egemimarlik.example", "ileti", "ulasilamiyor", "karsi", "Karşı sunucuya ulaşılamıyor", "Kendiliğinden yeniden denenir, işlem gerekmez.", 2, "Connection timed out")]
    rows = [{"box": b, "kind": k, "code": c, "side": s, "title": t, "tip": tip, "n": n, "last": NOW - 1800 * (i + 1), "first": NOW - 2 * D,
             "samples": [{"ts": NOW - 1800 * (i + 1), "n": n, "peer": "ayse@musteri.example", "detail": det, "proto": "IMAP" if k == "giris" else "SMTP (25)", "ip": IPS[i]}]} for i, (b, k, c, s, t, tip, n, det) in enumerate(r)]
    dom, bx = p.get("domain"), p.get("box")
    rows = [x for x in rows if (not dom or x["box"].endswith("@" + dom)) and (not bx or x["box"] == bx)]
    return {"now": [], "rows": rows, "total": len(rows), "days": p.get("days", 7)}


def box_report(p):
    b = next(b for d in MAILS for b in boxes(d) if b["username"] == p["box"])
    d = p["box"].split("@")[1]
    rows = [{"ts": x["ts"], "qid": x["qid"], "size": x["size"], "from": x["from"], "ip": x["client"], "client": x["client"], "old": False, "rcpt": [{"addr": x["to"], "to": x["to"], "status": x["status"], "detail": x["detail"], "why": x["why"]}]}
            for x in mail_rows(d) if x["from"] == p["box"]]
    return {"box": p["box"], "days": p.get("days", 1), "status": {"sent": b["sent_today"] - 1, "deferred": 1}, "domains": [["musteri.example", 21, 21], ["posta.example", 14, 14], ["tedarik.example", 3, 2]], "ips": [{"ip": IPS[0], "n": 30, "last": NOW - 900}, {"ip": IPS[3], "n": 8, "last": NOW - 9000}],
            "total": b["sent_today"], "rows": rows, "usage": usage_row(b, 0), "hold": None, "trusted": False, "active": True, "twofa": b["twofa"], "name": b["name"],
            "hours": [{"t": NOW - (47 - k) * H, "n": int(6 + 5 * math.sin(k / 3.8)) if 8 < (k % 24) < 22 else 0, "blocked": 0} for k in range(48)], "limits": LIM, "domain": d, "past": [], "queued": 1, "problems": problems({"box": p["box"]})["rows"]}


# ---------------- olay kayıtları ----------------

def events(p):
    v, dom = p.get("view"), p.get("domain")
    who = [("ornekyonetici", "")] + [(o, d) for o, d in zip(OWNER, SITES) if o]
    rows = []
    for k in range(28):
        t, ip = NOW - 400 - k * 2900, IPS[k % 6]
        u, d = who[k % len(who)]
        d = dom or d or SITES[0]
        if dom:
            u = OWNER[idx(dom)] or "ornekyonetici"
        bs = boxes(d if d in MAILS else MAILS[k % 5])
        base = {"id": k + 1, "ts": t, "kind": v, "ok": 1, "user": u, "domain": d, "ip": ip, "lip": "", "proto": "panel", "detail": "", "sess": "", "end": None, "bin": None, "bout": None, "why": None}
        if v == "oturum":
            bad = k in (4, 11)
            rows.append({"ts": t, "end": None if bad or not k else t + 2400, "user": u, "ip": ip, "detail": "login" if bad else "" if not k else "kapatıldı", "ua": UA, "seen": 0 if bad else t + 2300, "ok": 0 if bad else 1, "via": ""})
        elif v == "dosya":
            a, x = [("file_upload", "public_html/gorseller/vitrin.webp"), ("file_write", "public_html/wp-config.php"), ("file_mkdir", "public_html/yedek"), ("file_download", "public_html/rapor.pdf"), ("file_delete", "public_html/eski.zip"), ("file_rename", "public_html/taslak.html, public_html/index.html")][k % 6]
            rows.append({**base, "action": a, "detail": x, "proto": "FTP" if k % 4 == 1 else "panel"})
        elif v == "ftp":
            a, x, n = [("login", "", None), ("file_upload", "/public_html/tema/style.css", 48211), ("file_upload", "/public_html/gorseller/urun-12.webp", 212004), ("file_download", "/public_html/.htaccess", 912)][k % 4]
            rows.append({**base, "user": "ftp_" + short(d)[:10], "action": a, "detail": x, "bin": n if a == "file_upload" else None, "bout": n if a == "file_download" else None, "proto": "FTPS", "lip": IP, "end": t + 1500 if a == "login" else None})
        elif v == "eposta":
            bad = k == 5
            rows.append({**base, "user": bs[k % len(bs)]["username"], "action": "login", "proto": ["IMAP", "Webmail", "Submission"][k % 3], "lip": IP, "ok": 0 if bad else 1, "end": t + 1900 if k else None, "bin": 21400 * (k + 1), "bout": 812000 * (k + 1), "detail": "2 ileti",
                         "why": {"title": "Şifre yanlış", "tip": "Uygulamadaki kayıtlı şifreyi güncelle."} if bad else None})
        elif v == "mesaj":
            m = mail_rows(d if d in MAILS else None)[k]
            rows.append({"id": k + 1, "qid": m["qid"], "ts": m["ts"], "end": m["ts"] + 2, "proto": "SMTP" if m["dir"] == "in" else "Submission", "ip": m["client"], "user": m["user"], "msgid": f"<{sha(m['qid'])[:18]}@{m['from'].split('@')[1]}>", "mfrom": m["from"], "size": m["size"],
                         "rcpt": [{"mid": k + 1, "ts": m["ts"], "addr": m["to"], "orig": "", "relay": m["relay"], "dsn": m["dsn"], "status": m["status"], "detail": m["detail"], "n": 1, "why": m["why"]}]})
        elif v == "sistem":
            a, ch, s = [("backup", "admin", "Gece yedekleri tamamlandı"), ("ssl", "customer", "SSL sertifikan yenilendi"), ("dogrulama", "security", "Doğrulama kodun"), ("mailbox", "customer", "Posta kutun %90 doldu")][k % 4]
            rows.append({**base, "action": a, "proto": ch, "user": bs[0]["username"], "lip": "bildirim@hosting.example", "subject": s, "error": "", "teslim": {"status": "sent", "detail": "250 OK"}})
        else:
            a, x = [("site_create", d), ("backup_create", d), ("ssl_issue", d), ("db_create", dbs(idx(d))[0]["name"]), ("site_php", d + " 8.4"), ("cron_add", d)][k % 6]
            rows.append({**base, "action": a, "detail": x})
    return {"rows": rows, "total": len(rows), "page": 1, "pages": 1}


# ---------------- dosyalar, istatistik, yedek ----------------

TREE = {"": [("public_html", 0), ("logs", 0), ("yedek", 0)], "logs": [("access.log", 812000), ("error.log", 9120)], "yedek": [("eski-tema.zip", 4812000)],
        "public_html": [("gorseller", 0), ("wp-admin", 0), ("wp-content", 0), ("wp-includes", 0), (".htaccess", 612), ("index.php", 405), ("robots.txt", 112), ("wp-config.php", 3120), ("rapor.php", 2210)],
        "public_html/gorseller": [("logo.svg", 2140), ("vitrin.webp", 188400), ("urun-12.webp", 212004)], "public_html/wp-content": [("plugins", 0), ("themes", 0), ("uploads", 0), ("index.php", 28)],
        "public_html/wp-content/themes": [("ornek-tema", 0)], "public_html/wp-content/themes/ornek-tema": [("style.css", 48211), ("functions.php", 9120), ("index.php", 1804)],
        "public_html/wp-content/plugins": [("stok-takip", 0)], "public_html/wp-content/uploads": [("2026", 0)]}
TEXT = {"logo.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><rect width="40" height="40" rx="10" fill="#4f46e5"/></svg>\n', "index.html": "<!doctype html>\n<html lang=\"tr\">\n<head><meta charset=\"utf-8\"><title>Örnek site</title></head>\n<body><h1>Merhaba</h1></body>\n</html>\n",
        "robots.txt": "User-agent: *\nDisallow: /wp-admin/\nAllow: /wp-admin/admin-ajax.php\n", ".htaccess": "# Bu sunucuda nginx çalışır; kurallar Nginx sekmesinden yazılır.\n",
        "index.php": "<?php\n/**\n * Örnek site giriş dosyası (demo)\n */\ndefine('WP_USE_THEMES', true);\nrequire __DIR__ . '/wp-blog-header.php';\n",
        "wp-config.php": "<?php\n// Demo dosyası: gerçek bağlantı bilgisi içermez\ndefine('DB_NAME', 'ornek_wp');\ndefine('DB_USER', 'ornek_wp');\ndefine('DB_PASSWORD', '********');\ndefine('DB_HOST', 'localhost');\n\n$table_prefix = 'wp_';\ndefine('WP_DEBUG', false);\n",
        "rapor.php": "<?php\n$dun = date('Y-m-d', strtotime('-1 day'));\n$satir = siparis_ozeti($dun);\nprintf(\"%s: %d sipariş, %.2f TL\\n\", $dun, $satir['adet'], $satir['tutar']);\n",
        "style.css": "/*\nTheme Name: Örnek Tema\n*/\n:root { --ana: #4f46e5; }\nbody { margin: 0; font-family: system-ui, sans-serif; }\n.vitrin { display: grid; gap: 1rem; }\n", "functions.php": "<?php\nadd_action('after_setup_theme', function () {\n    add_theme_support('post-thumbnails');\n});\n"}


def file_op(p):
    path = (p.get("path") or "").strip("/")
    tree = TREE if idx(p["domain"]) in WP else {**TREE, "public_html": [("gorseller", 0), (".htaccess", 612), ("index.html", 1840), ("rapor.php", 2210), ("robots.txt", 112), ("style.css", 9120)]}
    if p["op"] == "read":
        n = path.rsplit("/", 1)[-1]
        t = TEXT.get(n, "")
        return {"path": path, "name": n, "content": t, "text": t, "size": len(t.encode()), "mtime": NOW - 3 * D, "mode": "644", "eol": "lf", "encoding": "utf-8"}
    return {"path": path, "items": [{"name": n, "type": "file" if "." in n else "dir", "size": s, "mtime": NOW - (k + 1) * 31 * H, "mode": "644" if "." in n else "755"} for k, (n, s) in enumerate(tree.get(path, []))], "truncated": False}


def stats(p):
    i, n = idx(p["domain"]), int(p.get("days", 14))
    base = CPU[i] * 620
    days = []
    for k in range(n):
        r = int(base * (.75 + .4 * abs(math.sin(k * 1.3 + i))))
        days.append({"date": (dt.date.today() - dt.timedelta(days=n - 1 - k)).isoformat(), "requests": r, "pages": r // 4, "visitors": r // 13, "bytes": r * 48000})
    t = sum(x["requests"] for x in days)
    return {"days": days, "status": {"2xx": int(t * .93), "3xx": int(t * .04), "4xx": int(t * .027), "5xx": int(t * .003)}, "top_pages": [[x, int(t * w)] for x, w in (("/", .16), ("/urunler/", .09), ("/kampanyalar/", .05), ("/iletisim/", .03), ("/hakkimizda/", .02))],
            "top_ips": [[a, int(t * .01 / (k + 1))] for k, a in enumerate(IPS)], "top_refs": [["https://arama.example/", int(t * .06)], ["https://sosyal.example/", int(t * .03)]], "top_404": [["/eski-urun/", 41], ["/favicon.png", 18]],
            "requests": t, "visitors": sum(x["visitors"] for x in days), "bytes": sum(x["bytes"] for x in days), "bots": int(t * .11), "max_requests": max(x["requests"] for x in days), "generated": NOW - 600}


def backups(p):
    if not p.get("domain"):
        return {"sites": [{"domain": d, "count": 7, "size": DISK[i] * M // 2, "last": NOW - 5 * H - i * 300, "auto": site(i)["auto_backup"], "keep": 7} for i, d in enumerate(SITES)], "free": 331 * G}
    i = idx(p["domain"])
    return [{"name": f"{p['domain']}-{time.strftime('%Y%m%d-%H%M%S', time.localtime(NOW - 5 * H - k * D))}.tar.gz", "time": NOW - 5 * H - k * D, "size": DISK[i] * M // 14 - k * M, "kind": "manual" if k == 2 else "auto", "dbs": [x["name"] for x in dbs(i)], "note": "Tema değişikliğinden önce" if k == 2 else ""} for k in range(7)]


def log_tail(p):
    if p.get("kind") == "error":
        t = [f"{time.strftime('%Y/%m/%d %H:%M:%S', time.localtime(NOW - k * 4100))} [error] 981#981: *{4100 - k} open() \"/public_html/eski-urun.jpg\" failed (2: No such file or directory), client: {IPS[k % 6]}" for k in range(8, 0, -1)]
    else:
        pg = ["/", "/urunler/", "/kampanyalar/", "/wp-content/themes/ornek-tema/style.css", "/iletisim/", "/eski-urun/"]
        t = [f"{IPS[k % 6]} - - [{time.strftime('%d/%b/%Y:%H:%M:%S +0300', time.localtime(NOW - k * 37))}] \"GET {pg[k % 6]} HTTP/2.0\" {404 if k % 6 == 5 else 200} {4200 + k * 311} \"-\" \"{UA}\"" for k in range(60, 0, -1)]
    return {"kind": p.get("kind"), "text": "\n".join(t)}


FTP = {"enabled": True, "active": True, "plain": False, "host": PANEL, "port": 21, "pasv": "40000-40100", "nat": False}


def ftp_list(p):
    i = idx(p["domain"])
    return {"accounts": [{"user": f"ftp_{short(SITES[i])[:10]}{'_' + str(k + 1) if k else ''}", "path": ["/public_html", "/public_html/gorseller"][k], "ro": False, "created": NOW - (60 - k) * D, "last": NOW - 5 * H, "note": ""} for k in range(site(i)["ftp"])], "server": FTP, "suspended": False}


# ---------------- ayarlar ----------------

def smtp(**kw):
    return {"host": "", "port": 587, "security": "starttls", "user": "", "password": "", "from": "", "verify": True, "has_password": False, **kw}


EV = {"ssl": "SSL sertifikası 14 günden az kaldığında", "disk": "Disk alanı azaldığında", "service": "Bir servis durduğunda", "usage": "Bir alan adı ya da sunucu CPU, bellek veya ağ sınırını aştığında",
      "backup": "Otomatik veya uzak yedek başarısız olduğunda", "quota": "Bir site disk kotasına yaklaştığında veya dolduğunda", "mail": "Bir posta kutusu günlük gönderim sınırına yaklaştığında", "spam": "Bir posta kutusundan kısa sürede çok sayıda ileti çıktığında",
      "attack": "Bir site saldırı altındayken", "logarc": "Log arşivi damgalanamadığında veya bozulduğunda", "update": "Yeni Hostpanel sürümü çıktığında", "login": "Panele her giriş yapıldığında"}
EVC = {"ssl": "SSL sertifikasının süresi dolmak üzereyken", "quota": "Sitenin disk kotası dolmak üzereyken veya dolduğunda", "mailbox": "Bir posta kutusu %90 ve %100 dolduğunda", "maillimit": "Bir posta kutusu günlük gönderim sınırına ulaştığında"}


def notify(p):
    snd = {"mode": "box", "addr": "bildirim@hosting.example"}
    return {"conf": {"enabled": True, "to": ["yonetici@hosting.example"], "events": dict.fromkeys(EV, True), "disk_pct": 10, "mode": "box", "box": "bildirim@hosting.example", "name": "Örnek Hosting", "smtp": smtp(),
                     "customer": {"enabled": True, "events": dict.fromkeys(EVC, True), "mode": "same", "box": "", "name": "", "smtp": smtp()}, "security": {"mode": "same", "box": "", "name": "", "smtp": smtp()}},
            "events": EV, "customer_events": EVC, "boxes": ["bildirim@hosting.example"] + [b["username"] for d in MAILS[:2] for b in boxes(d)], "channels": {"admin": "Yönetici", "customer": "Müşteri", "security": "Şifre ve doğrulama"},
            "senders": dict.fromkeys(("admin", "customer", "security"), snd),
            "log": [{"ts": NOW - k * 9 * H - 900, "kind": a, "subject": s, "ok": True, "error": "", "ch": c, "to": [t], "from": "bildirim@hosting.example"} for k, (a, s, c, t) in enumerate((("backup", "Gece yedekleri tamamlandı", "admin", "yonetici@hosting.example"),
                    ("ssl", "SSL sertifikan yenilendi", "customer", "info@egemimarlik.example"), ("attack", "ornekmagaza.example saldırı altında", "admin", "yonetici@hosting.example")))]}


def remote(p):
    return {"enabled": True, "type": "sftp", "path": "hostpanel/sunucu1", "keep_days": 30, "sftp": {"host": "yedek.hosting.example", "port": 22, "user": "yedek", "auth": "key", "pass": "", "has_pass": False},
            "s3": {"provider": "Other", "endpoint": "", "region": "", "bucket": "", "access_key": "", "secret_key": "", "has_secret": False}, "local": {"dir": ""}, "last": {"ok": True, "ts": NOW - 4 * H, "time": NOW - 4 * H, "files": 7, "size": 5 * G, "error": "", "msg": "7 yedek gönderildi"},
            "pubkey": "ssh-ed25519 ORNEK-DEMO-ACIK-ANAHTAR hostpanel", "host_keys": [], "providers": {"AWS": "Amazon S3", "Cloudflare": "Cloudflare R2", "Wasabi": "Wasabi", "Other": "Diğer S3 uyumlu"}, "rclone": True, "test_local": False}


def address(p):
    ip = lambda a, w: {"ip": a, "pub": a, "dev": "eth0", "here": True, "mail": not w, "added": not w, "helo": POSTA, "ptr": POSTA, "ptr_ok": True, "bad": False, "checked": True, "bl": [], "in_host": True, "domains": 0}  # noqa: E731
    return {"panel": PANEL, "old": [], "mail_host": POSTA, "web": IP, "web_now": IP, "mode": "dagit", "ips": [ip(IP, True), ip(IP2, False), ip("203.0.113.12", False)], "publics": [IP, IP2, "203.0.113.12"], "ts": NOW - 1200, "busy": False,
            "want": [IP2, "203.0.113.12"], "host_a": [IP2, "203.0.113.12"], "spf_miss": [], "spf_value": f"v=spf1 mx a:{POSTA} -all", "lists": [{"name": n, "ok": True} for n in ("Spamhaus", "SpamCop", "Barracuda")]}


def manifest(p):
    return {"id": "ornek", "host": "sunucu2.hosting.example", "sites": [{"domain": f"{n}.example", "php": "8.4", "disk": m * M, "dbs": [{"name": "wp", "size": m * M // 9}], "ssl": True, "owner": o, "state": "new", "php_ok": True} for n, m, o in
            (("cicekbahcesi", 640, "cicek"), ("yelkenokulu", 1180, "yelken"), ("muzikevi", 2050, "muzik"))], "mails": [{"domain": "cicekbahcesi.example", "boxes": 4, "disk": 700 * M, "owner": "cicek", "state": "new"}],
            "accounts": [{"username": u, "name": n, "email": f"{u}@musteri.example", "role": "customer", "parent": None} for u, n in (("cicek", "Çiçek Bahçesi"), ("yelken", "Yelken Okulu"), ("muzik", "Müzik Evi"))],
            "mail_here": True, "mail_there": "own", "free": 331 * G, "php_missing": {}}


def advisor(p):
    f = [("warn", "site_ssl", "1 site HTTPS kullanmıyor", SITES[3], "Site sayfasında 'SSL al' ile ücretsiz Let's Encrypt sertifikası kur."), ("info", "updates", "3 paket güncellemesi bekliyor", "1 tanesi güvenlik güncellemesi.", "Sistem sayfasından yükle."),
         ("ok", "ssh", "SSH şifreyle girişe kapalı", "", ""), ("ok", "firewall", "Güvenlik duvarı açık", "", ""), ("ok", "backup", "Otomatik yedekler çalışıyor", "", ""), ("ok", "2fa", "Yönetici hesabında iki adımlı doğrulama açık", "", "")]
    return {"score": 94, "findings": [dict(zip(("level", "key", "title", "detail", "fix"), x)) for x in f], "counts": {"bad": 0, "warn": 1, "info": 1, "ok": 4}, "time": NOW}


MODS = ["bcmath", "curl", "gd", "imagick", "intl", "mbstring", "mysql", "opcache", "redis", "soap", "xml", "zip"]
def health(p):
    """Erişim denetimi: bir site dışında hepsi açık; o sitede gece kısa bir kesinti olmuş."""
    def row(i, d):
        dip = i == 2
        r = {"ts": NOW - 140, "code": 200, "ms": 84 + i * 23, "ok": True, "down": 0, "why": "", "firm": False, "up": 97.9 if dip else 100.0, "avg": 91 + i * 21, "n": 288}
        if p.get("domain"):
            r["bars"] = [{"t": NOW - 24 * H + k * 1800, "s": "part" if dip and k == 14 else "ok"} for k in range(48)]
        return r
    if p.get("domain"):
        return row(idx(p["domain"]), p["domain"])
    return {d: row(i, d) for i, d in enumerate(SITES)}


F = {
    "health_get": health, "account_mail": lambda p: {"ready": True},
    "sys_status": status, "site_list": lambda p: [site(i) for i in range(8)], "site_get": site_get, "job_list": lambda p: jobs()[:p.get("limit", 50)], "job_get": job,
    "server_info": lambda p: {"ip": IP, "hostname": HOST}, "metrics_get": metrics, "usage_active": lambda p: [], "usage_get": usage, "usage_live": live, "updates_info": lambda p: UPD,
    "update_cached": lambda p: {"supported": True, "src": "/opt/hostpanel-src", "version": VERSION, "checked": NOW - 3 * H, "error": "", "branch": "main", "remote": "https://github.com/mertkulatr/hostpanel", "head": "9183b77", "remote_head": "9183b77", "behind": 0, "ahead": 0,
                                "commits": [], "remote_version": VERSION, "src_version": VERSION, "dirty": False, "pending": False, "available": False},
    "update_status": lambda p: {**F["update_cached"](p), "log": [], "running": False, "exit": None},
    "security_status": lambda p: {"fail2ban": [{"name": n, "banned": ["192.0.2.44", "192.0.2.118", "203.0.113.9"][:b], "total": b * 4, "failed": 1} for n, b in (("hostpanel", 1), ("hostpanel-mail", 2), ("hostpanel-webmail", 0), ("hostpanel-ftp", 1), ("sshd", 3))],
                                  "ufw": "Status: active\nDefault: deny (incoming), allow (outgoing)"},
    "advisor_scan": advisor, "fw_status": firewall, "fw_list": firewall, "logarc_get": logarc, "events_query": events,
    "ssl_info": lambda p: {"csr": None, "cert": {"issuer": "Let's Encrypt (R12)", "names": [p["domain"], "www." + p["domain"]], "starts": NOW - 6 * D, "ends": NOW + (84 - idx(p["domain"]) * 9) * D} if site(idx(p["domain"]))["ssl"] else None, "off": None},
    "dns_check": lambda p: {"server_ip": IP, "records": [{"name": n, "ips": [IP], "ok": True} for n in (p["domain"], "www." + p["domain"])]},
    "db_list": lambda p: [x for i in range(8) for x in dbs(i) if not p.get("domain") or x["site"] == p["domain"]], "backup_list": backups,
    "deleted_list": lambda p: {"days": 30, "items": [{"name": "eskisite.example-20261201-yedekler", "domain": "eskisite.example", "kind": "yedekler", "time": NOW - 9 * D, "expires": NOW + 21 * D, "size": 310 * M, "attachable": False}]},
    "file_op": file_op, "site_stats": stats, "log_tail": log_tail, "ftp_status": lambda p: {**FTP, "sites": [{"domain": d, "n": site(i)["ftp"]} for i, d in enumerate(SITES) if site(i)["ftp"]]}, "ftp_list": ftp_list,
    "php_versions": lambda p: ["8.1", "8.2", "8.3", "8.4"], "php_status": lambda p: [{"version": v, "installed": v + ".1", "ini": {"memory_limit": "256M"} if v == "8.4" else {}, "modules": MODS} for v in ("8.1", "8.2", "8.3", "8.4")],
    "mail_domains": mail_domains, "mail_mailboxes": lambda p: boxes(p["domain"]), "mail_aliases": aliases, "mail_dns": mail_dns, "mail_usage": mail_usage, "mail_log": mail_log, "mail_problems": problems, "mail_box_report": box_report,
    "mail_status": lambda p: {"installed": True, "configured": True, "hostname": POSTA, "webmail": f"https://{POSTA}/", "version": "", "min_pw": 10, "services": [{"name": n, "state": "active"} for n in ("postfix", "dovecot", "rspamd", "redis-server", "unbound", "hostpanel-webmail")], "ok": True, "tls": True, "backend": "own"},
    "mail_options": lambda p: {"backend": "own", "suggest": "mail.hosting.example", "busy": {}, "ram": 16 * G, "ram_free": int(9.3 * G), "disk_free": 331 * G, "cow_ram": 3 * G, "cow_disk": 20 * G, "own_data": True, "cow_present": False, "cow_done": None},
    "mail_queue": lambda p: {"rows": [{"id": "4D0C81AF22E1", "ts": NOW - 8400, "from": "info@egemimarlik.example", "size": 48210, "to": ["bilgi@tedarik.example"], "n": 1,
                                       "why": {"side": "karsi", "title": "Karşı sunucuya ulaşılamıyor", "tip": "Kendiliğinden yeniden denenir."}, "reason": "Connection timed out"}], "total": 1},
    "notify_get": notify, "remote_get": remote, "remote_list": lambda p: [], "quota_status": lambda p: {"mount": "/", "fs": "ext4", "hard": True, "tools": True, "supported": True, "fstab_set": True}, "addr_status": address, "addr_check": lambda p: {"busy": False},
    "xfer_sources": lambda p: [{"id": "ornek", "host": "sunucu2.hosting.example", "added": NOW - 2 * D}], "xfer_manifest": manifest,
    "xfer_waiting": lambda p: {"ip": IP, "sites": [{"domain": SITES[2], "from": "sunucu2.hosting.example", "done": NOW - 9000, "ips": ["203.0.113.20"], "here": False, "cron": 1, "ssl": True, "renamed": {}}], "live": [{"domain": SITES[7], "from": "sunucu2.hosting.example", "at": NOW - 2 * D, "cert": False}], "mails": [], "busy": False},
}
VERSION = ""


def call(_action, _timeout=0, **p):
    if _action not in F:
        raise RuntimeError(f"ORNEKYOK {_action} {p}")
    return F[_action](p)
