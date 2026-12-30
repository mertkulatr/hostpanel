"""Hostpanel webmail: kendi e-posta sistemimizin tarayıcı istemcisi.

Kutu şifresiyle IMAP'e girer, göndermeyi 127.0.0.1:10587 üzerinden yapar (gönderim sınırları uygulanır). Panelden
ayrı kullanıcı, ayrı servis ve ayrı adres (kaynak) altında çalışır; panelin çerezine ve verisine erişemez.
"""
import json
import os
import re
import secrets
import smtplib
import socket
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from email.utils import format_datetime, getaddresses, make_msgid
from pathlib import Path
from urllib.parse import quote, urlsplit
from zoneinfo import ZoneInfo

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

import clean
import imapx
import importer
import pim
import sieve
import store
from imapx import AuthError, MailError

HERE = Path(__file__).resolve().parent
SMTP_HOST = os.environ.get("HP_WM_SMTP_HOST", "127.0.0.1")
SMTP_PORT = int(os.environ.get("HP_WM_SMTP_PORT", "10587"))
HELPER = os.environ.get("HP_WEBMAIL_SOCK", "/run/hostpanel/webmail.sock")
COOKIE = "__Host-wm"
EMAIL_RE = re.compile(r"[a-z0-9._+-]{1,64}@(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")
MAX_ATTACH = 25 * 1024 * 1024
MAX_JSON = 4 * 1024 * 1024
MAX_RCPT = 100

CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
       "connect-src 'self'; frame-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")


@asynccontextmanager
async def lifespan(_):
    store.db()
    store.q("UPDATE scheduled SET state='failed', error=? WHERE state IN ('sending','held')",
            "Sunucu gönderim sırasında yeniden başladı; iletinin gidip gitmediği bilinmiyor.")
    threading.Thread(target=store.janitor, daemon=True).start()
    threading.Thread(target=scheduler, daemon=True).start()
    yield


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")


@app.middleware("http")
async def guard(request: Request, call_next):
    if request.method not in ("GET", "HEAD"):
        # Başka bir siteden gelen istek: özel başlık CORS ön denetimi ister, Origin ayrıca karşılaştırılır
        origin = request.headers.get("origin")
        if request.headers.get("x-webmail") != "1" or \
                (origin is not None and urlsplit(origin).netloc != request.headers.get("host")):
            return JSONResponse({"error": "İstek reddedildi."}, 403)
        if "chunked" in request.headers.get("transfer-encoding", "").lower():
            return JSONResponse({"error": "İstek reddedildi."}, 411)
        n = request.headers.get("content-length", "0")
        cap = MAX_ATTACH + 1024 * 1024 if request.scope["path"] == "/api/upload" else MAX_JSON
        if not n.isdigit() or int(n) > cap:
            return JSONResponse({"error": "Gönderilen veri çok büyük."}, 413)
    resp = await call_next(request)
    h = resp.headers
    h.setdefault("Content-Security-Policy", CSP)
    h.setdefault("X-Frame-Options", "DENY")
    h["X-Content-Type-Options"] = "nosniff"
    h["Referrer-Policy"] = "no-referrer"
    h["Strict-Transport-Security"] = "max-age=31536000"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    h["X-Robots-Tag"] = "noindex"
    h["Cache-Control"] = "no-cache" if request.scope["path"].startswith("/static/") else "no-store"
    return resp


@app.exception_handler(MailError)
async def mail_error(request, e):
    return JSONResponse({"error": str(e)}, 401 if isinstance(e, AuthError) else 400)


class NoSession(Exception):
    pass


@app.exception_handler(NoSession)
async def no_session(request, e):
    return JSONResponse({"error": "Oturum kapandı, yeniden giriş yap.", "login": True}, 401)


# Yöneticinin destek oturumu: bakar, düzenler, klasör ve kural düzeltir; kutu sahibinin adına yazamaz, kalıcı silemez, güvenliğine dokunamaz
SUPPORT_POST = {"/api/action", "/api/folders", "/api/settings", "/api/rules", "/api/sender"}


def sess(request):
    # bg=1: arka plandaki sekmenin kendiliğinden denetimi; unutulmuş sekme oturumu açık tutmasın
    s = store.get_session(request.cookies.get(COOKIE), touch=request.query_params.get("bg") != "1")
    if not s:
        raise NoSession()
    if s["support"] and (request.method != "GET" and request.scope["path"] not in SUPPORT_POST or request.scope["path"] == "/api/export"):
        raise MailError("Yönetici oturumunda bu işlem yapılamaz; kutu sahibinin kendisi yapmalı.")
    s["ip"] = request.client.host if request.client else "-"
    return s


@contextmanager
def imap(s):
    try:
        c = imapx.connect(s["user"], s["password"])
    except AuthError:
        store.drop(s["id"])  # şifre değişmiş ya da kutu kapatılmış
        raise NoSession()
    try:
        yield c
    except (imapx.imaplib.IMAP4.error, OSError, EOFError) as e:
        print(f"imap hatasi: {type(e).__name__}: {str(e)[:200]}", flush=True)
        raise MailError("Posta sunucusu isteği tamamlayamadı.")
    finally:
        imapx.close(c)


async def body(request):
    try:
        d = json.loads(await request.body())
    except ValueError:
        raise MailError("Geçersiz istek.")
    if not isinstance(d, dict):
        raise MailError("Geçersiz istek.")
    return d


def helper(action, **params):
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(60)
            c.connect(HELPER)
            c.sendall((json.dumps({"action": action, "params": params}) + "\n").encode())
            res = json.loads(c.makefile("rb").readline())
    except (OSError, ValueError):
        raise MailError("Sunucu şu an yanıt vermiyor, biraz sonra tekrar dene.")
    if not res.get("ok"):
        raise MailError(str(res.get("error")))
    return res["data"]


def clip(v, n):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(v or "")).strip()[:n]


# ---------------- giriş ----------------

_FAILS, _FL = {}, threading.Lock()


def throttled(keys, add=False, clear=False):
    now = time.time()
    with _FL:
        if len(_FAILS) > 20000:
            for k in [k for k, v in _FAILS.items() if now - v[-1] > 900]:
                del _FAILS[k]
        hit = False
        for k, lim in keys:
            f = [t for t in _FAILS.get(k, []) if now - t < 900]
            if clear:
                f = []
            elif add:
                f.append(now)
            if f:
                _FAILS[k] = f
            else:
                _FAILS.pop(k, None)
            hit |= len(f) >= lim
        return hit


@app.get("/")
def index():
    return FileResponse(HERE / "static/index.html", media_type="text/html")


@app.post("/login")
async def login(request: Request):
    d = await body(request)
    return await run_in_threadpool(_login, request, d)


