"""Müşteri / bayi yönetimi (yönetici ve bayiler için)."""
import re
from fastapi import APIRouter, Form, Request
from fastapi.exceptions import HTTPException

import accounts as A
from core import (COOKIE, CUST_IDLE_MIN, CUST_SESSION_MIN, audit, call, need, open_session, pref, pref_set, put_secret,
                  redirect, render, set_cookie)

router = APIRouter()


def _int(v, default=0):
    try:
        return int(str(v).strip() or default)
    except (TypeError, ValueError):
        return default


def _target(u, aid):
    t = A.get(aid)
    if not A.manageable(u, t):
        raise HTTPException(status_code=404)
    return t


def _panel_url(request):
    from core import PANEL_DOMAIN
    return f"https://{PANEL_DOMAIN}" if PANEL_DOMAIN else str(request.base_url).rstrip("/")


# ---------------- API anahtarları ----------------

@router.get("/customers/api")
def api_page(request: Request):
    u = need(request)
    return render(request, "customers_api.html", u, keys=A.api_keys(u), base=_panel_url(request),
                  cust_total=pref("cust_session_min", CUST_SESSION_MIN), cust_idle=pref("cust_idle_min", CUST_IDLE_MIN))


@router.post("/customers/api")
def api_create(request: Request, csrf: str = Form(""), name: str = Form(""), ips: str = Form("")):
    u = need(request, csrf)
    try:
        key = A.api_create(u, name.strip() or "Müşteri sitesi", ips)
    except A.AccountError as e:
        return redirect("/customers/api", err=str(e))
    audit(u["username"], request, "api_key_create", name[:60])
    sid = put_secret(u, {"title": "API anahtarı oluşturuldu", "items": [
        ("Anahtar", key), ("Not", "Bu anahtar bir daha gösterilmez; müşteri sitenin sunucusunda gizli tut.")]})
    return redirect("/customers/api", ok="API anahtarı oluşturuldu", secret=sid)


@router.post("/customers/session")
def session_settings(request: Request, csrf: str = Form(""), portal_url: str = Form(""),
                     total_min: str = Form("120"), idle_min: str = Form("30")):
    u = need(request, csrf)
    if u["role"] != "admin":
        return redirect("/customers/api", err="Bu ayar yalnızca yöneticiye açık.")
    url = portal_url.strip()
    if url and not re.fullmatch(r"https://[A-Za-z0-9.-]+(:\d+)?(/[^\s\"'<>]*)?", url):
        return redirect("/customers/api", err="Müşteri paneli adresi https:// ile başlayan geçerli bir adres olmalı.")
    try:
        t, i = int(total_min), int(idle_min)
    except ValueError:
        return redirect("/customers/api", err="Süreler dakika olarak sayı olmalı.")
    if not (10 <= t <= 1440 and 5 <= i <= t):
        return redirect("/customers/api", err="Toplam süre 10–1440 dk, hareketsizlik 5 dk ile toplam süre arasında olmalı.")
    pref_set("portal_url", url); pref_set("cust_session_min", t); pref_set("cust_idle_min", i)
    import core
    core._portal_cache[0] = 0
    audit(u["username"], request, "customer_session_settings", f"{url} {t}/{i} dk")
    return redirect("/customers/api", ok="Müşteri oturumu ayarları kaydedildi.")


@router.post("/customers/api/{kid}/delete")
def api_delete(request: Request, kid: str, csrf: str = Form("")):
    u = need(request, csrf)
    try:
        A.api_delete(u, kid)
    except A.AccountError as e:
        return redirect("/customers/api", err=str(e))
    audit(u["username"], request, "api_key_delete", kid)
    return redirect("/customers/api", ok="Anahtar silindi")


# ---------------- liste / oluşturma ----------------

@router.get("/customers")
def customers_page(request: Request):
    u = need(request)
    lv = A.live()
    rows = [A.summary(a, lv) for a in A.accounts_for(u)]
    mine = A.summary(A.get(u["admin_id"]), lv) if u["role"] == "reseller" else None
    try:
        versions = call("php_versions")
    except (RuntimeError, OSError):
        versions = []
    return render(request, "customers.html", u, rows=rows, mine=mine, versions=versions)


