"""E-posta sistemi testleri (gerçek servislere dokunmadan): sayfalar, yetki, haritalar, sınır, kayıt, webmail parçaları."""
import json
import os
import re
import socket
import sys
import threading
from pathlib import Path

import types

import pyotp

# t_panel.py'nin yalnızca istemci işlevleri (req, check); ilk testten önceki bölümü
P = types.ModuleType("istemci")
exec((Path(__file__).parent / "t_panel.py").read_text().split('\ncode, h, c = req("GET", "/")')[0], P.__dict__)

T, ROOT = Path(os.environ["HP_T"]), Path(os.environ["HP_CONF_DIR"]).parent / "mailroot"
CONF = Path(os.environ["HP_CONF_DIR"])
D, D2 = "hpposta.invalid", "hpposta2.invalid"
check, req = P.check, P.req


def helper(action, sock=os.environ["HP_SOCK"], **params):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(sock)
        s.sendall((json.dumps({"action": action, "params": params}) + "\n").encode())
        r = json.loads(s.makefile().readline())
    if not r["ok"]:
        raise RuntimeError(r["error"])
    return r["data"]


def fails(fn, *a, text="", **k):
    try:
        fn(*a, **k)
    except Exception as e:  # noqa: BLE001
        return text in str(e)
    return False


def post(path, **data):
    c, h, b = req("GET", "/mail")
    data["csrf"] = re.search(rb'name="csrf" value="([^"]+)"', b).group(1).decode()
    c, h, b = req("POST", path, data)
    import urllib.parse
    return c, urllib.parse.unquote_plus(h.get("location") or ""), b


# ---- giriş ----
c, h, b = req("GET", "/login")
m = re.search(rb'name="csrf" value="([^"]+)"', b)
form = {"username": "tester", "password": "TestSifre12345", "otp": pyotp.TOTP(P.SECRET).now()}
if m:
    form["csrf"] = m.group(1).decode()
c, h, b = req("POST", "/login", form)
check("giris", c == 303, (c, b[-200:]))

# ---- panel sayfaları ----
c, h, b = req("GET", "/mail")
check("e-posta sayfasi (kendi sistemimiz)", c == 200 and "Hostpanel e-posta" in b.decode() and "/mailsrv/usage" in b.decode(), c)
c, loc, b = post("/mail/domains", domain=D, mailboxes=3, quota_mb=1000, def_quota_mb=200)
check("alan adi eklendi", c == 303 and "ok=" in loc, loc)
c, loc, b = post("/mail/domains", domain=D, mailboxes=3, quota_mb=1000, def_quota_mb=200)
check("ayni alan adi ikinci kez eklenemez", "err=" in loc, loc)
c, loc, b = post(f"/mail/{D}/mailboxes", local_part="Ali", password="TestSifre12345", quota_mb=200, name="Ali V")
check("posta kutusu acildi", "ok=ali@" in loc, loc)
c, loc, b = post(f"/mail/{D}/mailboxes", local_part="veli", quota_mb=200)
check("sifresiz kutu: otomatik sifre", "ok=veli@" in loc, loc)
for name, lp in (("bosluk", "a b"), ("iki nokta", "a..b"), ("satir", "a\nb"), ("at", "a@b"), ("ust dizin", "../x")):
    c, loc, b = post(f"/mail/{D}/mailboxes", local_part=lp, password="TestSifre12345", quota_mb=10)
    check(f"gecersiz kutu adi reddedildi: {name}", "err=" in loc, loc)
c, loc, b = post(f"/mail/{D}/mailboxes", local_part="zayif", password="kisa1", quota_mb=10)
check("zayif sifre reddedildi", "err=" in loc, loc)
c, loc, b = post(f"/mail/{D}/mailboxes", local_part="buyuk", password="TestSifre12345", quota_mb=900)
check("alan adi kotasi asilamaz", "err=" in loc, loc)
c, loc, b = post(f"/mail/{D}/aliases", address="satis", goto=f"ali@{D}, dis@example.com")
check("yonlendirme eklendi", "ok=" in loc, loc)
c, loc, b = post(f"/mail/{D}/aliases", address="@" + D, goto=f"veli@{D}")
check("catch-all eklendi", "ok=" in loc, loc)
c, loc, b = post(f"/mail/{D}/aliases", address="info@baska.com", goto=f"veli@{D}")
check("baska alan adina yonlendirme reddedildi", "err=" in loc, loc)
for path in (f"/mail/{D}", f"/mail/{D}/log", "/mailsrv", "/mailsrv/usage", "/mailsrv/logs?q=x&status=sent&hours=1",
             "/mailsrv/logs?status=zz&hours=abc", "/mail"):
    c, h, b = req("GET", path)
    check(f"sayfa acildi: {path}", c == 200, (c, h.get("location")))

# ---- üretilen haritalar ----
pf = ROOT / "etc/postfix/hostpanel"
users = (ROOT / "etc/dovecot/hostpanel/users").read_text()
check("dovecot kullanicilari", f"ali@{D}:{{SHA512-CRYPT}}$6$" in users and "storage=200M" in users and users.count("\n") == 2, users)
check("sifre duz metin yazilmadi", "TestSifre12345" not in users + (CONF / "mail-own.json").read_text())
check("dosya yetkileri", oct((ROOT / "etc/dovecot/hostpanel/users").stat().st_mode & 0o777) == "0o640"
      and oct((CONF / "mail-own.json").stat().st_mode & 0o777) == "0o600")
al = (pf / "aliases").read_text().splitlines()
check("catch-all kutulari yutmuyor", f"ali@{D} ali@{D}" in al and f"@{D} veli@{D}" in al, al)
check("gonderici eslemesi", f"satis@{D} ali@{D}" in (pf / "senders").read_text().splitlines(), (pf / "senders").read_text())
key = ROOT / f"var/lib/rspamd/dkim/{D}.hp.key"
check("DKIM anahtari", key.exists() and "BEGIN" in key.read_text() and oct(key.stat().st_mode & 0o777) == "0o640")
r = helper("mail_dns", domain=D)["records"]
check("DNS kayitlari", {"A", "MX", "TXT", "SRV"} <= {x["type"] for x in r}
      and any(re.fullmatch(r"v=DKIM1; k=rsa; p=MII[A-Za-z0-9+/]+IDAQAB", x["value"]) for x in r), r)

# ---- Ayarlar > Adres ve IP ----
c, _, b = req("GET", "/settings/address")
b = b.decode()
check("adres sayfasi acilir", c == 200 and "Panelin adresi (FQDN)" in b and "Web ve posta IP adresleri" in b and "a:mail.hptest.invalid" in b, (c, b[-600:]))
c, loc, b = post("/settings/address/fqdn", domain="bozuk ad", confirm="1")
check("bozuk ad ekranda hata verir, yazilan korunur", c == 200 and "geçerli bir alan adı" in b.decode() and b'value="bozuk ad"' in b, (c, loc))
c, loc, b = post("/settings/address/ips", mail="9.9.9.9", mode="dagit", web="")
check("sunucuda olmayan posta IP'si reddedilir", "err=" in loc, loc)
c, loc, b = post("/settings/address/ips", mode="yedek", web="")
check("IP ayari kaydedilir", "ok=" in loc and helper("addr_status")["mode"] == "yedek", loc)

# ---- düzenleme, pasif kutu, sınırlar ----
c, loc, b = post(f"/mail/{D}/mailboxes/edit", username=f"veli@{D}", name="V", quota_mb=100, daily_limit=5)
check("kutu pasif yapildi", "ok=" in loc and f"veli@{D}:" not in (ROOT / "etc/dovecot/hostpanel/users").read_text(), loc)
c, loc, b = post("/mailsrv/limits", box_daily=10, box_hourly=8, domain_daily=20, warn_pct=70)
lim = json.loads((ROOT / "etc/hostpanel/mail/limits.json").read_text())
check("sinirlar yazildi", "ok=" in loc and lim["box_daily"] == 10 and lim["boxes"] == {f"veli@{D}": 5}, lim)
c, loc, b = post(f"/mail/{D2}/mailboxes/edit", username=f"ali@{D}", password="BaskaSifre123")
check("kutu baska alan adi uzerinden degistirilemez", "err=" in loc, loc)
check("sahte secim reddedildi", "err=" in post("/mailsrv/install", system="yok", host="x.com")[1])
check("ikinci sistem kurulamaz", "err=" in post("/mailsrv/install", system="mailcow", host="mail.x.com")[1])
check("onaysiz durdurma reddedildi", "err=" in post("/mailsrv/disable", system="own", confirm="evet")[1])
check("gecersiz kuyruk numarasi reddedildi", "err=" in post("/mailsrv/queue", op="delete", id="ALL")[1]
      and "err=" in post("/mailsrv/queue", op="delete", id="-r")[1])

