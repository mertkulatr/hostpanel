"""FTP hesapları ve detaylı loglar. Ayrı porttaki gerçek ProFTPD'ye bağlanır; posta satırları gerçek biçimleriyle verilir.
tests/run.sh ftp ile çalışır."""
import csv
import ftplib
import io
import json
import os
import re
import socket
import sqlite3
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyotp

BASE, SOCK, DB = os.environ["HP_BASE"], os.environ["HP_SOCK"], os.environ["HP_TEST_DB"]
os.environ.update(HP_FTP_TAG="ftp", HP_MIGRATE="0")
sys.path.insert(0, "/opt/hostpanel-src/helper")
sys.path.insert(1, "/opt/hostpanel-src/tests")
sys.path.append("/usr/lib/python3/dist-packages")
import accounts_tool  # noqa: E402
import hp_events as ev  # noqa: E402
import hp_ftp as hf  # noqa: E402

A, B = "hpftp1.invalid", "hpftp2.invalid"
W = Path("/var/www")
PW, PW2 = "Ftp-Deneme-123", "Baska-Sifre-456"
bad = 0
CHAIN = """umask 077; mkdir -p "$1"; cd "$1"; ec() { openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out $1; }
ec kok.key; ec ara.key; ec key.pem; printf 'basicConstraints=critical,CA:TRUE' > ca.ext; printf 'subjectAltName=DNS:ftp.test' > alt.ext
openssl req -x509 -new -key kok.key -subj /CN=kok -days 2 -out kok.pem
openssl req -new -key ara.key -subj /CN=ara | openssl x509 -req -CA kok.pem -CAkey kok.key -set_serial 1 -days 2 -extfile ca.ext -out chain.pem
openssl req -new -key key.pem -subj /CN=ftp.test | openssl x509 -req -CA chain.pem -CAkey ara.key -set_serial 2 -days 2 -extfile alt.ext -out cert.pem"""


def check(name, cond, extra=""):
    global bad
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {str(extra)[:1200]}"))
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


def err(fn, *a, **k):
    try:
        fn(*a, **k)
        return ""
    except (RuntimeError, ftplib.Error, OSError, EOFError) as e:
        return str(e) or type(e).__name__


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Web:
    def __init__(self):
        self.c, self.csrf, self.o = {}, "", urllib.request.build_opener(NoRedirect)

    def __call__(self, path, data=None, raw=None, ctype=None):
        h = {"Cookie": "; ".join(f"{k}={v}" for k, v in self.c.items()), "User-Agent": "TestTarayici/1"}
        if data is not None:
            raw = urllib.parse.urlencode({"csrf": self.csrf, **data}, doseq=True).encode()
        if ctype:
            h["Content-Type"] = ctype
        try:
            r = self.o.open(urllib.request.Request(BASE + path, data=raw, headers=h), timeout=300)
        except urllib.error.HTTPError as e:
            r = e
        b = r.read().decode("utf-8", "replace")
        for sc in r.headers.get_all("set-cookie") or []:
            k, v = sc.split(";")[0].split("=", 1)
            self.c[k] = v
        return r.status, urllib.parse.unquote_plus(r.headers.get("location") or ""), b

    def login(self, user, pw, totp=None):
        r = self("/login", {"username": user, "password": pw, "next": "/", "otp": pyotp.TOTP(totp).now() if totp else ""})
        m = re.search(r'name="csrf" value="([^"]+)"', self("/account")[2])
        self.csrf = m[1] if m else ""
        return r


def job(j):
    for _ in range(1200):
        x = helper("job_get", id=j["job"])
        if x["status"] != "running":
            return x
        time.sleep(0.1)
    raise SystemExit("iş bitmedi")


CTX = ssl._create_unverified_context()


def ftp(user, pw, tls=True):
    f = ftplib.FTP_TLS(context=CTX, timeout=20) if tls else ftplib.FTP(timeout=20)
    f.connect("127.0.0.1", hf.PORT)
    f.login(user, pw)
    if tls:
        f.prot_p()
    return f


def q(view, **k):
    time.sleep(0.3)
    ev_last()
    return helper("events_query", view=view, **k)["rows"]


def ev_last():
    time.sleep(5.1 if time.time() - ev_last.t < 5.2 else 0)
    ev_last.t = time.time()


ev_last.t = 0

for d in (A, B):
    if any(x["domain"] == d for x in helper("site_list")):   # yarıda kalan önceki test
        helper("site_delete", domain=d, delete_files=True, delete_dbs=True)
    helper("site_create", domain=d, php="8.3")
