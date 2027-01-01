"""İmzalı log arşivi. Kamu SM yerine aynı protokolü konuşan yerel bir damga sunucusu kullanılır (kimlik başlığını çözer,
parolayı ve özeti denetler, EC384 sertifikayla imzalar). tests/run.sh logarc ile çalışır."""
import csv
import datetime as dt
import hashlib
import http.server
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import pyotp

BASE, SOCK = os.environ["HP_BASE"], os.environ["HP_SOCK"]
L = Path(os.environ["HP_CONF_DIR"]).parent
os.environ.update(HP_LOGARC_TAG="logarc", HP_LOGARC_CA=str(L / "kok.pem"), HP_LOGARC_TSA="http://127.0.0.1:8016")
sys.path.insert(0, "/opt/hostpanel-src/helper")
sys.path.append("/usr/lib/python3/dist-packages")
import hp_logarc as la  # noqa: E402

D = "hplog1.invalid"
T0 = dt.date.today()
DAYS = [(T0 - dt.timedelta(days=n)).isoformat() for n in (3, 2, 1, 0)]
cookie, csrf, bad = {}, "", 0


def check(name, cond, extra=""):
    global bad
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {str(extra)[:900]}"))
    bad += not cond


def helper(_action, **p):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(300)
        s.connect(SOCK)
        s.sendall((json.dumps({"action": _action, "params": p}) + "\n").encode())
        r = json.loads(s.makefile("rb").readline())
    if not r["ok"]:
        raise RuntimeError(r["error"])
    return r["data"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


opener = urllib.request.build_opener(NoRedirect)


def web(path, data=None):
    h = {"Cookie": "; ".join(f"{k}={v}" for k, v in cookie.items())} if cookie else {}
    if data is not None:
        data = urllib.parse.urlencode({"csrf": csrf, **data}).encode()
    try:
        r = opener.open(urllib.request.Request(BASE + path, data=data, headers=h), timeout=300)
    except urllib.error.HTTPError as e:
        r = e
    b = r.read()
    for sc in r.headers.get_all("set-cookie") or []:
        k, v = sc.split(";")[0].split("=", 1)
        cookie[k] = v
    return r.status, urllib.parse.unquote_plus(r.headers.get("location") or ""), b


def job(j):
    jid = j["job"] if isinstance(j, dict) else j.split("/jobs/")[1].split("?")[0]
    for _ in range(1200):
        j = helper("job_get", id=jid)
        if j["status"] != "running":
            return j
        time.sleep(0.1)
    raise SystemExit("iş bitmedi")


def sh(*a, **k):
    return subprocess.run(a, capture_output=True, text=True, **k)


def save(**kw):
    p = {"enabled": True, "remote": False, "keep_days": 730, "tsa": {"enabled": False, "user": "", "password": ""}}
    p.update(kw)
    return helper("logarc_save", **p)


def fails(text, fn, *a, **k):
    try:
        fn(*a, **k)
    except RuntimeError as e:
        return text in str(e)
    return False


# ---------------- sahte Kamu SM ----------------
PKI = L / "pki"
PKI.mkdir()
(PKI / "c.cnf").write_text(f"""[req]
distinguished_name=dn
[dn]
[ca]
basicConstraints=critical,CA:TRUE
keyUsage=critical,keyCertSign,cRLSign
[tsa]
basicConstraints=critical,CA:FALSE
extendedKeyUsage=critical,timeStamping
[t]
serial={PKI}/serial
signer_cert={PKI}/tsa.pem
certs={PKI}/ara.pem
signer_key={PKI}/tsa.key
signer_digest=sha384
default_policy=2.16.792.1.2.1.1.5.7.3.1
digests=sha256,sha384
ess_cert_id_alg=sha256
""")
(PKI / "serial").write_text("01\n")
for name, ext, by in (("kok", "ca", None), ("ara", "ca", "kok"), ("tsa", "tsa", "ara"), ("baska", "ca", None)):
    sh("openssl", "ecparam", "-name", "secp384r1", "-genkey", "-noout", "-out", str(PKI / f"{name}.key"), check=True)
    sh("openssl", "req", "-new", "-config", str(PKI / "c.cnf"), "-key", str(PKI / f"{name}.key"), "-subj", f"/CN=Deneme {name}", "-out", str(PKI / f"{name}.csr"), check=True)
    sign = ["-CA", str(PKI / f"{by}.pem"), "-CAkey", str(PKI / f"{by}.key"), "-CAcreateserial"] if by else ["-signkey", str(PKI / f"{name}.key")]
    sh("openssl", "x509", "-req", "-in", str(PKI / f"{name}.csr"), "-days", "2", "-sha384", "-extfile", str(PKI / "c.cnf"), "-extensions", ext, *sign, "-out", str(PKI / f"{name}.pem"), check=True)
shutil.copy(PKI / "kok.pem", L / "kok.pem")
USER, PW = "123456", "CokUzunDamgaParolasi42"
TSA = {"credit": 50, "mode": "", "seen": []}


def der(b, i=0):
    n, i = b[i + 1], i + 2
    if n & 128:
        k = n & 127
        n, i = int.from_bytes(b[i:i + k], "big"), i + k
    return b[i:i + n], i + n


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        TSA["seen"].append((dict(self.headers), body))
        seq, _ = der(bytes.fromhex(self.headers["identity"]))
        parts, i = [], 0
        while i < len(seq):
            v, i = der(seq, i)
            parts.append(v)
        user, salt, it, iv, enc = str(int.from_bytes(parts[0], "big")), parts[1], int.from_bytes(parts[2], "big"), parts[3], parts[4]
        dec = Cipher(algorithms.AES(hashlib.pbkdf2_hmac("sha256", PW.encode(), salt, it, 32)), modes.CBC(iv)).decryptor()
        plain = dec.update(enc) + dec.finalize()
        plain = plain[:-plain[-1]] if plain[-1] <= 16 else plain
        ms = self.headers.get("credit_req_time")
        want = hashlib.sha1((user + ms).encode()).digest() if ms else None
        out = b""
        if user != USER or it != 100:
            out = b"\x30\x1c\x30\x1a\x02\x01\x02\x30\x15\x0c\x13User 999 not known."
        elif ms:
            out = str(TSA["credit"]).encode() if plain == want else b"Invalid password error"
        else:
            q, r = PKI / "q", PKI / "r"
            q.write_bytes(body)
            text = sh("openssl", "ts", "-query", "-in", str(q), "-text").stdout
            digest = re.sub(r"[ -]", "", "".join(re.findall(r"^\s+[0-9a-f]{4} - ((?:[0-9a-f]{2}[ -]?){1,16})", text, re.M)))
            if plain.hex() != digest:
                out = b"\x30\x1c\x30\x1a\x02\x01\x02\x30\x15\x0c\x13Invalid credentials"
            else:
                if TSA["mode"] == "baska-ozet":
                    sh("openssl", "ts", "-query", "-digest", "ab" * 32, "-sha256", "-cert", "-out", str(q))
                sh("openssl", "ts", "-reply", "-config", str(PKI / "c.cnf"), "-section", "t", "-queryfile", str(q), "-out", str(r), check=True)
                out = r.read_bytes()
                if TSA["mode"] == "yalin":     # yalnızca imzalı belirteç döndüren sunucu
                    content, _ = der(out)
                    _, i = der(content)
                    out = content[i:]
                TSA["credit"] -= 1
        self.send_response(200)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 8016), Fake)
