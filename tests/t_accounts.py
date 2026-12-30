"""Müşteri / bayi hesapları: API ile hizmet açma, SSO, yetki yalıtımı, kota paylaştırma ve kota aşımı."""
import json
import os
import pwd
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

import pyotp

BASE = os.environ.get("HP_BASE", "http://127.0.0.1:8001")
SOCK = os.environ.get("HP_SOCK", "/run/hostpanel/test-manual.sock")
ADMIN, ADMIN_PW, ADMIN_SECRET = "acctadmin", "TestSifre12345", "KRSXG5CTMVRXEZLUKRSXG5CT"
C1, C2, R1 = "hpcust1.invalid", "hpcust2.invalid", "hpres1.invalid"
fails = 0


def check(name, cond, extra=""):
    global fails
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f" {extra}"))
    if not cond:
        fails += 1


def helper(action, **params):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(600)
        s.connect(SOCK)
        s.sendall((json.dumps({"action": action, "params": params}) + "\n").encode())
        r = json.loads(s.makefile("rb").readline())
    if not r["ok"]:
        raise RuntimeError(r["error"])
    return r["data"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Client:
    def __init__(self):
        self.cookie = {}
        self.csrf = ""
        self.op = urllib.request.build_opener(NoRedirect)

    def req(self, method, path, data=None, files=None):
        h = {}
        if self.cookie:
            h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookie.items())
        body = None
        if files:
            b = "hpbound"
            parts = [f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                     for k, v in (data or {}).items()]
            for k, (fn, content) in files:
                parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\n'
                             f'Content-Type: application/octet-stream\r\n\r\n'.encode() + content + b"\r\n")
            parts.append(f"--{b}--\r\n".encode())
            body = b"".join(parts)
            h["Content-Type"] = f"multipart/form-data; boundary={b}"
        elif data is not None:
            body = urllib.parse.urlencode(data).encode()
            h["Content-Type"] = "application/x-www-form-urlencoded"
        r = urllib.request.Request(BASE + path, data=body, method=method, headers=h)
        try:
            resp = self.op.open(r, timeout=600)
            code, hdrs, content = resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as e:
            code, hdrs, content = e.code, e.headers, e.read()
        for sc in hdrs.get_all("set-cookie") or []:
            k, v = sc.split(";")[0].split("=", 1)
            if "Max-Age=0" in sc or v in ('""', ""):
                self.cookie.pop(k, None)
            else:
                self.cookie[k] = v
        text = content.decode("utf-8", "replace")
        m = re.search(r'name="csrf" value="([^"]+)"', text)
        if m:
            self.csrf = m.group(1)
        return code, hdrs, text

    def get(self, path):
        return self.req("GET", path)

    def post(self, path, data=None, files=None):
        d = dict(data or {})
        d.setdefault("csrf", self.csrf)
        code, h, text = self.req("POST", path, d, files)
        self.last_loc = h.get("location") or ""
        return code, urllib.parse.unquote_plus(self.last_loc), text

    def login(self, user, pw, otp=""):
        self.get("/login")
        code, h, text = self.req("POST", "/login", {"username": user, "password": pw, "otp": otp, "next": "/"})
        if code == 303:
            self.get("/")
        return code


def api(method, path, body=None, key=None):
    h = {"Authorization": f"Bearer {key}"} if key else {}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + "/api/v1" + path, data=data, method=method, headers=h)
    try:
        resp = urllib.request.urlopen(r, timeout=600)
        return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def okmsg(loc):
    return "ok=" in loc and "err=" not in loc


def acc_id(page, name):
    m = re.search(r'href="/customers/(\d+)">' + re.escape(name) + "<", page)
    return m.group(1) if m else None


# ---------------- yönetici ve API anahtarı ----------------
admin = Client()
check("yonetici girisi (2FA ile)", admin.login(ADMIN, ADMIN_PW, pyotp.TOTP(ADMIN_SECRET).now()) == 303)

# ---- şifre sıfırlama iletileri için yerel posta alıcısı ----
import smtpd  # noqa: E402
import asyncore  # noqa: E402
import threading  # noqa: E402
import email as _email  # noqa: E402

POSTA = []


class Smtp(smtpd.SMTPServer):
    def process_message(self, peer, frm, to, data, **k):
        POSTA.append((to, _email.message_from_bytes(data).get_payload(decode=True).decode()))


srv = Smtp(("127.0.0.1", 0), None)
threading.Thread(target=asyncore.loop, kwargs={"timeout": 0.2}, daemon=True).start()
ano = Client()
check("gonderen ayarli degilken sifirlama acilmaz", "gönderilemiyor" in ano.get("/login/forgot")[2] and "/login/forgot" not in ano.get("/login")[2])
helper("notify_save", enabled=False, to="yonetici@ornek.example", events={}, mode="smtp",
       smtp={"host": "127.0.0.1", "port": srv.socket.getsockname()[1], "security": "none", "from": "panel@ornek.example"},
       customer={"enabled": False, "events": {}, "mode": "same", "smtp": {}})
SENDER_AT = time.time()
nootp = Client()
check("yonetici 2FA'siz giremez", nootp.login(ADMIN, ADMIN_PW, "") == 401)
code, loc, _ = admin.post("/customers/api", {"name": "test sitesi", "ips": ""})
_, _, page = admin.get(admin.last_loc)
m = re.search(r"(hp_[0-9a-f]{12}_[A-Za-z0-9_-]{20,80})", page)
check("API anahtari olusturuldu ve bir kez gosterildi", bool(m), loc)
KEY = m.group(1) if m else ""
_, _, page = admin.get("/customers/api")
check("anahtar listede gizli", "test sitesi" in page and KEY not in page)
code, r = api("GET", "/ping", key=KEY)
check("api ping", code == 200 and r["role"] == "admin", r)
check("gecersiz anahtar 401", api("GET", "/ping", key="hp_000000000000_" + "x" * 40)[0] == 401)
check("anahtarsiz 401", api("GET", "/ping")[0] == 401)
check("gecersiz json 400", api("POST", "/accounts", None, KEY)[0] in (400, 422))

# ---------------- hizmet açma ----------------
code, r = api("POST", "/accounts", {"username": "hpres1", "role": "reseller", "disk_mb": 3000, "max_sites": 3,
                                     "max_mailboxes": 20, "password": "BayiSifre12345", "email": "bayi@ornek.invalid"}, KEY)
check("bayi hesabi acildi (api)", code == 200 and r["account"]["role"] == "reseller", r)
code, r = api("POST", "/accounts", {"username": "hpcust1", "disk_mb": 500, "max_sites": 1, "max_mailboxes": 5,
                                     "domain": C1, "email": "m1@ornek.invalid"}, KEY)
check("musteri + web alani acildi (api)", code == 200 and r["account"]["resources"][0]["domain"] == C1
      and r["account"]["resources"][0]["quota_mb"] == 500 and r.get("password"), r)
SSO1 = r.get("login_url", "")
C1PW = r.get("password", "")
check("site helper'da olustu", any(s["domain"] == C1 for s in helper("site_list")))
check("site kotasi helper'a yazildi", helper("site_get", domain=C1)["quota_mb"] == 500)
code, r = api("POST", "/accounts/hpcust1/dns", {}, KEY)
check("dns kayitlari: site A kaydi", code == 200 and any(d["domain"] == C1 and d["kind"] == "site"
      and {x["name"] for x in d["records"]} == {C1, "www." + C1} for d in r.get("domains", [])), r)
