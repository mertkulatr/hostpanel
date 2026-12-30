import re

from fastapi import APIRouter, Form, Request

import accounts as A
from core import act, audit, call, need, put_secret, redirect, render

router = APIRouter()
DOM = re.compile(r"[a-z0-9.-]{4,253}")


def mdom(d):
    from fastapi import HTTPException
    if not DOM.fullmatch(d or ""):
        raise HTTPException(status_code=404)
    return d


@router.get("/mail")
def mail_page(request: Request):
    u = need(request)
    try:
        status = call("mail_status")
        domains = A.visible(u, "maildomain", call("mail_domains")) if status.get("configured") and status.get("ok") else []
        sites = [s["domain"] for s in A.visible(u, "site", call("site_list"))]
    except (RuntimeError, OSError) as e:
        return render(request, "mail.html", u, ms={}, domains=[], suggest=[], err=str(e))
    have = {x["domain"] for x in domains}
    # normal müşteri: tek e-posta alan adı varsa doğrudan yönetim sayfası açılır
    if u["role"] == "customer" and len(domains) == 1 and not request.query_params.get("err"):
        return redirect(f"/mail/{mdom(domains[0]['domain'])}")
    opts = None
    if not status.get("backend") and A.is_admin(u):
        try:
            opts = call("mail_options")
        except (RuntimeError, OSError) as e:
            return render(request, "mail.html", u, ms={}, domains=[], suggest=[], err=str(e))
    pkg = A.summary(A.get(u["admin_id"])) if not A.is_admin(u) else None
    return render(request, "mail.html", u, ms=status, domains=domains, pkg=pkg, o=opts, tab="domains",
                  suggest=[s for s in sites if s not in have])


@router.post("/mail/setup")
def mail_setup(request: Request, csrf: str = Form("")):
    u = need(request, csrf)
    return act(request, u, "mail_setup", "mailcow API", "", "/mail")


@router.post("/mail/domains")
def domain_add(request: Request, csrf: str = Form(""), domain: str = Form(""),
               mailboxes: int = Form(10), quota_mb: int = Form(10240),
               def_quota_mb: int = Form(2048), description: str = Form("")):
    u = need(request, csrf)
    d = domain.strip().lower()
    try:
        if A.is_admin(u):
            call("mail_domain_add", domain=d, mailboxes=mailboxes, quota_mb=quota_mb,
                 def_quota_mb=def_quota_mb, description=description)
            A.q("DELETE FROM owned WHERE kind = 'maildomain' AND name = ?", (d,))   # eski sahiplik kaydı geçerli olmasın
        else:
            A.add_maildomain(u, A.get(u["admin_id"]), d, quota_mb, mailboxes, def_quota_mb, description)
        audit(u["username"], request, "mail_domain_add", d)
    except (A.AccountError, RuntimeError, OSError) as e:
        return redirect("/mail", err=str(e))
    return redirect(f"/mail/{mdom(d)}", ok=f"{d} e-posta alan adı eklendi. DNS kayıtlarını aşağıdan kontrol et.")


@router.get("/mail/{domain}")
def mail_domain(request: Request, domain: str):
    u = need(request)
    d = mdom(domain)
    try:
        doms = {x["domain"]: x for x in call("mail_domains")}
        if d not in doms:
            return redirect("/mail", err=f"{d} e-posta alan adları arasında yok")
        boxes = call("mail_mailboxes", domain=d)
        aliases = call("mail_aliases", domain=d)
        dns = call("mail_dns", domain=d)
        status = call("mail_status")
    except (RuntimeError, OSError) as e:
        return redirect("/mail", err=str(e))
    o = A.owner("maildomain", d)
    return render(request, "mail_domain.html", u, d=d, dom=doms[d], boxes=boxes,
                  aliases=aliases, dns=dns, ms=status, cap=A.box_cap(A.get(o)) if o else 0)


@router.get("/mail/{domain}/detail")
def domain_detail(request: Request, domain: str):
    """Alan adının detaylı oturum ve ileti kayıtları; helper başka müşterilerin bilgisini satırlardan çıkarır."""
    from routes.logarchive import events_page
    from routes.mailsrv import MAIL_VIEWS
    u = need(request)
    d = mdom(domain)
    return events_page(request, u, "mail_detail.html", MAIL_VIEWS, f"/mail/{d}/detail", fixed=d, since=A.since(u, "maildomain", d), d=d)


