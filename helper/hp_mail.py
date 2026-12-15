"""E-posta: mailcow API üzerinden alan adı, posta kutusu, yönlendirme ve DKIM yönetimi."""
import json
import re
import secrets
import ssl
import urllib.error
import urllib.request
from pathlib import Path

from hp_core import (
    MAILCOW_CONF, STATE_ROOT, HelperError, atomic, check_int, run, start_job,
)

MAILCOW_DIR = MAILCOW_CONF.parent
CONF = STATE_ROOT / "mailcow.json"
DOMAIN_RE = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
LOCAL_RE = re.compile(r"[a-z0-9._+-]{1,64}")
EMAIL_RE = re.compile(r"[a-z0-9._+-]{1,64}@(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
PW_RE = re.compile(r"[^\s\x00]{8,128}")


def _conf_value(key):
    try:
        for line in (MAILCOW_DIR / "mailcow.conf").read_text().splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return None


def hostname():
    return _conf_value("MAILCOW_HOSTNAME") or "localhost"


def _cfg():
    try:
        return json.loads(CONF.read_text())
    except (FileNotFoundError, ValueError):
        return None


def api(method, path, body=None, timeout=30):
    cfg = _cfg()
    if not cfg:
        raise HelperError("mailcow API yapilandirilmamis")
    port = _conf_value("HTTPS_PORT") or "443"
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"https://127.0.0.1:{port}/api/v1/{path}", data=data,
                                 method=method)
    req.add_header("X-API-Key", cfg["key"])
    req.add_header("Host", hostname())
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise HelperError(f"mailcow API HTTP {e.code}: {e.read()[:200].decode('utf-8', 'replace')}")
    except (urllib.error.URLError, OSError) as e:
        raise HelperError(f"mailcow API'ye ulasilamadi: {e}")
    try:
        res = json.loads(raw) if raw else None
    except ValueError:
        raise HelperError("mailcow API gecersiz yanit: " + raw[:200])
    if isinstance(res, dict) and res.get("type") == "error":
        raise HelperError("mailcow: " + str(res.get("msg")))
    return res


def _check_result(res):
    """mailcow add/edit/delete yanıtları: [{"type": "success"|"danger"|"error", "msg": ...}]"""
    items = res if isinstance(res, list) else [res]
    errs = [i for i in items if isinstance(i, dict) and i.get("type") in ("danger", "error")]
    if errs:
        msg = errs[0].get("msg")
        raise HelperError("mailcow: " + (", ".join(map(str, msg)) if isinstance(msg, list) else str(msg)))
    return res


def check_domain(d):
    if not isinstance(d, str) or not DOMAIN_RE.fullmatch(d):
        raise HelperError("gecersiz alan adi")
    return d


def check_email(e):
    if not isinstance(e, str) or not EMAIL_RE.fullmatch(e.lower()):
        raise HelperError("gecersiz e-posta adresi")
    return e.lower()


def check_pw(pw):
    if not isinstance(pw, str) or not PW_RE.fullmatch(pw):
        raise HelperError("sifre en az 8 karakter olmali ve bosluk icermemeli")
    return pw


# ---------------- kurulum ----------------

def a_mail_status(p):
    cfg = _cfg()
    st = {"configured": bool(cfg), "hostname": hostname(),
          "installed": (MAILCOW_DIR / "mailcow.conf").exists()}
    if cfg:
        try:
            st["version"] = (api("GET", "get/status/version", timeout=10) or {}).get("version")
            st["ok"] = True
        except HelperError as e:
            st["ok"] = False
            st["error"] = str(e)
    return st


def a_mail_setup(p):
    if not (MAILCOW_DIR / "mailcow.conf").exists():
        raise HelperError("mailcow kurulu degil")
    return start_job("mail", "mailcow API kurulumu", _setup_job)


