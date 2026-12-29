from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

import accounts as A
from core import (
    act, audit, call, chk, clean_spool, need, put_secret, redirect, render, spool_path,
    spool_save,
)

router = APIRouter()


def creds_secret(u, db, title):
    return put_secret(u, {"title": title, "items": [
        ("Veritabanı", db["name"]), ("Kullanıcı", db["user"]), ("Şifre", db["password"]),
        ("Sunucu", "localhost"), ("Port", "3306")]})


@router.get("/databases")
def all_dbs(request: Request):
    u = need(request)
    try:
        sites = A.visible(u, "site", call("site_list"))
        dbs = call("db_list")
        if not A.is_admin(u):
            mine = {s["domain"] for s in sites}
            dbs = [x for x in dbs if x.get("site") in mine]
    except (RuntimeError, OSError) as e:
        return render(request, "databases.html", u, dbs=[], sites=[], err=str(e))
    return render(request, "databases.html", u, dbs=dbs, sites=sites)


@router.get("/sites/{domain}/databases")
def site_dbs(request: Request, domain: str):
    u = need(request)
    d = chk(domain)
    try:
        s = call("site_get", domain=d)
        dbs = call("db_list", domain=d)
    except (RuntimeError, OSError) as e:
        return redirect("/sites", err=str(e))
    import re
    prefix = re.sub(r"[^a-z0-9]", "", d.split(".")[0])[:12] or "site"
    if prefix[0].isdigit():
        prefix = "s" + prefix[:11]
    aid = A.owner("site", d)
    acc = A.get(aid) if aid else None
    hak = (A.summary(acc)["dbs"], acc["max_dbs"]) if acc is not None and acc["max_dbs"] else None
    return render(request, "site_databases.html", u, s=s, d=d, tab="databases", dbs=dbs,
                  prefix=prefix, hak=hak)


@router.post("/sites/{domain}/databases")
def db_create(request: Request, domain: str, csrf: str = Form(""), name: str = Form(""),
              password: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    try:
        db = call("db_create", domain=d, name=name.strip().lower(), password=password, limits=A.db_limits(d))
        audit(u["username"], request, "db_create", db["name"])
    except (RuntimeError, OSError) as e:
        return redirect(f"/sites/{d}/databases", err=str(e))
    return redirect(f"/sites/{d}/databases", ok=f"{db['name']} oluşturuldu",
                    secret=creds_secret(u, db, "Veritabanı oluşturuldu"))


@router.post("/sites/{domain}/databases/{name}/password")
def db_password(request: Request, domain: str, name: str, csrf: str = Form(""),
                password: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    try:
        db = call("db_password", domain=d, name=name, password=password)
        audit(u["username"], request, "db_password", name)
    except (RuntimeError, OSError) as e:
        return redirect(f"/sites/{d}/databases", err=str(e))
    return redirect(f"/sites/{d}/databases", ok="Şifre değiştirildi",
                    secret=creds_secret(u, db, "Yeni veritabanı şifresi"))


@router.post("/sites/{domain}/databases/{name}/delete")
def db_delete(request: Request, domain: str, name: str, csrf: str = Form(""),
              confirm: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    if confirm.strip() != name:
        return redirect(f"/sites/{d}/databases", err="Silmek için veritabanı adını aynen yaz")
    return act(request, u, "db_delete", name, f"{name} silindi", f"/sites/{d}/databases",
               domain=d, name=name)


@router.get("/sites/{domain}/databases/{name}/export")
def db_export(request: Request, domain: str, name: str):
    u = need(request)
    d = chk(domain)
    try:
        r = call("db_export", _timeout=900, domain=d, name=name)
    except (RuntimeError, OSError) as e:
        return redirect(f"/sites/{d}/databases", err=str(e))
    audit(u["username"], request, "db_export", name)
    p = spool_path(r["token"])
    return FileResponse(p, filename=r["name"], media_type="application/gzip",
                        background=BackgroundTask(lambda: p.unlink(missing_ok=True)))


@router.post("/sites/{domain}/databases/{name}/import")
def db_import(request: Request, domain: str, name: str, csrf: str = Form(""),
              file: UploadFile = File(...)):
    u = need(request, csrf)
    d = chk(domain)
    clean_spool()
    tok = spool_save(file)
    try:
        r = call("db_import", domain=d, name=name, token=tok, filename=file.filename or "")
        audit(u["username"], request, "db_import", f"{name} <- {file.filename}")
    except (RuntimeError, OSError) as e:
        try:
            spool_path(tok).unlink()
        except OSError:
            pass
        return redirect(f"/sites/{d}/databases", err=str(e))
    return redirect(f"/jobs/{r['job']}")


@router.post("/databases/assign")
def db_assign(request: Request, csrf: str = Form(""), name: str = Form(""),
              domain: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "db_assign", f"{name} -> {d}", f"{name}, {d} sitesine bağlandı",
               "/databases", domain=d, name=name)


@router.post("/databases/drop")
def db_drop_orphan(request: Request, csrf: str = Form(""), name: str = Form(""),
                   confirm: str = Form("")):
    u = need(request, csrf)
    if confirm.strip() != name:
        return redirect("/databases", err="Silmek için veritabanı adını aynen yaz")
    return act(request, u, "db_drop_orphan", name, f"{name} silindi", "/databases", name=name)