def _login(request, d):
    user, pw = str(d.get("user") or "").strip().lower(), str(d.get("password") or "")
    ip = request.client.host if request.client else "-"
    keys = [("u:" + user + "|" + ip, 8), ("i:" + ip, 25), ("m:" + user, 60)]
    if throttled(keys):
        return JSONResponse({"error": "Çok fazla hatalı deneme. 15 dakika sonra tekrar dene."}, 429)
    if not EMAIL_RE.fullmatch(user) or not 1 <= len(pw) <= 256 or re.search(r"[\x00\r\n]", pw):
        throttled(keys[1:2], add=True)
        return JSONResponse({"error": "E-posta adresi veya şifre hatalı."}, 401)
    code = str(d.get("code") or "")[:64]
    st = helper("webmail_open", username=user, password=pw, code=code)
    try:
        if not st["twofa"]:
            imapx.close(imapx.connect(user, pw))
        elif not st["ok"]:
            if st.get("need") and not code:
                return JSONResponse({"code": True})
            raise AuthError("Doğrulama kodu yanlış." if st.get("bad") else "E-posta adresi veya şifre hatalı.")
    except AuthError as e:
        throttled(keys, add=True)
        print(f"hostpanel webmail login failed ip={ip} user={user}", flush=True)
        if st["twofa"]:
            time.sleep(2)  # IMAP'teki hatalı giriş gecikmesiyle aynı
        return JSONResponse({"error": str(e), "code": bool(st.get("bad"))}, 401)
    throttled(keys[:1], clear=True)
    store.bind(user, helper("webmail_info", username=user).get("created", 0))
    old = store.get_session(request.cookies.get(COOKIE))
    if old:
        store.drop(old["id"])
    long = d.get("remember") is True
    tok = store.new_session(user, st.get("key") or pw, long, ip, request.headers.get("user-agent", ""))
    r = JSONResponse({"ok": True})
    r.set_cookie(COOKIE, tok, max_age=store.LONG_AGE if long else None, path="/", secure=True, httponly=True,
                 samesite="strict")
    return r


@app.post("/destek")
async def support(request: Request):
    d = await body(request)
    return await run_in_threadpool(_support, request, d)


def _support(request, d):
    """Panelden gelen tek kullanımlık bağlantı: yönetici kutuyu şifresini görmeden, kısıtlı ve kısa süreli açar."""
    ip = request.client.host if request.client else "-"
    key = [("ds:" + ip, 20)]
    if throttled(key):
        return JSONResponse({"error": "Çok fazla deneme. 15 dakika sonra tekrar dene."}, 429)
    throttled(key, add=True)
    r = helper("webmail_support", token=str(d.get("token") or "")[:200])
    old = store.get_session(request.cookies.get(COOKIE))
    if old:
        store.drop(old["id"])
    _settle(r["username"], r["key"])
    tok = store.new_session(r["username"], r["key"], False, ip, request.headers.get("user-agent", ""), r["by"])
    res = JSONResponse({"ok": True})
    res.set_cookie(COOKIE, tok, max_age=store.SUPPORT_AGE, path="/", secure=True, httponly=True, samesite="strict")
    return res


@app.post("/forgot")
async def forgot(request: Request):
    d = await body(request)
    return await run_in_threadpool(_forgot, request, d)


def _forgot(request, d):
    user, key = str(d.get("user") or "").strip().lower(), [("fp:" + (request.client.host if request.client else "-"), 5)]
    if throttled(key):
        return JSONResponse({"error": "Çok fazla istek. 15 dakika sonra tekrar dene."}, 429)
    throttled(key, add=True)
    if not EMAIL_RE.fullmatch(user):
        raise MailError("E-posta adresini tam yaz (örn. ad@alanadi.com).")
    helper("webmail_forgot", username=user)
    return {"ok": True}


@app.post("/reset")
async def reset(request: Request):
    d = await body(request)
    return await run_in_threadpool(_reset, request, d)


def _reset(request, d):
    key = [("rs:" + (request.client.host if request.client else "-"), 20)]
    if throttled(key):
        return JSONResponse({"error": "Çok fazla deneme. 15 dakika sonra tekrar dene."}, 429)
    throttled(key, add=True)
    new = str(d.get("password") or "")
    r = helper("webmail_reset", token=str(d.get("token") or "")[:200], password=new)
    store.new_password(r["username"], r["key"] or new)
    return {"ok": True, "user": r["username"]}


@app.post("/logout")
def logout(request: Request):
    s = store.get_session(request.cookies.get(COOKIE))
    if s:
        store.drop(s["id"])
        if s["support"]:
            try:
                helper("webmail_support_end", username=s["user"])
            except MailError:
                pass        # anahtar zaten 30 dakikada geçersiz kalır
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return r


# ---------------- okuma ----------------

DEFAULTS = {"name": "", "signature": "", "page": 50, "images": False, "theme": "auto", "sigs": [], "preview": True,
            "delay": 5, "receipt": False, "notify": False, "sort": "date", "asc": False, "cats": {}, "tz": "",
            "cal": {"view": "week", "from": 8, "to": 18, "weekend": True, "remind": 15}}


def prefs(user):
    p = {**DEFAULTS, **{k: v for k, v in store.settings(user).items() if k in DEFAULTS}}
    if p["signature"] and not p["sigs"]:  # 2.14.0'daki tek imza
        p["sigs"] = [{"name": "İmza", "html": p["signature"]}]
    return p


def trusted(user, sender, auth):
    """Güvenilen gönderici: adres taklit edilebildiği için yalnızca DMARC'ı geçen iletide sayılır."""
    lst = (store.settings(user).get("rules") or {}).get("trusted") or []
    return bool(sender) and auth.get("dmarc") == "pass" and sieve.matches(lst, sender.lower())


def auth_of(msg):
    auth = " ".join(str(x) for x in (msg.get_all("Authentication-Results") or [])[:1])[:2000].lower()
    return {k: (re.search(rf"\b{k}=(\w+)", auth) or [None, ""])[1] for k in ("spf", "dkim", "dmarc")}


@app.get("/api/me")
def me(request: Request):
    s = sess(request)
    info = helper("webmail_info", username=s["user"])
    with imap(s) as c:
        qt = imapx.quota(c)
    p = prefs(s["user"])
    p["name"] = p["name"] or info["name"]
    return {"user": s["user"], "from": info["from"], "sent_today": info["sent_today"], "limit": info["limit"],
            "quota": qt, "settings": p, "max_attach": MAX_ATTACH, "sec": info["sec"], "setup": not s["support"] and not store.settings(s["user"]).get("setup"),
            "support": {"by": s["support"], "until": s["created"] + store.SUPPORT_AGE} if s["support"] else None}


def zone(name):
    """Seçilen bölge; boş ya da tanınmıyorsa None (sunucunun saati)."""
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_+-]{1,32}(/[A-Za-z0-9_+-]{1,32}){0,2}", name):
        return None
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError, OSError):
        return None


