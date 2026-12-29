"""mailcow'dan taşıma. Sahte bir mailcow: gerçek MariaDB'de mailcow şemasıyla geçici veritabanı, gerçek Dovecot ile mailcow'un
ayarlarıyla (mail_crypt + lz4) yazılmış kutular ve docker yerine geçen küçük bir betik. tests/run.sh cow ile çalışır."""
import atexit
import base64
import ctypes
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pyotp

BASE, SOCK, CONF, ROOT = os.environ["HP_BASE"], os.environ["HP_SOCK"], Path(os.environ["HP_CONF_DIR"]), Path(os.environ["HP_MAIL_ROOT"])
COW = Path(os.environ["HP_MAILCOW_CONF"]).parent
W = COW.parent / "cow"
VM, CR = W / "vmail", W / "crypt"
DBN = "cowtest_mailcow"
D, D2 = "hpcow1.invalid", "hpcow2.invalid"
ALI, AYSE, BOS = f"ali@{D}", f"ayse.y@{D}", f"bos@{D}"
bad = 0


def check(name, cond, extra=""):
    global bad
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {str(extra)[:1500]}"), flush=True)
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


def sql(text, db=""):
    r = subprocess.run(["mariadb", "--default-character-set=utf8mb4", "-N", "-B", *([db] if db else [])], input=text, text=True, capture_output=True)
    if r.returncode:
        raise RuntimeError(r.stderr)
    return r.stdout


def run_job(jid):
    for _ in range(900):
        j = helper("job_get", id=jid)
        if j["status"] != "running":
            return j["status"], "\n".join(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) for x in j["log"])
        time.sleep(0.1)
    raise SystemExit("iş bitmedi")


def move():
    return run_job(helper("mail_cow_import")["job"])


def tree(p):
    """Kaynak değişmedi mi: ad, boyut, zaman, izin."""
    return sorted((str(f.relative_to(p)), f.lstat().st_size if f.is_file() else 0, f.lstat().st_mtime_ns, f.lstat().st_mode) for f in p.rglob("*"))


# ---------------- sahte mailcow ----------------
for x in (COW, VM, CR, W / "run", W / "idx"):
    x.mkdir(parents=True, exist_ok=True)
(COW / "mailcow.conf").write_text("MAILCOW_HOSTNAME=mail.hptest.invalid\nDBNAME=mailcow\nDBUSER=mailcow\nDBPASS=gizli-parola\nMAILDIR_SUB=Maildir\n")
(CR / "ecprivkey.pem").write_bytes(subprocess.run("openssl ecparam -name prime256v1 -genkey | openssl pkey", shell=True, capture_output=True).stdout)
(CR / "ecpubkey.pem").write_bytes(subprocess.run(["openssl", "pkey", "-in", str(CR / "ecprivkey.pem"), "-pubout"], capture_output=True).stdout)
DK = Path(os.environ["HP_DOCKER"])
DK.write_text(f'''#!/usr/bin/python3
import json, os, subprocess, sys
W, a = {str(W)!r}, sys.argv[1:]
open(W + "/docker.log", "a").write(" ".join(a)[:300] + "\\n")
up = W + "/db-acik"
if os.path.exists(W + "/bozuk") and a[:2] == ["compose", "up"]:
    print("image not found"); sys.exit(1)
if a[:2] == ["compose", "ps"]:
    print("c1" if os.path.exists(up) else "", end="")
elif a[:2] == ["compose", "up"]:
    open(up, "w").close()
elif a[:2] in (["compose", "down"], ["compose", "stop"]):
    os.path.exists(up) and os.unlink(up)
elif a[:2] == ["compose", "config"]:
    print('time="x" level=warning msg="uyari"'); print(json.dumps({{"volumes": {{k: {{"name": "mc_" + k}} for k in ("vmail-vol-1", "crypt-vol-1")}}}}))
elif a[:2] == ["volume", "inspect"]:
    print(W + ("/vmail" if "vmail" in a[-1] else "/crypt"))
elif a[0] == "exec":
    if not os.path.exists(up) or os.environ.pop("MYSQL_PWD", "") != "gizli-parola": sys.exit("baglanti yok")
    sys.exit(subprocess.run(["mariadb", "--default-character-set=utf8mb4", "--batch", {DBN!r}]).returncode)
else:
    sys.exit("bilinmeyen: " + " ".join(a))
''')
DK.chmod(0o755)

