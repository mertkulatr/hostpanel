import base64

from fastapi import HTTPException, APIRouter, File, Form, Request, UploadFile
from fastapi.responses import PlainTextResponse, RedirectResponse

import accounts as A
from core import act, audit, call, chk, need, put_secret, redirect, render

router = APIRouter()

# (anahtar, etiket, seçenekler, açıklama) — en yüksek seçenek helper'daki SITE_CAPS ile aynı
INI_FIELDS = [
    ("memory_limit", "Bellek sınırı", ["64M", "128M", "192M", "256M", "384M", "512M"],
     "Tek bir PHP isteğinin kullanabileceği en fazla bellek. En fazla 512M."),
    ("upload_max_filesize", "Dosya yükleme sınırı",
     ["2M", "8M", "16M", "32M", "64M", "128M", "256M"], "En fazla 256M."),
    ("post_max_size", "Form gönderim sınırı",
     ["8M", "16M", "32M", "64M", "128M", "256M"], "Dosya yükleme sınırından küçük olmamalı. En fazla 256M."),
    ("max_execution_time", "Çalışma süresi", ["30", "60", "90", "120", "180", "300"],
     "Saniye. En fazla 300."),
    ("max_input_time", "Girdi okuma süresi", ["30", "60", "120", "180", "300"],
     "Saniye. En fazla 300."),
    ("max_input_vars", "Form alanı sayısı", ["1000", "2000", "3000", "5000", "10000"],
     "En fazla 10000."),
    ("display_errors", "Hataları ekranda göster", ["Off", "On"],
     "Canlı sitede kapalı (Off) tut."),
    ("date.timezone", "Saat dilimi",
     ["Europe/Istanbul", "UTC", "Europe/London", "Europe/Berlin", "Europe/Moscow", "Asia/Dubai",
      "America/New_York"], ""),
]


def site_or_back(request, u, d, tab, **ctx):
    try:
        s = call("site_get", domain=d)
    except (RuntimeError, OSError) as e:
        return redirect("/sites", err=f"{d}: {e}")
    aid = A.owner("site", d)
    ctx.setdefault("auto_quota", A.flexible(A.get(aid)) if aid else False)
    return render(request, f"site_{tab}.html", u, s=s, d=d, tab=tab, **ctx)


@router.get("/sites")
def sites_page(request: Request):
    u = need(request)
    try:
        sites = A.visible(u, "site", call("site_list"))
        versions = call("php_versions")
        info = call("server_info")
        health = call("health_get")
    except (RuntimeError, OSError) as e:
        return render(request, "sites.html", u, sites=[], versions=[], info={}, health={},
                      err=f"Helper hatası: {e}")
    # tek siteli normal müşteri doğrudan sitesinin yönetimine gider (E-posta'daki gibi)
    if u["role"] == "customer" and len(sites) == 1 and "err" not in request.query_params:
        return RedirectResponse(f"/sites/{sites[0]['domain']}", status_code=303)
    pkg = A.summary(A.get(u["admin_id"])) if not A.is_admin(u) else None
    return render(request, "sites.html", u, sites=sites, versions=versions, info=info, pkg=pkg, health=health)