# ---------------- hesap güvenliği (kararı yetkili servis verir) ----------------

@app.post("/api/setup")
def setup_done(request: Request):
    s = sess(request)
    store.save_settings(s["user"], {**store.settings(s["user"]), "setup": True})
    return {"ok": True}


@app.post("/api/security")
async def security(request: Request):
    d = await body(request)
    return await run_in_threadpool(_security, sess(request), d)


class Confirm(Exception):
    pass


@app.exception_handler(Confirm)
async def ask_password(request, e):
    return JSONResponse({"error": "Devam etmek için şifreni yaz.", "confirm": True}, 403)


def proof(s, d):
    """Açık bırakılmış oturumla güvenlik ayarı değiştirilemesin: girişten 15 dakika sonra şifre yeniden sorulur."""
    pw = str(d.get("current") or "")
    if not pw and time.time() - s["created"] > 900:
        raise Confirm()
    return pw or s["password"]


SEC_OPS = {"2fa_begin": (), "2fa_on": ("code",), "2fa_off": ("code",), "codes": (), "app_add": ("name",), "app_del": ("id",),
           "rec_send": ("address",), "rec_set": ("code",), "rec_del": (), "nag": ("on",)}


def _security(s, d):
    op, u = d.get("op"), s["user"]
    if op not in SEC_OPS:
        raise MailError("Geçersiz işlem.")
    pw = str(d.get("current") or "") if op in ("nag", "2fa_off") else proof(s, d)
    r = helper("webmail_" + op, username=u, password=pw, **{k: d.get(k) for k in SEC_OPS[op]})
    if op == "2fa_begin":
        r["qr"] = qr(r.pop("uri"))
    if op in ("2fa_on", "2fa_off"):  # 2FA açıkken oturum, kutu şifresi yerine ayrı anahtarla sürer
        key = r.pop("key", "") or pw
        store.new_password(u, key, s)
        _settle(u, key)
    return {**r, "sec": helper("webmail_info", username=u)["sec"]}


def qr(text):
    import base64
    import io

    import qrcode
    from qrcode.image.svg import SvgPathFillImage
    out = io.BytesIO()
    qrcode.make(text, image_factory=SvgPathFillImage, box_size=12, border=3).save(out)
    return "data:image/svg+xml;base64," + base64.b64encode(out.getvalue()).decode()


def _settle(user, cred):
    """Dovecot kullanıcı dosyasını en geç bir saniye sonra yeniden okur; yeni giriş bilgisi çalışana kadar bekler."""
    for _ in range(4):
        time.sleep(1.1)
        try:
            imapx.close(imapx.connect(user, cred))
            return
        except MailError:
            continue


@app.get("/api/folders")
def folders(request: Request):
    with imap(sess(request)) as c:
        return {"folders": imapx.folders(c)}


@app.post("/api/folders")
async def folder_op(request: Request):
    d = await body(request)
    return await run_in_threadpool(_folder_op, sess(request), d)


def _folder_op(s, d):
    op, name = d.get("op"), imapx.check_folder(d.get("name"))
    if s["support"] and op in ("empty", "delete"):
        raise MailError("Yönetici oturumunda klasör silinemez ya da boşaltılamaz.")
    with imap(s) as c:
        every = imapx.folders(c)
        special = {f["name"]: f["role"] for f in every if f["role"]}
        kids = [f["name"] for f in every if f["name"].startswith(name + "/")]
        if op == "create":
            if len(name.split("/")) > 10:
                raise MailError("En fazla 10 seviye iç içe klasör açılabilir.")
            imapx.ok(c.create(imapx.quoted(name)), "Klasör oluşturulamadı.")
            c.subscribe(imapx.quoted(name))
        elif op == "empty":
            if special.get(name) not in ("trash", "junk"):
                raise MailError("Yalnızca çöp kutusu ve gereksiz klasörü boşaltılabilir.")
            imapx.select(c, name, True)
            c.store("1:*", "+FLAGS.SILENT", "(\\Deleted)")
            imapx.ok(c.expunge(), "Klasör boşaltılamadı.")
        elif name in special:
            raise MailError("Bu klasör sistem tarafından kullanılıyor.")
        elif op == "rename":
            new = imapx.check_folder(d.get("to"))
            imapx.ok(c.rename(imapx.quoted(name), imapx.quoted(new)), "Klasör adı değiştirilemedi.")
            for x in [name, *kids]:
                c.unsubscribe(imapx.quoted(x))
                c.subscribe(imapx.quoted(new + x[len(name):]))
        elif op == "delete":
            if kids:
                raise MailError("Önce alt klasörleri sil.")
            imapx.select(c, name)
            if imapx.search(c):
                raise MailError("Klasör boş değil; önce iletileri taşı veya sil.")
            c.close()
            c.unsubscribe(imapx.quoted(name))
            imapx.ok(c.delete(imapx.quoted(name)), "Klasör silinemedi.")
        else:
            raise MailError("Geçersiz işlem.")
    return {"ok": True}


