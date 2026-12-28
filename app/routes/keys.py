"""Güvenlik anahtarı: giriş adımı ve Hesabım sayfasındaki yönetimi (yalnızca yöneticiler)."""
import json
import sys

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import JSONResponse

import seckeys
from core import _safe_next, audit, ip_of, need, ph, q, redirect, render, token_hash
from routes.auth import fail, finish_login, locked, use_recovery

router = APIRouter()


def need_admin(request, csrf):
    u = need(request, csrf)
    if u["role"] != "admin":
        raise HTTPException(status_code=403, detail="Güvenlik anahtarı yalnızca yönetici hesaplarında kullanılır.")
    return u


def confirm_password(request, u, password):
    """Açık kalmış bir oturumla anahtar eklenip kaldırılamasın diye şifre tekrar istenir. Hata metni döner."""
    key = f"p:{u['admin_id']}"
    if locked(key):
        return "Çok fazla hatalı deneme. 15 dakika sonra tekrar dene."
    me = q("SELECT pw_hash FROM admins WHERE id = ?", (u["admin_id"],), one=True)
    try:
        ph.verify(me["pw_hash"], password)
    except Exception:  # noqa: BLE001
        fail(key)
        audit(u["username"], request, "key_confirm:HATA", "mevcut sifre yanlis")
        return "Mevcut şifre yanlış"
    q("DELETE FROM login_fail WHERE key = ?", (key,))
    return ""


# ---------------- giriş adımı ----------------

def _again(request, th, aid, data, expires, err, status):
    data.pop("state", None)
    seckeys.pending_restore(th, "login", aid, data, expires)
    return _page(request, th, aid, data, err, status)


def _page(request, th, aid, data, err="", status=200):
    options = None
    if seckeys.available():
        options, data["state"] = seckeys.auth_begin(aid)
        seckeys.pending_save(th, "login", data)
    return render(request, "login_key.html", _status=status, err=err,
                  options=json.dumps(options) if options else "")


@router.get("/login/key")
def key_page(request: Request):
    th = token_hash(request.cookies.get(seckeys.COOKIE, ""))
    aid, data = seckeys.pending_get(th, "login")
    if not aid:
        return redirect("/login")
    return _page(request, th, aid, data)


@router.post("/login/key")
def key_login(request: Request, credential: str = Form(""), recovery: str = Form("")):
    th = token_hash(request.cookies.get(seckeys.COOKIE, ""))
    aid, data, expires = seckeys.pending_take(th, "login")
    row = q("SELECT * FROM admins WHERE id = ?", (aid,), one=True) if aid else None
    if not row or row["suspended"]:
        return redirect("/login", err="Süre doldu. Yeniden giriş yap.")
    ip = ip_of(request)
    ku, ki = "u:" + row["username"].lower(), "i:" + ip
    if locked(ku) or locked(ki):
        return render(request, "login.html", _status=429, next="/",
                      err="Çok fazla hatalı deneme. 15 dakika sonra tekrar dene.")
    why = ""
    if recovery.strip():
        action, detail = "login:kurtarma-kodu", "güvenlik anahtarı yerine"
        if not use_recovery(row, recovery):
            why = "Kurtarma kodu geçersiz."
    else:
        action, detail = "login:anahtar", ""
        try:
            if not data.get("state"):
                raise seckeys.KeyFail("doğrulama kodu yok")
            detail = seckeys.auth_finish(aid, data["state"], credential)
        except seckeys.KeyFail as e:
            why, detail = "Güvenlik anahtarı doğrulanamadı. Tekrar dene.", str(e)
    if why:
        fail(ku)
        fail(ki)
        audit(row["username"], request, "login:HATA", f"güvenlik anahtarı adımı: {detail}")
        print(f"hostpanel login failed ip={ip} user={row['username']!r}", file=sys.stderr, flush=True)
        return _again(request, th, aid, data, expires, why, 401)
    resp = finish_login(request, row, action, detail, _safe_next(data.get("next", "/")))
    resp.delete_cookie(seckeys.COOKIE, path="/login")
    return resp


