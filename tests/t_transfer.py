"""Hostpanel'ler arası aktarım. Tek makinede iki sunucu: kaynak panelin gerçek yanıtları araya giren bir kayıt sunucusunda
saklanır, kaynaktaki veriler silinir, sonra aynı panel "hedef" olarak kayıttan içeri alır. tests/run.sh transfer ile çalışır."""
import base64
import http.server
import io
import json
import os
import re
import secrets
import socket
import sqlite3
import struct
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pyotp

BASE, SOCK, DB = os.environ["HP_BASE"], os.environ["HP_SOCK"], os.environ["HP_TEST_DB"]
CONF, ROOT = Path(os.environ["HP_CONF_DIR"]), Path(os.environ["HP_MAIL_ROOT"])
A, B, X, M = "hpaktar1.invalid", "hpaktar2.invalid", "hpaktar3.invalid", "hpaktar-posta.invalid"
WEB = Path("/var/www")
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


def fails(text, _action, **p):
    try:
        return False, helper(_action, **p)
    except RuntimeError as e:
        return text in str(e), str(e)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


opener = urllib.request.build_opener(NoRedirect)


def raw(url, body, headers):
    try:
        r = opener.open(urllib.request.Request(url, data=body, method="POST" if body is not None else "GET", headers=headers), timeout=300)
        return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def web(path, data=None, jar=None):
    jar = cookie if jar is None else jar
    h = {"Cookie": "; ".join(f"{k}={v}" for k, v in jar.items())} if jar else {}
    if data is not None:
        data = urllib.parse.urlencode({"csrf": csrf, **data}, doseq=True).encode()
    c, hd, b = raw(BASE + path, data, h)
    for sc in hd.get_all("set-cookie") or []:
        k, v = sc.split(";")[0].split("=", 1)
        jar[k] = v
    return c, urllib.parse.unquote_plus(hd.get("location") or ""), b.decode("utf-8", "replace")


def q(sql, *a):
    with sqlite3.connect(DB, timeout=10) as c:
        return c.execute(sql, a).fetchall()


def sql(text):
    r = subprocess.run(["mariadb", "--default-character-set=utf8mb4", "-N", "-B"], input=text, text=True, capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr)
    return r.stdout.strip()


def job(loc):
    jid = loc.split("/jobs/")[1].split("?")[0]
    for _ in range(1200):
        j = helper("job_get", id=jid)
        if j["status"] != "running":
            return j
        time.sleep(0.1)
    raise SystemExit("iş bitmedi")


# ---------------- araya giren kayıt sunucusu ----------------

TAPE, LIVE, TWIST = {}, [True], {}


class Tape(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        b = json.loads(body or b"{}")
        key = (self.path.rsplit("/", 1)[1], json.dumps(b, sort_keys=True))
        if LIVE[0]:
            c, h, out = raw(BASE + self.path, body, {"Authorization": self.headers["Authorization"], "Content-Type": "application/json"})
            TAPE[key] = (c, out)
        c, out = TAPE.get(key, (422, b'{"ok": false, "error": "kayitta yok"}'))
        fn = TWIST.get(key[0]) or TWIST.get(b.get("kind"))
        if fn:
            out = fn(b, out)
        self.send_response(c)
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(out)


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Tape)
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}"


def recode(code, url=URL):
    r = json.loads(base64.urlsafe_b64decode(code[5:] + "=" * (-len(code[5:]) % 4)))
    r["u"] = url
    return "hpt1." + base64.urlsafe_b64encode(json.dumps(r).encode()).decode().rstrip("="), r["k"]


def api(what, key, **b):
    return raw(f"{URL}/api/v1/transfer/{what}", json.dumps(b).encode(), {"Authorization": "Bearer " + key})


def frame(data):
    return b"".join(struct.pack(">I", len(data[i:i + 65536])) + data[i:i + 65536] for i in range(0, len(data), 65536)) + struct.pack(">I", 0)


def unframe(raw_):
    out, i = b"", 0
    while (n := struct.unpack(">I", raw_[i:i + 4])[0]):
        out, i = out + raw_[i + 4:i + 4 + n], i + 4 + n
    return out