@app.get("/api/messages")
def messages(request: Request, folder: str = "INBOX", page: int = 1, q: str = "", filter: str = "",
             since: str = "", before: str = "", sort: str = "date", asc: int = 0):
    s = sess(request)
    size = prefs(s["user"])["page"]
    with imap(s) as c:
        imapx.select(c, folder)
        uids = imapx.search(c, q, filter, since, before, sort, bool(asc))
        pages = max(1, -(-len(uids) // size))
        page = min(max(1, page), pages)
        return {"messages": imapx.listing(c, uids[(page - 1) * size:page * size]), "total": len(uids), "page": page,
                "pages": pages, "size": size}


def _raw(s, folder, uid, seen=False):
    with imap(s) as c:
        imapx.select(c, folder, seen)
        raw, flags = imapx.fetch_raw(c, uid)
        if seen and "\\seen" not in flags:
            c.uid("STORE", str(uid), "+FLAGS.SILENT", "(\\Seen)")
        return raw, flags


@app.get("/api/message")
def message(request: Request, folder: str, uid: int):
    s = sess(request)
    raw, flags = _raw(s, folder, uid, not s["support"])     # yönetici bakınca okundu olmaz
    msg, html, text, files, _ = imapx.split(raw)
    blocked = clean.message_html(html, {}, False)[1] if html else 0
    res = auth_of(msg)
    frm = imapx.addrs(msg.get_all("From") or [])
    shown = [{k: f[k] for k in ("part", "name", "type", "size")} for f in files
             if not (f["inline"] and html and f["cid"] in html)]
    refs = re.sub(r"\s+", " ", str(msg.get("References") or msg.get("In-Reply-To") or "")).strip()
    return {"uid": uid, "folder": folder, "subject": imapx.header(msg.get("Subject")),
            "from": frm, "trusted": trusted(s["user"], frm[0]["email"] if frm else "", res), "cats": imapx.cats(flags),
            "priority": imapx.priority(msg), "size": len(raw), "receipt": bool(msg.get("Disposition-Notification-To")), "to": imapx.addrs(msg.get_all("To") or []),
            "cc": imapx.addrs(msg.get_all("Cc") or []), "bcc": imapx.addrs(msg.get_all("Bcc") or []),
            "reply_to": imapx.addrs(msg.get_all("Reply-To") or []), "ts": imapx.msg_ts(msg.get("Date")),
            "message_id": str(msg.get("Message-ID") or "").strip()[:500], "references": refs[-4000:],
            "flags": flags, "attachments": shown, "blocked": blocked, "auth": res, "html": bool(html),
            "quote": clean.editor_html(html) if html else clean.text_html(text), "text": text or clean.html_text(html)}


VIEW_CSS = ("html{overflow:hidden}body{margin:0;padding:12px;font:15px/1.55 system-ui,'Segoe UI',Roboto,sans-serif;"
            "color:#1c2430;background:#fff;overflow-wrap:anywhere;overflow-x:auto}img{max-width:100%;height:auto}"
            "table{max-width:100%}.plain{white-space:pre-wrap}a{color:#2563eb}"
            "blockquote{margin:0 0 0 8px;padding-left:12px;border-left:3px solid #d5dbe5;color:#56606f}pre{white-space:pre-wrap}")


@app.get("/api/view")
def view(request: Request, folder: str, uid: int, images: int = 0, text: int = 0):
    """İletinin gövdesi: kum havuzlu çerçevede gösterilir, betik çalışamaz, uzak içerik izin verilmedikçe yüklenmez."""
    s = sess(request)
    raw, _ = _raw(s, folder, uid)
    msg, html, plain, _, cids = imapx.split(raw)
    frm = imapx.addrs(msg.get_all("From") or [])
    show = bool(images) or prefs(s["user"])["images"] or trusted(s["user"], frm[0]["email"] if frm else "", auth_of(msg))
    if text:
        html, plain = "", plain or clean.html_text(html)
    inner = clean.message_html(html, cids, show, imapx.part_bytes)[0] if html else clean.text_html(plain)
    doc = f'<!doctype html><html><head><meta charset="utf-8"><style>{VIEW_CSS}</style></head><body>{inner}</body></html>'
    img = "data: https: http:" if show else "data:"
    return HTMLResponse(doc, headers={
        "Content-Security-Policy": f"sandbox allow-same-origin allow-popups allow-popups-to-escape-sandbox; "
        f"default-src 'none'; style-src 'unsafe-inline'; img-src {img}; form-action 'none'; base-uri 'none'; "
        "frame-ancestors 'self'", "X-Frame-Options": "SAMEORIGIN"})


def download(name, data, ctype="application/octet-stream"):
    return Response(data, media_type=ctype, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
        "Content-Security-Policy": "sandbox; default-src 'none'"})


@app.get("/api/attachment")
def attachment(request: Request, folder: str, uid: int, part: int):
    raw, _ = _raw(sess(request), folder, uid)
    name, _, data = imapx.get_part(raw, part)
    return download(name, data)


@app.get("/api/raw")
def raw_message(request: Request, folder: str, uid: int):
    return download(f"ileti-{uid}.eml", _raw(sess(request), folder, uid)[0])


@app.get("/api/headers")
def headers(request: Request, folder: str, uid: int):
    raw = _raw(sess(request), folder, uid)[0]
    return {"text": re.split(rb"\r?\n\r?\n", raw, maxsplit=1)[0][:100_000].decode("utf-8", "replace")}


# ---------------- toplu işlemler ----------------

@app.post("/api/action")
async def action(request: Request):
    d = await body(request)
    return await run_in_threadpool(_action, sess(request), d)


def _action(s, d):
    uids = d.get("uids")
    if d.get("all") is True:  # klasörün tamamı: yalnızca okundu yapma ve silme
        if d.get("op") not in ("read", "delete"):
            raise MailError("Geçersiz işlem.")
        uids = [1]
    if not isinstance(uids, list) or not 1 <= len(uids) <= 1000 or not all(type(u) is int and 0 < u < 2 ** 32 for u in uids):
        raise MailError("İleti seçilmedi.")
    ids, op, folder = "1:*" if d.get("all") is True else ",".join(map(str, uids)), d.get("op"), imapx.check_folder(d.get("folder"))
    flags = {"read": ("+", "\\Seen"), "unread": ("-", "\\Seen"), "flag": ("+", "\\Flagged"), "unflag": ("-", "\\Flagged")}
    if op in ("cat", "uncat"):
        if d.get("cat") not in imapx.CATS:
            raise MailError("Geçersiz kategori.")
        flags[op] = ("+" if op == "cat" else "-", imapx.CAT + d["cat"])
    with imap(s) as c:
        target = None
        if op == "move":
            target = imapx.check_folder(d.get("target"))
        elif op in ("archive", "spam"):
            target = imapx.role_folder(c, "archive" if op == "archive" else "junk")
        elif op == "notspam":
            target = "INBOX"
        elif op == "delete":
            target = imapx.role_folder(c, "trash")
            if folder in (target, imapx.role_folder(c, "junk"), imapx.role_folder(c, "drafts")):
                target = None
        elif op not in flags:
            raise MailError("Geçersiz işlem.")
        imapx.select(c, folder, True)
        if op in flags:
            sign, fl = flags[op]
            imapx.ok(c.uid("STORE", ids, sign + "FLAGS.SILENT", f"({fl})"), "İşlem yapılamadı.")
        elif target is None:
            if s["support"]:
                raise MailError("Yönetici oturumunda ileti kalıcı olarak silinemez.")
            imapx.ok(c.uid("STORE", ids, "+FLAGS.SILENT", "(\\Deleted)"), "Silinemedi.")
            imapx.ok(c.uid("EXPUNGE", ids), "Silinemedi.")
        elif target != folder:
            imapx.ok(c.uid("MOVE", ids, imapx.quoted(target)), "Taşınamadı.")
    return {"ok": True, "target": target}


# ---------------- yazma ----------------

@app.post("/api/upload")
async def upload(request: Request, file: UploadFile = File(...)):
    s = sess(request)
    return await run_in_threadpool(_upload, s, file)


def _upload(s, file):
    name = re.sub(r'[\x00-\x1f\x7f/\\"<>|:*?\u202a-\u202e\u2066-\u2069]', "_", file.filename or "ek").strip(". ")[:180] or "ek"
    data = file.file.read(MAX_ATTACH + 1)
    if len(data) > MAX_ATTACH or store.upload_total(s) + len(data) > 2 * MAX_ATTACH:
        raise MailError("Ekler en fazla 25 MB olabilir.")
    ctype = file.content_type or ""
    if not re.fullmatch(r"[a-z]+/[a-z0-9.+-]{1,100}", ctype) or ctype.startswith(("multipart/", "message/")):
        ctype = "application/octet-stream"
    tok, d = secrets.token_hex(16), store.upload_dir(s)
    (d / f"{tok}.bin").write_bytes(data)
    (d / f"{tok}.json").write_text(json.dumps({"name": name, "type": ctype}))
    return {"token": tok, "name": name, "size": len(data)}


@app.post("/api/upload/from")
async def upload_from(request: Request):
    """Bir iletinin eklerini (iletme, taslağı sürdürme) yeni iletinin eklerine kopyalar."""
    s, d = sess(request), await body(request)
    if type(d.get("uid")) is not int:
        raise MailError("İleti seçilmedi.")
    return await run_in_threadpool(_upload_from, s, imapx.check_folder(d.get("folder")), d["uid"])


def _upload_from(s, folder, uid):
    raw, _ = _raw(s, folder, uid)
    files = imapx.split(raw)[3][:50]
    if store.upload_total(s) + sum(f["size"] for f in files) > 2 * MAX_ATTACH:
        raise MailError("Ekler en fazla 25 MB olabilir.")
    out, d = [], store.upload_dir(s)
    for f in files:
        name, ctype, data = imapx.get_part(raw, f["part"])
        if ctype.startswith(("multipart/", "message/")) or not re.fullmatch(r"[a-z]+/[a-z0-9.+-]{1,100}", ctype):
            ctype = "application/octet-stream"
        tok = secrets.token_hex(16)
        (d / f"{tok}.bin").write_bytes(data)
        (d / f"{tok}.json").write_text(json.dumps({"name": name, "type": ctype}))
        out.append({"token": tok, "name": name, "size": len(data)})
    return {"files": out}


@app.post("/api/upload/delete")
async def upload_delete(request: Request):
    s, d = sess(request), await body(request)
    tok = str(d.get("token"))
    if re.fullmatch(r"[0-9a-f]{32}", tok):
        for ext in ("bin", "json"):
            (store.upload_dir(s) / f"{tok}.{ext}").unlink(missing_ok=True)
    return {"ok": True}


def parse_rcpt(v, what):
    out = []
    for n, a in getaddresses([re.sub(r"[\r\n;]+", ",", str(v or ""))]):
        a = a.strip()
        if not a and not n:
            continue
        loc, at, dom = a.rpartition("@")
        try:
            a = f"{loc}@{dom.encode('idna').decode().lower()}"
        except UnicodeError:
            at = ""
        if not at or not sieve.EMAIL.fullmatch(a):
            raise MailError(f"{what} alanındaki adres geçersiz: {clip(a or n, 80)}")
        out.append({"name": clip(n, 100), "email": a})
    return out


def build(s, d, info, draft=False, at=0):
    """Gönderilecek ya da taslak ileti. (EmailMessage, alıcılar, kişiler)"""
    frm = str(d.get("from") or s["user"]).lower()
    if frm not in info["from"]:
        raise MailError("Bu adresten gönderemezsin.")
    try:
        to, cc, bcc = (parse_rcpt(d.get(k), w) for k, w in (("to", "Kime"), ("cc", "Bilgi"), ("bcc", "Gizli")))
    except MailError:
        if not draft:
            raise
        to, cc, bcc = [], [], []
    everyone = list({p["email"]: p for p in to + cc + bcc}.values())
    if not draft and not everyone:
        raise MailError("En az bir alıcı yaz.")
    if len(everyone) > MAX_RCPT:
        raise MailError(f"Bir iletide en fazla {MAX_RCPT} alıcı olabilir.")
    m = EmailMessage(policy=SMTP_POLICY)
    ad = lambda ps: [Address(p["name"], addr_spec=p["email"]) for p in ps]  # noqa: E731
    m["From"] = Address(clip(prefs(s["user"])["name"] or info["name"], 100), addr_spec=frm)
    for h, ps in (("To", to), ("Cc", cc), ("Bcc", bcc if draft else [])):
        if ps:
            m[h] = ad(ps)
    m["Subject"] = clip(d.get("subject"), 500)
    tz = zone(prefs(s["user"])["tz"])
    m["Date"] = format_datetime(datetime.fromtimestamp(int(at or time.time()), tz).astimezone(tz))
    if d.get("priority") in ("high", "low"):
        m["X-Priority"], m["Importance"] = ("1 (Highest)", "High") if d["priority"] == "high" else ("5 (Lowest)", "Low")
    if d.get("receipt") is True:
        m["Disposition-Notification-To"] = f"<{frm}>"
    m["Message-ID"] = make_msgid(domain=frm.partition("@")[2])
    ids = r"<[^<>\s]{1,480}>"
    irt = str(d.get("in_reply_to") or "")
    if re.fullmatch(ids, irt) and irt.isascii():
        m["In-Reply-To"] = irt
        refs = [r for r in re.findall(ids, str(d.get("references") or "")) if r.isascii() and r != irt][-20:]
        m["References"] = " ".join(refs + [irt])
    if d.get("plain"):
        m.set_content(str(d.get("text") or "")[:2_000_000] or "\n")
    else:
        html = clean.editor_html(str(d.get("html") or "")[:3_000_000])
        m.set_content(clean.html_text(html))
        m.add_alternative(f'<!doctype html><html><body>{html}</body></html>', subtype="html")
    total = 0
    toks = d.get("attachments") or []
    for tok in toks[:50] if isinstance(toks, list) else []:
        if not re.fullmatch(r"[0-9a-f]{32}", str(tok)):
            raise MailError("Ek bulunamadı.")
        f = store.upload_dir(s) / f"{tok}.bin"
        if not f.exists():
            raise MailError("Eklerden birinin süresi dolmuş, yeniden ekle.")
        meta = json.loads(f.with_suffix(".json").read_text())
        data = f.read_bytes()
        total += len(data)
        mt, _, st = meta["type"].partition("/")
        m.add_attachment(data, maintype=mt, subtype=st, filename=meta["name"])
    if total > MAX_ATTACH:
        raise MailError("Ekler toplamda en fazla 25 MB olabilir.")
    return m, everyone, frm


def _append(c, folder, msg, flags):
    typ, data = c.append(imapx.quoted(folder), flags, None, msg if isinstance(msg, bytes) else msg.as_bytes())
    imapx.ok((typ, data), "İleti klasöre kaydedilemedi.")
    m = re.search(rb"APPENDUID \d+ (\d+)", data[0] or b"")
    return int(m.group(1)) if m else 0


def _drop_draft(c, uid):
    if type(uid) is int and uid > 0:
        imapx.select(c, imapx.role_folder(c, "drafts"), True)
        c.uid("STORE", str(uid), "+FLAGS.SILENT", "(\\Deleted)")
        c.uid("EXPUNGE", str(uid))


@app.post("/api/send")
async def send(request: Request):
    d = await body(request)
    return await run_in_threadpool(_send, sess(request), d)


def _smtp_error(code, text):
    t = (text or b"").decode("utf-8", "replace") if isinstance(text, bytes) else str(text)
    low = t.lower()
    if "gonderim kisitlandi" in low:
        return "Kısa sürede çok sayıda ileti gönderildiği için gönderimin geçici olarak durduruldu. Yöneticinle iletişime geç; bu iletileri sen göndermediysen şifreni hemen değiştir."
    if "sinirina ulasildi" in low:
        which = "saatlik" if "saatlik" in low else "günlük"
        n = re.search(r"\((\d+) alici\)", low)
        who = "Alan adının " if "alan adinin" in low else "Kutunun "
        return f"{who}{which} gönderim sınırına ulaşıldı" + (f" ({n.group(1)} alıcı)." if n else ".")
    return f"Posta sunucusu iletiyi kabul etmedi ({code}): {clip(t, 200)}"


class Unreachable(MailError):
    pass


def submit(user, password, frm, rcpt, raw):
    """Posta sunucusuna verir; kabul edilmeyen adresleri döner."""
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=120, local_hostname="webmail.localhost.localdomain") as c:
            c.login(user, password)
            return list(c.sendmail(frm, rcpt, raw))
    except smtplib.SMTPAuthenticationError:
        raise MailError("Gönderim için giriş yapılamadı; oturumu kapatıp yeniden gir.")
    except smtplib.SMTPRecipientsRefused as e:
        a, (code, text) = next(iter(e.recipients.items()))
        raise MailError(f"{a}: " + _smtp_error(code, text))
    except smtplib.SMTPResponseException as e:
        raise MailError(_smtp_error(e.smtp_code, e.smtp_error))
    except (smtplib.SMTPException, OSError):
        raise Unreachable("Posta sunucusuna ulaşılamadı; ileti gönderilmedi.")


