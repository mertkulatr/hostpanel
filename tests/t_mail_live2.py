"""Kurulu e-posta sisteminin canlı testi: destek oturumu, ani gönderim, sorunlar (kendi sistemimiz etkinken): sudo python3 tests/t_mail_live2.py

*.invalid alan adlarıyla geçici kutular açar, dışarıya hiçbir ileti göndermez, sonunda hepsini siler.
"""
import imaplib
import json
import re
import secrets
import smtplib
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import urlencode

D, D2 = "hpcanli3.invalid", "hpcanli4.invalid"
PW = {u: "T1" + secrets.token_urlsafe(14) for u in ("ali", "veli", "ece")}
fails = 0
CTX = ssl.create_default_context()
CTX.check_hostname, CTX.verify_mode = False, ssl.CERT_NONE


def check(name, cond, extra=""):
    global fails
    print(("ok   " if cond else "HATA ") + name + ("" if cond else f"  -> {str(extra)[:600]}"))
    fails += not cond


def helper(action, **p):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect("/run/hostpanel/helper.sock")
        s.sendall((json.dumps({"action": action, "params": p}) + "\n").encode())
        r = json.loads(s.makefile().readline())
    if not r["ok"]:
        raise RuntimeError(r["error"])
    return r["data"]


st = helper("mail_status")
if st.get("backend") != "own":
    sys.exit("kendi e-posta sistemi etkin degil")
HOST = st["hostname"]
check("servisler calisiyor", st["ok"], st)


class Web:
    """Webmail istemcisi (nginx üzerinden)."""

    def __init__(self):
        self.cookie = ""

    def req(self, path, data=None, raw=None, headers=None, plain=False):
        h = {"X-Webmail": "1", "Host": HOST, "Cookie": self.cookie, **(headers or {})}
        body = json.dumps(data).encode() if data is not None else raw
        if data is not None:
            h["Content-Type"] = "application/json"
        r = urllib.request.Request("https://127.0.0.1" + path, data=body, headers=h)
        try:
            with urllib.request.urlopen(r, context=CTX, timeout=60) as x:
                code, hd, b = x.status, x.headers, x.read()
        except urllib.error.HTTPError as e:
            code, hd, b = e.code, e.headers, e.read()
        for c in hd.get_all("set-cookie") or []:
            self.cookie = c.split(";")[0]
        return code, hd, (b if plain else json.loads(b or b"{}"))

    def upload(self, name, content):
        b = uuid.uuid4().hex
        raw = (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: text/plain'
               "\r\n\r\n").encode() + content + f"\r\n--{b}--\r\n".encode()
        return self.req("/api/upload", raw=raw, headers={"Content-Type": f"multipart/form-data; boundary={b}"})


def wait(fn, sec=12):
    end = time.time() + sec
    while time.time() < end:
        r = fn()
        if r:
            return r
        time.sleep(0.3)
    return fn()


def smtp(port=587, user=None, pw=None):
    c = smtplib.SMTP_SSL("127.0.0.1", port, timeout=20, context=CTX, local_hostname="test.example.com") if port == 465 \
        else smtplib.SMTP("127.0.0.1", port, timeout=20, local_hostname="test.example.com")
    if port == 587:
        c.starttls(context=CTX)
    if user:
        c.login(user, pw)
    return c


def refused(fn):
    try:
        fn()
        return ""
    except smtplib.SMTPRecipientsRefused as e:
        return str(e.recipients)
    except (smtplib.SMTPException, OSError) as e:
        return str(e) or type(e).__name__


def msg(frm, to, subj, extra="", body="merhaba"):
    return f"From: {frm}\r\nTo: {to}\r\nSubject: {subj}\r\nMessage-ID: <{uuid.uuid4()}@t>\r\nDate: Mon, 28 Dec 2026 10:00:00 +0300\r\n{extra}\r\n{body}\r\n"