atexit.register(lambda: sql(f"DROP DATABASE IF EXISTS {DBN}"))
sql(f"DROP DATABASE IF EXISTS {DBN}; CREATE DATABASE {DBN} CHARACTER SET utf8mb4;")
sql("""
CREATE TABLE domain (domain VARCHAR(255) PRIMARY KEY, description VARCHAR(255), aliases INT DEFAULT 0, mailboxes INT DEFAULT 0, defquota BIGINT DEFAULT 3072,
 maxquota BIGINT DEFAULT 102400, quota BIGINT DEFAULT 102400, relayhost VARCHAR(255) DEFAULT '0', backupmx TINYINT DEFAULT 0, active TINYINT DEFAULT 1);
CREATE TABLE mailbox (username VARCHAR(255) PRIMARY KEY, password VARCHAR(255) NOT NULL, name VARCHAR(255), description VARCHAR(255),
 mailbox_path_prefix VARCHAR(150) DEFAULT '/var/vmail/', quota BIGINT DEFAULT 102400, local_part VARCHAR(255), domain VARCHAR(255), attributes JSON,
 custom_attributes JSON DEFAULT ('{}'), kind VARCHAR(100) NOT NULL DEFAULT '', multiple_bookings INT DEFAULT -1,
 authsource ENUM('mailcow','keycloak','generic-oidc','ldap') DEFAULT 'mailcow', active TINYINT DEFAULT 1);
CREATE TABLE alias (id INT AUTO_INCREMENT PRIMARY KEY, address VARCHAR(255), goto TEXT, domain VARCHAR(255), private_comment TEXT, internal TINYINT DEFAULT 0, active TINYINT DEFAULT 1);
CREATE TABLE alias_domain (alias_domain VARCHAR(255) PRIMARY KEY, target_domain VARCHAR(255), active TINYINT DEFAULT 1);
CREATE TABLE sieve_filters (id INT AUTO_INCREMENT PRIMARY KEY, username VARCHAR(255), script_name ENUM('active','inactive'), script_data TEXT);
CREATE TABLE sogo_folder_info (c_folder_id BIGINT PRIMARY KEY, c_path2 VARCHAR(255), c_foldername VARCHAR(255), c_folder_type VARCHAR(255));
CREATE TABLE sogo_store (c_folder_id INT, c_name VARCHAR(255), c_content MEDIUMTEXT, c_deleted INT, PRIMARY KEY(c_folder_id, c_name));
""", DBN)
_c = ctypes.CDLL("libcrypt.so.1")
_c.crypt.restype = ctypes.c_char_p
blf = _c.crypt(b"Bcrypt12345", b"$2y$10$abcdefghijklmnopqrstuu").decode()
s6 = subprocess.run(["openssl", "passwd", "-6", "-stdin"], input="Sha512pw123\n", text=True, capture_output=True).stdout.strip()
ss = "{SSHA256}" + base64.b64encode(hashlib.sha256(b"Tuzlu12345" + b"abcdefgh").digest() + b"abcdefgh").decode()
MBX = lambda u, h, name="", q=1024, fmt="maildir:", kind="", src="mailcow", act=1: (  # noqa: E731
    f"INSERT INTO mailbox(username,password,name,quota,local_part,domain,attributes,kind,authsource,active) VALUES('{u}','{h}','{name}',{q * 1048576},"
    f"'{u.split('@')[0]}','{u.split('@')[1]}','{{\"mailbox_format\":\"{fmt}\",\"tls\":\"a\\\\nb\\\\tc\"}}','{kind}','{src}',{act});"
    f"INSERT INTO alias(address,goto,domain) VALUES('{u}','{u}','{u.split('@')[1]}');")
