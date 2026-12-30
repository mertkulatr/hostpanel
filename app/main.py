from fastapi import FastAPI, Request
from fastapi.exceptions import HTTPException, RequestValidationError
from fastapi.responses import PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

import core
from core import BASE, Redirect, current, init_db, render

init_db()

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


@app.middleware("http")
async def security_headers(request, call_next):
    # yetki desenleri adresin tamamına bakar; satır sonu gibi görünmez karakter taşıyan adres hiçbir sayfaya ulaşmasın
    r = PlainTextResponse("Geçersiz adres", status_code=400) if any(c < " " or c == "\x7f" for c in request.scope["path"]) \
        else await call_next(request)
    portal = core.portal_origin()
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
        f"form-action 'self'{' ' + portal if portal else ''}; base-uri 'none'; object-src 'none'")
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Strict-Transport-Security"] = "max-age=31536000"
    r.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if not request.scope["path"].startswith("/static"):
        r.headers["Cache-Control"] = "no-store"
    return r


@app.exception_handler(Redirect)
async def on_redirect(request: Request, exc: Redirect):
    return RedirectResponse(exc.url, status_code=303)


@app.exception_handler(RequestValidationError)
async def on_bad_request(request: Request, exc: RequestValidationError):
    """Eksik ya da yanlış türde alan: ham JSON yerine anlaşılır sayfa."""
    msg = "İstekte eksik veya geçersiz bir alan var."
    if request.scope["path"].startswith("/api/"):
        from fastapi.responses import JSONResponse
        return JSONResponse({"ok": False, "error": msg}, status_code=422)
    return await on_http_error(request, StarletteHTTPException(422, msg))


@app.exception_handler(StarletteHTTPException)
async def on_http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code in (301, 302, 303, 307) and exc.headers and "Location" in exc.headers:
        return RedirectResponse(exc.headers["Location"], status_code=303)
    u = current(request)
    msg = {404: "Sayfa bulunamadı.", 403: "Bu işlem için yetki yok.",
           405: "Bu adres bu yöntemi desteklemiyor."}.get(exc.status_code, "Bir hata oluştu.")
    if isinstance(exc.detail, str) and exc.status_code in (403, 413, 422) and exc.detail:
        msg = exc.detail
    if request.headers.get("x-requested-with") == "fetch":
        from fastapi.responses import JSONResponse
        return JSONResponse({"done": [], "errors": [msg]}, status_code=exc.status_code)
    return render(request, "error.html", u, _status=exc.status_code, code=exc.status_code,
                  message=msg)


from routes import auth, keys, dashboard, sites, files, databases, backups, mail, mailsrv, system, admin, firewall, settings, customers, api, transfer, logarchive, taskmanager  # noqa: E402

for r in (auth, keys, dashboard, sites, files, databases, backups, mail, mailsrv, system, admin, firewall, settings, customers, api, transfer, logarchive, taskmanager):
    app.include_router(r.router)

__all__ = ["app", "core", "HTTPException"]