@router.post("/customers")
def customer_create(request: Request, csrf: str = Form(""), username: str = Form(""), email: str = Form(""),
                    name: str = Form(""), password: str = Form(""), role: str = Form("customer"),
                    disk_mb: str = Form("0"), max_sites: str = Form("1"), max_mailboxes: str = Form("10"),
                    domain: str = Form(""), php: str = Form("8.3"), site_quota_mb: str = Form(""),
                    mail: str = Form(""), mail_quota_mb: str = Form(""), note: str = Form(""),
                    mail_mb: str = Form("0"), services: list[str] = Form([]), services_form: str = Form(""), max_dbs: str = Form("0"),
                    max_ftp: str = Form("0")):
    u = need(request, csrf)
    if services_form and not services:
        return redirect("/customers", err="En az bir hizmet (web ya da e-posta) seçilmeli")
    try:
        r = A.provision(u, username, email, name, password or None, role, _int(disk_mb), _int(max_sites),
                        _int(max_mailboxes), domain.strip(), php,
                        _int(site_quota_mb) if site_quota_mb.strip() else None, mail == "1",
                        _int(mail_quota_mb) if mail_quota_mb.strip() else None, note=note,
                        mail_mb=_int(mail_mb), services=services or None, max_dbs=_int(max_dbs), max_ftp=_int(max_ftp))
    except (A.AccountError, RuntimeError, OSError) as e:
        audit(u["username"], request, "customer_create:HATA", f"{username} {e}")
        return redirect("/customers", err=str(e))
    acc = r["account"]
    audit(u["username"], request, "customer_create", f"{acc['username']} {r['site'] or ''}")
    items = [("Kullanıcı adı", acc["username"])]
    if r["password"]:
        items.append(("Şifre", r["password"]))
    items.append(("Panel", _panel_url(request)))
    sid = put_secret(u, {"title": f"{acc['username']} hesabı açıldı", "items": items})
    msg = "Hesap açıldı" + (f", {r['site']} web alanı hazır" if r["site"] else "") + \
          (" ve e-posta alan adı eklendi" if r["maildomain"] else "")
    return redirect(f"/customers/{acc['id']}", ok=msg, err="; ".join(r["warnings"]), secret=sid)


# ---------------- ayrıntı ----------------

@router.get("/customers/{aid}")
def customer_page(request: Request, aid: int):
    u = need(request)
    t = _target(u, aid)
    sm = A.summary(t)
    free = []
    if A.is_admin(u):
        owned = {r["name"] for r in A.q("SELECT name FROM owned")}
        try:
            free += [("site", s["domain"]) for s in call("site_list") if s["domain"] not in owned]
            free += [("maildomain", m["domain"]) for m in call("mail_domains") if m["domain"] not in owned]
        except (RuntimeError, OSError):
            pass
    try:
        versions = call("php_versions")
    except (RuntimeError, OSError):
        versions = []
    parent = A.get(t["parent_id"]) if t["parent_id"] else None
    return render(request, "customer.html", u, t=t, sm=sm, free=free, versions=versions, parent=parent,
                  kids=A.children(t["id"]), roles=A.ROLES)


def _do(request, u, t, fn, ok, action):
    try:
        res = fn()
    except (A.AccountError, RuntimeError, OSError) as e:
        audit(u["username"], request, action + ":HATA", f"{t['username']} {e}")
        return redirect(f"/customers/{t['id']}", err=str(e)), None
    audit(u["username"], request, action, t["username"])
    return redirect(f"/customers/{t['id']}", ok=ok), res


