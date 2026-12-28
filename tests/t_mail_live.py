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
    subprocess.run(["sqlite3", "/var/lib/hostpanel-mail/policy.db", "DELETE FROM sent WHERE domain LIKE 'hpcanli%'"])
    subprocess.run(["sqlite3", "/var/lib/hostpanel-webmail/webmail.db", " ".join(
        f"DELETE FROM {t} WHERE user LIKE '%@hpcanli%';" for t in ("sessions", "settings", "contacts", "items", "scheduled", "owners"))])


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
    check("hesap bilgisi", code == 200 and me["from"] == [A, f"satis@{D}"] and me["quota"] and me["sent_today"] == 2, me)
    code, _, b = w.req("/api/folders")
    check("ozel klasorler", {"inbox", "sent", "drafts", "junk", "trash", "archive"} <= {f["role"] for f in b.get("folders", [])}, b)
    check("klasor olustur (Turkce)", w.req("/api/folders", {"op": "create", "name": "İş/Şirket"})[0] == 200)
    code, _, b = w.req("/api/folders")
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
check("temizlendi", not {D, D2} & {x["domain"] for x in helper("mail_domains")})
print("\nSONUC: " + ("HEPSI GECTI" if not fails else f"{fails} HATA"))
sys.exit(bool(fails))