# ---------------- hesabım ----------------

@router.post("/account/keys/start")
def key_start(request: Request, csrf: str = Form(""), name: str = Form(""), current: str = Form("")):
    u = need_admin(request, csrf)

    def bad(msg):
        return JSONResponse({"error": msg}, status_code=400)
    if not seckeys.available():
        return bad("Güvenlik anahtarı desteği bu sunucuda hazır değil.")
    name = " ".join(name.split())[:40]
    if not name:
        return bad("Anahtara bir ad ver")
    err = confirm_password(request, u, current)
    if err:
        return bad(err)
    try:
        options, state = seckeys.register_begin(u["admin_id"], u["username"])
    except seckeys.KeyFail as e:
        return bad(str(e))
    seckeys.pending_new(u["admin_id"], "reg", {"state": state, "name": name}, token=u["token_hash"])
    return JSONResponse({"options": options})


@router.post("/account/keys/finish")
def key_finish(request: Request, csrf: str = Form(""), credential: str = Form("")):
    u = need_admin(request, csrf)
    aid, data, _ = seckeys.pending_take(u["token_hash"], "reg")
    if aid != u["admin_id"]:
        return redirect("/account", err="Süre doldu, anahtarı yeniden ekle")
    try:
        seckeys.register_finish(aid, data["name"], data["state"], credential)
    except seckeys.KeyFail as e:
        audit(u["username"], request, "key_add:HATA", str(e))
        return redirect("/account", err=str(e))
    audit(u["username"], request, "key_add", data["name"])
    return redirect("/account", ok=f"{data['name']} eklendi")


@router.post("/account/keys/{kid}/delete")
def key_delete(request: Request, kid: int, csrf: str = Form(""), current: str = Form("")):
    u = need_admin(request, csrf)
    row = q("SELECT name, rp_id FROM admin_keys WHERE id = ? AND admin_id = ?", (kid, u["admin_id"]), one=True)
    if not row:
        return redirect("/account", err="Anahtar bulunamadı")
    err = confirm_password(request, u, current)
    if err:
        return redirect("/account", err=err)
    me = q("SELECT key_required, recovery FROM admins WHERE id = ?", (u["admin_id"],), one=True)
    if me["key_required"] and row["rp_id"] == seckeys.rp_id() and \
            not seckeys.can_require(len(seckeys.usable(u["admin_id"])) - 1, me["recovery"]):
        return redirect("/account", err="Her girişte anahtar isteniyor; önce bu ayarı kapat ya da başka bir anahtar ekle")
    q("DELETE FROM admin_keys WHERE id = ? AND admin_id = ?", (kid, u["admin_id"]))
    audit(u["username"], request, "key_delete", row["name"])
    return redirect("/account", ok=f"{row['name']} kaldırıldı")


@router.post("/account/keys/require")
def key_require(request: Request, csrf: str = Form(""), current: str = Form(""), on: str = Form("")):
    u = need_admin(request, csrf)
    err = confirm_password(request, u, current)
    if err:
        return redirect("/account", err=err)
    me = q("SELECT recovery FROM admins WHERE id = ?", (u["admin_id"],), one=True)
    if on == "1" and not seckeys.can_require(len(seckeys.usable(u["admin_id"])), me["recovery"]):
        return redirect("/account", err="Önce kurtarma kodu oluştur ya da ikinci bir anahtar ekle; "
                        "anahtarın kaybolursa onunla girersin")
    q("UPDATE admins SET key_required = ? WHERE id = ?", (1 if on == "1" else 0, u["admin_id"]))
    audit(u["username"], request, "key_require", "açık" if on == "1" else "kapalı")
    return redirect("/account", ok="Artık her girişte güvenlik anahtarı istenir" if on == "1"
                    else "Güvenlik anahtarı artık zorunlu değil")