sql(f"""INSERT INTO domain(domain,description,mailboxes,quota,maxquota,defquota) VALUES('{D}','Örnek\tŞirket',2,2048,1024,512),('{D2}','',10,10240,10240,1024),('mail.hptest.invalid','',10,10240,10240,1024);
INSERT INTO domain(domain,backupmx) VALUES('hpyedek.invalid',1);
{MBX(ALI, '{BLF-CRYPT}' + blf, 'Ali Şığ')}{MBX(AYSE, '{SHA512-CRYPT}' + s6, 'Ayşe', 0)}{MBX(BOS, ss)}{MBX(f'oda@{D}', '{BLF-CRYPT}' + blf, kind='location')}
{MBX(f'ldap@{D2}', '{BLF-CRYPT}' + blf, src='ldap')}{MBX(f'db@{D2}', '{BLF-CRYPT}' + blf, fmt='mdbox:')}{MBX(f'kapali@{D2}', '{BLF-CRYPT}x:0:0::/root', act=0)}
INSERT INTO alias(address,goto,domain,active) VALUES('info@{D}','{ALI},{AYSE}','{D}',1),('@{D2}','{ALI}','{D2}',1),('cop@{D}','null@localhost','{D}',1),('eski@{D}','dis@ornek.com','{D}',0);
INSERT INTO alias_domain VALUES('hpcow3.invalid','{D}',1);
INSERT INTO sieve_filters(username,script_name,script_data) VALUES('{ALI}','active','keep;');
INSERT INTO sogo_folder_info VALUES(1,'{ALI}','personal','Contact'),(2,'{ALI}','personal','Appointment');""", DBN)
VCF = "BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Çağrı Öz\r\nEMAIL;TYPE=work:Cagri@Ornek.com\r\nTEL:0555\r\nNOTE:a\\nb\\, c\r\nEND:VCARD\r\n"
ICS = "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:1\r\nSUMMARY:Toplantı\r\nDTSTART:20270105T100000\r\nDTEND:20270105T110000\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
esc = lambda t: t.replace("\\", "\\\\").replace("'", "\\'")  # noqa: E731
sql(f"INSERT INTO sogo_store VALUES(1,'a.vcf','{esc(VCF)}',NULL),(1,'sil.vcf','{esc(VCF.replace('Cagri', 'silinen'))}',1),(2,'e.ics','{esc(ICS)}',0);", DBN)

(W / "w.conf").write_text(f"""base_dir = {W}/run
log_path = /dev/stderr
mail_home = {W}/ev
first_valid_uid = 1
mail_plugins = zlib mail_crypt listescape
ssl = no
namespace inbox {{
  inbox = yes
  separator = /
}}
plugin {{
  mail_crypt_global_private_key = <{CR}/ecprivkey.pem
  mail_crypt_global_public_key = <{CR}/ecpubkey.pem
  mail_crypt_save_version = 2
  zlib_save = lz4
}}
""")
MD = lambda u: VM / u.split("@")[1] / u.split("@")[0] / "Maildir"  # noqa: E731


def dove(u, *a, text=None, conf=None, loc=None):
    r = subprocess.run(["doveadm", "-c", str(conf or W / "w.conf"), "-o", f"mail_location={loc or f'maildir:{MD(u)}:INDEX={W}/idx/{u}'}", *a], input=text, capture_output=True,
                       env={"USER": u, "HOME": str(W / "ev"), "PATH": os.environ["PATH"]}, user="vmail", group="vmail", extra_groups=[])
    if r.returncode:
        raise RuntimeError(r.stderr.decode())
    return r.stdout.decode()


