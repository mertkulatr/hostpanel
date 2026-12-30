"""Webmail oturumları, ayarları ve kişileri (SQLite). IMAP şifresi yalnızca tarayıcıdaki anahtarla çözülebilir."""
import base64
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import threading
import time
from pathlib import Path

DATA = Path(os.environ.get("HP_WM_DATA", "/var/lib/hostpanel-webmail"))
UPLOADS = DATA / "uploads"
IDLE, MAX_AGE = 12 * 3600, 7 * 86400
LONG_IDLE, LONG_AGE = 14 * 86400, 60 * 86400
SUPPORT_AGE = 1800     # yöneticinin destek için açtığı oturum
_LOCK = threading.Lock()
_DB = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, user TEXT, secret BLOB, created INTEGER, seen INTEGER,
  long INTEGER, ip TEXT, agent TEXT);
CREATE INDEX IF NOT EXISTS sess_user ON sessions(user);
CREATE TABLE IF NOT EXISTS settings(user TEXT PRIMARY KEY, data TEXT);
CREATE TABLE IF NOT EXISTS contacts(user TEXT, email TEXT, name TEXT, used INTEGER, saved INTEGER,
  PRIMARY KEY(user, email));
CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY AUTOINCREMENT, user TEXT, kind TEXT, data TEXT, updated INTEGER);
CREATE INDEX IF NOT EXISTS item_user ON items(user, kind);
CREATE TABLE IF NOT EXISTS scheduled(id TEXT PRIMARY KEY, user TEXT, at INTEGER, state TEXT, subject TEXT, frm TEXT,
  rcpt TEXT, bcc TEXT, secret BLOB, error TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS imports(user TEXT PRIMARY KEY, id TEXT, state TEXT, host TEXT, tls TEXT, loose INTEGER, login TEXT,
  secret BLOB, dest BLOB, folders TEXT, errors TEXT, error TEXT, tries INTEGER, at INTEGER, created INTEGER, updated INTEGER);
CREATE TABLE IF NOT EXISTS owners(user TEXT PRIMARY KEY, created INTEGER);
"""


def db():
    global _DB
    if _DB is None:
        UPLOADS.mkdir(parents=True, exist_ok=True)
        _DB = sqlite3.connect(DATA / "webmail.db", check_same_thread=False, isolation_level=None, timeout=10)
        _DB.row_factory = sqlite3.Row
        _DB.execute("PRAGMA journal_mode=WAL")
        _DB.execute("PRAGMA secure_delete=ON")
        _DB.executescript(SCHEMA)
        if "data" not in [r["name"] for r in _DB.execute("PRAGMA table_info(contacts)")]:
            _DB.execute("ALTER TABLE contacts ADD COLUMN data TEXT DEFAULT '{}'")
        if "support" not in [r["name"] for r in _DB.execute("PRAGMA table_info(sessions)")]:
            _DB.execute("ALTER TABLE sessions ADD COLUMN support TEXT DEFAULT ''")
    return _DB


def q(sql, *a):
    with _LOCK:
        return db().execute(sql, a).fetchall()


def _fernet(key):
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"hp-webmail:" + key.encode()).digest()))


def _hid(sid):
    return hashlib.sha256(sid.encode()).hexdigest()


def olay(e, **k):
    """Detaylı log için tek satır (hp_events okur). JSON olduğundan dışarıdan gelen değer satırı bölemez."""
    print("hostpanel webmail olay " + json.dumps({"e": e, **k}, ensure_ascii=True), flush=True)


def new_session(user, password, long, ip, agent, support=""):
    sid, key, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), int(time.time())
    q("INSERT INTO sessions(id,user,secret,created,seen,long,ip,agent,support) VALUES(?,?,?,?,?,?,?,?,?)", _hid(sid), user,
      _fernet(key).encrypt(password.encode()), now, now, int(long), ip, agent[:200], support)
    olay("giris", s=_hid(sid)[:16], user=user, ip=ip, ua=agent[:200], **({"yonetici": support} if support else {}))
    return f"{sid}.{key}"


def get_session(cookie, touch=True):
    sid, _, key = (cookie or "").partition(".")
    if not sid or not key or len(cookie) > 200:
        return None
    hid = _hid(sid)
    rows = q("SELECT * FROM sessions WHERE id=?", hid)
    if not rows:
        return None
    r, now = rows[0], int(time.time())
    idle, age = (SUPPORT_AGE, SUPPORT_AGE) if r["support"] else (LONG_IDLE, LONG_AGE) if r["long"] else (IDLE, MAX_AGE)
    if now - r["seen"] > idle or now - r["created"] > age:
        drop(hid)
        return None
    from cryptography.fernet import InvalidToken
    try:
        pw = _fernet(key).decrypt(r["secret"]).decode()
    except InvalidToken:
        return None
    if touch and now - r["seen"] > 60:
        q("UPDATE sessions SET seen=? WHERE id=?", now, hid)
    return {"id": hid, "user": r["user"], "password": pw, "key": key, "created": r["created"], "support": r["support"] or ""}


def drop(hid):
    for r in q("DELETE FROM sessions WHERE id=? RETURNING user, ip", hid):
        olay("cikis", s=hid[:16], user=r["user"], ip=r["ip"])
    shutil.rmtree(UPLOADS / hid, ignore_errors=True)


def new_password(user, password, keep=None):
    """Kutunun giriş bilgisi değişti (şifre ya da 2FA): keep oturumu yenisiyle sürer, öbürleri kapanır, bekleyen işler yenilenir."""
    if keep:
        q("UPDATE sessions SET secret=? WHERE id=?", _fernet(keep["key"]).encrypt(password.encode()), keep["id"])
    for r in q("SELECT id FROM sessions WHERE user=? AND id<>?", user, keep["id"] if keep else ""):
        drop(r["id"])
    for r in q("SELECT id FROM scheduled WHERE user=?", user):
        q("UPDATE scheduled SET secret=? WHERE id=?", _job_key().encrypt(password.encode()), r["id"])
    q("UPDATE imports SET dest=? WHERE user=? AND dest IS NOT NULL", _job_key().encrypt(password.encode()), user)


def bind(user, created):
    """Kutu silinip aynı adla yeniden açıldıysa eski sahibinin kişi, takvim, not ve ayarları yenisine geçmez."""
    rows = q("SELECT created FROM owners WHERE user=?", user)
    if rows and rows[0]["created"] != created:
        for r in q("SELECT id FROM scheduled WHERE user=?", user):
            job_drop(r["id"])
        for r in q("SELECT id FROM sessions WHERE user=?", user):
            drop(r["id"])
        for t in ("settings", "contacts", "items", "imports"):
            q(f"DELETE FROM {t} WHERE user=?", user)
    q("INSERT INTO owners VALUES(?,?) ON CONFLICT(user) DO UPDATE SET created=excluded.created", user, created)


def settings(user):
    rows = q("SELECT data FROM settings WHERE user=?", user)
    return json.loads(rows[0]["data"]) if rows else {}


def save_settings(user, data):
    q("INSERT INTO settings VALUES(?,?) ON CONFLICT(user) DO UPDATE SET data=excluded.data", user, json.dumps(data))


def contacts(user, needle="", limit=500):
    n = "%" + needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return [{**json.loads(r["data"] or "{}"), **{k: r[k] for k in ("email", "name", "used", "saved")}} for r in q(
        "SELECT email, name, used, saved, data FROM contacts WHERE user=? AND (email LIKE ? ESCAPE '\\' OR name LIKE ? "
        "ESCAPE '\\') ORDER BY used DESC, email LIMIT ?", user, n, n, limit)]


def remember(user, people):
    """Yazılan kişileri öneri listesine ekler; kutu başına en çok 2000 kayıt."""
    for p in people:
        q("INSERT INTO contacts(user,email,name,used,saved) VALUES(?,?,?,1,0) ON CONFLICT(user,email) DO UPDATE SET used=used+1, "
          "name=CASE WHEN contacts.name='' THEN excluded.name ELSE contacts.name END", user, p["email"].lower(), p["name"])
    q("DELETE FROM contacts WHERE user=? AND saved=0 AND email NOT IN (SELECT email FROM contacts WHERE user=? "
      "ORDER BY saved DESC, used DESC LIMIT 2000)", user, user)


def save_contact(user, addr, name, data=None):
    q("INSERT INTO contacts(user,email,name,used,saved,data) VALUES(?,?,?,0,1,?) ON CONFLICT(user,email) DO UPDATE SET "
      "name=excluded.name, saved=1, data=excluded.data", user, addr, name, json.dumps(data or {}))


def delete_contact(user, addr):
    q("DELETE FROM contacts WHERE user=? AND email=?", user, addr)


# ---------------- takvim, görev, not ----------------

def items(user, kind):
    return [{**json.loads(r["data"]), "id": r["id"], "updated": r["updated"]}
            for r in q("SELECT * FROM items WHERE user=? AND kind=? ORDER BY id", user, kind)]


def item_count(user):
    return q("SELECT COUNT(*) n FROM items WHERE user=?", user)[0]["n"]


def save_item(user, kind, data, iid=0):
    now = int(time.time())
    if iid:
        return bool(q("UPDATE items SET data=?, updated=? WHERE id=? AND user=? AND kind=? RETURNING id",
                      json.dumps(data), now, iid, user, kind)) and iid
    return q("INSERT INTO items(user,kind,data,updated) VALUES(?,?,?,?) RETURNING id", user, kind, json.dumps(data), now)[0]["id"]


def delete_items(user, kind, ids):
    for i in ids:
        q("DELETE FROM items WHERE id=? AND user=? AND kind=?", i, user, kind)


# ---------------- planlı gönderim ----------------
# İleti zamanı gelince kimse oturum açmamış olabilir; bu yüzden yalnızca bekleyen iletinin şifresi sunucudaki ayrı bir
# anahtarla saklanır ve ileti gidince (ya da vazgeçilince) kayıtla birlikte silinir.

def _job_key():
    from cryptography.fernet import Fernet
    f = DATA / "schedule.key"
    with _LOCK:
        if not f.exists():
            t = f.with_suffix(".tmp")
            t.write_bytes(Fernet.generate_key())
            t.chmod(0o600)
            t.replace(f)
    return Fernet(f.read_bytes())


def job_file(jid):
    d = DATA / "scheduled"
    d.mkdir(exist_ok=True)
    return d / f"{jid}.eml"


def job_add(s, at, subject, frm, rcpt, bcc, raw):
    jid = secrets.token_hex(12)
    job_file(jid).write_bytes(raw)
    q("INSERT INTO scheduled VALUES(?,?,?,'wait',?,?,?,?,?,'',?)", jid, s["user"], at, subject, frm, json.dumps(rcpt),
      json.dumps(bcc), _job_key().encrypt(s["password"].encode()), int(time.time()))
    return jid


def jobs(user):
    return [dict(r) for r in q("SELECT id, at, state, subject, rcpt, error FROM scheduled WHERE user=? ORDER BY at", user)]


def job_take(where, *a, state):
    """İşi tek seferde sahiplenir: gönderim ve iptal aynı iletiyi birlikte işleyemez."""
    rows = q(f"UPDATE scheduled SET state=? WHERE {where} RETURNING *", state, *a)
    return dict(rows[0]) if rows else None


def job_password(job):
    from cryptography.fernet import InvalidToken
    try:
        return _job_key().decrypt(job["secret"]).decode()
    except InvalidToken:
        return ""


def unseal(blob):
    return job_password({"secret": blob or b""})


# ---------------- başka sunucudan posta taşıma ----------------
# check > checking > ready > wait > run > done / failed / stopped. Şifreler yalnızca iş bitene kadar, şifreli durur.
# İşi importer.py (ayrı süreç) yürütür; her güncelleme kimlik ve durumu birlikte denetler, durdurulan iş üzerine yazamaz.

def imp_get(user):
    rows = q("SELECT * FROM imports WHERE user=?", user)
    return dict(rows[0]) if rows else None


def imp_new(s, host, tls, loose, login, password):
    now, k = int(time.time()), _job_key()
    return bool(q("INSERT INTO imports VALUES(?,?,'check',?,?,?,?,?,?,'[]','[]','',0,0,?,?) ON CONFLICT(user) DO UPDATE SET "
                  "id=excluded.id, state='check', host=excluded.host, tls=excluded.tls, loose=excluded.loose, login=excluded.login, "
                  "secret=excluded.secret, dest=excluded.dest, folders='[]', errors='[]', error='', tries=0, at=0, "
                  "created=excluded.created, updated=excluded.updated WHERE imports.state NOT IN ('wait','run') RETURNING id",
                  s["user"], secrets.token_hex(12), host, tls, int(loose), login, k.encrypt(password.encode()),
                  k.encrypt(s["password"].encode()), now, now))


def imp_set(jid, was, **kv):
    cols = ", ".join(f"{k}=?" for k in kv)
    return bool(q(f"UPDATE imports SET {cols}, updated=? WHERE id=? AND state=? RETURNING id", *kv.values(), int(time.time()), jid, was))


def imp_end(jid, state, error=""):
    return bool(q("UPDATE imports SET state=?, error=?, secret=NULL, dest=NULL, updated=? WHERE id=? AND state NOT IN "
                  "('done','failed','stopped') RETURNING id", state, error[:500], int(time.time()), jid))


def imp_tries(jid):
    rows = q("SELECT tries FROM imports WHERE id=?", jid)
    return rows[0]["tries"] if rows else 99


def imp_take():
    for a, b in (("check", "checking"), ("wait", "run")):
        rows = q("UPDATE imports SET state=?, tries=tries+1, error='', updated=? WHERE id=(SELECT id FROM imports WHERE state=? AND at<=? "
                 "ORDER BY updated LIMIT 1) RETURNING *", b, int(time.time()), a, int(time.time()))
        if rows:
            return dict(rows[0])
    return None


def imp_recover():
    """İşçi yeniden başladı: yarım kalanlar baştan alınır, taşınmış iletiler atlanır."""
    q("UPDATE imports SET state='check' WHERE state='checking'")
    q("UPDATE imports SET state='wait' WHERE state='run'")
    for r in q("SELECT id FROM imports WHERE state IN ('check','wait') AND tries>=8"):
        imp_end(r["id"], "failed", "Taşıma birkaç kez yarıda kaldı.")


def imp_expire():
    """Başlatılmadan bırakılan bağlantının şifresi bir saat sonra silinir."""
    q("DELETE FROM imports WHERE state IN ('check','ready') AND updated<?", int(time.time()) - 3600)


def job_state(jid, state, error="", at=None):
    q("UPDATE scheduled SET state=?, error=?, at=COALESCE(?, at) WHERE id=?", state, error[:300], at, jid)


def job_drop(jid):
    q("DELETE FROM scheduled WHERE id=?", jid)
    job_file(jid).unlink(missing_ok=True)


# ---------------- gönderilmeyi bekleyen ekler ----------------

def upload_dir(s):
    d = UPLOADS / s["id"]
    d.mkdir(parents=True, exist_ok=True)
    return d


def upload_total(s):
    return sum(f.stat().st_size for f in upload_dir(s).glob("*.bin"))


def janitor():
    while True:
        try:
            now = int(time.time())
            for r in q("SELECT id FROM sessions WHERE seen < ? OR created < ? OR (long=0 AND (seen < ? OR created < ?)) OR (support<>'' AND created < ?)",
                       now - LONG_IDLE, now - LONG_AGE, now - IDLE, now - MAX_AGE, now - SUPPORT_AGE):
                drop(r["id"])
            for d in UPLOADS.iterdir():
                for f in d.iterdir():
                    if now - f.stat().st_mtime > 86400:
                        f.unlink(missing_ok=True)
                if not any(d.iterdir()) and now - d.stat().st_mtime > 3600:
                    d.rmdir()
        except OSError as e:
            print(f"temizlik hatasi: {e}", flush=True)
        time.sleep(1800)