@router.post("/mail/{domain}/detail")
def domain_detail_csv(request: Request, domain: str, csrf: str = Form(""), view: str = Form(""), ip: str = Form(""), text: str = Form(""),
                      result: str = Form(""), start: str = Form("", alias="from"), to: str = Form("")):
    from routes.logarchive import events_download
    from routes.mailsrv import MAIL_VIEWS
    u = need(request, csrf)
    d = mdom(domain)
    return events_download(request, u, {"view": view, "ip": ip, "text": text, "result": result, "from": start, "to": to}, MAIL_VIEWS, f"/mail/{d}/detail", fixed=d,
                           since=A.since(u, "maildomain", d))


@router.get("/mail/{domain}/problems")
def domain_problems(request: Request, domain: str):
    """Alan adının giriş ve teslim sorunları, nedenleriyle; müşteri yalnızca kendi alan adını görür (core.authorize)."""
    from routes.mailsrv import problem_args
    u, a = need(request), problem_args(request)
    d = mdom(domain)
    try:
        pr = call("mail_problems", _timeout=300, domain=d, since=A.since(u, "maildomain", d), **a)
    except (RuntimeError, OSError) as e:
        return redirect(f"/mail/{d}", err=str(e))
    return render(request, "mail_problems.html", u, d=d, pr=pr, bx=a["box"], base=f"/mail/{d}/problems")


@router.get("/mail/{domain}/log")
def domain_log(request: Request, domain: str):
    """Alan adının posta kayıtları; müşteri yalnızca kendi alan adını görür (core.authorize)."""
    from routes.mailsrv import HOURS, STATUS, log_args
    u = need(request)
    d = mdom(domain)
    f = log_args(request)
    try:
        lg = call("mail_log", domain=d, limit=300, since=A.since(u, "maildomain", d), **f)
    except (RuntimeError, OSError) as e:
        return redirect(f"/mail/{d}", err=str(e))
    return render(request, "mail_log.html", u, d=d, lg=lg, f=f, STATUS=STATUS, HOURS=HOURS)


@router.post("/mail/{domain}/edit")
def domain_edit(request: Request, domain: str, csrf: str = Form(""), mailboxes: int = Form(10),
                quota_mb: int = Form(10240), def_quota_mb: int = Form(2048),
                active: str = Form(""), daily_limit: str = Form("")):
    u = need(request, csrf)
    d = mdom(domain)
    # gönderim sınırını yalnızca sunucu yöneticisi değiştirebilir
    extra = {"daily_limit": daily_limit.strip()} if daily_limit.strip() and A.is_admin(u) else {}
    if A.owner("maildomain", d) is not None:
        # müşteriye ait: kota ve kutu sayısı hesabın payından düşülür
        try:
            A.set_resource(u, "maildomain", d, quota_mb, mailboxes)
        except (A.AccountError, RuntimeError, OSError) as e:
            return redirect(f"/mail/{d}", err=str(e))
        return act(request, u, "mail_domain_edit", d, "Alan adı ayarları kaydedildi", f"/mail/{d}",
                   domain=d, def_quota_mb=min(def_quota_mb, quota_mb,
                                              A.box_cap(A.get(A.owner("maildomain", d))) or quota_mb),
                   active=(active == "1"), **extra)
    return act(request, u, "mail_domain_edit", d, "Alan adı ayarları kaydedildi", f"/mail/{d}",
               domain=d, mailboxes=mailboxes, quota_mb=quota_mb, def_quota_mb=def_quota_mb,
               active=(active == "1"), **extra)


@router.post("/mail/{domain}/approve")
def domain_approve(request: Request, domain: str, csrf: str = Form("")):
    """MX kaydı beklenmeden posta akışını açar; yalnızca sunucu yöneticisi."""
    from fastapi import HTTPException
    u = need(request, csrf)
    d = mdom(domain)
    if not A.is_admin(u):
        raise HTTPException(status_code=403)
    return act(request, u, "mail_domain_edit", f"{d} onay", "Alan adı onaylandı", f"/mail/{d}", domain=d, approve=True)


@router.post("/mail/{domain}/delete")
def domain_delete(request: Request, domain: str, csrf: str = Form(""), confirm: str = Form("")):
    u = need(request, csrf)
    d = mdom(domain)
    if confirm.strip() != d:
        return redirect(f"/mail/{d}", err="Silmek için alan adını aynen yaz")
    try:
        call("mail_domain_delete", domain=d)
        A.forget("maildomain", d)
        audit(u["username"], request, "mail_domain_delete", d)
    except (RuntimeError, OSError) as e:
        return redirect(f"/mail/{d}", err=f"{e} (önce posta kutularını silmen gerekebilir)")
    return redirect("/mail", ok=f"{d} silindi")