accounts_tool.setup(DB, A, "hpposta.invalid")
UA, UB = (W / A).owner(), (W / B).owner()

# ---- kapalıyken
check("kapaliyken hesap acilamaz", "kapalı" in err(helper, "ftp_add", domain=A, name="ali", password=PW))
subprocess.run(["bash", "-ec", CHAIN, "x", str(hf.DIR)], check=True, capture_output=True)
j = job(helper("ftp_enable", plain=False))
check("FTP acildi", j["status"] == "done" and helper("ftp_status")["active"], j)
conf = hf.PCONF.read_text()
check("ayar: kopyalama ve calistirma modulleri yok, dosyalar yalniz root'a acik", "mod_copy" not in conf and "mod_exec" not in conf and hf.PCONF.stat().st_mode & 0o077 == 0)

tls = ssl.create_default_context(cafile=str(hf.DIR / "kok.pem"))
with socket.create_connection(("127.0.0.1", hf.PORT), 10) as s:
    s.recv(200), s.sendall(b"AUTH TLS\r\n"), s.recv(200)
    e = err(lambda: tls.wrap_socket(s, server_hostname="ftp.test").version())
check("EC sertifika ve ara sertifika gonderilir, kok ile dogrulanir", not e, e)

# ---- hesap denetimleri
helper("ftp_add", domain=A, name="ali", password=PW)
helper("ftp_add", domain=A, name="hepsi", password=PW, dir="")
helper("ftp_add", domain=B, name="ali", password=PW2)
(W / A / "public_html" / "disari").symlink_to(W / B)
for name, k in {"kisa sifre": {"password": "kisa"}, "gecersiz ad": {"name": "a:b"}, "satir sonu": {"name": "a\nroot"}, "ayni ad": {"name": "ali"},
                "ust dizin": {"dir": "../" + B}, "olmayan klasor": {"dir": "yok"}, "baglanti": {"dir": "public_html/disari"}, "iki nokta": {"dir": "a:b"}}.items():
    check(f"hesap reddi: {name}", err(helper, "ftp_add", **{"domain": A, "name": "yeni", "password": PW, "dir": "public_html", **k}))
check("sifre ozeti hicbir yanitta donmez", "$6$" not in json.dumps([helper("site_get", domain=A), helper("ftp_list", domain=A), helper("ftp_status")]))
check("hesap dosyasi yalniz root'a acik", hf.USERS.stat().st_mode & 0o077 == 0)

# ---- bağlantı
check("sifresiz (TLS'siz) baglanti reddedilir", "TLS" in err(ftp, f"ali@{A}", PW, tls=False))
check("yanlis sifre reddedilir", "530" in err(ftp, f"ali@{A}", "yanlis"))
check("baska sitenin sifresi gecmez", "530" in err(ftp, f"ali@{A}", PW2))
for u in ("root", UA, "www-data"):
    check(f"linux kullanicisi giremez: {u}", "530" in err(ftp, u, ""))
f = ftp(f"ali@{A}", PW)
f.storbinary("STOR yeni dosya ş.txt", io.BytesIO(b"x" * 1000))
f.storbinary("STOR yeni dosya ş.txt", io.BytesIO(b"y" * 2000))
p = W / A / "public_html" / "yeni dosya ş.txt"
check("dosya sitenin kullanicisiyla yazildi", p.owner() == UA and p.stat().st_mode & 0o777 == 0o644 and p.read_bytes() == b"y" * 2000, p.stat())
f.mkd("klasor")
f.rename("yeni dosya ş.txt", "klasor/tasindi.txt")
f.sendcmd("SITE CHMOD 640 klasor/tasindi.txt")
buf = io.BytesIO()
f.retrbinary("RETR klasor/tasindi.txt", buf.write)
check("indirme", buf.getvalue() == b"y" * 2000)
check("kok dizin hesabin klasoru", f.pwd() == "/" and "public_html" not in f.nlst())
check("ust dizine cikilamaz", (f.cwd("/"), f.sendcmd("CDUP"), f.pwd())[2] == "/")
check("baglantiyla baska siteye gecilemez", err(f.cwd, "disari") and not [x for x in f.nlst() if x == "logs"])
check("SITE CPFR / EXEC yok", err(f.sendcmd, "SITE CPFR klasor") and err(f.sendcmd, "SITE EXEC id"))
f.delete("klasor/tasindi.txt")
f.rmd("klasor")
check("silme hatasi", "550" in err(f.delete, "olmayan.txt"))
f.quit()
g = ftp(f"hepsi@{A}", PW)
check("bos klasor: sitenin tamami", "public_html" in g.nlst())
g2 = ftp(f"ali@{B}", PW2)

