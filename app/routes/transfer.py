"""Sunucu aktarımı: kaynak API'si (/api/v1/transfer/..., aktarım koduyla) ve yönetici sayfaları (/transfer)."""
import json
import time

from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

import accounts as A
import transfer as T
from core import PANEL_DOMAIN, audit, call, ip_of, need, put_secret, q, redirect, render
from helper_client import stream
from routes.auth import confirm_password

router = APIRouter()
DEST = "/transfer"


# ---------------- kaynak API'si ----------------

def _err(status, msg):
    return JSONResponse({"ok": False, "error": msg}, status_code=status)


def _log(row, request, action, detail=""):
    q("INSERT INTO audit(ts,admin,ip,action,detail) VALUES(?,?,?,?,?)",
      (int(time.time()), f"{row['created_by']} (aktarım kodu)"[:64], ip_of(request), action, detail[:500]))


def _s(b, k):
    return str(b.get(k) or "")[:300]


def _answer(row, request, what, b):
    if what == "manifest":
        _log(row, request, "transfer_list")
        return T.manifest()
    if what == "accounts":
        names = b.get("names") if isinstance(b.get("names"), list) else []
        _log(row, request, "transfer_accounts", ", ".join(map(str, names)))
        return T.export_accounts(map(str, names))
    if what == "site":
        _log(row, request, "transfer_site", _s(b, "domain"))
        return call("xfer_site", domain=_s(b, "domain"))
    if what == "mail":
        _log(row, request, "transfer_mail", _s(b, "domain"))
        return call("xfer_mail", domain=_s(b, "domain"))
    return call("xfer_webmail", box=_s(b, "box"))


@router.post("/api/v1/transfer/{what}")
async def api(request: Request, what: str):
    if what not in ("manifest", "accounts", "site", "mail", "webmail", "stream"):
        return _err(404, "bilinmeyen istek")
    row, err = await run_in_threadpool(T.code_auth, request.headers.get("authorization"), ip_of(request))
    if not row:
        return _err(403, err)
    try:
        b = json.loads(await request.body() or b"{}")
        if not isinstance(b, dict):
            raise ValueError
    except ValueError:
        return _err(400, "gövde geçerli JSON olmalı")
    try:
        if what != "stream":
            return JSONResponse({"ok": True, "data": await run_in_threadpool(_answer, row, request, what, b)})
        gen = await run_in_threadpool(stream, "xfer_stream", kind=_s(b, "kind"), domain=_s(b, "domain"), name=_s(b, "name"), box=_s(b, "box"))
    except (RuntimeError, OSError) as e:
        return _err(422, str(e))
    # nginx yanıtı diske biriktirmesin: veri doğrudan karşı sunucuya akar
    return StreamingResponse(gen, media_type="application/octet-stream", headers={"X-Accel-Buffering": "no"})


# ---------------- sayfalar (yalnızca yönetici) ----------------

def _admin(request, csrf=None):
    return need(request, csrf)   # core.authorize: /transfer müşteri ve bayi listelerinde yok


@router.get("/transfer")
def page(request: Request):
    u = _admin(request)
    err, w, src = "", None, []
    try:
        w, src = call("xfer_waiting"), call("xfer_sources")
        if not w["busy"]:
            T.tidy()
    except (RuntimeError, OSError) as e:
        err = str(e)
    return render(request, "transfer.html", u, w=w, sources=src, codes=T.codes(), hours=T.HOURS, err=err)


@router.post("/transfer/code")
def code(request: Request, csrf: str = Form(""), current: str = Form(""), hours: str = Form("24"), ip: str = Form("")):
    u = _admin(request, csrf)
    err = confirm_password(request, u, current)
    if err:
        return redirect(DEST, err=err)
    base = f"https://{PANEL_DOMAIN}" if PANEL_DOMAIN and request.url.hostname != "127.0.0.1" else str(request.base_url).rstrip("/")
    try:
        c = T.code_create(u, base, int(hours) if hours.isdigit() else 0, ip)
    except A.AccountError as e:
        return redirect(DEST, err=str(e))
    audit(u["username"], request, "transfer_code_create", f"{hours} saat {ip}")
    sid = put_secret(u, {"title": "Aktarım kodu hazır", "items": [
        ("Kod", c), ("Kullanımı", "Diğer sunucunun panelinde Sunucu aktarımı sayfasına yapıştır."),
        ("Dikkat", "Bu kod süresi dolana kadar bütün siteleri, postaları ve müşteri hesaplarını okuyabilir. Kimseyle paylaşma.")]})
    return redirect(DEST, ok="Aktarım kodu oluşturuldu", secret=sid)