def put(u, box, subj, body="gövde şğı"):
    dove(u, "save", "-m", box, text=f"From: a@b.c\r\nSubject: {subj}\r\nMessage-ID: <{subj.replace(' ', '')}@b>\r\n\r\n{body}\r\n".encode())


MD(ALI).mkdir(parents=True)
MD(AYSE).mkdir(parents=True)
(ROOT / "var/vmail").mkdir(parents=True)
for x in (COW.parent, W, ROOT, ROOT / "var"):
    x.chmod(0o711)
own_all = lambda: subprocess.run(["chown", "-R", "vmail:vmail", str(W), str(ROOT / "var/vmail")], check=True)  # noqa: E731
own_all()
for b in ("Sent", "Projeler/Örnek A.Ş."):
    dove(ALI, "mailbox", "create", "-s", b)
for i in range(1, 6):
    put(ALI, "INBOX", f"ileti {i}", "gövde şğı " + "x" * 4000)
put(ALI, "Projeler/Örnek A.Ş.", "proje")
put(AYSE, "INBOX", "ayse 1")
dove(AYSE, "mailbox", "create", "-s", "Sent")
dove(ALI, "flags", "add", "\\Seen \\Flagged $onemli", "mailbox", "INBOX", "subject", "ileti 2")
dove(ALI, "expunge", "mailbox", "INBOX", "subject", "ileti 1")
for f in MD(ALI).glob("*/*,S=*"):
    os.utime(f, (1704438000, 1704438000))
raw0 = next(f for f in MD(ALI).glob("*/*,S=*")).read_bytes()
check("sahte mailcow iletileri sifreli", raw0.startswith(b"CRYPTED\x03\x07") and b"vde" not in raw0)
os.symlink("/etc/passwd", MD(ALI) / "baglanti")
uid0 = dove(ALI, "fetch", "uid", "mailbox", "INBOX", "all").split()
val0 = dove(ALI, "mailbox", "status", "uidvalidity", "INBOX")
(ROOT / "var/lib/hostpanel-webmail").mkdir(parents=True)
WDB = ROOT / "var/lib/hostpanel-webmail/webmail.db"
c = sqlite3.connect(WDB)
c.executescript(re.search(r'"""\n?(CREATE TABLE.*?)"""', (Path(os.environ["HP_T"]) / "mail/webmail/store.py").read_text(), re.S)[1]
                + "ALTER TABLE contacts ADD COLUMN data TEXT;")
c.close()
before = tree(VM), tree(CR)

# ---------------- ilk taşıma ----------------
# burada zaten var olan kutunun şifresi ve iletisi değişmemeli
helper("mail_domain_add", domain=D2, mailboxes=1, quota_mb=1000)
helper("mail_mailbox_add", domain=D2, local_part="burada", password="Burada12345", quota_mb=100)
st, log = move()
S = json.loads((CONF / "mail-own.json").read_text())
B = S["boxes"]
check("desteklenmeyen kutu isi basarisiz gosterir, otekiler tasinir", st == "failed" and f"alınamayan kutular: db@{D2}" in log and "4 kutu" in log or "5 kutu" in log, (st, log))
check("hesaplar", {ALI, AYSE, BOS, f"ldap@{D2}", f"db@{D2}", f"kapali@{D2}", f"burada@{D2}"} == set(B), sorted(B))
check("oda kaydi ve sunucu adi kutu/alan adi olmaz", f"oda@{D}" not in B and "mail.hptest.invalid" not in S["domains"] and "hpyedek.invalid" not in S["domains"], S["domains"].keys())
check("ad, kota, etkinlik", B[ALI]["name"] == "Ali Şığ" and B[ALI]["quota_mb"] == 1024 and B[AYSE]["quota_mb"] == 0 and B[f"kapali@{D2}"]["active"] is False, B)
x = S["domains"][D]
check("alan adi sinirlari gelen kutulara yeter", x["mailboxes"] >= 3 and x["quota_mb"] >= 2048 and x["max_quota_mb"] == x["quota_mb"] and x["description"] == "Örnek\tŞirket", x)
check("var olan alan adinin siniri yetecek kadar buyur", S["domains"][D2]["mailboxes"] == 4 and S["domains"][D2]["quota_mb"] >= 3 * 1024 + 100, S["domains"][D2])
sys.path.insert(0, os.environ["HP_T"])
import hp_mailown as O  # noqa: E402
check("ayni sifreyle giris: bcrypt, sha512, ssha256", O.verify_pw("Bcrypt12345", B[ALI]["hash"]) and O.verify_pw("Sha512pw123", B[AYSE]["hash"]) and O.verify_pw("Tuzlu12345", B[BOS]["hash"]))
check("yanlis sifre gecmez", not any(O.verify_pw(p, B[u]["hash"]) for u in (ALI, AYSE, BOS) for p in ("Yanlis12345", "Bcrypt12345\n", None)) and not O.verify_pw("", B[ALI]["hash"]) and not O.verify_pw("", B[BOS]["hash"]))
check("bozuk / dis kaynakli sifre alinmaz", B[f"kapali@{D2}"]["hash"].startswith("$6$") and B[f"ldap@{D2}"]["hash"].startswith("$6$") and not O.verify_pw("Bcrypt12345", B[f"ldap@{D2}"]["hash"])
      and sorted(S["cow"]["reset"]) == [f"kapali@{D2}", f"ldap@{D2}"], S.get("cow"))