# ---- şifre, askı, silme açık bağlantıyı da keser
helper("ftp_password", domain=A, name="hepsi", password=PW2)
time.sleep(0.5)
check("sifre degisince acik baglanti kapanir", err(g.nlst))
check("baska sitenin baglantisi surer", g2.pwd() == "/")
check("eski sifre gecmez, yeni gecer", "530" in err(ftp, f"hepsi@{A}", PW) and not err(ftp(f"hepsi@{A}", PW2).quit))
g = ftp(f"ali@{A}", PW)
helper("site_suspend", domain=A, suspended=True, note="")
time.sleep(0.5)
check("aski: acik baglanti kapanir, giris olmaz", err(g.nlst) and "530" in err(ftp, f"ali@{A}", PW))
helper("site_suspend", domain=A, suspended=False, note="")
check("aski kalkinca giris acilir", not err(ftp(f"ali@{A}", PW).quit))
import hp_core  # noqa: E402
st = hp_core.load(B)
st["over_quota"] = True
hp_core.save(st)
hf._write_conf(hf.load_conf())
subprocess.run(["systemctl", "reload", hf.UNIT], check=True)
time.sleep(1)
g = ftp(f"ali@{B}", PW2)
check("kota dolunca yazilamaz, silinebilir", err(g.storbinary, "STOR a.txt", io.BytesIO(b"1")) and not err(g.delete, "index.html") or "index.html" not in g.nlst(), g.nlst())
g.quit()
st["over_quota"] = False
hp_core.save(st)
g = ftp(f"ali@{A}", PW)
helper("ftp_delete", domain=A, name="ali")
time.sleep(0.5)
check("hesap silinince baglanti ve giris biter", err(g.nlst) and "530" in err(ftp, f"ali@{A}", PW))
check("dosyalar kalir", (W / A / "public_html").is_dir())

# ---- fail2ban süzgeci
flt = hf.CONF_FILE.parent / "f2b.conf"
flt.write_text(hf.FILTER_TEXT)
r = subprocess.run(["fail2ban-regex", str(hf.LOG), str(flt)], capture_output=True, text=True).stdout
n = sum(1 for ln in hf.LOG.read_text().splitlines() if "\tPASS\t530\t" in ln)
check("fail2ban hatali girisleri sayar", n > 3 and f"{n} matched" in r, r[-600:])
one = subprocess.run(["fail2ban-regex", "-o", "ip", str(hf.LOG), str(flt)], capture_output=True, text=True).stdout.split()
check("fail2ban adresi dogru okur", set(one) == {"127.0.0.1"}, one)
evil = "2026-12-29 10:00:00,000\t1\tftps\t9.9.9.9\t5\t1.1.1.1\tx PASS 530 8.8.8.8\tUSER\t331\t-\tfalse\t-\t-\t-\tUSER x"
check("kullanici adina yazilan adres sayilmaz", " 0 matched" in subprocess.run(["fail2ban-regex", evil, str(flt)], capture_output=True, text=True).stdout)

# ---- detaylı log: FTP
rows = q("ftp", domain=A, limit=500)
acts = [(r["action"], r["ok"], r["detail"]) for r in rows]
want = [("file_create", 1, "/public_html/yeni dosya ş.txt"), ("file_write", 1, "/public_html/yeni dosya ş.txt"), ("file_mkdir", 1, "/public_html/klasor"),
        ("file_chmod", 1, "/public_html/klasor/tasindi.txt (640)"), ("file_download", 1, "/public_html/klasor/tasindi.txt"),
        ("file_delete", 1, "/public_html/klasor/tasindi.txt"), ("file_rmdir", 1, "/public_html/klasor"), ("file_delete", 0, "/public_html/olmayan.txt"),
        ("login", 0, "hatalı kullanıcı adı veya şifre")]