@router.post("/sites")
def site_create(request: Request, csrf: str = Form(""), domain: str = Form(""),
                php: str = Form("8.3"), create_db: str = Form(""), wordpress: str = Form(""),
                quota_mb: str = Form("")):
    u = need(request, csrf)
    d = A.norm_domain(domain)
    try:
        if A.is_admin(u):
            call("site_create", domain=d, php=php)
            A.q("DELETE FROM owned WHERE kind = 'site' AND name = ?", (d,))   # eski bir sahiplik kaydı bu siteye geçmesin
            if quota_mb.strip().isdecimal() and int(quota_mb):
                call("site_quota_set", domain=d, quota_mb=int(quota_mb))
        else:
            A.add_site(u, A.get(u["admin_id"]), d, php, int(quota_mb) if quota_mb.strip().isdecimal() else 0)
        audit(u["username"], request, "site_create", d)
    except (A.AccountError, RuntimeError, OSError) as e:
        audit(u["username"], request, "site_create:HATA", f"{d} {e}")
        return redirect("/sites", err=str(e))
    if wordpress == "1":
        return redirect(f"/sites/{chk(d)}/apps", ok="Site oluşturuldu. WordPress kurulumunu başlatabilirsin.")
    if create_db == "1":
        try:
            db = call("db_create", domain=d, name="db", limits=A.limits(d))
            audit(u["username"], request, "db_create", db["name"])
            sid = put_secret(u, {"title": "Veritabanı oluşturuldu", "items": [
                ("Veritabanı", db["name"]), ("Kullanıcı", db["user"]),
                ("Şifre", db["password"]), ("Sunucu", "localhost")]})
            return redirect(f"/sites/{chk(d)}", ok="Site ve veritabanı oluşturuldu", secret=sid)
        except (RuntimeError, OSError) as e:
            return redirect(f"/sites/{chk(d)}", err=f"Site oluşturuldu ama veritabanı oluşturulamadı: {e}")
    return redirect(f"/sites/{chk(d)}", ok="Site oluşturuldu")


@router.get("/sites/{domain}")
def site_overview(request: Request, domain: str):
    u = need(request)
    d = chk(domain)
    try:
        dns = call("dns_check", domain=d)
    except (RuntimeError, OSError):
        dns = None
    try:
        hl = call("health_get", domain=d)
    except (RuntimeError, OSError):
        hl = None
    return site_or_back(request, u, d, "overview", dns=dns, hl=hl)


@router.post("/sites/{domain}/health")
def site_health(request: Request, domain: str, csrf: str = Form("")):
    need(request, csrf)
    d = chk(domain)
    try:
        r = call("health_check", domain=d)
    except (RuntimeError, OSError) as e:
        return redirect(f"/sites/{d}", err=str(e))
    if r["ok"]:
        return redirect(f"/sites/{d}", ok=f"Site açılıyor: HTTP {r['code']}, {r['ms']} ms")
    return redirect(f"/sites/{d}", err=f"Site açılmıyor: {r['why']}")


@router.post("/sites/{domain}/quota")
def site_quota(request: Request, domain: str, csrf: str = Form(""), quota_mb: str = Form("0")):
    u = need(request, csrf)
    d = chk(domain)
    try:
        A.set_resource(u, "site", d, int(quota_mb) if quota_mb.strip().isdecimal() else 0)
        audit(u["username"], request, "site_quota", f"{d} {quota_mb} MB")
    except (A.AccountError, RuntimeError, OSError) as e:
        return redirect(f"/sites/{d}", err=str(e))
    return redirect(f"/sites/{d}", ok="Disk kotası kaydedildi")


@router.get("/sites/{domain}/php")
def site_php_page(request: Request, domain: str):
    u = need(request)
    return site_or_back(request, u, chk(domain), "php", fields=INI_FIELDS)


@router.get("/sites/{domain}/nginx")
def site_nginx_page(request: Request, domain: str):
    u = need(request)
    return site_or_back(request, u, chk(domain), "nginx")


@router.get("/sites/{domain}/logs")
def site_logs(request: Request, domain: str, kind: str = "error", lines: int = 200):
    u = need(request)
    d = chk(domain)
    kind = kind if kind in ("access", "error", "php") else "error"
    lines = max(10, min(2000, lines))
    try:
        log = call("log_tail", domain=d, kind=kind, lines=lines)
    except (RuntimeError, OSError) as e:
        log = {"text": "", "kind": kind}
        return site_or_back(request, u, d, "logs", log=log, kind=kind, lines=lines, err=str(e))
    return site_or_back(request, u, d, "logs", log=log, kind=kind, lines=lines)


@router.get("/sites/{domain}/cron")
def site_cron(request: Request, domain: str):
    u = need(request)
    return site_or_back(request, u, chk(domain), "cron")