users = (ROOT / "etc/dovecot/hostpanel/users").read_text()
check("dovecot sifre dosyasi", f"{ALI}:{{BLF-CRYPT}}$2y$10$" in users and f"{AYSE}:{{SHA512-CRYPT}}$6$" in users and f"{BOS}:{{SSHA256}}" in users and "/root" not in users and "kapali@" not in users, users)
al = {a["address"]: a for a in S["aliases"]}
check("yonlendirmeler", al[f"info@{D}"]["goto"] == [ALI, AYSE] and al[f"@{D2}"]["goto"] == [ALI] and al[f"eski@{D}"]["active"] is False and f"cop@{D}" not in al and ALI not in al, al)
check("alan adi takma adi", al["ali@hpcow3.invalid"]["goto"] == [ALI] and al["info@hpcow3.invalid"]["goto"] == [ALI, AYSE], sorted(al))

HOME = ROOT / "var/vmail" / D / "ali"
(W / "o.conf").write_text((W / "w.conf").read_text().split("plugin {")[0].replace("zlib mail_crypt listescape", "listescape"))
mine = lambda u, *a, **k: dove(u, *a, **k, conf=W / "o.conf", loc=f"maildir:{ROOT}/var/vmail/{u.split('@')[1]}/{u.split('@')[0]}/Maildir")  # noqa: E731
got = [f for f in HOME.glob("Maildir/*/*,S=*")]
check("iletiler acik metin olarak gelir", len(got) == 4 and all("gövde şğı".encode() in f.read_bytes() for f in got), got)
check("ileti numaralari (UID) ve gecerlilik ayni", mine(ALI, "fetch", "uid", "mailbox", "INBOX", "all").split() == uid0 and mine(ALI, "mailbox", "status", "uidvalidity", "INBOX") == val0,
      (uid0, mine(ALI, "fetch", "uid", "mailbox", "INBOX", "all")))
