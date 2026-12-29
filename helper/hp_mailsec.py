"""Posta kutusu güvenliği: iki adımlı doğrulama, uygulama şifreleri, yedek adres, şifre sıfırlama, sistem bildirimleri.

Gizli bilgiler (2FA anahtarı, kurtarma kodlarının özetleri) yalnızca root'un okuduğu durum dosyasındadır; internete
açık webmail servisi bunları göremez, 2FA'yı kendi başına kapatamaz ve şifre sıfırlayamaz: her işlem burada şifre,
kod ya da yedek adrese giden tek kullanımlık bağlantıyla doğrulanır.

2FA açıkken kutunun asıl şifresi IMAP/SMTP'de geçmez. Webmail, doğrulamadan sonra buradan aldığı ve yalnızca
127.0.0.1'den geçerli olan ayrı bir anahtarla; telefon ve masaüstü programları uygulama şifresiyle bağlanır.
"""
import base64
import email
import email.utils
import hashlib
import hmac
import json
import re
import secrets
import struct
import threading
import time
from email.message import EmailMessage
from email.policy import SMTP
from email.utils import formataddr, formatdate, make_msgid
from urllib.parse import quote

import hp_mailown as own
from hp_core import HelperError, atomic, run

NOTICES = own.CONF_DIR / "mail-notices.json"
SENT_LEVELS, QUOTA_LEVELS = (75, 90, 100), (75, 90, 95, 100)
NAG_FIRST, NAG_EVERY = 3 * 86400, 30 * 86400
TOKEN_TTL, CODE_TTL, BEGIN_TTL = 1800, 1800, 900
APP_LETTERS = "abcdefghjkmnpqrstuvwxyz"
_LOCK = threading.Lock()
_RATE, _PEND, _RESET = {}, {}, {}
_QUOTA_AT = [0.0]


def _sha(v):
    return hashlib.sha256(v.encode()).hexdigest()


def rate(key, limit, sec, add=True):
    """Süre içindeki deneme sınırı aşıldıysa False."""
    now = time.time()
    with _LOCK:
        if len(_RATE) > 20000:
            for k in [k for k, (_, exp) in _RATE.items() if exp < now]:
                del _RATE[k]
        hits, exp = _RATE.get(key, ([], 0))
        hits = [t for t in hits if now - t < sec]
        if len(hits) >= limit:
            return False
        if add:
            _RATE[key] = (hits + [now], now + sec)
        return True


def _box(u):
    """(durum, kutu): etkin sistemdeki etkin kutu, yoksa hata"""
    s = own.load()
    b = s["boxes"].get(u)
    if not s["active"] or not b or not b.get("active", True) or not s["domains"].get(u.partition("@")[2], {}).get("active", True):
        raise HelperError("Posta kutusu bulunamadı.")
    return s, b


def _save(u, fn):
    """Haritaları etkilemeyen kutu alanlarını değiştirir."""
    with own.MAIL_LOCK:
        s = own.load()
        if u not in s["boxes"]:
            raise HelperError("Posta kutusu bulunamadı.")
        r = fn(s["boxes"][u])
        own.store(s)
        return r


# ---------------- doğrulama ----------------

def totp_at(secret, step):
    d = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), "sha1").digest()
    o = d[-1] & 15
    return f"{(struct.unpack('>I', d[o:o + 4])[0] & 0x7fffffff) % 10 ** 6:06d}"


def totp_step(secret, code, after=0, now=None):
    """Kodun ait olduğu zaman adımı (±30 sn); kullanılmış ya da yanlışsa 0"""
    cur = int(now or time.time()) // 30
    ok = 0
    for st in (cur - 1, cur, cur + 1):
        if hmac.compare_digest(totp_at(secret, st), code) and st > after:
            ok = st
    return ok