def _setup_job(job):
    conf = MAILCOW_DIR / "mailcow.conf"
    text = conf.read_text()
    key = _conf_value("API_KEY")
    if not key or not re.fullmatch(r"[A-Za-z0-9-]{20,}", key):
        key = "-".join(secrets.token_hex(6).upper() for _ in range(5))
    backup = conf.with_name("mailcow.conf.hostpanel-bak")
    if not backup.exists():
        atomic(backup, text, 0o600)
        job.log(f"mailcow.conf yedegi: {backup}")
    allow = "127.0.0.1,::1,172.22.1.1"
    net = _conf_value("IPV4_NETWORK")
    if net and re.fullmatch(r"\d+\.\d+\.\d+", net):
        allow = f"127.0.0.1,::1,{net}.1"
    lines, seen = [], set()
    for line in text.splitlines():
        if re.match(r"^#?\s*API_KEY=", line):
            line, _ = f"API_KEY={key}", seen.add("k")
        elif re.match(r"^#?\s*API_ALLOW_FROM=", line):
            line, _ = f"API_ALLOW_FROM={allow}", seen.add("a")
        lines.append(line)
    if "k" not in seen:
        lines.append(f"API_KEY={key}")
    if "a" not in seen:
        lines.append(f"API_ALLOW_FROM={allow}")
    atomic(conf, "\n".join(lines) + "\n", 0o600)
    job.log("API anahtari mailcow.conf'a yazildi, php-fpm-mailcow yeniden olusturuluyor...")
    rc, out = run(["docker", "compose", "up", "-d", "php-fpm-mailcow"], timeout=600,
                  cwd=str(MAILCOW_DIR))
    job.log(out[-1500:])
    if rc:
        raise HelperError("docker compose basarisiz")
    atomic(CONF, json.dumps({"key": key}), 0o600)
    import time
    for i in range(30):
        time.sleep(3)
        try:
            v = api("GET", "get/status/version", timeout=10)
            job.log(f"API calisiyor, mailcow surumu: {(v or {}).get('version')}")
            return {"ok": True}
        except HelperError as e:
            last = str(e)
    raise HelperError("API yanit vermedi: " + last)


# ---------------- alan adları ----------------

MB = 1024 * 1024


def a_mail_domains(p):
    res = api("GET", "get/domain/all") or []
    out = []
    for d in res if isinstance(res, list) else []:
        out.append({"domain": d.get("domain_name"), "active": str(d.get("active")) == "1",
                    "mailboxes": int(d.get("mboxes_in_domain") or 0),
                    "max_mailboxes": int(d.get("max_num_mboxes_for_domain") or 0),
                    "aliases": int(d.get("aliases_in_domain") or 0),
                    "quota_used": int(d.get("bytes_total") or 0),
                    "quota": int(d.get("max_quota_for_domain") or 0),
                    "def_quota": int(d.get("def_quota_for_mbox") or 0),
                    "max_quota_mbox": int(d.get("max_quota_for_mbox") or 0),
                    "description": d.get("description") or ""})
    return out


def a_mail_domain_add(p):
    d = check_domain(p.get("domain"))
    mboxes = check_int(p.get("mailboxes", 10), 1, 1000, "posta kutusu sayisi")
    quota = check_int(p.get("quota_mb", 10240), 100, 1024 * 1024, "toplam kota")
    # max_quota_mb: posta kutusu başına üst sınır (paketteki kişi başı kota); yoksa toplam kota
    maxq = check_int(p.get("max_quota_mb") or quota, 10, quota, "posta kutusu basina kota")
    defq = check_int(min(int(p.get("def_quota_mb") or 2048), maxq), 10, maxq, "varsayilan kota")
    body = {"domain": d, "description": str(p.get("description", ""))[:100],
            "aliases": 400, "mailboxes": mboxes, "defquota": defq, "maxquota": maxq,
            "quota": quota, "active": 1, "rl_value": "", "rl_frame": "s", "backupmx": 0,
            "relay_all_recipients": 0, "restart_sogo": 1}
    _check_result(api("POST", "add/domain", body))
    try:
        _check_result(api("POST", "add/dkim", {"domains": d, "dkim_selector": "dkim",
                                                 "key_size": 2048}))
    except HelperError:
        pass
    return {"domain": d}