fl = mine(ALI, "fetch", "flags date.received", "mailbox", "INBOX", "subject", "ileti 2")
check("isaretler, etiket ve tarih", "\\Flagged" in fl and "\\Seen" in fl and "$onemli" in fl and "2024-01-05" in fl, fl)
check("Turkce ve noktali klasor adi", "Projeler/Örnek A.Ş." in mine(ALI, "mailbox", "list").split("\n") and "proje" in mine(ALI, "fetch", "hdr.subject", "mailbox", "Projeler/Örnek A.Ş.", "all"))
check("abonelikler", "Projeler/Örnek A.Ş." in mine(ALI, "mailbox", "list", "-s"))
check("dosya adlari kaynaktaki kalici adla", {f.name.split(",")[0] for f in got} == {f.name.split(",")[0] for f in MD(ALI).glob("*/*,S=*")})
check("disari baglanti ve calisma dosyasi kalmaz", not (HOME / "Maildir/baglanti").is_symlink() and not list((ROOT / "var/vmail").glob("*/.*")), list((ROOT / "var/vmail").glob("*/.*")))
c = sqlite3.connect(WDB)
c.row_factory = sqlite3.Row
kis = [dict(r) for r in c.execute("SELECT * FROM contacts")]
etk = [json.loads(r["data"]) for r in c.execute("SELECT data FROM items")]
check("kisiler", len(kis) == 1 and kis[0]["email"] == "cagri@ornek.com" and kis[0]["name"] == "Çağrı Öz" and json.loads(kis[0]["data"])["notes"] == "a\nb, c", kis)
check("takvim", len(etk) == 1 and etk[0]["title"] == "Toplantı" and etk[0]["start"] == "2027-01-05T10:00", etk)
check("webmail kisi sahipligi kutuyla ayni", c.execute("SELECT created FROM owners WHERE user=?", (ALI,)).fetchone()[0] == B[ALI]["created"])
dl = (W / "docker.log").read_text()
check("yalnizca veritabani acilir, sonra kapanir", "compose up -d --no-deps mysql-mailcow" in dl and dl.count("compose up") == 1 and not (W / "db-acik").exists() and "gizli-parola" not in dl, dl)
check("mailcow verisi hic degismez", (tree(VM), tree(CR)) == before)
check("gunlukte sifre ve ozet yok", "$2y$" not in log and "gizli-parola" not in log and "PRIVATE" not in log)

# ---------------- yeniden çalıştırma: burada olanlar korunur ----------------
put(ALI, "INBOX", "ileti 6")
put(ALI, "Sent", "yeni giden")
gone = next(f for f in HOME.glob("Maildir/*/*,S=*") if b"Subject: ileti 3" in f.read_bytes())
gone.unlink()
mine(ALI, "save", "-m", "INBOX", text=b"Subject: burada gelen\r\n\r\nyeni\r\n")
helper("mail_mailbox_edit", username=AYSE, password="Yeni123456789")
sql(f"DELETE FROM mailbox WHERE username IN ('db@{D2}')", DBN)
(W / "db-acik").touch()   # mailcow veritabanı zaten açıkken
st, log = move()
S2 = json.loads((CONF / "mail-own.json").read_text())
subj = [x[13:] for x in mine(ALI, "fetch", "hdr.subject", "mailbox", "INBOX", "all").split("\n") if x.startswith("hdr.subject: ")]
check("ikinci tasima: yalnizca yeniler gelir, burada silinen geri gelmez", st == "done" and sorted(subj) == ["burada gelen", "ileti 2", "ileti 4", "ileti 5", "ileti 6"], (st, subj, log))
check("giden kutusuna ekleme", "yeni giden" in mine(ALI, "fetch", "hdr.subject", "mailbox", "Sent", "all"))
check("burada degisen sifre ve kutular korunur", O.verify_pw("Yeni123456789", S2["boxes"][AYSE]["hash"]) and set(S2["boxes"]) == set(B) and len(S2["aliases"]) == len(S["aliases"]))
check("kisi ve takvim ciftlenmez", c.execute("SELECT (SELECT COUNT(*) FROM contacts)||'-'||(SELECT COUNT(*) FROM items)").fetchone()[0] == "1-1")
check("acik bulunan veritabani acik birakilir", (W / "db-acik").exists())
(W / "db-acik").unlink()

# ---------------- hatalar ----------------
for i in range(2, 9):
    put(AYSE, "INBOX", f"ayse {i}")
    put(AYSE, "Sent", f"giden {i}")
