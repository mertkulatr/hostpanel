import sys
import json, re, sys, time, uuid, urllib.parse, urllib.request, urllib.error
import pyotp

import os
BASE = os.environ.get("HP_BASE", "http://127.0.0.1:8001")
SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"
D = "hptest2.invalid"
cookie = {}
fails = 0


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


opener = urllib.request.build_opener(NoRedirect)


def req(method, path, data=None, files=None, headers=None):
    h = dict(headers or {})
    if cookie:
        h["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookie.items())
    body = None
    if files:
        b = uuid.uuid4().hex
        parts = []
        for k, v in (data or {}).items():
            for vv in (v if isinstance(v, list) else [v]):
                parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{vv}\r\n'.encode())
        for k, (fn, content) in files:
            parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + content + b"\r\n")
        parts.append(f"--{b}--\r\n".encode())
        body = b"".join(parts)
        h["Content-Type"] = f"multipart/form-data; boundary={b}"
    elif data is not None:
        body = urllib.parse.urlencode(data, doseq=True).encode()
        h["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(BASE + path, data=body, method=method, headers=h)
    try:
        resp = opener.open(r, timeout=300)
        code, hdrs, content = resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as e:
        code, hdrs, content = e.code, e.headers, e.read()
    for sc in hdrs.get_all("set-cookie") or []:
        k, v = sc.split(";")[0].split("=", 1)
        if "Max-Age=0" in sc or v in ('""', ""):
            cookie.pop(k, None)
        else:
            cookie[k] = v
    return code, hdrs, content


def check(name, cond, extra=""):
    global fails
    if cond:
        print(f"ok   {name}")
    else:
        fails += 1
        print(f"FAIL {name} {extra}")


def get(path, expect=200):
    code, h, c = req("GET", path)
    text = c.decode("utf-8", "replace")
    bad = "Traceback" in text or "UndefinedError" in text
    check(f"GET {path} -> {code}", code == expect and not bad,
          (h.get("location") or "") + text[:300] if code != expect or bad else "")
    return code, h, text


def post(path, data, expect_loc=None, files=None):
    data = dict(data)
    data.setdefault("csrf", CSRF)
    code, h, c = req("POST", path, data, files=files)
    loc = h.get("location") or ""
    msg = urllib.parse.parse_qs(urllib.parse.urlparse(loc).query)
    err = msg.get("err", [""])[0]
    ok = code == 303 and not err and (expect_loc is None or expect_loc in loc)
    check(f"POST {path} -> {code} {urllib.parse.unquote(loc)[:90]}", ok, c.decode()[:300] if code != 303 else err)
    return loc


def wait_job(loc):
    m = re.search(r"/jobs/([0-9a-f]+)", loc)
    if not m:
        check("job yonlendirmesi", False, loc)
        return None
    jid = m.group(1)
    for _ in range(300):
        code, h, c = req("GET", f"/jobs/{jid}.json")
        j = json.loads(c)
        if j["status"] != "running":
            check(f"job {j['title']} -> {j['status']}", j["status"] == "done", "\n".join(j["log"][-6:]))
            get(f"/jobs/{jid}")
            return j
        time.sleep(1)


# ---------- giriş ----------
get("/login")
code, h, c = req("GET", "/")
check("girissiz / -> login'e yonlenir", code == 303 and "/login" in h.get("location", ""))
otp = pyotp.TOTP(SECRET).now()
code, h, c = req("POST", "/login", {"username": os.environ.get("HP_USER", "tester"), "password": "yanlis", "otp": otp, "next": "/"})
check("yanlis sifre 401", code == 401)
code, h, c = req("POST", "/login", {"username": os.environ.get("HP_USER", "tester"), "password": "TestSifre12345", "otp": otp, "next": "/sites"})
check("dogru giris 303 -> /sites", code == 303 and h.get("location") == "/sites" and "hp_session" in cookie, str(code) + c.decode()[:200])
saved = dict(cookie)
cookie.clear()
code, h, c = req("POST", "/login", {"username": os.environ.get("HP_USER", "tester"), "password": "TestSifre12345", "otp": otp, "next": "/"})
check("ayni OTP tekrar kullanilamaz (401)", code == 401)
cookie.update(saved)
code, h, text = get("/")
m = re.search(r'name="csrf" value="([^"]+)"', text)
CSRF = m.group(1)
code, h, c = req("POST", "/sites", {"csrf": "yanlis", "domain": "x.invalid"})
check("CSRF hatali -> 403", code == 403)
check("CSP basligi", "default-src 'self'" in h.get("content-security-policy", ""))

# ---------- sayfalar ----------
for p in ["/", "/sites", "/databases", "/mail", "/backups", "/system", "/php", "/jobs", "/security",
          "/security?f=login&fail_only=1", "/admins", "/account", "/system/status.json", "/static/style.css",
          "/static/app.js", "/static/icons.svg", "/auth/check"]:
    get(p)
get("/olmayan-sayfa", 404)
_real = [x for x in re.findall(r'href="/sites/([a-z0-9.-]+)"', get("/sites")[2]) if not x.endswith(".invalid")]
for suf in ["", "/files", "/files?path=public_html", "/databases", "/php", "/nginx", "/backups", "/cron",
            "/logs", "/logs?kind=access&lines=100", "/apps"] if _real else []:
    get(f"/sites/{_real[0]}{suf}")

# ---------- akış: site oluştur ----------
req("POST", f"/sites/{D}/delete", {"csrf": CSRF, "confirm": D, "delete_files": "1", "delete_dbs": "1"})
loc = post("/sites", {"domain": f"https://www.{D}/", "php": "8.3", "create_db": "1"}, f"/sites/{D}")
code, h, text = get(loc)
check("tek seferlik gizli bilgi gosterildi", "yalnızca <b>bir kez</b>" in text and "hptest2_db" in text)
code, h, text = get(loc)
check("gizli bilgi ikinci kez gosterilmez", "yalnızca <b>bir kez</b>" not in text)

# dosyalar
post(f"/sites/{D}/files/op", {"op": "mkdir", "path": "public_html", "name": "klasor"})
post(f"/sites/{D}/files/op", {"op": "touch", "path": "public_html/klasor", "name": "test.php"})
code, h, c = req("POST", f"/sites/{D}/files/save", {"csrf": CSRF, "path": "public_html/klasor/test.php",
                 "content": "<?php echo 'panel-ok';\n" + ("x" * 1500000) + "\n"})
check("buyuk dosya kaydi (1.5MB) 303", code == 303 and "err=" not in (h.get("location") or ""), h.get("location"))
get(f"/sites/{D}/files/edit?path=public_html/klasor/test.php")
EDGE = os.environ.get("HP_EDGE")   # canlı doğrulama: büyük dosya gerçek yoldan (nginx) da yüklenebilmeli
if EDGE:
    import subprocess
    import tempfile
    with tempfile.NamedTemporaryFile() as big:
        big.truncate(20_000_000)
        out = subprocess.run(["curl", "-sk", "-m", "60", "--resolve", f"{EDGE}:443:127.0.0.1", "-K", "-", "-o", "/dev/null", "-w", "%{http_code} %{redirect_url}",
                              "-F", f"csrf={CSRF}", "-F", "path=public_html", "-F", f"files=@{big.name};filename=buyuk.bin", f"https://{EDGE}/sites/{D}/files/upload"],
                             input='header = "Cookie: ' + "; ".join(f"{k}={v}" for k, v in cookie.items()) + '"\n', capture_output=True, text=True).stdout
    check("nginx uzerinden 20 MB yukleme", out.startswith(("200", "303")) and "login" not in out and "err=" not in out, out)
    f_ = get(f"/sites/{D}/files?path=public_html")
    check("buyuk dosya yerinde", "buyuk.bin" in f_[2], "")
code, h, c = req("POST", f"/sites/{D}/files/upload", {"csrf": CSRF, "path": "public_html"},
                 files=[("files", ("bir.txt", b"1")), ("files", ("iki.txt", b"22"))],
                 headers={"X-Requested-With": "fetch"})
r = json.loads(c)
check("coklu yukleme (fetch)", code == 200 and r["done"] == ["bir.txt", "iki.txt"], c[:200])
code, h, c = req("GET", f"/sites/{D}/files/download?path=public_html/iki.txt")
check("indirme", code == 200 and c == b"22" and "attachment" in h.get("content-disposition", ""))
post(f"/sites/{D}/files/op", {"op": "compress", "path": "public_html", "name": "paket", "paths": ["public_html/bir.txt", "public_html/iki.txt"]})
post(f"/sites/{D}/files/op", {"op": "chmod", "path": "public_html", "paths": ["public_html/paket.zip"], "mode": "600"})
post(f"/sites/{D}/files/op", {"op": "rename", "path": "public_html", "paths": ["public_html/paket.zip"], "name": "p.zip"})
post(f"/sites/{D}/files/op", {"op": "move", "path": "public_html", "paths": ["public_html/bir.txt"], "dest": "public_html/klasor"})
post(f"/sites/{D}/files/op", {"op": "delete", "path": "public_html", "paths": ["public_html/iki.txt", "public_html/p.zip"]})
code, h, text = get(f"/sites/{D}/files?path=public_html&q=bir")
check("arama sonucu", "public_html/klasor/bir.txt" in text)
get(f"/sites/{D}/files?path=public_html/klasor")

# php / nginx / guvenlik
post(f"/sites/{D}/ini", {"memory_limit": "512M", "max_execution_time": "120"})
post(f"/sites/{D}/php", {"php": "8.4"})
post(f"/sites/{D}/nginx", {"content": "client_max_body_size 100m;\n"})
loc = req("POST", f"/sites/{D}/nginx", {"csrf": CSRF, "content": "include /etc/passwd;"})[1].get("location", "")
check("yasak nginx direktifi reddedildi", "err=" in loc)
post(f"/sites/{D}/hardening", {"block_exec": ""})
code, h, text = get(f"/sites/{D}")
check("genel sayfada guncel php 8.4", "PHP 8.4" in text)

# veritabanı
loc = post(f"/sites/{D}/databases", {"name": "ikinci", "password": ""})
code, h, text = get(loc)
check("db sifresi gosterildi", "hptest2_ikinci" in text and "bir kez" in text)
code, h, c = req("GET", f"/sites/{D}/databases/hptest2_ikinci/export")
check("db disa aktarma gzip", code == 200 and c[:2] == b"\x1f\x8b")
loc = req("POST", f"/sites/{D}/databases/hptest2_ikinci/import", {"csrf": CSRF},
          files=[("file", ("a.sql", b"CREATE TABLE t (id int);\nINSERT INTO t VALUES (7);\n"))])[1].get("location", "")
wait_job(loc)
post(f"/sites/{D}/databases/hptest2_ikinci/password", {"password": "YeniSifre123456"})
loc = req("POST", f"/sites/{D}/databases/hptest2_ikinci/delete", {"csrf": CSRF, "confirm": "yanlis"})[1].get("location", "")
check("db silme onayi zorunlu", "err=" in loc)
post(f"/sites/{D}/databases/hptest2_ikinci/delete", {"confirm": "hptest2_ikinci"})
get("/databases")

# cron
post(f"/sites/{D}/cron", {"preset": "@hourly", "command": "php -v", "note": "test"})
post(f"/sites/{D}/cron", {"preset": "custom", "schedule": "*/7 * * * *", "command": "echo hi"})
code, h, text = get(f"/sites/{D}/cron")
jids = re.findall(rf"/sites/{re.escape(D)}/cron/([0-9a-f]+)/toggle", text)
check("2 cron gorevi", len(jids) == 2)
post(f"/sites/{D}/cron/{jids[0]}/toggle", {})
post(f"/sites/{D}/cron/{jids[1]}/delete", {})

# yedek
loc = req("POST", f"/sites/{D}/backups", {"csrf": CSRF, "note": "panel testi"})[1].get("location", "")
wait_job(loc)
code, h, text = get(f"/sites/{D}/backups")
names = re.findall(r"/backups/(manual-[0-9-]+\.tar\.gz)/download", text)
check("yedek listede", len(names) >= 1)
code, h, c = req("GET", f"/sites/{D}/backups/{names[0]}/download")
check("yedek indirme", code == 200 and c[:2] == b"\x1f\x8b")
post(f"/sites/{D}/backups/settings", {"auto": "1", "keep": "5"})
loc = req("POST", f"/sites/{D}/backups/{names[0]}/restore", {"csrf": CSRF, "files": "1", "dbs": "1", "confirm": D})[1].get("location", "")
wait_job(loc)
if not EDGE:   # canlıda kullanıcının saklama süresine dokunulmaz
    post("/backups/deleted/settings", {"days": "45"})
    check("silinen site saklama suresi", 'value="45"' in get("/backups")[2])
    check("gecersiz sure hata verir", "err=" in (req("POST", "/backups/deleted/settings", {"csrf": CSRF, "days": "x"})[1].get("location") or ""))
get("/backups")
get("/jobs")

# alan adlari / erisim / istatistik / havuz / askiya alma
get(f"/sites/{D}/domains")
post(f"/sites/{D}/aliases", {"name": "hpalias2.invalid", "mode": "serve"})
code, h, text = get(f"/sites/{D}/domains")
check("alias listede", "hpalias2.invalid" in text)
post(f"/sites/{D}/aliases/delete", {"name": "hpalias2.invalid"})
post(f"/sites/{D}/suspend", {"suspended": "1", "note": "panel testi"})
code, h, text = get(f"/sites/{D}")
check("askida uyarisi", "askıya alınmış" in text and "panel testi" in text)
post(f"/sites/{D}/suspend", {"suspended": "0"})
get(f"/sites/{D}/access")
post(f"/sites/{D}/protect", {"path": "/yonetim", "user": "ayse", "password": "AyseSifre123"})
code, h, text = get(f"/sites/{D}/access")
check("korumali dizin listede", "/yonetim/" in text and "ayse" in text)
pid = re.findall(rf"/sites/{re.escape(D)}/protect/([0-9a-f]+)/delete", text)
post(f"/sites/{D}/protect/{pid[0]}/delete", {}) if pid else check("koruma id", False)
post(f"/sites/{D}/pool", {"max_children": "4", "idle_timeout": "30", "max_requests": "300", "request_timeout": "0"})
code, h, text = get(f"/sites/{D}/php")
check("havuz formu guncel", 'name="max_children" min="1" max="64" value="4"' in text)
post(f"/sites/{D}/web", {"gzip": "1", "headers": "1"})
code, h, text = get(f"/sites/{D}/nginx")
check("web ayarlari formu", 'name="gzip" value="1" checked' in text and 'name="cache" value="1" >' in text, "")
for dd in (7, 14, 30):
    get(f"/sites/{D}/stats?days={dd}")

# kurtarma kodlari
check("kurtarma kodu icin sifre sorulur", "err=" in req("POST", "/account/recovery", {"csrf": CSRF, "current": "x"})[1].get("location", ""))
loc = post("/account/recovery", {"current": "TestSifre12345"})
code, h, text = get(loc)
box = text.split('<div class="codes">', 1)[1].split("</div>", 1)[0] if '<div class="codes">' in text else ""
codes = re.findall(r"<code>([a-z0-9]{4}-[a-z0-9]{4})</code>", box)
check("10 kurtarma kodu gosterildi", len(codes) == 10, len(codes))
code, h, text = get("/account")
check("kalan kod 10", "<b>10</b> / 10" in text)
saved_cookie = dict(cookie)
cookie.clear()
code, h, c = req("POST", "/login", {"username": os.environ.get("HP_USER", "tester"), "password": "TestSifre12345", "otp": codes[0].upper(), "next": "/"})
check("kurtarma koduyla giris", code == 303 and "hp_session" in cookie, code)
cookie.clear()
code, h, c = req("POST", "/login", {"username": os.environ.get("HP_USER", "tester"), "password": "TestSifre12345", "otp": codes[0], "next": "/"})
check("ayni kurtarma kodu tekrar kullanilamaz", code == 401, code)
cookie.clear(); cookie.update(saved_cookie)
code, h, text = get("/account")
check("kalan kod 9", "<b>9</b> / 10" in text)

# 2.13: guvenlik anahtari (gercek imza atan sahte FIDO2 anahtari)
import base64, hashlib, struct
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fido2 import cbor
from fido2.cose import ES256

RP = re.search(r"^PANEL_DOMAIN=[\"']?([^\"'\s]+)", open("/etc/hostpanel/hostpanel.conf").read(), re.M).group(1).lower()
PW = "TestSifre12345"
USER = os.environ.get("HP_USER", "tester")
b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class FakeKey:
    def __init__(self):
        self.priv, self.cid, self.n = ec.generate_private_key(ec.SECP256R1()), os.urandom(32), 0

    def _auth(self, rp, flags):
        self.n += 1
        return hashlib.sha256(rp.encode()).digest() + bytes([flags]) + struct.pack(">I", self.n)

    def _client(self, typ, challenge, origin):
        return json.dumps({"type": typ, "challenge": challenge, "origin": origin, "crossOrigin": False}).encode()

    def _out(self, resp):
        return json.dumps({"id": b64(self.cid), "rawId": b64(self.cid), "type": "public-key",
                           "response": resp, "clientExtensionResults": {}})

    def create(self, o, origin=None):
        cred = bytes(16) + struct.pack(">H", 32) + self.cid + cbor.encode(ES256.from_cryptography_key(self.priv.public_key()))
        att = cbor.encode({"fmt": "none", "attStmt": {}, "authData": self._auth(RP, 0x45) + cred})
        return self._out({"clientDataJSON": b64(self._client("webauthn.create", o["challenge"], origin or f"https://{RP}")),
                          "attestationObject": b64(att)})

    def get(self, o, origin=None, rp=None, flags=5):
        cd, ad = self._client("webauthn.get", o["challenge"], origin or f"https://{RP}"), self._auth(rp or RP, flags)
        sig = self.priv.sign(ad + hashlib.sha256(cd).digest(), ec.ECDSA(hashes.SHA256()))
        return self._out({"clientDataJSON": b64(cd), "authenticatorData": b64(ad), "signature": b64(sig)})


def key_start(name, pw=PW, csrf=None):
    code, h, c = req("POST", "/account/keys/start", {"csrf": csrf or CSRF, "name": name, "current": pw})
    return code, json.loads(c) if c.startswith(b"{") else {}


def key_add(key, name, **kw):
    code, d = key_start(name)
    return req("POST", "/account/keys/finish", {"csrf": CSRF, "credential": key.create(d["options"], **kw)})[1].get("location", "")


def step1(otp=""):
    cookie.clear()
    code, h, c = req("POST", "/login", {"username": USER, "password": PW, "otp": otp, "next": "/sites"})
    return code, h.get("location")


def opts():
    code, h, c = req("GET", "/login/key")
    m = re.search(r'data-options="([^"]+)"', c.decode())
    return json.loads(html.unescape(m.group(1))) if m else None


def step2(**data):
    code, h, c = req("POST", "/login/key", data)
    return code, h.get("location"), "hp_session" in cookie


import html
def reset_fails():
    import sqlite3
    d = sqlite3.connect(os.environ["HP_TEST_DB"], timeout=10); d.execute("DELETE FROM login_fail"); d.commit(); d.close()


def dbx(sql, *a):
    import sqlite3
    d = sqlite3.connect(os.environ["HP_TEST_DB"], timeout=10)
    r = d.execute(sql, a).fetchall(); d.commit(); d.close()
    return r


saved_cookie = dict(cookie)
check("anahtar yokken bos kodla giris olmaz", step1()[0] == 401)
code, h, c = req("GET", "/login/key")
check("ilk adimsiz anahtar sayfasi login'e doner", code == 303 and h.get("location") == "/login")
cookie.clear(); cookie.update(saved_cookie)
k1, k2 = FakeKey(), FakeKey()
check("anahtar eklemede csrf zorunlu", key_start("x", csrf="yanlis")[0] == 403)
code, d = key_start("Birinci", pw="yanlis")
check("anahtar eklemede sifre zorunlu", code == 400 and "options" not in d, d)
code, d = key_start("Birinci")
check("ekleme secenekleri", code == 200 and d["options"]["rp"]["id"] == RP and isinstance(d["options"]["user"]["id"], str)
      and "alg" in d["options"]["pubKeyCredParams"][0], d)
check("yanlis adresten kayit reddedildi", "err=" in key_add(k1, "Birinci", origin="https://sahte.example"))
check("anahtar eklendi", "ok=" in key_add(k1, "Birinci"))
check("ayni anahtar ikinci kez eklenemez", "err=" in key_add(k1, "Tekrar"))
check("baslatilmadan bitirilemez", "err=" in req("POST", "/account/keys/finish", {"csrf": CSRF, "credential": "{}"})[1].get("location", ""))
check("anahtar hesapta gorunuyor", "Birinci" in get("/account")[2])
rec = dbx("SELECT recovery FROM admins WHERE username = ?", USER)[0][0]
set_rec = lambda v: dbx("UPDATE admins SET recovery = ? WHERE username = ?", v, USER)
set_rec(None)
check("tek anahtar, kurtarma kodu yok: uyari", "kurtarma kodu oluştur</b>" in get("/account")[2])
check("tek anahtar, kurtarma kodu yok: zorunlu yapilamaz", "err=" in req("POST", "/account/keys/require", {"csrf": CSRF, "current": PW, "on": "1"})[1].get("location", ""))
set_rec("[]")
check("kurtarma kodlari bitmisse zorunlu yapilamaz", "err=" in req("POST", "/account/keys/require", {"csrf": CSRF, "current": PW, "on": "1"})[1].get("location", ""))
set_rec(rec)
post("/account/keys/require", {"current": PW, "on": "1"})
kid_ = re.findall(r"/account/keys/(\d+)/delete", get("/account")[2])[0]
check("zorunluyken son anahtar silinemez", "err=" in req("POST", f"/account/keys/{kid_}/delete", {"csrf": CSRF, "current": PW})[1].get("location", ""))
post("/account/keys/require", {"current": PW, "on": "0"})
saved_cookie = dict(cookie)

check("bos kod -> anahtar adimi", step1() == (303, "/login/key") and "hp_session" not in cookie)
check("anahtar adimi oturum sayilmaz", req("GET", "/")[0] == 303)
o = opts()
check("yalnizca kayitli anahtar istenir", [x["id"] for x in o["allowCredentials"]] == [b64(k1.cid)], o)
good = k1.get(o)
check("anahtarla giris", step2(credential=good) == (303, "/sites", True) and req("GET", "/")[0] == 200)
step1(); opts()
check("eski yanit tekrar kullanilamaz", step2(credential=good)[::2] == (401, False))
check("sahte site adresi reddedildi", step2(credential=k1.get(opts(), origin="https://sahte.example"))[::2] == (401, False))
check("http adresi reddedildi", step2(credential=k1.get(opts(), origin=f"http://{RP}"))[::2] == (401, False))
reset_fails()
check("baska rp reddedildi", step2(credential=k1.get(opts(), rp="sahte.example"))[::2] == (401, False))
check("dokunulmadan reddedildi", step2(credential=k1.get(opts(), flags=0))[::2] == (401, False))
check("kayitsiz anahtar reddedildi", step2(credential=k2.get(opts()))[::2] == (401, False))
reset_fails()
f = FakeKey(); f.cid = k1.cid; f.n = 500
check("yanlis imza reddedildi", step2(credential=f.get(opts()))[::2] == (401, False))
check("bozuk veri reddedildi", step2(credential='{"id":1}')[::2] == (401, False) and step2(credential="[]")[::2] == (401, False))
reset_fails()
n, k1.n = k1.n, 0
check("geri giden sayac reddedildi", step2(credential=k1.get(opts()))[::2] == (401, False))
k1.n = n
check("hatadan sonra dogru anahtarla giris", step2(credential=k1.get(opts())) == (303, "/sites", True))
check("basarili giris bekleyen kaydi siler", dbx("SELECT COUNT(*) FROM key_pending WHERE kind='login' AND token_hash=?",
      hashlib.sha256(cookie.get("hp_key", "").encode()).hexdigest())[0][0] == 0)
step1(); o = opts()
for i in range(5):
    step2(credential="{}")
check("5 hatadan sonra kilit", step2(credential=k1.get(o))[::2] == (429, False))
reset_fails()
step1()
check("kurtarma koduyla anahtar adimi gecilir", step2(recovery=codes[1]) == (303, "/sites", True))
step1()
check("kullanilmis kurtarma kodu gecmez", step2(recovery=codes[1])[::2] == (401, False))
dbx("UPDATE key_pending SET expires = 1 WHERE kind = 'login'")
check("suresi dolan adim gecersiz", step2(recovery=codes[2]) == (303, step2()[1], False))
reset_fails()

cookie.clear(); cookie.update(saved_cookie)
check("ikinci anahtar eklendi", "ok=" in key_add(k2, "Ikinci"))
check("zorunlulukta sifre sorulur", "err=" in req("POST", "/account/keys/require", {"csrf": CSRF, "current": "x", "on": "1"})[1].get("location", ""))
post("/account/keys/require", {"current": PW, "on": "1"})
check("zorunluluk hesapta gorunuyor", "her girişte zorunlu" in get("/account")[2])
check("yoneticiler listesinde anahtar", "zorunlu</span>" in get("/admins")[2])
ids_ = re.findall(r"/account/keys/(\d+)/delete", get("/account")[2])
set_rec(None)
check("kurtarma kodu yokken ikinin altina inilemez", "err=" in req("POST", f"/account/keys/{ids_[0]}/delete", {"csrf": CSRF, "current": PW})[1].get("location", ""))
set_rec(rec)
check("zorunluyken bos kod gecmez", step1()[0] == 401)
check("zorunluyken kod da anahtar da gerekir", step1(codes[3]) == (303, "/login/key") and "hp_session" not in cookie)
check("ikinci anahtarla giris", step2(credential=k2.get(opts())) == (303, "/sites", True))
dbx("UPDATE admin_keys SET rp_id = 'eski.example'")
check("adres degisince kilitlenmez (sifre + kod)", step1(codes[4]) == (303, "/sites") and "hp_session" in cookie)
check("adres degisince bos kod gecmez", step1()[0] == 401)
cookie.clear(); cookie.update(saved_cookie)
check("eski adres uyarisi", "Panelin adresi değişmiş" in get("/account")[2])
dbx("UPDATE admin_keys SET rp_id = ?", RP)
post("/account/keys/require", {"current": PW, "on": "0"})
check("silmede sifre sorulur", "err=" in req("POST", f"/account/keys/{ids_[0]}/delete", {"csrf": CSRF, "current": "x"})[1].get("location", ""))
for i in ids_:
    post(f"/account/keys/{i}/delete", {"current": PW})
check("anahtarlar silinince bos kod gecmez", step1()[0] == 401)
reset_fails()
cookie.clear(); cookie.update(saved_cookie)

# 2.14: baskasinin hatali denemeleri, daha once girilen adresi kilitlemez
U_ = os.environ.get("HP_USER", "tester")
for _ in range(6):
    r_ = req("POST", "/login", {"username": U_, "password": "yanlis", "otp": "1", "next": "/"}, headers={"X-Forwarded-For": "203.0.113.9"})
check("yabanci adres kilitlenir", r_[0] == 429, r_[0])
r_ = req("POST", "/login", {"username": U_, "password": "yanlis", "otp": "1", "next": "/"}, headers={"X-Forwarded-For": "203.0.113.10"})
check("baska yabanci adresten hesap da kilitli", r_[0] == 429, r_[0])
r_ = req("POST", "/login", {"username": U_, "password": "yanlis", "otp": "1", "next": "/"})
check("bilinen adres kilitlenmez", r_[0] == 401, r_[0])
reset_fails()
cookie.clear(); cookie.update(saved_cookie)

# hesap/yonetici
code, h, c = req("POST", "/account/password", {"csrf": CSRF, "current": "yanlis", "new": "a", "new2": "a"})
check("yanlis mevcut sifre reddedildi", "err=" in (h.get("location") or ""))
check("2FA yenilemede sifre sorulur", "err=" in req("POST", "/account/2fa/start", {"csrf": CSRF})[1].get("location", ""))
post("/account/2fa/start", {"current": PW})
code, h, text = get("/account")
check("2FA QR gosterildi", "<svg" in text and "Onayla" in text)
post("/account/2fa/cancel", {})
check("yonetici eklemede sifre sorulur", "err=" in req("POST", "/admins", {"csrf": CSRF, "username": "gecici", "password": "GeciciSifre123", "current": "x"})[1].get("location", ""))
# güvenlik duvarı sayfası; canlı doğrulamada (köprü üzerinden) istemci adresi yoktur ve ayar sonunda eski haline döner
LIVE = "8009" in os.environ.get("HP_BASE", "")
code, h, text = get("/firewall")
check("guvenlik duvari sayfasi", code == 200 and "Otomatik (önerilen)" in text and ("yönetici girişi" in text or LIVE), code)
get(post("/firewall/list", {"which": "deny", "op": "add", "net": "203.0.113.77", "note": "<b>dene</b>", "hours": "1"}))
code, h, text = get("/firewall")
check("adres engellendi, not kacisli", "203.0.113.77" in text and "&lt;b&gt;dene" in text and "<b>dene</b>" not in text)
post("/firewall/list", {"which": "deny", "op": "del", "net": "203.0.113.77"})
code, h, text = get("/firewall")
check("engel kaldirildi", 'value="203.0.113.77"' not in text)
code, h, text = get(req("POST", "/firewall/list", {"csrf": CSRF, "which": "deny", "op": "add", "net": "127.0.0.0/8"})[1]["location"])
check("kendini engelleyemez", "kendini engellersin" in text or "izin listesinde" in text or "engellenemez" in text)
fw_mode = re.search(r'name="mode" value="(\w+)" checked', text).group(1)
fw_level = re.search(r'value="(low|normal|high)" selected', text).group(1)
fw_new = "low" if fw_level == "high" else "high"
if not LIVE:   # canlı doğrulama kullanıcının kayıtlı ayarlarını asla değiştirmez
    post("/firewall/mode", {"mode": fw_mode, "level": fw_new})
    code, h, text = get("/firewall")
    check("hassasiyet degisti", f'value="{fw_new}" selected' in text)
    post("/firewall/mode", {"mode": fw_mode, "level": fw_level})
code, h, text = get(req("POST", "/firewall/port", {"csrf": CSRF, "op": "open", "port": "1;id", "proto": "tcp"})[1]["location"])
check("bozuk port reddedildi", "gecersiz port" in text)

loc = post("/admins", {"username": "gecici", "password": "GeciciSifre123", "current": PW})
code, h, text = get(loc)
check("yeni yonetici QR", "<svg" in text and "2FA anahtarı" in text)
aid = re.findall(r'/admins/(\d+)/delete" class="row end" data-confirm="gecici', text)
if aid:
    dbx("INSERT INTO admin_keys(admin_id, name, cred_id, cred, rp_id) VALUES(?, 'g', 'ab', x'00', 'x')", aid[0])
    dbx("INSERT INTO api_keys(id, name, secret_hash, account_id, ips, created) VALUES('gecicianahtar', 'g', 'x', ?, '', 1)", aid[0])
    dbx("INSERT INTO transfer_codes(id, secret_hash, created, expires, created_by) VALUES('gecicikod', 'x', 1, 9999999999, 'gecici')")
post(f"/admins/{aid[0]}/delete", {"current": PW}) if aid else check("gecici admin id", False)
check("silinen yoneticinin API anahtari ve aktarim kodu kalmaz", not dbx("SELECT id FROM api_keys WHERE id = 'gecicianahtar'")
      and not dbx("SELECT id FROM transfer_codes WHERE id = 'gecicikod'"))
r_ = get("/sites/%s/files/edit" % D, 422)
check("eksik alan anlasilir sayfa verir", r_[0] == 422 and "geçersiz bir alan" in r_[2], r_[0])
check("cok buyuk sayfa numarasi hata vermez", get("/security?page=99999999999999999999999")[0] == 200)
check("silinen yoneticinin anahtarlari da silinir", dbx("SELECT COUNT(*) FROM admin_keys WHERE cred_id = 'ab'")[0][0] == 0)

# 2.5: temalar
for t in ("lavanta", "nane", "seftali", "gokyuzu", "gece", "dark", "light"):
    loc = post("/account/theme", {"theme": t})
    code, h, text = get("/account")
    check(f"tema {t} uygulandi", f'data-theme="{t}"' in text)
check("acik temada color-scheme light", 'content="light"' in get("/")[2])  # son tema: light
loc = req("POST", "/account/theme", {"csrf": CSRF, "theme": "<script>"})[1].get("location", "")
check("gecersiz tema reddedildi", "err=" in loc)
post("/account/theme", {"theme": "auto"})
check("otomatik tema", 'data-theme="auto"' in get("/")[2] and 'content="light dark"' in get("/")[2])
check("CSS'te tema paletleri", '[data-theme="lavanta"]' in get("/static/style.css")[2])

# 2.5: ayarlar
check("menude Ayarlar", 'href="/settings"' in get("/")[2])
get("/settings", 303)
code, h, text = get("/settings/update")
check("guncelleme sayfasi", "Kurulu sürüm" in text and "data-update-log" in text)
code, h, text = get("/settings/update/log.json")
check("guncelleme kaydi json", text.startswith("{") and '"running"' in text)
code, h, text = get("/settings/notify")
check("bildirim sayfasi", "SMTP sunucusu" in text and "Panele her giriş" in text)
res = req("POST", "/settings/notify", {"csrf": CSRF, "enabled": "1", "to": "yanlis-adres", "host": "x.example.com"})
check("gecersiz bildirim ayari reddedildi", res[0] == 400 and b'class="alert err"' in res[2])
code, h, c = req("POST", "/settings/notify", {"csrf": CSRF, "enabled": "1", "to": "a@example.com, b@example.com", "host": "",
                 "port": "465", "security": "ssl", "user": "kutu@example.com", "from": "gonderen@example.com",
                 "disk_pct": "23", "password": "YazilanSifre9", "ev_disk": "1"})
text = c.decode()
check("SMTP sunucusu bos: hata sayfada gorunur",
      code == 400 and re.search(r'class="alert err">.*?SMTP sunucusu gerekli.*?şifreyi yeniden yaz', text, re.S))
check("hatada yazilanlar korunur", all(x in text for x in (
    'value="a@example.com, b@example.com"', 'value="465"', '<option value="ssl" selected', 'value="kutu@example.com"',
    'value="gonderen@example.com"', 'value="23"', 'name="enabled" value="1" checked', 'name="ev_disk" value="1" checked'))
    and 'name="ev_ssl" value="1" checked' not in text and 'name="verify" value="1" checked' not in text)
check("hatada sifre sayfaya yazilmaz", "YazilanSifre9" not in text)
check("hatali ayar kaydedilmez", "kutu@example.com" not in get("/settings/notify")[2])
for tab in ("update", "notify", "remote", "quota"):
    for kind in ("ok", "err"):
        text = get(f"/settings/{tab}?{kind}=gorunurluk-denemesi")[2]
        check(f"ayarlar/{tab}: {kind} mesaji sayfada", re.search(rf'class="alert {kind}">.*?gorunurluk-denemesi', text, re.S))
if not LIVE:   # canlı doğrulama kullanıcının kayıtlı ayarlarını asla değiştirmez
    loc = post("/settings/notify", {"to": "admin@example.com", "host": "smtp.example.com", "port": "587",
                                    "security": "starttls", "user": "admin@example.com", "password": "PanelSmtp1",
                                    "from": "admin@example.com", "verify": "1", "ev_ssl": "1", "ev_disk": "1"})
    check("bildirim ayari kaydedildi", "ok=" in loc)
    code, h, text = get("/settings/notify")
    check("smtp sifresi sayfada yok", "PanelSmtp1" not in text and "kayıtlı" in text)
code, h, text = get("/settings/remote")
check("uzak yedek sayfasi", "Hedef türü" in text and "ssh-ed25519" in text)
if not LIVE:   # canlı doğrulama kullanıcının kayıtlı ayarlarını asla değiştirmez
    loc = post("/settings/remote", {"type": "s3", "path": "yedek", "keep_days": "14", "s3_provider": "Wasabi",
                                    "s3_endpoint": "https://s3.wasabisys.com", "s3_bucket": "hp-yedek",
                                    "s3_access_key": "KEYID123", "s3_secret_key": "S3cretKeyValue"})
    check("uzak yedek ayari kaydedildi", "ok=" in loc)
    code, h, text = get("/settings/remote")
    check("s3 gizli anahtari sayfada yok", "S3cretKeyValue" not in text and "hp-yedek" in text)
code, h, c = req("POST", "/settings/remote", {"csrf": CSRF, "type": "sftp", "path": "yeni/klasor", "keep_days": "9",
                 "sftp_host": "a b", "sftp_port": "2222", "sftp_user": "yedekci", "sftp_auth": "password",
                 "sftp_password": "YazilanSifre9", "enabled": "1"})
text = c.decode()
check("gecersiz uzak yedek reddedildi", code == 400 and re.search(r'class="alert err">.*?SFTP sunucusu geçersiz', text, re.S))
check("uzak yedek: hatada yazilanlar korunur", all(x in text for x in (
    'value="yeni/klasor"', 'value="9"', 'value="a b"', 'value="2222"', 'value="yedekci"',
    '<option value="password" selected', 'value="sftp" checked', 'name="enabled" value="1" checked')))
check("uzak yedek: sifre yazilmaz, durum kayitli haliyle",
      "YazilanSifre9" not in text and (LIVE or "/settings/remote/sync" not in text))
check("uzak yedek: hatali ayar kaydedilmez", "yeni/klasor" not in get("/settings/remote")[2])
loc = req("POST", "/settings/update/apply", {"csrf": CSRF})[1].get("location", "")
check("onaysiz guncelleme reddedildi", "err=" in loc)
if not LIVE:
    req("POST", "/settings/notify", {"csrf": CSRF, "to": "", "host": ""})
check("genel bakis (guncelleme bilgisiyle)", get("/")[0] == 200)
code, h, text = get("/")
check("genel bakis kaynak gecmisi karti", "Kaynak geçmişi" in text)
code, h, text = get("/?range=7d")
check("kaynak gecmisi 7 gun", code == 200 and 'class="active">7 gün' in text)
check("gecersiz aralik 24 saate duser", get("/?range=xx")[0] == 200)
code, h, text = get("/security")
check("guvenlik danismani gorunuyor", code == 200 and "Güvenlik danışmanı" in text and "/100" in text)
loc = req("POST", "/security/scan", {"csrf": CSRF})[1].get("location", "")
check("yeniden tarama", "ok=" in loc)
check("taramada csrf zorunlu", req("POST", "/security/scan", {"csrf": "x"})[0] == 403)

# servis (izinsiz)
loc = req("POST", "/system/service", {"csrf": CSRF, "name": "ssh", "action": "stop"})[1].get("location", "")
check("izinsiz servis islemi reddedildi", "err=" in loc)

# site sil
post(f"/sites/{D}/delete", {"confirm": D, "delete_files": "1", "delete_dbs": "1"}, "/sites")
get(f"/sites/{D}", 303)

# çıkış
post("/logout", {}, "/login")
code, h, c = req("GET", "/")
check("cikistan sonra oturum yok", code == 303)
print("\nSONUC:", "HEPSI GECTI" if fails == 0 else f"{fails} HATA")
sys.exit(1 if fails else 0)
