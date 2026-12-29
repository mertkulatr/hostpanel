from fastapi import APIRouter, Form, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

import accounts as A
from core import act, audit, call, chk, need, redirect, render, spool_path

router = APIRouter()


@router.get("/backups")
def backups_page(request: Request):
    u = need(request)
    try:
        data = call("backup_list")
    except (RuntimeError, OSError) as e:
        return render(request, "backups.html", u, data={"sites": [], "free": 0}, deleted=None, err=str(e))
    try:
        deleted = call("deleted_list", _timeout=310)
    except (RuntimeError, OSError):
        deleted = None
    return render(request, "backups.html", u, data=data, deleted=deleted)


@router.post("/backups/deleted/settings")
def deleted_settings(request: Request, csrf: str = Form(""), days: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "deleted_settings", f"{days} gün", "Saklama süresi kaydedildi", "/backups", days=days)


@router.post("/backups/deleted/attach")
def deleted_attach(request: Request, csrf: str = Form(""), name: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "deleted_attach", name, "Yedekler siteye geri bağlandı", "/backups", name=name)


@router.post("/backups/run-scheduled")
def run_scheduled(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "backup_scheduled", "elle", "", "/backups")


@router.get("/sites/{domain}/backups")
def site_backups(request: Request, domain: str):
    u = need(request)
    d = chk(domain)
    try:
        s = call("site_get", domain=d)
        items = call("backup_list", domain=d)
    except (RuntimeError, OSError) as e:
        return redirect("/sites", err=str(e))
    return render(request, "site_backups.html", u, s=s, d=d, tab="backups", items=items)


@router.post("/sites/{domain}/backups")
def backup_create(request: Request, domain: str, csrf: str = Form(""), note: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "backup_create", d, "", f"/sites/{d}/backups", domain=d, note=note)


@router.post("/sites/{domain}/backups/settings")
def backup_settings(request: Request, domain: str, csrf: str = Form(""), auto: str = Form(""),
                    keep: int = Form(7)):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "backup_settings", f"{d} auto={auto == '1'} keep={keep}",
               "Yedekleme ayarları kaydedildi", f"/sites/{d}/backups", domain=d,
               auto=(auto == "1"), keep=keep)


@router.post("/sites/{domain}/backups/{name}/restore")
def backup_restore(request: Request, domain: str, name: str, csrf: str = Form(""),
                   files: str = Form(""), dbs: str = Form(""), confirm: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    if confirm.strip() != d:
        return redirect(f"/sites/{d}/backups", err="Geri yüklemek için alan adını aynen yaz")
    return act(request, u, "backup_restore", f"{d} {name}", "", f"/sites/{d}/backups",
               domain=d, limits=A.db_limits(d), name=name, files=(files == "1"), dbs=(dbs == "1"))


@router.post("/sites/{domain}/backups/{name}/delete")
def backup_delete(request: Request, domain: str, name: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "backup_delete", f"{d} {name}", "Yedek silindi",
               f"/sites/{d}/backups", domain=d, name=name)


@router.get("/sites/{domain}/backups/{name}/download")
def backup_download(request: Request, domain: str, name: str):
    u = need(request)
    d = chk(domain)
    try:
        r = call("backup_download", _timeout=1800, domain=d, name=name)
    except (RuntimeError, OSError) as e:
        return redirect(f"/sites/{d}/backups", err=str(e))
    audit(u["username"], request, "backup_download", f"{d} {name}")
    p = spool_path(r["token"])
    return FileResponse(p, filename=r["name"], media_type="application/gzip",
                        background=BackgroundTask(lambda: p.unlink(missing_ok=True)))
