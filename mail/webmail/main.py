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
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from email.utils import formatdate, getaddresses, make_msgid
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import FastAPI, File, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

import clean
import imapx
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
    threading.Thread(target=store.janitor, daemon=True).start()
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
        cap = MAX_ATTACH + 1024 * 1024 if request.url.path == "/api/upload" else MAX_JSON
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
    h["Cache-Control"] = "no-cache" if request.url.path.startswith("/static/") else "no-store"
    return resp


@app.exception_handler(MailError)
async def mail_error(request, e):
    return JSONResponse({"error": str(e)}, 401 if isinstance(e, AuthError) else 400)


class NoSession(Exception):
    pass


@app.exception_handler(NoSession)
async def no_session(request, e):
    return JSONResponse({"error": "Oturum kapandı, yeniden giriş yap.", "login": True}, 401)


def sess(request):
    s = store.get_session(request.cookies.get(COOKIE))
    if not s:
        raise NoSession()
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
    try:
        imapx.close(imapx.connect(user, pw))
    except AuthError as e:
        throttled(keys, add=True)
        print(f"hostpanel webmail login failed ip={ip} user={user}", flush=True)
        return JSONResponse({"error": str(e)}, 401)
    throttled(keys[:1], clear=True)
    old = store.get_session(request.cookies.get(COOKIE))
    if old:
        store.drop(old["id"])
    long = d.get("remember") is True
    tok = store.new_session(user, pw, long, ip, request.headers.get("user-agent", ""))
    r = JSONResponse({"ok": True})
    r.set_cookie(COOKIE, tok, max_age=store.LONG_AGE if long else None, path="/", secure=True, httponly=True,
                 samesite="strict")
    return r


@app.post("/logout")
def logout(request: Request):
    s = store.get_session(request.cookies.get(COOKIE))
    if s:
        store.drop(s["id"])
    r = JSONResponse({"ok": True})
    r.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return r


# ---------------- okuma ----------------

DEFAULTS = {"name": "", "signature": "", "page": 50, "images": False, "theme": "auto"}


def prefs(user):
    return {**DEFAULTS, **{k: v for k, v in store.settings(user).items() if k in DEFAULTS}}