check("FTP: olusturma, degistirme, silme... IP ile", all(w in acts for w in want) and {r["ip"] for r in rows} == {"127.0.0.1"}, (acts, [w for w in want if w not in acts]))
check("FTP: tasima", any(a == "file_rename" and "yeni dosya ş.txt -> /public_html/klasor/tasindi.txt" in d for a, _, d in acts), acts)
s = [r for r in rows if r["action"] == "login" and r["ok"]][-1]
check("FTP: giris, cikis ve aktarilan veri", s["user"] == f"ali@{A}" and s["end"] >= s["ts"] and s["bin"] == 3000 and s["bout"] == 2000, s)
check("FTP: baska sitenin kaydi gelmez", all(r["domain"] == A for r in rows))
n = len(rows)
check("ikinci okumada kayit cogalmaz", len(q("ftp", domain=A, limit=500)) == n)
os.rename(hf.LOG, str(hf.LOG) + ".1")
subprocess.run(["systemctl", "kill", "-s", "HUP", "--kill-who=main", hf.UNIT], check=True)
time.sleep(1)
err(ftp, f"dondu@{A}", "x")
r = q("ftp", domain=A, limit=500)
check("gunluk dondurulunce kayit surer, cogalmaz", len(r) == n + 1 and r[0]["user"] == f"dondu@{A}", (len(r), n))

# ---- panel: müşteri girişi, dosya işlemleri, çıkış
adm, mus = Web(), Web()
adm.login("tester", "TestSifre12345", "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP")
check("yonetici girdi", adm("/logarchive/detail")[0] == 200)
Web().login("aktarmust", "yanlis-sifre")
mus.login("aktarmust", "MusteriSifre1")
c, loc, b = mus(f"/sites/{A}/ftp")
check("musteri FTP sekmesini gorur", c == 200 and f"hepsi@{A}" in b, (c, loc))
c, loc, b = mus(f"/sites/{A}/ftp", {"name": "Musteri", "password": PW, "dir": "public_html"})
check("musteri hesap acar", "ok=" in loc and not err(ftp(f"musteri@{A}", PW).quit), loc)
check("musteri baska siteye erisemez", mus(f"/sites/{B}/ftp")[0] == 404 and mus(f"/sites/{B}/ftp", {"name": "x", "password": PW})[0] == 404)
check("musteri genel loglari ve ayari goremez", mus("/logarchive/detail")[0] == 403 and mus("/settings/ftp")[0] == 403 and mus("/mailsrv/detail")[0] == 403)
# ---- pakete göre FTP hakkı
n0 = len(helper("ftp_list", domain=A)["accounts"])
def hak(n):  # noqa: E302
    with sqlite3.connect(DB, timeout=10) as db:
        db.execute("UPDATE admins SET max_ftp=? WHERE username='aktarmust'", (n,))
hak(n0 + 2)
with ThreadPoolExecutor(6) as ex:
    got = list(ex.map(lambda i: mus(f"/sites/{A}/ftp", {"name": f"hak{i}", "password": PW, "dir": "public_html"})[1], range(6)))
c, loc, b = mus(f"/sites/{A}/ftp")
check("ayni anda 6 istek: FTP hakki asilmaz", sum("ok=" in x for x in got) == 2 and len(helper("ftp_list", domain=A)["accounts"]) == n0 + 2, got)
check("dolu FTP hakki sayfada yazar, form kapanir", f"{n0 + 2} / {n0 + 2}" in b and "hakkı dolu" in b and 'id="ftp-add"' not in b)
hak(1)
check("hak dusunce var olan hesap calisir, yenisi acilmaz", not err(ftp(f"musteri@{A}", PW).quit) and "err=" in mus(f"/sites/{A}/ftp", {"name": "fazla", "password": PW})[1])
hak(0)
check("0 = sinirsiz", "ok=" in mus(f"/sites/{A}/ftp", {"name": "fazla", "password": PW})[1])
for a in helper("ftp_list", domain=A)["accounts"]:
    if a["name"].startswith("hak") or a["name"] == "fazla":
        helper("ftp_delete", domain=A, name=a["name"])
F = f"/sites/{A}/files"
mus(F + "/save", {"path": "public_html/a.php", "content": "1"})
mus(F + "/save", {"path": "public_html/a.php", "content": "22"})
mus(F + "/op", {"op": "rename", "path": "public_html", "paths": "public_html/a.php", "name": "b.php"})
mus(F + "/op", {"op": "delete", "path": "public_html", "paths": "public_html/b.php"})
mus(F + "/op", {"op": "rename", "path": "public_html", "paths": "public_html/yok.php", "name": "c.php"})
for ow in ("", "1"):
    body = "".join(f'--S\r\nContent-Disposition: form-data; name="{k}"{x}\r\n\r\n{v}\r\n' for k, x, v in
                   (("csrf", "", mus.csrf), ("path", "", "public_html"), ("overwrite", "", ow), ("files", '; filename="y.txt"', "veri"))) + "--S--\r\n"
    mus(F + "/upload", raw=body.encode(), ctype="multipart/form-data; boundary=S")