def _schedule(s, d, info, at):
    if type(at) is not int or not time.time() + 60 < at < time.time() + 366 * 86400:
        raise MailError("Gönderim zamanı en az 1 dakika sonra, en fazla 1 yıl içinde olmalı.")
    if len(store.jobs(s["user"])) >= 100:
        raise MailError("En fazla 100 planlı ileti olabilir.")
    msg, rcpt, frm = build(s, d, info, at=at)
    bcc = [p["email"] for p in parse_rcpt(d.get("bcc"), "Gizli")]
    store.olay("gonder", id=str(msg["Message-ID"]), user=s["user"], ip=s.get("ip", "-"))
    store.job_add(s, at, str(msg["Subject"]), frm, [p["email"] for p in rcpt], bcc, msg.as_bytes())
    try:
        with imap(s) as c:
            _drop_draft(c, d.get("draft"))
    except (MailError, NoSession):
        pass
    _forget_files(s, d)
    return {"ok": True, "warning": "", "scheduled": at}


def _forget_files(s, d):
    for tok in d.get("attachments") or []:  # build() her birini doğruladı
        for ext in ("bin", "json"):
            (store.upload_dir(s) / f"{tok}.{ext}").unlink(missing_ok=True)


def scheduler():
    while True:
        try:
            while job := store.job_take("id=(SELECT id FROM scheduled WHERE state='wait' AND at<=? ORDER BY at LIMIT 1)",
                                        int(time.time()), state="sending"):
                run_job(job)
        except Exception as e:  # noqa: BLE001 - döngü durursa bekleyen hiçbir ileti gitmez
            print(f"planli gonderim hatasi: {type(e).__name__}: {str(e)[:200]}", flush=True)
        time.sleep(15)