def _check_code(u, code):
    """Uygulamadaki kod ya da kurtarma kodu; ikisi de bir kez kullanılır."""
    code = re.sub(r"[\s-]", "", str(code or "")).lower()[:64]
    if not rate(("code", u), 6, 900):
        raise HelperError("Çok fazla hatalı kod. 15 dakika sonra tekrar dene.")

    def go(b):
        if re.fullmatch(r"[0-9]{6}", code):
            st = totp_step(b["totp"], code, b.get("totp_last", 0))
            if st:
                b["totp_last"] = st
            return bool(st)
        h = _sha(code)
        left = [c for c in b.get("codes", []) if not hmac.compare_digest(c, h)]
        used = len(left) < len(b.get("codes", []))
        b["codes"] = left
        return used
    ok = _save(u, go)
    if ok:
        with _LOCK:
            _RATE.pop(("code", u), None)
    elif not rate(("code", u), 6, 900, add=False) and rate(("codewarn", u), 1, 86400):
        # koda kadar gelen kişi şifreyi biliyor demektir
        notice(u, "Hesabına girilmeye çalışılıyor olabilir",
               "Birisi kutunun doğru şifresini yazdı ama doğrulama kodunu art arda yanlış girdi. Bu sen değilsen şifreni hemen değiştir; "
               "iki adımlı doğrulama girişi engelledi.", "#settings/account")
    return ok


def _auth(u, b, cred, strict=False):
    """Kutu şifresi ya da (strict değilse) 2FA açıkken webmail oturumunun anahtarı."""
    if not rate(("pw", u), 5, 900, add=False):
        raise HelperError("Çok fazla hatalı deneme. 15 dakika sonra tekrar dene.")
    cred = str(cred or "")
    if (not strict and b.get("totp") and b.get("web") and hmac.compare_digest(b["web"].encode(), cred.encode())) or own.verify_pw(cred, b["hash"]):
        return
    rate(("pw", u), 5, 900)
    raise HelperError("Şifre yanlış.")


def view(b):
    """Webmail'in gösterdiği durum; gizli değer içermez."""
    return {"twofa": bool(b.get("totp")), "codes": len(b.get("codes", [])), "recovery": b.get("recovery", ""), "nag": b.get("nag", True),
            "apps": [{k: a[k] for k in ("id", "name", "created")} for a in b.get("apps", [])]}


def _new_codes():
    plain = ["".join(secrets.choice("23456789" + APP_LETTERS) for _ in range(10)) for _ in range(10)]
    return [f"{c[:5]}-{c[5:]}" for c in plain], [_sha(c) for c in plain]


def web_open(p):
    """Girişin ikinci adımı. 2FA kapalıysa şifreyi IMAP doğrular; açıksa şifre ve kod burada doğrulanır."""
    u = own.check_email(p.get("username"))
    try:
        _, b = _box(u)
    except HelperError:
        return {"twofa": False}
    if not b.get("totp"):
        return {"twofa": False}
    if not own.verify_pw(str(p.get("password") or ""), b["hash"]):
        return {"twofa": True, "ok": False}
    if not p.get("code"):
        return {"twofa": True, "ok": False, "need": True}
    if not _check_code(u, p["code"]):
        return {"twofa": True, "ok": False, "need": True, "bad": True}
    return {"twofa": True, "ok": True, "key": b["web"]}


def twofa_begin(p):
    u = own.check_email(p.get("username"))
    _, b = _box(u)
    if b.get("totp"):
        raise HelperError("İki adımlı doğrulama zaten açık.")
    _auth(u, b, p.get("password"))
    sec = base64.b32encode(secrets.token_bytes(20)).decode()
    with _LOCK:
        _PEND[("2fa", u)] = (sec, time.time() + BEGIN_TTL)
    issuer = quote("Webmail " + u.partition("@")[2])
    return {"secret": sec, "uri": f"otpauth://totp/{issuer}:{quote(u)}?secret={sec}&issuer={issuer}"}