@router.get("/sites/{domain}/apps")
def site_apps(request: Request, domain: str):
    u = need(request)
    d = chk(domain)
    try:
        listing = call("file_op", domain=d, op="list", path="public_html")
        empty = not ({i["name"] for i in listing["items"]} - {"index.html", ".well-known"})
    except (RuntimeError, OSError):
        empty = False
    return site_or_back(request, u, d, "apps", empty=empty)


# ---------------- POST işlemleri ----------------

@router.post("/sites/{domain}/php")
def site_php(request: Request, domain: str, csrf: str = Form(""), php: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "site_set_php", f"{d} -> {php}", f"PHP {php} etkin",
               f"/sites/{d}/php", domain=d, php=php)


@router.post("/sites/{domain}/ini")
async def site_ini(request: Request, domain: str):
    form = await request.form()
    u = need(request, str(form.get("csrf", "")))
    d = chk(domain)
    ini = {k: (str(form.get(k.replace(".", "_"), "")).strip() or None) for k, *_ in INI_FIELDS}
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(act, request, u, "site_set_ini", d, "PHP ayarları kaydedildi",
                                   f"/sites/{d}/php", domain=d, ini=ini)


@router.post("/sites/{domain}/nginx")
def site_nginx(request: Request, domain: str, csrf: str = Form(""), content: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "nginx_custom_save", d, "nginx ayarları kaydedildi",
               f"/sites/{d}/nginx", domain=d, content=content.replace("\r\n", "\n"))


@router.post("/sites/{domain}/hardening")
def site_hardening(request: Request, domain: str, csrf: str = Form(""), block_exec: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "site_set_hardening", f"{d} block_exec={block_exec == '1'}",
               "Güvenlik ayarı kaydedildi", f"/sites/{d}", domain=d, block_exec=(block_exec == "1"))


@router.post("/sites/{domain}/ssl")
def site_ssl(request: Request, domain: str, csrf: str = Form(""), www: str = Form(""), replace: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "site_ssl_issue", d, "", f"/sites/{d}", domain=d, www=(www == "1"), replace=(replace == "1"))


def _ssl_page(request, u, d, **ctx):
    try:
        info = call("ssl_info", domain=d)
        dns = call("dns_check", domain=d)
    except (RuntimeError, OSError) as e:
        return redirect(f"/sites/{d}", err=str(e))
    return site_or_back(request, u, d, "ssl", info=info, dns=dns, **ctx)


@router.get("/sites/{domain}/ssl")
def ssl_page(request: Request, domain: str):
    u = need(request)
    return _ssl_page(request, u, chk(domain))


@router.post("/sites/{domain}/ssl/csr")
def ssl_csr(request: Request, domain: str, csrf: str = Form(""), scope: str = Form("www"), key: str = Form("rsa2048"),
            org: str = Form(""), city: str = Form(""), state: str = Form(""), country: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "ssl_csr", d, "CSR oluşturuldu. Aşağıdaki kodu sertifikayı aldığın firmaya ver.", f"/sites/{d}/ssl",
               domain=d, scope=scope, key=key, org=org, city=city, state=state, country=country)


@router.get("/sites/{domain}/ssl/csr.txt")
def ssl_csr_file(request: Request, domain: str):
    need(request)
    d = chk(domain)
    try:
        csr = call("ssl_info", domain=d)["csr"]
    except (RuntimeError, OSError):
        csr = None
    if not csr:
        return redirect(f"/sites/{d}/ssl", err="CSR yok")
    return PlainTextResponse(csr["pem"], headers={"Content-Disposition": f'attachment; filename="{d}.csr"'})