threading.Thread(target=srv.serve_forever, daemon=True).start()

# ---------------- açma ve web kaydı ----------------
try:
    helper("site_delete", domain=D, delete_files=True, delete_dbs=True)
except RuntimeError:
    pass
helper("site_create", domain=D, php="8.3")
helper("file_write", domain=D, path="public_html/index.php", content="<?php echo 'tamam';")
helper("file_write", domain=D, path="public_html/a.css", content="a{}")
vh = Path(f"/etc/nginx/sites-available/{D}")
c, loc, b = web("/login", {"username": "tester", "password": "TestSifre12345", "otp": pyotp.TOTP("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP").now(), "next": "/"})
check("giris", c == 303, c)
b = web("/logarchive")[2].decode()
csrf = re.search(r'name="csrf" value="([^"]+)"', b).group(1)
check("varsayilan kapali; nginx ayari yok", "Arşivi" in b or "arşivi" in b and not la.NGX_CONF.exists() and "5651" not in vh.read_text())
check("saklama suresi 365-730 disinda olamaz", fails("saklama", save, keep_days=364) and fails("saklama", save, keep_days=731))
check("hesapsiz damga acilamaz", fails("müşteri numarası", save, tsa={"enabled": True, "user": "5", "password": ""}))
check("hedefsiz harici kopya acilamaz", fails("Uzak yedek", save, remote=True))
c, loc, b = web("/logarchive", {"enabled": "1", "keep_days": "10"})
check("hatali ayar sayfada gorunur, yazilan korunur", c == 400 and 'class="alert err"' in b.decode() and 'value="10"' in b.decode(), c)
c, loc, b = web("/logarchive", {"enabled": "1", "keep_days": "730"})
check("arsiv acildi", c == 303 and "ok=" in loc and la.NGX_CONF.exists() and la.FMT in vh.read_text(), loc)
check("nginx ayari gecerli", sh("nginx", "-t").returncode == 0)
time.sleep(1)