def twofa_on(p):
    u = own.check_email(p.get("username"))
    _, b = _box(u)
    _auth(u, b, p.get("password"))
    with _LOCK:
        sec, exp = _PEND.get(("2fa", u), ("", 0))
    if b.get("totp") or not sec or exp < time.time():
        raise HelperError("Kurulumun süresi dolmuş; yeniden başlat.")
    if not rate(("code", u), 6, 900):
        raise HelperError("Çok fazla hatalı kod. 15 dakika sonra tekrar dene.")
    st = totp_step(sec, re.sub(r"\s", "", str(p.get("code") or "")))
    if not st:
        raise HelperError("Kod yanlış. Telefonunun saatinin otomatik ayarlı olduğundan emin ol.")
    plain, hashed = _new_codes()
    key = secrets.token_urlsafe(32)
    with own.change() as s:
        s["boxes"][u].update(totp=sec, totp_last=st, codes=hashed, web=key, apps=[])
    with _LOCK:
        _PEND.pop(("2fa", u), None)
        _RATE.pop(("code", u), None)
    own.kick(u)
    notice(u, "İki adımlı doğrulama açıldı", "Kutuna girerken artık doğrulama uygulamasındaki kod da istenecek. Telefon ve masaüstü "
           "posta programların için Ayarlar > Güvenlik bölümünden uygulama şifresi oluştur.", also=b.get("recovery"))
    return {"codes": plain, "key": key}


def twofa_off(p):
    u = own.check_email(p.get("username"))
    _, b = _box(u)
    if not b.get("totp"):
        raise HelperError("İki adımlı doğrulama zaten kapalı.")
    _auth(u, b, p.get("password"), strict=True)
    if not _check_code(u, p.get("code")):
        raise HelperError("Doğrulama kodu yanlış.")
    with own.change() as s:
        clear(s["boxes"][u])
    own.kick(u)
    notice(u, "İki adımlı doğrulama kapatıldı", "Kutuna artık yalnızca şifreyle giriliyor ve uygulama şifreleri silindi. Bunu sen "
           "yapmadıysan şifreni hemen değiştir.", also=b.get("recovery"))
    return {}


def clear(b):
    for k in ("totp", "totp_last", "codes", "web", "apps"):
        b.pop(k, None)


def new_codes(p):
    u = own.check_email(p.get("username"))
    _, b = _box(u)
    if not b.get("totp"):
        raise HelperError("İki adımlı doğrulama kapalı.")
    _auth(u, b, p.get("password"))
    plain, hashed = _new_codes()
    _save(u, lambda x: x.update(codes=hashed))
    return {"codes": plain}


def app_add(p):
    u = own.check_email(p.get("username"))
    _, b = _box(u)
    if not b.get("totp"):
        raise HelperError("Uygulama şifresi yalnızca iki adımlı doğrulama açıkken gerekir.")
    _auth(u, b, p.get("password"))
    name = own._name(p.get("name"))[:40]
    if not name:
        raise HelperError("Uygulamaya bir ad ver (örn. Telefon).")
    raw = "".join(secrets.choice(APP_LETTERS) for _ in range(16))
    pw = "-".join(raw[i:i + 4] for i in range(0, 16, 4))
    with own.change() as s:
        apps = s["boxes"][u].setdefault("apps", [])
        if len(apps) >= own.APP_SLOTS:
            raise HelperError(f"En fazla {own.APP_SLOTS} uygulama şifresi olabilir; kullanmadığını sil.")
        apps.append({"id": secrets.token_hex(6), "name": name, "hash": _sha(pw), "created": int(time.time())})
    notice(u, "Uygulama şifresi oluşturuldu", f'"{name}" için yeni bir uygulama şifresi oluşturuldu. Bunu sen yapmadıysan '
           "Ayarlar > Güvenlik bölümünden sil ve şifreni değiştir.")
    return {"password": pw}


def app_del(p):
    u = own.check_email(p.get("username"))
    _, b = _box(u)
    _auth(u, b, p.get("password"))
    with own.change() as s:
        x = s["boxes"][u]
        x["apps"] = [a for a in x.get("apps", []) if a["id"] != p.get("id")]
    own.kick(u)
    return {}


# ---------------- yedek adres ----------------

def can_mail(s, u):
    d = s["domains"].get(u.partition("@")[2], {})
    return bool(s["active"] and d.get("active", True) and not d.get("pending"))