code, r = api("POST", "/accounts", {"username": "hpcust1", "disk_mb": 100}, KEY)
check("ayni kullanici adi reddedildi", code == 422, r)
code, r = api("POST", "/accounts", {"username": "hpcustx", "disk_mb": 100, "domain": "x." + C1}, KEY)
check("site acilamayinca hesap geri alinir", code == 422 or code == 200)
if code == 200:  # yönetici başkasının alt alan adını alabilir; temizle
    api("DELETE", "/accounts/hpcustx", key=KEY)
else:
    check("geri alinan hesap yok", api("GET", "/accounts/hpcustx", key=KEY)[0] == 404)

# ---------------- SSO ----------------
c1 = Client()
path = urllib.parse.urlparse(SSO1).path
code, h, text = c1.get(path)
check("SSO baglantisi oturum acar", code == 200 and "hp_session" in c1.cookie and 'http-equiv="refresh"' in text, code)
code, h, text = c1.get("/")
check("musteri genel bakisi", code == 200 and "Merhaba" in text and C1 in text and "Paketim" in text, code)
check("SSO baglantisi ikinci kez calismaz", Client().get(path)[0] == 403)
check("musteri sifresiz 2FA ile girer", Client().login("hpcust1", C1PW) == 303)

# ---------------- yalıtım ----------------
foreign = next((s["domain"] for s in helper("site_list") if not s["domain"].startswith(("hpcust", "hpres"))), None)
code, h, text = c1.get("/sites")
check("tek siteli musteri /sites -> dogrudan sitesine", code == 303 and h.get("location", "").endswith(f"/sites/{C1}"), code)
_, _, text = c1.get("/sites?err=x")
check("musteri yalnizca kendi sitesini gorur", C1 in text and (foreign is None or foreign not in text))
if foreign:
    check("baskasinin sitesi 404", c1.get(f"/sites/{foreign}")[0] == 404)
    check("baskasinin dosyalari 404", c1.get(f"/sites/{foreign}/files")[0] == 404)
    check("baskasinin sitesine yukleme 404", c1.post(f"/sites/{foreign}/files/upload", {"path": "public_html"},
                                                     files=[("files", ("x.txt", b"x"))])[0] == 404)
for p in ("/system", "/php", "/settings/update", "/admins", "/security", "/firewall", "/backups", "/customers",
          "/customers/api", "/system/status.json", "/mailsrv", "/mailsrv/logs", "/mailsrv/usage", "/mailsrv/queue"):
    check(f"musteri {p} -> 403", c1.get(p)[0] == 403)
check("musteri /databases kendi listesi", c1.get("/databases")[0] == 200)
check("musteri /jobs", c1.get("/jobs")[0] == 200)
code, _, text = c1.get(f"/sites/{C1}")
check("musteri kendi sitesi; nginx sekmesi yok", code == 200 and f"/sites/{C1}/nginx" not in text and "Disk kotası" in text)
for sub in ("nginx", "hardening", "pool", "clone", "suspend"):
    check(f"musteri {sub} -> 403", c1.post(f"/sites/{C1}/{sub}", {"content": "x"})[0] == 403)
check("musteri /mail/setup -> 404/403", c1.post("/mail/setup")[0] in (403, 404))
code, loc, _ = c1.post("/sites", {"domain": "hpcust1b.invalid", "php": "8.3", "quota_mb": "50"})
check("normal musteri yeni site acamaz -> 403", code == 403 and not any(x["domain"] == "hpcust1b.invalid" for x in helper("site_list")))
code, loc, _ = c1.post("/mail/domains", {"domain": "baska.invalid", "quota_mb": "100", "mailboxes": "1"})
check("normal musteri e-posta alan adi ekleyemez -> 403", code == 403)
check("normal musteri alan adi silemez / ayar degistiremez -> 403",
      c1.post(f"/mail/{C1}/delete", {"confirm": C1})[0] == 403 and c1.post(f"/mail/{C1}/edit", {"quota_mb": "999"})[0] == 403)
code, loc, _ = c1.post(f"/sites/{C1}/quota", {"quota_mb": "50"})
check("normal musteri site kotasini degistiremez -> 403", code == 403, code)
check("csrf'siz musteri islemi 403", c1.req("POST", f"/sites/{C1}/quota", {"csrf": "x", "quota_mb": "60"})[0] == 403)
code, _, text = c1.get("/sites?err=x")
check("musteri site listesinde yeni site formu yok", 'action="/sites"' not in text and "Yeni site" not in text and C1 in text)
check("musteri siteyi silemez -> 403", c1.post(f"/sites/{C1}/delete", {"confirm": C1})[0] == 403
      and any(x["domain"] == C1 for x in helper("site_list")))
code, _, text = c1.get(f"/sites/{C1}")
check("musteri site sayfasinda sil ve guvenlik bolumu yok", f'action="/sites/{C1}/delete"' not in text and "Güvenlik</h3>" not in text)
check("site sayfasinda otomatik kota", "paketten otomatik" in text and f'action="/sites/{C1}/quota"' not in text)
check("musteri sitesinde otomatik yedek kapali", helper("site_get", domain=C1)["backup"]["auto"] is False)

# ---------------- paket kartı (dairesel) ----------------
_, _, text = c1.get("/")
check("paket karti dairesel grafik", text.count('class="donut-svg"') == 4 and "Disk paylaşımı" in text)
check("dairesel grafik dagilimi", 'stroke-dasharray="100.00 0.00"' in text, "")

# ---------------- cron kaldırıldı ----------------
code, _, text = c1.get(f"/sites/{C1}")
check("musteride gorevler sekmesi yok", f"/sites/{C1}/cron" not in text)
check("musteri cron sayfasi 403", c1.get(f"/sites/{C1}/cron")[0] == 403)
check("musteri cron ekleyemez", c1.post(f"/sites/{C1}/cron", {"schedule": "* * * * *", "command": "id"})[0] == 403)

# ---------------- PHP üst sınırları ----------------
code, _, text = c1.get(f"/sites/{C1}/php")
check("php ayarlari secenekli", code == 200 and '<select name="memory_limit">' in text and '"512M"' in text
      and '"1024M"' not in text)
code, loc, _ = c1.post(f"/sites/{C1}/ini", {"memory_limit": "1024M"})
check("php ust sinir asilamaz", "err=" in loc and "512" in urllib.parse.unquote(loc), loc)
code, loc, _ = c1.post(f"/sites/{C1}/ini", {"upload_max_filesize": "1G"})
check("php 1G yukleme reddedildi", "err=" in loc, loc)
code, loc, _ = c1.post(f"/sites/{C1}/ini", {"memory_limit": "-1"})
check("php sinirsiz bellek reddedildi", "err=" in loc, loc)
code, loc, _ = c1.post(f"/sites/{C1}/ini", {"memory_limit": "256M", "upload_max_filesize": "64M"})
check("php izinli deger kaydedildi", okmsg(loc) and helper("site_get", domain=C1)["ini"].get("memory_limit") == "256M", loc)

