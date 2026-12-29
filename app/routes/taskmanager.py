"""Görev yöneticisi: canlı kaynak kullanımı, alan adı başına tüketim ve sınır uyarıları (yalnızca yönetici)."""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from core import audit, call, need, redirect, render

router = APIRouter()
DEST = "/taskmanager"
FIELDS = ("cpu", "mem", "mbit", "minutes", "server_cpu", "server_mem")


def _show(request, u, err="", typed=None):
    rng = "7d" if request.query_params.get("range") == "7d" else "24h"
    d, e = None, ""
    try:
        d = call("usage_get", range=rng)
        if typed:
            d["limits"].update(typed)
    except (RuntimeError, OSError) as x:
        e = str(x)
    return render(request, "taskmanager.html", u, _status=400 if err else 200, d=d, rng=rng, err=err or e or None)


@router.get("/taskmanager")
def page(request: Request):
    return _show(request, need(request))


@router.get("/taskmanager/live.json")
def live(request: Request):
    need(request)
    try:
        return JSONResponse(call("usage_live"))
    except (RuntimeError, OSError) as e:
        return JSONResponse({"error": str(e)}, status_code=502)


@router.post("/taskmanager/limits")
async def save(request: Request):
    form = await request.form()
    u = await run_in_threadpool(need, request, str(form.get("csrf", "")))
    p = {k: str(form.get(k, "")).strip() or "0" for k in FIELDS}

    def work():
        try:
            call("usage_limits", **p)
        except (RuntimeError, OSError) as e:
            return _show(request, u, str(e), p)
        audit(u["username"], request, "usage_limits", " ".join(f"{k}={v}" for k, v in p.items()))
        return redirect(DEST, ok="Sınırlar kaydedildi.")
    return await run_in_threadpool(work)