def get(path, *a):
    return sh("curl", "-s", "-H", f"Host: {D}", *a, f"http://127.0.0.1{path}").stdout


get("/index.php?a=1&b=%22x%22", "-A", 'tuhaf " tarayici\\')
get("/a.css")
get("/", "-X", "POST", "-d", "gizli=icerik")
time.sleep(0.5)
rows = [json.loads(x) for x in la.WEB_LOG.read_text().splitlines() if f'"alan":"{D}"' in x]
check("web kaydi: kaynak/hedef IP, port, sayfa, islem, sonuc", len(rows) == 3 and rows[0]["sayfa"] == "/index.php?a=1&b=%22x%22" and rows[0]["kaynak_ip"] == "127.0.0.1"
      and int(rows[0]["kaynak_port"]) > 1023 and rows[0]["hedef_ip"] == "127.0.0.1" and rows[0]["hedef_port"] == "80" and rows[0]["sonuc"] == "200"
      and rows[0]["zaman"].startswith(DAYS[3]) and rows[0]["tarayici"] == 'tuhaf " tarayici\\' and rows[2]["islem"] == "POST", rows)
check("onbellekli dosya istegi de kaydedildi", rows[1]["sayfa"] == "/a.css", rows)
check("form icerigi kaydedilmez", "gizli" not in la.WEB_LOG.read_text())
check("dizinler kapali", oct(la.ROOT.stat().st_mode & 0o777) == "0o700" and oct(la.LOG_DIR.stat().st_mode & 0o777) == "0o750"
      and sh("runuser", "-u", vh.read_text() and sh("stat", "-c", "%U", f"/var/www/{D}").stdout.strip(), "--", "cat", str(la.WEB_LOG)).returncode != 0)

# tek sitenin arşiv dışı bırakılması
def kayit():
    return sum(f'"alan":"{D}"' in x for x in la.WEB_LOG.read_text().splitlines())


n0, own = kayit(), Path(f"/var/log/nginx/{D}.access.log")
r = helper("logarc_exclude", domain=D, excluded=True)
time.sleep(1)
get("/index.php?haric=1")
time.sleep(0.5)
check("arsiv disi site yazilmaz, kendi gunlugu surer", r["exclude"] == [D] and kayit() == n0 and str(la.WEB_LOG) not in vh.read_text() and "haric=1" in own.read_text(), (r, n0, kayit()))
check("ayar sayfasi istisnayi bilir", helper("logarc_get")["conf"]["exclude"] == [D])
try:
    helper("logarc_exclude", domain="yok.invalid", excluded=True)
    check("bilinmeyen site reddedilir", False)
except RuntimeError as e:
    check("bilinmeyen site reddedilir", "site bulunamadı" in str(e), e)
r = helper("logarc_exclude", domain=D, excluded=False)
time.sleep(1)
get("/a.css")
time.sleep(0.5)
check("geri eklenen site yeniden yazilir", r["exclude"] == [] and kayit() == n0 + 1 and str(la.WEB_LOG) in vh.read_text(), (r, n0, kayit()))