def clean():
    for d in (A, B, X):
        try:
            helper("site_delete", domain=d, delete_files=True, delete_dbs=True)
        except RuntimeError:
            pass
    sql("DROP DATABASE IF EXISTS hpaktar1_diger; DROP USER IF EXISTS 'hpaktar1_diger'@'localhost'; DROP DATABASE IF EXISTS hpaktar1_wp; DROP USER IF EXISTS 'hpaktar1_wp'@'localhost';")


# ---------------- giriş ----------------
clean()
c, loc, b = web("/login", {"username": "tester", "password": "TestSifre12345", "otp": pyotp.TOTP("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP").now(), "next": "/"})
check("giris", c == 303, (c, loc))
csrf = re.search(r'name="csrf" value="([^"]+)"', web("/transfer")[2]).group(1)

# ---------------- kaynak: dolu bir sunucu ----------------
helper("site_create", domain=A, php="8.3")
helper("site_create", domain=B, php="8.3")
pub = WEB / A / "public_html"
wp = helper("db_create", domain=A, name="wp")
dg = helper("db_create", domain=A, name="diger")
sql(f"USE {wp['name']}; CREATE TABLE wp_options(option_name VARCHAR(50), option_value TEXT); INSERT INTO wp_options VALUES('siteurl','http://{A}'),('ad','Şişli çğü 🎉');"
    f"CREATE TRIGGER t1 BEFORE INSERT ON wp_options FOR EACH ROW SET NEW.option_value=CONCAT(NEW.option_value,'!');"
    f"USE {dg['name']}; CREATE TABLE t(n INT); INSERT INTO t VALUES(1),(2),(3);")
helper("file_write", domain=A, path="public_html/index.php", content="<?php echo 'aktarim-' . PHP_VERSION;")
helper("file_write", domain=A, path="public_html/wp-config.php", content=f"<?php\ndefine('DB_NAME', '{dg['name']}');\ndefine('DB_USER', '{dg['user']}');\ndefine('DB_PASSWORD', '{dg['password']}');\n$table_prefix = 'wp_';\n")
helper("file_op", domain=A, op="mkdir", dir="public_html", name="çok uzun ad")
helper("file_op", domain=A, op="mkdir", dir="public_html", name="uploads")
U = subprocess.run(["stat", "-c", "%U", str(pub)], capture_output=True, text=True).stdout.strip()
subprocess.run(["runuser", "-u", U, "--", "bash", "-c", f"cd {pub} && echo gizli > .env && chmod 600 .env && ln -s index.php baglanti && head -c 3000000 /dev/urandom > 'çok uzun ad/büyük.bin' && chmod 750 uploads"], check=True)
SUM = subprocess.run(["sha256sum", str(pub / "çok uzun ad/büyük.bin")], capture_output=True, text=True).stdout.split()[0]
helper("site_set_ini", domain=A, ini={"memory_limit": "256M"})
helper("alias_add", domain=A, name="hpaktar-takma.invalid", mode="serve")
helper("alias_add", domain=A, name=X, mode="redirect")
helper("protect_add", domain=A, path="/yonetim", user="ali", password="KorumaSifre1")
helper("cron_add", domain=A, schedule="*/5 * * * *", command="php cron.php", note="acik")
kapali = helper("cron_add", domain=A, schedule="@daily", command="php gece.php")
helper("cron_toggle", domain=A, id=kapali["id"])
helper("nginx_custom_save", domain=A, content="client_max_body_size 99m;\n")
crt = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "-", "-out", "-", "-days", "30", "-subj", f"/CN={A}"], capture_output=True, text=True).stdout
KEYPEM = re.search(r"-----BEGIN PRIVATE KEY.*?END PRIVATE KEY-----\n", crt, re.S).group()
CERTPEM = re.search(r"-----BEGIN CERTIFICATE.*?END CERTIFICATE-----\n", crt, re.S).group()

