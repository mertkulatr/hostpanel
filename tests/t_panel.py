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
loc = post("/account/recovery", {})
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

# hesap/yonetici
code, h, c = req("POST", "/account/password", {"csrf": CSRF, "current": "yanlis", "new": "a", "new2": "a"})
check("yanlis mevcut sifre reddedildi", "err=" in (h.get("location") or ""))
post("/account/2fa/start", {})
code, h, text = get("/account")
check("2FA QR gosterildi", "<svg" in text and "Onayla" in text)
post("/account/2fa/cancel", {})
loc = post("/admins", {"username": "gecici", "password": "GeciciSifre123"})
code, h, text = get(loc)
check("yeni yonetici QR", "<svg" in text and "2FA anahtarı" in text)
aid = re.findall(r'/admins/(\d+)/delete" class="inline" data-confirm="gecici', text)
post(f"/admins/{aid[0]}/delete", {}) if aid else check("gecici admin id", False)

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
loc = req("POST", "/settings/notify", {"csrf": CSRF, "enabled": "1", "to": "yanlis-adres", "host": "x.example.com"})[1].get("location", "")
check("gecersiz bildirim ayari reddedildi", "err=" in loc)
loc = post("/settings/notify", {"to": "admin@example.com", "host": "smtp.example.com", "port": "587",
                                "security": "starttls", "user": "admin@example.com", "password": "PanelSmtp1",
                                "from": "admin@example.com", "verify": "1", "ev_ssl": "1", "ev_disk": "1"})
check("bildirim ayari kaydedildi", "ok=" in loc)
code, h, text = get("/settings/notify")
check("smtp sifresi sayfada yok", "PanelSmtp1" not in text and "kayıtlı" in text)
code, h, text = get("/settings/remote")
check("uzak yedek sayfasi", "Hedef türü" in text and "ssh-ed25519" in text)
loc = post("/settings/remote", {"type": "s3", "path": "yedek", "keep_days": "14", "s3_provider": "Wasabi",
                                "s3_endpoint": "https://s3.wasabisys.com", "s3_bucket": "hp-yedek",
                                "s3_access_key": "KEYID123", "s3_secret_key": "S3cretKeyValue"})
check("uzak yedek ayari kaydedildi", "ok=" in loc)
code, h, text = get("/settings/remote")
check("s3 gizli anahtari sayfada yok", "S3cretKeyValue" not in text and "hp-yedek" in text)
loc = req("POST", "/settings/remote", {"csrf": CSRF, "type": "s3", "s3_bucket": "X", "s3_access_key": "k"})[1].get("location", "")
check("gecersiz uzak yedek reddedildi", "err=" in loc)
loc = req("POST", "/settings/update/apply", {"csrf": CSRF})[1].get("location", "")
check("onaysiz guncelleme reddedildi", "err=" in loc)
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