def recovery_send(p):
    """Yedek adrese 6 haneli doğrulama kodu yollar."""
    u, to = own.check_email(p.get("username")), str(p.get("address") or "").strip().lower()
    s, b = _box(u)
    _auth(u, b, p.get("password"))
    if len(to) > 254 or not own.EMAIL_RE.fullmatch(to):
        raise HelperError("Geçersiz e-posta adresi.")
    if to == u or any(a["address"] == to and u in a["goto"] for a in s["aliases"]):
        raise HelperError("Yedek adres bu kutunun kendisi olamaz; ona giremediğinde işe yaramaz.")
    if not can_mail(s, u):
        raise HelperError("Alan adının DNS kayıtları tamamlanmadan yedek adres doğrulanamaz.")
    if not rate(("rec", u), 5, 86400) or not rate("rec-all", 200, 86400):
        raise HelperError("Bugün çok fazla doğrulama kodu istendi. Yarın tekrar dene.")
    code = f"{secrets.randbelow(10 ** 6):06d}"
    with _LOCK:
        _PEND[("rec", u)] = (to, _sha(code), time.time() + CODE_TTL, 0)
    outside(u, to, "Yedek adres doğrulama kodu: " + code,
            f"{u} kutusu bu adresi yedek e-posta adresi olarak eklemek istiyor.\n\nDoğrulama kodu: {code}\n\n"
            "Kod 30 dakika geçerlidir. Bu isteği sen yapmadıysan iletiyi yok say; kod girilmeden hiçbir şey değişmez.",
            "dogrulama", "Yedek adres doğrulama kodu")
    return {}


def recovery_set(p):
    u = own.check_email(p.get("username"))
    _, b = _box(u)
    _auth(u, b, p.get("password"))
    with _LOCK:
        to, h, exp, n = _PEND.get(("rec", u), ("", "", 0, 0))
        if not to or exp < time.time() or n >= 5:
            _PEND.pop(("rec", u), None)
            raise HelperError("Kodun süresi dolmuş; yeni kod iste.")
        if not hmac.compare_digest(h, _sha(re.sub(r"\s", "", str(p.get("code") or "")))):
            _PEND[("rec", u)] = (to, h, exp, n + 1)
            raise HelperError("Kod yanlış.")
        _PEND.pop(("rec", u), None)
    _save(u, lambda x: x.update(recovery=to))
    _drop_tokens(u)
    notice(u, "Yedek e-posta adresi değişti", f"Şifreni unutursan sıfırlama bağlantısı artık {to} adresine gönderilecek. Bunu sen "
           "yapmadıysan şifreni hemen değiştir.", also=b.get("recovery"))
    return {"recovery": to}


def recovery_del(p):
    u = own.check_email(p.get("username"))
    _, b = _box(u)
    _auth(u, b, p.get("password"))
    old = _save(u, lambda x: x.pop("recovery", ""))
    _drop_tokens(u)
    if old:
        notice(u, "Yedek e-posta adresi kaldırıldı", "Şifreni unutursan artık kendin sıfırlayamazsın. Bunu sen yapmadıysan şifreni "
               "hemen değiştir.", also=old)
    return {}


def confirm_forward(p):
    """Yönlendirme, ele geçirilen kutudan sessizce posta sızdırmanın en yaygın yoludur: şifre ister ve haber verir."""
    u = own.check_email(p.get("username"))
    _, b = _box(u)
    _auth(u, b, p.get("password"))
    to = [str(x)[:254] for x in p.get("to") or []][:3]
    if not to or not all(own.EMAIL_RE.fullmatch(x) for x in to):
        raise HelperError("Yönlendirme adresi geçersiz.")
    notice(u, "Yönlendirme eklendi", "Gelen iletilerin artık şu adrese de gönderiliyor: " + ", ".join(to) + ". Bunu sen yapmadıysan "
           "Ayarlar > Yönlendirme bölümünden kapat ve şifreni değiştir.", "#settings/forward", also=b.get("recovery"))
    return {}


def nag_set(p):
    u = own.check_email(p.get("username"))
    _box(u)
    _save(u, lambda x: x.update(nag=p.get("on") is True))
    return {}