def clean_up():
    for d in (D, D2):
        try:
            for b in helper("mail_mailboxes", domain=d):
                helper("mail_mailbox_delete", username=b["username"], domain=d)
            helper("mail_domain_delete", domain=d)
        except RuntimeError:
            pass
    # yalnızca bu dosyanın alan adları: iki canlı test aynı anda koşabilir
    subprocess.run(["sqlite3", "/var/lib/hostpanel-mail/policy.db", f"DELETE FROM sent WHERE domain IN ('{D}','{D2}'); "
                    f"DELETE FROM held WHERE box LIKE '%@{D}' OR box LIKE '%@{D2}'"])
    subprocess.run(["sqlite3", "/var/lib/hostpanel-webmail/webmail.db", " ".join(
        f"DELETE FROM {t} WHERE user LIKE '%@{D}' OR user LIKE '%@{D2}';" for t in ("sessions", "settings", "contacts", "items", "scheduled", "owners", "imports"))])


def imap_ok(user, pw, ip="127.0.0.1", port=993):
    c = imaplib.IMAP4_SSL(ip, port, ssl_context=CTX) if port == 993 else imaplib.IMAP4(ip, port)
    try:
        c.login(user, pw)
        return True
    except imaplib.IMAP4.error:
        return False
    finally:
        c.shutdown()


IP = subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split()[0]
T0 = int(time.time())
def own_ban():
    r = subprocess.run(["fail2ban-client", "status", "hostpanel-mail"], capture_output=True, text=True).stdout
    return subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split()[0] in r.partition("Banned IP list:")[2].split()