# ---------------- geçmiş günler ----------------
def line(day, ip, host, page, t="10:00:00"):
    return json.dumps({"zaman": f"{day}T{t}+03:00", "an": "1", "kaynak_ip": ip, "kaynak_port": "5", "baglanan_ip": ip, "baglanan_port": "5", "hedef_ip": "1.1.1.1",
                       "hedef_port": "443", "alan": host, "islem": "GET", "sayfa": page, "protokol": "HTTP/2.0", "sonuc": "200", "bayt": "9", "yonlendiren": "", "tarayici": "=1+1"},
                      separators=(",", ":")) + "\n"


def edit(fn):
    s = json.loads(la.STATE_FILE.read_text())
    fn(s)
    la.STATE_FILE.write_text(json.dumps(s))


edit(lambda s: s.update(first=DAYS[0]))
seg = la.LOG_DIR / "web-1.log"
seg.write_text(line(DAYS[0], "203.0.113.5", "ornek.com", "/ilk") + line(DAYS[1], "203.0.113.5", "www.ornek.com", "/iki") + "bozuk satir\n"
               + line(DAYS[1], "2001:db8::7", "baska.com", "/v6") + line(DAYS[2], "198.51.100.9", "ornek.com.tr", "/uc") + line(DAYS[3], "203.0.113.5", "ornek.com", "/bugun"))
j = job(web("/logarchive/run", {})[1])
s = la._state()
check("biten uc gun paketlendi, bugun bekliyor", j["status"] == "done" and [d["day"] for d in s["days"]] == DAYS[:3], j["log"])


def content(day, name="web.jsonl"):
    with tarfile.open(la._path(day, "tar.gz")) as t:
        return t.extractfile(f"{day}/{name}").read().decode()


check("satirlar kendi gunune ayrildi", "/ilk" in content(DAYS[0]) and "/iki" not in content(DAYS[0]) and content(DAYS[1]).count("\n") == 2 and "bozuk satir" in content(DAYS[0]) and "/uc" in content(DAYS[2])
      and not any("/bugun" in content(d) for d in DAYS[:3]), content(DAYS[1]))
rest = "".join(f.read_text() for f in la.LOG_DIR.glob("web*.log"))
check("bugunun satirlari duruyor", "/bugun" in rest and '"sayfa":"/a.css"' in rest)
man = [json.loads(la._path(d, "json").read_text()) for d in DAYS[:3]]
check("tutanak ozetleri dogru", all(m["paket_sha256"] == hashlib.sha256(la._path(d, "tar.gz").read_bytes()).hexdigest() for m, d in zip(man, DAYS))
      and all(f["sha256"] == hashlib.sha256(content(DAYS[2], f["ad"]).encode()).hexdigest() for f in man[2]["dosyalar"]))
check("gunler zincirli", man[0]["onceki_tutanak_sha256"] is None and man[1]["onceki_tutanak_sha256"] == hashlib.sha256(la._path(DAYS[0], "json").read_bytes()).hexdigest()
      and man[2]["onceki_gun"] == DAYS[1] and not man[2]["uyarilar"], man)
today_mail = io.BytesIO()
check("panel girisi, posta ve ssh kaynaklari okunur", la._logins(DAYS[3], today_mail) > 0 and b'"hesap": "tester"' in today_mail.getvalue()
      and all(isinstance(fn(DAYS[3], io.BytesIO()), int) for _, fn in la.SOURCES.values()))
check("ikinci calisma ayni gunu yeniden paketlemez", job(helper("logarc_run"))["status"] == "done" and [d["sha"] for d in la._state()["days"]] == [d["sha"] for d in s["days"]])

# ---------------- bozma denemeleri ----------------
ok = job(web("/logarchive/verify", {})[1])
check("saglam arsiv dogrulandi", ok["status"] == "done" and ok["result"]["days"] == 3 and not ok["result"]["bad"], ok["log"])


def tamper(name, fn, *want):
    bk = L / "bk"
    shutil.copytree(la.ROOT, bk)
    fn()
    j_ = job(helper("logarc_verify"))
    check(f"yakalandi: {name}", j_["status"] == "failed" and all(w in "\n".join(j_["log"]) for w in want), j_["log"])
    shutil.rmtree(la.ROOT)
    shutil.copytree(bk, la.ROOT)
    shutil.rmtree(bk)