# ---------------- paket değişince site kotası kendiliğinden ----------------
code, r = api("PATCH", "/accounts/hpcust1", {"disk_mb": 600}, KEY)
check("paket buyuyunce site kotasi buyudu", code == 200 and helper("site_get", domain=C1)["quota_mb"] == 600, r)
code, r = api("PATCH", "/accounts/hpcust1", {"disk_mb": 30}, KEY)
check("site basina 50 MB alti reddedildi", code == 422, r)
code, r = api("PATCH", "/accounts/hpcust1", {"disk_mb": 100}, KEY)
check("paket kuculunce site kotasi kuculdu", code == 200 and helper("site_get", domain=C1)["quota_mb"] == 100, r)

# ---------------- kota aşımı ----------------
st = helper("site_get", domain=C1)
pw = pwd.getpwnam(st["user"])
big = f"/var/www/{C1}/public_html/buyuk.bin"
subprocess.run(["dd", "if=/dev/zero", f"of={big}", "bs=1M", "count=110", "status=none"], check=True)
os.chown(big, pw.pw_uid, pw.pw_gid)
r = helper("quota_check", domain=C1)
check("kota asimi algilandi", r["over_quota"] and r["usage"] > 100 * 1024 * 1024 and r["level"] == 2, r)
code, loc, text = c1.post(f"/sites/{C1}/files/upload", {"path": "public_html"}, files=[("files", ("y.txt", b"y"))])
check("kota asiminda yukleme engellendi", code == 403 and "kota" in text.lower(), code)
_, _, text = c1.get("/")
check("genel bakista kota uyarisi", "kotasını aştı" in text)
code, loc, _ = c1.post(f"/sites/{C1}/backups", {"note": "x"})
time.sleep(2)
jobs = helper("job_list", limit=5)
check("kota doluyken yedek alinmadi", not helper("backup_list", domain=C1), jobs[:1])
os.unlink(big)
r = helper("quota_check", domain=C1)
check("dosya silinince kota normal", not r["over_quota"] and r["level"] == 0, r)

# yükleme kotaya sığmıyorsa baştan reddedilir (413)
code, loc, text = c1.post(f"/sites/{C1}/files/upload", {"path": "public_html"},
                          files=[("files", ("buyuk.bin", b"0" * (101 * 1024 * 1024)))])
check("kotaya sigmayan yukleme reddedildi", code == 413 and "sığmıyor" in text, (code, text[:200]))
check("reddedilen yukleme diske yazilmadi", not os.path.exists(f"/var/www/{C1}/public_html/buyuk.bin"))

# yedekler kotadan düşer: kotaya sığmayan yedek alınmaz
rnd = f"/var/www/{C1}/public_html/rastgele.bin"
subprocess.run(["dd", "if=/dev/urandom", f"of={rnd}", "bs=1M", "count=60", "status=none"], check=True)
os.chown(rnd, pw.pw_uid, pw.pw_gid)
helper("quota_check", domain=C1)
code, loc, _ = c1.post(f"/sites/{C1}/backups", {"note": "sigmaz"})
jid = urllib.parse.parse_qs(urllib.parse.urlparse(loc).query).get("job", [""])[0] or loc.rsplit("/", 1)[-1]
for _ in range(60):
    j = helper("job_get", id=jid) if jid else {"status": "?"}
    if j.get("status") != "running":
        break
    time.sleep(1)
check("kotaya sigmayan yedek basarisiz", j.get("status") == "failed" and "kota" in json.dumps(j, ensure_ascii=False),
      (loc, j.get("status")))
check("sigmayan yedek silindi", not helper("backup_list", domain=C1))
r = helper("quota_check", domain=C1)
check("kullanimda yedek payi", r["parts"]["backups"] == 0 and r["parts"]["files"] > 50 * 1024 * 1024, r)
os.unlink(rnd)
code, loc, _ = c1.post(f"/sites/{C1}/backups", {"note": "sigar"})
jid = urllib.parse.parse_qs(urllib.parse.urlparse(loc).query).get("job", [""])[0] or loc.rsplit("/", 1)[-1]
for _ in range(60):
    j = helper("job_get", id=jid) if jid else {"status": "?"}
    if j.get("status") != "running":
        break
    time.sleep(1)
check("kotaya sigan yedek alindi", j.get("status") == "done", (loc, j.get("status")))
r = helper("quota_check", domain=C1)
check("yedek kullanima sayildi", r["parts"]["backups"] > 0, r)
_, _, text = c1.get(f"/sites/{C1}/backups")
check("yedek sayfasinda kota karti", "Yedekler ve disk kotası" in text and "/var/backups" not in text)
for b in helper("backup_list", domain=C1):
    helper("backup_delete", domain=C1, name=b["name"])
# veritabanı da kotaya tabidir: dolunca yazma kapanır, silme açık kalır, yer açılınca geri gelir
db = helper("db_create", domain=C1, name="kota")
def my(sql_):  # noqa: E302
    return subprocess.run(["mariadb", "--no-defaults", "-u", db["user"], "-p" + db["password"], db["name"], "-Ne", sql_],
                          capture_output=True, text=True)
r = my("CREATE TABLE t(a INT AUTO_INCREMENT PRIMARY KEY, b LONGBLOB) ENGINE=InnoDB")
for _ in range(14):
    my("INSERT INTO t(b) SELECT REPEAT(MD5(RAND()), 262144)")
r = helper("quota_check", domain=C1)
check("veritabani kotayi doldurdu", r["over_quota"] and r["parts"]["dbs"] > 100 * 1024 * 1024, r)
r = my("INSERT INTO t(b) VALUES('x')")
check("kota dolunca veritabanina yazilamaz", r.returncode and "denied" in r.stderr, r.stderr)
check("kota dolunca tablo acilamaz", my("CREATE TABLE u(a INT)").returncode != 0)
check("kota doluyken okunur ve silinir", my("SELECT COUNT(*) FROM t").stdout.strip() == "14" and my("DELETE FROM t WHERE a>1").returncode == 0)
r = my("DROP TABLE t")
check("kota doluyken tablo silinir", r.returncode == 0, r.stderr)
r = helper("quota_check", domain=C1)
check("yer acilinca yazma geri gelir", not r["over_quota"] and my("CREATE TABLE u(a INT)").returncode == 0, r)
helper("db_delete", domain=C1, name=db["name"])
if helper("quota_status")["hard"]:
    r = subprocess.run(["dd", "if=/dev/zero", f"of={big}", "bs=1M", "count=130", "status=none"], capture_output=True, text=True,
                       user=pw.pw_uid, group=pw.pw_gid, extra_groups=[])
    check("site kullanicisi kotadan fazla yazamaz (cekirdek)", r.returncode and os.path.getsize(big) <= 100 * 1048576, (r.stderr, os.path.getsize(big)))
    os.unlink(big)
helper("quota_check", domain=C1)
st = helper("quota_status")
check("kota durumu", st["mount"] and "hard" in st, st)
code, _, text = admin.get("/settings/quota")
check("ayarlar > disk kotasi", code == 200 and "Kota modu" in text and C1 in text, code)
check("musteri ayarlara giremez", c1.get("/settings/quota")[0] == 403)
code, loc, _ = admin.post("/settings/quota/enable", {})
check("onaysiz sert kota reddedildi", "err=" in loc, loc)

