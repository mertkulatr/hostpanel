"""Hizmet sağlama API'si (müşteri sitesi / faturalama sistemi için).

Kimlik: `Authorization: Bearer hp_<id>_<gizli>` (Müşteriler > API anahtarları). Yönetici anahtarı tüm
müşteri/bayi hesaplarını, bayi anahtarı yalnızca kendi müşterilerini yönetir. Gövde JSON'dur.
"""
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

import accounts as A
from core import PANEL_DOMAIN, ip_of, q

router = APIRouter(prefix="/api/v1")


class ApiError(Exception):
    def __init__(self, status, msg):
        self.status, self.msg = status, msg


def _log(actor, request, action, detail=""):
    import time
    q("INSERT INTO audit(ts,admin,ip,action,detail) VALUES(?,?,?,?,?)",
      (int(time.time()), f"{actor['username']} (api:{actor['key_name']})"[:64], ip_of(request),
       ("api_" + action)[:64], detail[:500]))


def _auth(request):
    actor = A.api_auth(request.headers.get("authorization"), ip_of(request))
    if not actor:
        raise ApiError(401, "geçersiz API anahtarı")
    return actor


_TEXT = {"username", "email", "name", "note", "password", "role", "domain", "php", "reason"}


async def _body(request):
    if request.headers.get("content-length") in (None, "0"):
        return {}
    try:
        b = await request.json()
    except ValueError:
        raise ApiError(400, "gövde geçerli JSON olmalı")
    if not isinstance(b, dict):
        raise ApiError(400, "gövde bir JSON nesnesi olmalı")
    for k, v in b.items():
        if k in _TEXT and v is not None:
            if isinstance(v, (dict, list, bool)):
                raise ApiError(422, f"{k} metin olmalı")
            b[k] = v = str(v)
        if isinstance(v, str):
            try:
                v.encode()
            except UnicodeEncodeError:   # yarım kalmış \ud800 benzeri kaçış
                raise ApiError(422, f"{k} geçersiz karakter içeriyor")
    return b


def _acc(actor, username):
    t = A.by_name(str(username).lower())
    if not A.manageable(actor, t):
        raise ApiError(404, "hesap bulunamadı")
    return t


def _base(request):
    return f"https://{PANEL_DOMAIN}" if PANEL_DOMAIN else str(request.base_url).rstrip("/")


def _box_max_used(domain):
    try:
        return max([b["quota_used"] or 0 for b in A.call("mail_mailboxes", domain=domain)] or [0])
    except (RuntimeError, OSError):
        return 0


def _view(t):
    sm = A.summary(t)
    return {"username": t["username"], "role": t["role"], "email": t["email"] or "", "name": t["name"] or "",
            "suspended": bool(t["suspended"]), "created": t["created"],
            "services": sorted(A.services_of(t)), "moved_to": t["moved_to"] or "",
            "customers": [c["username"] for c in A.children(t["id"])],
            "package": {"disk_mb": t["disk_mb"], "mail_mb": t["mail_mb"] or 0, "max_sites": t["max_sites"],
                        "max_mailboxes": t["max_mailboxes"], "mailbox_mb": A.box_cap(t), "max_dbs": t["max_dbs"] or 0,
                        "max_ftp": t["max_ftp"] or 0},
            "databases_used": sm["dbs"], "ftp_used": sm["ftp"],
            "allocated": sm["alloc"], "used_bytes": sm["used"],
            "resources": [{"type": "site" if x["kind"] == "site" else "mail", "domain": x["name"],
                           "quota_mb": x["quota_mb"], "used_bytes": x["used"],
                           **({"mailboxes": x["count"], "mailboxes_used": x.get("mailboxes", 0),
                               "mailbox_max_used_bytes": _box_max_used(x["name"])}
                              if x["kind"] != "site" else {"databases": x["dbs"], "ftp": x["ftp"]})} for x in sm["items"]]}


def endpoint(fn):
    """Kimlik doğrula, gövdeyi oku, işi iş parçacığında çalıştır (helper çağrıları bloklar), JSON döndür."""
    import inspect

    from starlette.concurrency import run_in_threadpool

    async def wrap(request: Request, **kw):
        try:
            actor = _auth(request)
            body = await _body(request) if request.method in ("POST", "PATCH") else {}
            res = await run_in_threadpool(fn, request, actor, body, **kw)
            return JSONResponse({"ok": True, **res})
        except ApiError as e:
            return JSONResponse({"ok": False, "error": e.msg}, status_code=e.status)
        except A.AccountError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=422)
        except (RuntimeError, OSError) as e:
            return JSONResponse({"ok": False, "error": f"sunucu hatası: {e}"}, status_code=502)

    sig = inspect.signature(fn)
    params = [inspect.Parameter("request", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=Request)]
    params += [x for n, x in sig.parameters.items() if n not in ("request", "actor", "b")]
    wrap.__signature__ = sig.replace(parameters=params)
    wrap.__name__ = fn.__name__
    return wrap


