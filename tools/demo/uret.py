#!/usr/bin/env python3
"""Tanıtım sitesindeki gezilebilir demoyu üretir: panelin gerçek sayfaları, örnek verilerle, düz HTML olarak.

    /opt/hostpanel/venv/bin/python tools/demo/uret.py HEDEF        (HEDEF/demo klasörü baştan yazılır)

Panel bu işlemin içinde, geçici ve boş bir veritabanıyla çalışır; helper'a hiç bağlanmaz (yerine ornek.py yanıt verir).
Yayındaki sayfaların arkasında çalışan bir program yoktur: formlar demo.js'te durdurulur, webmail verisi tarayıcıda yaşar.
"""
import asyncio
import hashlib
import html
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

HERE = Path(__file__).resolve().parent
SRC = HERE.parent.parent
OUT = Path(sys.argv[1]).resolve() / "demo"
TMP = Path(tempfile.mkdtemp(prefix="hpdemo-"))
(TMP / "panel.conf").write_text("PANEL_DOMAIN=panel.hosting.example\n")
os.environ.update(HP_DB=str(TMP / "p.db"), HP_SPOOL=str(TMP / "spool"), HP_SOCK=str(TMP / "yok.sock"), HP_PANEL_CONF=str(TMP / "panel.conf"), TZ="Europe/Istanbul")
time.tzset()
sys.dont_write_bytecode = True
sys.path[:0] = [str(HERE), str(SRC / "app")]

import helper_client  # noqa: E402
import ornek as O  # noqa: E402

helper_client.call = O.call
import core  # noqa: E402
import main  # noqa: E402

O.VERSION = core.VERSION
NOW, D = O.NOW, 86400
Q = core.q
PEOPLE = [("ornekyonetici", "admin", "Örnek Yönetici", None, 0, 0, 0, 0, 0, 0, 0), ("kuzey", "reseller", "Kuzey Ajans", None, 51200, 40960, 10, 40, 20, 10, 5120),
          ("elif", "customer", "Elif Örnek", None, 15360, 20480, 3, 10, 5, 3, 5120), ("kahve", "customer", "Kahve Durağı", "kuzey", 5120, 20480, 2, 10, 5, 2, 5120),
          ("ege", "customer", "Ege Mimarlık", "kuzey", 10240, 20480, 2, 10, 5, 2, 5120), ("lezzet", "customer", "Lezzet Defteri", None, 10240, 20480, 2, 10, 5, 2, 5120),
          ("doga", "customer", "Doğa Rotası", None, 10240, 0, 1, 0, 3, 1, 0), ("atlas", "customer", "Atlas Yazılım", None, 10240, 20480, 2, 10, 10, 5, 5120)]