@router.post("/sites/{domain}/ssl/custom")
def ssl_custom(request: Request, domain: str, csrf: str = Form(""), cert: str = Form(""), chain: str = Form(""),
               key: str = Form(""), password: str = Form(""), untrusted: str = Form(""), files: list[UploadFile] = File([])):
    u = need(request, csrf)
    d = chk(domain)
    blobs = [x.encode() for x in (cert, chain, key) if x.strip()]
    blobs += [b for f in files[:12] if f.filename and (b := f.file.read(256 * 1024 + 1))]
    try:
        r = call("ssl_custom_set", domain=d, blobs=[base64.b64encode(b).decode() for b in blobs], password=password,
                 allow_untrusted=(untrusted == "1"))
    except (RuntimeError, OSError) as e:
        audit(u["username"], request, "ssl_custom:HATA", f"{d} {e}")
        return _ssl_page(request, u, d, err=str(e), form={"cert": cert[:60000], "chain": chain[:60000], "untrusted": untrusted == "1",
                                                          "key": bool(key.strip())})   # özel anahtar geri yazılmaz
    audit(u["username"], request, "ssl_custom", f"{d} {r['issuer']}")
    return redirect(f"/sites/{d}/ssl", ok="Sertifika kuruldu, HTTPS etkin: " + ", ".join(r["names"]))


@router.post("/sites/{domain}/ssl/on")
def ssl_custom_on(request: Request, domain: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "ssl_custom_on", d, "Ücretli sertifika yeniden etkin", f"/sites/{d}/ssl", domain=d)


@router.post("/sites/{domain}/ssl/forget")
def ssl_custom_forget(request: Request, domain: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "ssl_custom_forget", d, "Ücretli sertifika ve anahtarı silindi", f"/sites/{d}/ssl", domain=d)


@router.post("/sites/{domain}/ssl/off")
def site_ssl_off(request: Request, domain: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "site_ssl_disable", d, "HTTPS kapatıldı", f"/sites/{d}", domain=d)


@router.post("/sites/{domain}/lock")
def site_lock(request: Request, domain: str, csrf: str = Form("")):
    u = need(request, csrf)
    if (u["role"] or "admin") != "admin":
        raise HTTPException(status_code=403, detail="Silme korumasını yalnızca sunucu yöneticisi açabilir.")
    d = chk(domain)
    return act(request, u, "site_lock", d, "Silme koruması açıldı", f"/sites/{d}", domain=d)


