"""Site eklentileri: alias/yönlendirme, askıya alma, şifre korumalı dizinler, PHP-FPM limitleri,
erişim istatistikleri."""
import gzip
import os
import re
import secrets
import shutil
import threading
import time
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

from hp_core import (
    DOMAIN_RE, NGX_ENABLED, PROTECTED, HelperError, all_states, atomic, check_bool, check_domain,
    check_int, load, run, save,
)
from hp_sites import (
    HTPASSWD_DIR, PAGES_DIR, POOL_DEFAULTS, POOL_LIMITS, WEB_DEFAULTS, apply_vhost, cert_names, pool_reload,
    htpasswd_path, pool_settings, rewrite_pool, web_settings,
)

MAX_ALIASES = 50
MAX_PROTECTED = 20
PATH_RE = re.compile(r"/[A-Za-z0-9._~\-/]{1,200}")
USER_RE = re.compile(r"[A-Za-z0-9._-]{1,32}")

SUSPENDED_HTML = """<!doctype html>
<html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><title>Bakımda</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;font:16px system-ui,sans-serif;background:#0f172a;color:#e2e8f0}
main{text-align:center;padding:24px;max-width:520px}h1{font-size:26px;margin:0 0 10px}p{color:#94a3b8;margin:0;line-height:1.6}</style></head>
<body><main><h1>Site geçici olarak hizmet dışı</h1><p>Bu site şu anda bakımda veya askıya alınmış durumda. Lütfen daha sonra tekrar deneyin.</p></main></body></html>
"""


def ensure_pages():
    PAGES_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(PAGES_DIR, 0o755)
    f = PAGES_DIR / "suspended.html"
    if not f.exists() or f.read_text() != SUSPENDED_HTML:
        atomic(f, SUSPENDED_HTML, 0o644)


# ---------------- alias / yönlendirme ----------------

def _used_names(except_domain):
    used = set(PROTECTED)
    for st in all_states():
        names = {st["domain"], f"www.{st['domain']}"} | {a["name"] for a in st.get("aliases", [])}
        if st["domain"] == except_domain:
            used |= {st["domain"], f"www.{st['domain']}"}
            continue
        used |= names
    # panel dışı nginx sanal sunucuları (mail, panel vb.)
    panel_domains = {st["domain"] for st in all_states()}
    for f in NGX_ENABLED.iterdir():
        if f.name in panel_domains:
            continue
        try:
            text = f.read_text()
        except OSError:
            continue
        for m in re.finditer(r"server_name\s+([^;]+);", text):
            used |= set(m.group(1).split())
    return used


