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
_LOCK = threading.Lock()
_DB = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, user TEXT, secret BLOB, created INTEGER, seen INTEGER,
  long INTEGER, ip TEXT, agent TEXT);
CREATE INDEX IF NOT EXISTS sess_user ON sessions(user);
CREATE TABLE IF NOT EXISTS settings(user TEXT PRIMARY KEY, data TEXT);
CREATE TABLE IF NOT EXISTS contacts(user TEXT, email TEXT, name TEXT, used INTEGER, saved INTEGER,
  PRIMARY KEY(user, email));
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
    return _DB


def q(sql, *a):
    with _LOCK:
        return db().execute(sql, a).fetchall()


def _fernet(key):
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"hp-webmail:" + key.encode()).digest()))


def _hid(sid):
    return hashlib.sha256(sid.encode()).hexdigest()


def new_session(user, password, long, ip, agent):
    sid, key, now = secrets.token_urlsafe(32), secrets.token_urlsafe(32), int(time.time())
    q("INSERT INTO sessions VALUES(?,?,?,?,?,?,?,?)", _hid(sid), user, _fernet(key).encrypt(password.encode()), now, now,
      int(long), ip, agent[:200])
    return f"{sid}.{key}"


def get_session(cookie):
    sid, _, key = (cookie or "").partition(".")
    if not sid or not key or len(cookie) > 200:
        return None
    hid = _hid(sid)
    rows = q("SELECT * FROM sessions WHERE id=?", hid)
    if not rows:
        return None
    r, now = rows[0], int(time.time())
    idle, age = (LONG_IDLE, LONG_AGE) if r["long"] else (IDLE, MAX_AGE)
    if now - r["seen"] > idle or now - r["created"] > age:
        drop(hid)
        return None
    from cryptography.fernet import InvalidToken
    try:
        pw = _fernet(key).decrypt(r["secret"]).decode()
    except InvalidToken:
        return None
    if now - r["seen"] > 60:
        q("UPDATE sessions SET seen=? WHERE id=?", now, hid)
    return {"id": hid, "user": r["user"], "password": pw, "key": key}


def drop(hid):
    q("DELETE FROM sessions WHERE id=?", hid)
    shutil.rmtree(UPLOADS / hid, ignore_errors=True)


def new_password(s, password):
    """Şifre değişince bu oturum yeni şifreyle sürer, kutunun öbür oturumları kapanır."""
    q("UPDATE sessions SET secret=? WHERE id=?", _fernet(s["key"]).encrypt(password.encode()), s["id"])
    for r in q("SELECT id FROM sessions WHERE user=? AND id<>?", s["user"], s["id"]):
        drop(r["id"])


def settings(user):
    rows = q("SELECT data FROM settings WHERE user=?", user)
    return json.loads(rows[0]["data"]) if rows else {}


def save_settings(user, data):
    q("INSERT INTO settings VALUES(?,?) ON CONFLICT(user) DO UPDATE SET data=excluded.data", user, json.dumps(data))


def contacts(user, needle="", limit=500):
    n = "%" + needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return [dict(r) for r in q(
        "SELECT email, name, used, saved FROM contacts WHERE user=? AND (email LIKE ? ESCAPE '\\' OR name LIKE ? "
        "ESCAPE '\\') ORDER BY used DESC, email LIMIT ?", user, n, n, limit)]


def remember(user, people):
    """Yazılan kişileri öneri listesine ekler; kutu başına en çok 2000 kayıt."""
    for p in people:
        q("INSERT INTO contacts VALUES(?,?,?,1,0) ON CONFLICT(user,email) DO UPDATE SET used=used+1, "
          "name=CASE WHEN contacts.name='' THEN excluded.name ELSE contacts.name END", user, p["email"].lower(), p["name"])
    q("DELETE FROM contacts WHERE user=? AND saved=0 AND email NOT IN (SELECT email FROM contacts WHERE user=? "
      "ORDER BY saved DESC, used DESC LIMIT 2000)", user, user)


def save_contact(user, addr, name):
    q("INSERT INTO contacts VALUES(?,?,?,0,1) ON CONFLICT(user,email) DO UPDATE SET name=excluded.name, saved=1",
      user, addr, name)


def delete_contact(user, addr):
    q("DELETE FROM contacts WHERE user=? AND email=?", user, addr)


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
            for r in q("SELECT id FROM sessions WHERE seen < ? OR created < ? OR (long=0 AND (seen < ? OR created < ?))",
                       now - LONG_IDLE, now - LONG_AGE, now - IDLE, now - MAX_AGE):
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