# ---------------- bayi ----------------
res = Client()
check("bayi sifreyle girer", res.login("hpres1", "BayiSifre12345") == 303)
code, _, text = res.get("/customers")
check("bayi musteri sayfasi", code == 200 and "Bayi paketim" in text)
check("bayi sistem sayfasina giremez", res.get("/system")[0] == 403)
code, loc, _ = res.post("/customers", {"username": "hpcust2", "disk_mb": "4000", "max_sites": "1", "max_mailboxes": "5"})
check("bayi payini asan musteri reddedildi", "err=" in loc and "disk kotası" in loc, loc)
code, loc, _ = res.post("/customers", {"username": "hpcust2", "role": "reseller", "disk_mb": "100",
                                        "max_sites": "1", "max_mailboxes": "1"})
check("bayi bayi acamaz", "err=" in loc, loc)
code, loc, _ = res.post("/customers", {"username": "hpcust2", "disk_mb": "0", "max_sites": "1", "max_mailboxes": "1"})
check("bayi sinirsiz veremez", "err=" in loc and "sınırsız" in loc, loc)
code, loc, _ = res.post("/customers", {"username": "hpcust3", "disk_mb": "200", "max_sites": "1",
                                        "max_mailboxes": "1", "domain": "a." + C1})
check("bayi baskasinin alt alan adini alamaz", "err=" in loc and "çakışıyor" in loc, loc)
code, loc, _ = res.post("/customers", {"username": "hpcust2", "disk_mb": "1000", "max_sites": "1",
                                        "max_mailboxes": "5", "domain": C2, "site_quota_mb": "800"})
check("bayi musteri + site acti", okmsg(loc) and "/customers/" in loc, loc)
_, _, page = res.get("/customers")
c2id = acc_id(page, "hpcust2")
_, _, apage = admin.get("/customers")
c1id, rid = acc_id(apage, "hpcust1"), acc_id(apage, "hpres1")
check("hesap kimlikleri", c2id and c1id and rid, (c2id, c1id, rid))
check("bayi baska musteriyi goremez", res.get(f"/customers/{c1id}")[0] == 404)
check("bayi baska musteriye giremez", res.post(f"/customers/{c1id}/login")[0] == 404)
check("bayi kendi musterisinin sitesini gorur", res.get(f"/sites/{C2}")[0] == 200)
check("bayi baska musterinin sitesini goremez", res.get(f"/sites/{C1}")[0] == 404)
code, _, text = res.get(f"/customers/{c2id}")
check("bayi musteri ayrintisi", code == 200 and C2 in text)
code, loc, _ = res.post(f"/customers/{c2id}/edit", {"disk_mb": "30", "max_sites": "1", "max_mailboxes": "5"})
check("site basina 50 MB alti paket reddedildi", "err=" in loc, loc)
check("bayi musterisinde site kotasi otomatik", helper("site_get", domain=C2)["quota_mb"] == 1000)
code, loc, _ = res.post(f"/customers/{c2id}/edit", {"disk_mb": "1200", "max_sites": "1", "max_mailboxes": "5"})
check("bayi paketi yukseltti", okmsg(loc), loc)
code, loc, _ = res.post(f"/customers/{c2id}/login")
check("bayi musteri olarak girdi", code == 303)
code, _, text = res.get("/")
check("musteri olarak goruntuleniyor", "olarak görüntülüyorsun" in text and C2 in text)
code, loc, _ = res.post("/impersonate/return")
check("kendi hesabina dondu", code == 303 and res.get("/customers")[0] == 200)

# ---------------- bütün adresler: rol ve yetki taraması ----------------
# Liste uygulamanın kendisinden okunur; sonradan eklenen sayfa da kendiliğinden denenir.
import tempfile
with tempfile.TemporaryDirectory() as _t:
    ROUTES = {(r["m"], r["path"]): r for r in json.loads(subprocess.run(
        ["/opt/hostpanel/venv/bin/python", os.path.join(os.path.dirname(os.path.abspath(__file__)), "rotalar.py"), os.environ.get("HP_T", "/opt/hostpanel") + "/app"],
        env={**os.environ, "HP_DB": _t + "/x.db", "HP_SPOOL": _t + "/s"}, capture_output=True, text=True, check=True).stdout)}
PUBLIC = {("GET", "/login"), ("POST", "/login"), ("GET", "/login/key"), ("POST", "/login/key"), ("GET", "/sso/{token}"), ("GET", "/auth/check"),
          ("GET", "/login/forgot"), ("POST", "/login/forgot"), ("GET", "/login/reset"), ("POST", "/login/reset")}
OPEN_C = {("GET", p) for p in ("/", "/sites", "/mail", "/databases", "/search.json", "/jobs", "/jobs/{jid}", "/jobs/{jid}.json", "/account")} | \
    {k for k in ROUTES if k[1] in ("/logout", "/impersonate/return") or k[1].startswith("/account/")}
panel_routes = [(k, r) for k, r in sorted(ROUTES.items()) if k not in PUBLIC and not k[1].startswith("/api/")]


def hit(cl, r, csrf="", suffix="", **fill):
    path = re.sub(r"\{(\w+)\}", lambda m: str(fill.get(m[1], "999999")), r["path"]) + suffix
    if r["q"]:
        path += "?" + urllib.parse.urlencode({k: "x" for k, _ in r["q"]})
    if r["m"] == "GET":
        return cl.req("GET", path)
    body = {k: "x" for k, t in r["b"] if t == "text"} | {"csrf": csrf}
    return cl.req(r["m"], path, body, [(k, ("x.txt", b"x")) for k, t in r["b"] if t == "file"])


check("adres listesi okundu", len(ROUTES) > 200, len(ROUTES))
bad = [k for k, r in panel_routes if (lambda c: not (c[0] == 303 and c[1].get("location", "").startswith("/login")))(hit(Client(), r, "x", domain=C1))]
check("oturumsuz hicbir panel adresi acilmaz", not bad, bad)
bad = [k for k, r in sorted(ROUTES.items()) if k[1].startswith("/api/") and hit(Client(), r, domain=C1, username="hpcust1", what="manifest")[0] not in (401, 403)]
check("anahtarsiz hicbir api adresi calismaz", not bad, bad)
# kaynakta CSRF denetimi görünmeyen adres yönetici oturumuyla denenmez (gerçek işlem yapabilirdi), doğrudan hata sayılır
guard = re.compile(r"(need|_admin|need_admin)[(,] ?(request, )(csrf|str\(form)")
bad = [k for k, r in panel_routes if k[0] != "GET" and (not guard.search(r["src"].partition("):")[2]) or hit(admin, r, "yanlis", domain=C1)[0] != 403)]
check("yanlis CSRF ile yonetici oturumunda bile hicbir islem yapilmaz", not bad, bad)
cm = Client()
cm.login("hpcust1", C1PW)
cm.get("/account")
bad = [k for k, r in panel_routes if "{domain}" in k[1] and hit(cm, r, cm.csrf, domain=C2, name="x")[0] not in (403, 404)]
check("musteri baskasinin alan adindaki hicbir adrese ulasamaz", not bad, bad)
bad = [k for k, r in panel_routes if "{domain}" not in k[1] and k not in OPEN_C and (k[0] == "GET" or k[1] not in ("/sites", "/mail/domains"))
       and hit(cm, r, cm.csrf, aid=rid)[0] not in (403, 404)]