def write(p, b_):
    p.unlink()
    p.write_bytes(b_)


def forge():
    """Paketi, tutanağı ve durum dosyasını birlikte değiştiren biri: zincir ele verir"""
    write(la._path(DAYS[1], "tar.gz"), b"sahte")
    m = dict(man[1], paket_sha256=hashlib.sha256(b"sahte").hexdigest())
    write(la._path(DAYS[1], "json"), json.dumps(m).encode())
    edit(lambda s_: s_["days"][1].update(sha=hashlib.sha256(json.dumps(m).encode()).hexdigest()))


tamper("paket degisti", lambda: write(la._path(DAYS[0], "tar.gz"), b"x"), DAYS[0], "paketi değiştirilmiş")
tamper("tutanak degisti", lambda: write(la._path(DAYS[1], "json"), la._path(DAYS[1], "json").read_bytes() + b" "), DAYS[1], "tutanak değiştirilmiş")
tamper("paket + tutanak + durum birlikte degisti", forge, DAYS[2], "zinciri kopuk")
tamper("aradan gun silindi", lambda: edit(lambda s_: s_["days"].pop(1)), DAYS[1], "gün eksik")
tamper("dosya silindi", lambda: la._path(DAYS[0], "tar.gz").unlink(), "dosyası yok")

# ---------------- zaman damgası ----------------
save(tsa={"enabled": False, "user": USER, "password": "YanlisParola123456"})
check("parola sayfaya ve yanita yazilmaz", "YanlisParola" not in json.dumps(helper("logarc_get")) + web("/logarchive")[2].decode() and oct(la.CONF_FILE.stat().st_mode & 0o777) == "0o600")
check("yanlis parola anlasilir", fails("doğrulanamadı", helper, "logarc_test"))
save(tsa={"enabled": True, "user": USER, "password": ""})
j = job(helper("logarc_run"))
check("yanlis parolayla damga hatasi gorunur, paket durur", j["status"] == "failed" and "damga vermedi" in "\n".join(j["log"]) and not la._state()["days"][-1]["stamp"], j["log"])
check("numara degisince eski parola gonderilmez", fails("parolası gerekli", save, tsa={"enabled": True, "user": "777", "password": ""}))
save(tsa={"enabled": True, "user": USER, "password": PW})
c, loc, b = web("/logarchive/test", {})
check("hesap denemesi kontoru gosterir", "Kalan damga hakkı: 50" in loc, loc)
TSA["mode"] = "baska-ozet"
j = job(helper("logarc_run"))
check("baska ozete ait damga reddedildi", j["status"] == "failed" and "ait değil" in "\n".join(j["log"]) and not la._path(DAYS[2], "tsr").exists(), j["log"])
TSA["mode"], n0 = "yalin", TSA["credit"]
j = job(helper("logarc_run"))
s = la._state()
check("son gun damgalandi, tek kontor harcandi", j["status"] == "done" and s["days"][-1]["stamp"]["ok"] and TSA["credit"] == n0 - 1 and not s["days"][0]["stamp"], (j["log"], s["days"][-1]))
job(helper("logarc_run"))
check("ayni gun ikinci kez damgalanmaz", TSA["credit"] == n0 - 1)
sent = TSA["seen"][-1]
check("Kamu SM'ye kayit ve parola gitmez", PW not in str(sent) and len(sent[1]) < 200 and "ornek" not in str(sent))
g = helper("logarc_get")
check("damgasiz gunler sonraki damganin kapsaminda", [d["cover"] for d in g["days"]] == [DAYS[2]] * 3, g["days"])
r = sh("openssl", "ts", "-verify", "-data", str(la._path(DAYS[2], "json")), "-in", str(la._path(DAYS[2], "tsr")), "-CAfile", str(L / "kok.pem"))
check("damga panelden bagimsiz dogrulanir", "Verification: OK" in r.stdout + r.stderr, r.stderr)
tamper("damga baska dosyaya ait", lambda: write(la._path(DAYS[2], "tsr"), (PKI / "r").read_bytes()[:-9]), "damga")
shutil.copy(PKI / "baska.pem", L / "kok.pem")
j = job(helper("logarc_verify"))
check("taninmayan kok yakalanir", j["status"] == "failed" and "zaman damgası doğrulanamadı" in "\n".join(j["log"]), j["log"])
shutil.copy(PKI / "kok.pem", L / "kok.pem")
j = job(helper("logarc_verify"))
check("damgali arsiv dogrulandi", j["status"] == "done" and j["result"]["stamped"] == 1, j["log"])