@router.get("/ping")
@endpoint
def ping(request, actor, b):
    out = {"account": actor["username"], "role": actor["role"]}
    if A.is_admin(actor):
        out["disk"] = _disk()
    return out


def _disk():
    """Site, e-posta ve veritabanlarının durduğu bölümlerden en az boş yeri olan (MB)."""
    import os
    seen = []
    for p in ("/", "/var/www", "/var/vmail", "/var/lib/mysql", "/var/lib/docker"):
        try:
            s = os.statvfs(p)
        except OSError:
            continue
        seen.append((s.f_bavail * s.f_frsize >> 20, s.f_blocks * s.f_frsize >> 20))
    free, total = min(seen)
    return {"free_mb": free, "total_mb": total}


@router.get("/accounts")
@endpoint
def list_accounts(request, actor, b):
    return {"accounts": [{"username": a["username"], "role": a["role"], "email": a["email"] or "",
                          "suspended": bool(a["suspended"])} for a in A.accounts_for(actor)]}


@router.post("/accounts")
@endpoint
def create_account(request, actor, b):
    r = A.provision(actor, b.get("username"), b.get("email", ""), b.get("name", ""), b.get("password") or None,
                    b.get("role", "customer"), b.get("disk_mb", 0), b.get("max_sites", 1),
                    b.get("max_mailboxes", 10), str(b.get("domain") or ""), str(b.get("php") or "8.3"),
                    b.get("site_quota_mb"), bool(b.get("mail", False)), b.get("mail_quota_mb"),
                    b.get("mailboxes"), note=str(b.get("note", "")), mail_mb=b.get("mail_mb", 0),
                    services=b.get("services"), mailbox_mb=b.get("mailbox_mb", 0),
                    max_dbs=b.get("max_dbs", 0), max_ftp=b.get("max_ftp", 0))
    t = r["account"]
    _log(actor, request, "account_create", f"{t['username']} {r['site'] or ''}")
    tok = A.sso_create(f"api:{actor['key_name']}", t)
    out = {"account": _view(A.get(t["id"])), "login_url": f"{_base(request)}/sso/{tok}",
           "warnings": r["warnings"]}
    if r["password"]:
        out["password"] = r["password"]
    return out


@router.get("/accounts/{username}")
@endpoint
def get_account(request, actor, b, username: str):
    return {"account": _view(_acc(actor, username))}


@router.patch("/accounts/{username}")
@endpoint
def update_account(request, actor, b, username: str):
    t = _acc(actor, username)
    t = A.update(actor, t, b.get("disk_mb"), b.get("max_sites"), b.get("max_mailboxes"), b.get("email"),
                 b.get("name"), b.get("note"), b.get("mail_mb"), b.get("services"), b.get("mailbox_mb"),
                 drop_sites=b.get("delete_sites") if isinstance(b.get("delete_sites"), list) else None,
                 max_dbs=b.get("max_dbs"), max_ftp=b.get("max_ftp"))
    if b.get("password"):
        A.set_password(actor, t, b["password"])
    # pakete yeni eklenen hizmet için alan adının sitesi / e-postası açılır (ör. e-posta paketi -> web paketi)
    warnings = []
    dom = str(b.get("domain") or "").strip().lower()
    if dom:
        try:
            want = b.get("ensure") if isinstance(b.get("ensure"), list) else ["web", "mail"]
            made = A.ensure_services(actor, t, dom, str(b.get("php") or "8.3"), want)
        except A.AccountError as e:
            made = []
            warnings.append(str(e))
        for m in made:
            _log(actor, request, "account_update", f"{t['username']} {m}")
        t = A.get(t["id"])
    for d_ in (b.get("delete_sites") or []) if isinstance(b.get("delete_sites"), list) else []:
        _log(actor, request, "site_delete", f"{t['username']} {d_} (paket değişikliği)")
    _log(actor, request, "account_update", t["username"])
    return {"account": _view(t), "warnings": warnings}