@router.post("/sites/{domain}/delete")
def site_delete(request: Request, domain: str, csrf: str = Form(""), confirm: str = Form(""),
                delete_files: str = Form(""), delete_dbs: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    if confirm.strip() != d:
        return redirect(f"/sites/{d}", err="Silmek için alan adını aynen yazmalısın")
    try:
        r = call("site_delete", _timeout=600, domain=d, delete_files=(delete_files == "1"),
                 delete_dbs=(delete_dbs == "1"))
        A.forget("site", d)
        audit(u["username"], request, "site_delete",
              f"{d} files={delete_files == '1'} dbs={delete_dbs == '1'}")
        msg = f"{d} silindi"
        if r.get("archived_to"):
            msg += f". Dosyalar arşivlendi: {r['archived_to']}"
        return redirect("/sites", ok=msg)
    except (RuntimeError, OSError) as e:
        return redirect(f"/sites/{d}", err=str(e))


@router.post("/sites/{domain}/cron")
def cron_add(request: Request, domain: str, csrf: str = Form(""), schedule: str = Form(""),
             preset: str = Form(""), command: str = Form(""), note: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    sched = preset if preset and preset != "custom" else schedule
    return act(request, u, "cron_add", f"{d}: {sched} {command[:80]}", "Görev eklendi",
               f"/sites/{d}/cron", domain=d, schedule=sched, command=command, note=note)


@router.post("/sites/{domain}/cron/{jid}/toggle")
def cron_toggle(request: Request, domain: str, jid: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "cron_toggle", f"{d}: {jid}", "Görev güncellendi",
               f"/sites/{d}/cron", domain=d, id=jid)


@router.post("/sites/{domain}/cron/{jid}/delete")
def cron_delete(request: Request, domain: str, jid: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "cron_delete", f"{d}: {jid}", "Görev silindi",
               f"/sites/{d}/cron", domain=d, id=jid)


@router.post("/sites/{domain}/apps/wordpress")
def wp_install(request: Request, domain: str, csrf: str = Form(""), title: str = Form(""),
               admin_user: str = Form(""), admin_email: str = Form(""),
               admin_password: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "wp_install", d, "", f"/sites/{d}/apps", domain=d, title=title,
               admin_user=admin_user.strip(), admin_email=admin_email.strip(),
               admin_password=admin_password, limits=A.limits(d))


# ---------------- alan adları (alias / yönlendirme) ----------------

@router.get("/sites/{domain}/domains")
def site_domains(request: Request, domain: str):
    u = need(request)
    return site_or_back(request, u, chk(domain), "domains")


@router.post("/sites/{domain}/aliases")
def alias_add(request: Request, domain: str, csrf: str = Form(""), name: str = Form(""),
              mode: str = Form("serve")):
    u = need(request, csrf)
    d = chk(domain)
    try:
        if not A.is_admin(u):
            A.claimable(u, A.get(u["admin_id"]), A.norm_domain(name), "site")
        r = call("alias_add", domain=d, name=name, mode=mode)
        audit(u["username"], request, "alias_add", f"{d} + {r['name']} ({mode})")
    except (A.AccountError, RuntimeError, OSError) as e:
        audit(u["username"], request, "alias_add:HATA", f"{d} {name} {e}")
        return redirect(f"/sites/{d}/domains", err=str(e))
    msg = f"{r['name']} eklendi."
    if r.get("needs_ssl"):
        msg += " HTTPS için 'SSL sertifikasını genişlet' düğmesini kullan."
    return redirect(f"/sites/{d}/domains", ok=msg)


@router.post("/sites/{domain}/aliases/delete")
def alias_delete(request: Request, domain: str, csrf: str = Form(""), name: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "alias_delete", f"{d} - {name}", f"{name} kaldırıldı",
               f"/sites/{d}/domains", domain=d, name=name)


@router.post("/sites/{domain}/ssl/expand")
def ssl_expand(request: Request, domain: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "site_ssl_issue", f"{d} expand", "", f"/sites/{d}/domains",
               domain=d, expand=True)


# ---------------- askıya alma ----------------

@router.post("/sites/{domain}/suspend")
def site_suspend(request: Request, domain: str, csrf: str = Form(""), suspended: str = Form(""),
                 note: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    on = suspended == "1"
    return act(request, u, "site_suspend", f"{d} suspended={on}",
               "Site askıya alındı (ziyaretçiler bakım sayfası görür)" if on else "Site yeniden yayında",
               f"/sites/{d}", domain=d, suspended=on, note=note)


# ---------------- şifre korumalı dizinler ----------------

@router.get("/sites/{domain}/ftp")
def site_ftp(request: Request, domain: str):
    u = need(request)
    d = chk(domain)
    try:
        s, f = call("site_get", domain=d), call("ftp_list", domain=d)
        ev = call("events_query", view="ftp", domain=d, limit=30, since=A.since(u, "site", d))["rows"]
    except (RuntimeError, OSError) as e:
        return redirect(f"/sites/{d}", err=str(e))
    from routes.logarchive import ACTION_NAMES
    return render(request, "site_ftp.html", u, s=s, d=d, tab="ftp", f=f, ev=ev, NAMES=ACTION_NAMES, hak=A.right(d, "ftp"))


@router.post("/sites/{domain}/ftp")
def ftp_add(request: Request, domain: str, csrf: str = Form(""), name: str = Form(""), password: str = Form(""), dir: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    name = name.strip().lower()
    return act(request, u, "ftp_add", f"{d} {name} /{dir.strip().strip('/')}", f"{name}@{d} FTP hesabı açıldı", f"/sites/{d}/ftp",
               domain=d, name=name, password=password, dir=dir, limits=A.limits(d, "max_ftp"))


@router.post("/sites/{domain}/ftp/{name}/password")
def ftp_password(request: Request, domain: str, name: str, csrf: str = Form(""), password: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "ftp_password", f"{d} {name}", f"{name}@{d} şifresi değişti, açık bağlantıları kapatıldı", f"/sites/{d}/ftp",
               domain=d, name=name, password=password)


@router.post("/sites/{domain}/ftp/{name}/delete")
def ftp_delete(request: Request, domain: str, name: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "ftp_delete", f"{d} {name}", f"{name}@{d} silindi", f"/sites/{d}/ftp", domain=d, name=name)


@router.get("/sites/{domain}/access")
def site_access(request: Request, domain: str):
    u = need(request)
    return site_or_back(request, u, chk(domain), "access")


@router.post("/sites/{domain}/protect")
def protect_add(request: Request, domain: str, csrf: str = Form(""), path: str = Form(""),
                user: str = Form(""), password: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "protect_add", f"{d} {path} +{user}", f"{path} için {user} kaydedildi",
               f"/sites/{d}/access", domain=d, path=path, user=user.strip(), password=password)


@router.post("/sites/{domain}/protect/{pid}/delete")
def protect_delete(request: Request, domain: str, pid: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "protect_delete", f"{d} {pid}", "Koruma kaldırıldı",
               f"/sites/{d}/access", domain=d, id=pid)


@router.post("/sites/{domain}/protect/{pid}/user-delete")
def protect_user_delete(request: Request, domain: str, pid: str, csrf: str = Form(""),
                        user: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "protect_user_delete", f"{d} {pid} -{user}", f"{user} silindi",
               f"/sites/{d}/access", domain=d, id=pid, user=user)


# ---------------- PHP-FPM limitleri ----------------

@router.post("/sites/{domain}/pool")
def site_pool(request: Request, domain: str, csrf: str = Form(""), max_children: int = Form(8),
              idle_timeout: int = Form(20), max_requests: int = Form(500),
              request_timeout: int = Form(0)):
    u = need(request, csrf)
    d = chk(domain)
    return act(request, u, "site_pool", f"{d} children={max_children}", "PHP-FPM limitleri kaydedildi",
               f"/sites/{d}/php", domain=d, max_children=max_children, idle_timeout=idle_timeout,
               max_requests=max_requests, request_timeout=request_timeout)


# ---------------- istatistik ----------------

@router.get("/sites/{domain}/stats")
def site_stats(request: Request, domain: str, days: int = 7, refresh: str = ""):
    u = need(request)
    d = chk(domain)
    days = 30 if days == 30 else (14 if days == 14 else 7)
    try:
        st = call("site_stats", _timeout=300, domain=d, days=days, refresh=(refresh == "1"))
    except (RuntimeError, OSError) as e:
        return site_or_back(request, u, d, "stats", st=None, days=days, err=str(e))
    return site_or_back(request, u, d, "stats", st=st, days=days)


# ---------------- performans / güvenlik başlıkları ----------------

@router.post("/sites/{domain}/web")
def site_web(request: Request, domain: str, csrf: str = Form(""), gzip: str = Form(""),
             cache: str = Form(""), headers: str = Form(""), hsts: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    flags = {"gzip": gzip == "1", "cache": cache == "1", "headers": headers == "1", "hsts": hsts == "1"}
    return act(request, u, "site_web", f"{d} {flags}", "Performans ve güvenlik ayarları kaydedildi",
               f"/sites/{d}/nginx", domain=d, **flags)


# ---------------- klonlama ----------------

@router.post("/sites/{domain}/clone")
def site_clone(request: Request, domain: str, csrf: str = Form(""), target: str = Form(""),
               copy_dbs: str = Form("")):
    u = need(request, csrf)
    d = chk(domain)
    t = target.strip().lower().removeprefix("http://").removeprefix("https://").strip("/")
    return act(request, u, "site_clone", f"{d} -> {t}", "", f"/sites/{d}", domain=d, target=t,
               copy_dbs=(copy_dbs == "1"))