fs = sorted(MD(AYSE).glob("new/*,S=*"), key=lambda f: f.stat().st_mtime_ns)
keep = {}
for f, new in ((fs[0], fs[0].read_bytes()[:90]), (fs[3], b""), (fs[5], os.urandom(300)), (sorted(MD(AYSE).glob(".Sent/new/*"))[2], b"CRYPTED\x03\x07" + os.urandom(200))):
    keep[f] = f.read_bytes()
    f.write_bytes(new)
st, log = move()
allm = mine(AYSE, "fetch", "hdr.subject", "all")
check("bozuk iletiler kalanini durdurmaz, sayisi soylenir", all(f"ayse {i}" in allm for i in (2, 3, 5, 7, 8)) and allm.count("giden") == 6 and re.search(r"[34] ileti okunamadı", log), (st, allm, log[-900:]))
for f, b in keep.items():
    f.write_bytes(b)
st, log = move()
allm = mine(AYSE, "fetch", "hdr.subject", "all")
check("duzelen iletiler sonraki tasimada gelir", st == "done" and allm.count("ayse") == 8 and allm.count("giden") == 7, (st, allm, log[-900:]))
# eski mailcow: MAILDIR_SUB boş, iletiler şifresiz ve sıkıştırılmamış
(COW / "mailcow.conf").write_text((COW / "mailcow.conf").read_text().replace("MAILDIR_SUB=Maildir", "MAILDIR_SUB="))
(VM / D / "bos/new").mkdir(parents=True)
(VM / D / "bos/new/1700000000.M1P1.eski").write_bytes(b"Subject: duz ileti\n\nmerhaba\n")
own_all()
st, log = move()
check("eski duzen, sifresiz ileti", st == "done" and "duz ileti" in mine(BOS, "fetch", "hdr.subject", "all"), log[-900:])
(W / "bozuk").touch()
n = (CONF / "mail-own.json").read_text()
st, log = move()
check("veritabani acilamazsa hicbir sey degismez", st == "failed" and "acilamadi" in log and (CONF / "mail-own.json").read_text() == n, log)
(W / "bozuk").unlink()
key = (CR / "ecprivkey.pem").read_text()
(CR / "ecprivkey.pem").write_text(subprocess.run("openssl ecparam -name prime256v1 -genkey | openssl pkey", shell=True, capture_output=True, text=True).stdout)
shutil.rmtree(HOME)
st, log = move()
check("yanlis anahtarda sifreli veri ileti diye eklenmez", not [f for f in HOME.glob("Maildir/*/*,S=*") if b"CRYPTED" in f.read_bytes()] and ("okunamadı" in log or st == "failed"), (st, log[-900:]))
(CR / "ecprivkey.pem").write_text(key)
st, log = move()
check("dogru anahtarla tamamlanir", len(list(HOME.glob("Maildir/*/*,S=*"))) == 5, (st, log[-900:], list(HOME.glob("Maildir/*/*"))))

# ---------------- panel ----------------
jar = {}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


op = urllib.request.build_opener(NoRedirect)


def web(path, data=None):
    r = urllib.request.Request(BASE + path, data=urllib.parse.urlencode(data).encode() if data is not None else None,
                               headers={"Cookie": "; ".join(f"{k}={v}" for k, v in jar.items())})
    try:
        r = op.open(r, timeout=60)
    except urllib.error.HTTPError as e:
        r = e
    for sc in r.headers.get_all("set-cookie") or []:
        k, v = sc.split(";")[0].split("=", 1)
        jar[k] = v
    return r.status, urllib.parse.unquote_plus(r.headers.get("location") or ""), r.read().decode()


