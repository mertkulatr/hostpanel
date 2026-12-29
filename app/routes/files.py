import os

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from core import (
    audit, call, chk, clean_spool, f_parent, need, quota_open, redirect, render, spool_path, spool_save,
)

router = APIRouter()


def fm(d, path="", **kw):
    return redirect(f"/sites/{d}/files", path=path, **kw)


@router.get("/sites/{domain}/files")
def files_page(request: Request, domain: str, path: str = "public_html", q: str = ""):
    u = need(request)
    d = chk(domain)
    try:
        s = call("site_get", domain=d)
    except (RuntimeError, OSError) as e:
        return redirect("/sites", err=str(e))
    results = None
    try:
        if q:
            results = call("file_op", domain=d, op="search", path=path, q=q)
            listing = {"path": path, "items": [], "truncated": False}
        else:
            listing = call("file_op", domain=d, op="list", path=path)
    except (RuntimeError, OSError) as e:
        if path:
            return fm(d, f_parent(path), err=str(e))
        return render(request, "site_files.html", u, s=s, d=d, tab="files",
                      listing={"path": "", "items": []}, err=str(e))
    return render(request, "site_files.html", u, s=s, d=d, tab="files", listing=listing,
                  results=results, q=q)


@router.get("/sites/{domain}/files/edit")
def file_edit(request: Request, domain: str, path: str):
    u = need(request)
    d = chk(domain)
    try:
        s = call("site_get", domain=d)
        f = call("file_op", domain=d, op="read", path=path)
    except (RuntimeError, OSError) as e:
        return fm(d, f_parent(path), err=str(e))
    return render(request, "site_editor.html", u, s=s, d=d, tab="files", f=f)


@router.post("/sites/{domain}/files/save")
async def file_save(request: Request, domain: str):
    form = await request.form(max_part_size=4 * 1024 * 1024)
    u = need(request, str(form.get("csrf", "")))
    d = chk(domain)
    path = str(form.get("path", ""))
    content = str(form.get("content", "")).replace("\r\n", "\n")
    try:
        r = await run_in_threadpool(call, "file_write", domain=d, path=path, content=content)
        audit(u["username"], request, "file_create" if r.get("new") else "file_write", f"{d}:{path} ({len(content.encode())} bayt)")
    except (RuntimeError, OSError) as e:
        audit(u["username"], request, "file_write:HATA", f"{d}:{path} {e}")
        return redirect(f"/sites/{d}/files/edit", path=path, err=str(e))
    if form.get("close") == "1":
        return fm(d, f_parent(path), ok=f"{os.path.basename(path)} kaydedildi")
    return redirect(f"/sites/{d}/files/edit", path=path, ok="Kaydedildi")


@router.post("/sites/{domain}/files/upload")
def file_upload(request: Request, domain: str, csrf: str = Form(""), path: str = Form(""),
                overwrite: str = Form(""), files: list[UploadFile] = File(...)):
    u = need(request, csrf)
    d = chk(domain)
    clean_spool()
    done, errors = [], []
    for f in files:
        name = os.path.basename(f.filename or "")
        if not name:
            continue
        tok = spool_save(f)
        try:
            r = call("file_upload", _timeout=960, domain=d, token=tok, dir=path, name=name,
                     overwrite=(overwrite == "1"))
            done.append(name)
            audit(u["username"], request, "file_upload" if r.get("new", True) else "file_overwrite", f"{d}:{r.get('uploaded', name)} ({r.get('size', 0)} bayt)")
        except (RuntimeError, OSError) as e:
            errors.append(f"{name}: {e}")
            audit(u["username"], request, "file_upload:HATA", f"{d}:{path}/{name} {e}")
            try:
                spool_path(tok).unlink()
            except OSError:
                pass
    if request.headers.get("x-requested-with") == "fetch":
        from fastapi.responses import JSONResponse
        return JSONResponse({"ok": not errors, "done": done, "errors": errors})
    return fm(d, path, ok=(f"{len(done)} dosya yüklendi" if done else ""),
              err="; ".join(errors)[:400])


@router.get("/sites/{domain}/files/download")
def file_download(request: Request, domain: str, path: str):
    u = need(request)
    d = chk(domain)
    try:
        r = call("file_download", _timeout=960, domain=d, path=path)
    except (RuntimeError, OSError) as e:
        return fm(d, f_parent(path), err=str(e))
    audit(u["username"], request, "file_download", f"{d}:{path}")
    p = spool_path(r["token"])
    return FileResponse(p, filename=r["name"], media_type="application/octet-stream",
                        background=BackgroundTask(lambda: p.unlink(missing_ok=True)))


@router.post("/sites/{domain}/files/op")
def file_op(request: Request, domain: str, csrf: str = Form(""), op: str = Form(""),
            path: str = Form(""), name: str = Form(""), mode: str = Form(""),
            dest: str = Form(""), paths: list[str] = Form([])):
    u = need(request, csrf)
    d = chk(domain)
    if op in ("touch", "extract", "compress", "copy"):   # yer kaplayan işlemler
        quota_open(u, d)
    params = {}
    msg = "Tamam"
    if op == "mkdir":
        params, msg = {"dir": path, "name": name.strip()}, f"{name} klasörü oluşturuldu"
    elif op == "touch":
        params, msg = {"dir": path, "name": name.strip()}, f"{name} oluşturuldu"
    elif op == "rename":
        target = paths[0] if paths else ""
        params, msg = {"path": target, "name": name.strip()}, "Yeniden adlandırıldı"
    elif op == "delete":
        if not paths:
            return fm(d, path, err="Önce dosya seç")
        params, msg = {"paths": paths}, f"{len(paths)} öğe silindi"
    elif op == "chmod":
        target = paths[0] if paths else ""
        params, msg = {"path": target, "mode": mode.strip()}, f"İzin {mode} yapıldı"
    elif op == "extract":
        target = paths[0] if paths else ""
        params, msg = {"path": target}, "Arşiv açıldı"
    elif op == "compress":
        if not paths:
            return fm(d, path, err="Önce dosya seç")
        params = {"dir": path, "name": name.strip() or "arsiv.zip", "paths": paths}
        msg = "Arşiv oluşturuldu"
    elif op in ("move", "copy"):
        if not paths:
            return fm(d, path, err="Önce dosya seç")
        params = {"paths": paths, "dest": dest.strip().strip("/")}
        msg = f"{len(paths)} öğe " + ("taşındı" if op == "move" else "kopyalandı")
    else:
        return fm(d, path, err="Geçersiz işlem")
    here, many = f"{path}/{params.get('name', '')}".strip("/"), ", ".join(paths)
    what = {"mkdir": here, "touch": here, "rename": f"{params.get('path')} -> {params.get('name')}", "delete": many,
            "chmod": f"{params.get('path')} ({params.get('mode')})", "extract": params.get("path"), "compress": f"{here} <- {many}"}.get(op, f"{many} -> {params.get('dest')}/")
    try:
        call("file_op", _timeout=600, domain=d, op=op, **params)
        audit(u["username"], request, f"file_{op}", f"{d}:{what}")
    except (RuntimeError, OSError) as e:
        audit(u["username"], request, f"file_{op}:HATA", f"{d}:{what} {e}")
        return fm(d, path, err=str(e))
    return fm(d, path, ok=msg)
