"""İmzalı log arşivi sayfası (yalnızca yönetici)."""
import datetime as dt

from fastapi import APIRouter, Form, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from core import act, audit, call, clean_spool, need, redirect, render, spool_path

router = APIRouter()
DEST = "/logarchive"


def _show(request, u, err="", typed=None):
    a, e = None, ""
    try:
        a = call("logarc_get", limit=1000 if request.query_params.get("all") == "1" else 31)
        if typed:
            a["conf"].update(enabled=typed["enabled"], keep_days=typed["keep_days"], remote=typed["remote"])
            a["conf"]["tsa"].update(enabled=typed["tsa"]["enabled"], user=typed["tsa"]["user"])
    except (RuntimeError, OSError) as x:
        e = str(x)
    y = (dt.date.today() - dt.timedelta(days=1)).isoformat()
    return render(request, "logarchive.html", u, _status=400 if err else 200, a=a, yesterday=y, err=err or e or None)


@router.get("/logarchive")
def page(request: Request):
    return _show(request, need(request))


@router.post("/logarchive")
async def save(request: Request):
    form = await request.form()
    u = await run_in_threadpool(need, request, str(form.get("csrf", "")))
    g = lambda k, d="": str(form.get(k, d)).strip()  # noqa: E731
    p = {"enabled": g("enabled") == "1", "remote": g("remote") == "1", "keep_days": g("keep_days", "730") or "730",
         "tsa": {"enabled": g("tsa_enabled") == "1", "user": g("tsa_user"), "password": str(form.get("tsa_password", ""))}}

    def work():
        try:
            call("logarc_save", **p)
        except (RuntimeError, OSError) as e:
            audit(u["username"], request, "logarc_save:HATA", str(e))
            return _show(request, u, f"{e}. Diğer alanlar korundu; parolayı yeniden yaz." if p["tsa"]["password"] else str(e), p)
        audit(u["username"], request, "logarc_save", f"arşiv={'açık' if p['enabled'] else 'kapalı'} damga={'açık' if p['tsa']['enabled'] else 'kapalı'} "
              f"harici={'açık' if p['remote'] else 'kapalı'} {p['keep_days']} gün")
        return redirect(DEST, ok="Log arşivi ayarları kaydedildi.")
    return await run_in_threadpool(work)


@router.post("/logarchive/test")
def test(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    try:
        r = call("logarc_test")
    except (RuntimeError, OSError) as e:
        return redirect(DEST, err=str(e))
    audit(u["username"], request, "logarc_test", "")
    return redirect(DEST, ok=f"Kamu SM hesabı çalışıyor. Kalan damga hakkı: {r['credits']}")


@router.post("/logarchive/run")
def run_now(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "logarc_run", "", "", DEST)


@router.post("/logarchive/verify")
def verify(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "logarc_verify", "", "", DEST)


@router.post("/logarchive/export")
async def export(request: Request):
    form = await request.form()
    u = await run_in_threadpool(need, request, str(form.get("csrf", "")))
    p = {k: str(form.get(k, "")).strip() for k in ("from", "to", "ip", "text")}
    p["full"] = form.get("full") == "1"
    detail = f"{p['from']} - {p['to']} ip={p['ip']} {p['text']}{' paketlerle' if p['full'] else ''}"
    return await run_in_threadpool(lambda: act(request, u, "logarc_export", detail, "", DEST, **p))


@router.get("/logarchive/export/{jid}")
def download(request: Request, jid: str):
    u = need(request)
    clean_spool()
    try:
        j = call("job_get", id=jid)
    except (RuntimeError, OSError) as e:
        return redirect(DEST, err=str(e))
    r = j.get("result") or {}
    if j.get("kind") != "logexport" or not r.get("token"):
        return redirect(DEST, err="Dışa aktarma hazır değil")
    p = spool_path(r["token"])
    if not p.exists():
        return redirect(DEST, err="Dosyanın süresi doldu ya da indirildi; yeniden oluştur")
    audit(u["username"], request, "logarc_download", r["name"])
    return FileResponse(p, filename=r["name"], media_type="application/zip", background=BackgroundTask(lambda: p.unlink(missing_ok=True)))