def run_job(job):
    now, pw = int(time.time()), store.job_password(job)
    try:
        raw = store.job_file(job["id"]).read_bytes()
        bad = submit(job["user"], pw, job["frm"], json.loads(job["rcpt"]), raw)
    except Unreachable as e:
        late = now - job["at"] > 6 * 3600
        # at değişmez: yeniden deneme 6 saat boyunca sürer
        store.job_state(job["id"], "failed" if late else "wait", str(e))
        time.sleep(0 if late else 30)
        return
    except (MailError, OSError) as e:
        store.job_state(job["id"], "failed", str(e) if isinstance(e, MailError) else "İleti dosyası okunamadı.")
        return
    try:
        c = imapx.connect(job["user"], pw)
        try:
            _append(c, imapx.role_folder(c, "sent"), raw, "(\\Seen)")
        finally:
            imapx.close(c)
    except (MailError, imapx.imaplib.IMAP4.error, OSError, EOFError) as e:
        print(f"planli ileti gonderildi, Gonderilenler'e yazilamadi: {type(e).__name__}", flush=True)
    if bad:
        store.job_state(job["id"], "failed", "Gönderildi, ama şu adresler kabul edilmedi: " + ", ".join(bad[:10]))
    else:
        store.job_drop(job["id"])


@app.get("/api/scheduled")
def scheduled(request: Request):
    return {"jobs": [{**j, "rcpt": json.loads(j["rcpt"])} for j in store.jobs(sess(request)["user"])]}


@app.post("/api/scheduled")
async def scheduled_op(request: Request):
    d = await body(request)
    return await run_in_threadpool(_scheduled_op, sess(request), d)


def _scheduled_op(s, d):
    """edit: Taslaklar'a geri koyar, delete: siler, now: hemen gönderir."""
    op = d.get("op")
    if op not in ("edit", "delete", "now"):
        raise MailError("Geçersiz işlem.")
    if s["support"] and op == "delete":
        raise MailError("Yönetici oturumunda planlı ileti silinemez.")
    job = store.job_take("id=? AND user=? AND state IN ('wait','failed')", str(d.get("id")), s["user"],
                         state="wait" if op == "now" else "held")
    if not job:
        raise MailError("İleti bulunamadı; gönderilmiş olabilir.")
    if op == "now":
        store.job_state(job["id"], "wait", at=int(time.time()))
        return {"ok": True}
    uid = 0
    if op == "edit":
        try:
            raw, bcc = store.job_file(job["id"]).read_bytes(), json.loads(job["bcc"])
            if bcc:
                raw = ("Bcc: " + ",\r\n ".join(bcc) + "\r\n").encode() + raw
            with imap(s) as c:
                uid = _append(c, imapx.role_folder(c, "drafts"), raw, "(\\Draft \\Seen)")
        except (MailError, NoSession, OSError):
            store.job_state(job["id"], "failed", "Taslaklara taşınamadı.")
            raise
    store.job_drop(job["id"])
    return {"ok": True, "uid": uid}