@app.get("/api/me")
def me(request: Request):
    s = sess(request)
    info = helper("webmail_info", username=s["user"])
    with imap(s) as c:
        qt = imapx.quota(c)
    p = prefs(s["user"])
    p["name"] = p["name"] or info["name"]
    return {"user": s["user"], "from": info["from"], "sent_today": info["sent_today"], "limit": info["limit"],
            "quota": qt, "settings": p, "max_attach": MAX_ATTACH}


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
    with imap(s) as c:
        special = {f["name"]: f["role"] for f in imapx.folders(c) if f["role"]}
        if op == "create":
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
            c.unsubscribe(imapx.quoted(name))
            c.subscribe(imapx.quoted(new))
        elif op == "delete":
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
def messages(request: Request, folder: str = "INBOX", page: int = 1, q: str = "", filter: str = ""):
    s = sess(request)
    size = prefs(s["user"])["page"]
    with imap(s) as c:
        imapx.select(c, folder)
        uids = imapx.search(c, q, filter)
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
    raw, flags = _raw(s, folder, uid, True)
    msg, html, text, files, _ = imapx.split(raw)
    blocked = clean.message_html(html, {}, False)[1] if html else 0
    auth = " ".join(str(x) for x in msg.get_all("Authentication-Results") or [])[:2000].lower()
    res = {k: (re.search(rf"\b{k}=(\w+)", auth) or [None, ""])[1] for k in ("spf", "dkim", "dmarc")}
    shown = [{k: f[k] for k in ("part", "name", "type", "size")} for f in files
             if not (f["inline"] and html and f["cid"] in html)]
    refs = re.sub(r"\s+", " ", str(msg.get("References") or msg.get("In-Reply-To") or "")).strip()
    return {"uid": uid, "folder": folder, "subject": imapx.header(msg.get("Subject")),
            "from": imapx.addrs(msg.get_all("From") or []), "to": imapx.addrs(msg.get_all("To") or []),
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
def view(request: Request, folder: str, uid: int, images: int = 0):
    """İletinin gövdesi: kum havuzlu çerçevede gösterilir, betik çalışamaz, uzak içerik izin verilmedikçe yüklenmez."""
    s = sess(request)
    show = bool(images) or prefs(s["user"])["images"]
    raw, _ = _raw(s, folder, uid)
    _, html, text, _, cids = imapx.split(raw)
    inner = clean.message_html(html, cids, show, imapx.part_bytes)[0] if html else clean.text_html(text)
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


# ---------------- toplu işlemler ----------------

@app.post("/api/action")
async def action(request: Request):
    d = await body(request)
    return await run_in_threadpool(_action, sess(request), d)


def _action(s, d):
    uids = d.get("uids")
    if not isinstance(uids, list) or not 1 <= len(uids) <= 1000 or not all(type(u) is int and 0 < u < 2 ** 32 for u in uids):
        raise MailError("İleti seçilmedi.")
    ids, op, folder = ",".join(map(str, uids)), d.get("op"), imapx.check_folder(d.get("folder"))
    flags = {"read": ("+", "\\Seen"), "unread": ("-", "\\Seen"), "flag": ("+", "\\Flagged"), "unflag": ("-", "\\Flagged")}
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


def build(s, d, info, draft=False):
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
    m["Date"] = formatdate(localtime=True)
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
    typ, data = c.append(imapx.quoted(folder), flags, None, msg.as_bytes())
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
    if "sinirina ulasildi" in low:
        which = "saatlik" if "saatlik" in low else "günlük"
        n = re.search(r"\((\d+) alici\)", low)
        who = "Alan adının " if "alan adinin" in low else "Kutunun "
        return f"{who}{which} gönderim sınırına ulaşıldı" + (f" ({n.group(1)} alıcı)." if n else ".")
    return f"Posta sunucusu iletiyi kabul etmedi ({code}): {clip(t, 200)}"


def _send(s, d):
    info = helper("webmail_info", username=s["user"])
    msg, rcpt, frm = build(s, d, info)
    refused = {}
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=120, local_hostname="webmail.localhost.localdomain") as c:
            c.login(s["user"], s["password"])
            refused = c.sendmail(frm, [p["email"] for p in rcpt], msg.as_bytes())
    except smtplib.SMTPAuthenticationError:
        raise MailError("Gönderim için giriş yapılamadı; oturumu kapatıp yeniden gir.")
    except smtplib.SMTPRecipientsRefused as e:
        a, (code, text) = next(iter(e.recipients.items()))
        raise MailError(f"{a}: " + _smtp_error(code, text))
    except smtplib.SMTPResponseException as e:
        raise MailError(_smtp_error(e.smtp_code, e.smtp_error))
    except (smtplib.SMTPException, OSError):
        raise MailError("Posta sunucusuna ulaşılamadı; ileti gönderilmedi.")
    # Buradan sonrası gönderimi geri alamaz: sorun çıkarsa hata değil uyarı döner (yoksa kullanıcı iki kez gönderir)
    warn = ""
    if refused:
        warn = "Şu adreslere gönderilemedi: " + ", ".join(list(refused)[:10])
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
    for tok in d.get("attachments") or []:  # build() her birini doğruladı
        for ext in ("bin", "json"):
            (store.upload_dir(s) / f"{tok}.{ext}").unlink(missing_ok=True)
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
        store.save_contact(s["user"], addr, clip(d.get("name"), 100))
    return {"ok": True}


@app.post("/api/settings")
async def settings_save(request: Request):
    s, d = sess(request), await body(request)
    p = {"name": clip(d.get("name"), 100), "signature": clean.editor_html(str(d.get("signature") or "")[:20000]),
         "page": d.get("page") if d.get("page") in (25, 50, 100) else 50, "images": d.get("images") is True,
         "theme": d.get("theme") if d.get("theme") in ("auto", "light", "dark") else "auto"}
    store.save_settings(s["user"], {**store.settings(s["user"]), **p})
    return {"settings": p}


@app.get("/api/rules")
def rules(request: Request):
    return {"rules": sieve.normalize(store.settings(sess(request)["user"]).get("rules"))}


@app.post("/api/rules")
async def rules_save(request: Request):
    d = await body(request)
    return await run_in_threadpool(_rules_save, sess(request), d)


def _rules_save(s, d):
    r = sieve.normalize(d)
    if s["user"] in r["forward"]["to"]:
        raise MailError("Kutu kendisine yönlendirilemez.")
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
    helper("webmail_password", username=s["user"], current=str(d.get("current") or ""), password=new)
    # Dovecot kullanıcı dosyasını en geç bir saniye sonra yeniden okur; yeni şifre çalışana kadar bekle
    for _ in range(4):
        time.sleep(1.1)
        try:
            imapx.close(imapx.connect(s["user"], new))
            break
        except MailError:
            continue
    store.new_password(s, new)
    return {"ok": True}
