import hashlib
import json
import re
import secrets
import sys
import threading
import time

import pyotp
from fastapi import APIRouter, Form, Request
from fastapi.responses import PlainTextResponse, RedirectResponse

from fastapi.responses import HTMLResponse

import accounts as A
import seckeys
from core import (
    COOKIE, PANEL_DOMAIN, DUMMY, audit, call, current, end_session, ip_of, need, open_session, ph, portal_url, q, redirect, render,
    set_cookie, token_hash, _safe_next,
)

router = APIRouter()
MAX_FAILS = 5
WINDOW = 900


def locked(key):
    row = q("SELECT n, first FROM login_fail WHERE key = ?", (key,), one=True)
    if not row:
        return False
    if time.time() - row["first"] >= WINDOW:
        q("DELETE FROM login_fail WHERE key = ?", (key,))
        return False
    return row["n"] >= MAX_FAILS


def fail(key):
    now = int(time.time())
    q("DELETE FROM login_fail WHERE first < ?", (now - WINDOW,))
    q("INSERT INTO login_fail(key, n, first) VALUES(?, 1, ?) "
      "ON CONFLICT(key) DO UPDATE SET n = n + 1", (key, now))


def confirm_password(request, u, password):
    """Açık kalmış bir oturumla hesap ele geçirilemesin diye şifre tekrar istenir. Hata metni döner."""
    key = f"p:{u['admin_id']}"
    if locked(key):
        return "Çok fazla hatalı deneme. 15 dakika sonra tekrar dene."
    me = q("SELECT pw_hash FROM admins WHERE id = ?", (u["admin_id"],), one=True)
    try:
        ph.verify(me["pw_hash"], password)
    except Exception:  # noqa: BLE001
        fail(key)
        audit(u["username"], request, "sifre_onayi:HATA", "mevcut sifre yanlis")
        return "Mevcut şifre yanlış"
    q("DELETE FROM login_fail WHERE key = ?", (key,))
    return ""