# ---------------- şifre sıfırlama ----------------

def _drop_tokens(u):
    with _LOCK:
        for k in [k for k, v in _RESET.items() if v[0] == u or v[2] < time.time()]:
            del _RESET[k]


def forgot(p):
    """Yanıt her durumda aynıdır: adresin ya da yedek adresin var olup olmadığı dışarıya sızmaz."""
    u = own.check_email(p.get("username"))
    threading.Thread(target=_forgot, args=(u,), daemon=True).start()
    return {}


def _forgot(u):
    try:
        s, b = _box(u)
        to = b.get("recovery")
        if not to or not can_mail(s, u) or not rate(("forgot", u), 3, 3600) or not rate("forgot-all", 200, 3600):
            return
        tok = secrets.token_urlsafe(32)
        _drop_tokens("")
        with _LOCK:
            _RESET[_sha(tok)] = (u, b.get("created", 0), time.time() + TOKEN_TTL)
        outside(u, to, f"{u} için şifre sıfırlama",
                f"{u} kutusu için şifre sıfırlama istendi. Yeni şifre belirlemek için 30 dakika içinde bu bağlantıyı aç:\n\n"
                f"https://{s['host']}/#reset/{tok}\n\nBunu sen istemediysen iletiyi yok say; şifren değişmez.", "sifirlama")
        print(f"sifre sifirlama baglantisi gonderildi: {u}", flush=True)
    except HelperError as e:
        print(f"sifre sifirlama gonderilemedi: {u}: {e}", flush=True)


def reset(p):
    own.check_pw(p.get("password"))  # zayıf şifre bağlantıyı harcamaz
    h = _sha(str(p.get("token") or ""))
    with _LOCK:
        u, created, exp = _RESET.pop(h, ("", 0, 0))
    if not u or exp < time.time() or _box(u)[1].get("created", 0) != created:
        raise HelperError("Bağlantının süresi dolmuş ya da kullanılmış; yeniden iste.")
    own.mailbox_edit({"username": u, "password": p["password"]})
    with _LOCK:  # eski şifreyi bilen birinin doldurduğu deneme sınırı sahibini dışarıda bırakmasın
        for k in ("code", "pw"):
            _RATE.pop((k, u), None)
    b = _box(u)[1]
    notice(u, "Şifren sıfırlandı", "Kutunun şifresi yedek adrese gönderilen bağlantıyla değiştirildi. Bunu sen yapmadıysan yedek "
           "adresinin güvenliğini de kontrol et.", also=b.get("recovery"))
    return {"username": u, "key": b.get("web", "") if b.get("totp") else ""}


def password(p):
    r = own.webmail_password(p)
    b = _box(r["username"])[1]
    notice(r["username"], "Şifren değişti", "Kutunun şifresi değiştirildi; öbür cihazlardaki oturumlar kapandı"
           + (" ve uygulama şifreleri silindi" if b.get("totp") else "") + ". Bunu sen yapmadıysan yöneticine haber ver.", also=b.get("recovery"))
    return {**r, "key": b.get("web", "") if b.get("totp") else ""}


# ---------------- ileti gönderme ----------------

FOOT = "\n\n--\nBu ileti posta sistemi tarafından otomatik gönderildi. Senden asla şifreni yanıt olarak yazman istenmez.\n"


def _message(u, to, subject, body, name=""):
    d = u.partition("@")[2]
    m = EmailMessage(policy=SMTP.clone(max_line_length=900))
    m["From"] = formataddr((name or "Webmail Sistem", f"no-reply@{d}"))
    m["To"] = to
    m["Subject"] = subject
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=d)
    m["Auto-Submitted"] = "auto-generated"
    m["X-Auto-Response-Suppress"] = "All"
    m.set_content(body + FOOT, cte="base64")
    return m