rows = q("dosya", domain=A, user="aktarmust", limit=100)
acts = [(r["action"], r["ok"], r["detail"].split(" (")[0].split(" [")[0]) for r in rows][::-1]
check("panel dosya islemleri: olusturma, degistirme, ad, silme, hata, yukleme", [a[:2] for a in acts] ==
      [("file_create", 1), ("file_write", 1), ("file_rename", 1), ("file_delete", 1), ("file_rename", 0), ("file_upload", 1), ("file_overwrite", 1)]
      and acts[0][2] == "/public_html/a.php" and all(r["ip"] == "127.0.0.1" and r["proto"] == "panel" for r in rows), acts)
mus("/logout", {})
rows = [r for r in q("oturum", text="aktarmust")]
check("panel girisi, cikisi ve hatali giris IP ile", len(rows) == 2 and rows[0]["ok"] and rows[0]["end"] and rows[0]["detail"] == "çıkış yaptı" and rows[0]["ip"] == "127.0.0.1"
      and rows[0]["ua"] == "TestTarayici/1" and not rows[1]["ok"], rows)
# süresi dolan oturum: son hareket + hareketsizlik sınırı
mus.login("aktarmust", "MusteriSifre1")
with sqlite3.connect(DB, timeout=10) as db:
    t = int(time.time()) - 7000
    db.execute("UPDATE sessions SET created=?, last_seen=? WHERE admin_id=(SELECT id FROM admins WHERE username='aktarmust')", (t, t))
mus("/sites")
r = q("oturum", text="aktarmust")[0]
check("suresi dolan oturumun bitisi dogru anla yazilir", r["detail"] == "süresi doldu" and r["end"] == t + 1800, (r, t))
c, loc, b = adm("/logarchive/detail?view=oturum")
check("sayfa: panel girisleri", c == 200 and "çıkış yaptı" in b and "hatalı giriş" in b)