check("musteri yonetici adreslerinin hicbirini acamaz", not bad, bad)
bad = [k for k, r in panel_routes if "{domain}" in k[1] and hit(res, r, res.csrf, domain=C1, name="x")[0] not in (403, 404)]
check("bayi baskasinin musterisinin alan adina ulasamaz", not bad, bad)
bad = [k for k, r in panel_routes if "{aid}" in k[1] and hit(res, r, res.csrf, aid=c1id)[0] not in (403, 404)]
check("bayi baskasinin musterisini yonetemez", not bad, bad)
bad = [k for k, r in panel_routes if "{" not in k[1] and k not in OPEN_C and not k[1].startswith("/customers") and k[1] not in ("/sites", "/mail/domains")
       and hit(res, r, res.csrf)[0] not in (403, 404)]
check("bayi yonetici adreslerinin hicbirini acamaz", not bad, bad)
bad = [(k, s) for k, r in panel_routes for s in ("%0a", "%00") if hit(cm, r, cm.csrf, s, domain=C1, name="x")[0] != 400]
check("gorunmez karakterli adres hicbir sayfaya ulasmaz", not bad, bad[:5])
check("tarama sonrasi oturumlar ve siteler yerinde", cm.get(f"/sites/{C1}")[0] == 200 and res.get(f"/sites/{C2}")[0] == 200 and admin.get("/customers")[0] == 200)

# ---------------- alan adının önceki sahibine ait kayıtlar ----------------
import sqlite3
jid = helper("backup_create", domain=C2)["job"]
for _ in range(100):
    if helper("job_get", id=jid)["status"] != "running":
        break
    time.sleep(0.2)
check("musteri kendi sitesinin isini gorur", jid in res.get("/jobs")[2] and res.get(f"/jobs/{jid}.json")[0] == 200)


def owned_created(ts):
    with sqlite3.connect(os.environ["HP_TEST_DB"], timeout=10) as c:
        old = c.execute("SELECT created FROM owned WHERE kind='site' AND name=?", (C2,)).fetchone()[0]
        c.execute("UPDATE owned SET created=? WHERE kind='site' AND name=?", (ts, C2))
    return old


old = owned_created(int(time.time()) + 60)
check("onceki sahibin isi (icinde sifre olabilir) gorunmez", jid not in res.get("/jobs")[2] and res.get(f"/jobs/{jid}.json")[0] == 404 and jid not in res.get("/")[2]
      and "err=" in res.get(f"/jobs/{jid}")[1].get("location", ""))
check("yonetici butun isleri gorur", jid in admin.get("/jobs")[2])
owned_created(old)
for op, extra in (("rename", {"path": "public_html", "name": "x"}), ("move", {"paths": ["logs"], "dest": "public_html"})):
    try:
        helper("file_op", domain=C2, op=op, **extra)
        check(f"ana klasor korunur: {op}", False)
    except RuntimeError as e:
        check(f"ana klasor korunur: {op}", "calisir" in str(e), e)
# müşteri olarak bakan bayi "çıkış" derse kendi oturumu da kapanır
rx = Client()
rx.login("hpres1", "BayiSifre12345")
rx.post(f"/customers/{c2id}/login")
rx.get("/")
kept = rx.cookie.get("hp_return")
rx.post("/logout")
ry = Client()
ry.cookie = {next(iter(admin.cookie)): kept}
check("cikista asil oturum da kapanir", bool(kept) and "hp_return" not in rx.cookie and ry.get("/")[0] == 303, rx.cookie)

# ---------------- müşteri oturumu ----------------
import sqlite3
code, loc, _ = admin.post("/customers/session", {"portal_url": "javascript:alert(1)", "total_min": "60", "idle_min": "10"})
check("gecersiz musteri paneli adresi reddedildi", "err=" in loc, loc)
code, loc, _ = admin.post("/customers/session", {"portal_url": "https://portal.invalid/musteri", "total_min": "60", "idle_min": "10"})
check("musteri oturumu ayarlari kaydedildi", code == 303 and "ok=" in loc, loc)
check("bayi musteri oturumu ayarini degistiremez",
      "err=" in res.post("/customers/session", {"portal_url": "", "total_min": "60", "idle_min": "10"})[1])
cx = Client()
check("musteri girisi (oturum testi)", cx.login("hpcust1", C1PW) == 303)
code, loc, _ = cx.post("/logout")
check("musteri cikista musteri paneline doner", code == 303 and loc == "https://portal.invalid/musteri", loc)
check("giris sayfasinda musteri paneline don", "Müşteri paneline dön" in Client().get("/login")[2])
cy = Client()
cy.login("hpcust1", C1PW)
_db = sqlite3.connect(os.environ["HP_TEST_DB"])
_db.execute("UPDATE sessions SET last_seen = last_seen - 660 WHERE admin_id = (SELECT id FROM admins WHERE username = 'hpcust1')")
_db.commit(); _db.close()
code, h, _ = cy.get("/")
check("hareketsiz musteri oturumu kapandi", code in (303, 307) and "/login" in h.get("location", ""), code)
check("yonetici oturumu etkilenmedi", admin.get("/customers")[0] == 200)

# ---------------- hizmet kapsamı (yalnızca web / yalnızca e-posta) ----------------
WPW = "WebSifre12345x"
code, r = api("POST", "/accounts", {"username": "hpweb1", "password": WPW, "disk_mb": 300, "max_sites": 1,
                                     "max_mailboxes": 1, "domain": "hpw1." + C1, "mail": True,
                                     "services": ["web"]}, KEY)
check("yalnizca web hesap acildi", code == 200 and r["account"]["services"] == ["web"]
      and [x["type"] for x in r["account"]["resources"]] == ["site"], r)
code, r = api("POST", "/accounts/hpweb1/mail", {"domain": "hpw1." + C1, "quota_mb": 100, "mailboxes": 1}, KEY)
check("yalnizca web hesaba e-posta alan adi eklenemez", code == 422 and "e-posta" in r.get("error", ""), r)
code, r = api("PATCH", "/accounts/hpweb1", {"services": ["mail"]}, KEY)
check("sitesi olan hesap yalnizca e-postaya gecemez", code == 422, r)
cw = Client()
check("yalnizca web musteri girisi", cw.login("hpweb1", WPW) == 303)

# ---- veritabanı hakkı ----
W1 = "hpw1." + C1
code, r = api("PATCH", "/accounts/hpweb1", {"max_dbs": 2}, KEY)
check("veritabani hakki kaydedildi", code == 200 and r["account"]["package"]["max_dbs"] == 2 and r["account"]["databases_used"] == 0, r)
dbadd = lambda n: cw.post(f"/sites/{W1}/databases", {"name": n})[1]  # noqa: E731
check("hak icindeki veritabanlari acilir", all("ok=" in dbadd(n) for n in ("bir", "iki")))
loc = dbadd("uc")
check("hak dolunca yenisi acilmaz", "err=" in loc and "2 / 2" in loc and len(helper("site_get", domain=W1)["dbs"]) == 2, loc)
check("dolu hak sayfada yazar, form kapanir", "2 / 2" in (t_ := cw.get(f"/sites/{W1}/databases")[2]) and 'name="name"' not in t_)
loc = cw.post(f"/sites/{W1}/apps/wordpress", {"title": "x", "admin_user": "yonetici1", "admin_email": "a@ornek.invalid"})[1]
check("wordpress kurulumu da hakki asamaz", "err=" in loc and "/jobs/" not in loc, loc)
code, r = api("PATCH", "/accounts/hpweb1", {"max_dbs": 1}, KEY)
check("hak mevcut sayinin altina iner, veritabanlari silinmez", code == 200 and r["account"]["databases_used"] == 2, r)
code, r = api("PATCH", "/accounts/hpweb1", {"max_sites": 1}, KEY)
check("hak gonderilmeyen istek onu degistirmez", r["account"]["package"]["max_dbs"] == 1, r)
api("PATCH", "/accounts/hpweb1", {"max_dbs": 3}, KEY)
check("hak artinca yeniden acilir", "ok=" in dbadd("uc"))
code, r = api("PATCH", "/accounts/hpweb1", {"max_dbs": -1}, KEY)
check("gecersiz hak reddedilir", code == 422, r)