@router.post("/customers/{aid}/edit")
def customer_edit(request: Request, aid: int, csrf: str = Form(""), disk_mb: str = Form("0"),
                  max_sites: str = Form("0"), max_mailboxes: str = Form("0"), email: str = Form(""),
                  name: str = Form(""), note: str = Form(""), mail_mb: str = Form("0"),
                  services: list[str] = Form([]), services_form: str = Form(""), max_dbs: str = Form(""),
                  max_ftp: str = Form("")):
    u = need(request, csrf)
    t = _target(u, aid)
    if not services_form:
        services = None  # hizmet seçimi olmayan eski form: kapsam değişmez
    elif not services:
        return redirect(f"/customers/{t['id']}", err="En az bir hizmet (web ya da e-posta) seçilmeli")
    return _do(request, u, t, lambda: A.update(u, t, _int(disk_mb), _int(max_sites), _int(max_mailboxes),
                                               email, name, note, _int(mail_mb), services,
                                               max_dbs=_int(max_dbs) if max_dbs.strip() else None,
                                               max_ftp=_int(max_ftp) if max_ftp.strip() else None), "Paket güncellendi",
               "customer_edit")[0]


@router.post("/customers/{aid}/password")
def customer_password(request: Request, aid: int, csrf: str = Form(""), password: str = Form("")):
    u = need(request, csrf)
    t = _target(u, aid)
    resp, gen = _do(request, u, t, lambda: A.set_password(u, t, password or None), "Şifre değiştirildi",
                    "customer_password")
    if gen:
        sid = put_secret(u, {"title": f"{t['username']} yeni şifre", "items": [("Şifre", gen)]})
        return redirect(f"/customers/{t['id']}", ok="Yeni şifre oluşturuldu", secret=sid)
    return resp


@router.post("/customers/{aid}/2fa-off")
def customer_2fa_off(request: Request, aid: int, csrf: str = Form("")):
    u = need(request, csrf)
    t = _target(u, aid)
    return _do(request, u, t, lambda: A.reset_2fa(u, t), "2FA kapatıldı. Müşteri şifresiyle girip Hesabım sayfasından yeniden açabilir.", "customer_2fa_off")[0]


@router.post("/customers/{aid}/suspend")
def customer_suspend(request: Request, aid: int, csrf: str = Form(""), on: str = Form("1"),
                     note: str = Form("")):
    u = need(request, csrf)
    t = _target(u, aid)
    flag = on == "1"
    try:
        errs = A.suspend(u, t, flag, note)
    except A.AccountError as e:
        return redirect(f"/customers/{aid}", err=str(e))
    audit(u["username"], request, "customer_suspend" if flag else "customer_unsuspend", t["username"])
    return redirect(f"/customers/{aid}", ok="Hesap askıya alındı" if flag else "Hesap yeniden açıldı",
                    err="; ".join(errs))


@router.post("/customers/{aid}/moved")
def customer_moved(request: Request, aid: int, csrf: str = Form(""), url: str = Form("")):
    u = need(request, csrf)
    t = _target(u, aid)
    try:
        url = A.mark_moved(u, t, url)
    except A.AccountError as e:
        return redirect(f"/customers/{aid}", err=str(e))
    audit(u["username"], request, "customer_moved", f"{t['username']} {url or '(kaldırıldı)'}")
    return redirect(f"/customers/{aid}", ok="Müşteri girişte yeni panele yönlendirilecek" if url else "Taşındı işareti kaldırıldı")


@router.post("/customers/{aid}/delete")
def customer_delete(request: Request, aid: int, csrf: str = Form(""), confirm: str = Form(""),
                    keep: str = Form("")):
    u = need(request, csrf)
    t = _target(u, aid)
    if confirm.strip() != t["username"]:
        return redirect(f"/customers/{aid}", err="Silmek için kullanıcı adını aynen yaz")
    try:
        A.delete(u, t, delete_data=keep != "1")
    except A.AccountError as e:
        return redirect(f"/customers/{aid}", err=str(e))
    audit(u["username"], request, "customer_delete", t["username"] + (" (veriler korundu)" if keep == "1" else ""))
    return redirect("/customers", ok=f"{t['username']} silindi")


