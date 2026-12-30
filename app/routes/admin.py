import io
import time

import pyotp
import qrcode
import qrcode.image.svg
from fastapi import APIRouter, Form, Request
from markupsafe import Markup

import accounts as A
import seckeys
from core import act, audit, call, need, ph, put_secret, q, redirect, render
from routes.auth import confirm_password, fail, locked, recovery_hash, totp_counter, use_recovery

router = APIRouter()
ISSUER = "Hostpanel"


def qr_svg(uri):
    img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage, box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode()
    svg = svg[svg.find("<svg"):]
    return Markup(svg)


def strong(pw):
    return len(pw) >= 12 and any(c.isdigit() for c in pw) and any(c.isalpha() for c in pw)


@router.get("/security")
def security_page(request: Request, page: int = 1, f: str = "", fail_only: str = ""):
    u = need(request)
    per = 50
    page = min(max(1, page), 1_000_000)
    where, args = [], []
    if f:
        where.append("(admin LIKE ? OR ip LIKE ? OR action LIKE ? OR detail LIKE ?)")
        args += [f"%{f}%"] * 4
    if fail_only == "1":
        where.append("action LIKE '%:HATA'")
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = q(f"SELECT COUNT(*) AS n FROM audit {w}", args, one=True)["n"]
    rows = q(f"SELECT * FROM audit {w} ORDER BY id DESC LIMIT ? OFFSET ?",
             args + [per, (page - 1) * per])
    sessions = q("SELECT s.token_hash, s.ip, s.ua, s.created, s.last_seen, s.expires, a.username "
                 "FROM sessions s JOIN admins a ON a.id = s.admin_id "
                 "WHERE s.expires > ? ORDER BY s.last_seen DESC", (int(time.time()),))
    try:
        sec = call("security_status")
    except (RuntimeError, OSError):
        sec = {"fail2ban": None, "ufw": None}
    try:
        adv = call("advisor_scan")
    except (RuntimeError, OSError):
        adv = None
    top = q("SELECT ip, COUNT(*) AS n, MAX(ts) AS last FROM audit WHERE action='login:HATA' "
            "AND ts > ? GROUP BY ip ORDER BY n DESC LIMIT 10", (int(time.time()) - 7 * 86400,))
    return render(request, "security.html", u, rows=rows, total=total, page=page, per=per,
                  f=f, fail_only=fail_only, sessions=sessions, me=u["token_hash"], sec=sec,
                  top=top, adv=adv)


@router.post("/security/scan")
def security_scan(request: Request, csrf: str = Form("")):
    need(request, csrf)
    try:
        call("advisor_scan", force=True)
    except RuntimeError as e:
        return redirect("/security", err=str(e))
    return redirect("/security", ok="Güvenlik taraması yenilendi")


@router.post("/security/sessions/revoke")
def revoke(request: Request, csrf: str = Form(""), token: str = Form("")):
    u = need(request, csrf)
    if token == "others":
        q("DELETE FROM sessions WHERE token_hash != ?", (u["token_hash"],))
        audit(u["username"], request, "sessions_revoke", "diger tum oturumlar")
        return redirect("/security", ok="Diğer tüm oturumlar kapatıldı")
    q("DELETE FROM sessions WHERE token_hash = ? AND token_hash != ?", (token, u["token_hash"]))
    audit(u["username"], request, "session_revoke", token[:12])
    return redirect("/security", ok="Oturum kapatıldı")


@router.post("/security/unban")
def unban(request: Request, csrf: str = Form(""), jail: str = Form(""), ip: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "fail2ban_unban", f"{jail} {ip}", f"{ip} engeli kaldırıldı",
               "/security", jail=jail, ip=ip)


# ---------------- hesabım ----------------

@router.get("/account")
def account(request: Request):
    u = need(request)
    me = q("SELECT * FROM admins WHERE id = ?", (u["admin_id"],), one=True)
    pending = None
    if me["pending_totp"]:
        uri = pyotp.TOTP(me["pending_totp"]).provisioning_uri(name=me["username"], issuer_name=ISSUER)
        pending = {"secret": me["pending_totp"], "qr": qr_svg(uri)}
    import json
    left = len(json.loads(me["recovery"])) if me["recovery"] else None
    return render(request, "account.html", u, me=me, pending=pending, recovery_left=left,
                  keys_on=seckeys.available(), keys=seckeys.listing(u["admin_id"]), key_rp=seckeys.rp_id(),
                  keys_ok=len(seckeys.usable(u["admin_id"])),
                  can_require=seckeys.can_require(len(seckeys.usable(u["admin_id"])), me["recovery"]))