# ---- e-posta
c = ev._db()
T = int(time.time()) - 600
L = [(0, "postfix/submission/smtpd", "10", "connect from ev.example[203.0.113.7]"),
     (1, "dovecot", "2", "auth-worker(55): conn unix:auth-worker (pid=54,uid=114): auth-worker<3>: passwd-file(ali@hpposta.invalid,203.0.113.7): Password mismatch"),
     (1, "dovecot", "2", "auth: passwd-file(ali@hpposta.invalid,203.0.113.7): unknown user"),
     (1, "postfix/submission/smtpd", "10", "warning: ev.example[203.0.113.7]: SASL PLAIN authentication failed: UGFzc3dvcmQ6"),
     (2, "postfix/submission/smtpd", "10", "4RABC0123: client=ev.example[203.0.113.7], sasl_method=PLAIN, sasl_username=ali@hpposta.invalid"),
     (2, "postfix/cleanup", "11", "4RABC0123: message-id=<bir@ornek>"),
     (2, "postfix/qmgr", "12", "4RABC0123: from=<ali@hpposta.invalid>, size=5120, nrcpt=2 (queue active)"),
     (3, "postfix/submission/smtpd", "10", "disconnect from ev.example[203.0.113.7] ehlo=2 starttls=1 auth=1/2 mail=1 rcpt=2 data=1 quit=1 commands=8/9"),
     (4, "postfix/smtp", "13", "4RABC0123: to=<dis@uzak.example>, relay=mx.uzak.example[198.51.100.9]:25, delay=2, delays=0.1/0/1/1, dsn=4.0.0, status=deferred (host busy)"),
     (9, "postfix/smtp", "13", "4RABC0123: to=<dis@uzak.example>, relay=mx.uzak.example[198.51.100.9]:25, delay=7, delays=0.1/0/1/1, dsn=2.0.0, status=sent (250 ok)"),
     (9, "postfix/lmtp", "13", "4RABC0123: to=<gizli@baska.invalid>, relay=x[private/dovecot-lmtp], delay=7, delays=0.1/0/1/1, dsn=2.0.0, status=sent (250 ok)"),
     (9, "postfix/qmgr", "12", "4RABC0123: removed"),
     (10, "dovecot", "3", "imap-login: Login: user=<ali@hpposta.invalid>, method=PLAIN, rip=203.0.113.7, lip=192.0.2.1, lport=993, mpid=77, TLS, session=<abc/1>"),
     (11, "dovecot", "3", "pop3-login: Login: user=<veli@baska.invalid>, method=PLAIN, rip=2001:db8::5, lip=2001:db8::1, lport=995, mpid=78, TLS, session=<abc/2>"),
     (12, "dovecot", "3", "imap-login: Disconnected: Connection closed (auth failed, 1 attempts in 2 secs): user=<ali@hpposta.invalid>, method=PLAIN, rip=203.0.113.66, lip=192.0.2.1, lport=993, TLS, session=<abc/3>"),
     (20, "dovecot", "3", "imap(ali@hpposta.invalid)<77><abc/1>: Disconnected: Logged out in=120 out=4500 deleted=0 expunged=0 trashed=0 hdr_count=1"),
     (21, "dovecot", "3", "pop3(veli@baska.invalid)<78><abc/2>: Disconnected: Logged out in=40 out=900 top=0/0, retr=1/800, del=0/3, size=900"),
     (25, "webmail", "4", 'hostpanel webmail olay {"e": "giris", "s": "s1", "user": "ali@hpposta.invalid", "ip": "203.0.113.8", "ua": "Tarayici"}'),
     (26, "webmail", "4", 'hostpanel webmail olay {"e": "gonder", "id": "<web1@x>", "user": "ali@hpposta.invalid", "ip": "203.0.113.8"}'),
     (27, "postfix/webmail/smtpd", "14", "connect from localhost[127.0.0.1]"),
     (27, "postfix/webmail/smtpd", "14", "4RABC0999: client=localhost[127.0.0.1], sasl_method=LOGIN, sasl_username=ali@hpposta.invalid"),
     (27, "postfix/cleanup", "11", "4RABC0999: message-id=<web1@x>"),
     (28, "postfix/smtpd", "15", "4RABC0777: client=kotu.example[198.51.100.66]"),
     (28, "postfix/cleanup", "11", "4RABC0777: message-id=<web1@x>"),
     (28, "postfix/smtpd", "16", "NOQUEUE: reject: RCPT from spam.example[198.51.100.67]: 554 5.7.1 <a@b.c>: Relay access denied; from=<s@spam.example> to=<a@b.c> proto=ESMTP helo=<x>"),
     (30, "webmail", "4", 'hostpanel webmail olay {"e": "cikis", "s": "s1", "user": "ali@hpposta.invalid", "ip": "203.0.113.8"}'),
     (31, "webmail", "4", "hostpanel webmail login failed ip=203.0.113.9 user=ali@hpposta.invalid"),
     (32, "dovecot", "3", "imap-login: Login: user=<ali@hpposta.invalid>, method=PLAIN, rip=127.0.0.1, lip=127.0.0.1, mpid=79, secured, session=<abc/4>")]
recs = [(T + t, i, p, m) for t, i, p, m in L]
with c:
    ev.feed(c, recs[:7])
with c:
    ev.feed(c, recs[7:])   # parçalar arasında durum korunur
rows = helper("events_query", view="eposta", limit=100)["rows"]
got = {(r["proto"], r["user"], r["ip"], r["ok"], (r["end"] or 0) - T if r["end"] else None, r["bin"], r["bout"]) for r in rows}
exp = {("Submission (587)", "ali@hpposta.invalid", "203.0.113.7", 0, None, None, None), ("Submission (587)", "ali@hpposta.invalid", "203.0.113.7", 1, 3, None, None),
       ("IMAP", "ali@hpposta.invalid", "203.0.113.7", 1, 20, 120, 4500), ("POP3", "veli@baska.invalid", "2001:db8::5", 1, 21, 40, 900),
       ("IMAP", "ali@hpposta.invalid", "203.0.113.66", 0, None, None, None), ("Webmail", "ali@hpposta.invalid", "203.0.113.8", 1, 30, None, None),
       ("Webmail", "ali@hpposta.invalid", "203.0.113.9", 0, None, None, None)}
