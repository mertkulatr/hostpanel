"""Ayarlar: panel güncellemesi, e-posta bildirimleri, uzak yedek."""
from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse

from core import act, audit, call, need, q, redirect, render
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


# ---------------- panelin adresi, web ve posta IP'leri ----------------

ADDR = "/settings/address"


def _address(request, u, err="", typed=None):
    st, e = _get("addr_status")
    keys = q("SELECT count(*) n FROM admin_keys", one=True)["n"]
    return render(request, "settings_address.html", u, tab="address", s=st, err=err or e or None, typed=typed or {}, keys=keys)


@router.get("/settings/address")
def address_page(request: Request):
    return _address(request, need(request))


@router.post("/settings/address/fqdn")
def address_fqdn(request: Request, csrf: str = Form(""), domain: str = Form(""), confirm: str = Form("")):
    u = need(request, csrf)
    try:
        job = call("addr_fqdn", domain=domain.strip(), confirm=confirm == "1")["job"]
    except (RuntimeError, OSError) as e:
        audit(u["username"], request, "addr_fqdn:HATA", f"{domain[:120]} {e}")
        return _address(request, u, str(e), {"domain": domain})
    audit(u["username"], request, "addr_fqdn", domain[:120])
    return redirect(f"/jobs/{job}")


@router.post("/settings/address/ips")
async def address_ips(request: Request):
    form = await request.form()
    u = await run_in_threadpool(need, request, str(form.get("csrf", "")))
    rows = []
    for ip in form.getlist("mail")[:50]:
        rank = str(form.get(f"rank_{ip}", ""))
        rows.append((int(rank) if rank.isdigit() else 99, {"ip": str(ip), "helo": str(form.get(f"helo_{ip}", ""))}))
    p = {"web": str(form.get("web", "")), "mode": str(form.get("mode", "")), "mail": [m for _, m in sorted(rows, key=lambda r: r[0])]}
    detail = f"web={p['web'] or 'otomatik'} posta={','.join(m['ip'] for m in p['mail']) or 'ortak'} {p['mode']}"
    return await run_in_threadpool(lambda: act(request, u, "addr_set", detail, "Kaydedildi. Adresler denetleniyor, sonuç birazdan burada görünür.", ADDR, **p))


@router.post("/settings/address/check")
def address_check(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "addr_check", "", "Denetim tamamlandı.", ADDR)


@router.post("/settings/address/add")
def address_add(request: Request, csrf: str = Form(""), ip: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "addr_ip_add", ip[:40], f"{ip.strip()} sunucuya eklendi. Kullanmak için aşağıda posta ya da web için seç.", ADDR, ip=ip)


@router.post("/settings/address/remove")
def address_remove(request: Request, csrf: str = Form(""), ip: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "addr_ip_remove", ip[:40], f"{ip} sunucudan kaldırıldı.", ADDR, ip=ip)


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
        st = call("notify_get")
        events, cust = st["events"], st["customer_events"]
    except (RuntimeError, OSError) as e:
        return redirect("/settings/notify", err=str(e))

    def sender(pre):
        x = {"name": g(pre + "name"), "box": g(pre + "box"),
             "smtp": {"host": g(pre + "host"), "port": g(pre + "port", "587") or "587", "security": g(pre + "security", "starttls"),
                      "user": g(pre + "user"), "from": g(pre + "from"), "verify": g(pre + "verify") == "1",
                      "password": str(form.get(pre + "password", "")), "clear_password": g(pre + "clear_password") == "1"}}
        return {**x, "mode": g(pre + "mode")} if g(pre + "mode") else x
    params = {
        "enabled": g("enabled") == "1",
        "to": g("to"),
        "disk_pct": g("disk_pct", "10") or "10",
        "events": {k: g(f"ev_{k}") == "1" for k in events},
        **sender(""),
    }
    if g("c_mode"):
        params["customer"] = {"enabled": g("c_enabled") == "1", "events": {k: g(f"c_ev_{k}") == "1" for k in cust}, **sender("c_")}
    if g("s_mode"):
        params["security"] = sender("s_")
    typed_pw = "".join(x["smtp"]["password"] for x in (params, params.get("customer"), params.get("security")) if x)

    def work():
        err = _save(request, u, "notify_save", "", typed_pw, params)
        if not err:
            return redirect("/settings/notify", ok="Bildirim ayarları kaydedildi.")
        data, _ = _get("notify_get")
        if data:   # kaydedilmedi: yazılanlar formda kalsın
            c = data["conf"]
            data["saved_enabled"], data["saved_customer"] = c["enabled"], c["customer"]["enabled"]
            c.update({k: params[k] for k in ("enabled", "disk_pct", "events")}, to=[params["to"]])
            for x, p in ((c, params), (c["customer"], params.get("customer")), (c["security"], params.get("security"))):
                if p:
                    x.update({k: p[k] for k in ("mode", "box", "name") if k in p})
                    x["smtp"].update(p["smtp"], password="")
            if params.get("customer"):
                c["customer"].update({k: params["customer"][k] for k in ("enabled", "events")})
        return render(request, "settings_notify.html", u, _status=400, tab="notify", n=data, err=err)
    return await run_in_threadpool(work)


@router.post("/settings/notify/test")
def notify_test(request: Request, csrf: str = Form(""), channel: str = Form("admin")):
    u = need(request, csrf)
    try:
        r = call("notify_test", channel=channel)
    except (RuntimeError, OSError) as e:
        return redirect("/settings/notify", err=f"Test e-postası gönderilemedi: {e}")
    audit(u["username"], request, "notify_test", channel)
    return redirect("/settings/notify", ok=f"Test e-postası {r['from']} adresinden gönderildi: " + ", ".join(r["sent_to"]))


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