def dkim_sign(raw, domain, key):
    """relaxed/relaxed, rsa-sha256. Sistem iletileri Rspamd'den geçmediği için burada imzalanır."""
    head, _, body = raw.partition(b"\r\n\r\n")
    lines = [re.sub(rb"[ \t]+", b" ", x).rstrip(b" ") for x in body.split(b"\r\n")]
    while lines and not lines[-1]:
        lines.pop()
    canon = b"".join(x + b"\r\n" for x in lines)
    fields = {}
    for x in re.sub(rb"\r\n[ \t]+", b" ", head).split(b"\r\n"):
        k, _, v = x.partition(b":")
        fields[k.lower()] = re.sub(rb"[ \t]+", b" ", v).strip()
    names = [n for n in (b"from", b"to", b"subject", b"date", b"message-id", b"auto-submitted", b"mime-version", b"content-type") if n in fields]
    val = (f"v=1; a=rsa-sha256; c=relaxed/relaxed; d={domain}; s={own.SELECTOR}; t={int(time.time())}; "
           f"h={b':'.join(names).decode()}; bh={base64.b64encode(hashlib.sha256(canon).digest()).decode()}; b=")
    data = b"".join(n + b":" + fields[n] + b"\r\n" for n in names) + b"dkim-signature:" + val.encode()
    # başlıklar düz ASCII'dir (EmailMessage kodlar), run() metinle çalışır
    out = own.must(["openssl", "dgst", "-sha256", "-sign", str(key), "-hex"], "DKIM imzasi atilamadi", input=data.decode("ascii"))
    sig = base64.b64encode(bytes.fromhex(out.split("=")[-1].strip())).decode()
    return b"DKIM-Signature: " + val.encode() + sig.encode() + b"\r\n" + raw


def _send_cmd(u, to):
    """Teslim edilemeyen ileti (içinde kod olabilir) no-reply@ ya da tüm adresleri toplayan kutunun sahibine düşmesin:
    geri dönüş bildirimi istenmez, uzak sunucu yine de geri çevirirse yalnızca kutunun kendisine gelir."""
    return ["/usr/sbin/sendmail", "-i", "-N", "never", "-f", u, "--", to]


def inject(env, to, raw):
    """Hazır iletiyi, From alanındaki alan adının anahtarıyla imzalayıp yerel posta sunucusuna verir. env: zarf göndereni."""
    d = email.utils.parseaddr(email.message_from_bytes(raw)["From"])[1].rpartition("@")[2]
    key = own.DKIM_DIR / f"{d}.{own.SELECTOR}.key"
    if key.exists():
        raw = dkim_sign(raw, d, key)
    if not own.LIVE:
        (own.ROOT / "giden.eml").write_bytes(raw)
        return
    for x in to:
        rc, out = run(_send_cmd(env, x), input=raw.decode("ascii").replace("\r\n", "\n"), timeout=30)
        if rc:
            print(f"sistem iletisi verilemedi: {out[-300:]}", flush=True)
            raise HelperError("Doğrulama iletisi gönderilemedi, biraz sonra tekrar dene.")


def outside(u, to, subject, body, kind="guvenlik", log=""):
    """Kutu sahibine başka bir adresten ileti: Ayarlar > Bildirimler'de seçilen gönderenle, o yoksa ya da gönderemezse kutunun
    kendi alan adından. log: kayda yazılacak konu (kod içeren konu yazılmaz)."""
    import hp_notify as N
    cfg, log = N.load_conf(), f"{log or subject} ({u})" if u not in (log or subject) else log or subject
    frm = N.sender(cfg, "security")
    if frm["mode"] != "domain":
        try:
            mid = N.deliver(frm, [to], subject, body + FOOT, auto=True)
            N._record(kind, log, True, "", "security", [to], frm["addr"], mid)
            return
        except HelperError as e:
            N._record(kind, log, False, f"{e}. Kutunun kendi alan adından gönderilecek.", "security", [to], frm["addr"])
    m = _message(u, to, subject, body, frm["name"])
    addr = "no-reply@" + u.partition("@")[2]
    try:
        inject(u, [to], m.as_bytes())
    except HelperError as e:
        N._record(kind, log, False, str(e), "security", [to], addr)
        raise
    N._record(kind, log, True, "", "security", [to], addr, m["Message-ID"])