helper("mail_domain_add", domain=M, mailboxes=5, quota_mb=1000)
helper("mail_mailbox_add", domain=M, local_part="ali", password="PostaSifre123", quota_mb=300, name="Ali Ç")
helper("mail_mailbox_add", domain=M, local_part="veli", password="PostaSifre456", quota_mb=300)
helper("mail_alias_add", domain=M, address=f"bilgi@{M}", goto=f"ali@{M}")
st = json.loads((CONF / "mail-own.json").read_text())
st["boxes"][f"ali@{M}"].update(totp="JBSWY3DPEHPK3PXP", web=secrets.token_urlsafe(32), codes=["a" * 64], apps=[{"id": "ab12", "name": "Telefon", "created": 5, "hash": "b" * 64}], recovery="yedek@example.com")
(CONF / "mail-own.json").write_text(json.dumps(st))
DKIM = (ROOT / f"var/lib/rspamd/dkim/{M}.hp.key").read_text()
home = ROOT / f"var/vmail/{M}/ali"
for f, t in (("Maildir/cur/100.a.sunucu:2,S", "bir"), ("Maildir/new/101.b.sunucu", "iki"), ("Maildir/.Sent/cur/102.c.sunucu:2,S", "uc"), ("Maildir/dovecot-uidlist", "3 V1"), ("Maildir/dovecot.index.log", "x"), (".dovecot.sieve", "keep;")):
    (home / f).parent.mkdir(parents=True, exist_ok=True)
    (home / f).write_text(t)
for s in ("Maildir/new", "Maildir/tmp", "Maildir/.Sent/new", "Maildir/.Sent/tmp"):
    (home / s).mkdir(exist_ok=True)
WM = ROOT / "var/lib/hostpanel-webmail"
WM.mkdir(parents=True, exist_ok=True)
subprocess.run([sys.executable, "-c", f"import os,sys;os.environ['HP_WM_DATA']={str(WM)!r};sys.path.insert(0,'/opt/hostpanel-src/mail/webmail');import store;"
                f"store.save_settings('ali@{M}',{{'sig':'Selam'}});store.q(\"INSERT INTO contacts(user,email,name,used,saved,data) VALUES('ali@{M}','can@example.com','Can',1,1,'{{}}')\");"
                f"store.q(\"INSERT INTO items(user,kind,data,updated) VALUES('ali@{M}','event','{{}}',7)\")"], check=True)

import accounts_tool  # noqa: E402  tests/accounts_tool.py: panel veritabanında hesap açar

accounts_tool.setup(DB, A, M)

# ---------------- kod ----------------
check("yanlis sifreyle kod olusturulamaz", "err=" in web("/transfer/code", {"current": "yanlis", "hours": 24})[1] and not q("SELECT * FROM transfer_codes"))


def new_code(**kw):
    c_, loc_, _ = web("/transfer/code", {"current": "TestSifre12345", "hours": 24, **kw})
    page = web("/transfer?secret=" + re.search(r"secret=([^&]+)", loc_)[1])[2]
    return re.search(r"hpt1\.[A-Za-z0-9_-]+", page).group()


code, KEY = recode(new_code())
check("kodun kendisi veritabaninda yok", KEY.split("_")[2] not in str(q("SELECT * FROM transfer_codes")))
check("sahte kod reddedildi", api("manifest", KEY[:-6] + "aaaaaa")[0] == 403 and api("manifest", "hp_x")[0] == 403)
c, h, b = api("manifest", KEY)
man = json.loads(b)["data"]
check("liste: siteler, posta, hesaplar", {A, B} <= {s["domain"] for s in man["sites"]} and man["mails"][0]["domain"] == M
      and {"aktarbayi", "aktarmust"} <= {a["username"] for a in man["accounts"]} and next(s for s in man["sites"] if s["domain"] == A)["owner"] == "aktarmust", man)
check("yonetici hesaplari listede yok, sifre ozeti yok", "tester" not in b.decode() and "argon2" not in b.decode())
check("yonetici hesabi istenince verilmez", json.loads(api("accounts", KEY, names=["tester"])[2])["data"]["accounts"] == [])
check("olmayan site hatasi", api("site", KEY, domain="yok.invalid")[0] == 422 and api("stream", KEY, kind="files", domain="../etc")[0] == 422)
q("UPDATE transfer_codes SET ip = '203.0.113.7'")
c, h, b = api("manifest", KEY)
check("kod baska IP'den kullanilamaz", c == 403 and "kilitli" in b.decode(), b)
q("UPDATE transfer_codes SET ip = '127.0.0.1', expires = 5")
check("suresi dolan kod calismaz", api("manifest", KEY)[0] == 403)
q("UPDATE transfer_codes SET expires = ?", int(time.time()) + 3600)