def totp_counter(secret, code):
    """Kodu doğrula ve kullanılan zaman sayacını döndür (tekrar kullanımı engellemek için)."""
    code = (code or "").strip().replace(" ", "")
    if not code.isdigit() or len(code) != 6:
        return None
    t = pyotp.TOTP(secret)
    now = time.time()
    for off in (0, -1, 1):
        at = now + off * 30
        if secrets.compare_digest(t.at(at), code):
            return int(at // t.interval)
    return None


RECOVERY_RE = re.compile(r"[a-z0-9]{4}-?[a-z0-9]{4}")


def recovery_hash(code):
    return hashlib.sha256(code.replace("-", "").strip().lower().encode()).hexdigest()


def use_recovery(row, code):
    """Kurtarma kodu geçerliyse tüketir (tek kullanımlık)."""
    code = (code or "").strip().lower().replace(" ", "")
    if not RECOVERY_RE.fullmatch(code) or not row["recovery"]:
        return False
    codes = json.loads(row["recovery"])
    h = recovery_hash(code)
    if h not in codes:
        return False
    codes.remove(h)
    # yalnızca okunduğu haliyle duruyorsa: aynı kod aynı anda iki istekte kullanılamaz
    return bool(q("UPDATE admins SET recovery = ? WHERE id = ? AND recovery = ? RETURNING id",
                  (json.dumps(codes), row["id"], row["recovery"])))


def known_ip(username, ip):
    """Bu kullanıcı bu adresten son 30 günde başarıyla girmiş mi?"""
    return bool(q("SELECT 1 FROM audit WHERE admin = ? AND ip = ? AND ts > ? AND action IN "
                  "('login', 'login:anahtar', 'login:kurtarma-kodu') LIMIT 1",
                  (username, ip, int(time.time()) - 30 * 86400), one=True))


@router.get("/login")
def login_page(request: Request):
    if current(request):
        return redirect("/")
    return render(request, "login.html", next=_safe_next(request.query_params.get("next", "/")),
                  keys=seckeys.available(), reset=can_reset())


_mail_ok = [0.0, False]


def can_reset():
    """Şifre sıfırlama iletisi gönderilebiliyor mu (gönderen ayarlı mı); 60 sn önbellekli."""
    if time.time() - _mail_ok[0] > 60:
        try:
            _mail_ok[1] = bool(call("account_mail", check=True)["ready"])
        except (RuntimeError, OSError, KeyError):
            _mail_ok[1] = False
        _mail_ok[0] = time.time()
    return _mail_ok[1]


def _send_reset(accs):
    for a in accs:
        tok = A.reset_create(a)
        if not tok:
            continue
        try:
            call("account_mail", _timeout=90, to=a["email"], user=a["username"], url=f"https://{PANEL_DOMAIN}/login/reset#{tok}")
        except (RuntimeError, OSError) as e:
            print(f"sifre sifirlama iletisi gonderilemedi: {a['username']}: {e}", file=sys.stderr, flush=True)


@router.get("/login/forgot")
def forgot_page(request: Request):
    return render(request, "login_reset.html", step="iste" if can_reset() else "kapali")


@router.post("/login/forgot")
def forgot(request: Request, who: str = Form("")):
    """Hesap var mı yok mu belli olmasın: yanıt ve süresi her durumda aynıdır, ileti arkada gönderilir."""
    ip = ip_of(request)
    key = "f:" + ip
    if locked(key):
        return render(request, "login_reset.html", _status=429, step="iste", err="Çok fazla istek. 15 dakika sonra tekrar dene.")
    fail(key)
    if can_reset():
        accs = A.reset_find(who)
        audit(accs[0]["username"] if accs else "", request, "sifre_sifirlama_istegi", "" if accs else who.strip()[:64])
        if accs:
            threading.Thread(target=_send_reset, args=(accs,), daemon=True).start()
    return render(request, "login_reset.html", step="gonderildi")


@router.get("/login/reset")
def reset_page(request: Request):
    return render(request, "login_reset.html", step="yeni")


@router.post("/login/reset")
def reset_do(request: Request, token: str = Form(""), new: str = Form(""), new2: str = Form("")):
    """Anahtar adres çubuğunun # kısmından gelir; sunucu kayıtlarına hiç yazılmaz."""
    key = "r:" + ip_of(request)
    if locked(key):
        return render(request, "login_reset.html", _status=429, step="yeni", err="Çok fazla hatalı deneme. 15 dakika sonra tekrar dene.")
    if new != new2:
        return render(request, "login_reset.html", _status=400, step="yeni", token=token[:100], err="Yeni şifreler eşleşmiyor")
    try:
        acc = A.reset_use(token, new)
    except A.AccountError as e:
        if A.strong(new):
            fail(key)
        return render(request, "login_reset.html", _status=400, step="yeni", token=token[:100], err=str(e))
    name = "u:" + acc["username"].lower()
    q("DELETE FROM login_fail WHERE key IN (?, ?)", (name, name + "|" + ip_of(request)))
    audit(acc["username"], request, "sifre_sifirlandi")
    return redirect("/login", ok="Şifren değişti. Yeni şifrenle girebilirsin.")


@router.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form(""),
          otp: str = Form(""), next: str = Form("/")):
    ip = ip_of(request)
    uname = username.strip()[:64]
    # Hesap kilidi, daha önce girdiğin adresten bağımsız sayılır: başkası yanlış şifre deneyerek seni kilitleyemez
    ku, ki = "u:" + uname.lower() + ("|" + ip if known_ip(uname, ip) else ""), "i:" + ip
    if locked(ku) or locked(ki):
        print(f"hostpanel login locked ip={ip} user={uname!r}", file=sys.stderr, flush=True)
        return render(request, "login.html", _status=429, next=next,
                      err="Çok fazla hatalı deneme. 15 dakika sonra tekrar dene.")
    row = q("SELECT * FROM admins WHERE username = ?", (uname,), one=True)
    if row is None and uname != uname.lower():   # telefon klavyesi ilk harfi büyütür; müşteri adları hep küçük harftir
        row = q("SELECT * FROM admins WHERE username = ? AND role IN ('customer','reseller')", (uname.lower(),), one=True)
    ok = False
    try:
        ph.verify(row["pw_hash"] if row else DUMMY, password)
        ok = row is not None
    except Exception:
        ok = False
    counter = None
    used_recovery = key_step = False
    if ok and row["suspended"]:
        audit(uname, request, "login:askida")
        return render(request, "login.html", _status=403, next=next,
                      err="Hesabın askıya alınmış. Hizmet sağlayıcınla iletişime geç.")
    if ok and (row["role"] or "admin") != "admin" and not row["totp_on"]:
        # müşteri/bayi 2FA'yı açmadıysa yalnızca şifre (yönetici için 2FA her zaman zorunlu)
        counter = row["totp_last"] or 0
    elif ok and not otp.strip() and (row["role"] or "admin") == "admin" and not row["key_required"] \
            and seckeys.available() and seckeys.usable(row["id"]):
        # kod boş bırakıldı: 2FA kodu yerine kayıtlı güvenlik anahtarı istenir
        counter, key_step = row["totp_last"] or 0, True
    elif ok:
        counter = totp_counter(row["totp_secret"], otp)
        ok = counter is not None and counter > (row["totp_last"] or 0)
        if not ok and use_recovery(row, otp):
            ok, used_recovery, counter = True, True, row["totp_last"] or 0
        # yönetici "her girişte anahtar iste" dediyse kod da anahtar da gerekir. Panelin adresi değiştiyse
        # (o adreste çalışan anahtar yoksa) kilitlenmemek için şifre + 2FA yeter.
        key_step = ok and bool(row["key_required"]) and bool(seckeys.usable(row["id"]))
        if ok and not used_recovery:
            # kod tek kullanımlık: aynı anda gelen ikinci istek reddedilir
            ok = bool(q("UPDATE admins SET totp_last = ? WHERE id = ? AND COALESCE(totp_last, 0) < ? RETURNING id",
                        (counter, row["id"], counter)))
            key_step = key_step and ok
    if not ok:
        fail(ku)
        fail(ki)
        audit(uname, request, "login:HATA")
        print(f"hostpanel login failed ip={ip} user={uname!r}", file=sys.stderr, flush=True)
        return render(request, "login.html", _status=401, next=next, reset=can_reset(), err="Giriş bilgileri hatalı.")
    if ph.check_needs_rehash(row["pw_hash"]):
        q("UPDATE admins SET pw_hash = ? WHERE id = ?", (ph.hash(password), row["id"]))
    if key_step:
        tok = seckeys.pending_new(row["id"], "login", {"next": _safe_next(next)})
        resp = redirect("/login/key")
        resp.set_cookie(seckeys.COOKIE, tok, max_age=seckeys.PENDING_TTL, httponly=True, secure=True,
                        samesite="strict", path="/login")
        return resp
    return finish_login(request, row, "login:kurtarma-kodu" if used_recovery else "login", "", _safe_next(next))