# ---- FTP hesabı hakkı ----
code, r = api("PATCH", "/accounts/hpweb1", {"max_ftp": 2}, KEY)
check("FTP hakki kaydedildi, veritabani hakki degismedi", code == 200 and r["account"]["package"]["max_ftp"] == 2 and r["account"]["package"]["max_dbs"] == 3 and r["account"]["ftp_used"] == 0, r)
code, r = api("PATCH", "/accounts/hpweb1", {"max_ftp": -1}, KEY)
check("gecersiz FTP hakki reddedilir", code == 422, r)
check("FTP hakki sayfada", "0 / 2" in cw.get(f"/sites/{W1}/ftp")[2])
code, _, text = cw.get("/sites/hpw1." + C1)
check("yalnizca web menude e-posta yok", 'href="/mail"' not in text and 'href="/sites"' in text,
      (code, re.findall(r'href="/(?:mail|sites)[^"]*"', text)[:6]))
code, r = api("POST", "/accounts", {"username": "hpmail1", "disk_mb": 300, "max_sites": 1, "max_mailboxes": 3,
                                     "services": "mail"}, KEY)
check("yalnizca e-posta hesap acildi", code == 200 and r["account"]["services"] == ["mail"], r)
code, r = api("POST", "/accounts/hpmail1/sites", {"domain": "hpm1." + C1}, KEY)
check("yalnizca e-posta hesaba site eklenemez", code == 422 and "web" in r.get("error", ""), r)
code, r = api("PATCH", "/accounts/hpmail1", {"password": WPW}, KEY)
cm = Client()
check("yalnizca e-posta musteri girisi", cm.login("hpmail1", WPW) == 303)
code, _, text = cm.get("/mail")
check("yalnizca e-postada phpMyAdmin ve veritabani yok", "/veritabani/" not in text and 'href="/databases"' not in text,
      re.findall(r'href="/(?:veritabani|databases)[^"]*"', text)[:4])
code, r = api("PATCH", "/accounts/hpmail1", {"services": ["web", "mail"], "domain": "hpm1." + C1, "ensure": ["web"]}, KEY)
check("kapsam genisletildi (api)", code == 200 and r["account"]["services"] == ["mail", "web"], r)
check("web eklenince alan adinin sitesi acildi", code == 200 and [x["domain"] for x in r["account"]["resources"]
      if x["type"] == "site"] == ["hpm1." + C1] and not r.get("warnings"), r)
code, r = api("PATCH", "/accounts/hpmail1", {"domain": "hpm1." + C1, "ensure": ["web"]}, KEY)
check("site varken tekrar acilmaz", code == 200 and len(r["account"]["resources"]) == 1, r)
check("gecersiz kapsam reddedildi", api("PATCH", "/accounts/hpmail1", {"services": ["ftp"]}, KEY)[0] == 422)
# paket değişikliğiyle site silme: yalnızca yeni paket sığıyorsa, önce denetim sonra silme
HM1 = "hpm1." + C1
code, r = api("PATCH", "/accounts/hpmail1", {"services": ["mail"], "delete_sites": ["yok." + C1]}, KEY)
check("baskasinin/olmayan site silinemez", code == 422 and "sitesi değil" in r.get("error", ""), r)
code, r = api("PATCH", "/accounts/hpmail1", {"services": ["mail"], "delete_sites": [HM1], "max_mailboxes": 1,
                                             "mail_mb": 50}, KEY)
_, g = api("GET", "/accounts/hpmail1", key=KEY)
check("paket sigmazsa site silinmez", code == 422 and any(x["domain"] == HM1 for x in g["account"]["resources"]
      if x["type"] == "site"), (code, r, g))
code, r = api("PATCH", "/accounts/hpmail1", {"services": ["mail"], "delete_sites": [HM1]}, KEY)
check("site silinip yalnizca e-postaya gecildi", code == 200 and r["account"]["services"] == ["mail"]
      and not [x for x in r["account"]["resources"] if x["type"] == "site"], r)
check("silinen sitenin yapilandirmasi kalkti", not os.path.exists(f"/etc/nginx/sites-enabled/{HM1}.conf"))
for n in ("hpweb1", "hpmail1"):
    code, r = api("DELETE", f"/accounts/{n}", key=KEY)
    check(f"{n} silindi", code == 200, r)

# ---------------- posta kutusu başına kota ----------------
# run.sh kendi e-posta sistemimizi dosya kipinde açar; mailcow yapılandırılmışsa onunla da çalışır
try:
    helper("mail_domains")
    MAILCOW = True
except RuntimeError as e:
    if "kurulu degil" not in str(e) and "yapilandirilmamis" not in str(e):
        raise
    MAILCOW = False
    print("ATLANDI posta kutusu basina kota testleri (mailcow yapilandirilmamis)")