# ---- sahipliği doğrulanmamış alan adı ----
helper("mail_domain_add", domain=D2, mailboxes=2, quota_mb=500, verify=True)
helper("mail_mailbox_add", domain=D2, local_part="ece", password="TestSifre12345", quota_mb=100)
maps = lambda: "".join((pf / f).read_text() for f in ("domains", "mailboxes", "aliases", "senders"))  # noqa: E731
check("MX'i bu sunucuda olmayan alan adi posta akisina girmez", D2 not in maps()
      and {x["domain"]: x["pending"] for x in helper("mail_domains")}[D2], maps())
check("bekleyen alan adinin kutusu giris yapabilir", f"ece@{D2}:" in (ROOT / "etc/dovecot/hostpanel/users").read_text())
c, h, b = req("GET", f"/mail/{D2}")
check("bekleme uyarisi gorunuyor", "DNS bekleniyor" in b.decode())
check("yonetici onayi akisi acar", "ok=" in post(f"/mail/{D2}/approve")[1] and f"{D2} OK" in maps())
helper("mail_mailbox_delete", username=f"ece@{D2}", domain=D2)
helper("mail_domain_delete", domain=D2)

# ---- webmail soketi: sınırlı işlemler ----
WS = os.environ["HP_SOCK"] + ".webmail"
i = helper("webmail_info", sock=WS, username=f"ali@{D}")
check("webmail bilgisi: gonderici adresleri", i["from"] == [f"ali@{D}", f"satis@{D}"] and i["limit"] == 10, i)
check("webmail soketi baska islem yapamaz", fails(helper, "site_list", sock=WS, text="bilinmeyen")
      and fails(helper, "mail_domains", sock=WS, text="bilinmeyen"))
check("yanlis mevcut sifreyle degismez", fails(helper, "webmail_password", sock=WS, username=f"ali@{D}", current="yanlis",
                                              password="YeniSifre12345", text="mevcut sifre"))
helper("webmail_password", sock=WS, username=f"ali@{D}", current="TestSifre12345", password="YeniSifre12345")
check("sifre degisti", (ROOT / "etc/dovecot/hostpanel/users").read_text() != users)
for _ in range(5):
    fails(helper, "webmail_password", sock=WS, username=f"ali@{D}", current="x", password="YeniSifre12345")
check("sifre denemesi sinirlaniyor", fails(helper, "webmail_password", sock=WS, username=f"ali@{D}", current="YeniSifre12345",
                                         password="YeniSifre12345", text="cok fazla"))

# ---- iki adımlı doğrulama, uygulama şifresi, yedek adres, şifre sıfırlama ----
import hashlib, subprocess, time  # noqa: E402,E401
AL = f"ali@{D}"
helper("mail_mailbox_edit", username=AL, password="IlkSifre12345", active=True)  # yeni şifre
wm = lambda a, **p: helper("webmail_" + a, sock=WS, username=AL, **p)  # noqa: E731
state = lambda: json.loads((CONF / "mail-own.json").read_text())["boxes"][AL]  # noqa: E731
dov = lambda n="users": (ROOT / f"etc/dovecot/hostpanel/{n}").read_text()  # noqa: E731
mails = lambda: (ROOT / "bildirim.txt").read_text() if (ROOT / "bildirim.txt").exists() else ""  # noqa: E731


def out_mail():
    import email
    import email.policy
    m = email.message_from_bytes((ROOT / "giden.eml").read_bytes(), policy=email.policy.default)
    return m, m.get_content()


helper("mail_domain_edit", domain=D, active=True)
check("2FA kapaliyken giris IMAP'e birakilir", wm("open", password="x") == {"twofa": False})
check("yanlis sifreyle 2FA baslatilamaz", fails(wm, "2fa_begin", password="yanlis", text="Şifre yanlış"))
g = wm("2fa_begin", password="IlkSifre12345")
now = lambda sec, d=0: pyotp.TOTP(sec).at(time.time() + d)  # noqa: E731
check("yanlis kodla 2FA acilmaz", fails(wm, "2fa_on", password="IlkSifre12345", code="000000" if now(g["secret"]) != "000000" else "111111") and not state().get("totp"))
on = wm("2fa_on", password="IlkSifre12345", code=now(g["secret"], -30))
check("2FA acildi: 10 kurtarma kodu, bildirim", len(on["codes"]) == 10 and f"{AL}|İki adımlı doğrulama açıldı" in mails(), mails())
line = [x for x in dov().splitlines() if x.startswith(AL + ":")][0]
check("2FA acikken asil sifre IMAP'te gecmez, webmail anahtari yalnizca yerelden", "SHA512-CRYPT" not in line and line.endswith(" allow_nets=127.0.0.1")
      and "{SHA256.HEX}" + hashlib.sha256(on["key"].encode()).hexdigest() in line, line)
i = wm("info")
check("webmail gizli bilgileri goremez", i["sec"]["twofa"] and i["sec"]["codes"] == 10 and not any(x in json.dumps(i) for x in (g["secret"], on["key"], state()["hash"])), i)
check("sifre dogru, kod gerekli", wm("open", password="IlkSifre12345") == {"twofa": True, "ok": False, "need": True})
check("yanlis sifre kod sormaz", wm("open", password="x", code=now(g["secret"])) == {"twofa": True, "ok": False})
check("kurulumda kullanilan kod yeniden kullanilamaz", not wm("open", password="IlkSifre12345", code=now(g["secret"], -30))["ok"])
c1 = now(g["secret"])
r1, r2 = (wm("open", password="IlkSifre12345", code=c1) for _ in range(2))
check("kod bir kez gecer", r1.get("key") == on["key"] and not r2["ok"] and r2["bad"], (r1, r2))
r1, r2 = (wm("open", password="IlkSifre12345", code=on["codes"][0].upper().replace("-", " ")) for _ in range(2))
check("kurtarma kodu bir kez gecer", r1["ok"] and not r2["ok"] and wm("info")["sec"]["codes"] == 9, (r1, r2))
for _ in range(8):
    fails(wm, "open", password="IlkSifre12345", code="123123")
check("kod denemesi sinirli ve haber verilir", fails(wm, "open", password="IlkSifre12345", code=on["codes"][1], text="Çok fazla") and "girilmeye çalışılıyor" in mails())
ap = wm("app_add", password=on["key"], name="Telefon\n:x")["password"]
check("uygulama sifresi", hashlib.sha256(ap.encode()).hexdigest() in dov("apps1") and dov("apps1").count("\n") == 1 and ap not in json.dumps(state()), dov("apps1"))
for k in range(4):
    wm("app_add", password="IlkSifre12345", name=f"u{k}")
check("en fazla 5 uygulama sifresi", fails(wm, "app_add", password=on["key"], name="fazla", text="En fazla 5"))
wm("app_del", password=on["key"], id=state()["apps"][0]["id"])
check("silinen uygulama sifresi gecersiz", not any(hashlib.sha256(ap.encode()).hexdigest() in dov(f"apps{k}") for k in range(1, 6)))
check("2FA oturum anahtariyla kapatilamaz", fails(wm, "2fa_off", password=on["key"], code=on["codes"][1], text="Şifre yanlış"))
# yedek adres
check("yedek adres kutunun kendisi olamaz", fails(wm, "rec_send", password=on["key"], address=AL) and fails(wm, "rec_send", password=on["key"], address=f"satis@{D}")
      and fails(wm, "rec_send", password=on["key"], address="a@b.com\nBcc: x@y.com"))
wm("rec_send", password=on["key"], address="Yedek@Example.com")
m, txt = out_mail()
code = re.search(r"kodu: (\d{6})", txt).group(1)
raw = (ROOT / "giden.eml").read_bytes()
check("yanlis kodla yedek adres eklenmez", fails(wm, "rec_set", password=on["key"], code="1" + code[1:] if code[0] != "1" else "2" + code[1:], text="Kod yanlış") and not state().get("recovery"))
wm("rec_set", password=on["key"], code=code)
check("yedek adres dogrulandi", state()["recovery"] == "yedek@example.com" and m["To"] == "yedek@example.com" and m["From"].endswith(f"<no-reply@{D}>"), m["From"])