def notice(u, subject, body, link="#settings/security", also=""):
    """Sistem bildirimi: doğrudan gelen kutusuna yazılır; süzgeç, yönlendirme ve kota onu durduramaz."""
    import hp_notify as N
    text = f"Merhaba,\n\n{body}\n\nhttps://{own.hostname()}/{link}"
    m, err = _message(u, u, subject, text), ""
    raw = m.as_bytes().decode("ascii")
    if own.LIVE:
        rc, out = run(["doveadm", "-o", "plugin/quota=", "save", "-u", u, "-m", "INBOX"], input=raw, timeout=30)
        if rc:
            err = out[-300:]
            print(f"bildirim yazilamadi: {u}: {err}", flush=True)
    else:
        with (own.ROOT / "bildirim.txt").open("a") as f:
            f.write(f"{u}|{subject}\n")
    N._record("kutu", subject, not err, err, "box", [u], "no-reply@" + u.partition("@")[2])
    if also:
        try:
            if can_mail(own.load(), u):
                outside(u, also, f"{subject} ({u})", f"{u} kutusu için güvenlik bildirimi:\n\n{body}")
        except HelperError:
            pass


# ---------------- düzenli bildirimler ----------------

def level(pct, levels):
    return max([x for x in levels if pct >= x] or [0])


def _owner(kind, box, subject, body):
    """Kutunun bağlı olduğu hizmetin sahibine, panelde yazan e-posta adresine."""
    import hp_notify as N
    to = [x for x in N.owner_emails("maildomain", box.partition("@")[2]) if x.lower() != box]
    N.send_to(kind, to, subject, body, footer="Bu e-posta barındırma panelinizin posta kutusu uyarısıdır.")


def _tr(n):
    return f"{n:,}".replace(",", ".")