# bilerek yapılan yanlış girişler sunucunun kendi adresini engelletebilir; testten önce yoksa sonunda kaldırılır
BANNED = own_ban()
clean_up()
try:
    for d in (D, D2):
        helper("mail_domain_add", domain=d, mailboxes=5, quota_mb=1000, def_quota_mb=100)
    A, E = f"ali@{D}", f"ece@{D2}"
    for a in (A, E):
        k = a.split("@")[0]
        helper("mail_mailbox_add", domain=a.split("@")[1], local_part=k, name=k.title(), password=PW[k], quota_mb=100)
    time.sleep(1.5)
    check("yanlis sifre reddedilir", "535" in refused(lambda: smtp(465, A, "yanlis123456")))
    check("baskasinin adresinden gonderilemez", "553" in refused(lambda: smtp(465, A, PW["ali"]).sendmail(E, [E], msg(E, E, "x"))))
    smtp(465, A, PW["ali"]).sendmail(A, [E], msg(A, E, "ilk"))
    time.sleep(2)
    # yöneticinin destek oturumu
    url = helper("mail_support", box=E, by="canlitest")["url"]
    z = Web()
    code, hd, b = z.req("/destek", {"token": url.rpartition("/")[2]})
    check("destek baglantisi kutuyu acar", code == 200 and "Max-Age=1800" in (hd.get("set-cookie") or ""), (code, b))
    me = z.req("/api/me")[2]
    check("destek oturumu isaretli ve sureli", me.get("user") == E and me["support"]["by"] == "canlitest" and me["setup"] is False, me)
    ms = z.req("/api/messages")[2]["messages"]
    check("kutuya destek bildirimi gelmez", not any("destek" in m["subject"].lower() for m in ms), [m["subject"] for m in ms])
    un = next((m for m in ms if not m.get("seen", True)), ms[0])
    z.req(f"/api/message?folder=INBOX&uid={un['uid']}")
    check("yonetici bakinca okundu olmaz", next(m for m in z.req("/api/messages")[2]["messages"] if m["uid"] == un["uid"]) == un, un)
    no = [z.req(x, d)[0] for x, d in (("/api/send", {"to": E, "subject": "x", "html": "x"}), ("/api/draft", {"html": "x"}), ("/api/password", {"current": "x", "password": "Yeni123456789"}),
                                      ("/api/security", {"op": "codes"}), ("/api/move", {"op": "stop"}), ("/api/folders", {"op": "empty", "name": "Trash"}), ("/api/export?kind=contacts", None),
                                      ("/api/rules", {"forward": {"on": True, "to": ["a@example.com"]}}))]
    check("destek oturumu gonderemez, silemez, guvenlige dokunamaz", no == [400] * len(no), no)
    check("destek oturumu kural duzeltebilir (sieve)", z.req("/api/rules", {"trusted": ["x@example.com"]})[0] == 200)
    key = "K" * 43
    subprocess.run([sys.executable, "-c", "import sys,hashlib,time; sys.path.insert(0,'/opt/hostpanel/helper'); import hp_mailown as o, hp_mailsec, hp_mailguard\n"
                    f"with o.change() as s: s['boxes']['{E}']['support']={{'hash':hashlib.sha256(b'{key}').hexdigest(),'until':int(time.time())+300,'by':'x'}}"], check=True)
    time.sleep(1.5)
    check("destek anahtari yalnizca yerel IMAP'te gecer, SMTP'de gecmez", imap_ok(E, key, port=143) and not imap_ok(E, key, IP) and "535" in refused(lambda: smtp(465, E, key)))
    check("kutunun kendi sifresi calismaya devam eder", imap_ok(E, PW["ece"]))
    z.req("/logout", {})
    # oturumsuz hiçbir webmail adresi veri vermez, işlem yapmaz (liste kaynaktan okunur)
    api = re.findall(r'^@app\.(get|post)\("(/api/[^"]+)"\)', (Path(__file__).resolve().parent.parent / "mail/webmail/main.py").read_text(), re.M)
    bad = [(m, p, c) for m, p in api for c in [
        Web().upload("x.txt", b"x")[0] if p == "/api/upload" else Web().req(p + ("?folder=INBOX&f=INBOX&uid=1&u=1&part=1&p=1&kind=note&k=note&what=contacts&fmt=json" if m == "get" else ""), None if m == "get" else {}, plain=True)[0]] if c != 401]
    check("oturumsuz hicbir webmail adresi calismaz", len(api) > 30 and not bad, bad)
    # paketin herkese açık soketleri: bir site buradan her kutuya denetimsiz ileti bırakabilirdi
    def reach(name):
        code = f"import socket; s=socket.socket(socket.AF_UNIX); s.settimeout(3); s.connect('/run/dovecot/{name}')"
        return subprocess.run(["sudo", "-u", "nobody", "python3", "-c", code], capture_output=True).returncode == 0
    check("lmtp ve indexer soketi sitelere kapali", not reach("lmtp") and not reach("indexer") and reach("auth-userdb"), (reach("lmtp"), reach("indexer"), reach("auth-userdb")))
    # ani gönderim: kısıtlama birkaç saniyede görünür, açılınca sürer
    helper("mail_alias_add", domain=D2, address="@" + D2, goto=E)
    many = lambda n: refused(lambda: smtp(465, A, PW["ali"]).sendmail(A, [f"k{n}-{i}@{D2}" for i in range(25)], msg(A, E, f"toplu{n}")))  # noqa: E731
    r = [many(i) for i in range(3)]
    check("ani gonderim durdurulur", r[:2] == ["", ""] and "gonderim kisitlandi" in r[2], r)
    rp = wait(lambda: (lambda x: x if x["total"] >= 3 and any(g["code"] == "kisitli" for g in x["problems"]) else None)(helper("mail_box_report", box=A))) or helper("mail_box_report", box=A)
    check("kisitli kutu inceleme sayfasinda", (rp["hold"] or {}).get("rcpts") == 76, rp["hold"])
    x = wait(lambda: [r for r in helper("events_query", view="sistem", limit=50)["rows"] if r["action"] == "spam" and D in r["subject"] and r["ts"] >= T0], 25)      # denetim 15 saniyede bir
    check("yoneticiye aninda bildirildi", x and x[0]["ok"], x)
    check("inceleme: iletiler, alicilar ve neden", rp["total"] >= 3 and any(d[0] == D2 for d in rp["domains"]) and any(g["code"] == "kisitli" for g in rp["problems"]), (rp["total"], rp["domains"]))
    helper("mail_hold", box=A, op="release", by="canlitest")
    check("yonetici acinca yeniden gonderir", refused(lambda: smtp(465, A, PW["ali"]).sendmail(A, [E], msg(A, E, "acildi"))) == "")
    codes = {(g["box"], g["code"]) for g in helper("mail_problems", domain=D, days=1)["rows"]}
    check("sorunlar: yanlis sifre ve izinsiz gonderen", {(A, "giris-sifre"), (A, "adres-izni")} <= codes, codes)
finally:
    clean_up()
    time.sleep(1.5)
    if not BANNED and own_ban():
        subprocess.run(["fail2ban-client", "set", "hostpanel-mail", "unbanip", subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split()[0]], capture_output=True)
        print("bilgi: testin yol actigi engel kaldirildi")
check("temizlendi", not {D, D2} & {x["domain"] for x in helper("mail_domains")})
print("\nSONUC: " + ("HEPSI GECTI" if not fails else f"{fails} HATA"))
sys.exit(bool(fails))