@router.post("/accounts/{username}/suspend")
@endpoint
def suspend_account(request, actor, b, username: str):
    t = _acc(actor, username)
    errs = A.suspend(actor, t, True, str(b.get("reason", ""))[:200])
    _log(actor, request, "account_suspend", t["username"])
    return {"warnings": errs}


@router.post("/accounts/{username}/unsuspend")
@endpoint
def unsuspend_account(request, actor, b, username: str):
    t = _acc(actor, username)
    errs = A.suspend(actor, t, False)
    _log(actor, request, "account_unsuspend", t["username"])
    return {"warnings": errs}


@router.post("/accounts/{username}/moved")
@endpoint
def moved_account(request, actor, b, username: str):
    """Hesap başka bir Hostpanel'e taşındı (url boşsa işaret kalkar)."""
    t = _acc(actor, username)
    url = A.mark_moved(actor, t, str(b.get("url") or ""))
    _log(actor, request, "account_moved", f"{t['username']} {url or '(kaldırıldı)'}")
    return {"moved_to": url}


@router.delete("/accounts/{username}")
@endpoint
def delete_account(request, actor, b, username: str):
    t = _acc(actor, username)
    keep = request.query_params.get("keep_data") == "1"
    A.delete(actor, t, delete_data=not keep)
    _log(actor, request, "account_delete", t["username"] + (" (veri korundu)" if keep else ""))
    return {"deleted": t["username"]}


@router.post("/accounts/{username}/sso")
@endpoint
def sso_link(request, actor, b, username: str):
    t = _acc(actor, username)
    tok = A.sso_create(f"api:{actor['key_name']}", t)
    _log(actor, request, "sso", t["username"])
    return {"login_url": f"{_base(request)}/sso/{tok}", "expires_in": A.SSO_TTL}


@router.post("/accounts/{username}/sites")
@endpoint
def add_site(request, actor, b, username: str):
    t = _acc(actor, username)
    d = A.add_site(actor, t, str(b.get("domain", "")), str(b.get("php") or "8.3"), b.get("quota_mb", 0))
    _log(actor, request, "site_add", f"{t['username']} {d}")
    return {"domain": d}


@router.delete("/accounts/{username}/sites/{domain}")
@endpoint
def remove_site(request, actor, b, username: str, domain: str):
    """Hesabın sitesini kaldırır (dosyalar ve veritabanı dökümleri yönetici için arşivlenir)."""
    t = _acc(actor, username)
    r = A.remove_site(actor, t, domain)
    _log(actor, request, "site_delete", f"{t['username']} {r.get('deleted')} arşiv={r.get('archived_to') or '-'}")
    return {"deleted": r.get("deleted"), "account": _view(A.get(t["id"]))}


@router.post("/accounts/{username}/mail")
@endpoint
def add_mail(request, actor, b, username: str):
    t = _acc(actor, username)
    d = A.add_maildomain(actor, t, str(b.get("domain", "")), b.get("quota_mb", 1024), b.get("mailboxes", 5))
    _log(actor, request, "mail_add", f"{t['username']} {d}")
    return {"domain": d}


@router.post("/accounts/{username}/dns")
@endpoint
def account_dns(request, actor, b, username: str):
    """Hesabın sitelerine ve e-posta alan adlarına girilmesi gereken DNS kayıtları (eksik DKIM anahtarı üretilir)."""
    t = _acc(actor, username)
    info = A.call("server_info")
    ip = info.get("ip") or ""
    out = []
    for x in A.summary(t)["items"]:
        d = x["name"]
        if x["kind"] == "site":
            recs = [{"type": "A", "name": d, "value": ip}, {"type": "A", "name": f"www.{d}", "value": ip}] if ip else []
            out.append({"domain": d, "kind": "site", "records": recs})
            continue
        dns = A.call("mail_dns", domain=d)
        if not dns.get("dkim"):
            try:
                A.call("mail_dkim_generate", domain=d)
                dns = A.call("mail_dns", domain=d)
            except (RuntimeError, OSError):
                pass
        # sunucunun kendi A ve PTR kaydı müşterinin işi değil: yalnızca kendi alan adına ekleyeceği kayıtlar gider
        own = [r for r in dns.get("records", []) if r["type"] != "PTR" and not (r["type"] == "A" and r["name"] == dns.get("hostname"))]
        out.append({"domain": d, "kind": "mail", "hostname": dns.get("hostname", ""),
                    "records": [{k: r[k] for k in ("type", "name", "value")} for r in own]})
    _log(actor, request, "dns_info", t["username"])
    return {"server_ip": ip, "domains": out}
