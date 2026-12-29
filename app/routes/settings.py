"""Ayarlar: panel güncellemesi, e-posta bildirimleri, uzak yedek."""
from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse

from core import act, audit, call, need, redirect, render
from starlette.concurrency import run_in_threadpool

router = APIRouter()


def _get(name, **p):
    try:
        return call(name, **p), ""
    except (RuntimeError, OSError) as e:
        return None, str(e)


def _save(request, u, action, detail, typed_secret, params):
    """Ayarı kaydet; hata metnini ya da "" döndür. Şifre sayfaya geri yazılmaz, yeniden istenir."""
    try:
        call(action, **params)
    except (RuntimeError, OSError) as e:
        audit(u["username"], request, action + ":HATA", f"{detail} {e}")
        return f"{e}. Diğer alanlar korundu; şifreyi yeniden yaz." if typed_secret else str(e)
    audit(u["username"], request, action, detail)
    return ""


@router.get("/settings")
def settings_root(request: Request):
    need(request)
    return redirect("/settings/update")


# ---------------- güncelleme ----------------

@router.get("/settings/update")
def update_page(request: Request):
    u = need(request)
    st, err = _get("update_status")
    return render(request, "settings_update.html", u, tab="update", st=st or {}, err=err or None)


@router.post("/settings/update/check")
def update_check(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    st, err = _get("update_status", force=True)
    if err:
        return redirect("/settings/update", err=err)
    if st.get("error"):
        return redirect("/settings/update", err=st["error"])
    return redirect("/settings/update", ok=f"{st.get('behind', 0)} yeni değişiklik var." if st.get("behind")
                    else "Panel güncel.")


@router.post("/settings/update/apply")
def update_apply(request: Request, csrf: str = Form(""), confirm: str = Form(""),
                 redeploy: str = Form("")):
    u = need(request, csrf)
    if confirm != "1":
        return redirect("/settings/update", err="Onay kutusunu işaretle")
    try:
        call("update_apply", redeploy=redeploy == "1")
        audit(u["username"], request, "update_apply", "yeniden yayın" if redeploy == "1" else "")
    except (RuntimeError, OSError) as e:
        audit(u["username"], request, "update_apply:HATA", str(e))
        return redirect("/settings/update", err=str(e))
    return redirect("/settings/update", ok="Güncelleme başladı. Panel birkaç saniyeliğine yeniden başlayacak.")


@router.get("/settings/update/log.json")
def update_log(request: Request):
    need(request)
    data, err = _get("update_log")
    if err:
        # helper yeniden başlarken kısa süre ulaşılamaz; istemci tekrar dener
        return JSONResponse({"error": err, "running": True, "log": []}, status_code=503)
    return JSONResponse(data)


# ---------------- bildirimler ----------------

@router.get("/settings/notify")
def notify_page(request: Request):
    u = need(request)
    data, err = _get("notify_get")
    return render(request, "settings_notify.html", u, tab="notify", n=data, err=err or None)


@router.post("/settings/notify")
async def notify_save(request: Request):
    form = await request.form()
    u = need(request, str(form.get("csrf", "")))
    g = lambda k, d="": str(form.get(k, d)).strip()  # noqa: E731
    try:
        events = call("notify_get")["events"]
    except (RuntimeError, OSError) as e:
        return redirect("/settings/notify", err=str(e))
    params = {
        "enabled": g("enabled") == "1",
        "to": g("to"),
        "disk_pct": g("disk_pct", "10") or "10",
        "events": {k: g(f"ev_{k}") == "1" for k in events},
        "smtp": {"host": g("host"), "port": g("port", "587") or "587", "security": g("security", "starttls"),
                 "user": g("user"), "from": g("from"), "verify": g("verify") == "1",
                 "password": str(form.get("password", "")), "clear_password": g("clear_password") == "1"},
    }

    def work():
        err = _save(request, u, "notify_save", "", params["smtp"]["password"], params)
        if not err:
            return redirect("/settings/notify", ok="Bildirim ayarları kaydedildi.")
        data, _ = _get("notify_get")
        if data:   # kaydedilmedi: yazılanlar formda kalsın
            c = data["conf"]
            data["saved_enabled"] = c["enabled"]
            c.update({k: params[k] for k in ("enabled", "disk_pct", "events")}, to=[params["to"]])
            c["smtp"].update(params["smtp"], password="")
        return render(request, "settings_notify.html", u, _status=400, tab="notify", n=data, err=err)
    return await run_in_threadpool(work)


@router.post("/settings/notify/test")
def notify_test(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    try:
        r = call("notify_test")
    except (RuntimeError, OSError) as e:
        return redirect("/settings/notify", err=f"Test e-postası gönderilemedi: {e}")
    audit(u["username"], request, "notify_test", "")
    return redirect("/settings/notify", ok="Test e-postası gönderildi: " + ", ".join(r["sent_to"]))


@router.post("/settings/notify/check")
def notify_check(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    try:
        r = call("notify_check")
    except (RuntimeError, OSError) as e:
        return redirect("/settings/notify", err=str(e))
    probs = r.get("problems") or []
    if not probs:
        return redirect("/settings/notify", ok="Sorun bulunmadı: SSL, disk ve servisler yolunda.")
    return redirect("/settings/notify", err=f"{len(probs)} sorun: " + "; ".join(p["subject"] for p in probs)
                    + (f" ({r['sent']} bildirim gönderildi)" if r.get("sent") else ""))


# ---------------- uzak yedek ----------------

@router.get("/settings/remote")
def remote_page(request: Request, files: str = ""):
    u = need(request)
    data, err = _get("remote_get")
    listing, lerr = (None, "")
    if data and data.get("enabled") and files == "1":
        listing, lerr = _get("remote_list")
    return render(request, "settings_remote.html", u, tab="remote", r=data, listing=listing,
                  lerr=lerr, err=err or None)


@router.post("/settings/remote")
async def remote_save(request: Request):
    form = await request.form()
    u = need(request, str(form.get("csrf", "")))
    g = lambda k, d="": str(form.get(k, d)).strip()  # noqa: E731
    params = {
        "enabled": g("enabled") == "1", "type": g("type", "sftp"), "path": g("path"),
        "keep_days": g("keep_days", "30") or "30",
        "sftp": {"host": g("sftp_host"), "port": g("sftp_port", "22") or "22", "user": g("sftp_user"),
                 "auth": g("sftp_auth", "key"), "password": str(form.get("sftp_password", ""))},
        "s3": {"provider": g("s3_provider", "Other"), "endpoint": g("s3_endpoint"), "region": g("s3_region"),
               "bucket": g("s3_bucket"), "access_key": g("s3_access_key"),
               "secret_key": str(form.get("s3_secret_key", ""))},
        "local": {"dir": g("local_dir")},
    }

    def work():
        typed = params["sftp"]["password"] or params["s3"]["secret_key"]
        err = _save(request, u, "remote_save", params["type"], typed, params)
        if not err:
            return redirect("/settings/remote", ok="Uzak yedek ayarları kaydedildi. Şimdi bağlantıyı test et.")
        data, _ = _get("remote_get")
        if data:   # kaydedilmedi: yazılanlar formda kalsın
            data["saved_enabled"] = data["enabled"]
            data.update({k: params[k] for k in ("enabled", "type", "path", "keep_days")})
            data["sftp"].update(params["sftp"], password="")
            data["s3"].update(params["s3"], secret_key="")
            data["local"].update(params["local"])
        return render(request, "settings_remote.html", u, _status=400, tab="remote", r=data, listing=None,
                      lerr="", err=err)
    return await run_in_threadpool(work)


@router.post("/settings/remote/test")
def remote_test(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    try:
        r = call("remote_test")
    except (RuntimeError, OSError) as e:
        return redirect("/settings/remote", err=f"Bağlantı testi başarısız: {e}")
    audit(u["username"], request, "remote_test", "")
    msg = f"Bağlantı başarılı. Uzak klasörde {r['entries']} öğe var."
    if r.get("host_keys"):
        msg += " Sunucu anahtarı kaydedildi: " + ", ".join(r["host_keys"])
    return redirect("/settings/remote", ok=msg)


@router.post("/settings/remote/sync")
def remote_sync(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "remote_sync", "", "", "/settings/remote")


@router.post("/settings/remote/fetch")
def remote_fetch(request: Request, csrf: str = Form(""), path: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "remote_fetch", path, "", "/settings/remote?files=1", path=path)


@router.post("/settings/remote/newkey")
def remote_newkey(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "remote_newkey", "", "Yeni SSH anahtarı oluşturuldu. Uzak sunucuya yeni "
               "anahtarı eklemeyi unutma.", "/settings/remote")


@router.post("/settings/remote/forget-host")
def remote_forget(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "remote_forget_host", "", "Kayıtlı sunucu anahtarı silindi; bir sonraki "
               "bağlantıda yeniden öğrenilecek.", "/settings/remote")


# ---------------- disk kotası ----------------

@router.get("/settings/quota")
def quota_page(request: Request):
    u = need(request)
    st, err = _get("quota_status")
    sites, _ = _get("site_list")
    return render(request, "settings_quota.html", u, tab="quota", st=st or {}, err=err or None,
                  sites=[s for s in (sites or []) if s.get("quota_mb")])


@router.post("/settings/quota/check")
def quota_check(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "quota_check", "tüm siteler", "Kullanım yeniden ölçüldü", "/settings/quota")


@router.post("/settings/quota/enable")
def quota_enable(request: Request, csrf: str = Form(""), confirm: str = Form("")):
    u = need(request, csrf)
    if confirm != "1":
        return redirect("/settings/quota", err="Onay kutusunu işaretle")
    return act(request, u, "quota_enable", "sert kota", "", "/settings/quota", confirm=True)


# ---------------- FTP ----------------

@router.get("/settings/ftp")
def ftp_page(request: Request):
    u = need(request)
    try:
        f, e = call("ftp_status"), None
    except (RuntimeError, OSError) as x:
        f, e = None, str(x)
    return render(request, "settings_ftp.html", u, tab="ftp", f=f, err=e)


@router.post("/settings/ftp")
def ftp_save(request: Request, csrf: str = Form(""), enabled: str = Form(""), plain: str = Form("")):
    u = need(request, csrf)
    if enabled == "1":
        return act(request, u, "ftp_enable", "şifresiz bağlantıya izin var" if plain == "1" else "TLS zorunlu", "", "/settings/ftp", plain=plain == "1")
    return act(request, u, "ftp_disable", "", "FTP kapatıldı", "/settings/ftp")