@router.post("/customers/{aid}/login")
def customer_login(request: Request, aid: int, csrf: str = Form("")):
    """Müşteri olarak gir: kendi oturumun saklanır, 'Kendi hesabıma dön' ile geri gelirsin."""
    u = need(request, csrf)
    t = _target(u, aid)
    if t["suspended"]:
        return redirect(f"/customers/{aid}", err="Hesap askıda")
    tok = open_session(request, t, impersonator=u["username"])
    audit(u["username"], request, "customer_impersonate", t["username"])
    resp = redirect("/")
    resp.set_cookie("hp_return", request.cookies.get(COOKIE, ""), max_age=8 * 3600, httponly=True, secure=True,
                    samesite="strict", path="/")
    return set_cookie(resp, tok)


@router.post("/customers/{aid}/sso")
def customer_sso(request: Request, aid: int, csrf: str = Form("")):
    u = need(request, csrf)
    t = _target(u, aid)
    try:
        tok = A.sso_create(u["username"], t)
    except A.AccountError as e:
        return redirect(f"/customers/{aid}", err=str(e))
    audit(u["username"], request, "customer_sso_link", t["username"])
    sid = put_secret(u, {"title": "Tek kullanımlık giriş bağlantısı", "items": [
        ("Bağlantı", f"{_panel_url(request)}/sso/{tok}"), ("Geçerlilik", f"{A.SSO_TTL} saniye, tek kullanım")]})
    return redirect(f"/customers/{aid}", secret=sid)


# ---------------- kaynaklar ----------------

@router.post("/customers/{aid}/sites")
def customer_site(request: Request, aid: int, csrf: str = Form(""), domain: str = Form(""),
                  php: str = Form("8.3"), quota_mb: str = Form("0")):
    u = need(request, csrf)
    t = _target(u, aid)
    return _do(request, u, t, lambda: A.add_site(u, t, domain, php, _int(quota_mb)), "Web alanı oluşturuldu",
               "customer_site_add")[0]


@router.post("/customers/{aid}/mail")
def customer_mail(request: Request, aid: int, csrf: str = Form(""), domain: str = Form(""),
                  quota_mb: str = Form("1024"), mailboxes: str = Form("5")):
    u = need(request, csrf)
    t = _target(u, aid)
    return _do(request, u, t, lambda: A.add_maildomain(u, t, domain, _int(quota_mb), _int(mailboxes)),
               "E-posta alan adı eklendi", "customer_mail_add")[0]


@router.post("/customers/{aid}/quota")
def customer_quota(request: Request, aid: int, csrf: str = Form(""), kind: str = Form(""), name: str = Form(""),
                   quota_mb: str = Form("0"), count: str = Form("")):
    u = need(request, csrf)
    t = _target(u, aid)
    if kind not in ("site", "maildomain") or A.owner(kind, name) != t["id"]:
        return redirect(f"/customers/{aid}", err="kaynak bulunamadı")
    return _do(request, u, t, lambda: A.set_resource(u, kind, name, _int(quota_mb),
                                                     _int(count) if count.strip() else None),
               f"{name} kotası güncellendi", "customer_quota")[0]


@router.post("/customers/{aid}/assign")
def customer_assign(request: Request, aid: int, csrf: str = Form(""), item: str = Form(""),
                    quota_mb: str = Form("0"), count: str = Form("0")):
    u = need(request, csrf)
    t = _target(u, aid)
    kind, _, name = item.partition(":")
    if kind not in ("site", "maildomain") or not name:
        return redirect(f"/customers/{aid}", err="kaynak seç")
    return _do(request, u, t, lambda: A.assign(u, t, kind, name, _int(quota_mb), _int(count)),
               f"{name} hesaba atandı", "customer_assign")[0]


@router.post("/customers/{aid}/unassign")
def customer_unassign(request: Request, aid: int, csrf: str = Form(""), kind: str = Form(""),
                      name: str = Form("")):
    u = need(request, csrf)
    t = _target(u, aid)
    if A.owner(kind, name) != t["id"]:
        return redirect(f"/customers/{aid}", err="kaynak bulunamadı")
    return _do(request, u, t, lambda: A.unassign(u, kind, name), f"{name} hesaptan ayrıldı (yöneticiye geçti)",
               "customer_unassign")[0]
