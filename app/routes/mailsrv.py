"""E-posta sisteminin sunucu yöneticisi sayfaları: sistem seçimi, gönderim sınırları, kayıtlar, kuyruk.

/mailsrv yolu müşteri ve bayi izin listesinde yoktur; core.authorize bu sayfaları onlara kapatır.
"""
from fastapi import APIRouter, Form, Request
from starlette.concurrency import run_in_threadpool

from core import act, call, need, redirect, render

router = APIRouter()
STATUS = {"": "Hepsi", "sent": "Teslim edildi", "deferred": "Bekliyor", "bounced": "Geri döndü", "rejected": "Reddedildi"}
HOURS = {1: "Son 1 saat", 24: "Son 24 saat", 72: "Son 3 gün", 168: "Son 7 gün", 720: "Son 30 gün"}


def log_args(request):
    """Kayıt süzgeçleri (adres çubuğundan); bilinmeyen değerler varsayılana döner."""
    g = request.query_params.get
    st = g("status", "")
    hours = g("hours", "24")
    return {"status": st if st in STATUS else "", "q": g("q", "").strip()[:200],
            "hours": int(hours) if hours.isdigit() and int(hours) in HOURS else 24}


@router.get("/mailsrv")
def system_page(request: Request):
    u = need(request)
    try:
        return render(request, "mailsrv_system.html", u, tab="", ms=call("mail_status"), o=call("mail_options"))
    except (RuntimeError, OSError) as e:
        return redirect("/mail", err=str(e))


@router.post("/mailsrv/install")
def install(request: Request, csrf: str = Form(""), system: str = Form(""), host: str = Form(""), move: str = Form("")):
    u = need(request, csrf)
    action = {"own": "mail_own_install", "mailcow": "mail_cow_install"}.get(system)
    if not action:
        return redirect("/mail", err="Bir e-posta sistemi seç")
    extra = {"move": True} if system == "own" and move == "1" else {}
    return act(request, u, action, host, "", "/mail", host=host.strip().lower(), **extra)


@router.post("/mailsrv/import")
def cow_import(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "mail_cow_import", "mailcow", "", "/mailsrv")


@router.post("/mailsrv/disable")
def disable(request: Request, csrf: str = Form(""), system: str = Form(""), confirm: str = Form("")):
    u = need(request, csrf)
    if confirm.strip().upper() != "DURDUR":
        return redirect("/mailsrv", err="Onay için kutuya DURDUR yaz")
    return act(request, u, "mail_own_disable" if system == "own" else "mail_cow_disable", system, "", "/mailsrv",
               confirm=True)


@router.post("/mailsrv/ssl")
def renew_ssl(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "mail_own_ssl", "", "", "/mailsrv")


@router.get("/mailsrv/usage")
def usage(request: Request):
    u = need(request)
    try:
        return render(request, "mailsrv_usage.html", u, tab="usage", us=call("mail_usage"))
    except (RuntimeError, OSError) as e:
        return redirect("/mail", err=str(e))


@router.post("/mailsrv/limits")
def limits(request: Request, csrf: str = Form(""), box_daily: int = Form(300), box_hourly: int = Form(100),
           domain_daily: int = Form(2000), warn_pct: int = Form(80)):
    u = need(request, csrf)
    return act(request, u, "mail_limits_set", f"{box_daily}/{box_hourly}/{domain_daily}", "Gönderim sınırları kaydedildi",
               "/mailsrv/usage", box_daily=box_daily, box_hourly=box_hourly, domain_daily=domain_daily, warn_pct=warn_pct)


@router.get("/mailsrv/logs")
def logs(request: Request):
    u = need(request)
    f = log_args(request)
    try:
        return render(request, "mailsrv_logs.html", u, tab="logs", lg=call("mail_log", limit=300, **f), f=f,
                      STATUS=STATUS, HOURS=HOURS)
    except (RuntimeError, OSError) as e:
        return redirect("/mail", err=str(e))


MAIL_VIEWS = {"eposta": ("Oturumlar", "user"), "mesaj": ("İletiler", "mail")}


@router.get("/mailsrv/detail")
def detail(request: Request):
    from routes.logarchive import events_page
    return events_page(request, need(request), "mailsrv_detail.html", MAIL_VIEWS, "/mailsrv/detail", tab="detail")


@router.post("/mailsrv/detail")
async def detail_csv(request: Request):
    from routes.logarchive import events_download
    form = await request.form()
    u = await run_in_threadpool(need, request, str(form.get("csrf", "")))
    return await run_in_threadpool(events_download, request, u, form, MAIL_VIEWS, "/mailsrv/detail")


@router.get("/mailsrv/queue")
def queue(request: Request):
    u = need(request)
    try:
        return render(request, "mailsrv_queue.html", u, tab="queue", qu=call("mail_queue"))
    except (RuntimeError, OSError) as e:
        return redirect("/mail", err=str(e))


@router.post("/mailsrv/queue")
def queue_action(request: Request, csrf: str = Form(""), op: str = Form(""), id: str = Form("")):
    u = need(request, csrf)
    ok = {"flush": "Kuyruktaki iletiler yeniden deneniyor", "retry": "İleti yeniden deneniyor", "delete": "İleti silindi"}
    return act(request, u, "mail_queue_action", f"{op} {id}", ok.get(op, ""), "/mailsrv/queue", op=op, id=id)