if MAILCOW:
    MB_D = "hpmb." + C1
    code, r = api("POST", "/accounts", {"username": "hpmbox1", "disk_mb": 300, "max_sites": 1, "max_mailboxes": 3,
                                         "mailbox_mb": 100, "services": "mail", "domain": MB_D, "password": WPW}, KEY)
    check("kutu basi kotali hesap acildi", code == 200 and r["account"]["package"]["mailbox_mb"] == 100, r)
    code, r = api("POST", "/accounts/hpmbox1/dns", {}, KEY)
    md = {d["domain"]: d for d in r.get("domains", [])}.get(MB_D, {})
    check("dns kayitlari: posta MX + SPF + DKIM", code == 200 and md.get("kind") == "mail"
          and any(x["type"] == "MX" for x in md.get("records", []))
          and any(x["name"].endswith("._domainkey." + MB_D) for x in md.get("records", [])), r)
    check("dns kayitlari: musteriye yalnizca kendi alan adinin kayitlari gider", len(md.get("records", [])) >= 4
          and all(x["type"] != "PTR" and (x["name"] == MB_D or x["name"].endswith("." + MB_D)) for x in md["records"]), md)
    dm = {x["domain"]: x for x in helper("mail_domains")}.get(MB_D, {})
    check("alan adi kutu basi sinir 100 MB", dm.get("max_quota_mbox") == 100 * 1048576 and dm.get("quota") == 300 * 1048576, dm)
    cb = Client()
    check("kutu basi kotali musteri girisi", cb.login("hpmbox1", WPW) == 303)
    cb.get(f"/mail/{MB_D}")
    code, loc, _ = cb.post(f"/mail/{MB_D}/mailboxes", {"local_part": "fazla", "password": "TestSifre12345", "quota_mb": "200"})
    check("sinir ustu kutu kotasi reddedildi", "err=" in loc, loc)
    code, loc, _ = cb.post(f"/mail/{MB_D}/mailboxes", {"local_part": "sinirsiz", "password": "TestSifre12345", "quota_mb": "0"})
    check("sinirsiz (0) kutu kotasi reddedildi", "err=" in loc, loc)
    code, loc, _ = cb.post(f"/mail/{MB_D}/mailboxes", {"local_part": "info", "password": "TestSifre12345", "quota_mb": "100"})
    check("sinir icinde kutu acildi", okmsg(loc), loc)
    if helper("mail_status").get("backend") == "own":
        check("musteri alan adi MX dogrulanana kadar bekler", {x["domain"]: x for x in helper("mail_domains")}[MB_D]["pending"])
        check("musteri kendi onayini veremez", cb.post(f"/mail/{MB_D}/approve", {})[0] == 403)
        check("musteri kendi kayitlarini gorur, baskasininkini goremez", cb.get(f"/mail/{MB_D}/log")[0] == 200
              and cb.get("/mail/baskasi.invalid/log")[0] == 404)
        cb.post(f"/mail/{MB_D}/mailboxes/edit", {"username": "info@" + MB_D, "daily_limit": "99999", "active": "1"})
        check("musteri gonderim sinirini degistiremez", not {b["username"]: b for b in helper("mail_mailboxes", domain=MB_D)}["info@" + MB_D]["daily_limit"])
    code, loc, _ = cb.post(f"/mail/{MB_D}/mailboxes/edit", {"username": "info@" + MB_D, "quota_mb": "150", "active": "1"})
    check("kutu kotasi sinir ustune cikarilamaz", "err=" in loc, loc)
    box = lambda: {b["username"]: b for b in helper("mail_mailboxes", domain=MB_D)}["info@" + MB_D]
    code, r = api("PATCH", "/accounts/hpmbox1", {"mailbox_mb": 50}, KEY)
    check("kutu basi kota dusuruldu, kutu yeni sinira cekildi", code == 200 and box()["quota"] == 50 * 1048576
          and {x["domain"]: x for x in helper("mail_domains")}[MB_D]["max_quota_mbox"] == 50 * 1048576, r)
    code, r = api("PATCH", "/accounts/hpmbox1", {"mailbox_mb": 100, "disk_mb": 600, "max_mailboxes": 6}, KEY)
    check("kutu basi kota yukseldi, sinirdaki kutu buyudu", code == 200 and box()["quota"] == 100 * 1048576
          and {x["domain"]: x for x in helper("mail_domains")}[MB_D]["quota"] == 600 * 1048576, r)
    code, r = api("GET", "/accounts/hpmbox1", key=KEY)
    check("hesap bilgisinde kutu kullanimi", code == 200 and "mailbox_max_used_bytes" in r["account"]["resources"][0], r)
    helper("mail_mailbox_delete", username="info@" + MB_D, domain=MB_D)
    code, r = api("DELETE", "/accounts/hpmbox1", key=KEY)
    check("kutu basi kotali hesap silindi", code == 200, r)

# ---------------- paket, askı, silme (API) ----------------
code, r = api("PATCH", "/accounts/hpcust1", {"disk_mb": 10}, KEY)
check("kullanimdan kucuk paket reddedildi (api)", code == 422, r)
code, r = api("PATCH", "/accounts/hpcust1", {"disk_mb": 800, "name": "Yeni Ad"}, KEY)
check("paket yukseltildi (api)", code == 200 and r["account"]["package"]["disk_mb"] == 800, r)

# ---------------- ayrı web / e-posta disk alanı ----------------
code, r = api("POST", "/accounts", {"username": "hpcust9", "disk_mb": 300, "mail_mb": 700, "max_sites": 1,
                                     "max_mailboxes": 5, "domain": "hpc9." + C1}, KEY)
check("ayri e-posta alanli hesap acildi (api)", code == 200 and r["account"]["package"]["mail_mb"] == 700, r)
check("ayri alanda site kotasi web diskinin tamami", code == 200 and r["account"]["resources"][0]["quota_mb"] == 300, r)
code, r = api("PATCH", "/accounts/hpcust9", {"disk_mb": 400, "mail_mb": 900}, KEY)
check("ayri alan yukseltildi, site kotasi yeni web diski", code == 200 and r["account"]["package"]["mail_mb"] == 900
      and r["account"]["resources"][0]["quota_mb"] == 400, r)
check("e-posta disk 100 MB alti reddedildi", api("PATCH", "/accounts/hpcust9", {"mail_mb": 50}, KEY)[0] == 422)
code, r = api("DELETE", "/accounts/hpcust9", key=KEY)
check("ayri alanli hesap silindi", code == 200, r)
code, r = api("POST", "/accounts/hpcust1/suspend", {"reason": "odeme"}, KEY)
check("askiya alindi (api)", code == 200, r)
check("askidaki musterinin oturumu kapandi", c1.get("/")[0] == 303)
check("askidaki musteri giremez", Client().login("hpcust1", C1PW) == 403)
check("askida site bakim sayfasinda", helper("site_get", domain=C1)["suspended"])
check("askidaki hesaba sso yok", api("POST", "/accounts/hpcust1/sso", key=KEY)[0] == 422)
code, r = api("POST", "/accounts/hpcust1/unsuspend", key=KEY)
check("yeniden acildi (api)", code == 200 and not helper("site_get", domain=C1)["suspended"], r)
for body in ({"email": ["a"]}, {"name": {"a": 1}}, {"note": [1]}, {"password": {"x": 1}}, {"name": "\ud800"}):
    code, r = api("PATCH", "/accounts/hpcust1", body, KEY)
    check(f"bozuk tur 422 ({list(body)[0]})", code == 422, (code, r))
code, r = api("POST", "/accounts", {"username": ["x"], "email": {}}, KEY)
check("bozuk kullanici adi 422", code == 422, (code, r))
code, r = api("POST", "/accounts/hpcust1/sso", key=KEY)
check("yeni sso baglantisi (api)", code == 200 and "/sso/" in r["login_url"], r)
code, r = api("GET", "/accounts/hpcust1", key=KEY)
check("hesap bilgisi (api)", code == 200 and r["account"]["name"] == "Yeni Ad" and r["account"]["resources"], r)
# ---------------- başka panele taşınmış hesap ----------------
code, r = api("GET", "/ping", key=KEY)
check("ping bos diski bildirir", code == 200 and 0 < r["disk"]["free_mb"] < r["disk"]["total_mb"], r)
for bad in ("http://x.invalid", "javascript:alert(1)", "https://x.invalid/yol", 'https://x"onx.invalid', "https://a@b.invalid"):
    check(f"tasima adresi reddedildi: {bad}", api("POST", "/accounts/hpcust1/moved", {"url": bad}, KEY)[0] == 422)