def dkim_ok(raw):
    """İmza, üretimdekinden bağımsız biçimde açık anahtarla doğrulanır."""
    import base64
    sig, rest = raw.split(b"\r\n", 1)
    f = dict(x.strip().split("=", 1) for x in sig.decode().split(": ", 1)[1].split(";"))
    head, body = rest.split(b"\r\n\r\n", 1)
    if base64.b64encode(hashlib.sha256(body.rstrip(b"\r\n") + b"\r\n").digest()).decode() != f["bh"]:
        return False
    hd = {}
    for x in re.sub(rb"\r\n(?=[ \t])", b"", head).split(b"\r\n"):
        k, v = x.split(b":", 1)
        hd[k.decode().lower()] = b" ".join(v.split())
    data = b"".join(n.encode() + b":" + hd[n] + b"\r\n" for n in f["h"].split(":")) + b"dkim-signature:" + sig.split(b": ", 1)[1].rsplit(b"b=", 1)[0] + b"b="
    (ROOT / "imza").write_bytes(base64.b64decode(f["b"]))
    subprocess.run(["openssl", "rsa", "-in", str(key), "-pubout", "-out", str(ROOT / "acik")], capture_output=True)
    return b"Verified OK" in subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(ROOT / "acik"), "-signature", str(ROOT / "imza")], input=data, capture_output=True).stdout


check("sistem iletisi DKIM imzali", dkim_ok(raw) and not dkim_ok(raw.replace(b"To: ", b"To: x", 1)), raw[:900])
# şifre sıfırlama
F = ROOT / "giden.eml"
F.unlink()
check("sifirlama yaniti adresin varligini belli etmez", helper("webmail_forgot", sock=WS, username="yok@yok.com") == wm("forgot") == {})
for _ in range(50):
    if F.exists():
        break
    time.sleep(0.1)
time.sleep(0.2)
m, txt = out_mail()
tok = re.search(r"#reset/(\S+)", txt).group(1)
rs = lambda t, p: helper("webmail_reset", sock=WS, token=t, password=p)  # noqa: E731
check("baglanti yapilandirilan adrese gider", "https://mail.hptest.invalid/#reset/" in txt and m["To"] == "yedek@example.com", txt)
check("yanlis baglanti ve zayif sifre", fails(rs, "x" * 43, "YepyeniSifre1", text="süresi") and fails(rs, tok, "kisa", text="sifre"))
r1 = rs(tok, "YepyeniSifre1")
check("sifre sifirlandi, 2FA acik kaldi, eski anahtar ve uygulama sifreleri silindi", r1["username"] == AL and r1["key"] not in ("", on["key"])
      and state()["totp"] and state()["apps"] == [] and wm("open", password="YepyeniSifre1")["need"], r1)
check("baglanti bir kez gecer", fails(rs, tok, "BaskaSifre123", text="süresi"))
check("yonlendirme sifre ister ve haber verir", fails(wm, "forward", password="yanlis", to=["a@example.com"], text="Şifre yanlış")
      and wm("forward", password="YepyeniSifre1", to=["a@example.com"]) == {} and "Yönlendirme eklendi" in mails())
wm("nag", on=False)
check("hatirlatma kapatildi", wm("info")["sec"]["nag"] is False)
helper("mail_mailbox_edit", username=AL, active=True, reset_2fa=True)
check("yonetici 2FA'yi kapatabilir, sifre degismez", not state().get("totp") and "SHA512-CRYPT" in [x for x in dov().splitlines() if x.startswith(AL)][0]
      and not helper("mail_mailboxes", domain=D)[0]["twofa"] and state()["recovery"])
wm("rec_del", password="YepyeniSifre1")
check("yedek adres kaldirildi", not state().get("recovery") and "Yedek e-posta adresi kaldırıldı" in mails())

# ---- gönderim sınırı servisi ----
sys.path[:0] = [str(T / "mail"), str(T)]
os.environ["HP_MAIL_ROOT"] = str(ROOT)
PDB = ROOT / "var/lib/hostpanel-mail/policy.db"      # helper de buradan okur
PDB.parent.mkdir(parents=True, exist_ok=True)
os.environ.update(HP_POLICY_DB=str(PDB), HP_POLICY_LIMITS=str(ROOT / "etc/hostpanel/mail/limits.json"),
                  HP_POLICY_SOCK=str(ROOT / "policy.sock"))