@router.post("/account/theme")
def set_theme(request: Request, csrf: str = Form(""), theme: str = Form("auto")):
    u = need(request, csrf)
    from core import THEMES
    if theme not in {t[0] for t in THEMES}:
        return redirect("/account", err="Geçersiz tema")
    q("UPDATE admins SET theme = ? WHERE id = ?", (theme, u["admin_id"]))
    return redirect("/account", ok="Tema değiştirildi.")


@router.post("/account/password")
def change_password(request: Request, csrf: str = Form(""), current: str = Form(""),
                    new: str = Form(""), new2: str = Form("")):
    u = need(request, csrf)
    me = q("SELECT * FROM admins WHERE id = ?", (u["admin_id"],), one=True)
    err = confirm_password(request, u, current)
    if err:
        return redirect("/account", err=err)
    if new != new2:
        return redirect("/account", err="Yeni şifreler eşleşmiyor")
    if not strong(new):
        return redirect("/account", err="Şifre en az 12 karakter olmalı, harf ve rakam içermeli")
    q("UPDATE admins SET pw_hash = ? WHERE id = ?", (ph.hash(new), me["id"]))
    q("DELETE FROM sessions WHERE admin_id = ? AND token_hash != ?", (me["id"], u["token_hash"]))
    audit(u["username"], request, "password_change")
    return redirect("/account", ok="Şifre değiştirildi, diğer oturumlar kapatıldı")


@router.post("/account/2fa/start")
def totp_start(request: Request, csrf: str = Form(""), current: str = Form("")):
    u = need(request, csrf)
    err = confirm_password(request, u, current)
    if err:
        return redirect("/account", err=err)
    q("UPDATE admins SET pending_totp = ? WHERE id = ?", (pyotp.random_base32(), u["admin_id"]))
    return redirect("/account")