def watch(quotas=None, now=None):
    """5 dakikada bir: gönderim sınırı ve doluluk eşikleri, eksik güvenlik ayarı hatırlatması. Her eşik bir kez bildirilir."""
    now = now or time.time()
    s = own.load()
    if not s["active"]:
        return
    try:
        st = json.loads(NOTICES.read_text())
    except (OSError, ValueError):
        st = {}
    old, day = json.dumps(st, sort_keys=True), time.strftime("%Y-%m-%d", time.localtime(now))
    live = {a: b for a, b in s["boxes"].items() if b.get("active", True)}
    st = {a: v for a, v in st.items() if a in live and v.get("c") == live[a].get("created", 0)}
    for a, b in live.items():
        st.setdefault(a, {"c": b.get("created", 0), "since": int(now)})
    for r in own.usage(s)["boxes"]:
        x = st.get(r["box"])
        if x is None or not r["limit"]:
            continue
        seen = x.get("sent") or ["", 0]
        lv, last = level(r["pct"], SENT_LEVELS), seen[1] if seen[0] == day else 0
        if lv > last:
            x["sent"] = [day, lv]
            notice(r["box"], "Günlük gönderim sınırına ulaştın" if lv == 100 else f"Günlük gönderim sınırının %{r['pct']} kadarını kullandın",
                   f"Bugün {_tr(r['today'])} alıcıya gönderim yaptın, günlük sınırın {_tr(r['limit'])} alıcı. "
                   + ("Gece yarısına kadar yeni iletiler reddedilecek." if lv == 100 else "Sınıra ulaşınca yeni iletiler gece yarısına kadar reddedilir.")
                   + " Bu kadar ileti göndermediysen şifreni hemen değiştir.", "#settings/account")
            if lv == 100:
                _owner("maillimit", r["box"], f"{r['box']} günlük gönderim sınırına ulaştı", f"{r['box']} bugün {_tr(r['today'])} alıcıya ileti gönderdi, günlük sınır {_tr(r['limit'])} alıcı. "
                       "Yeni iletiler gece yarısına kadar reddedilir; gelen iletiler etkilenmez.\n\nBu kadar ileti gönderilmediyse kutunun şifresi çalınmış olabilir: panelden şifreyi değiştirin.")
        if r["blocked"] and lv < 100 and x.get("blocked") != day:
            x["blocked"] = day
            notice(r["box"], "Bazı iletilerin gönderim sınırına takıldı",
                   "Saatlik ya da günlük gönderim sınırını aşan iletilerin gönderilmedi. Biraz bekleyip yeniden gönder.", "")
    if quotas is None and now - _QUOTA_AT[0] >= 1800:
        _QUOTA_AT[0] = now
        quotas = {a: v[0] for a, v in own._quota_all().items()}
    for a, used in (quotas or {}).items():
        total = (live.get(a, {}).get("quota_mb") or 0) * own.MB
        if a not in st or not total:
            continue
        pct, x = 100 * used / total, st[a]
        lv, last = level(pct, QUOTA_LEVELS), x.get("quota", 0)
        if lv > last:
            x["quota"] = lv
            notice(a, "Posta kutun doldu" if lv == 100 else f"Posta kutunun %{int(pct)} kadarı doldu",
                   f"{used / own.MB:.0f} MB / {total / own.MB:.0f} MB kullanılıyor. "
                   + ("Yeni iletiler artık kabul edilmiyor. " if lv == 100 else "Kutu tamamen dolunca yeni ileti alamazsın. ")
                   + "Büyük iletileri silip çöp kutusunu boşaltarak yer açabilir ya da yöneticinden kotanı artırmasını isteyebilirsin.", "")
            if lv in (90, 100):
                _owner("mailbox", a, f"{a} posta kutusu doldu" if lv == 100 else f"{a} posta kutusunun %{int(pct)} kadarı doldu", f"{a}: {used / own.MB:.0f} MB / {total / own.MB:.0f} MB kullanılıyor. "
                       + ("Kutuya yeni ileti gelmiyor; gönderenlere \"kutu dolu\" yanıtı dönüyor." if lv == 100 else "Kutu tamamen dolunca yeni ileti alamaz.")
                       + "\n\nBüyük iletileri silip çöp kutusunu boşaltarak yer açabilir ya da panelden kutunun kotasını artırabilirsiniz.")
        elif lv < last and pct < last - 3:  # eşiğin çevresinde gidip gelince yeniden bildirme
            x["quota"] = lv
    for a, b in live.items():
        x, miss = st[a], [t for k, t in (("totp", "iki adımlı doğrulama"), ("recovery", "yedek e-posta adresi")) if not b.get(k)]
        last = x.get("nag", 0)
        if not miss or b.get("nag") is False or now - max(x["since"], b.get("created", 0)) < NAG_FIRST or now - last < NAG_EVERY \
                or not (own._last_login(a) or not own.LIVE):
            continue
        x["nag"] = int(now)
        notice(a, "Hesabını daha güvenli hale getir", "Kutunda şu güvenlik ayarları eksik: " + " ve ".join(miss) + ".\n\n"
               + ("İki adımlı doğrulama, şifren çalınsa bile kutuna girilmesini engeller. " if not b.get("totp") else "")
               + ("Yedek adres, şifreni unuttuğunda yenisini kendin belirlemeni sağlar. " if not b.get("recovery") else "")
               + "Bir iki dakikada Ayarlar > Güvenlik bölümünden tamamlayabilirsin; bu hatırlatmayı da oradan kapatabilirsin.")
    if json.dumps(st, sort_keys=True) != old:
        atomic(NOTICES, json.dumps(st), 0o600)


own.WEBMAIL_ACTIONS.update({
    "webmail_password": password, "webmail_open": web_open, "webmail_2fa_begin": twofa_begin, "webmail_2fa_on": twofa_on,
    "webmail_2fa_off": twofa_off, "webmail_codes": new_codes, "webmail_app_add": app_add, "webmail_app_del": app_del,
    "webmail_rec_send": recovery_send, "webmail_rec_set": recovery_set, "webmail_rec_del": recovery_del, "webmail_forward": confirm_forward, "webmail_nag": nag_set,
    "webmail_forgot": forgot, "webmail_reset": reset})