def a_mail_domain_edit(p):
    d = check_domain(p.get("domain"))
    attr = {}
    if "active" in p:
        attr["active"] = 1 if p.get("active") else 0
    if "mailboxes" in p:
        attr["mailboxes"] = check_int(p["mailboxes"], 1, 1000, "posta kutusu sayisi")
    if "quota_mb" in p:
        attr["quota"] = attr["maxquota"] = check_int(p["quota_mb"], 100, 1024 * 1024, "kota")
    if p.get("max_quota_mb"):
        attr["maxquota"] = check_int(p["max_quota_mb"], 10, attr.get("quota") or 1024 * 1024, "posta kutusu basina kota")
    if "def_quota_mb" in p:
        attr["defquota"] = check_int(p["def_quota_mb"], 10, 1024 * 1024, "varsayilan kota")
    _check_result(api("POST", "edit/domain", {"items": [d], "attr": attr}))
    return {"domain": d}


def a_mail_domain_delete(p):
    d = check_domain(p.get("domain"))
    _check_result(api("POST", "delete/domain", [d]))
    return {"deleted": d}


# ---------------- posta kutuları ----------------

def a_mail_mailboxes(p):
    d = check_domain(p.get("domain"))
    res = api("GET", f"get/mailbox/all/{d}") or []
    out = []
    for m in res if isinstance(res, list) else []:
        out.append({"username": m.get("username"), "name": m.get("name") or "",
                    "active": str(m.get("active")) == "1" or m.get("active") is True
                    or str(m.get("active_int")) == "1",
                    "quota": int(m.get("quota") or 0), "quota_used": int(m.get("quota_used") or 0),
                    "messages": int(m.get("messages") or 0),
                    "last_login": (m.get("last_imap_login") or 0)})
    return out


def a_mail_mailbox_add(p):
    d = check_domain(p.get("domain"))
    local = str(p.get("local_part", "")).lower()
    if not LOCAL_RE.fullmatch(local):
        raise HelperError("gecersiz kullanici adi (harf, rakam . _ + -)")
    pw = check_pw(p.get("password"))
    quota = check_int(p.get("quota_mb", 2048), 0, 1024 * 1024, "kota")
    body = {"local_part": local, "domain": d, "name": str(p.get("name", ""))[:100],
            "quota": quota, "password": pw, "password2": pw, "active": "1",
            "force_pw_update": "0", "tls_enforce_in": "0", "tls_enforce_out": "0"}
    _check_result(api("POST", "add/mailbox", body))
    return {"username": f"{local}@{d}"}


def _bound(p):
    """Müşteri hesapları için: posta kutusu verilen alan adına ait olmalı."""
    u = check_email(p.get("username"))
    if p.get("domain") is not None and not u.endswith("@" + check_domain(p.get("domain"))):
        raise HelperError("bu posta kutusu bu alan adina ait degil")
    return u


def a_mail_mailbox_edit(p):
    u = _bound(p)
    attr = {}
    if p.get("password"):
        pw = check_pw(p["password"])
        attr["password"] = attr["password2"] = pw
    if "quota_mb" in p and p["quota_mb"] not in (None, ""):
        attr["quota"] = check_int(p["quota_mb"], 0, 1024 * 1024, "kota")
    if "active" in p:
        attr["active"] = "1" if p.get("active") else "0"
    if "name" in p and p["name"] is not None:
        attr["name"] = str(p["name"])[:100]
    if not attr:
        raise HelperError("degisiklik yok")
    _check_result(api("POST", "edit/mailbox", {"items": [u], "attr": attr}))
    return {"username": u}


def a_mail_mailbox_delete(p):
    u = _bound(p)
    _check_result(api("POST", "delete/mailbox", [u]))
    return {"deleted": u}


# ---------------- yönlendirmeler (alias) ----------------

def a_mail_aliases(p):
    d = check_domain(p.get("domain"))
    res = api("GET", "get/alias/all") or []
    out = []
    for a in res if isinstance(res, list) else []:
        addr = a.get("address", "")
        if addr.endswith("@" + d) or addr == "@" + d:
            out.append({"id": a.get("id"), "address": addr, "goto": a.get("goto", ""),
                        "active": str(a.get("active")) == "1" or str(a.get("active_int")) == "1"})
    return out