def finish_login(request, row, action, detail, dest):
    """Bütün adımlar geçildi: hatalı deneme sayacını sıfırla, oturumu aç, bildir."""
    ip = ip_of(request)
    name = "u:" + row["username"].lower()
    q("DELETE FROM login_fail WHERE key IN (?, ?, ?)", (name, name + "|" + ip, "i:" + ip))
    if row["moved_to"]:
        return moved(request, row)
    tok = open_session(request, row)
    audit(row["username"], request, action, detail)
    try:
        call("notify_event", kind="login", user=row["username"], ip=ip,
             ua=request.headers.get("user-agent", "")[:200])
    except (RuntimeError, OSError):
        pass
    if (row["role"] or "admin") == "admin":
        try:
            call("fw_trust", ip=ip)   # güvenlik duvarı yöneticinin adresini engellemesin
        except (RuntimeError, OSError):
            pass
    return set_cookie(redirect(dest), tok)


def moved(request, row):
    """Hesap başka panele taşınmış: kimlik doğrulandıktan sonra oturum açılmaz, yeni adres gösterilir."""
    audit(row["username"], request, "login:tasindi", row["moved_to"])
    return render(request, "login.html", next="/", moved=row["moved_to"])


# ---------------- tek tıkla giriş (müşteri sayfasından / bayiden) ----------------

_HOP = """<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="0;url={dest}"><title>Hostpanel</title>
<link rel="stylesheet" href="/static/style.css"></head>
<body class="hop"><p>Panele yönlendiriliyorsun… <a href="{dest}">Devam</a></p></body></html>"""


def hop(tok, dest="/"):
    """Başka bir siteden gelen gezintide SameSite=Strict çerez ilk yönlendirmede gönderilmez; çerezi
    yazıp kendi sayfamızdan (aynı site) panele geçiyoruz."""
    return set_cookie(HTMLResponse(_HOP.format(dest=dest)), tok)


@router.get("/sso/{token}")
def sso(request: Request, token: str):
    import accounts
    acc, by = accounts.sso_take(token)
    if not acc:
        audit("", request, "sso:HATA")
        return render(request, "login.html", _status=403, next="/",
                      err="Giriş bağlantısı geçersiz veya süresi dolmuş. Müşteri sayfandan tekrar dene.")
    if acc["moved_to"]:
        return moved(request, acc)
    tok = open_session(request, acc)
    audit(acc["username"], request, "login:sso", f"bağlantıyı oluşturan: {by}")
    return hop(tok)


@router.post("/impersonate/return")
def impersonate_return(request: Request, csrf: str = Form("")):
    """Müşteri olarak girmiş yönetici/bayi kendi oturumuna döner."""
    u = need(request, csrf)
    back_tok = request.cookies.get("hp_return", "")
    end_session(u["token_hash"], "kendi hesabına döndü")
    audit(u["impersonator"] or u["username"], request, "impersonate_return", u["username"])
    resp = redirect("/customers")
    resp.delete_cookie("hp_return", path="/")
    if back_tok:
        return set_cookie(resp, back_tok)
    resp.delete_cookie(COOKIE, path="/")
    return resp


@router.post("/logout")
def logout(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    end_session(u["token_hash"], "çıkış yaptı")
    if u["impersonator"] and request.cookies.get("hp_return"):   # müşteri olarak bakan yöneticinin kendi oturumu da kapanır
        end_session(token_hash(request.cookies["hp_return"]), "çıkış yaptı")
    audit(u["username"], request, "logout")
    # müşteri, hizmeti aldığı sayfaya (müşteri paneline) geri döner
    back = portal_url() if u["role"] == "customer" and not u["impersonator"] else ""
    resp = RedirectResponse(back, status_code=303) if back else redirect("/login")
    resp.delete_cookie(COOKIE, path="/")
    resp.delete_cookie("hp_return", path="/")
    return resp


@router.get("/auth/check")
def auth_check(request: Request):
    """nginx auth_request için: geçerli panel oturumu var mı?"""
    if current(request):
        return PlainTextResponse("ok")
    return PlainTextResponse("unauthorized", status_code=401)