def _send(s, d):
    info = helper("webmail_info", username=s["user"])
    if d.get("at"):
        return _schedule(s, d, info, d["at"])
    msg, rcpt, frm = build(s, d, info)
    store.olay("gonder", id=str(msg["Message-ID"]), user=s["user"], ip=s.get("ip", "-"))
    refused = submit(s["user"], s["password"], frm, [p["email"] for p in rcpt], msg.as_bytes())
    # Buradan sonrası gönderimi geri alamaz: sorun çıkarsa hata değil uyarı döner (yoksa kullanıcı iki kez gönderir)
    warn = ""
    if refused:
        warn = "Şu adreslere gönderilemedi: " + ", ".join(refused[:10])
    try:
        with imap(s) as c:
            _append(c, imapx.role_folder(c, "sent"), msg, "(\\Seen)")
            _drop_draft(c, d.get("draft"))
            src = d.get("source")
            if isinstance(src, dict) and type(src.get("uid")) is int:
                imapx.select(c, src.get("folder"), True)
                c.uid("STORE", str(src["uid"]), "+FLAGS.SILENT",
                      "($Forwarded)" if src.get("kind") == "forward" else "(\\Answered)")
    except (MailError, NoSession) as e:
        warn = (warn + " " if warn else "") + f"İleti gönderildi ama Gönderilenler'e kaydedilemedi: {e}"
    store.remember(s["user"], rcpt)
    _forget_files(s, d)
    return {"ok": True, "warning": warn}


@app.post("/api/draft")
async def draft(request: Request):
    d = await body(request)
    return await run_in_threadpool(_draft, sess(request), d)


def _draft(s, d):
    msg, _, _ = build(s, d, helper("webmail_info", username=s["user"]), draft=True)
    with imap(s) as c:
        uid = _append(c, imapx.role_folder(c, "drafts"), msg, "(\\Draft \\Seen)")
        _drop_draft(c, d.get("draft"))
    return {"uid": uid}


@app.post("/api/draft/delete")
async def draft_delete(request: Request):
    s, d = sess(request), await body(request)

    def go():
        with imap(s) as c:
            _drop_draft(c, d.get("uid"))
    await run_in_threadpool(go)
    return {"ok": True}


# ---------------- kişiler, ayarlar, kurallar ----------------

@app.get("/api/contacts")
def contacts(request: Request, q: str = "", limit: int = 500):
    return {"contacts": store.contacts(sess(request)["user"], q[:100], min(max(limit, 1), 2000))}


@app.post("/api/contacts")
async def contact_save(request: Request):
    s, d = sess(request), await body(request)
    addr = str(d.get("email") or "").strip().lower()
    if not sieve.EMAIL.fullmatch(addr):
        raise MailError("Geçersiz e-posta adresi.")
    if d.get("delete") is True:
        store.delete_contact(s["user"], addr)
    else:
        if len(store.contacts(s["user"], limit=5000)) >= 5000:
            raise MailError("En fazla 5000 kişi kaydedilebilir.")
        store.save_contact(s["user"], addr, clip(d.get("name"), 100), pim.contact(d))
    return {"ok": True}


@app.post("/api/settings")
async def settings_save(request: Request):
    s, d = sess(request), await body(request)
    old = prefs(s["user"])
    d = {**old, **{k: v for k, v in d.items() if k in DEFAULTS}}  # yalnızca gönderilen alanlar değişir
    sigs = [{"name": clip(x.get("name"), 60) or "İmza", "html": clean.editor_html(str(x.get("html") or "")[:20000])}
            for x in (d["sigs"] if isinstance(d["sigs"], list) else [])[:20] if isinstance(x, dict)]
    cal = d["cal"] if isinstance(d["cal"], dict) else {}
    hour = lambda v, x: v if type(v) is int and 0 <= v <= 24 else x  # noqa: E731
    a, b = hour(cal.get("from"), 8), hour(cal.get("to"), 18)
    cats = d["cats"] if isinstance(d["cats"], dict) else {}
    p = {"name": clip(d["name"], 100), "signature": "", "sigs": sigs, "page": pim.pick(d["page"], (25, 50, 100), 50),
         "theme": pim.pick(d["theme"], ("auto", "light", "dark"), "auto"), "delay": pim.pick(d["delay"], (0, 5, 10, 30), 5),
         "sort": pim.pick(d["sort"], tuple(imapx.SORTS), "date"), "tz": d["tz"] if zone(d["tz"]) else "",
         "cats": {c: clip(cats.get(c), 40) for c in imapx.CATS if clip(cats.get(c), 40)},
         "cal": {"view": pim.pick(cal.get("view"), ("month", "week", "day", "agenda"), "week"), "from": min(a, b), "to": max(a, b),
                 "weekend": cal.get("weekend") is not False, "remind": pim.pick(cal.get("remind"), pim.REMIND, 15)},
         **{k: d[k] is True for k in ("images", "preview", "receipt", "notify", "asc")}}
    store.save_settings(s["user"], {**store.settings(s["user"]), **p})
    p["name"] = p["name"] or old["name"]
    return {"settings": p}


# ---------------- takvim, görev, not, içe / dışa aktarma ----------------

@app.get("/api/items")
def items(request: Request, kind: str):
    if kind not in pim.KINDS:
        raise MailError("Geçersiz istek.")
    return {"items": store.items(sess(request)["user"], kind)}


@app.post("/api/items")
async def item_save(request: Request):
    s, d = sess(request), await body(request)
    kind, iid = d.get("kind"), d.get("id") or 0
    x = pim.normalize(kind, d)
    if type(iid) is not int:
        raise MailError("Geçersiz istek.")
    if not iid and store.item_count(s["user"]) >= pim.MAX_ITEMS:
        raise MailError(f"En fazla {pim.MAX_ITEMS} kayıt tutulabilir.")
    got = store.save_item(s["user"], kind, x, iid)
    if not got:
        raise MailError("Kayıt bulunamadı; silinmiş olabilir.")
    return {"item": {**x, "id": got}}


@app.post("/api/items/delete")
async def item_delete(request: Request):
    s, d = sess(request), await body(request)
    ids = d.get("ids")
    if d.get("kind") not in pim.KINDS or not isinstance(ids, list) or len(ids) > pim.MAX_ITEMS or any(type(i) is not int for i in ids):
        raise MailError("Geçersiz istek.")
    store.delete_items(s["user"], d["kind"], ids)
    return {"ok": True}


@app.get("/api/export")
def export(request: Request, kind: str):
    u = sess(request)["user"]
    if kind == "event":
        return download("takvim.ics", pim.to_ics(store.items(u, "event")).encode(), "text/calendar")
    if kind == "contact":
        people = [p for p in store.contacts(u, limit=5000) if p["saved"]]
        return download("kisiler.vcf", pim.to_vcf([{**pim.contact({}), **p} for p in people]).encode(), "text/vcard")
    raise MailError("Geçersiz istek.")


@app.post("/api/import")
async def import_(request: Request):
    d = await body(request)
    return await run_in_threadpool(_import, sess(request), d)