# ---------------- kaydı al, kaynağı yok et ----------------
pick = [a["username"] for a in man["accounts"] if a["username"].startswith("aktar")]
api("accounts", KEY, names=pick)
for d in (A, B):
    c, h, b = api("site", KEY, domain=d)
    for x in json.loads(b)["data"]["dbs"]:
        api("stream", KEY, kind="db", domain=d, name=x["name"])
    api("stream", KEY, kind="files", domain=d)
api("mail", KEY, domain=M)
for u in ("ali", "veli"):
    api("webmail", KEY, box=f"{u}@{M}")
    api("stream", KEY, kind="box", box=f"{u}@{M}")
api("manifest", KEY)
LIVE[0] = False
fkey = ("stream", json.dumps({"kind": "files", "domain": A}, sort_keys=True))
with tarfile.open(fileobj=io.BytesIO(unframe(TAPE[fkey][1]))) as t:
    names = t.getnames()
check("arsivde gecici dosya ve oturum yok", "./public_html/index.php" in names and not [n for n in names if re.match(r"\./(tmp|sessions)/.", n)], names[:9])
# kaynaktaki sitede sertifika varmış gibi
skey = ("site", json.dumps({"domain": A}, sort_keys=True))
sd = json.loads(TAPE[skey][1])
sd["data"]["ssl"] = {"www": False, "names": [A], "cert": CERTPEM, "key": KEYPEM}
TAPE[skey] = (200, json.dumps(sd).encode())

clean()
for u in ("ali", "veli"):
    helper("mail_mailbox_delete", username=f"{u}@{M}")
helper("mail_domain_delete", domain=M)
(WM / "webmail.db").unlink()
subprocess.run([sys.executable, "-c", f"import os,sys;os.environ['HP_WM_DATA']={str(WM)!r};sys.path.insert(0,'/opt/hostpanel-src/mail/webmail');import store;store.db()"], check=True)
q("DELETE FROM admins WHERE username LIKE 'aktar%'")
q("DELETE FROM owned WHERE name LIKE 'hpaktar%'")
# hedefte çakışmalar: aynı adlı veritabanı, takma adı kullanan site, aynı adlı başka müşteri
sql("CREATE DATABASE hpaktar1_diger; USE hpaktar1_diger; CREATE TABLE dokunma(n INT); INSERT INTO dokunma VALUES(42);")
helper("site_create", domain=X, php="8.3")
accounts_tool.stranger(DB)

# ---------------- hedef: bağlan ve al ----------------
check("bozuk kod reddedildi", all("err=" in web("/transfer/connect", {"code": x})[1] for x in ("", "abc", "hpt1." + "A" * 80, recode(code, "file:///etc/passwd")[0], recode(code, "http://10.0.0.1")[0])))
c, loc, b = web("/transfer/connect", {"code": code})
check("baglandi", loc.startswith("/transfer/from/"), loc)
SRC = loc
sid = loc.rsplit("/", 1)[1]
page = web(SRC)[2]
check("secim sayfasi", c == 303 and A in page and "başka adla açılır" in page and "aktarbayi" in page, page[-1500:])
check("baglanti kodu yalnizca root okur", oct((CONF / "transfer.json").stat().st_mode & 0o777) == "0o600")