def seed():
    for u, role, name, parent, disk, mail, ms, mb, mdb, mf, box in PEOPLE:
        pid = Q("SELECT id FROM admins WHERE username=?", (parent,), one=True)["id"] if parent else None
        Q("INSERT INTO admins(username,pw_hash,totp_secret,created,totp_last,role,name,email,parent_id,disk_mb,mail_mb,max_sites,max_mailboxes,max_dbs,max_ftp,mailbox_mb,last_login,totp_on,services) VALUES(?,'x','x',?,0,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (u, NOW - 190 * D, role, name, f"{u}@musteri.example" if role != "admin" else "yonetici@hosting.example", pid, disk, mail, ms, mb, mdb, mf, box, NOW - 3600 * len(u), 1 if role == "admin" else 0, "web" if u == "doga" else "web,mail"))
    ids = {r["username"]: r["id"] for r in Q("SELECT id, username FROM admins")}
    for i, d in enumerate(O.SITES):
        if O.OWNER[i]:
            Q("INSERT INTO owned(kind,name,account_id,quota_mb,count,created) VALUES('site',?,?,?,0,?)", (d, ids[O.OWNER[i]], O.site(i)["quota_mb"], NOW - 150 * D))
            if d in O.MAILS:
                Q("INSERT INTO owned(kind,name,account_id,quota_mb,count,created) VALUES('maildomain',?,?,20480,10,?)", (d, ids[O.OWNER[i]], NOW - 150 * D))
    acts = [("site_create", O.SITES[7]), ("backup_create", O.SITES[0]), ("alias_add", O.SITES[1]), ("wp_install", O.SITES[4]), ("ssl_issue", O.SITES[0]), ("login", ""), ("site_set_php", O.SITES[5] + " 8.4"), ("mail_mailbox_add", "rezervasyon@" + O.SITES[1])]
    for k in range(24):
        who = ["ornekyonetici", "elif", "ornekyonetici"][k % 3]
        a, x = acts[k % 8] if who != "elif" else [("login", ""), ("backup_create", O.SITES[0]), ("site_set_php", O.SITES[3] + " 8.3"), ("ftp_add", O.SITES[0])][k // 3 % 4]
        Q("INSERT INTO audit(ts,admin,ip,action,detail) VALUES(?,?,?,?,?)", (NOW - (24 - k) * 5100, who, O.IPS[k % 6], a, x))
    Q("INSERT INTO api_keys(id,name,secret_hash,account_id,ips,created,last_used,last_ip) VALUES('hp_ornek','Müşteri sitesi','x',?,'203.0.113.30',?,?,'203.0.113.30')", (ids["ornekyonetici"], NOW - 90 * D, NOW - 600))
    toks = {}
    for u in ("ornekyonetici", "elif"):
        toks[u] = "demo-" + u
        Q("INSERT INTO sessions(token_hash,admin_id,csrf,expires,ip,ua,created,last_seen) VALUES(?,?,'x',?,?,?,?,?)", (core.token_hash(toks[u]), ids[u], NOW + 7200, O.IPS[0], O.UA, NOW - 900, NOW))
    return toks


ver = lambda f: hashlib.sha256(f.read_bytes()).hexdigest()[:8]  # noqa: E731
STATIC = SRC / "app" / "static"
CSP = "default-src 'self'; img-src 'self' data:; form-action 'none'; base-uri 'none'; object-src 'none'"
GITHUB = "https://github.com/mertkulatr/hostpanel"


BAD = []
LOOP = asyncio.new_event_loop()


def get(url, token):
    """Panelin sayfasını ağ kullanmadan okur: (durum, başlıklar, metin)."""
    s, out, body = urlsplit(url), {}, []
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "https", "path": unquote(s.path), "raw_path": s.path.encode(), "query_string": s.query.encode(),
             "root_path": "", "headers": [(b"host", b"panel.hosting.example"), (b"cookie", f"{core.COOKIE}={token}".encode()), (b"user-agent", O.UA.encode())], "client": (O.IPS[0], 443), "server": ("panel.hosting.example", 443)}

    async def go():
        sent = False

        async def receive():
            nonlocal sent
            if sent:
                await asyncio.sleep(60)
            sent = True
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(m):
            if m["type"] == "http.response.start":
                out.update(status=m["status"], headers={k.decode().lower(): v.decode() for k, v in m["headers"]})
            elif m["type"] == "http.response.body":
                body.append(m.get("body", b""))
        await main.app(scope, receive, send)
    LOOP.run_until_complete(go())
    return out["status"], out["headers"], b"".join(body)


class Crawl:
    """Bir rolün görebildiği bütün sayfaları gezer, bağlantıları demo klasörüne çevirir."""

    def __init__(self, base, token):
        self.base, self.token = base, token
        self.map, self.page, self.off = {}, {}, set()

    def slug(self, u):
        s = urlsplit(u)
        path = s.path.strip("/")
        qs = [(k, v) for k, v in parse_qsl(s.query) if v and k != "refresh"]
        tail = "-".join(re.sub(r"[^a-z0-9]+", "-", f"{k}-{v}".lower()).strip("-") for k, v in qs)
        return "/".join(x for x in (path, tail) if x)

    def fetch(self, u):
        """Adresi okur; yönlendirmeyi izleyip gerçek sayfaya bağlar. Sayfa değilse None."""
        if u in self.map:
            return self.map[u]
        self.map[u] = None
        try:
            code, head, body = get(u, self.token)
        except Exception as e:  # noqa: BLE001 - eksik örnek veri: hepsi bir arada listelenir
            BAD.append(f"{u}: {type(e).__name__} {e}")
            return None
        if code in (302, 303, 307):
            to = head["location"]
            if "err=" in to or to.startswith("/login"):
                BAD.append(f"{u} -> {unquote(to)}")
                return None
            self.map[u] = self.fetch(to)
            return self.map[u]
        if code != 200 or not head["content-type"].startswith("text/html"):
            self.off.add(f"{u} {code}")
            return None
        text = body.decode()
        if "ORNEKYOK" in text:
            BAD.append(f"{u}: {re.search('ORNEKYOK[^<]*', text)[0]}")
        s = self.slug(u)
        if s in self.page:
            return s
        self.page[s] = None
        self.map[u] = s
        self.page[s] = self.rewrite(text, u)
        return s

    def link(self, u, cur):
        """(yeni adres, demoda kapalı mı)"""
        if not u or u.startswith("#"):
            return u, False
        if u.startswith("/static/"):
            f = u[8:].split("?")[0].split("#")
            return f"/demo/static/{f[0]}?v={ver(STATIC / f[0])}" + ("#" + f[1] if len(f) > 1 else ""), False
        if u.startswith("https://" + O.POSTA):
            return "/demo/webmail/", False
        if u.startswith(GITHUB):
            return u, False
        if u.startswith("?"):
            u = urlsplit(cur).path + u
        if not u.startswith("/") or u.startswith("/veritabani") or re.search(r"/(download|export|csr\.txt)(/|\?|$)", u):
            return "#", True
        base, _, frag = u.partition("#")
        s = self.fetch(base)
        return ("#", True) if s is None else (f"{self.base}/{s + '/' if s else ''}" + ("#" + frag if frag else ""), False)

    def rewrite(self, t, cur):
        t = re.sub(r'<input type="hidden" name="csrf"[^>]*>', "", t)

        def form(m):
            tag = m[0]
            act = re.search(r'action="([^"]*)"', tag)
            tag = re.sub(r'\s(action|method|enctype)="[^"]*"', "", tag)
            return tag[:-1] + f' data-is="{act[1] if act else ""}">'

        def attr(m):
            new, off = self.link(html.unescape(m[2]), cur)
            return f'{m[1]}="{html.escape(new)}"' + (" data-kapali" if off and m[1] == "href" else "")
        t = re.sub(r"<form\b[^>]*>", form, t)
        t = re.sub(r'\b(href|src)="([^"]*)"', attr, t)
        t = re.sub(r'<a ([^>]*data-kapali[^>]*)>', lambda m: "<a " + re.sub(r'\s(target|download)(="[^"]*")?', "", m[1]) + ">", t)
        other = "/demo/musteri/" if "yonetici" in self.base else "/demo/yonetici/"
        bar = (f'<div class="demo-bar"><span><b>Demo</b> Veriler örnektir, yaptığın değişiklikler kaydedilmez.</span><nav>'
               f'<a href="{other}">{"Müşteri" if "yonetici" in self.base else "Yönetici"} paneli</a><a href="/demo/webmail/">Webmail</a><a href="/">Tanıtım sayfası</a></nav></div>')
        t = re.sub(r'(<main class="main">)', lambda m: m[1] + bar, t, count=1)
        head = (f'<meta http-equiv="Content-Security-Policy" content="{CSP}"><meta name="robots" content="noindex">'
                f'<link rel="stylesheet" href="/demo/static/demo.css?v={ver(HERE / "demo.css")}"><script src="/demo/static/demo.js?v={ver(HERE / "demo.js")}" data-kok="{self.base}"></script>')
        return t.replace("</title>", " · Demo</title>" + head, 1)

    def write(self):
        for s, t in self.page.items():
            f = OUT / self.base.rsplit("/", 1)[1] / s / "index.html"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(t)
        print(f"{self.base}: {len(self.page)} sayfa, demoda kapalı: {sorted(self.off)}")


def webmail():
    w, src = OUT / "webmail", SRC / "mail" / "webmail" / "static"
    w.mkdir(parents=True)
    for n in ("app.js", "compose.js", "pim.js", "settings.js", "account.js"):
        t = (src / n).read_text().replace('"/static/', '"/demo/webmail/').replace('location.href = "/api/', 'demoKapat = "/api/')
        if n == "app.js":
            for old, new in (('src: "/api/view" + qs(', "src: demoGoster(m, "), ('r = await fetch(path, o);', "r = await demoFetch(path, o);"), ('"/?pop=1"', '"/demo/webmail/?pop=1"')):
                if t.count(old) != 1:
                    raise SystemExit(f"webmail app.js değişmiş: {old}")
                t = t.replace(old, new)
        (w / n).write_text(t)
    for n in ("style.css", "icon.svg"):
        shutil.copy(src / n, w / n)
    shutil.copy(HERE / "posta.js", w / "posta.js")
    t = (src / "index.html").read_text()
    t = re.sub(r'(href|src)="/static/([^"]+)"', lambda m: f'{m[1]}="/demo/webmail/{m[2]}?v={ver(w / m[2])}"', t)
    csp = "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; frame-src blob:; form-action 'none'; base-uri 'none'; object-src 'none'"
    t = t.replace("<title>", f'<meta http-equiv="Content-Security-Policy" content="{csp}"><meta name="robots" content="noindex"><title>', 1)
    t = t.replace("<script", f'<link rel="stylesheet" href="/demo/static/demo.css?v={ver(HERE / "demo.css")}"><script src="/demo/webmail/posta.js?v={ver(HERE / "posta.js")}"></script><script', 1)
    bar = ('<div class="demo-bar wm"><span><b>Demo</b> Örnek posta kutusu; ileti gerçekten gönderilmez.</span><nav><a href="/demo/yonetici/">Yönetici paneli</a>'
           '<a href="/demo/musteri/">Müşteri paneli</a><a href="/">Tanıtım sayfası</a></nav></div>')
    t = re.sub(r"(<body[^>]*>)", lambda m: m[1] + bar, t, count=1)
    (w / "index.html").write_text(t)


toks = seed()
if OUT.exists():
    shutil.rmtree(OUT)
(OUT / "static").mkdir(parents=True)
for f in ("style.css", "icons.svg", "favicon.svg", "app.js", "taskman.js"):
    shutil.copy(STATIC / f, OUT / "static" / f)
t = (OUT / "static" / "taskman.js").read_text()
if t.count("timer = setTimeout(tick, STEP)") != 1:
    raise SystemExit("taskman.js değişmiş")
(OUT / "static" / "taskman.js").write_text(t.replace("timer = setTimeout(tick, STEP)", "timer = setTimeout(tick, hist.cpu.length < N ? 15 : STEP)"))  # grafik dolu başlasın
for f in ("demo.css", "demo.js"):
    shutil.copy(HERE / f, OUT / "static" / f)
(OUT / "static" / "canli.json").write_text(json.dumps({"gorev": O.live(), "durum": O.status({})}))
(OUT / "index.html").write_text((HERE / "giris.html").read_text().replace("{{surum}}", core.VERSION))
sys.setrecursionlimit(20000)
for base, user in (("/demo/yonetici", "ornekyonetici"), ("/demo/musteri", "elif")):
    c = Crawl(base, toks[user])
    c.fetch("/")
    c.write()
    code, _, body = get("/search.json", toks[user])
    fix = lambda x: {**x, "u": f"{base}/{c.map[x['u']]}/".replace("//", "/") if c.map.get(x["u"]) is not None else base + "/", **({"sub": [fix(y) for y in x["sub"]]} if "sub" in x else {})}  # noqa: B023, E731
    (OUT / "static" / (base.rsplit("/", 1)[1] + "-ara.json")).write_text(json.dumps([fix(x) for x in json.loads(body)]))
if BAD:
    raise SystemExit("EKSİK:\n" + "\n".join(BAD))
webmail()
shutil.rmtree(TMP)
n = [f for f in OUT.rglob("*") if f.is_file()]
print(f"{len(n)} dosya, {sum(f.stat().st_size for f in n) / 1048576:.1f} MB")
