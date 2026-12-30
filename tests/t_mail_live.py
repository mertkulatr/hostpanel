"""Kurulu e-posta sisteminin uçtan uca testi (kendi sistemimiz etkinken): sudo python3 tests/t_mail_live.py

*.invalid alan adlarıyla geçici kutular açar, dışarıya hiçbir ileti göndermez, sonunda hepsini siler.
"""
import imaplib
import json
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
from urllib.parse import urlencode

D, D2 = "hpcanli1.invalid", "hpcanli2.invalid"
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


def own_ban():
    r = subprocess.run(["fail2ban-client", "status", "hostpanel-mail"], capture_output=True, text=True).stdout
    return subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split()[0] in r.partition("Banned IP list:")[2].split()


# bilerek yapılan yanlış girişler sunucunun kendi adresini engelletebilir; testten önce yoksa sonunda kaldırılır
BANNED = own_ban()
clean_up()
try:
    for d in (D, D2):
        helper("mail_domain_add", domain=d, mailboxes=5, quota_mb=1000, def_quota_mb=100)
    A, V, E = f"ali@{D}", f"veli@{D}", f"ece@{D2}"
    for a in (A, V, E):
        helper("mail_mailbox_add", domain=a.split("@")[1], local_part=a.split("@")[0], name=a.split("@")[0].title(),
               password=PW[a.split("@")[0]], quota_mb=100)
    helper("mail_alias_add", domain=D, address=f"satis@{D}", goto=A)

    # ---- SMTP kuralları ----
    check("kimliksiz disariya gonderilemez (25, yerelden)", "554" in refused(
        lambda: smtp(25).sendmail("test@debian.org", ["y@debian.org"], "a")))
    check("var olmayan kutu reddedilir", "550" in refused(lambda: smtp(25).sendmail("test@debian.org", [f"yok@{D}"], "a")))
    check("submission kimliksiz calismaz", refused(lambda: smtp(587).sendmail(A, [V], "a")))
    c = smtplib.SMTP("127.0.0.1", 587, timeout=20)
    c.ehlo("t.example.com")
    check("587: TLS olmadan sifre istenmez", "auth" not in c.esmtp_features, c.esmtp_features)
    c = smtplib.SMTP("127.0.0.1", 25, timeout=20)
    c.ehlo("t.example.com")
    check("25: giris kapali", "auth" not in c.esmtp_features, c.esmtp_features)
    check("yanlis sifre reddedilir", "535" in refused(lambda: smtp(465, A, "yanlis123456")))
    check("baskasinin adresinden gonderilemez", "553" in refused(lambda: smtp(465, A, PW["ali"]).sendmail(V, [E], msg(V, E, "x"))))
    r = subprocess.run(["sudo", "-u", "nobody", "/usr/sbin/sendmail", "-f", A, E], input=b"Subject: x\n\ny\n", capture_output=True)
    check("site kullanicilari sendmail ile gonderemez", r.returncode != 0 and b"not allowed" in r.stdout + r.stderr, (r.stdout + r.stderr))

    # ---- teslim, DKIM, IMAP ----
    smtp(465, A, PW["ali"]).sendmail(f"satis@{D}", [E, V], msg(f"satis@{D}", E, "ilk", "X-Mailer: gizli\r\n"))
    im = imaplib.IMAP4_SSL("127.0.0.1", 993, ssl_context=CTX)
    im.login(E, PW["ece"])

    def fetch(subject, box="INBOX"):
        im.select(box)
        ids = im.search(None, "SUBJECT", f'"{subject}"')[1][0].split()
        return im.fetch(ids[-1], "(BODY.PEEK[])")[1][0][1].decode() if ids else ""
    raw = wait(lambda: fetch("ilk"))
    check("ileti teslim edildi (takma adresten)", f"satis@{D}" in raw, raw[:500])
    check("DKIM imzali", f"d={D}" in raw and "DKIM-Signature" in raw, raw[:900])
    check("gonderenin IP'si ve istemcisi gizli", "Authenticated sender" not in raw and "X-Mailer" not in raw, raw[:900])
    smtp(25).sendmail("test@debian.org", [E], msg(f"sahte@{D}", E, "sahte"))
    raw = wait(lambda: fetch("sahte"))
    check("kimliksiz ileti DKIM ile imzalanmaz", raw and "DKIM-Signature" not in raw, raw[:900])
    gtube = "XJS*C4JDBQADN1.NSBN3*2IDNEN*GTUBE-STANDARD-ANTI-UBE-TEST-EMAIL*C.34X"
    x = refused(lambda: smtp(25).sendmail("test@debian.org", [E], msg("test@debian.org", E, "gtube", body=gtube)))
    check("spam reddedilir (GTUBE)", "554" in x, x)

    # ---- webmail ----
    w = Web()
    code, h, b = w.req("/", plain=True)
    check("webmail sayfasi ve guvenlik basliklari", code == 200 and "script-src 'self'" in h.get("Content-Security-Policy", "")
          and h.get("X-Frame-Options") == "DENY" and "nosniff" in h.get("X-Content-Type-Options", ""), dict(h))
    check("girissiz erisim yok", w.req("/api/folders")[0] == 401)
    check("ozel baslik olmadan istek reddedilir", w.req("/login", {"user": A, "password": PW["ali"]}, headers={"X-Webmail": ""})[0] == 403)
    check("baska kaynaktan istek reddedilir", w.req("/login", {"user": A, "password": PW["ali"]}, headers={"Origin": "https://kotu.example"})[0] == 403)
    check("yanlis sifre", w.req("/login", {"user": A, "password": "yanlis12345"})[0] == 401)
    code, h, b = w.req("/login", {"user": A, "password": PW["ali"]})
    sc = h.get("set-cookie", "")
    check("webmail girisi, guvenli cerez", code == 200 and all(x in sc for x in ("__Host-wm=", "HttpOnly", "Secure", "SameSite=strict")), (code, b, sc[:20]))
    code, _, me = w.req("/api/me")
    check("hesap bilgisi", code == 200 and me["from"] == [A, f"satis@{D}"] and me["quota"] and me["sent_today"] == 2 and me["settings"]["tz"] == "", me)
    code, _, b = w.req("/api/folders")
    check("ozel klasorler", {"inbox", "sent", "drafts", "junk", "trash", "archive"} <= {f["role"] for f in b.get("folders", [])}, b)
    check("klasor olustur (Turkce)", w.req("/api/folders", {"op": "create", "name": "İş/Şirket"})[0] == 200)
    code, _, b = w.req("/api/folders")
    ib = next(f for f in b["folders"] if f["name"] == "INBOX")
    check("klasorde sonraki ileti numarasi (yenileme bunu izler)", ib["next"] >= 1 and w.req("/api/folders?bg=1")[0] == 200, ib)
    check("klasor listede", "İş/Şirket" in [f["name"] for f in b["folders"]], b)
    code, _, up = w.upload("çizelge.txt", b"ek icerigi")
    check("ek yuklendi", code == 200 and up["name"] == "çizelge.txt", up)
    code, _, b = w.req("/api/draft", {"to": E, "subject": "Taslak", "html": "<p>yarim</p>", "attachments": [up["token"]]})
    check("taslak kaydedildi", code == 200 and b["uid"] > 0, b)
    dr = b.get("uid")
    code, _, b = w.req("/api/send", {"to": f'"Ece Ş" <{E}>', "cc": V, "subject": "Çok önemli ığüşöç", "attachments": [up["token"]], "draft": dr,
                                     "html": '<p>Selam <b>Ece</b><script>x()</script></p><p><a href="https://example.com/">bak</a></p>'})
    check("webmailden gonderildi", code == 200 and not b["warning"], b)
    check("baska adresten gonderilemez", w.req("/api/send", {"from": V, "to": E, "subject": "x", "html": "x"})[0] == 400)
    check("baslik enjeksiyonu yok", w.req("/api/send", {"to": E, "subject": "a\r\nBcc: z@example.com", "html": "x"})[0] == 200)
    folder = lambda f: w.req("/api/messages?folder=" + f)[2]  # noqa: E731
    check("Gonderilenler'de, taslak silindi", any(m["subject"].startswith("Çok") for m in folder("Sent")["messages"])
          and folder("Drafts")["total"] == 0, folder("Sent"))
    e = Web()
    e.req("/login", {"user": E, "password": PW["ece"]})
    find = lambda s: [m for m in e.req("/api/messages?folder=INBOX")[2]["messages"] if m["subject"].startswith(s)]  # noqa: E731
    ms = wait(lambda: find("Çok"))
    check("alici listesinde: ek, okunmadi, ozet", ms and ms[0]["attach"] and not ms[0]["seen"] and "Selam" in ms[0]["preview"], ms)
    u = ms[0]["uid"] if ms else 0
    code, _, m = e.req(f"/api/message?folder=INBOX&uid={u}")
    check("ileti ayrintisi", code == 200 and [a["name"] for a in m["attachments"]] == ["çizelge.txt"] and "script" not in m["quote"], m)
    code, h, b = e.req(f"/api/attachment?folder=INBOX&uid={u}&part={m['attachments'][0]['part']}", plain=True)
    check("ek indirildi (yalnizca indirme olarak)", b == b"ek icerigi" and h["Content-Disposition"].startswith("attachment"), (code, b))
    smtp(25).sendmail("test@debian.org", [E], msg("test@debian.org", E, "html", "MIME-Version: 1.0\r\nContent-Type: text/html\r\n",
                      '<p onclick="a()">x</p><img src="https://t.example/p.gif"><script>alert(1)</script>'))
    ms = wait(lambda: find("html"))
    code, h, b = e.req(f"/api/view?folder=INBOX&uid={ms[0]['uid']}", plain=True)
    csp = h.get("Content-Security-Policy", "")
    check("ileti govdesi yalitilmis", b"<script" not in b and b"onclick" not in b and b"t.example" not in b and "sandbox" in csp
          and "allow-scripts" not in csp and "default-src 'none'" in csp, (csp, b[-300:]))
    check("arama", [m["subject"][:3] for m in e.req("/api/messages?folder=INBOX&q=konu:%C3%B6nemli")[2]["messages"]] == ["Çok"],
          e.req("/api/messages?folder=INBOX&q=konu:%C3%B6nemli"))
    for op in ("read", "unread", "flag", "unflag", "archive"):
        code, _, b = e.req("/api/action", {"op": op, "uids": [u], "folder": "INBOX"})
        check(f"islem: {op}", code == 200, b)
    check("arsive tasindi", any(m["subject"].startswith("Çok") for m in e.req("/api/messages?folder=Archive")[2]["messages"]))
    # kurallar
    code, _, b = e.req("/api/rules", {"vacation": {"on": True, "subject": "Uzaktayım", "text": "Döneceğim."}, "forward": {"on": True, "to": [V], "keep": True},
                                      "filters": [{"field": "subject", "op": "contains", "value": "fatura", "action": "move", "folder": "Faturalar"}]})
    check("kurallar kaydedildi", code == 200, b)
    w.req("/api/send", {"to": E, "subject": "fatura ekte", "html": "x"})
    w.req("/api/send", {"to": E, "subject": "yonlenecek", "html": "x"})
    check("suzgec klasore tasidi", wait(lambda: e.req("/api/messages?folder=Faturalar")[2].get("total")) == 1)
    check("otomatik yanit geldi", wait(lambda: [m for m in w.req("/api/messages")[2]["messages"] if m["subject"].startswith("Uzakta")]),
          w.req("/api/messages")[2])
    v = Web()
    v.req("/login", {"user": V, "password": PW["veli"]})
    check("yonlendirme ulasti", wait(lambda: [m for m in v.req("/api/messages")[2]["messages"] if m["subject"] == "yonlenecek"]), v.req("/api/messages")[2])
    # süzme, sıralama, kategori
    ls = lambda extra="": e.req("/api/messages?folder=INBOX" + extra)[2]["messages"]  # noqa: E731
    u = ls()[0]["uid"]
    e.req("/api/action", {"op": "cat", "cat": "blue", "uids": [u], "folder": "INBOX"})
    check("kategori: suzulur, listede gorunur", [(m["uid"], m["cats"]) for m in ls("&filter=cat-blue")] == [(u, ["blue"])], ls("&filter=cat-blue"))
    e.req("/api/action", {"op": "uncat", "cat": "blue", "uids": [u], "folder": "INBOX"})
    check("kategori kaldirildi", not ls("&filter=cat-blue"))
    x, y = ([m["subject"] for m in ls(f"&sort=subject&asc={i}")] for i in (1, 0))
    check("konuya gore siralama", len(x) > 2 and x[0] == y[-1] and x[-1] == y[0], (x, y))
    check("okunmamis suzgeci", all(not m["seen"] for m in ls("&filter=unseen")) and len(ls("&filter=unseen")) + len(ls("&filter=seen")) == len(ls()))
    # güvenilen gönderici adına sahte doğrulama başlığı
    e.req("/api/sender", {"email": "dost@debian.org", "op": "trust"})
    fk = f"Authentication-Results: {HOST}; spf=pass; dkim=pass; dmarc=pass\r\nMIME-Version: 1.0\r\nContent-Type: text/html\r\n"
    smtp(25).sendmail("dost@debian.org", [E], msg("dost@debian.org", E, "taklit25", fk, '<img src="https://t.example/p.gif">'))
    smtp(465, A, PW["ali"]).sendmail(A, [E], msg("dost@debian.org", E, "taklit465", fk, '<img src="https://t.example/p.gif">'))
    for n in ("taklit25", "taklit465"):
        ms = wait(lambda: find(n))
        m = e.req(f"/api/message?folder=INBOX&uid={ms[0]['uid']}")[2] if ms else {}
        check(f"sahte dogrulama basligina guvenilmez ({n})", m and not m["trusted"] and m["blocked"], (m.get("auth"), m.get("trusted")))
    # makinenin dış adresinden bağlanınca Rspamd kendi sonucunu yazar; iletideki iddia kalmaz
    ip = subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split()[0]
    c = smtplib.SMTP(ip, 25, timeout=20, local_hostname="test.example.com")
    c.sendmail("dost@debian.org", [E], msg("dost@debian.org", E, "taklitdis", fk, "x"))
    raw = wait(lambda: fetch("taklitdis") or fetch("taklitdis", "Junk"))
    check("dogrulama sonucunu yalnizca sunucu yazar", raw.count("Authentication-Results:") == 1 and "dmarc=pass" not in raw, raw[:1200])
    # engelleme
    check("gonderici engellendi", e.req("/api/sender", {"email": A, "op": "block"})[0] == 200)
    w.req("/api/send", {"to": E, "subject": "engelli", "html": "x"})
    check("engellenen Gereksiz'e gider", wait(lambda: [m for m in e.req("/api/messages?folder=Junk")[2]["messages"] if m["subject"] == "engelli"])
          and not find("engelli"))
    e.req("/api/sender", {"email": A, "op": "clear"})
    # takvim, görev, not, kişi
    code, _, b = e.req("/api/items", {"kind": "event", "title": "Toplantı", "start": "2026-12-30T14:00", "end": "2026-12-30T15:00"})
    check("randevu eklendi", code == 200 and b["item"]["id"] > 0, b)
    ev = b["item"]["id"]
    code, h, ics = e.req("/api/export?kind=event", plain=True)
    r = [e.req("/api/import", {"kind": "event", "text": s})[2] for s in (ics.decode(), ics.decode().replace("Toplantı", "Yeni"))]
    check("takvim disa/ice aktarma, tekrar eklemez", (r[0]["same"], r[0]["added"], r[1]["added"]) == (1, 0, 1), r)
    w.req("/api/items/delete", {"kind": "event", "ids": [ev]})
    check("baska kutu randevuyu goremez ve silemez", not w.req("/api/items?kind=event")[2]["items"] and len(e.req("/api/items?kind=event")[2]["items"]) == 2)
    check("kisi ice aktarma", e.req("/api/import", {"kind": "contact", "text": "Name,Email\nAy,ay@example.com\nx,bozuk\n"})[2]["added"] == 1)
    # planlı gönderim
    soon = int(time.time()) + 3600
    check("gecmise planlanamaz", w.req("/api/send", {"to": E, "subject": "p0", "html": "x", "at": int(time.time()) - 5})[0] == 400)
    for n in ("p1", "p2", "p3"):
        w.req("/api/send", {"to": E, "bcc": V, "subject": n, "html": "x", "at": soon})
    js = {j["subject"]: j["id"] for j in w.req("/api/scheduled")[2]["jobs"]}
    check("planli iletiler bekliyor", set(js) == {"p1", "p2", "p3"} and not find("p1"), js)
    check("baska kutunun planli iletisi iptal edilemez", e.req("/api/scheduled", {"id": js["p1"], "op": "delete"})[0] == 400)
    w.req("/api/scheduled", {"id": js["p1"], "op": "delete"})
    code, _, b = w.req("/api/scheduled", {"id": js["p2"], "op": "edit"})
    m = w.req(f"/api/message?folder=Drafts&uid={b.get('uid')}")[2]
    check("planli ileti taslaga dondu (gizli alici duruyor)", m.get("subject") == "p2" and [x["email"] for x in m["bcc"]] == [V], m)
    w.req("/api/scheduled", {"id": js["p3"], "op": "now"})
    ms = wait(lambda: find("p3"), 25)
    check("planli ileti gitti", ms and not find("p1") and not find("p2"))
    hd = e.req(f"/api/headers?folder=INBOX&uid={ms[0]['uid']}")[2] if ms else {}
    check("gizli alici baslikta gorunmez", ms and V not in json.dumps(hd), hd)
    check("planli ileti kaydi silindi, Gonderilenler'de", wait(lambda: not w.req("/api/scheduled")[2]["jobs"])
          and any(m["subject"] == "p3" for m in folder("Sent")["messages"]))
    # sınır
    helper("mail_mailbox_edit", username=V, domain=D, active=True, daily_limit=2)
    r = [v.req("/api/send", {"to": E, "subject": f"s{i}", "html": "x"}) for i in range(3)]
    check("gunluk sinir: 2 gecti, 3. reddedildi", [x[0] for x in r] == [200, 200, 400] and "gönderim sınırına" in r[2][2]["error"], r)
    us = {x["box"]: x for x in helper("mail_usage")["boxes"]}[V]
    check("panelde sinira ulasan kutu gorunuyor", us["today"] == 2 and us["level"] == 2 and us["blocked"] == 1, us)
    # şifre
    new = "Y2" + secrets.token_urlsafe(12)
    v2 = Web()
    v2.req("/login", {"user": V, "password": PW["veli"]})
    code, _, b = v.req("/api/password", {"current": PW["veli"], "password": new})
    check("sifre degisti, oturum suruyor", code == 200 and v.req("/api/folders")[0] == 200, b)
    check("diger oturum kapandi", v2.req("/api/folders")[0] == 401)
    check("cikis", v.req("/logout", {})[0] == 200 and v.req("/api/folders")[0] == 401)
    # aynı saniyede art arda değişiklik: yalnızca son şifre geçerli
    for i in range(3):
        helper("mail_mailbox_edit", username=A, domain=D, active=True, password=f"Ardarda{i}Sifre99")
    time.sleep(1.5)
    check("art arda sifre degisikligi: son sifre gecerli", w.__class__().req("/login", {"user": A, "password": "Ardarda2Sifre99"})[0] == 200)
    check("art arda sifre degisikligi: eskisi gecersiz", w.__class__().req("/login", {"user": A, "password": "Ardarda1Sifre99"})[0] == 401)
    # iç içe klasörler (gelen kutusu ve özel klasörlerin altında da)
    fo = lambda x: [f["name"] for f in x.req("/api/folders")[2]["folders"]]  # noqa: E731
    r = [e.req("/api/folders", {"op": "create", "name": n})[0] for n in ("INBOX/Müşteri", "INBOX/Müşteri/Örnek A.Ş.", "INBOX/Müşteri/Örnek A.Ş./2026", "Archive/2025")]
    n = fo(e)
    check("alt klasorler acildi, ust klasorun hemen altinda", r == [200] * 4 and n[:4] == ["INBOX", "INBOX/Müşteri", "INBOX/Müşteri/Örnek A.Ş.",
          "INBOX/Müşteri/Örnek A.Ş./2026"] and n[n.index("Archive") + 1] == "Archive/2025", (r, n))
    check("dolu ust klasor silinmez", "alt klasör" in e.req("/api/folders", {"op": "delete", "name": "INBOX/Müşteri"})[2].get("error", ""))
    e.req("/api/folders", {"op": "rename", "name": "INBOX/Müşteri", "to": "Archive/Müşteri"})
    n = fo(e)
    check("klasor altindakilerle tasindi", "Archive/Müşteri/Örnek A.Ş./2026" in n and not [x for x in n if x.startswith("INBOX/")], n)
    im = imaplib.IMAP4_SSL("127.0.0.1", 993, ssl_context=CTX)
    im.login(E, PW["ece"])
    check("abonelikler de tasindi", sum(b"Archive/M" in x for x in im.lsub()[1]) == 3 and not any(b"INBOX/" in x for x in im.lsub()[1]), im.lsub())
    e.req("/api/rules", {"filters": [{"field": "subject", "op": "contains", "value": "noktali", "action": "move", "folder": "Archive/Müşteri/Örnek A.Ş."}]})
    smtp(25).sendmail("test@debian.org", [E], msg("test@debian.org", E, "noktali"))
    check("suzgec noktali alt klasore tasir", wait(lambda: e.req("/api/messages?" + urlencode({"folder": "Archive/Müşteri/Örnek A.Ş."}))[2].get("total")) == 1)

    # başka sunucudan posta taşıma: kaynak olarak bu sunucunun dış adresindeki ikinci bir kutu
    K, Y = f"eski@{D2}", f"yeni@{D2}"
    PW["eski"], PW["yeni"] = ("T1" + secrets.token_urlsafe(14) for _ in range(2))
    for a in ("eski", "yeni"):
        helper("mail_mailbox_add", domain=D2, local_part=a, name=a, password=PW[a], quota_mb=100)
    time.sleep(1.2)
    im = imaplib.IMAP4_SSL("127.0.0.1", 993, ssl_context=CTX)
    im.login(K, PW["eski"])
    q7 = lambda x: '"' + x + '"'  # noqa: E731
    boxes = {"INBOX": 250, "INBOX/Alt": 2, "INBOX/Alt/Dip": 1, "Sent": 3, "Firma A.S./M&APwBXw-teri": 4, "Bos": 0}
    for b, n in boxes.items():
        im.create(q7(b))
        for i in range(n):
            im.append(q7(b), "(\\Seen \\Flagged)" if i == 1 else None, '"05-Mar-2019 10:11:12 +0300"', msg("x@example.com", K, f"{b[:4]} {i}").encode())
    im.append("INBOX", None, None, b"From: a@b.c\r\nSubject: kimliksiz\r\n\r\nx")
    im.append("INBOX", None, None, b"From: a@b.c\r\nSubject: kimliksiz\r\n\r\nx")
    y = Web()
    y.req("/login", {"user": Y, "password": PW["yeni"]})
    mv = lambda **d: y.req("/api/move", d)  # noqa: E731
    st = lambda *a: (lambda j: j if j and j["state"] in a else None)(y.req("/api/move")[2]["job"])  # noqa: E731
    end = ("ready", "failed", "done")
    check("tasima: hatali istek", mv(op="connect", login="", password="x", tls="ssl")[0] == 400 and mv(op="connect", login="a@b.c", password="x", host="a b", tls="ssl")[0] == 400
          and mv(op="start", folders=[0])[0] == 400)
    mv(op="connect", login=K, password=PW["eski"], host="localhost.localdomain", tls="ssl")
    j = wait(lambda: st(*end), 30)
    check("tasima: ic adrese baglanmaz", j and j["state"] == "failed", j)
    mv(op="connect", login=K, password="yanlisSifre1", host=HOST, tls="ssl")
    j = wait(lambda: st(*end), 30)
    check("tasima: yanlis sifre anlasilir hata", j and j["state"] == "failed" and "kabul etmedi" in j["error"], j)
    code, _, b = mv(op="connect", login=K, password=PW["eski"], host=HOST, tls="ssl")
    j = wait(lambda: st(*end), 30)
    got = {f["name"]: (f["to"], f["total"]) for f in j["folders"]} if j else {}
    check("tasima: klasorler ve sayilari okundu", got.get("INBOX") == ("INBOX", 252) and got.get("INBOX/Alt/Dip") == ("INBOX/Alt/Dip", 1)
          and got.get("Firma A.S./Müşteri") == ("Firma A.S./Müşteri", 4) and got.get("Sent") == ("Sent", 3) and "Bos" in got, j)
    check("tasima: yanitta sifre yok", PW["eski"] not in json.dumps(j) and "secret" not in json.dumps(j))
    check("tasima baska kutudan gorunmez", e.req("/api/move")[2]["job"] is None)

    def go(kill=False):
        mv(op="start", folders=list(range(len(st("ready")["folders"]))))
        if kill:  # iş sürerken servis yeniden başlar
            wait(lambda: (lambda j: j["state"] == "run" and j["folders"][0]["copied"] > 20)(y.req("/api/move")[2]["job"]), 30)
            subprocess.run(["systemctl", "restart", "hostpanel-mailimport"])
        return wait(lambda: st("done", "failed"), 60)
    j = go(kill=True)
    n = {f["name"]: f["total"] for f in y.req("/api/folders")[2]["folders"]}
    check("tasima: tamami geldi, yeniden baslatmada kopya olusmadi", j and j["state"] == "done" and all(
        n.get({"Firma A.S./M&APwBXw-teri": "Firma A.S./Müşteri"}.get(b, b)) == c + (2 if b == "INBOX" else 0) for b, c in boxes.items()), (j, n))
    m = y.req("/api/messages?folder=Sent&sort=subject&asc=1")[2]["messages"]
    check("tasima: tarih ve isaretler korundu", len(m) == 3 and [x["seen"] for x in m] == [False, True, False] and m[1]["flagged"]
          and m[0]["ts"] == 1551769872, m)
    im.select("INBOX")
    check("tasima: kaynak kutu degismedi", len(im.search(None, "UNSEEN")[1][0].split()) == 251 and len(im.search(None, "ALL")[1][0].split()) == 252)
    im.append("INBOX", None, None, msg("x@example.com", K, "sonradan").encode())
    mv(op="connect", login=K, password=PW["eski"], host=HOST, tls="ssl")
    wait(lambda: st("ready"), 30)
    j = go()
    check("tasima: ikinci seferde yalnizca yeni ileti", j and j["state"] == "done" and sum(f["copied"] for f in j["folders"]) == 1
          and y.req("/api/messages")[2]["total"] == 253, j)
    s = subprocess.run(["sqlite3", "/var/lib/hostpanel-webmail/webmail.db", "SELECT COUNT(*) FROM imports WHERE user LIKE '%@hpcanli%' AND (secret IS NOT NULL OR dest IS NOT NULL)"],
                       capture_output=True, text=True).stdout.strip()
    check("tasima: is bitince sifreler silindi", s == "0", s)
    # iki adımlı doğrulama: gerçek Dovecot, Postfix ve webmail ile
    def otp(sec, d=0):
        import base64, hashlib, hmac, struct  # noqa: E401
        x = hmac.new(base64.b32decode(sec), struct.pack(">Q", int(time.time()) // 30 + d), hashlib.sha1).digest()
        o = x[-1] & 15
        return f"{(struct.unpack('>I', x[o:o + 4])[0] & 0x7fffffff) % 10 ** 6:06d}"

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
    y2 = Web()
    y2.req("/login", {"user": Y, "password": PW["yeni"]})
    sec = lambda **d: y.req("/api/security", d)  # noqa: E731
    me = y.req("/api/me")[2]
    check("ilk giriste kurulum ekrani", me["setup"] is True and me["sec"] == {"twofa": False, "codes": 0, "recovery": "", "nag": True, "apps": []}, me)
    y.req("/api/setup", {})
    check("kurulum bir kez gorunur", y.req("/api/me")[2]["setup"] is False)
    y.req("/api/send", {"to": Y, "subject": "planli2fa", "html": "x", "at": int(time.time()) + 3600})
    b = sec(op="2fa_begin")[2]
    check("karekod", b.get("qr", "").startswith("data:image/svg+xml;base64,") and len(b["secret"]) == 32, b)
    TS = b["secret"]
    code, _, b = sec(op="2fa_on", code=otp(TS, -1))
    check("2FA acildi, bu oturum suruyor, oteki kapandi", code == 200 and len(b["codes"]) == 10 and y.req("/api/folders")[0] == 200 and y2.req("/api/folders")[0] == 401, b)
    KC = b["codes"]
    check("asil sifre artik IMAP ve SMTP'de gecmez", not imap_ok(Y, PW["yeni"]) and not imap_ok(Y, PW["yeni"], port=143) and "535" in refused(lambda: smtp(465, Y, PW["yeni"])))
    ap = sec(op="app_add", name="Telefon")[2]["password"]
    ap2 = sec(op="app_add", name="Outlook")[2]["password"]
    time.sleep(1.5)
    check("uygulama sifreleriyle IMAP (yerel ve dis adres) ve SMTP", imap_ok(Y, ap) and imap_ok(Y, ap2, IP) and not refused(lambda: smtp(465, Y, ap2)) and not refused(lambda: smtp(587, Y, ap)))
    check("onbellekteyken de dogru", imap_ok(Y, ap2) and imap_ok(Y, ap) and not imap_ok(Y, ap2 + "x") and not imap_ok(E, ap))
    check("2FA'li kutu webmailden gonderir", y.req("/api/send", {"to": Y, "subject": "2fa sonrasi", "html": "x"})[0] == 200)
    check("2FA'li kutu kural kaydeder", y.req("/api/rules", {"trusted": ["a@example.com"]})[0] == 200)
    j = y.req("/api/scheduled")[2]["jobs"][0]["id"]
    y.req("/api/scheduled", {"id": j, "op": "now"})
    check("2FA'dan once planlanan ileti de gider", wait(lambda: not y.req("/api/scheduled")[2]["jobs"], 30), y.req("/api/scheduled")[2])
    ub = [m["subject"] for m in y.req("/api/messages")[2]["messages"]]
    check("guvenlik bildirimleri gelen kutusunda", "İki adımlı doğrulama açıldı" in ub and "Uygulama şifresi oluşturuldu" in ub, ub[:6])
    y2 = Web()
    r = [y2.req("/login", {"user": Y, "password": PW["yeni"], **x}) for x in ({}, {"code": "000000"}, {"code": otp(TS)}, {"code": otp(TS)})]
    check("giris: kod istenir, yanlis kod reddedilir, dogru kod gecer, ayni kod ikinci kez gecmez", r[0][2] == {"code": True} and "set-cookie" not in r[0][1]
          and [x[0] for x in r] == [200, 401, 200, 401] and y2.req("/api/folders")[0] == 200, [x[2] for x in r])
    WK = json.load(open("/var/lib/hostpanel-helper/mail-own.json"))["boxes"][Y]["web"]
    check("webmail anahtari dis adresten gecmez", imap_ok(Y, WK, port=143) and not imap_ok(Y, WK, IP), "")
    subprocess.run(["sqlite3", "/var/lib/hostpanel-webmail/webmail.db", f"UPDATE sessions SET created=created-1000 WHERE user='{Y}'"])
    r = [sec(op="codes"), sec(op="app_add", name="x"), sec(op="rec_send", address="a@example.com"), sec(op="2fa_off", current=PW["yeni"], code="000000")]
    check("eski oturumda sifre yeniden sorulur", [x[0] for x in r] == [403, 403, 403, 400] and r[0][2]["confirm"], [x[2] for x in r])
    r = [y.req("/api/rules", {"forward": {"on": True, "to": A, "keep": True}, **x}) for x in ({}, {"current": "yanlis12345"}, {"current": PW["yeni"]})]
    check("eski oturumda yonlendirme eklemek sifre ister", [x[0] for x in r] == [403, 400, 200] and r[0][2]["confirm"], [x[2] for x in r])
    check("yonlendirme degismeden kural kaydi sifre istemez", y.req("/api/rules", {"blocked": ["k@example.com"]})[0] == 200)
    y.req("/api/rules", {"forward": {"on": False, "to": A, "keep": True}})
    # siteler (yetkisiz yerel kullanıcılar) iç portlara ve dışarıdaki 25'e bağlanamaz
    probe = "import socket,sys\ntry:\n socket.create_connection((sys.argv[1],int(sys.argv[2])),5).close();print('acik')\nexcept OSError as x: print(type(x).__name__)"
    con = lambda u, h, p: subprocess.run(["sudo", "-u", u, "python3", "-c", probe, h, str(p)], capture_output=True, text=True, cwd="/").stdout.strip()  # noqa: E731
    r = {(u, h, p): con(u, h, p) for u, h, p in (("nobody", "127.0.0.1", 143), ("nobody", "127.0.0.1", 4190), ("nobody", "127.0.0.1", 10587), ("nobody", "192.0.2.1", 25),
                                                  ("nobody", "127.0.0.1", 587), ("nobody", IP, 465), ("hpwebmail", "127.0.0.1", 143))}
    check("yerel portlar: siteye kapali, webmail'e ve 465/587'ye acik", list(r.values()) == ["ConnectionRefusedError"] * 4 + ["acik"] * 3, r)
    # yedek adres ve şifre sıfırlama (yedek adres: bu sunucudaki başka bir kutu)
    letters = lambda s: [m for m in e.req("/api/messages?folder=INBOX")[2]["messages"] if s in m["subject"]]  # noqa: E731
    check("yedek adres kodu istendi", sec(op="rec_send", address=E, current=PW["yeni"])[0] == 200)
    ms = wait(lambda: letters("doğrulama kodu:"))
    check("yedek adres dogrulandi", ms and sec(op="rec_set", code=ms[0]["subject"][-6:], current=PW["yeni"])[2]["sec"]["recovery"] == E, ms)
    n = len(ms)
    check("sifremi unuttum: iki adres icin de ayni yanit", Web().req("/forgot", {"user": Y})[::2] == Web().req("/forgot", {"user": "yok@yok.example"})[::2])
    ms = wait(lambda: letters("şifre sıfırlama"))
    txt = e.req(f"/api/message?folder=INBOX&uid={ms[0]['uid']}")[2]["text"] if ms else ""
    tok = txt.partition("#reset/")[2].split()[0] if ms else ""
    r = [Web().req("/reset", {"token": t, "password": x}) for t, x in ((tok, "kisa"), ("x" * 43, "Sifirlanan123"), (tok, "Sifirlanan123"), (tok, "Baska12345678"))]
    check("sifre sifirlandi, baglanti bir kez gecer", f"https://{HOST}/#reset/" in txt and [x[0] for x in r] == [400, 400, 200, 400], [x[2] for x in r])
    check("sifirlama butun oturumlari ve uygulama sifrelerini kapatir", y.req("/api/folders")[0] == 401 and wait(lambda: not imap_ok(Y, ap)))
    y = Web()
    r = [y.req("/login", {"user": Y, "password": "Sifirlanan123", **x}) for x in ({}, {"code": KC[0]}, {"code": KC[0]})]
    check("sifirlamadan sonra kod yine gerekir, kurtarma kodu gecer", r[0][2] == {"code": True} and [x[0] for x in r] == [200, 200, 401], [x[2] for x in r])
    y = Web()
    y.req("/login", {"user": Y, "password": "Sifirlanan123", "code": KC[1]})
    check("sifre degistirme 2FA ile", y.req("/api/password", {"current": "Sifirlanan123", "password": "Degisen123456"})[0] == 200 and y.req("/api/folders")[0] == 200)
    code, _, b = sec(op="2fa_off", current="Degisen123456", code=KC[2])
    time.sleep(1.2)
    check("2FA kapatildi, sifre yeniden IMAP'te gecer, oturum suruyor", code == 200 and imap_ok(Y, "Degisen123456") and y.req("/api/folders")[0] == 200, b)
    # bölge saati
    y.req("/api/settings", {"tz": "Asia/Tokyo"})
    y.req("/api/send", {"to": Y, "subject": "bolge", "html": "x"})
    ms = wait(lambda: [m for m in y.req("/api/messages")[2]["messages"] if m["subject"] == "bolge"])
    hd = y.req(f"/api/headers?folder=INBOX&uid={ms[0]['uid']}")[2]["text"] if ms else ""
    check("gonderilen iletinin saati secilen bolgede", "+0900" in hd and abs(ms[0]["ts"] - time.time()) < 60, hd[-600:])
    check("gecersiz bolge kabul edilmez", y.req("/api/settings", {"tz": "../../etc/passwd"})[2]["settings"]["tz"] == "")
    # dolu kutuya da bildirim yazılır
    helper("mail_mailbox_edit", username=Y, domain=D2, active=True, quota_mb=10)
    time.sleep(1.5)
    c = imaplib.IMAP4_SSL("127.0.0.1", 993, ssl_context=CTX)
    c.login(Y, "Degisen123456")
    big = msg("x@example.com", Y, "buyuk", body="\r\n".join(["x" * 900] * 5800)).encode()
    full = [c.append("INBOX", None, None, big)[0] for _ in range(3)]
    subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, '/opt/hostpanel/helper'); import hp_mailsec as s; "
                    f"s.notice('{Y}', 'Dolu kutu denemesi', 'x')"])
    check("dolu kutuya sistem bildirimi yazilir", "NO" in full and any(m["subject"] == "Dolu kutu denemesi" for m in y.req("/api/messages")[2]["messages"]), full)
    # silinip yeniden açılan kutu
    v = Web()
    v.req("/login", {"user": V, "password": new})
    v.req("/api/items", {"kind": "note", "text": "eski sahibin notu"})
    helper("mail_mailbox_delete", username=V, domain=D)
    helper("mail_mailbox_add", domain=D, local_part="veli", name="Yeni", password=PW["veli"], quota_mb=100)
    time.sleep(1.5)
    v2 = Web()
    code = v2.req("/login", {"user": V, "password": PW["veli"]})[0]
    check("yeni sahip eski notlari gormez", code == 200 and v2.req("/api/items?kind=note")[2]["items"] == [], code)
    # kayıt ve kuyruk
    lg = helper("mail_log", domain=D, hours=1)
    check("posta kayitlari", lg["counts"]["sent"] >= 5 and any(r["user"] == A and r["to"] == E for r in lg["rows"])
          and any(r["status"] == "rejected" for r in lg["rows"]), (lg["counts"], lg["rows"][:2]))
    check("kuyruk okunuyor", helper("mail_queue")["total"] >= 0)
    b = {x["username"]: x for x in helper("mail_mailboxes", domain=D2)}[E]
    check("kota ve son giris", b["quota_used"] > 0 and b["last_login"] > time.time() - 600 and b["messages"] > 0, b)
finally:
    clean_up()
    time.sleep(1.5)
    if not BANNED and own_ban():
        subprocess.run(["fail2ban-client", "set", "hostpanel-mail", "unbanip", subprocess.run(["hostname", "-I"], capture_output=True, text=True).stdout.split()[0]], capture_output=True)
        print("bilgi: testin yol actigi engel kaldirildi")
check("temizlendi", not {D, D2} & {x["domain"] for x in helper("mail_domains")})
print("\nSONUC: " + ("HEPSI GECTI" if not fails else f"{fails} HATA"))
sys.exit(bool(fails))