def a_mail_alias_add(p):
    d = check_domain(p.get("domain"))
    addr = str(p.get("address", "")).lower().strip()
    if addr.startswith("@"):
        if addr != "@" + d:
            raise HelperError("catch-all adresi bu alan adina ait olmali")
    else:
        addr = check_email(addr)
        if not addr.endswith("@" + d):
            raise HelperError("adres bu alan adina ait olmali")
    gotos = [g.strip().lower() for g in re.split(r"[,\s]+", str(p.get("goto", ""))) if g.strip()]
    if not gotos or len(gotos) > 50:
        raise HelperError("en az bir hedef adres gir")
    for g in gotos:
        check_email(g)
    _check_result(api("POST", "add/alias", {"address": addr, "goto": ",".join(gotos),
                                             "active": "1"}))
    return {"address": addr}


def a_mail_alias_delete(p):
    aid = p.get("id")
    if not isinstance(aid, (int, str)) or not str(aid).isdigit():
        raise HelperError("gecersiz id")
    if p.get("domain") is not None:
        d = check_domain(p.get("domain"))
        if not any(str(a["id"]) == str(aid) for a in a_mail_aliases({"domain": d})):
            raise HelperError("bu yonlendirme bu alan adina ait degil")
    _check_result(api("POST", "delete/alias", [str(aid)]))
    return {"deleted": aid}


# ---------------- DKIM / DNS ----------------

def a_mail_dns(p):
    d = check_domain(p.get("domain"))
    host = hostname()
    dkim = None
    try:
        res = api("GET", f"get/dkim/{d}")
        if isinstance(res, dict) and res.get("dkim_txt"):
            dkim = {"selector": res.get("dkim_selector", "dkim"), "txt": res["dkim_txt"],
                    "length": res.get("length")}
    except HelperError:
        pass
    recs = [
        {"type": "MX", "name": d, "value": f"10 {host}"},
        {"type": "TXT", "name": d, "value": f"v=spf1 mx a:{host} -all"},
        {"type": "TXT", "name": f"_dmarc.{d}", "value": f"v=DMARC1; p=quarantine; rua=mailto:postmaster@{d}"},
        {"type": "CNAME", "name": f"autodiscover.{d}", "value": host},
        {"type": "CNAME", "name": f"autoconfig.{d}", "value": host},
        {"type": "SRV", "name": f"_autodiscover._tcp.{d}", "value": f"0 1 443 {host}"},
    ]
    if dkim:
        recs.append({"type": "TXT", "name": f"{dkim['selector']}._domainkey.{d}",
                     "value": dkim["txt"]})
    # mevcut kayıtları kontrol et
    for r in recs:
        if r["type"] in ("MX", "TXT", "CNAME"):
            rc, out = run(["dig", "+short", r["type"], r["name"]], timeout=10)
            r["current"] = out.replace('"', "").replace("\n", " | ") if rc == 0 else ""
    return {"records": recs, "dkim": bool(dkim), "hostname": host}


def a_mail_dkim_generate(p):
    d = check_domain(p.get("domain"))
    _check_result(api("POST", "add/dkim", {"domains": d, "dkim_selector": "dkim",
                                             "key_size": 2048}))
    return {"domain": d}


ACTIONS = {
    "mail_status": (a_mail_status, "free"),
    "mail_setup": (a_mail_setup, "free"),
    "mail_domains": (a_mail_domains, "free"),
    "mail_domain_add": (a_mail_domain_add, "free"),
    "mail_domain_edit": (a_mail_domain_edit, "free"),
    "mail_domain_delete": (a_mail_domain_delete, "free"),
    "mail_mailboxes": (a_mail_mailboxes, "free"),
    "mail_mailbox_add": (a_mail_mailbox_add, "free"),
    "mail_mailbox_edit": (a_mail_mailbox_edit, "free"),
    "mail_mailbox_delete": (a_mail_mailbox_delete, "free"),
    "mail_aliases": (a_mail_aliases, "free"),
    "mail_alias_add": (a_mail_alias_add, "free"),
    "mail_alias_delete": (a_mail_alias_delete, "free"),
    "mail_dns": (a_mail_dns, "free"),
    "mail_dkim_generate": (a_mail_dkim_generate, "free"),
}
