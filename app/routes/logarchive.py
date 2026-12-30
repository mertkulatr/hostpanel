"""İmzalı log arşivi sayfası (yalnızca yönetici)."""
import datetime as dt
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

import accounts as A
from core import act, audit, call, clean_spool, need, redirect, render, spool_path

router = APIRouter()
DEST = "/logarchive"
VIEWS = {"oturum": ("Panel girişleri", "user"), "dosya": ("Dosya işlemleri", "folder"), "ftp": ("FTP", "upload"), "eposta": ("E-posta oturumları", "mail"),
         "mesaj": ("E-posta iletileri", "file"), "sistem": ("Sistem iletileri", "settings"), "islem": ("Panel işlemleri", "list")}
ACTION_NAMES = {
    "file_create": "Dosya oluşturdu", "file_touch": "Dosya oluşturdu", "file_write": "Dosyayı değiştirdi", "file_upload": "Yeni dosya yükledi",
    "file_overwrite": "Dosyanın üzerine yükledi", "file_download": "Dosya indirdi", "file_delete": "Sildi", "file_rmdir": "Klasör sildi", "file_mkdir": "Klasör oluşturdu",
    "file_rename": "Adını değiştirdi", "file_move": "Taşıdı", "file_copy": "Kopyaladı", "file_chmod": "İzin değiştirdi", "file_extract": "Arşiv açtı",
    "file_compress": "Arşiv oluşturdu", "login": "Giriş", "destek": "Yönetici girişi", "teslim": "Teslim"}
SYS_KINDS = {"kutu": "Kutuya bildirim", "dogrulama": "Doğrulama kodu", "sifirlama": "Şifre sıfırlama", "guvenlik": "Güvenlik uyarısı", "test": "Deneme", "ssl": "SSL", "disk": "Disk",
             "service": "Servis", "usage": "Kaynak kullanımı", "memory": "Bellek", "backup": "Yedek", "quota": "Disk kotası", "mail": "Gönderim sınırı", "spam": "Ani gönderim",
             "attack": "Saldırı", "logarc": "Log arşivi", "update": "Güncelleme", "login": "Panel girişi", "site": "Site erişimi", "mailbox": "Kutu doluluğu", "maillimit": "Gönderim kısıtı"}


def event_args(request, views, default):
    g = lambda k: request.query_params.get(k, "").strip()[:200]  # noqa: E731
    f = {k: g(k) for k in ("from", "to", "ip", "text", "domain", "result")}
    f["view"] = g("view") if g("view") in views else default
    return f


def events_page(request, u, tmpl, views, base, fixed=None, since=0, **ctx):
    """Detaylı log listesi; `fixed` bir alan adıysa süzgeç ne olursa olsun yalnızca o alan adının kayıtları gelir."""
    f = event_args(request, views, next(iter(views)))
    if fixed:
        f["domain"] = fixed
    page = request.query_params.get("page", "1")
    r, err = {"rows": [], "total": 0, "page": 1, "pages": 1}, None
    try:
        r = call("events_query", _timeout=300, limit=100, page=int(page) if page.isdigit() and 0 < int(page) <= 100000 else 1, since=since, customer=not A.is_admin(u), **f)
    except (RuntimeError, OSError) as e:
        err = str(e)
    qs = urlencode({k: v for k, v in f.items() if v and not (fixed and k == "domain")})
    return render(request, tmpl, u, f=f, ev=r, qs=qs, views=views, base=base, fixed=fixed, NAMES=ACTION_NAMES, KINDS=SYS_KINDS, err=err, **ctx)


def events_download(request, u, form, views, base, fixed=None, since=0):
    f = {k: str(form.get(k, "")).strip()[:200] for k in ("view", "from", "to", "ip", "text", "domain", "result")}
    if fixed:
        f["domain"] = fixed
    if f["view"] not in views:
        return redirect(base, err="Geçersiz bölüm")
    clean_spool()
    try:
        r = call("events_export", _timeout=600, since=since, customer=not A.is_admin(u), **f)
    except (RuntimeError, OSError) as e:
        return redirect(base, err=str(e), view=f["view"])
    audit(u["username"], request, "events_export", " ".join(f"{k}={v}" for k, v in f.items() if v) + f" ({r['rows']} satır)")
    p = spool_path(r["token"])
    return FileResponse(p, filename=r["name"], media_type="text/csv; charset=utf-8", background=BackgroundTask(lambda: p.unlink(missing_ok=True)))


@router.get("/logarchive/detail")
def detail(request: Request):
    return events_page(request, need(request), "logs_detail.html", VIEWS, "/logarchive/detail")


@router.post("/logarchive/detail")
async def detail_csv(request: Request):
    form = await request.form()
    u = await run_in_threadpool(need, request, str(form.get("csrf", "")))
    return await run_in_threadpool(events_download, request, u, form, VIEWS, "/logarchive/detail")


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
    p = {"enabled": g("enabled") == "1", "remote": g("remote") == "1", "keep_days": g("keep_days", "365") or "365",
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
