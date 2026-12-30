"""Panel çekirdeği: veritabanı, oturum, CSRF, şablonlar, yardımcılar."""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode

from argon2 import PasswordHasher
from fastapi import HTTPException
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

import helper_client as helper

VERSION = "2.30.0"
BASE = Path(__file__).resolve().parent
DB = os.environ.get("HP_DB", "/opt/hostpanel/data/panel.db")
SPOOL = Path(os.environ.get("HP_SPOOL", "/opt/hostpanel/data/spool"))
COOKIE = "hp_session"
TTL = 8 * 3600
IDLE = 2 * 3600
ph = PasswordHasher()
DUMMY = ph.hash("dummy-password")
DOMAIN_RE = re.compile(r"[a-z0-9.-]{4,253}")
PMA = Path("/usr/share/hostpanel-pma/index.php")


def _panel_conf():
    out = {}
    try:
        for line in Path(os.environ.get("HP_PANEL_CONF", "/etc/hostpanel/hostpanel.conf")).read_text().splitlines():
            k, sep, v = line.partition("=")
            if sep and k.strip() and not k.lstrip().startswith("#"):
                out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


PANEL_CONF = _panel_conf()
PANEL_DOMAIN = PANEL_CONF.get("PANEL_DOMAIN", "")

templates = Jinja2Templates(directory=BASE / "templates")
THEMES = [("auto", "Otomatik", "Sistemin açık/koyu ayarını izler"), ("light", "Açık", "Klasik indigo"),
          ("dark", "Koyu", "Gece için"), ("lavanta", "Lavanta", "Pastel mor"),
          ("nane", "Nane", "Pastel yeşil"), ("seftali", "Şeftali", "Pastel turuncu"),
          ("gokyuzu", "Gökyüzü", "Pastel mavi"), ("gece", "Gece moru", "Koyu pastel")]
DARK_THEMES = {"dark", "gece"}


# ---------------- veritabanı ----------------

def q(sql, args=(), one=False):
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    try:
        cur = c.execute(sql, args)
        rows = cur.fetchone() if one else cur.fetchall()
        c.commit()
        return rows
    finally:
        c.close()


def _cols(c, table):
    return {r[1] for r in c.execute(f"PRAGMA table_info({table})")}