import policy  # noqa: E402
policy.COUNTER = policy.Counter()
srv = policy.Server(policy.SOCK, policy.Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def ask(user, n):
    with socket.socket(socket.AF_UNIX) as s:
        s.connect(policy.SOCK)
        s.sendall(f"request=smtpd_access_policy\nsasl_username={user}\nrecipient_count={n}\nsize=100\n\n".encode())
        return s.recv(500).decode()


check("sinir icinde izin", ask(f"ali@{D}", 6) == "action=DUNNO\n\n")
check("saatlik sinir", "saatlik" in ask(f"ali@{D}", 3))
check("engellenen sayilmaz", ask(f"ali@{D}", 2) == "action=DUNNO\n\n")
res = []
th = [threading.Thread(target=lambda: res.append(ask(f"veli@{D}", 1))) for _ in range(20)]
[t.start() for t in th], [t.join() for t in th]
check("ayni anda 20 ileti: tam 5'i gecti", sum("DUNNO" in r for r in res) == 5, res)
check("gunluk sinir mesaji", "gunluk" in ask(f"veli@{D}", 1))
check("kimliksiz istek sayilmaz", ask("", 99) == "action=DUNNO\n\n")
srv.shutdown()

# ---- eşik bildirimleri ----
import hp_mailown, hp_mailsec  # noqa: E402,E401
hp_mailown.POLICY_DB, N = Path(os.environ["HP_POLICY_DB"]), (ROOT / "bildirim.txt")


def fresh(**k):
    N.write_text("")
    hp_mailsec.watch(**k)
    return [x.split("|") for x in N.read_text().splitlines()]


VE, Q = f"veli@{D}", 100 * 1024 * 1024
helper("mail_mailbox_edit", username=VE, active=True)
a = fresh(quotas={VE: Q * 0.5})
check("gonderim esikleri", [x for x in a if x[0] == VE] == [[VE, "Günlük gönderim sınırına ulaştın"]] and [AL, "Günlük gönderim sınırının %80 kadarını kullandın"] in a, a)
check("ayni esik ikinci kez bildirilmez", not fresh(quotas={VE: Q * 0.7}))
got = [[x[1] for x in fresh(quotas={VE: Q * v})] for v in (0.76, 0.80, 0.74, 0.76, 0.96, 1.0, 1.05, 0.5, 0.91)]
check("doluluk esikleri", got == [["Posta kutunun %76 kadarı doldu"], [], [], [], ["Posta kutunun %96 kadarı doldu"], ["Posta kutun doldu"], [], [],
      ["Posta kutunun %91 kadarı doldu"]], got)
t0 = time.time()
got = [[x for x in fresh(quotas={}, now=t0 + d * 86400) if "güvenli" in x[1]] for d in (2, 4, 5, 33, 35)]
check("guvenlik hatirlatmasi: 3 gun sonra, sonra ayda bir; kapatana gitmez", got == [[], [[VE, "Hesabını daha güvenli hale getir"]], [], [], [[VE, "Hesabını daha güvenli hale getir"]]], got)

# ---- ani gönderim (spam) kısıtlaması ----
sys.path[:0] = [str(T)]
import hp_mailguard as G, hp_events as E, hp_notify as NT, hp_mailwhy as Y  # noqa: E402,E401
lim_f = Path(os.environ["HP_POLICY_LIMITS"])
c, loc, b = post("/mailsrv/limits", box_daily=1000, box_hourly=1000, domain_daily=5000, warn_pct=80, burst_rcpt=20, burst_min=10, burst_hold=60)
lim = json.loads(lim_f.read_text())
check("ani gonderim ayari policy'ye gecti", "ok=" in loc and (lim["burst_rcpt"], lim["burst_min"], lim["burst_hold"]) == (20, 10, 60) and lim["trusted"] == lim["held"] == [], (loc, lim))
helper("mail_mailbox_edit", username=VE, active=True, daily_limit=500)
now = int(time.time())
C2 = policy.Counter()
one = lambda n, at=0: C2.check(VE, n, 10, now + at)  # noqa: E731
check("tek seferde cok alicili duyuru gecer, normal hiz gecer", one(50, -7200)[0] and all(one(5, -900 + i)[0] for i in range(4)))
r = [one(5) for i in range(5)]
check("20 aliciyi asan kutu durdurulur, neden acik", [x[0] for x in r] == [True] * 4 + [False] and "gonderim kisitlandi" in r[-1][1] and not one(1, 60)[0], r)
check("baska kutu etkilenmez", C2.check(AL, 1, 10, now + 5)[0])
h = {x["box"]: x["hold"] for x in helper("mail_usage")["boxes"]}[VE]
check("kisitlama panelde gorunur", h and h["by"] == "sistem" and h["rcpts"] == 25 and h["until"] == now + 3600, h)
GL = []
real_send, NT.send = NT.send, lambda *a, **k: GL.append(a) or True
real_to, NT.send_to = NT.send_to, lambda *a, **k: GL.append(("musteri", *a)) or True
real_own, NT.owner_emails = NT.owner_emails, lambda k, n: ["sahip@example.com"]
N.write_text("")
G.check_holds()
check("yoneticiye, kutuya ve musteriye aninda bildirildi", [x[0] for x in GL] == ["spam", "musteri"] and VE in GL[0][1] and "gönderim durduruldu" in GL[0][1] and "25 alıcı" in GL[0][2]
      and GL[1][2] == ["sahip@example.com"] and "Gönderimin geçici olarak durduruldu" in N.read_text(), (GL, N.read_text()))
GL.clear()
G.check_holds()
check("ayni olay ikinci kez bildirilmez", not GL)
NT.send, NT.send_to, NT.owner_emails = real_send, real_to, real_own
check("yonetici acar", "ok=" in post("/mailsrv/box", u=VE, op="release")[1] and not helper("mail_usage")["boxes"][0]["hold"])
now = int(time.time()) + 2
check("acilinca gonderir", one(5)[0] and [one(8, 1 + i)[0] for i in range(2)] == [True, False])
h = {x["box"]: x["hold"] for x in helper("mail_usage")["boxes"]}[VE]
check("ayni gun yeniden olursa yine durdurulur", h and h["by"] == "sistem" and h["since"] >= now, h)
C2.check(VE, 5, 1, now + 3700), C2.check(VE, 5, 1, now + 3701)
again = [C2.check(VE, 20, 1, now + 3702 + i)[0] for i in range(2)]
h = {x["box"]: x["hold"] for x in helper("mail_usage")["boxes"]}[VE]
check("yonetici acmadan bir gunde ikinci kez: suresiz", again == [False, False] and h["until"] == 0, (again, h))
check("denetim disi birakilan kutu durdurulmaz", "ok=" in post("/mailsrv/box", u=VE, op="trust")[1] and all(C2.check(VE, 15, 1, now + 10 + i)[0] for i in range(5)))
check("elle durdurma ve geri alma", "ok=" in post("/mailsrv/box", u=VE, op="hold")[1] and not C2.check(VE, 1, 1, now + 30)[0]
      and "ok=" in post("/mailsrv/box", u=VE, op="release")[1] and C2.check(VE, 1, 1, now + 40)[0])
check("gecersiz islem ve kutu reddedilir", "err=" in post("/mailsrv/box", u=VE, op="yok")[1] and "err=" in post("/mailsrv/box", u="yok@yok.com", op="hold")[1])

# ---- hata nedenleri ----
for st, txt, dsn, code in [
        ("rejected", "554 5.7.1 <END-OF-MESSAGE>: End-of-data rejected: gunluk gonderim sinirina ulasildi (300 alici)", "", "sinir-gun"),
        ("rejected", "554 5.7.1 <END-OF-MESSAGE>: End-of-data rejected: saatlik gonderim sinirina ulasildi (100 alici)", "", "sinir-saat"),
        ("rejected", "554 5.7.1 x: alan adinin gunluk gonderim sinirina ulasildi (5 alici)", "", "sinir-alan"),
        ("rejected", "554 5.7.1 x: gonderim kisitlandi: kisa surede", "", "kisitli"),
        ("rejected", "552 5.2.2 <a@b.c>: Recipient address rejected: Posta kutusu dolu", "", "kutu-dolu"),
        ("rejected", "553 5.7.1 <a@b.c>: Sender address rejected: not owned by user x@b.c", "", "adres-izni"),
        ("rejected", "554 5.7.1 <a@b.c>: Relay access denied", "", "giris-yok"),
        ("rejected", "550 5.1.1 <a@b.c>: Recipient address rejected: User unknown in virtual mailbox table", "", "alici-yok-yerel"),
        ("bounced", "Host or domain name not found. Name service error for name=x.y type=MX", "5.4.4", "alici-dns"),
        ("bounced", "host mx.outlook.com said: 550 5.7.1 Unfortunately, messages from [1.2.3.4] weren't sent. part of their network is on our block list (S3140)", "5.7.1", "kara-liste"),
        ("bounced", "host g said: 550-5.7.26 Your email has been blocked because the sender is unauthenticated", "5.7.26", "dogrulama"),
        ("bounced", "host x said: 552 5.2.2 The email account that you tried to reach is over quota", "5.2.2", "karsi-dolu"),
        ("bounced", "host x said: 550 5.1.1 The email account that you tried to reach does not exist", "5.1.1", "alici-yok"),
        ("deferred", "host x said: 450 4.7.1 Greylisted, please try again later", "4.7.1", "bekletme"),
        ("deferred", "connect to x[1.2.3.4]:25: Connection timed out", "4.4.1", "ulasilamadi"),
        ("bounced", "message size 60000000 exceeds size limit 52428800 of server x", "5.3.4", "buyuk"),
        ("bounced", "host x said: 554 baska bir sey", "5.0.0", "dondu")]:
    w = Y.why(st, txt, dsn)
    check(f"neden: {code}", w["code"] == code and w["tip"], w)
check("teslim edilen iletide neden yok", Y.why("sent", "250 ok") is None)

# ---- kayıtlardan sorun listesi (testin kendi olay veritabanı) ----
db = E._db()
t = int(time.time()) - 600
helper("mail_mailbox_edit", username=AL, active=True)
Z = "4sorunQ001x"
recs = [(t, "dovecot", "1", f"imap-login: Login: user=<{AL}>, method=PLAIN, rip=203.0.113.20, lip=192.0.2.1, mpid=1, TLS, session=<ok1>"),
        (t + 1, "dovecot", "1", f"imap-login: Disconnected: Connection closed (auth failed, 1 attempts in 2 secs): user=<{AL}>, method=PLAIN, rip=203.0.113.20, lip=192.0.2.1, TLS, session=<s1>"),
        (t + 2, "dovecot", "1", f"imap-login: Disconnected: Connection closed (auth failed, 1 attempts in 2 secs): user=<yok@{D}>, method=PLAIN, rip=198.51.100.7, lip=192.0.2.1, TLS, session=<s2>"),
        (t + 3, "dovecot", "1", "imap-login: Disconnected: Connection closed: SSL_accept() failed: error:0A000102:SSL routines::unsupported protocol (no auth attempts in 0 secs): user=<>, rip=203.0.113.20, lip=192.0.2.1, TLS handshaking, session=<s3>"),
        (t + 3, "dovecot", "1", "imap-login: Disconnected: Connection closed: SSL_accept() failed: error:0A000102:SSL routines::unsupported protocol (no auth attempts in 0 secs): user=<>, rip=198.51.100.99, lip=192.0.2.1, TLS handshaking, session=<s4>"),
        (t + 4, "postfix/submission/smtpd", "9", "connect from x.y[203.0.113.20]"),
        (t + 4, "postfix/submission/smtpd", "9", f"{Z}: client=x.y[203.0.113.20], sasl_method=PLAIN, sasl_username={AL}"),
        (t + 5, "postfix/submission/smtpd", "9", f"{Z}: reject: END-OF-MESSAGE from x.y[203.0.113.20]: 554 5.7.1 <END-OF-MESSAGE>: End-of-data rejected: gunluk gonderim sinirina ulasildi (2 alici); from=<{AL}> to=<x@example.com> proto=ESMTP helo=<z>"),
        (t + 6, "postfix/submission/smtpd", "9", f"NOQUEUE: reject: RCPT from x.y[203.0.113.20]: 553 5.7.1 <sahte@{D}>: Sender address rejected: not owned by user {AL}; from=<sahte@{D}> to=<x@example.com> proto=ESMTP helo=<z>"),
        (t + 7, "postfix/smtpd", "10", "NOQUEUE: reject: RCPT from z[9.9.9.9]: 554 5.7.1 <q@w.com>: Relay access denied; from=<s@s.com> to=<q@w.com> proto=ESMTP helo=<z>")]
with db:
    E.feed(db, recs)
db.close()
pr = helper("mail_problems", domain=D, days=1)
got = {(x["box"], x["code"]) for x in pr["rows"]}
check("sorunlar: sifre, olmayan kutu, eski TLS, sinir, izinsiz adres", {(AL, "giris-sifre"), (f"yok@{D}", "giris-yok"), (AL, "giris-tls"), (AL, "sinir-gun"), (AL, "adres-izni")} <= got, got)
check("tarayici robotun TLS hatasi ve gecis denemesi listelenmez", not any("198.51.100.99" in json.dumps(x) or "q@w.com" in json.dumps(x) for x in helper("mail_problems", days=1)["rows"]))
check("bilinen ve yeni adres ayrilir", [x["samples"][0]["known"] for x in pr["rows"] if x["code"] == "giris-sifre" and x["box"] == AL] == [True], pr["rows"])
check("baska alan adinin sorunu gorunmez", not any(x["box"].endswith("@" + D) for x in helper("mail_problems", domain="baska.invalid", days=1)["rows"]))
rp = helper("mail_box_report", box=AL)
check("kutu incelemesi: kaynak, sonuc, neden", any(x["ip"] == "203.0.113.20" for x in rp["ips"]) and rp["status"].get("rejected") == 2 and len(rp["hours"]) == 48 and rp["rows"][0]["rcpt"][0]["why"], rp)
for path, want in ((f"/mail/{D}/problems", "Şifre yanlış"), ("/mailsrv/problems", "Bu adresten gönderme izni yok"), (f"/mailsrv/box?u={AL}", "Gönderimi durdur"), ("/mailsrv/usage", "Ani gönderim"),
                   ("/mailsrv/detail?view=eposta", "Bu adreste kutu yok"), ("/mailsrv/detail?view=mesaj", "Günlük gönderim sınırı doldu"), ("/mailsrv/queue", "Kuyruk")):
    c, h, b = req("GET", path)
    check(f"sayfa: {path}", c == 200 and want in b.decode(), (c, h.get("location"), want))

# ---- üç gönderen ve sistem iletilerinin kaydı ----
sysrows = lambda **k: helper("events_query", view="sistem", **k)["rows"]  # noqa: E731
rows = sysrows()
check("sistem iletileri kaydedildi: kod, sifirlama, kutu bildirimi", {"dogrulama", "sifirlama", "kutu"} <= {x["action"] for x in rows}, [x["action"] for x in rows])
raw_log = json.dumps(rows) + (CONF / "notify-log.json").read_text()
check("kayitta kod ve baglanti yok", not re.search(r"kodu: ?\d{6}|#reset", raw_log))
base = dict(csrf="", enabled="1", to="admin@example.com", host="smtp.hptest.invalid", port="587", security="starttls", user="yonetici@example.com", password="AdminSmtp1", verify="1", ev_ssl="1")
base["from"] = "yonetici@example.com"
full = {**base, "mode": "smtp", "c_mode": "box", "c_box": AL, "c_enabled": "1", "c_ev_mailbox": "1", "c_name": "Örnek Firma", "s_mode": "box", "s_box": f"satis@{D}", "s_name": "Örnek Destek"}
c, loc, b = post("/settings/notify", **full)
nt = helper("notify_get")
check("uc gonderen kaydedildi", "ok=" in loc and nt["senders"] == {"admin": {"mode": "smtp", "addr": "yonetici@example.com"}, "customer": {"mode": "box", "addr": AL}, "security": {"mode": "box", "addr": f"satis@{D}"}}, (loc, nt["senders"]))
sv = json.loads((CONF / "notify.json").read_text())
c, loc, b = post("/settings/notify", **{**full, "password": "", "s_box": "yok@yok.com"})
check("bilinmeyen kutu gonderen olamaz, yazilanlar kalir, kayit bozulmaz", c == 400 and "etkin bir adres değil" in b.decode() and "Örnek Firma" in b.decode() and json.loads((CONF / "notify.json").read_text()) == sv, (c, loc))
c, loc, b = post("/settings/notify", **{**full, "password": ""})
check("bos sifre kayitli olani silmez", json.loads((CONF / "notify.json").read_text())["smtp"]["password"] == "AdminSmtp1")
c, loc, b = post("/settings/notify", **base)
check("eski alanlarla kayit oteki gonderenleri degistirmez", helper("notify_get")["senders"]["security"]["addr"] == f"satis@{D}")
F.unlink(missing_ok=True)
wm("rec_send", password="YepyeniSifre1", address="dis@example.com")
m, txt = out_mail()
check("dogrulama kodu secilen adresten cikar, imzali", m["To"] == "dis@example.com" and f"<satis@{D}>" in m["From"] and "rnek Destek" in str(__import__("email.header").header.make_header(__import__("email.header").header.decode_header(m["From"])))
      and dkim_ok(F.read_bytes()), m["From"])
x = sysrows()[0]
check("kanal, alici ve gonderen kayitta", (x["proto"], x["user"], x["lip"], x["ok"]) == ("security", "dis@example.com", f"satis@{D}", 1), x)
F.unlink()
c, loc, b = post("/settings/notify", **{**full, "password": "", "host": "127.0.0.1", "port": "1", "s_mode": "same", "s_box": ""})
wm("rec_send", password="YepyeniSifre1", address="dis2@example.com")
m, txt = out_mail()
rows = sysrows()[:2]
check("secilen adres gonderemezse kutunun alan adindan gider, ikisi de kayitta", m["To"] == "dis2@example.com" and f"no-reply@{D}" in m["From"] and [r["ok"] for r in rows] == [1, 0], (m["From"], rows))
F.unlink()
NT.CONF_FILE = CONF / "notify.json"
check("musteri bildirimi musteri gonderenden cikar", NT.send_to("mailbox", ["sahip@example.com"], "Kutu doldu", "x") and f"<{AL}>" in out_mail()[0]["From"] and "Hostpanel" not in out_mail()[0]["Subject"])
real_deliver, NT.RETRY, tries = NT.deliver, (0, 0, 0), []
def flaky(*a, **k):
    tries.append(1)
    if len(tries) < 3:
        raise NT.NotConnected("SMTP hatası: ConnectionRefusedError")
    return real_deliver(*a, **k)
NT.deliver = flaky
F.unlink(missing_ok=True)
check("baglanti anlik reddedilirse uyari yeniden denenir, bir kez gider ve bir kez kaydedilir", NT.send_to("mailbox", ["sahip@example.com"], "Yeniden", "x") and len(tries) == 3 and out_mail()[0]["To"] == "sahip@example.com"
      and [x["ok"] for x in sysrows() if x["subject"] == "Yeniden"] == [1])
NT.deliver = real_deliver
check("kapali olay gonderilmez", not NT.send_to("ssl", ["sahip@example.com"], "x", "x"))
c, h, b = req("GET", "/settings/notify")
check("bildirim sayfasi uc bolum, sifre yok", c == 200 and all(k in b.decode() for k in ("Bize gelen bildirimler", "Müşteriye giden bildirimler", "Şifre sıfırlama ve doğrulama")) and b"AdminSmtp1" not in b)
c, h, b = req("GET", "/logarchive/detail?view=sistem")
check("sistem iletileri sayfasi", c == 200 and "dis@example.com" in b.decode())
old = {"enabled": True, "to": ["a@example.com"], "events": {"ssl": True, "quota": False}, "disk_pct": 12, "smtp": {"host": "h.example.com", "port": 465, "security": "ssl", "user": "u@example.com", "password": "Eski1", "from": "", "verify": True}}
(CONF / "notify.json").write_text(json.dumps(old))
cf = NT.load_conf()
check("2.26 ayarlari korunur: musteri kanali ayni adresten surer", cf["smtp"] == old["smtp"] and cf["customer"]["enabled"] and cf["customer"]["events"]["ssl"] and not cf["customer"]["events"]["quota"]
      and NT.sender(cf, "customer")["addr"] == NT.sender(cf, "security")["addr"] == "u@example.com", cf)
(CONF / "notify.json").unlink()
check("hic ayar yokken sifre sifirlama kendi alan adindan surer", NT.sender(NT.load_conf(), "security")["mode"] == "domain")

# ---- yöneticinin kutuyu açması ----
N.write_text("")
c, h, b = P.req("POST", "/mailsrv/open", {"csrf": re.search(rb'name="csrf" value="([^"]+)"', req("GET", "/mail")[2]).group(1).decode(), "u": AL})
tok = re.search(rb"#destek/([\w-]+)", b)
bx = req("GET", "/mailsrv/box?u=" + AL)[2].decode()
check("kutu onay sorulmadan acilir", 'action="/mailsrv/open"' in bx and "data-confirm" not in bx.split('action="/mailsrv/open"')[1].split("</form>")[0], bx[-300:])
check("tek kullanimlik baglanti", c == 200 and tok, (c, b[-300:]))
tok = tok[1].decode()
sp = helper("webmail_support", sock=WS, token=tok)
dl = (ROOT / "etc/dovecot/hostpanel/destek").read_text().splitlines()
hx = hashlib.sha256(sp["key"].encode()).hexdigest()
check("anahtar yalnizca imap ve sieve, yalnizca yerelden", dl == [f"{x}/{AL}:{{SHA256.HEX}}{hx}::::::allow_nets=127.0.0.1" for x in ("imap", "sieve")] and sp["by"] == "tester", dl)
check("baglanti bir kez gecer; panel disindan alinamaz", fails(helper, "webmail_support", sock=WS, token=tok, text="süresi") and fails(helper, "mail_support", sock=WS, box=AL, by="x", text="bilinmeyen"))
check("anahtar sifre yerine gecmez", fails(wm, "rec_del", password=sp["key"], text="Şifre yanlış"))
check("kutuya ve musteriye bildirim gitmez, sifre dosyasi degismedi", not N.read_text() and not any("destek" in x["subject"].lower() for x in sysrows()) and sp["key"] not in (CONF / "mail-own.json").read_text())
helper("webmail_support_end", sock=WS, username=AL)
check("oturum kapaninca anahtar silinir", not (ROOT / "etc/dovecot/hostpanel/destek").read_text().strip())

# ---- kayıt çözümleme ----
sys.path[:0] = [str(T)]
os.environ["HP_MAIL_ROOT"] = str(ROOT)
import hp_mailown as O  # noqa: E402
se = O.same_effect
check("MX onceligi farkli olabilir, baska sunucu olamaz", se("MX", D, ["5 posta.a.com"], "posta.a.com") and not se("MX", D, ["5 baska.com", "10 posta.a.com"], "posta.a.com")
      and not se("MX", D, ["10 posta.a.com", "10 baska.com"], "posta.a.com") and not se("MX", D, [], "posta.a.com"))
check("DMARC daha siki olabilir, gevsek olamaz", se("TXT", "_dmarc." + D, ["v=DMARC1; p=reject; rua=mailto:a@b.com"], "h") and not se("TXT", "_dmarc." + D, ["v=DMARC1; p=none; sp=reject"], "h"))
cmd = hp_mailsec._send_cmd(AL, "yedek@example.com")
check("teslim edilemeyen kod no-reply kutusuna donmez", cmd[cmd.index("-f") + 1] == AL and cmd[cmd.index("-N") + 1] == "never" and cmd[-2:] == ["--", "yedek@example.com"], cmd)
Q = "4abcDEF12xyz"
recs = [(1, "postfix/submission/smtpd", f"{Q}: client=x.y[1.2.3.4], sasl_method=PLAIN, sasl_username=ali@{D}"),
        (2, "postfix/qmgr", f"{Q}: from=<ali@{D}>, size=512, nrcpt=2 (queue active)"),
        (3, "postfix/lmtp", f"{Q}: to=<veli@{D}>, orig_to=<v@{D}>, relay=h[private/dovecot-lmtp], delay=0.1, delays=0/0/0/0, dsn=2.0.0, status=sent (250 2.0.0 <veli@{D}> Saved)"),
        (4, "postfix/smtp", f"{Q}: to=<a@b.com>, relay=mx.b.com[5.6.7.8]:25, delay=1, delays=0/0/0/1, dsn=5.1.1, status=bounced (host said: 550 no user (in reply to RCPT TO command))"),
        (5, "postfix/smtpd", "NOQUEUE: reject: RCPT from z[9.9.9.9]: 554 5.7.1 <q@w.com>: Relay access denied; from=<s@s.com> to=<q@w.com> proto=ESMTP helo=<z>")]
rows = O.parse_log(recs)
check("kayit: teslim, geri donen, red", [r["status"] for r in rows] == ["rejected", "bounced", "sent"], rows)
check("kayit: ayrintilar", rows[2]["dir"] == "int" and rows[2]["user"] == f"ali@{D}" and rows[2]["orig"] == f"v@{D}"
      and rows[1]["size"] == 512 and rows[0]["to"] == "q@w.com" and rows[0]["client"] == "z[9.9.9.9]", rows)
# ---- fail2ban kuralları gerçek günlük biçimini yakalamalı ----
import configparser  # noqa: E402
real_run = O.run
O.run = lambda c, **k: (0, json.dumps([{"addr_info": [{"local": "127.0.0.1", "scope": "host"}]}, {"addr_info": [{"local": "198.51.100.5", "scope": "global"}, {"local": "2001:db8::5", "scope": "global"}, {"local": "fe80::1", "scope": "link"}]}])) if c[0] == "ip" else real_run(c, **k)
jl = configparser.RawConfigParser()
jl.read_string(O.jail_text())
OWN = "%(default/ignoreip)s 198.51.100.5 2001:db8::5"
check("sunucunun kendi adresleri engellenmez", all(jl[x]["ignoreip"] == OWN for x in ("hostpanel-mail", "hostpanel-webmail")), O.jail_text())
import hp_ftp  # noqa: E402
jf = configparser.RawConfigParser()
jf.read_string(hp_ftp._jail())
check("FTP engelinde de", jf["hostpanel-ftp"]["ignoreip"] == OWN and jf["hostpanel-ftp"]["port"].startswith("21,"), hp_ftp._jail())
old = "[DEFAULT]\nignoreip = 127.0.0.1/8 203.0.113.4\n\n[sshd]\nenabled = true\n\n[hostpanel]\nenabled = true\nignoreip = eski\n\n[hostpanel-scan]\nbantime = 9h\n"
new = O.with_self(old, ["198.51.100.5"])
jp = configparser.RawConfigParser()
jp.read_string(new)
check("panel ve tarama engelinde de; kullanicinin ayarlari korunur", all(jp[x]["ignoreip"].endswith("s 198.51.100.5") for x in ("hostpanel", "hostpanel-scan"))
      and jp["sshd"]["ignoreip"] == "127.0.0.1/8 203.0.113.4" and jp["DEFAULT"]["ignoreip"].endswith("203.0.113.4") and jp["hostpanel-scan"]["bantime"] == "9h" and O.with_self(new, ["198.51.100.5"]) == new, new)
import hp_events  # noqa: E402
check("kayitlar alan adinin el degistirdigi andan once verilmez", hp_events._filters({"view": "mesaj", "since": 2 * 10 ** 9})["a"] == 2 * 10 ** 9
      and hp_events._filters({"view": "mesaj", "from": "2026-01-02", "since": 5})["a"] > 1.7e9)
check("sitelere acik teslim soketi yok", re.search(r"unix_listener lmtp \{\{\s*mode = 0\s", O.DOVECOT_CF) and re.search(r"unix_listener indexer \{\{\s*mode = 0600", O.DOVECOT_CF))
O.run = lambda c, **k: (1, "")
check("adres okunamazsa kural bozulmaz", "ignoreip = %(default/ignoreip)s\n" in O.jail_text() and "__SELF__" not in O.jail_text())
O.run = real_run
import shutil, subprocess  # noqa: E402,E401
fd = ROOT / "f2b"
fd.mkdir()
shutil.copy("/etc/fail2ban/filter.d/common.conf", fd)
(fd / "posta.conf").write_text(O.F2B_FILTER)
(fd / "webposta.conf").write_text(O.F2B_WEB_FILTER)
src = Path("/opt/hostpanel-src/deploy/fail2ban")
shutil.copy(src / "hostpanel-filter.conf", fd / "panel.conf")
shutil.copy(src / "hostpanel-scan-filter.conf", fd / "tarama.conf")
for name, flt, text, want in (
        ("panel girisi", "panel", "h uvicorn[9]: hostpanel login failed ip=203.0.113.9 user='x'", 1),
        ("SMTP girisi", "posta", "h postfix/submission/smtpd[1]: warning: unknown[203.0.113.9]: SASL PLAIN authentication failed: x", 1),
        ("IMAP girisi", "posta", "h dovecot[1]: imap-login: Disconnected: Aborted login by logging out (auth failed, 1 attempts in 2 secs): user=<a@b.c>, method=PLAIN, rip=203.0.113.9, lip=1.2.3.4, TLS, session=<x>", 1),
        ("webmail girisi", "webposta", "h uvicorn[1]: hostpanel webmail login failed ip=203.0.113.9 user=a@b.c", 1),
        ("basarili giris yakalanmaz", "posta", "h dovecot[1]: imap-login: Login: user=<a@b.c>, method=PLAIN, rip=203.0.113.9, lip=1.2.3.4, TLS", 0)):
    (fd / "satir").write_text("Dec 28 04:00:00 " + text + "\n")
    r = subprocess.run(["fail2ban-regex", str(fd / "satir"), str(fd / f"{flt}.conf")], capture_output=True, text=True)
    check(f"fail2ban: {name}", f", {want} matched" in r.stdout, r.stdout[-400:] + r.stderr[-300:])
(fd / "satir").write_text('203.0.113.9 - - [28/Dec/2026:04:20:00 +0300] "GET /.env HTTP/1.1" 404 146 "-" "x"\n')
r = subprocess.run(["fail2ban-regex", str(fd / "satir"), str(fd / "tarama.conf")], capture_output=True, text=True)
check("fail2ban: site tarayicisi", ", 1 matched" in r.stdout, r.stdout[-400:])
f = ROOT / "zaman"
f.write_text("a")
o1 = O._mtime(f)
O._newer(f, o1)
check("ayni saniyedeki ikinci yazim zamani ilerletir", O._mtime(f) // 10 ** 9 == o1 // 10 ** 9 + 1)
check("panel ve posta sunucu adi cakismaz", fails(O.check_host, "a b") and fails(O.check_host, "localhost"))

# ---- aynı adı tutan eski (elle kurulmuş mailcow) nginx kaydı ----
import types  # noqa: E402
NG = ROOT / "ng"
for x in ("sites-available", "sites-enabled", "conf.d"):
    (NG / x).mkdir(parents=True)
_en, _store, _run, O.NGX_ENABLED = O.NGX_ENABLED, O.store, O.run, NG / "sites-enabled"
O.store, O.run = (lambda s: None), (lambda *a, **k: (0, ""))


def _vh(name, names):
    (NG / "sites-available" / name).write_text(f"server {{ listen 80; server_name {names}; }}\n# server_name yorum.ornek.com;\n")
    (NG / "sites-enabled" / name).symlink_to(f"../sites-available/{name}")


_job, _s = types.SimpleNamespace(log=lambda *_: None), {}
_vh("eski-mailcow", "mail.ornek.com autodiscover.ornek.com autoconfig.ornek.com")
_vh("baska", "ornek.com www.ornek.com")
O.park_vhosts(_job, _s, "mail.ornek.com")
check("eski posta kaydi devreden cikar, dosyasi ve oteki site kalir", not (NG / "sites-enabled/eski-mailcow").is_symlink()
      and (NG / "sites-available/eski-mailcow").exists() and (NG / "sites-enabled/baska").exists() and list(_s["parked"]) == ["eski-mailcow"])
O.unpark_vhosts(_s)
check("durdurulunca eski kayit geri gelir", (NG / "sites-enabled/eski-mailcow").exists() and "parked" not in _s)
_vh("karisik", "mail.ornek.com magaza.com")
check("baska site iceren kayda dokunulmaz", fails(O.park_vhosts, _job, _s, "mail.ornek.com") and (NG / "sites-enabled/karisik").exists()
      and (NG / "sites-enabled/eski-mailcow").exists() and not _s.get("parked"))
O.NGX_ENABLED, O.store, O.run = _en, _store, _run

# ---- webmail parçaları ----
sys.path[:0] = [str(T / "mail/webmail")]
os.environ["HP_WM_DATA"] = str(ROOT / "wm")
import clean, imapx, sieve, store  # noqa: E402,E401
for n in ("Üst/İşler & x", "日本", "a&b", "düz"):
    check(f"klasor adi cevrimi: {n}", imapx.dec7(imapx.enc7(n)) == n)
check("klasor adi denetimi", all(fails(imapx.check_folder, x) for x in ('a"b', "a\r\nb", "../x", "", "*", "a//b", "~x")))
out, blocked = clean.message_html('<p onclick="x()">a</p><script>s()</script><img src="https://t.co/p.gif"><a href="javascript:x">k</a>'
                                  '<iframe src="//x"></iframe><img src=x onerror=y><div style="background:url(https://a/b)">z</div>')
check("ileti HTML'i: betik ve olaylar kalkti", not re.search(r"script|onclick|onerror|iframe|url\(", out), out)
check("uzak gorsel engellendi ve sayildi", "t.co" not in out and blocked == 2, (out, blocked))
check("izin verilince gorsel kalir", "https://t.co/p.gif" in clean.message_html('<img src="https://t.co/p.gif">', images=True)[0])
check("duzenleyici HTML'i nitelik tasimaz", clean.editor_html('<div style="a:b" id=root class=x>k<img src=x></div>') == "<div>k</div>")
rl = sieve.normalize({"vacation": {"on": True, "text": 'yok" ; discard; "'}, "filters": [
    {"field": "subject", "op": "contains", "value": 'x" { } "', "action": "delete"}]})
sc = sieve.script(rl, [f"ali@{D}"])
check("kural metni betikten tasamaz", '\\" ; discard; \\"' in sc and 'x\\" { } \\"' in sc, sc)
check("yonlendirme adresi denetimi", fails(sieve.normalize, {"forward": {"on": True, "to": 'a@b.com"; x'}}))
tok = store.new_session(f"ali@{D}", "gizliSifre1", False, "1.1.1.1", "t")
ss = store.get_session(tok)
check("webmail oturumu", ss and ss["password"] == "gizliSifre1" and ss["user"] == f"ali@{D}")
raw = b"".join(f.read_bytes() for f in (ROOT / "wm").glob("webmail.db*"))
check("oturum veritabaninda sifre ve cerez yok", b"gizliSifre1" not in raw and tok.split(".")[1].encode() not in raw
      and tok.split(".")[0].encode() not in raw)
check("bozuk cerez reddedilir", store.get_session(tok[:-2] + "xx") is None and store.get_session("a.b") is None)
store.q("UPDATE sessions SET seen=seen-90000")
check("bosta kalan oturum kapanir", store.get_session(tok) is None)

# göndericiler, kategori, takvim, içe/dışa aktarma, planlı ileti, el değiştiren kutu
import imapx  # noqa: E402
import pim  # noqa: E402
rl = sieve.normalize({"blocked": "kotu@x.com, @spam.org", "trusted": ["dost@y.com"], "filters": [
    {"field": "from", "op": "is", "value": "kapali@x.com", "action": "delete", "on": False}]})
sc = sieve.script(rl, [f"ali@{D}"])
check("engellenenler Gereksiz'e gider, kapali suzgec yazilmaz", '"kotu@x.com"' in sc and ':domain :is "from" ["spam.org"]' in sc
      and "kapali@x.com" not in sc, sc)
check("gonderici listesi denetimi", fails(sieve.normalize, {"blocked": ['a@b.com"]; x']}, text="Geçersiz adres")
      and sieve.matches(["@y.com"], "z@y.com") and not sieve.matches(["@y.com"], "z@ey.com"))
check("yazi rengi ve boyu kalir, digerleri atilir", clean.editor_html('<font color="#c0392b" size="5" onclick=x>a</font>')
      == '<font color="#c0392b" size="5">a</font>', clean.editor_html('<font color="#c0392b" size="5" onclick=x>a</font>'))
check("kodlanmamis Turkce baslik okunur", imapx.header(imapx.parse("Subject: Ödeme ığş\r\n\r\n".encode())["Subject"]) == "Ödeme ığş"
      and imapx.header(imapx.parse("Subject: Ödeme ığş\r\n\r\n".encode("cp1254"))["Subject"]) == "Ödeme ığş")
ev = {"title": "Toplantı; uzun, başlık " + "ş" * 60, "start": "2026-12-30T14:00", "end": "2026-12-30T15:00", "repeat": "weekly",
      "until": "2027-02-01", "remind": 15, "location": "Ofis", "notes": "a\nb\\c"}
ev = pim.normalize("event", ev)
ics = pim.to_ics([{**ev, "id": 1}])
check("takvim disa ve ice aktarma ayni kaydi verir", pim.from_ics(ics)[0] == [{**ev, "color": "blue", "remind": -1}]
      and all(len(x.encode()) <= 75 for x in ics.split("\r\n")), pim.from_ics(ics))
tz = "BEGIN:VEVENT\nDTSTART;TZID=America/New_York:20260105T090000\nRRULE:FREQ=WEEKLY;BYDAY=MO,TU\nSUMMARY:x\nEND:VEVENT\nBEGIN:VEVENT\nEND:VEVENT\n"
r = pim.from_ics(tz)
check("bozuk ve karmasik takvim kaydi sayilir", (len(r[0]), r[1], r[2]) == (1, 1, 1) and r[0][0]["repeat"] == "", r)
check("bitis baslangictan once olamaz", fails(pim.normalize, "event", {"title": "x", "start": "2026-01-02", "end": "2026-01-01", "allday": True}))
check("gorev ve not denetimi", fails(pim.normalize, "task", {"title": " "}) and fails(pim.normalize, "note", {}) and fails(pim.normalize, "x", {}))
pe = {**pim.contact({"phone": "555", "company": "Örnek; AŞ", "address": "Yol 1, Kat 2"}), "name": "Ayşe", "email": "a@b.com"}
got = pim.from_people(pim.to_vcf([pe]))[0]
check("kisi vCard gidis donus", all(got.get(k) == pe[k] for k in ("name", "email", "phone", "company", "address")), got)
got = pim.from_people("Ad;Soyad;E-posta;Telefon\nAyşe;Demir;a@b.com;555\n")
check("kisi CSV", got[0]["name"] == "Ayşe Demir" and got[0]["email"] == "a@b.com" and got[0]["phone"] == "555", got)
U, U2 = f"ali@{D}", f"veli@{D}"
i1 = store.save_item(U, "note", {"title": "gizli"})
check("baskasinin kaydi degistirilemez", not store.save_item(U2, "note", {"title": "x"}, i1) and not store.items(U2, "note"))
check("bolge saati: takvim ve gecersiz ad", pim.from_ics("BEGIN:VEVENT\nDTSTART:20260105T090000Z\nSUMMARY:x\nEND:VEVENT\n", __import__("zoneinfo").ZoneInfo("Asia/Tokyo"))[0][0]["start"]
      == "2026-01-05T18:00")
store.delete_items(U2, "note", [i1])
check("baskasinin kaydi silinemez", len(store.items(U, "note")) == 1)
jid = store.job_add({"user": U, "password": "gizliSifre2"}, 1, "s", U, [U2], [], b"ileti")
raw = b"".join(f.read_bytes() for f in (ROOT / "wm").glob("webmail.db*"))
check("planli iletinin sifresi acik yazilmaz", b"gizliSifre2" not in raw and (ROOT / "wm/schedule.key").stat().st_mode & 0o77 == 0)
check("planli ileti baska kutudan alinamaz", store.job_take("id=? AND user=? AND state='wait'", jid, U2, state="held") is None)
job = store.job_take("id=? AND user=? AND state='wait'", jid, U, state="sending")
check("planli ileti bir kez sahiplenilir", store.job_password(job) == "gizliSifre2"
      and store.job_take("id=? AND user=? AND state='wait'", jid, U, state="held") is None)
tok = store.new_session(U, "x", False, "1.1.1.1", "t")
store.save_settings(U, {"name": "eski"})
store.save_contact(U, "k@k.com", "k")
store.bind(U, 100)
store.bind(U, 100)
check("ayni kutunun verisi durur", len(store.items(U, "note")) == 1 and store.settings(U))
store.bind(U, 200)
check("yeniden acilan kutu eski sahibin verisini gormez", not (store.items(U, "note") or store.settings(U) or store.contacts(U)
      or store.jobs(U) or store.get_session(tok) or store.job_file(jid).exists()))

# ---- başka sunucudan posta taşıma: klasör planı, ileti anahtarı, iş kaydı ----
import importer  # noqa: E402
P2 = lambda lines, pre="": {f["name"]: f["to"] for f in importer.plan(importer.list_rows(lines), pre)}  # noqa: E731
got = P2([b'(\\HasChildren) "." INBOX', b'(\\HasNoChildren) "." INBOX.Sent', b'(\\HasNoChildren) "." "INBOX.M&APwBXw-teri.2025"',
          b'(\\HasNoChildren) "." "INBOX.M&APwBXw-teri"', (b'(\\HasNoChildren) "." {11}', b'INBOX.a/b"c')], "INBOX.")
check("cPanel/Courier klasorleri: on ek atilir, yapi korunur", got == {"INBOX": "INBOX", "INBOX.Sent": "Sent", "INBOX.Müşteri": "Müşteri",
      "INBOX.Müşteri.2025": "Müşteri/2025", 'INBOX.a/b"c': "a_b_c"}, got)
got = P2([b'(\\Noselect) "/" "[Gmail]"', b'(\\Sent) "/" "[Gmail]/Gonderilmis"', b'(\\All) "/" "[Gmail]/Tum"', b'(\\Flagged) "/" "[Gmail]/Yildizli"',
          b'() "/" INBOX', b'() "/" INBOX/Alt', b'() "/" INBOX/Alt/Dip', b'() "/" "Deleted Items"', b'() "/" "Deleted Items/Eski"', b'() "/" Trash', b'() "/" "~x"'])
check("ozel klasorler ve gelen kutusunun altindakiler", got == {"INBOX": "INBOX", "INBOX/Alt": "INBOX/Alt", "INBOX/Alt/Dip": "INBOX/Alt/Dip",
      "[Gmail]/Gonderilmis": "Sent", "[Gmail]/Tum": "Archive", "[Gmail]/Yildizli": "[Gmail]/Yildizli", "Trash": "Trash",
      "Deleted Items": "Deleted Items", "Deleted Items/Eski": "Deleted Items/Eski", "~x": "_x"}, got)
got = [f["name"] for f in importer.plan([([], "/", x) for x in (b"SENT ITEMS", b"INBOX", b"G&APY-NDER&ATA-LENLER")])]
check("gelen kutusu once tasinir", got[0] == "INBOX", got)
k = importer.key_of
check("ileti anahtari", k(b"Subject: x\r\nMessage-ID:\r\n <a@b>\r\n\r\n") == k(b"MESSAGE-ID: <a@b>\r\nDate: y\r\n\r\n") != k(b"Date: y\r\n\r\n"))
check("ic aga baglanilamaz", all(fails(importer.resolve, x, text="herkese açık") for x in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "0.0.0.0")))
W = {"user": U, "password": "gizliSifre3"}
check("tasima isi acildi", store.imp_new(W, "h", "ssl", False, "eski@x.com", "eskiSifre4"))
raw = b"".join(f.read_bytes() for f in (ROOT / "wm").glob("webmail.db*"))
check("tasima sifreleri acik yazilmaz", b"gizliSifre3" not in raw and b"eskiSifre4" not in raw)
j = store.imp_take()
check("tasima isi bir kez sahiplenilir", j["state"] == "checking" and store.unseal(j["secret"]) == "eskiSifre4" and store.imp_take() is None)
store.imp_set(j["id"], "checking", state="wait")
j = store.imp_take()
check("suren tasimanin ustune yazilmaz", j["state"] == "run" and not store.imp_new(W, "h2", "ssl", False, "a", "b"))
store.imp_end(j["id"], "stopped")
check("durdurulunca sifreler silinir, isci uzerine yazamaz", store.imp_get(U)["secret"] is None and store.imp_get(U)["dest"] is None
      and not store.imp_set(j["id"], "run", tries=0) and not store.imp_end(j["id"], "done"))

# ---- silme ----
c, loc, b = post(f"/mail/{D}/delete", confirm=D)
check("kutusu olan alan adi silinmez", "err=" in loc, loc)
# kutuyla birlikte webmail'deki kişisel veriler de silinir, başkasınınkilere dokunulmaz
import sqlite3  # noqa: E402
WDB = ROOT / "var/lib/hostpanel-webmail/webmail.db"
WDB.parent.mkdir(parents=True, exist_ok=True)
wc = sqlite3.connect(WDB, isolation_level=None)
wc.executescript(store.SCHEMA)
for x in ("ali", "baska"):
    u_ = f"{x}@{D}"
    wc.execute("INSERT INTO settings(user,data) VALUES(?,'{}')", (u_,))
    wc.execute("INSERT INTO contacts(user,email,name) VALUES(?,'k@x.com','k')", (u_,))
    wc.execute("INSERT INTO items(user,kind,data) VALUES(?,'note','{}')", (u_,))
    wc.execute("INSERT INTO scheduled(id,user) VALUES(?,?)", (x, u_))
    wc.execute("INSERT INTO sessions(id,user) VALUES(?,?)", ("s" + x, u_))
    wc.execute("INSERT INTO imports(user,id) VALUES(?,?)", (u_, x))
    wc.execute("INSERT INTO owners VALUES(?,1)", (u_,))
(WDB.parent / "scheduled").mkdir()
for x in ("ali", "baska"):
    (WDB.parent / "scheduled" / f"{x}.eml").write_text("x")
for x in ("ali", "veli"):
    c, loc, b = post(f"/mail/{D}/mailboxes/delete", username=f"{x}@{D}", confirm=f"{x}@{D}")
    check(f"{x} silindi", "ok=" in loc, loc)
left = {x: sum(wc.execute(f"SELECT COUNT(*) FROM {t} WHERE user=?", (f"{x}@{D}",)).fetchone()[0]
               for t in ("settings", "contacts", "items", "scheduled", "sessions", "imports", "owners")) for x in ("ali", "baska")}
check("silinen kutunun kisi/takvim/not/ayarlari da silindi", left == {"ali": 0, "baska": 7}, left)
check("bekleyen iletisi de silindi", sorted(f.name for f in (WDB.parent / "scheduled").iterdir()) == ["baska.eml"])
c, loc, b = post(f"/mail/{D}/delete", confirm=D)
check("alan adi ve DKIM anahtari silindi", "ok=" in loc and not key.exists(), loc)
(CONF / "mail-backend.json").write_text('{"backend":""}')
c, h, b = req("GET", "/mail")
check("sistem seciliyor: iki secenek", c == 200 and b.decode().count('action="/mailsrv/install"') == 2, c)
sys.exit(1 if P.fails else 0)