# ---------------- harici kopya ----------------
far = L / "uzak"
helper("remote_save", enabled=False, type="local", path="yedek", keep_days=1, local={"dir": str(far)})
save(remote=True, tsa={"enabled": True, "user": USER, "password": ""})
j = job(helper("logarc_run"))
got = sorted(f.name for f in (far / "yedek-log").rglob("*") if f.is_file())
check("harici kopya: paket, tutanak, damga", j["status"] == "done" and len(got) == 7 and f"{DAYS[2]}.tsr" in got and la._state()["days"][0]["remote"], (j["log"], got))
target = far / "yedek-log" / DAYS[0][:4] / f"{DAYS[0]}.json"
orig = target.read_bytes()
bk = L / "bk2"
shutil.copytree(la.ROOT, bk)
write(la._path(DAYS[0], "json"), orig + b"  ")
edit(lambda s_: s_["days"][0].update(remote=0))
j = job(helper("logarc_run"))
check("oynanmis dosya uzaktaki kopyanin ustune yazilamaz", j["status"] == "failed" and target.read_bytes() == orig, j["log"])
shutil.rmtree(la.ROOT)
shutil.copytree(bk, la.ROOT)

# ---------------- dışa aktarma ----------------
check("gecersiz suzgec reddedildi", "err=" in web("/logarchive/export", {"from": DAYS[0], "to": DAYS[2], "ip": "1;2"})[1] and "err=" in web("/logarchive/export", {"from": "x", "to": DAYS[2]})[1]
      and "err=" in web("/logarchive/export", {"from": DAYS[2], "to": DAYS[0]})[1])
loc = web("/logarchive/export", {"from": DAYS[0], "to": DAYS[2], "text": "ornek.com"})[1]
j = job(loc)
check("is sayfasinda indirme dugmesi", "ZIP dosyasını indir" in web(f"/jobs/{j['id']}")[2].decode())
c, h, b = web(f"/logarchive/export/{j['id']}")
z = zipfile.ZipFile(io.BytesIO(b))
rows = [r for n in z.namelist() if n.endswith("-web.csv") for r in list(csv.DictReader(io.StringIO(z.read(n).decode("utf-8-sig"))))]
check("alan adi suzgeci: alt ad dahil, benzer ad haric", sorted(r["sayfa"] for r in rows) == ["/iki", "/ilk"], rows)
check("hesap tablosunda formul calismaz", rows[0]["tarayici"] == "'=1+1", rows[0])
check("tutanak, damga ve kok pakette; ozgun paket istenmedikce yok", {f"tutanak/{DAYS[2]}.tsr", f"tutanak/{DAYS[0]}.json", "kamusm-kok.pem", "BENIOKU.txt"} <= set(z.namelist())
      and not any(n.startswith("paket/") for n in z.namelist()), z.namelist())
time.sleep(0.5)     # dosya, yanıt bittikten hemen sonra silinir
check("dosya bir kez indirilir", "yeniden oluştur" in web(f"/logarchive/export/{j['id']}")[1])
j = job(helper("logarc_export", **{"from": DAYS[0], "to": DAYS[2], "ip": "2001:db8::/64", "full": True}))
z = zipfile.ZipFile(f"/opt/hostpanel/data/spool/{j['result']['token']}")
rows = [r for n in z.namelist() if n.endswith("-web.csv") for r in csv.DictReader(io.StringIO(z.read(n).decode("utf-8-sig")))]
check("IP agi suzgeci ve ozgun paketler", [r["sayfa"] for r in rows] == ["/v6"] and hashlib.sha256(z.read(f"paket/{DAYS[1]}.tar.gz")).hexdigest() == man[1]["paket_sha256"], rows)
Path(f"/opt/hostpanel/data/spool/{j['result']['token']}").unlink()
net = la.ipaddress.ip_network("203.0.113.5")
check("metin kayitlarinda IP tam eslesir", la._match("from [203.0.113.5]:25", net, "") and la._match("rip=203.0.113.5, lip", net, "") and not la._match("203.0.113.50", net, "")
      and not la._match("1203.0.113.5", net, "") and la._match("TO=<Ali@Ornek.com>", None, "ali@ornek.com"))