def init_db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
        pw_hash TEXT NOT NULL, totp_secret TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, admin_id INTEGER NOT NULL,
        csrf TEXT NOT NULL, expires INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts INTEGER, admin TEXT,
        ip TEXT, action TEXT, detail TEXT);
    CREATE TABLE IF NOT EXISTS login_fail(key TEXT PRIMARY KEY, n INTEGER NOT NULL,
        first INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS secrets(id TEXT PRIMARY KEY, session TEXT NOT NULL,
        data TEXT NOT NULL, expires INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
    CREATE INDEX IF NOT EXISTS audit_ts ON audit(ts);
    CREATE INDEX IF NOT EXISTS audit_who ON audit(admin, ip, ts);
    CREATE TABLE IF NOT EXISTS admin_keys(id INTEGER PRIMARY KEY, admin_id INTEGER NOT NULL, name TEXT NOT NULL,
        cred_id TEXT UNIQUE NOT NULL, cred BLOB NOT NULL, rp_id TEXT NOT NULL,
        sign_count INTEGER NOT NULL DEFAULT 0, created INTEGER, last_used INTEGER);
    CREATE TABLE IF NOT EXISTS key_pending(token_hash TEXT NOT NULL, kind TEXT NOT NULL, admin_id INTEGER NOT NULL,
        data TEXT NOT NULL, expires INTEGER NOT NULL, PRIMARY KEY(token_hash, kind));
    """)
    migrations = {
        "admins": [("totp_last", "INTEGER DEFAULT 0"), ("created", "INTEGER"),
                   ("last_login", "INTEGER"), ("pending_totp", "TEXT"), ("recovery", "TEXT"),
                   ("theme", "TEXT"), ("key_required", "INTEGER DEFAULT 0")],
        "sessions": [("ip", "TEXT"), ("ua", "TEXT"), ("created", "INTEGER"),
                     ("last_seen", "INTEGER")],
    }
    import accounts
    c.executescript(accounts.SCHEMA)
    migrations["admins"] += accounts.ADMIN_COLS
    migrations["sessions"].append(("impersonator", "TEXT"))
    for table, cols in migrations.items():
        have = _cols(c, table)
        for name, typ in cols:
            if name not in have:
                c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {typ}")
    session_log_init(c)
    c.commit()
    c.close()
    SPOOL.mkdir(mode=0o700, exist_ok=True)


# ---------------- istemci / audit ----------------

LOG_KEEP = 366 * 86400   # 5651: giriş, çıkış ve işlem kayıtları bir yıl saklanır


def session_log_init(c):
    """Panele giriş ve çıkış defteri. Oturum birçok yerden kapanabildiği için (çıkış, süre, şifre değişimi, askı) kaydı
    veritabanı tetikleyicileri tutar: hiçbir yol atlanamaz."""
    first = not c.execute("SELECT 1 FROM sqlite_master WHERE name='session_log'").fetchone()
    c.executescript("""
    CREATE TABLE IF NOT EXISTS session_log(id INTEGER PRIMARY KEY, th TEXT, username TEXT, ip TEXT, ua TEXT, start INTEGER, seen INTEGER, end INTEGER,
        how TEXT DEFAULT '', impersonator TEXT);
    CREATE INDEX IF NOT EXISTS session_log_start ON session_log(start);
    CREATE INDEX IF NOT EXISTS session_log_th ON session_log(th);
    CREATE TRIGGER IF NOT EXISTS session_open AFTER INSERT ON sessions BEGIN
        INSERT INTO session_log(th, username, ip, ua, start, seen, impersonator) VALUES(NEW.token_hash,
            (SELECT username FROM admins WHERE id = NEW.admin_id), NEW.ip, NEW.ua, NEW.created, NEW.created, NEW.impersonator); END;
    CREATE TRIGGER IF NOT EXISTS session_seen AFTER UPDATE OF last_seen ON sessions BEGIN
        UPDATE session_log SET seen = NEW.last_seen WHERE th = NEW.token_hash; END;
    CREATE TRIGGER IF NOT EXISTS session_close AFTER DELETE ON sessions BEGIN
        UPDATE session_log SET end = CAST(strftime('%s','now') AS INTEGER), how = 'kapatıldı' WHERE th = OLD.token_hash AND end IS NULL; END;
    """)
    if first:   # güncellemeden önceki girişler işlem kaydından alınır; açık oturumlar olduğu gibi eklenir
        opened = {}
        for ts, who, ip, act in c.execute("SELECT ts, admin, ip, action FROM audit WHERE action IN ('login','login:sso','login:kurtarma-kodu','logout') "
                                          "ORDER BY id").fetchall():
            if act == "logout":
                sid = opened.pop((who, ip), None)
                if sid:
                    c.execute("UPDATE session_log SET end = ?, how = 'çıkış yaptı' WHERE id = ?", (ts, sid))
            elif not c.execute("SELECT 1 FROM sessions s JOIN admins a ON a.id = s.admin_id WHERE a.username = ? AND s.ip = ? AND abs(s.created - ?) < 5",
                               (who, ip, ts)).fetchone():
                opened[(who, ip)] = c.execute("INSERT INTO session_log(username, ip, ua, start, how) VALUES(?,?,'',?,'çıkış zamanı bilinmiyor')", (who, ip, ts)).lastrowid
        c.execute("INSERT INTO session_log(th, username, ip, ua, start, seen, impersonator) SELECT s.token_hash, a.username, s.ip, s.ua, s.created, s.last_seen, "
                  "s.impersonator FROM sessions s JOIN admins a ON a.id = s.admin_id")


def end_session(th, how, end=None):
    q("UPDATE session_log SET end = ?, how = ? WHERE th = ? AND end IS NULL", (int(end or time.time()), how, th))
    q("DELETE FROM sessions WHERE token_hash = ?", (th,))


def session_end(row):
    """Oturumun kendiliğinden biteceği an: toplam süre ya da hareketsizlik, hangisi önceyse."""
    total, idle = _cust_limits() if (row["role"] or "admin") == "customer" and not row["impersonator"] else (TTL, IDLE)
    start = row["created"] or row["expires"] - TTL
    return min(row["expires"], start + total, (row["last_seen"] or start) + min(idle, IDLE))


_swept = [0.0]


def sweep():
    """Tarayıcısı kapatılıp bırakılan oturumları süresi dolduğu anla kapatır, bir yılı geçen kayıtları siler."""
    now = time.time()
    if now - _swept[0] < 300:
        return
    _swept[0] = now
    for r in q("SELECT s.*, COALESCE(a.role, 'admin') AS role FROM sessions s JOIN admins a ON a.id = s.admin_id"):
        if session_end(r) < now:
            end_session(r["token_hash"], "süresi doldu", session_end(r))
    q("DELETE FROM audit WHERE ts < ?", (int(now) - LOG_KEEP,))
    q("DELETE FROM session_log WHERE start < ?", (int(now) - LOG_KEEP,))

def ip_of(request):
    return request.client.host if request.client else "?"


def audit(admin, request, action, detail=""):
    q("INSERT INTO audit(ts,admin,ip,action,detail) VALUES(?,?,?,?,?)",
      (int(time.time()), (admin or "")[:64], ip_of(request), action[:64], (detail or "")[:2000]))


def token_hash(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


# Müşteri oturumları daha kısa: toplam süre ve hareketsizlik sınırı Müşteriler > API sayfasından ayarlanır.
CUST_SESSION_MIN = 120
CUST_IDLE_MIN = 30


def pref(key, default=""):
    r = q("SELECT value FROM settings WHERE key = ?", (key,), one=True)
    return r["value"] if r and r["value"] is not None else default


def pref_set(key, value):
    q("INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
      (key, str(value)))


def portal_url():
    """Müşterinin hizmeti satın aldığı sayfa (ör. Paymenter); çıkışta oraya döner."""
    return pref("portal_url", "")


_portal_cache = [0.0, ""]


def portal_origin():
    """CSP form-action için müşteri paneli kökeni (çıkış formu oraya yönlenir); 60 sn önbellekli."""
    now = time.time()
    if now - _portal_cache[0] > 60:
        m = re.match(r"https://[A-Za-z0-9.-]+(:\d+)?", portal_url())
        _portal_cache[:] = [now, m.group(0) if m else ""]
    return _portal_cache[1]


def _cust_limits():
    try:
        return (max(10, int(pref("cust_session_min", CUST_SESSION_MIN))) * 60,
                max(5, int(pref("cust_idle_min", CUST_IDLE_MIN))) * 60)
    except ValueError:
        return CUST_SESSION_MIN * 60, CUST_IDLE_MIN * 60


def current(request):
    sweep()
    tok = request.cookies.get(COOKIE)
    if not tok:
        return None
    th = token_hash(tok)
    row = q("SELECT s.token_hash, s.csrf, s.expires, s.last_seen, s.created, s.impersonator, a.id AS admin_id, a.username, "
            "a.theme, COALESCE(a.role, 'admin') AS role, a.parent_id, a.suspended, a.name, a.email, "
            "a.disk_mb, a.mail_mb, a.max_sites, a.max_mailboxes, a.totp_on, a.services "
            "FROM sessions s JOIN admins a ON a.id = s.admin_id WHERE s.token_hash = ?",
            (th,), one=True)
    now = int(time.time())
    expired = not row or row["expires"] < now or (row["last_seen"] and now - row["last_seen"] > IDLE) \
        or row["suspended"]
    if row and not expired and row["role"] == "customer" and not row["impersonator"]:
        total, idle = _cust_limits()
        expired = (row["created"] and now - row["created"] > total) or \
            (row["last_seen"] and now - row["last_seen"] > idle)
    if expired:
        if row:
            end_session(th, "hesap askıya alındı" if row["suspended"] else "süresi doldu", None if row["suspended"] else min(now, session_end(row)))
        return None
    if not row["last_seen"] or now - row["last_seen"] > 60:
        q("UPDATE sessions SET last_seen = ? WHERE token_hash = ?", (now, th))
    return row


class Redirect(Exception):
    def __init__(self, url):
        self.url = url


def need(request, csrf=None):
    u = current(request)
    if not u:
        raise Redirect("/login?next=" + _safe_next(request.scope["path"]))
    if csrf is not None and not secrets.compare_digest(str(csrf), u["csrf"]):
        raise HTTPException(status_code=403, detail="Oturum doğrulaması (CSRF) başarısız. Sayfayı yenileyip tekrar dene.")
    authorize(request, u)
    return u


# ---------------- yetki (müşteri / bayi) ----------------
# Yönetici her yere erişir. Müşteri ve bayi yalnızca aşağıdaki adreslere, alan adı içeren adreslerde de
# yalnızca kendilerine (bayi: kendi müşterilerine) ait sitelere / e-posta alan adlarına erişir.
_ALLOW = [re.compile(x) for x in (
    r"/", r"/sites", r"/sites/[^/]+(/.*)?", r"/mail", r"/mail/domains", r"/mail/[^/]+(/.*)?",
    r"/databases", r"/search\.json", r"/jobs", r"/jobs/[^/]+", r"/account(/.*)?", r"/logout", r"/impersonate/return")]
_RESELLER = [re.compile(x) for x in (r"/customers(/.*)?",)]
_SITE_ADMIN_ONLY = re.compile(r"/sites/[^/]+/(nginx|hardening|pool|clone|suspend|cron)(/.*)?")
# Normal müşteri hizmeti paketle gelir: yeni site / e-posta alan adı açamaz, alan adını silemez,
# alan adı ayarlarını (toplam kota, kutu sayısı) ve site kotasını değiştiremez, siteyi silemez. Bayi ve yönetici yapabilir.
_CUSTOMER_DENY = re.compile(r"/sites(/[^/]+/(delete|quota))?|/mail/domains|/mail/[^/]+/(edit|delete)")
_QUOTA_WRITE = re.compile(r"/sites/[^/]+/(files/(upload|save)|databases/[^/]+/import|apps/.*|backups/[^/]+/restore)")


def quota_open(u, d):
    """Sitenin kotası doluysa müşteri/bayi yeni veri yazamaz (403). Sitenin güncel bilgisini döner."""
    if (u["role"] or "admin") == "admin":
        return {}
    try:
        s = helper.call("site_get", domain=d)
    except (RuntimeError, OSError):
        return {}
    if s.get("over_quota"):
        raise HTTPException(status_code=403, detail="Site disk kotası dolu. Dosya veya eski yedek silerek yer "
                            "aç; daha fazla alan için hizmet sağlayıcınla görüş.")
    return s


def authorize(request, u):
    if (u["role"] or "admin") == "admin":
        return
    import accounts
    path = request.scope["path"]
    if _SITE_ADMIN_ONLY.fullmatch(path):
        raise HTTPException(status_code=403, detail="Bu ayar yalnızca sunucu yöneticisine açık.")
    if u["role"] == "customer" and request.method == "POST" and _CUSTOMER_DENY.fullmatch(path):
        raise HTTPException(status_code=403, detail="Bu işlem paketinizde yok. Yeni site veya e-posta alan adı "
                            "için hizmet sağlayıcınızla görüşün.")
    allowed = any(r.fullmatch(path) for r in _ALLOW) or \
        (u["role"] == "reseller" and any(r.fullmatch(path) for r in _RESELLER))
    if not allowed:
        raise HTTPException(status_code=403, detail="Bu sayfa yalnızca sunucu yöneticisine açık.")
    d = request.path_params.get("domain")
    if path.startswith("/sites/"):
        if not d or not accounts.owns(u, "site", d):
            raise HTTPException(status_code=404)
    elif path.startswith("/mail/") and path != "/mail/domains":
        if not d or not accounts.owns(u, "maildomain", d):
            raise HTTPException(status_code=404)
    if request.method == "POST" and _QUOTA_WRITE.fullmatch(path):
        s = quota_open(u, d)
        # yükleme kotaya sığmayacaksa baştan reddet (müşteriye ve yöneticiye e-posta gider)
        q_mb = int(s.get("quota_mb") or 0)
        try:
            size = int(request.headers.get("content-length") or 0)
        except ValueError:
            size = 0
        if q_mb and size and path.endswith(("/files/upload", "/import")):
            used = int(s.get("usage") or 0)
            room = q_mb * 1048576 - used
            if size > room:
                try:
                    helper.call("quota_blocked", domain=d, what=f"{size // 1048576} MB yükleme", would=used + size)
                except (RuntimeError, OSError):
                    pass
                raise HTTPException(status_code=413, detail=(
                    f"Yükleme disk kotasına sığmıyor: {size // 1048576} MB yüklemek istiyorsun, kotanda "
                    f"{max(room, 0) // 1048576} MB boş yer var ({q_mb} MB kota). Yer aç veya daha küçük dosya yükle."))


def open_session(request, row, impersonator=None):
    """Hesap için yeni oturum aç; çerezi ayarlanmış yanıtı döndürmek çağırana kalır."""
    tok = secrets.token_urlsafe(32)
    now = int(time.time())
    sweep()
    q("INSERT INTO sessions(token_hash, admin_id, csrf, expires, ip, ua, created, last_seen, impersonator) "
      "VALUES(?,?,?,?,?,?,?,?,?)",
      (token_hash(tok), row["id"], secrets.token_urlsafe(24), now + TTL, ip_of(request),
       request.headers.get("user-agent", "")[:200], now, now, impersonator))
    q("UPDATE admins SET last_login = ? WHERE id = ?", (now, row["id"]))
    return tok


def set_cookie(resp, tok):
    resp.set_cookie(COOKIE, tok, max_age=TTL, httponly=True, secure=True, samesite="strict", path="/")
    return resp


def _safe_next(path):
    return path if re.match(r"/(?![/\\])", path) and not re.search(r"[\x00-\x20\x7f\\]", path) else "/"


def chk(domain):
    if not isinstance(domain, str) or not DOMAIN_RE.fullmatch(domain):
        raise HTTPException(status_code=404)
    return domain


# ---------------- gizli değerler (tek seferlik gösterim) ----------------

def put_secret(u, data):
    sid = secrets.token_urlsafe(16)
    q("DELETE FROM secrets WHERE expires < ?", (int(time.time()),))
    q("INSERT INTO secrets(id, session, data, expires) VALUES(?,?,?,?)",
      (sid, u["token_hash"], json.dumps(data), int(time.time()) + 600))
    return sid


def take_secret(u, sid):
    if not sid:
        return None
    rows = q("DELETE FROM secrets WHERE id = ? AND session = ? AND expires > ? RETURNING data",
             (sid, u["token_hash"], int(time.time())))
    return json.loads(rows[0]["data"]) if rows else None


# ---------------- yanıt yardımcıları ----------------

def redirect(_to, **params):
    params = {k: v for k, v in params.items() if v not in (None, "")}
    return RedirectResponse(_to + (("&" if "?" in _to else "?") + urlencode(params) if params else ""), status_code=303)


def back(request, fallback="/"):
    ref = request.headers.get("referer", "")
    host = request.headers.get("host", "")
    for prefix in (f"https://{host}", f"http://{host}"):
        if host and ref.startswith(prefix + "/"):
            path = ref[len(prefix):].split("?")[0]
            return _safe_next(path)
    return fallback


def render(request, _name, u=None, _status=200, **ctx):
    ctx["user"] = u["username"] if u else None
    ctx["role"] = (u["role"] if u and "role" in u.keys() else "admin") or "admin"
    ctx["impersonator"] = u["impersonator"] if u and "impersonator" in u.keys() else None
    ctx["acct"] = u
    try:
        import accounts
        ctx["services"] = accounts.services_of(u) if u and ctx["role"] != "admin" else set(accounts.SERVICES)
    except Exception:  # noqa: BLE001 - menü için; hata sayfayı bozmasın
        ctx["services"] = {"web", "mail"}
    ctx["csrf"] = u["csrf"] if u else ""
    ctx["path"] = request.scope["path"]
    ctx["version"] = VERSION
    ctx["pma"] = PMA.exists()
    ctx.setdefault("portal", portal_url())
    ctx["theme"] = (u["theme"] if u and "theme" in u.keys() else None) or "auto"
    # sayfa boş değer (None, "") verse de yönlendirmeyle gelen mesaj görünmeli
    for k in ("ok", "err"):
        ctx[k] = ctx.get(k) or request.query_params.get(k, "")[:400]
    if u and "secret" not in ctx:
        ctx["secret"] = take_secret(u, request.query_params.get("secret"))
    return templates.TemplateResponse(request, _name, ctx, status_code=_status)


def call(_action, **params):
    """Helper çağrısı; hata metnini RuntimeError olarak iletir."""
    return helper.call(_action, **params)


def act(_request, _u, _action, _detail, _ok, _dest, **params):
    """Helper işlemini yap, kaydet, mesajla yönlendir."""
    try:
        res = helper.call(_action, **params)
        audit(_u["username"], _request, _action, _detail)
        if isinstance(res, dict) and res.get("job"):
            return redirect(f"/jobs/{res['job']}")
        return redirect(_dest, ok=_ok)
    except (RuntimeError, OSError) as e:
        audit(_u["username"], _request, _action + ":HATA", f"{_detail} {e}")
        return redirect(_dest, err=str(e))


# ---------------- şablon filtreleri ----------------

def f_size(n):
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        return "-"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def f_dt(ts, fmt="%d.%m.%Y %H:%M"):
    if not ts:
        return "-"
    try:
        return datetime.fromtimestamp(int(ts)).strftime(fmt)
    except (TypeError, ValueError, OSError):
        return "-"


def f_ago(ts):
    if not ts:
        return "-"
    d = int(time.time()) - int(ts)
    if d < 60:
        return "az önce"
    if d < 3600:
        return f"{d // 60} dk önce"
    if d < 86400:
        return f"{d // 3600} sa önce"
    return f"{d // 86400} gün önce"


def f_days(ts):
    if not ts:
        return None
    return int((int(ts) - time.time()) // 86400)


def f_duration(sec):
    sec = int(sec or 0)
    d, rem = divmod(sec, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    return (f"{d} gün " if d else "") + f"{h} sa {m} dk"


def f_pct(a, b):
    try:
        return max(0, min(100, round(100.0 * float(a) / float(b)))) if float(b) else 0
    except (TypeError, ValueError):
        return 0


def f_parent(path):
    path = (path or "").strip("/")
    return path.rsplit("/", 1)[0] if "/" in path else ""


def f_join(a, b):
    a = (a or "").strip("/")
    return f"{a}/{b}" if a else b


def f_crumbs(path):
    parts = [p for p in (path or "").strip("/").split("/") if p]
    out, acc = [], ""
    for p in parts:
        acc = f"{acc}/{p}" if acc else p
        out.append((p, acc))
    return out


EDITABLE = {".php", ".html", ".htm", ".css", ".js", ".json", ".txt", ".md", ".xml", ".svg",
            ".ini", ".conf", ".htaccess", ".env", ".yml", ".yaml", ".sql", ".log", ".csv",
            ".ts", ".vue", ".twig", ".tpl", ".py", ".sh", ".lock", ".map", ".po", ".scss", ".less"}
ARCHIVE = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")


def f_editable(name):
    n = name.lower()
    return any(n.endswith(e) for e in EDITABLE) or "." not in n or n.startswith(".")


def f_archive(name):
    return name.lower().endswith(ARCHIVE)


def linepath(points, key, maxv=100.0, w=300, h=60, area=False):
    """Zaman serisini SVG path'ine çevirir; None olan noktalar çizgide boşluk bırakır."""
    n = len(points or [])
    if n < 2:
        return ""
    maxv = float(maxv) or 1.0
    step = w / (n - 1)
    segs, cur = [], []
    for i, pt in enumerate(points):
        v = pt.get(key) if pt else None
        if v is None:
            if cur:
                segs.append(cur)
            cur = []
            continue
        y = h - min(float(v), maxv) / maxv * (h - 2) - 1
        cur.append((round(i * step, 2), round(y, 2)))
    if cur:
        segs.append(cur)
    out = []
    for sg in segs:
        if len(sg) == 1:
            sg = [sg[0], (sg[0][0] + step / 2, sg[0][1])]
        d = "M" + " L".join(f"{x},{y}" for x, y in sg)
        if area:
            d += f" L{sg[-1][0]},{h} L{sg[0][0]},{h} Z"
        out.append(d)
    return " ".join(out)


def f_rate(bps):
    """Bayt/sn -> okunabilir hız."""
    try:
        v = float(bps or 0) * 8
    except (TypeError, ValueError):
        return "-"
    for unit in ("bit/s", "Kbit/s", "Mbit/s", "Gbit/s"):
        if v < 1000 or unit == "Gbit/s":
            return f"{v:.0f} {unit}" if unit == "bit/s" else f"{v:.1f} {unit}"
        v /= 1000


templates.env.filters.update(size=f_size, dt=f_dt, ago=f_ago, days=f_days, duration=f_duration,
                             pct=f_pct, parent=f_parent, pjoin=f_join, crumbs=f_crumbs,
                             editable=f_editable, archive=f_archive, rate=f_rate)
templates.env.globals["now"] = lambda: int(time.time())
templates.env.globals["THEMES"] = THEMES
templates.env.globals["linepath"] = linepath
templates.env.globals["DARK_THEMES"] = DARK_THEMES


def spool_save(upload_file):
    """UploadFile'ı spool'a yaz, token döndür."""
    tok = secrets.token_urlsafe(24)
    path = SPOOL / tok
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as out:
        while True:
            chunk = upload_file.file.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
    return tok


def spool_path(token):
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", token or ""):
        raise HTTPException(status_code=404)
    return SPOOL / token


def clean_spool(max_age=7200):
    now = time.time()
    try:
        for p in SPOOL.iterdir():
            try:
                if now - p.lstat().st_mtime > max_age:
                    p.unlink()
            except OSError:
                pass
    except OSError:
        pass
