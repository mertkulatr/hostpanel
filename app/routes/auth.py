import hashlib
import json
import re
import secrets
import sys
import time

import pyotp
from fastapi import APIRouter, Form, Request
from fastapi.responses import PlainTextResponse

from core import (
    COOKIE, DUMMY, TTL, audit, call, current, ip_of, need, ph, q, redirect, render, token_hash,
    _safe_next,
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
    q("UPDATE admins SET recovery = ? WHERE id = ?", (json.dumps(codes), row["id"]))
    return True


@router.get("/login")
def login_page(request: Request):
    if current(request):
        return redirect("/")
    return render(request, "login.html", next=_safe_next(request.query_params.get("next", "/")))


@router.post("/login")
def login(request: Request, username: str = Form(""), password: str = Form(""),
          otp: str = Form(""), next: str = Form("/")):
    ip = ip_of(request)
    uname = username.strip()[:64]
    ku, ki = "u:" + uname.lower(), "i:" + ip
    if locked(ku) or locked(ki):
        print(f"hostpanel login locked ip={ip} user={uname!r}", file=sys.stderr, flush=True)
        return render(request, "login.html", _status=429, next=next,
                      err="Çok fazla hatalı deneme. 15 dakika sonra tekrar dene.")
    row = q("SELECT * FROM admins WHERE username = ?", (uname,), one=True)
    ok = False
    try:
        ph.verify(row["pw_hash"] if row else DUMMY, password)
        ok = row is not None
    except Exception:
        ok = False
    counter = None
    used_recovery = False
    if ok:
        counter = totp_counter(row["totp_secret"], otp)
        ok = counter is not None and counter > (row["totp_last"] or 0)
        if not ok and use_recovery(row, otp):
            ok, used_recovery, counter = True, True, row["totp_last"] or 0
    if not ok:
        fail(ku)
        fail(ki)
        audit(uname, request, "login:HATA")
        print(f"hostpanel login failed ip={ip} user={uname!r}", file=sys.stderr, flush=True)
        return render(request, "login.html", _status=401, next=next, err="Giriş bilgileri hatalı.")
    q("DELETE FROM login_fail WHERE key IN (?, ?)", (ku, ki))
    now = int(time.time())
    q("UPDATE admins SET totp_last = ?, last_login = ? WHERE id = ?", (counter, now, row["id"]))
    if ph.check_needs_rehash(row["pw_hash"]):
        q("UPDATE admins SET pw_hash = ? WHERE id = ?", (ph.hash(password), row["id"]))
    tok = secrets.token_urlsafe(32)
    q("DELETE FROM sessions WHERE expires < ?", (now,))
    q("INSERT INTO sessions(token_hash, admin_id, csrf, expires, ip, ua, created, last_seen) "
      "VALUES(?,?,?,?,?,?,?,?)",
      (token_hash(tok), row["id"], secrets.token_urlsafe(24), now + TTL, ip,
       request.headers.get("user-agent", "")[:200], now, now))
    audit(uname, request, "login:kurtarma-kodu" if used_recovery else "login")
    try:
        call("notify_event", kind="login", user=uname, ip=ip, ua=request.headers.get("user-agent", "")[:200])
    except (RuntimeError, OSError):
        pass
    resp = redirect(_safe_next(next))
    resp.set_cookie(COOKIE, tok, max_age=TTL, httponly=True, secure=True,
                    samesite="strict", path="/")
    return resp


@router.post("/logout")
def logout(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    q("DELETE FROM sessions WHERE token_hash = ?", (u["token_hash"],))
    audit(u["username"], request, "logout")
    resp = redirect("/login")
    resp.delete_cookie(COOKIE, path="/")
    return resp


@router.get("/auth/check")
def auth_check(request: Request):
    """nginx auth_request için: geçerli panel oturumu var mı?"""
    if current(request):
        return PlainTextResponse("ok")
    return PlainTextResponse("unauthorized", status_code=401)