# ---------------- yarıda kalma, geç satır, süre, kapatma ----------------
la._dirs()
with la._LOCK:
    s = la._state()
    s["days"].pop()                          # dün henüz paketlenmemiş gibi
    old = la._path(DAYS[2], "tar.gz")
    for e in ("tar.gz", "json", "tsr"):
        la._path(DAYS[2], e).unlink()
    with open(seg if seg.exists() else la.LOG_DIR / "web-2.log", "a") as f:
        f.write(line(DAYS[0], "192.0.2.1", "gec.com", "/gec-satir"))
    real = la._finish
    la._finish = lambda: (_ for _ in ()).throw(KeyboardInterrupt)   # tam o anda elektrik kesildi
    try:
        la.seal(DAYS[2], s)
    except KeyboardInterrupt:
        pass
    la._finish = real
    half = not la._path(DAYS[2], "json").exists() and la.COMMIT.exists()
    la._finish()
s = la._state()
check("yarida kesilen paketleme tamamlanir", half and s["days"][-1]["day"] == DAYS[2] and la._path(DAYS[2], "json").exists() and not la.COMMIT.exists())
check("gec gelen satir kaybolmaz, sonraki pakete girer", "/gec-satir" in content(DAYS[2]))
check("bugunun satirlari hala tek kopya", "".join(f.read_text() for f in la.LOG_DIR.glob("web*.log") if f.name not in s["segments"] or not s["segments"][f.name]).count("/bugun") == 1, s["segments"])
v = la.verify(s)
check("kesinti sonrasi zincir saglam", not v["bad"], v)
with la._LOCK:
    x = json.loads(json.dumps(s))
    la.prune(x, -0 + (T0 - la._day(DAYS[1])).days)     # DAYS[1]'den eskiler silinir
check("suresi dolan gun silindi, zincir dogrulanir", [d["day"] for d in x["days"]] == DAYS[1:3] and not la._path(DAYS[0], "json").exists() and not la.verify(x)["bad"], la.verify(x))
check("bekleyen gun hesabi: kapali kalinan gunler atlanir",
      la.pending({"first": DAYS[0], "days": [], "pruned": None, "off": "", "gaps": [[DAYS[0], DAYS[2]]]}, True) == [DAYS[0], DAYS[2]]
      and la.pending({"first": DAYS[0], "days": [], "pruned": None, "off": DAYS[1], "gaps": []}, False) == DAYS[:2])
save(enabled=False)
check("kapatinca nginx kaydi durur, arsiv kalir", not la.NGX_CONF.exists() and la.FMT not in vh.read_text() and sh("nginx", "-t").returncode == 0 and la._path(DAYS[2], "json").exists())
check("sorun yokken uyari yok", la.problems() == [])
edit(lambda s_: s_.update(off=DAYS[1]))
save()
check("yeniden acilinca bosluk tutanaga gecer", la._state()["gaps"] == [[DAYS[1], DAYS[3]]] and la.NGX_CONF.exists())
save(enabled=False)
helper("site_delete", domain=D, delete_files=True, delete_dbs=True)
check("Kamu SM kokleri gomulu ve gecerli", sh("openssl", "crl2pkcs7", "-nocrl", "-certfile", "/opt/hostpanel-src/helper/kamusm-kok.pem").returncode == 0
      and Path("/opt/hostpanel-src/helper/kamusm-kok.pem").read_text().count("BEGIN CERT") == 2)
srv.shutdown()
print("\nSONUC:", "HATA VAR" if bad else "HEPSI GECTI")
sys.exit(1 if bad else 0)