tok = lambda h: re.search(r'name="csrf" value="([^"]+)"', h)[1]  # noqa: E731
web("/login", {"username": "tester", "password": "TestSifre12345", "otp": pyotp.TOTP("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP").now(), "next": "/"})
code, _, h = web("/mailsrv")
check("panel: tasima karti ve son sonuc", code == 200 and "mailcow kutularını taşı" in h and "Son taşıma:" in h, (code, h[:300]))
t = tok(h)
code, loc, _ = web("/mailsrv/import", {"csrf": t})
check("panel: tasima isi baslar", code in (302, 303) and "/jobs/" in loc, (code, loc))
print("     ", run_job(loc.split("/jobs/")[1].split("?")[0])[0])
check("panel: csrf olmadan baslamaz", web("/mailsrv/import", {"csrf": "x"})[0] == 403 or "/jobs/" not in web("/mailsrv/import", {"csrf": "x"})[1])
(CONF / "mail-backend.json").write_text('{"backend":""}')
_, _, h = web("/mail")
check("panel: kurulumda tasima secenegi", 'name="move" value="1" checked' in h and 'value="mail.hptest.invalid"' in h, h[-3000:])
try:
    helper("mail_cow_import")
    check("kendi sistemimiz kapaliyken tasima yok", False)
except RuntimeError as e:
    check("kendi sistemimiz kapaliyken tasima yok", "kendi e-posta" in str(e), e)

# ---------------- kurulumla birlikte taşıma: paket ve servis adımları taklit edilir, sırası denetlenir ----------------
import hp_cowimport as CI  # noqa: E402
import hp_mail as HM  # noqa: E402
seen = []
real_atomic, real_msgs = O.atomic, CI.messages
O.atomic = lambda p, *a, **k: None if str(p).startswith(("/usr", "/etc")) else real_atomic(p, *a, **k)
real_must = O.must
O.must = lambda a, *x, **k: real_must(a, *x, **k) if a[0] == "openssl" else ""
real_run = O.run
O.run = lambda a, *x, **k: real_run(a, *x, **k) if a[0] == "openssl" else (0, "2.3.16")
O.apt_update = lambda *a: (0, "")
for n in ("check_vhosts", "_keep_original", "_users", "park_vhosts", "render_vhost", "_issue_cert", "validate", "write_jail", "_firewall", "guard_ports", "dkim_key"):
    setattr(O, n, lambda *a, **k: None)
O.service_states = lambda: {}
O.restart_all = lambda: seen.append(("servis", len(O.load()["boxes"])))
CI.messages = lambda *a: (seen.append(("ileti", len(a[2]))), real_msgs(*a))[1]
HM._live = lambda: None
HM.choose = lambda b: seen.append(("secim", b))
HM._guarded = lambda k, t, fn: fn(type("J", (), {"log": staticmethod(lambda m: seen.append(m))}))
(CONF / "mail-own.json").write_text('{"active":false,"host":""}')
O.busy_ports = lambda: {} if not O.load()["active"] else dict.fromkeys(O.PORTS, "x")
shutil.rmtree(ROOT / "var/vmail" / D)
(W / "bozuk").touch()
try:
    HM.a_own_install({"host": "mail.hptest.invalid", "move": True})
    check("hesaplar okunamazsa kurulum baslamaz", False)
except Exception as e:  # noqa: BLE001
    check("hesaplar okunamazsa kurulum baslamaz", "acilamadi" in str(e) and not O.load()["active"] and not any("Paketler" in str(x) for x in seen), (e, seen))
(W / "bozuk").unlink()
seen.clear()
res = HM.a_own_install({"host": "mail.hptest.invalid", "move": True})
steps = [x for x in seen if isinstance(x, tuple)]
check("kurulumda sira: hesaplar, servisler, iletiler", steps == [("servis", 5), ("secim", "own"), ("ileti", 5)] and res["messages"] > 15, (steps, res))
check("kurulumda gelen kutu acilir", len(list(HOME.glob("Maildir/*/*,S=*"))) >= 5 and O.verify_pw("Bcrypt12345", O.load()["boxes"][ALI]["hash"]))
print("\nSONUC:", "HEPSI GECTI" if not bad else f"{bad} HATA")
sys.exit(1 if bad else 0)
