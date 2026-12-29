"""E-posta sisteminin sunucu yöneticisi sayfaları: sistem seçimi, gönderim sınırları, kayıtlar, kuyruk.

/mailsrv yolu müşteri ve bayi izin listesinde yoktur; core.authorize bu sayfaları onlara kapatır.
"""
from urllib.parse import urlencode

from fastapi import APIRouter, Form, Request
from starlette.concurrency import run_in_threadpool

from core import act, audit, call, need, redirect, render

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
           domain_daily: int = Form(2000), warn_pct: int = Form(80), burst_rcpt: int = Form(60), burst_min: int = Form(10),
           burst_hold: int = Form(60)):
    u = need(request, csrf)
    return act(request, u, "mail_limits_set", f"{box_daily}/{box_hourly}/{domain_daily}", "Gönderim sınırları kaydedildi",
               "/mailsrv/usage", box_daily=box_daily, box_hourly=box_hourly, domain_daily=domain_daily, warn_pct=warn_pct,
               burst_rcpt=burst_rcpt, burst_min=burst_min, burst_hold=burst_hold)


def problem_args(request):
    d = request.query_params.get("days", "7")
    return {"days": int(d) if d in ("1", "7", "30") else 7, "box": request.query_params.get("box", "").strip().lower()[:254]}


@router.get("/mailsrv/problems")
def problems(request: Request):
    u, a = need(request), problem_args(request)
    try:
        pr = call("mail_problems", _timeout=300, **a)
    except (RuntimeError, OSError) as e:
        return redirect("/mail", err=str(e))
    return render(request, "mailsrv_problems.html", u, tab="problems", pr=pr, bx=a["box"], base="/mailsrv/problems")


@router.get("/mailsrv/box")
def box_page(request: Request, u: str = "", days: str = "1"):
    me = need(request)
    try:
        b = call("mail_box_report", _timeout=300, box=u.strip().lower(), days=int(days) if days in ("1", "7", "30") else 1)
    except (RuntimeError, OSError) as e:
        return redirect("/mailsrv/usage", err=str(e))
    return render(request, "mailsrv_box.html", me, tab="usage", b=b)


@router.post("/mailsrv/box")
def box_action(request: Request, csrf: str = Form(""), u: str = Form(""), op: str = Form("")):
    me = need(request, csrf)
    ok = {"hold": "Kutunun gönderimi durduruldu", "release": "Gönderim açıldı", "trust": "Gönderim açıldı; bu kutu ani gönderim için denetlenmeyecek",
          "untrust": "Kutu yeniden denetleniyor", "purge": "Kutunun kuyruktaki iletileri silindi"}
    return act(request, me, "mail_hold", f"{u} {op}", ok.get(op, ""), "/mailsrv/box?" + urlencode({"u": u}), box=u, op=op, by=me["username"])


@router.post("/mailsrv/open")
def box_open(request: Request, csrf: str = Form(""), u: str = Form("")):
    """Yönetici müşterinin kutusunu açar: şifreyi görmez, webmail'e tek kullanımlık bağlantıyla kısıtlı girer."""
    me = need(request, csrf)
    try:
        r = call("mail_support", box=u, by=me["username"])
    except (RuntimeError, OSError) as e:
        audit(me["username"], request, "mail_support:HATA", f"{u} {e}")
        return redirect("/mailsrv/box?" + urlencode({"u": u}), err=str(e))
    audit(me["username"], request, "mail_support", r["box"])
    return render(request, "mail_open.html", me, **r)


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
ADMIN_VIEWS = {**MAIL_VIEWS, "sistem": ("Sistem iletileri", "settings")}


@router.get("/mailsrv/detail")
def detail(request: Request):
    from routes.logarchive import events_page
    return events_page(request, need(request), "mailsrv_detail.html", ADMIN_VIEWS, "/mailsrv/detail", tab="detail")


@router.post("/mailsrv/detail")
async def detail_csv(request: Request):
    from routes.logarchive import events_download
    form = await request.form()
    u = await run_in_threadpool(need, request, str(form.get("csrf", "")))
    return await run_in_threadpool(events_download, request, u, form, ADMIN_VIEWS, "/mailsrv/detail")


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