api("PATCH", "/accounts/hpcust1", {"password": C1PW}, KEY)
eski = Client()
# ---- şifremi unuttum, 2FA kapatma, hızlı arama (uçtan uca) ----
C1MAIL = api("GET", "/accounts/hpcust1", key=KEY)[1]["account"]["email"]
check("hesabin e-postasi kaydedildi", api("PATCH", "/accounts/hpcust1", {"email": "musteri@ornek.example"}, KEY)[0] == 200)
time.sleep(max(0, SENDER_AT + 61 - time.time()))   # "gönderilebilir mi" yanıtı 60 sn hatırlanır
check("giris sayfasinda baglanti cikar", "/login/forgot" in ano.get("/login")[2])
POSTA.clear()
a, b = ano.req("POST", "/login/forgot", {"who": "hpcust1"}), ano.req("POST", "/login/forgot", {"who": "boylebirhesapyok"})
check("hesap var mi yok mu anlasilmaz", a[0] == b[0] == 200 and a[2] == b[2])
ano.req("POST", "/login/forgot", {"who": ADMIN})
for _ in range(60):
    if POSTA:
        break
    time.sleep(0.1)
time.sleep(0.5)
m = re.search(r"/login/reset#(\S+)", POSTA[0][1] if POSTA else "")
check("ileti yalnizca kayitli adrese gitti", len(POSTA) == 1 and POSTA[0][0] == ["musteri@ornek.example"] and m, POSTA)
check("anahtar hicbir kayitta yok", m and m[1] not in json.dumps(helper("notify_get")) + admin.get("/security")[2])
NEWPW = "SifirlananSifre99"
check("eslesmeyen sifre reddedilir", ano.req("POST", "/login/reset", {"token": m[1], "new": NEWPW, "new2": "x"})[0] == 400)
code, h, _ = ano.req("POST", "/login/reset", {"token": m[1], "new": NEWPW, "new2": NEWPW})
check("sifre degisti", code == 303 and h["location"].startswith("/login"), code)
check("kullanilmis baglanti calismaz", ano.req("POST", "/login/reset", {"token": m[1], "new": NEWPW, "new2": NEWPW})[0] == 400)
mus = Client()
check("eski sifre gecmez, yenisi gecer; ad buyuk harfle de yazilabilir", Client().login("hpcust1", C1PW) == 401 and mus.login("Hpcust1", NEWPW) == 303)
code, _, text = mus.get("/search.json")
found = {x["u"] for x in json.loads(text)}
check("aramada musteri yalnizca kendininkini gorur", f"/sites/{C1}" in found and not any(x.startswith(("/customers", "/system", "/settings", "/admins", "/firewall")) or C2 in x for x in found), found)
found = {x["u"] for x in json.loads(admin.get("/search.json")[2])}
check("aramada yonetici her seyi gorur", {f"/sites/{C1}", f"/sites/{C2}", "/settings/update"} <= found)
check("oturumsuz arama yanitsiz", Client().get("/search.json")[0] == 303)
_, _, text = mus.get("/account")
mus.post("/account/2fa/start", {"current": NEWPW})
sec = re.search(r"<code>([A-Z2-7]{32})</code>", mus.get("/account")[2])[1]
mus.post("/account/2fa/confirm", {"otp": pyotp.TOTP(sec).at(time.time() - 30)})
check("2FA acilinca kodsuz giris olmaz", Client().login("hpcust1", NEWPW) == 401)
check("yanlis kodla 2FA kapanmaz", "doğrulanamadı" in mus.post("/account/2fa/off", {"current": NEWPW, "otp": "000000"})[1])
check("sifre ve kodla 2FA kapanir", "kapatıldı" in mus.post("/account/2fa/off", {"current": NEWPW, "otp": pyotp.TOTP(sec).now()})[1] and Client().login("hpcust1", NEWPW) == 303)
check("yonetici kendi 2FA'sini kapatamaz", "zorunludur" in admin.post("/account/2fa/off", {"current": ADMIN_PW, "otp": "1"})[1])
mid = next(x["u"] for x in json.loads(admin.get("/search.json")[2]) if x["t"] == "hpcust1")
check("2FA kapaliyken yonetici kapatma hata verir", "zaten kapalı" in admin.post(mid + "/2fa-off")[1])
check("musteri baska hesabin 2FA'sina erisemez", mus.post(mid + "/2fa-off")[0] == 403)
check("site denetimi musteriye acik", "Site açılıyor" in mus.post(f"/sites/{C1}/health")[1] and "Erişim denetimi" in mus.get(f"/sites/{C1}")[2], mus.last_loc)
check("baskasinin sitesi denetlenemez", mus.post(f"/sites/{C2}/health")[0] == 404)
api("PATCH", "/accounts/hpcust1", {"email": C1MAIL, "password": C1PW}, KEY)
eski = Client()
check("tasinmadan once giris acik", eski.login("hpcust1", C1PW) == 303)
_, r = api("POST", "/accounts/hpcust1/sso", key=KEY)
SSOT = urllib.parse.urlparse(r["login_url"]).path
code, r = api("POST", "/accounts/hpcust1/moved", {"url": "https://Yeni.Panel.invalid/"}, KEY)
check("hesap tasindi olarak isaretlendi", code == 200 and r["moved_to"] == "https://yeni.panel.invalid", r)
check("tasinan hesabin acik oturumu kapandi", eski.get("/")[0] == 303)
tas = Client()
code, h, text = tas.req("POST", "/login", {"username": "hpcust1", "password": C1PW, "otp": "", "next": "/"})
check("tasinan musteri yeni panelin adresini gorur, oturum acilmaz", code == 200 and "https://yeni.panel.invalid/login" in text and "hp_session" not in tas.cookie, code)
code, h, text = tas.req("POST", "/login", {"username": "hpcust1", "password": "yanlis-Sifre123", "otp": "", "next": "/"})
check("yanlis sifreyle yeni adres gosterilmez", code == 401 and "yeni.panel.invalid" not in text, code)
code, h, text = tas.get(SSOT)
check("onceden uretilmis tek tik baglantisi da yonlendirir", "yeni.panel.invalid/login" in text and "hp_session" not in tas.cookie, code)
check("hesap bilgisinde tasindi", api("GET", "/accounts/hpcust1", key=KEY)[1]["account"]["moved_to"] == "https://yeni.panel.invalid")
check("tasindi isareti kalkinca giris acilir", api("POST", "/accounts/hpcust1/moved", {"url": ""}, KEY)[0] == 200 and Client().login("hpcust1", C1PW) == 303)
code, r = api("DELETE", "/accounts/hpres1", key=KEY)
check("musterisi olan bayi silinemez", code == 422, r)
code, loc, _ = admin.post(f"/customers/{c2id}/delete", {"confirm": "hpcust2"})
check("yonetici musteriyi panelden sildi", okmsg(loc), loc)
check("silinen musterinin sitesi gitti", not any(s["domain"] == C2 for s in helper("site_list")))
code, r = api("DELETE", "/accounts/hpcust1", key=KEY)
check("musteri silindi (api)", code == 200, r)
check("silinen musterinin sitesi gitti (api)", not any(s["domain"] == C1 for s in helper("site_list")))
code, r = api("DELETE", "/accounts/hpres1", key=KEY)
check("bayi silindi", code == 200, r)
code, _, text = admin.get("/customers")
check("liste bos", "hpcust1" not in text and "hpres1" not in text)

print("\nSONUC:", "HEPSI GECTI" if fails == 0 else f"{fails} HATA")
raise SystemExit(1 if fails else 0)