@router.post("/account/2fa/cancel")
def totp_cancel(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    q("UPDATE admins SET pending_totp = NULL WHERE id = ?", (u["admin_id"],))
    return redirect("/account")


@router.post("/account/2fa/off")
def totp_disable(request: Request, csrf: str = Form(""), current: str = Form(""), otp: str = Form("")):
    """Müşteri ve bayi 2FA'yı kapatabilir; şifre ve uygulamadaki kod (ya da kurtarma kodu) birlikte istenir."""
    u = need(request, csrf)
    if (u["role"] or "admin") == "admin":
        return redirect("/account", err="Yönetici hesabında 2FA zorunludur")
    err = confirm_password(request, u, current)
    if err:
        return redirect("/account", err=err)
    me = q("SELECT * FROM admins WHERE id = ?", (u["admin_id"],), one=True)
    key, counter = f"o:{u['admin_id']}", totp_counter(me["totp_secret"], otp)
    if locked(key):
        return redirect("/account", err="Çok fazla hatalı deneme. 15 dakika sonra tekrar dene.")
    if not (counter is not None and counter > (me["totp_last"] or 0)) and not use_recovery(me, otp):
        fail(key)
        audit(u["username"], request, "totp_off:HATA")
        return redirect("/account", err="2FA kodu doğrulanamadı. Uygulamadaki güncel kodu ya da bir kurtarma kodunu gir.")
    A.totp_off(me["id"])
    audit(u["username"], request, "totp_off")
    return redirect("/account", ok="2FA kapatıldı. Girişte artık yalnızca şifre istenir.")


@router.post("/account/2fa/confirm")
def totp_confirm(request: Request, csrf: str = Form(""), otp: str = Form("")):
    u = need(request, csrf)
    me = q("SELECT * FROM admins WHERE id = ?", (u["admin_id"],), one=True)
    if not me["pending_totp"]:
        return redirect("/account")
    counter = totp_counter(me["pending_totp"], otp)
    if counter is None:
        return redirect("/account", err="Kod doğrulanamadı. Uygulamadaki güncel kodu gir.")
    q("UPDATE admins SET totp_secret = pending_totp, pending_totp = NULL, totp_last = ?, totp_on = 1 "
      "WHERE id = ?", (counter, me["id"]))
    audit(u["username"], request, "totp_reset")
    return redirect("/account", ok="Yeni 2FA anahtarı etkin. Eski anahtar artık çalışmaz.")


@router.post("/account/recovery")
def recovery_codes(request: Request, csrf: str = Form(""), current: str = Form("")):
    u = need(request, csrf)
    err = confirm_password(request, u, current)
    if err:
        return redirect("/account", err=err)
    import json
    import secrets
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    codes = ["".join(secrets.choice(alphabet) for _ in range(4)) + "-" +
             "".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(10)]
    q("UPDATE admins SET recovery = ? WHERE id = ?",
      (json.dumps([recovery_hash(c) for c in codes]), u["admin_id"]))
    audit(u["username"], request, "recovery_codes", "10 yeni kod")
    sid = put_secret(u, {"title": "2FA kurtarma kodları", "codes": codes,
                         "items": [("Kullanım", "Telefonun yanında değilken 2FA kodu yerine bir kod gir; her kod bir kez çalışır.")]})
    return redirect("/account", ok="Yeni kurtarma kodları oluşturuldu; eski kodlar geçersiz.", secret=sid)


# ---------------- yöneticiler ----------------

@router.get("/admins")
def admins_page(request: Request):
    u = need(request)
    rows = q("SELECT id, username, created, last_login, key_required, "
             "(SELECT COUNT(*) FROM admin_keys k WHERE k.admin_id = admins.id) AS keys FROM admins WHERE COALESCE(role,'admin') = 'admin' ORDER BY id")
    return render(request, "admins.html", u, rows=rows, me_id=u["admin_id"])


@router.post("/admins")
def admin_create(request: Request, csrf: str = Form(""), username: str = Form(""),
                 password: str = Form(""), current: str = Form("")):
    u = need(request, csrf)
    err = confirm_password(request, u, current)
    if err:
        return redirect("/admins", err=err)
    name = username.strip()
    import re
    if not re.fullmatch(r"[A-Za-z0-9_.-]{3,32}", name):
        return redirect("/admins", err="Kullanıcı adı 3-32 karakter (harf, rakam . _ -)")
    if q("SELECT 1 FROM admins WHERE username = ?", (name,), one=True):
        return redirect("/admins", err="Bu kullanıcı zaten var")
    if not strong(password):
        return redirect("/admins", err="Şifre en az 12 karakter olmalı, harf ve rakam içermeli")
    secret = pyotp.random_base32()
    q("INSERT INTO admins(username, pw_hash, totp_secret, created, totp_last) VALUES(?,?,?,?,0)",
      (name, ph.hash(password), secret, int(time.time())))
    audit(u["username"], request, "admin_create", name)
    uri = pyotp.TOTP(secret).provisioning_uri(name=name, issuer_name=ISSUER)
    sid = put_secret(u, {"title": f"{name} oluşturuldu — 2FA kurulumu", "qr_uri": uri,
                         "items": [("Kullanıcı", name), ("2FA anahtarı", secret)]})
    return redirect("/admins", ok=f"{name} eklendi", secret=sid)


@router.post("/admins/{aid}/delete")
def admin_delete(request: Request, aid: int, csrf: str = Form(""), current: str = Form("")):
    u = need(request, csrf)
    err = confirm_password(request, u, current)
    if err:
        return redirect("/admins", err=err)
    if aid == u["admin_id"]:
        return redirect("/admins", err="Kendi hesabını silemezsin")
    if q("SELECT COUNT(*) AS n FROM admins WHERE COALESCE(role,'admin') = 'admin'", one=True)["n"] <= 1:
        return redirect("/admins", err="Son yönetici silinemez")
    row = q("SELECT username FROM admins WHERE id = ? AND COALESCE(role,'admin') = 'admin'", (aid,), one=True)
    if not row:
        return redirect("/admins", err="Bulunamadı")
    # numara yeniden kullanılabilir: oturum, API anahtarı ve güvenlik anahtarı geride kalmasın
    q("DELETE FROM sessions WHERE impersonator = ?", (row["username"],))
    q("DELETE FROM transfer_codes WHERE created_by = ?", (row["username"],))
    seckeys.forget(aid)
    A.drop_row(aid)
    audit(u["username"], request, "admin_delete", row["username"])
    return redirect("/admins", ok=f"{row['username']} silindi")


def secret_qr(uri):
    return qr_svg(uri)

from core import templates as _t  # noqa: E402
_t.env.globals["qr"] = qr_svg
