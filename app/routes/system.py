from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse

from core import act, call, need, redirect, render

router = APIRouter()

GLOBAL_FIELDS = [
    ("memory_limit", "memory_limit", "örn. 256M"),
    ("upload_max_filesize", "upload_max_filesize", "örn. 64M"),
    ("post_max_size", "post_max_size", "örn. 64M"),
    ("max_execution_time", "max_execution_time (sn)", "örn. 60"),
    ("max_input_time", "max_input_time (sn)", "örn. 60"),
    ("max_input_vars", "max_input_vars", "örn. 3000"),
    ("display_errors", "display_errors", "On / Off"),
    ("date.timezone", "date.timezone", "örn. Europe/Istanbul"),
    ("max_file_uploads", "max_file_uploads", "örn. 20"),
    ("expose_php", "expose_php", "On / Off"),
    ("session.gc_maxlifetime", "session.gc_maxlifetime (sn)", "örn. 1440"),
    ("opcache.enable", "opcache.enable", "0 / 1"),
    ("session.upload_progress.enabled", "session.upload_progress.enabled", "On / Off"),
    ("opcache.memory_consumption", "opcache.memory_consumption (MB)", "örn. 128"),
]
PHP_MODULES = ["bcmath", "curl", "gd", "imagick", "intl", "mbstring", "mysql", "opcache",
               "redis", "soap", "sqlite3", "xml", "zip", "gmp", "imap", "ldap", "memcached",
               "pgsql", "apcu", "xdebug", "tidy", "xsl", "bz2", "readline"]


@router.get("/system")
def system_page(request: Request):
    u = need(request)
    try:
        s = call("sys_status", docker=True)
        upd = call("updates_info")
    except (RuntimeError, OSError) as e:
        return render(request, "system.html", u, s=None, upd=None, err=str(e))
    return render(request, "system.html", u, s=s, upd=upd)


@router.get("/system/status.json")
def system_json(request: Request):
    need(request)
    try:
        s = call("sys_status")
    except (RuntimeError, OSError) as e:
        return JSONResponse({"error": str(e)}, status_code=502)
    return JSONResponse({k: s[k] for k in ("cpu", "load", "mem_total", "mem_avail",
                                           "disk_total", "disk_free", "uptime")})


@router.post("/system/service")
def service_action(request: Request, csrf: str = Form(""), name: str = Form(""),
                   action: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "service_action", f"{name} {action}", f"{name}: {action} tamam",
               "/system", name=name, action=action)


@router.post("/system/updates/refresh")
def updates_refresh(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "updates_refresh", "", "", "/system")


@router.post("/system/updates/install")
def updates_install(request: Request, csrf: str = Form(""), confirm: str = Form("")):
    u = need(request, csrf)
    if confirm != "1":
        return redirect("/system", err="Onay kutusunu işaretle")
    return act(request, u, "updates_install", "", "", "/system")


@router.get("/php")
def php_page(request: Request):
    u = need(request)
    try:
        status = call("php_status")
    except (RuntimeError, OSError) as e:
        return redirect("/", err=str(e))
    return render(request, "php.html", u, vers=status, fields=GLOBAL_FIELDS, modules=PHP_MODULES)


@router.post("/php/check")
def php_check(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "php_check", "", "", "/php")


@router.post("/php/update")
def php_update(request: Request, csrf: str = Form(""), version: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "php_update", version, "", "/php", php=version)


@router.post("/php/module")
def php_module(request: Request, csrf: str = Form(""), version: str = Form(""),
               module: str = Form(""), action: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "php_module", f"{version} {module} {action}", "", "/php",
               php=version, module=module, action=action)


@router.post("/php/ini")
async def php_ini(request: Request):
    form = await request.form()
    u = need(request, str(form.get("csrf", "")))
    v = str(form.get("version", ""))
    ini = {k: (str(form.get(k.replace(".", "_"), "")).strip() or None) for k, _, _ in GLOBAL_FIELDS}
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(act, request, u, "php_ini_save", v,
                                   f"PHP {v} ayarları kaydedildi", "/php", php=v, ini=ini)


@router.get("/jobs")
def jobs_page(request: Request):
    u = need(request)
    try:
        jobs = _my_jobs(u, call("job_list", limit=100))
    except (RuntimeError, OSError) as e:
        return render(request, "jobs.html", u, jobs=[], err=str(e))
    return render(request, "jobs.html", u, jobs=jobs)


def _my_jobs(u, jobs):
    import accounts as A
    if A.is_admin(u):
        return jobs
    mine = A.names(u, "site")
    return [j for j in jobs if j.get("domain") in mine]


def _job_ok(u, j):
    return bool(_my_jobs(u, [j]))


@router.get("/jobs/{jid}.json")
def job_json(request: Request, jid: str):
    u = need(request)
    try:
        j = call("job_get", id=jid)
    except (RuntimeError, OSError) as e:
        return JSONResponse({"error": str(e)}, status_code=404)
    if not _job_ok(u, j):
        return JSONResponse({"error": "bulunamadi"}, status_code=404)
    return JSONResponse(j)


@router.get("/jobs/{jid}")
def job_page(request: Request, jid: str):
    u = need(request)
    try:
        j = call("job_get", id=jid)
    except (RuntimeError, OSError) as e:
        return redirect("/jobs", err=str(e))
    if not _job_ok(u, j):
        return redirect("/jobs", err="İş bulunamadı")
    return render(request, "job.html", u, j=j)