@router.post("/mail/{domain}/mailboxes")
def box_add(request: Request, domain: str, csrf: str = Form(""), local_part: str = Form(""),
            name: str = Form(""), password: str = Form(""), quota_mb: int = Form(2048)):
    u = need(request, csrf)
    d = mdom(domain)
    import secrets
    pw = password or secrets.token_urlsafe(12) + "7x"  # harf ve rakam kuralını hep karşılar
    try:
        o = A.owner("maildomain", d)
        if o:
            A.check_box_quota(A.get(o), quota_mb)
        r = call("mail_mailbox_add", domain=d, local_part=local_part.strip().lower(), name=name,
                 password=pw, quota_mb=quota_mb)
        audit(u["username"], request, "mail_mailbox_add", r["username"])
    except (A.AccountError, RuntimeError, OSError) as e:
        return redirect(f"/mail/{d}", err=str(e))
    st = _status()
    sid = put_secret(u, {"title": "Posta kutusu oluşturuldu", "items": [
        ("E-posta", r["username"]), ("Şifre", pw), ("IMAP", f"{st.get('hostname', '')}:993 (SSL)"),
        ("SMTP", f"{st.get('hostname', '')}:465 (SSL) veya 587 (STARTTLS)"),
        ("Webmail", st.get("webmail", ""))]})
    return redirect(f"/mail/{d}", ok=f"{r['username']} oluşturuldu", secret=sid)


def _status():
    try:
        return call("mail_status")
    except (RuntimeError, OSError):
        return {}


@router.post("/mail/{domain}/mailboxes/edit")
def box_edit(request: Request, domain: str, csrf: str = Form(""), username: str = Form(""),
             password: str = Form(""), quota_mb: str = Form(""), name: str = Form(""),
             active: str = Form(""), daily_limit: str = Form(""), reset_2fa: str = Form("")):
    u = need(request, csrf)
    d = mdom(domain)
    params = {"username": username, "active": active == "1", "name": name, "domain": d}
    if daily_limit.strip() and A.is_admin(u):
        params["daily_limit"] = daily_limit.strip()
    if password:
        params["password"] = password
    if reset_2fa == "1":
        params["reset_2fa"] = True
    if quota_mb.strip():
        params["quota_mb"] = quota_mb.strip()
        o = A.owner("maildomain", d)
        try:
            if o:
                A.check_box_quota(A.get(o), quota_mb.strip())
        except A.AccountError as e:
            return redirect(f"/mail/{d}", err=str(e))
    return act(request, u, "mail_mailbox_edit", username, f"{username} güncellendi",
               f"/mail/{d}", **params)


@router.post("/mail/{domain}/mailboxes/delete")
def box_delete(request: Request, domain: str, csrf: str = Form(""), username: str = Form(""),
               confirm: str = Form("")):
    u = need(request, csrf)
    d = mdom(domain)
    if confirm.strip() != username:
        return redirect(f"/mail/{d}", err="Silmek için e-posta adresini aynen yaz")
    return act(request, u, "mail_mailbox_delete", username, f"{username} silindi", f"/mail/{d}",
               username=username, domain=d)


@router.post("/mail/{domain}/aliases")
def alias_add(request: Request, domain: str, csrf: str = Form(""), address: str = Form(""),
              goto: str = Form("")):
    u = need(request, csrf)
    d = mdom(domain)
    addr = address.strip().lower()
    if addr and "@" not in addr:
        addr = f"{addr}@{d}"
    return act(request, u, "mail_alias_add", f"{addr} -> {goto}", "Yönlendirme eklendi",
               f"/mail/{d}", domain=d, address=addr, goto=goto)


@router.post("/mail/{domain}/aliases/{aid}/delete")
def alias_delete(request: Request, domain: str, aid: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = mdom(domain)
    return act(request, u, "mail_alias_delete", f"{d} #{aid}", "Yönlendirme silindi",
               f"/mail/{d}", id=aid, domain=d)


@router.post("/mail/{domain}/dkim")
def dkim_gen(request: Request, domain: str, csrf: str = Form("")):
    u = need(request, csrf)
    d = mdom(domain)
    return act(request, u, "mail_dkim_generate", d, "DKIM anahtarı oluşturuldu", f"/mail/{d}",
               domain=d)