@router.post("/transfer/code/{kid}/delete")
def code_delete(request: Request, kid: str, csrf: str = Form("")):
    u = _admin(request, csrf)
    T.code_delete(kid)
    audit(u["username"], request, "transfer_code_delete", kid)
    return redirect(DEST, ok="Kod iptal edildi")


@router.post("/transfer/connect")
def connect(request: Request, csrf: str = Form(""), code: str = Form("")):
    u = _admin(request, csrf)
    try:
        r = call("xfer_connect", code=code)
    except (RuntimeError, OSError) as e:
        audit(u["username"], request, "transfer_connect:HATA", str(e))
        return redirect(DEST, err=str(e))
    audit(u["username"], request, "transfer_connect", r["host"])
    return redirect(f"/transfer/from/{r['id']}")


@router.post("/transfer/from/{sid}/forget")
def forget(request: Request, sid: str, csrf: str = Form("")):
    u = _admin(request, csrf)
    try:
        call("xfer_forget", id=sid)
    except (RuntimeError, OSError) as e:
        return redirect(DEST, err=str(e))
    audit(u["username"], request, "transfer_forget", sid)
    return redirect(DEST, ok="Bağlantı kaldırıldı")


@router.get("/transfer/from/{sid}")
def choose(request: Request, sid: str):
    u = _admin(request)
    try:
        m = call("xfer_manifest", id=sid)
    except (RuntimeError, OSError) as e:
        return redirect(DEST, err=str(e))
    for a in m["accounts"]:
        a["state"] = T.account_state(a)
    return render(request, "transfer_choose.html", u, m=m)


@router.post("/transfer/from/{sid}")
async def start(request: Request, sid: str):
    form = await request.form()
    u = await run_in_threadpool(_admin, request, str(form.get("csrf", "")))
    pick = {k: [str(v) for v in form.getlist(k)] for k in ("site", "mail", "account")}
    return await run_in_threadpool(_start, request, u, sid, pick)


def _start(request, u, sid, pick):
    here = f"/transfer/from/{sid}"
    try:
        m = call("xfer_manifest", id=sid)
        ok = lambda items, names: [x["domain"] for x in items if x["domain"] in names and x["state"] in ("new", "resync")]  # noqa: E731
        sites, mails = ok(m["sites"], pick["site"]), ok(m["mails"], pick["mail"])
        if not sites and not mails and not pick["account"]:
            return redirect(here, err="Aktarılacak en az bir şey seç")
        if call("xfer_waiting")["busy"]:
            return redirect(DEST, err="Süren bir aktarım var; bitmesini bekle")
        notes = []
        if pick["account"]:
            rows = call("xfer_accounts", id=sid, names=pick["account"])["accounts"]
            notes = T.import_accounts([r for r in rows if r.get("username") in pick["account"]],
                                      {("site", d) for d in sites} | {("maildomain", d) for d in mails})
            audit(u["username"], request, "transfer_accounts_in", f"{m['host']}: {', '.join(pick['account'])}")
        if not sites and not mails:
            return redirect(DEST, ok=("Hesaplar alındı. " + "; ".join(notes))[:390])
        audit(u["username"], request, "transfer_start", f"{m['host']}: {', '.join(sites + mails)}")
        r = call("xfer_start", id=sid, sites=sites, mails=mails)
        return redirect(f"/jobs/{r['job']}", ok=("Aktarım başladı. " + "; ".join(notes))[:390])
    except (RuntimeError, OSError) as e:
        audit(u["username"], request, "transfer_start:HATA", str(e))
        return redirect(here, err=str(e))


@router.post("/transfer/activate")
def activate(request: Request, csrf: str = Form(""), domain: str = Form("")):
    u = _admin(request, csrf)
    try:
        call("xfer_activate", domain=domain)
    except (RuntimeError, OSError) as e:
        return redirect(DEST, err=str(e))
    audit(u["username"], request, "transfer_activate", domain)
    return redirect(DEST, ok=f"{domain} devreye alındı")