def _import(s, d):
    u, src = s["user"], str(d.get("text") or "")
    if d.get("kind") == "event":
        new, bad, simple = pim.from_ics(src, zone(prefs(u)["tz"]))
        have = {(e["title"], e["start"], e["end"]) for e in store.items(u, "event")}
        fresh = [e for e in new if (e["title"], e["start"], e["end"]) not in have]
        if store.item_count(u) + len(fresh) > pim.MAX_ITEMS:
            raise MailError(f"En fazla {pim.MAX_ITEMS} kayıt tutulabilir.")
        for e in fresh:
            store.save_item(u, "event", e)
        return {"added": len(fresh), "same": len(new) - len(fresh), "skipped": bad, "simplified": simple}
    if d.get("kind") == "contact":
        people = pim.from_people(src)
        good = [p for p in people if sieve.EMAIL.fullmatch(str(p.get("email", "")).lower())]
        have = {c["email"] for c in store.contacts(u, limit=5000) if c["saved"]}
        fresh = {p["email"].lower(): p for p in good if p["email"].lower() not in have}
        if len(have) + len(fresh) > 5000:
            raise MailError("En fazla 5000 kişi kaydedilebilir.")
        for a, p in fresh.items():
            store.save_contact(u, a, clip(p.get("name"), 100), pim.contact(p))
        return {"added": len(fresh), "same": len(good) - len(fresh), "skipped": len(people) - len(good), "simplified": 0}
    raise MailError("Geçersiz istek.")


# ---------------- başka sunucudan posta taşıma ----------------

@app.get("/api/move")
def move_status(request: Request):
    return move_view(sess(request))


def move_view(s):
    j = store.imp_get(s["user"])
    if not j:
        return {"job": None}
    keys = ("name", "to", "role", "on", "total", "copied", "same", "bad", "bytes", "now", "fin")
    return {"job": {**{k: j[k] for k in ("state", "host", "tls", "loose", "login", "error", "updated")},
                    "folders": [{k: f.get(k) for k in keys} for f in json.loads(j["folders"])], "errors": json.loads(j["errors"])}}


@app.post("/api/move")
async def move_op(request: Request):
    d = await body(request)
    return await run_in_threadpool(_move_op, sess(request), d)


def _move_op(s, d):
    """connect: bağlanıp klasörleri okur, start: seçilenleri taşımaya başlar, stop: durdurur, clear: sonucu kaldırır."""
    op, j = d.get("op"), store.imp_get(s["user"])
    if op == "connect":
        host, user, pw = str(d.get("host") or "").strip().lower().rstrip("."), str(d.get("login") or "").strip(), str(d.get("password") or "")
        if not 1 <= len(user) <= 320 or not 1 <= len(pw) <= 512 or re.search(r"[\x00-\x1f\x7f]", user + pw):
            raise MailError("Eski kutunun kullanıcı adını ve şifresini yaz.")
        name = host or (user.rpartition("@")[2].lower() if "@" in user else "")
        if len(name) > 253 or not re.fullmatch(r"([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9])?\.)+[a-z0-9][a-z0-9-]{0,61}", name):
            raise MailError("IMAP sunucusunun adını yaz (örn. mail.alanadi.com).")
        if d.get("tls") not in importer.PORTS:
            raise MailError("Geçersiz istek.")
        key = [("mv:" + s["user"], 12)]
        if throttled(key):
            raise MailError("Çok fazla bağlantı denemesi. 15 dakika sonra tekrar dene.")
        throttled(key, add=True)
        if not store.imp_new(s, host, d["tls"], d.get("loose") is True, user, pw):
            raise MailError("Süren bir taşıma var; önce onu durdur.")
    elif op == "start":
        on = d.get("folders")
        if not j or j["state"] != "ready":
            raise MailError("Bağlantının süresi dolmuş; yeniden bağlan.")
        fs = json.loads(j["folders"])
        if not isinstance(on, list) or not on or any(type(i) is not int or not 0 <= i < len(fs) for i in on):
            raise MailError("En az bir klasör seç.")
        for i, f in enumerate(fs):
            f["on"] = i in on
        store.imp_set(j["id"], "ready", state="wait", tries=0, at=0, folders=json.dumps(fs))
    elif op == "stop":
        if j:
            store.imp_end(j["id"], "stopped")
    elif op == "clear":
        store.q("DELETE FROM imports WHERE user=? AND state NOT IN ('wait','run')", s["user"])
    else:
        raise MailError("Geçersiz işlem.")
    return move_view(s)


@app.get("/api/rules")
def rules(request: Request):
    return {"rules": sieve.normalize(store.settings(sess(request)["user"]).get("rules"))}


@app.post("/api/rules")
async def rules_save(request: Request):
    d = await body(request)
    return await run_in_threadpool(_rules_save, sess(request), d)


@app.post("/api/sender")
async def sender(request: Request):
    """Göndericiye güven / engelle (listeler birbirini dışlar)."""
    s, d = sess(request), await body(request)
    addr, op = str(d.get("email") or "").strip().lower(), d.get("op")
    if op not in ("trust", "block", "clear") or not sieve.EMAIL.fullmatch(addr):
        raise MailError("Geçersiz istek.")
    r = sieve.normalize(store.settings(s["user"]).get("rules"))
    for k in ("trusted", "blocked"):
        r[k] = [a for a in r[k] if a != addr]
    if op != "clear":
        r["trusted" if op == "trust" else "blocked"].append(addr)
    return await run_in_threadpool(_rules_save, s, r)


def _rules_save(s, d):
    old = store.settings(s["user"]).get("rules") or {}
    r = sieve.normalize({**{k: old.get(k) for k in ("trusted", "blocked")}, **d})
    if s["user"] in r["forward"]["to"]:
        raise MailError("Kutu kendisine yönlendirilemez.")
    old_f = sieve.normalize({"forward": old.get("forward")})["forward"]
    if r["forward"]["on"] and not (old_f["on"] and set(r["forward"]["to"]) <= set(old_f["to"])):
        if s["support"]:
            raise MailError("Yönetici oturumunda yönlendirme eklenemez.")
        helper("webmail_forward", username=s["user"], password=proof(s, d), to=r["forward"]["to"])
    info = helper("webmail_info", username=s["user"])
    c = sieve.Client(s["user"], s["password"])
    try:
        c.put(sieve.script(r, info["from"]))
    finally:
        c.close()
    store.save_settings(s["user"], {**store.settings(s["user"]), "rules": r})
    return {"rules": r}


@app.post("/api/password")
async def password(request: Request):
    d = await body(request)
    return await run_in_threadpool(_password, sess(request), d)


def _password(s, d):
    new = str(d.get("password") or "")
    key = helper("webmail_password", username=s["user"], current=str(d.get("current") or ""), password=new)["key"] or new
    store.new_password(s["user"], key, s)
    _settle(s["user"], key)
    return {"ok": True}