def a_alias_add(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    name = str(p.get("name", "")).strip().lower().removeprefix("http://").removeprefix("https://").strip("/")
    if not DOMAIN_RE.fullmatch(name):
        raise HelperError("gecersiz alan adi")
    mode = p.get("mode")
    if mode not in ("serve", "redirect"):
        raise HelperError("gecersiz mod")
    st.setdefault("aliases", [])
    if len(st["aliases"]) >= MAX_ALIASES:
        raise HelperError(f"en fazla {MAX_ALIASES} alias")
    if any(a["name"] == name for a in st["aliases"]):
        raise HelperError("bu alias zaten ekli")
    if name in _used_names(d):
        raise HelperError(f"{name} baska bir site veya servis tarafindan kullaniliyor")
    st["aliases"].append({"name": name, "mode": mode, "added": int(time.time())})
    apply_vhost(st)
    save(st)
    covered = name in cert_names(st)
    return {"name": name, "mode": mode, "needs_ssl": bool(st.get("ssl")) and not covered}


def a_alias_delete(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    name = p.get("name")
    before = len(st.get("aliases", []))
    st["aliases"] = [a for a in st.get("aliases", []) if a["name"] != name]
    if len(st["aliases"]) == before:
        raise HelperError("alias bulunamadi")
    apply_vhost(st)
    save(st)
    return {"deleted": name}


# ---------------- askıya alma ----------------

def a_site_suspend(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    flag = check_bool(p.get("suspended"), "suspended")
    ensure_pages()
    st["suspended"] = flag
    if flag:
        st["suspended_at"] = int(time.time())
        st["suspend_note"] = str(p.get("note", ""))[:200]
    else:
        st.pop("suspended_at", None)
        st.pop("suspend_note", None)
    apply_vhost(st)
    save(st)
    import hp_ftp
    hp_ftp.rebuild()
    if st.get("cron"):
        import hp_cron
        hp_cron.install(st)
    if flag:
        hp_ftp.kick(st)
        run(["pkill", "-u", st["user"]])   # süren görev ve PHP istekleri de biter; PHP yeni istekte kendiliğinden başlar
    return {"suspended": flag}


# ---------------- şifre korumalı dizinler ----------------

def check_path(path):
    if not isinstance(path, str):
        raise HelperError("gecersiz yol")
    path = "/" + path.strip().strip("/")
    if path == "/" or not PATH_RE.fullmatch(path) or "//" in path \
            or any(seg.startswith(".") for seg in path.split("/") if seg):
        raise HelperError("gecersiz yol (orn. /yonetim veya /wp-admin)")
    return path


def hash_password(pw):
    if not isinstance(pw, str) or not 8 <= len(pw) <= 128 or any(c in pw for c in "\r\n\x00"):
        raise HelperError("sifre 8-128 karakter olmali")
    rc, out = run(["openssl", "passwd", "-6", "-stdin"], input=pw + "\n")
    if rc or not out.startswith("$6$"):
        raise HelperError("sifre ozeti olusturulamadi")
    return out.strip()


def write_htpasswd(d, pr):
    HTPASSWD_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(HTPASSWD_DIR, 0o750)
    shutil.chown(HTPASSWD_DIR, "root", "www-data")
    f = htpasswd_path(d, pr["id"])
    atomic(f, "".join(f"{u}:{h}\n" for u, h in sorted(pr["users"].items())), 0o640)
    shutil.chown(f, "root", "www-data")


def a_protect_add(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    path = check_path(p.get("path"))
    user = str(p.get("user", ""))
    if not USER_RE.fullmatch(user):
        raise HelperError("kullanici adi: harf, rakam . _ - (en fazla 32)")
    h = hash_password(p.get("password"))
    st.setdefault("protected", [])
    pr = next((x for x in st["protected"] if x["path"] == path), None)
    created = pr is None
    if created:
        if len(st["protected"]) >= MAX_PROTECTED:
            raise HelperError(f"en fazla {MAX_PROTECTED} korumali dizin")
        pr = {"id": secrets.token_hex(4), "path": path, "users": {}}
        st["protected"].append(pr)
    if len(pr["users"]) >= 50 and user not in pr["users"]:
        raise HelperError("dizin basina en fazla 50 kullanici")
    pr["users"][user] = h
    write_htpasswd(d, pr)
    try:
        apply_vhost(st)
    except HelperError:
        if created:
            htpasswd_path(d, pr["id"]).unlink(missing_ok=True)
        raise
    save(st)
    return {"path": path, "user": user, "created": created}


def _find_prot(st, pid):
    for pr in st.get("protected", []):
        if pr["id"] == pid:
            return pr
    raise HelperError("korumali dizin bulunamadi")


def a_protect_user_delete(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    pr = _find_prot(st, p.get("id"))
    if p.get("user") not in pr["users"]:
        raise HelperError("kullanici bulunamadi")
    if len(pr["users"]) == 1:
        raise HelperError("son kullanici silinemez; korumayi tamamen kaldir")
    del pr["users"][p["user"]]
    write_htpasswd(d, pr)
    save(st)
    return {"deleted": p["user"]}


def a_protect_delete(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    pr = _find_prot(st, p.get("id"))
    st["protected"] = [x for x in st["protected"] if x["id"] != pr["id"]]
    apply_vhost(st)
    save(st)
    htpasswd_path(d, pr["id"]).unlink(missing_ok=True)
    return {"deleted": pr["path"]}


# ---------------- PHP-FPM limitleri ----------------

def a_site_pool(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    new = {}
    for k, (lo, hi) in POOL_LIMITS.items():
        new[k] = check_int(p.get(k, POOL_DEFAULTS[k]), lo, hi, k)
    old = st.get("pool")
    st["pool"] = new
    try:
        rewrite_pool(st)
    except HelperError:
        if old is None:
            st.pop("pool", None)
        else:
            st["pool"] = old
        raise
    save(st)
    pool_reload(st)
    return pool_settings(st)


# ---------------- performans / güvenlik başlıkları ----------------

def a_site_web(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    old = st.get("web")
    st["web"] = {k: check_bool(p.get(k, False), k) for k in WEB_DEFAULTS}
    if st["web"]["hsts"] and not st.get("ssl"):
        raise HelperError("HSTS yalnizca HTTPS acik sitelerde etkinlestirilebilir")
    try:
        apply_vhost(st)
    except HelperError:
        if old is None:
            st.pop("web", None)
        else:
            st["web"] = old
        raise
    save(st)
    return web_settings(st)


# ---------------- erişim istatistikleri ----------------

LOG_RE = re.compile(
    r'^(\S+) \S+ \S+ \[(\d{2})/(\w{3})/(\d{4}):\d{2}:\d{2}:\d{2} [^\]]*\] '
    r'"(?:\S+ (\S+)[^"]*|[^"]*)" (\d{3}) (\d+|-) "([^"]*)" "([^"]*)"')
MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
STATIC = (".css", ".js", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".woff", ".woff2",
          ".webp", ".ttf", ".map", ".avif", ".eot", ".mp4")
BOT_RE = re.compile(r"bot|crawl|spider|slurp|curl|wget|python|httpclient|monitor|scan", re.I)
HEALTH_UA = "Hostpanel-Denetim"   # hp_health: panelin kendi denetimi ziyaret sayılmaz
_STATS = {}
_STATS_LOCK = threading.Lock()


def _log_files(d, max_files=15):
    base = Path(f"/var/log/nginx/{d}.access.log")
    out = [base, Path(str(base) + ".1")]
    out += [Path(f"{base}.{i}.gz") for i in range(2, max_files)]
    return [f for f in out if f.exists() and not f.is_symlink()]


def _open(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    raw = os.fdopen(fd, "rb")
    return gzip.GzipFile(fileobj=raw) if str(path).endswith(".gz") else raw


def compute_stats(d, days):
    since = date.today() - timedelta(days=days - 1)
    per_day = defaultdict(lambda: {"requests": 0, "bytes": 0, "ips": set(), "pages": 0})
    status = Counter()
    pages, ips, refs, notfound = Counter(), Counter(), Counter(), Counter()
    bots = total = parsed = 0
    for f in _log_files(d):
        try:
            fh = _open(f)
        except OSError:
            continue
        if total > 3_000_000:
            break
        with fh:
            for raw in fh:
                total += 1
                if total > 3_000_000:
                    break
                m = LOG_RE.match(raw.decode("utf-8", "replace"))
                if not m:
                    continue
                ip, dd, mon, yy, path, code, size, ref, ua = m.groups()
                if ua == HEALTH_UA and ip == "127.0.0.1":
                    continue
                try:
                    day = date(int(yy), MONTHS[mon], int(dd))
                except (KeyError, ValueError):
                    continue
                if day < since:
                    continue
                parsed += 1
                rec = per_day[day.isoformat()]
                rec["requests"] += 1
                rec["bytes"] += int(size) if size.isdigit() else 0
                rec["ips"].add(ip)
                status[code[0] + "xx"] += 1
                ips[ip] += 1
                if BOT_RE.search(ua):
                    bots += 1
                clean = (path or "").split("?", 1)[0][:200] or "/"
                if code == "404":
                    notfound[clean] += 1
                if not clean.lower().endswith(STATIC):
                    pages[clean] += 1
                    rec["pages"] += 1
                if ref and ref != "-" and f"//{d}" not in ref and f"//www.{d}" not in ref:
                    refs[ref.split("?", 1)[0][:200]] += 1
    days_out = []
    for i in range(days):
        k = (since + timedelta(days=i)).isoformat()
        r = per_day.get(k)
        days_out.append({"date": k, "requests": r["requests"] if r else 0,
                         "pages": r["pages"] if r else 0,
                         "visitors": len(r["ips"]) if r else 0, "bytes": r["bytes"] if r else 0})
    all_ips = set().union(*(r["ips"] for r in per_day.values())) if per_day else set()
    return {"days": days_out, "status": dict(status), "top_pages": pages.most_common(15),
            "top_ips": ips.most_common(10), "top_refs": refs.most_common(10),
            "top_404": notfound.most_common(10), "requests": parsed, "visitors": len(all_ips),
            "bytes": sum(x["bytes"] for x in days_out), "bots": bots,
            "max_requests": max([x["requests"] for x in days_out] + [1]),
            "generated": int(time.time())}


def forget_stats(d):
    with _STATS_LOCK:
        for k in [k for k in _STATS if k[0] == d]:
            del _STATS[k]


def a_site_stats(p):
    d = check_domain(p.get("domain"))
    load(d)
    days = check_int(p.get("days", 7), 1, 30, "gun")
    key = (d, days)
    with _STATS_LOCK:
        hit = _STATS.get(key)
        if hit and time.time() - hit["generated"] < 300 and not p.get("refresh"):
            return hit
    res = compute_stats(d, days)
    with _STATS_LOCK:
        _STATS[key] = res
    return res


ACTIONS = {
    "alias_add": (a_alias_add, "lock"),
    "alias_delete": (a_alias_delete, "lock"),
    "site_suspend": (a_site_suspend, "lock"),
    "protect_add": (a_protect_add, "lock"),
    "protect_user_delete": (a_protect_user_delete, "lock"),
    "protect_delete": (a_protect_delete, "lock"),
    "site_pool": (a_site_pool, "lock"),
    "site_web": (a_site_web, "lock"),
    "site_stats": (a_site_stats, "free"),
}