check("e-posta oturumlari: hesap, IP, protokol, baslangic-bitis, veri, hatali giris", got == exp, (got - exp, exp - got))
check("hedef sunucu adresi", {r["lip"] for r in rows if r["proto"] != "Webmail"} == {"192.0.2.1", "2001:db8::1"}, rows)
rows = {r["qid"]: r for r in helper("events_query", view="mesaj", limit=100)["rows"]}
m = rows["4RABC0123"]
check("ileti: kuyruk no, Message-ID, gonderen, alici, IP, boyut", (m["msgid"], m["mfrom"], m["size"], m["ip"], m["user"], m["end"] - T) ==
      ("<bir@ornek>", "ali@hpposta.invalid", 5120, "203.0.113.7", "ali@hpposta.invalid", 9) and
      [(x["addr"], x["status"], x["n"]) for x in m["rcpt"]] == [("dis@uzak.example", "sent", 2), ("gizli@baska.invalid", "sent", 1)], m)
check("webmail iletisinde gercek adres; ayni kimlikle gelen dis ileti etkilenmez", rows["4RABC0999"]["ip"] == "203.0.113.8" and rows["4RABC0777"]["ip"] == "198.51.100.66", rows)
check("reddedilen ileti", rows[""]["ip"] == "198.51.100.67" and rows[""]["rcpt"][0]["status"] == "rejected")
v = lambda **k: helper("events_query", view="mesaj", limit=100, **k)["rows"]  # noqa: E731
r = v(domain="baska.invalid")
check("alan adi sahibi baskasinin hesabini, adresini, oteki alicilarini gormez", len(r) == 1 and r[0]["user"] == r[0]["ip"] == "" and
      [x["addr"] for x in r[0]["rcpt"]] == ["gizli@baska.invalid"], r)
check("gizlenen deger aramayla da ogrenilmez", not v(domain="baska.invalid", text="uzak.example") and not v(domain="baska.invalid", ip="203.0.113.7") and
      v(domain="baska.invalid", text="gizli@") and not v(domain="baska.invalid", user="ali@hpposta.invalid"))
check("alan adi sahibi kendi iletisini tam gorur", {x["qid"] for x in v(domain="hpposta.invalid")} == {"4RABC0123", "4RABC0999"} and
      len([x for x in v(domain="hpposta.invalid") if x["qid"] == "4RABC0123"][0]["rcpt"]) == 2)
check("suzgecler", len(v(ip="198.51.100.0/24")) == 2 and len(v(result="hata")) == 1 and not v(**{"from": "2020-01-01", "to": "2020-01-02"}) and
      len(v(text="<bir@")) == 1 and not v(text="%") and err(helper, "events_query", view="mesaj", ip="x") and err(helper, "events_query", view="sqlite_master"))
with sqlite3.connect(DB, timeout=10) as db:
    db.execute("INSERT OR REPLACE INTO owned(kind,name,account_id,quota_mb,count,created) SELECT 'maildomain','hpposta.invalid',id,100,5,1 FROM admins WHERE username='aktarmust'")
mus.login("aktarmust", "MusteriSifre1")
c1 = mus("/mail/hpposta.invalid/detail?view=eposta&domain=baska.invalid")
check("musteri kendi alan adinin posta logunu gorur", c1[0] == 200 and "203.0.113.7" in c1[2] and "veli@baska.invalid" not in c1[2], c1[:2])
check("musteri baska alan adini goremez", mus("/mail/baska.invalid/detail")[0] == 404 and mus("/mail/baska.invalid/detail", {"view": "mesaj"})[0] == 404)
c1 = mus("/mail/hpposta.invalid/detail", {"view": "eposta", "domain": "baska.invalid"})
check("musteri CSV'si yalniz kendi alan adi", c1[0] == 200 and "ali@hpposta.invalid" in c1[2] and "baska.invalid" not in c1[2], c1[2][:300])
with c:
    ev.feed(c, [(T + 40, "webmail", "4", 'hostpanel webmail olay {"e": "giris", "s": "d1", "user": "ali@hpposta.invalid", "ip": "198.18.7.7", "ua": "Yonetici-Tarayici", "yonetici": "patron"}'),
                (T + 45, "webmail", "4", 'hostpanel webmail olay {"e": "cikis", "s": "d1", "user": "ali@hpposta.invalid", "ip": "198.18.7.7"}'),
                (T + 50, "webmail", "4", 'hostpanel webmail olay {"e": "giris", "s": "d2", "user": "ali@hpposta.invalid", "ip": "198.18.8.8", "ua": "yönetici patron açtı, x"}')])