# yarıda kesilen akış tamamlanmış sayılmaz
TWIST["files"] = lambda b, out: out[:len(out) // 2]
j = job(web(SRC, {"site": A})[1])
check("yarida kesilen aktarim basarisiz sayildi", j["status"] == "failed" and "kapandi" in "\n".join(j["log"]), j["log"])
w = helper("xfer_waiting")
check("yarim site devreye alinamaz", w["sites"][0]["done"] == 0 and fails("yarım", "xfer_activate", domain=A)[0], w)
TWIST.clear()

c, loc, b = web(SRC, {"site": [A, B, X], "mail": M, "account": pick})
j = job(loc)
log = "\n".join(j["log"])
check("aktarim tamamlandi", j["status"] == "done" and sorted(j["result"]["sites"]) == [A, B] and j["result"]["mails"] == [M], log)
for name, ok in (("dosya icerigi", subprocess.run(["sha256sum", str(pub / "çok uzun ad/büyük.bin")], capture_output=True, text=True).stdout.startswith(SUM)),
                 ("izinler ve baglanti", oct((pub / ".env").stat().st_mode & 0o777) == "0o600" and os.readlink(pub / "baglanti") == "index.php" and oct((pub / "uploads").stat().st_mode & 0o777) == "0o750"),
                 ("sahiplik", {x.owner() for x in (WEB / A).rglob("*") if not x.is_symlink()} == {U}),
                 ("karsilama sayfasi kalmadi", not (pub / "index.html").exists() or (pub / "index.html").read_text().count(A) > 0)):
    check("site: " + name, ok)
s = helper("site_get", domain=A)
check("site: ayarlar", s["ini"] == {"memory_limit": "256M"} and s["custom"] == "client_max_body_size 99m;\n" and s["protected"][0]["users"] == ["ali"] and s["ssl"]["imported"], s)
check("kullanilan ek alan adi atlandi", [a["name"] for a in s["aliases"]] == ["hpaktar-takma.invalid"] and "ek alan adı atlandı" in log, s["aliases"])
r = subprocess.run(["curl", "-sk", "--resolve", f"{A}:443:127.0.0.1", f"https://{A}/index.php"], capture_output=True, text=True).stdout
check("site HTTPS ile calisiyor", r.startswith("aktarim-8.3"), r)
r = subprocess.run(["curl", "-sk", "-o", "/dev/null", "-w", "%{http_code}", "-u", "ali:KorumaSifre1", "--resolve", f"{A}:443:127.0.0.1", f"https://{A}/yonetim/"], capture_output=True, text=True).stdout
r2 = subprocess.run(["curl", "-sk", "-o", "/dev/null", "-w", "%{http_code}", "--resolve", f"{A}:443:127.0.0.1", f"https://{A}/yonetim/"], capture_output=True, text=True).stdout
check("sifreli dizin sifresi tasindi", r != "401" and r2 == "401", (r, r2))
check("gorevler kapali geldi", len(s["cron"]) == 2 and not any(x["enabled"] for x in s["cron"]), s["cron"])


def login(db, user, pw):
    return subprocess.run(["mariadb", "--no-defaults", "-N", "-B", "-h", "localhost", "-u", user, f"-p{pw}", db, "-e", "SHOW TABLES"], capture_output=True, text=True)


r = login(wp["name"], wp["user"], wp["password"])
check("veritabani ayni ad, kullanici ve sifreyle", r.stdout.strip() == "wp_options", r.stderr)
sql(f"INSERT INTO {wp['name']}.wp_options VALUES('yeni','x')")
check("veritabani icerigi ve tetikleyici", sql(f"SELECT option_value FROM {wp['name']}.wp_options WHERE option_name IN ('ad','yeni') ORDER BY 1 DESC") in ("x!\nŞişli çğü 🎉", "Şişli çğü 🎉\nx!"), sql(f"SELECT * FROM {wp['name']}.wp_options"))
check("hedefteki ayni adli veritabanina dokunulmadi", sql("SELECT n FROM hpaktar1_diger.dokunma") == "42")
cfg = helper("file_op", domain=A, op="read", path="public_html/wp-config.php")["content"]
nd = re.search(r"'DB_NAME', '([^']+)'", cfg)[1]
np = re.search(r"'DB_PASSWORD', '([^']+)'", cfg)[1]
r = login(nd, nd, np)
check("cakisan veritabani yeni adla, wp-config duzeltildi", nd == "hpaktar1_diger_2" and r.stdout.strip() == "t" and sql(f"SELECT SUM(n) FROM {nd}.t") == "6", (cfg, r.stderr))
check("yeni sifre gunluge yazilmadi", np not in log)

own = json.loads((CONF / "mail-own.json").read_text())
bx = own["boxes"][f"ali@{M}"]
check("posta: kutu, sifre, 2FA, yedek adres", bx["hash"] == st["boxes"][f"ali@{M}"]["hash"] and bx["totp"] == "JBSWY3DPEHPK3PXP" and bx["apps"][0]["name"] == "Telefon" and bx["recovery"] == "yedek@example.com" and bx["name"] == "Ali Ç", bx)
check("posta: MX donene kadar bekler", own["domains"][M]["pending"] and M not in (ROOT / "etc/postfix/hostpanel/domains").read_text())
check("posta: yonlendirme ve DKIM", own["aliases"][-1]["address"] == f"bilgi@{M}" and (ROOT / f"var/lib/rspamd/dkim/{M}.hp.key").read_text() == DKIM)
got = lambda: sorted(str(f.relative_to(home)) for f in home.rglob("*") if f.is_file())  # noqa: E731
check("posta: iletiler, dizin dosyasi haric", got() == [".dovecot.sieve", ".hp-aktarilan", "Maildir/.Sent/cur/102.c.sunucu:2,S", "Maildir/cur/100.a.sunucu:2,S", "Maildir/dovecot-uidlist", "Maildir/new/101.b.sunucu"], got())
wmq = lambda t: sqlite3.connect(WM / "webmail.db").execute(f"SELECT COUNT(*) FROM {t} WHERE user=?", (f"ali@{M}",)).fetchone()[0]  # noqa: E731
check("posta: kisiler, takvim, ayarlar", [wmq(t) for t in ("contacts", "items", "settings")] == [1, 1, 1])

rows = {r[0]: r for r in q("SELECT username, pw_hash, parent_id, disk_mb, role, id FROM admins WHERE username LIKE 'aktar%'")}
check("hesaplar: ayni adli yabanciya baglanmadi", "aktarmust-2" in rows and rows["aktarmust-2"][1] == accounts_tool.HASH and rows["aktarmust-2"][3] == 5000 and rows["aktarmust-2"][2] == rows["aktarbayi"][5], rows)
ow = dict(((k, n), a) for k, n, a in q("SELECT kind, name, account_id FROM owned WHERE name LIKE 'hpaktar%'"))
check("siteler sahibine baglandi", ow == {("site", A): rows["aktarmust-2"][5], ("maildomain", M): rows["aktarmust-2"][5]}, ow)
jar = {}
c, loc, b = web("/login", {"username": "aktarmust-2", "password": "MusteriSifre1", "next": "/"}, jar)
check("musteri eski sifresiyle girer, sayfaya giremez", c == 303 and "hp_session" in jar and web("/transfer", jar=jar)[0] == 403 and web(f"/sites/{A}", jar=jar)[0] == 200, (c, loc))

# ---------------- yeniden eşitleme ----------------
helper("file_write", domain=A, path="public_html/sonradan.txt", content="silinecek")
(home / "Maildir/cur/200.yeni.hedef:2,").write_text("burada gelen")
(home / "Maildir/new/101.b.sunucu").unlink()   # kullanıcı burada sildi
page = web("/transfer")[2]
check("bekleyenler sayfasi", A in page and "bekliyor" in page and "Yeniden eşitle" in page and "hpaktar1_diger_2" in page)
j = job(web(SRC, {"site": A, "mail": M})[1])
cfg = helper("file_op", domain=A, op="read", path="public_html/wp-config.php")["content"]
np2 = re.search(r"'DB_PASSWORD', '([^']+)'", cfg)[1]
check("yeniden esitleme: dosyalar ve veritabani kaynaktaki gibi", j["status"] == "done" and not (pub / "sonradan.txt").exists() and sql(f"SELECT COUNT(*) FROM {wp['name']}.wp_options") == "2"
      and login(nd, nd, np2).returncode == 0, j["log"])
check("yeniden esitleme: buradaki ileti durur, silinen geri gelmez", "Maildir/cur/200.yeni.hedef:2," in got() and "Maildir/new/101.b.sunucu" not in got() and len(got()) == 6, got())

# ---------------- devreye alma ----------------
c, loc, b = web("/transfer/activate", {"domain": A})
s = helper("site_get", domain=A)
check("devreye alininca yalnizca acik olan gorev acildi", "ok=" in loc and sorted((x["command"], x["enabled"]) for x in s["cron"]) == [("php cron.php", True), ("php gece.php", False)], (loc, s["cron"]))
c, loc, b = web(SRC, {"site": A})
check("devredeki sitenin ustune yazilamaz", "err=" in loc, loc)
j = helper("xfer_start", id=sid, sites=[A], mails=[])
j = job("/jobs/" + j["job"])
check("dogrudan istekle de yazilamaz", j["status"] == "failed" and "dokunulmadı" in "\n".join(j["log"]), j["log"])

# ---------------- kötü niyetli kaynak ----------------
helper("site_delete", domain=A, delete_files=True, delete_dbs=True)
evil = json.loads(TAPE[skey][1])["data"]
evil.update(custom="include /etc/passwd;", ini={"disable_functions": ""}, dbs=[{"name": "mysql", "user": "mysql", "hash": "*" + "A" * 40}],
            cron=[{"id": "aaaaaaaa", "schedule": "* * * * *", "command": "x\n* * * * * root id", "enabled": True}],
            aliases=[{"name": "a; include /etc/passwd", "mode": "serve"}], protected=[{"id": "../../../x", "path": "/a", "users": {"a": "$6$x$" + "a" * 86}}],
            ssl={"www": False, "names": [A], "cert": CERTPEM, "key": "yanlis"})
TWIST["site"] = lambda b, out: json.dumps({"ok": True, "data": evil}).encode()
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as t:
    for n, link in (("./public_html/etc", "/etc"), ("./public_html/etc/hp-kacak", None), ("../../../tmp/hp-kacak", None), ("./public_html/normal.txt", None)):
        ti = tarfile.TarInfo(n)
        if link:
            ti.type, ti.linkname = tarfile.SYMTYPE, link
            t.addfile(ti)
        else:
            ti.size = 2
            t.addfile(ti, io.BytesIO(b"xx"))
TWIST["files"] = lambda b, out: frame(buf.getvalue())
j = job(web(SRC, {"site": A})[1])
log = "\n".join(j["log"])
cr = subprocess.run(["crontab", "-l", "-u", U], capture_output=True, text=True).stdout
vh = Path(f"/etc/nginx/sites-available/{A}").read_text() + Path(f"/etc/nginx/hostpanel/custom/{A}.conf").read_text()
check("kotu kaynak: satir ekleme, include, sistem veritabani reddedildi", j["status"] == "failed" and "root id" not in cr and "/etc/passwd" not in vh and not list(Path("/etc/nginx").rglob("x")), log)
check("kotu kaynak: arsiv disari yazamadi", not Path("/etc/hp-kacak").exists() and not Path("/tmp/hp-kacak").exists() and not Path("/var/tmp/hp-kacak").exists())
check("kotu kaynak: eslesmeyen anahtar kullanilmadi", not helper("site_get", domain=A)["ssl"])
check("mysql veritabani yerinde", sql("SELECT COUNT(*)>0 FROM mysql.user") == "1")
TWIST.clear()
mk = ("mail", json.dumps({"domain": M}, sort_keys=True))
em = json.loads(TAPE[mk][1])["data"]
em["boxes"][f"ali@{M}"]["hash"] = "$6$a$" + "b" * 86 + "\nkok@x:{PLAIN}1:0:0"
em["boxes"]["../../x@" + M] = em["boxes"][f"veli@{M}"]
em["dkim"] = "bozuk"
TWIST["mail"] = lambda b, out: json.dumps({"ok": True, "data": em}).encode()
j = job(web(SRC, {"mail": M})[1])
users = (ROOT / "etc/dovecot/hostpanel/users").read_text()
check("kotu kaynak: sifre dosyasina satir eklenemedi", "kok@x" not in users and "../" not in users and (ROOT / f"var/lib/rspamd/dkim/{M}.hp.key").read_text() == DKIM, users)
TWIST.clear()

# ---------------- iptal, sahiplik temizliği ----------------
LIVE[0] = True
kid = q("SELECT id FROM transfer_codes")[0][0]
web(f"/transfer/code/{kid}/delete", {})
check("iptal edilen kod calismaz", api("manifest", KEY)[0] == 403 and "err=" in web(SRC)[1])
web(SRC + "/forget", {})
check("baglanti kaldirildi", "err=" in web(SRC)[1] and not helper("xfer_sources"))
code2, KEY2 = recode(new_code(ip="203.0.113.50"))
check("IP verilen kod yalnizca oradan calisir", api("manifest", KEY2)[0] == 403)
check("sayfa hatasiz", web("/transfer")[0] == 200)
helper("site_delete", domain=B, delete_files=True, delete_dbs=True)
q("INSERT OR REPLACE INTO owned(kind,name,account_id,quota_mb,count,created) VALUES('site',?,?,0,0,1)", B, rows["aktarmust-2"][5])
q("INSERT OR REPLACE INTO settings(key,value) VALUES('transfer_owned',?)", json.dumps([["site", B]]))
web("/transfer")
check("alinamayan sitenin sahiplik kaydi silinir", not q("SELECT * FROM owned WHERE name = ?", B))

clean()
srv.shutdown()
print("\nSONUC:", "HATA VAR" if bad else "HEPSI GECTI")
sys.exit(1 if bad else 0)