gizli = lambda t: "198.18.7.7" not in t and "patron açtı, Yonetici" not in t and "Yonetici-Tarayici" not in t  # noqa: E731
u1 = "/mail/hpposta.invalid/detail"
c1, c2 = mus(u1 + "?view=eposta")[2], mus(u1, {"view": "eposta"})[2]
check("yonetici girisi musterinin logunda ve CSV'sinde yok, kendi kayitlari duruyor", gizli(c1) and gizli(c2) and "203.0.113.8" in c1 and "203.0.113.8" in c2, c2[-600:])
check("aramayla da bulunmaz", "Kayıt yok" in mus(u1 + "?view=eposta&ip=198.18.7.7")[2] and "Kayıt yok" in mus(u1 + "?view=eposta&text=Yonetici-Tarayici")[2])
check("musteri istegi suzgeci kapatamaz", gizli(mus(u1 + "?view=eposta&customer=0&customer=")[2]))
check("tarayici adini yonetici gibi yazan gizlenemez", "198.18.8.8" in c1 and "198.18.8.8" in c2)
c1 = adm(u1 + "?view=eposta")[2]
check("yonetici kendi girisini tam gorur, bitisi yazili", "198.18.7.7" in c1 and "yönetici patron" in c1 and [r["end"] for r in helper("events_query", view="eposta", limit=100)["rows"] if r["action"] == "destek"] == [T + 45])
for path in ["/logarchive/detail?view=" + x for x in ev.VIEWS] + ["/mailsrv/detail", "/mailsrv/detail?view=mesaj", "/settings/ftp", f"/sites/{A}/ftp"]:
    r = adm(path)
    check(f"sayfa acilir: {path}", r[0] == 200, r[:2])
r = adm("/logarchive/detail", {"view": "mesaj"})
t = list(csv.DictReader(io.StringIO(r[2].lstrip("\ufeff"))))
check("CSV: her alici ayri satir", len([x for x in t if x["kuyruk_no"] == "4RABC0123"]) == 2, r[2][:500])
with c:
    ev._add(c, T, "dosya", "file_write", user='=HYPERLINK("http://x")', ip="1.2.3.4", detail="<script>alert(1)</script>")
r = adm("/logarchive/detail", {"view": "dosya", "ip": "1.2.3.4"})
check("CSV formul calistirmaz", '\n=HYPER' not in r[2] and ',"=HYPER' not in r[2] and "HYPERLINK" in r[2], r[2])
check("sayfada HTML kacislanir", "<script>alert" not in adm("/logarchive/detail?view=dosya&ip=1.2.3.4")[2])
check("indirme islem kaydina yazilir", any(x["action"] == "events_export" for x in q("islem")))

# ---- mailcow konteyner satırları
r = ev.container_records(["2026-12-29T10:00:00.123456789Z Dec 29 13:00:00 abc postfix/smtps/smtpd[12]: connect from a[1.2.3.4]",
                          "2026-12-29T10:00:01.5Z Dec 29 13:00:01 abc dovecot: imap-login: Login: user=<a@b.c>", "2026-12-29T10:00:02Z baska satir"])
check("mailcow satirlari taninir", [(x[1], x[2]) for x in r] == [("postfix/smtps/smtpd", "12"), ("dovecot", "")] and r[1][0] - r[0][0] == 1, r)

# ---- 1 yıl
now = time.time()
with c:
    for days in (365, 367):
        ev._add(c, now - days * 86400, "ftp", "login", user=f"yas{days}")
        c.execute("INSERT INTO msg(qid,ts) VALUES(?,?)", (f"YAS{days}", int(now - days * 86400)))
ev.purge(c, now)
c.close()
u = {r["user"] for r in helper("events_query", view="ftp", text="yas")["rows"]}
check("365 gunluk kayit durur, eskisi silinir", u == {"yas365"} and [x["qid"] for x in v(text="YAS")] == ["YAS365"], u)

# ---- aktarım, site silme, kapatma
import hp_transfer  # noqa: E402
x = hp_transfer.a_xfer_site({"domain": A})
check("sunucu aktariminda FTP hesaplari tasinir", {a["name"] for a in x.get("ftp", [])} == {"hepsi", "musteri"}, x.get("ftp"))
helper("site_delete", domain=B, delete_files=True, delete_dbs=True)
check("site silinince hesap dosyasindan cikar", B not in hf.USERS.read_text() and A in hf.USERS.read_text())
helper("site_delete", domain=A, delete_files=True, delete_dbs=True)
helper("ftp_disable")
check("FTP kapaninca port kapanir", err(ftp, "a", "b") and not helper("ftp_status")["enabled"])
print("\nSONUC:", "HATA VAR" if bad else "HEPSI GECTI")
sys.exit(1 if bad else 0)
