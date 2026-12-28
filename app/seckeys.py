"""Güvenlik anahtarları (FIDO2 / WebAuthn): USB anahtar, Windows Hello, telefon.

Gizli anahtar cihazdan çıkmaz; burada yalnızca herkese açık kısmı saklanır. Anahtarlar panelin alan adına
bağlıdır (PANEL_DOMAIN); istekteki Host başlığına güvenilmez. fido2 kütüphanesi geç yüklenir: güncellemenin
ön kontrolü kütüphane kurulmadan önce çalışır.
"""
import hashlib
import importlib.util
import json
import secrets
import sqlite3
import time
from urllib.parse import urlsplit

from core import PANEL_DOMAIN, q, token_hash

COOKIE = "hp_key"
PENDING_TTL = 300
MAX_KEYS = 10


class KeyFail(Exception):
    pass


def rp_id():
    return PANEL_DOMAIN.strip().lower()


def available():
    return bool(rp_id()) and importlib.util.find_spec("fido2") is not None


def _server():
    from fido2.server import Fido2Server
    from fido2.webauthn import PublicKeyCredentialRpEntity
    if not rp_id():
        raise KeyFail("Panel alan adı tanımlı değil")
    return Fido2Server(PublicKeyCredentialRpEntity(id=rp_id(), name="Hostpanel"), verify_origin=origin_ok)


def origin_ok(origin):
    try:
        u = urlsplit(origin)
        return u.scheme == "https" and u.hostname == rp_id()
    except ValueError:
        return False


# ---------------- kayıtlı anahtarlar ----------------

def listing(admin_id):
    return q("SELECT id, name, rp_id, created, last_used FROM admin_keys WHERE admin_id = ? ORDER BY id", (admin_id,))


def usable(admin_id):
    """Panelin şu anki adresinde çalışan anahtarlar (adres değişince eski anahtarlar kullanılamaz)."""
    return q("SELECT * FROM admin_keys WHERE admin_id = ? AND rp_id = ? ORDER BY id", (admin_id, rp_id()))


def can_require(count, recovery):
    """Zorunluluk için yedek yol şart: ikinci anahtar ya da kullanılmamış kurtarma kodu."""
    return count >= 2 or (count == 1 and bool(json.loads(recovery or "[]")))


def forget(admin_id):
    q("DELETE FROM admin_keys WHERE admin_id = ?", (admin_id,))
    q("DELETE FROM key_pending WHERE admin_id = ?", (admin_id,))
    q("UPDATE admins SET key_required = 0 WHERE id = ?", (admin_id,))


def _creds(rows):
    from fido2.webauthn import AttestedCredentialData
    return [AttestedCredentialData(r["cred"]) for r in rows]


def _parse(text):
    if not text or len(text) > 20000:
        raise KeyFail("Anahtardan yanıt alınamadı")
    try:
        d = json.loads(text)
    except ValueError:
        d = None
    if not isinstance(d, dict):
        raise KeyFail("Anahtardan gelen yanıt okunamadı")
    return d


# ---------------- bekleyen işlem (tek kullanımlık doğrulama kodu) ----------------

def pending_new(admin_id, kind, data, token=None):
    """kind: 'login' (token yeni üretilir) veya 'reg' (token = panel oturumu). Çerez değerini döndürür."""
    now = int(time.time())
    tok = secrets.token_urlsafe(32)
    th = token or token_hash(tok)
    q("DELETE FROM key_pending WHERE expires < ?", (now,))
    q("INSERT OR REPLACE INTO key_pending(token_hash, kind, admin_id, data, expires) VALUES(?,?,?,?,?)",
      (th, kind, admin_id, json.dumps(data), now + PENDING_TTL))
    return tok


def pending_get(th, kind):
    r = q("SELECT * FROM key_pending WHERE token_hash = ? AND kind = ? AND expires > ?",
          (th, kind, int(time.time())), one=True)
    return (r["admin_id"], json.loads(r["data"])) if r else (None, None)


def pending_save(th, kind, data):
    q("UPDATE key_pending SET data = ? WHERE token_hash = ? AND kind = ?", (json.dumps(data), th, kind))


def pending_take(th, kind):
    """Kaydı alırken siler: aynı doğrulama kodu iki istekte birden kullanılamaz."""
    rows = q("DELETE FROM key_pending WHERE token_hash = ? AND kind = ? AND expires > ? "
             "RETURNING admin_id, data, expires", (th, kind, int(time.time())))
    if not rows:
        return None, None, 0
    return rows[0]["admin_id"], json.loads(rows[0]["data"]), rows[0]["expires"]


def pending_restore(th, kind, admin_id, data, expires):
    q("INSERT OR IGNORE INTO key_pending(token_hash, kind, admin_id, data, expires) VALUES(?,?,?,?,?)",
      (th, kind, admin_id, json.dumps(data), expires))


# ---------------- ekleme ----------------

def register_begin(admin_id, username):
    have = usable(admin_id)
    if len(listing(admin_id)) >= MAX_KEYS:
        raise KeyFail(f"En fazla {MAX_KEYS} anahtar eklenebilir")
    uid = hashlib.sha256(f"hostpanel:{admin_id}:{username}".encode()).digest()[:16]
    opts, state = _server().register_begin(
        {"id": uid, "name": username, "displayName": username}, credentials=_creds(have),
        resident_key_requirement="discouraged", user_verification="preferred")
    return dict(opts.public_key), state


def register_finish(admin_id, name, state, credential):
    data = _parse(credential)
    try:
        auth = _server().register_complete(state, data)
        cd = auth.credential_data
    except Exception as e:  # noqa: BLE001 - istemciden gelen bozuk veri her tür hatayı verebilir
        raise KeyFail("Anahtar doğrulanamadı. Tekrar dene.") from e
    try:
        q("INSERT INTO admin_keys(admin_id, name, cred_id, cred, rp_id, sign_count, created) VALUES(?,?,?,?,?,?,?)",
          (admin_id, name, cd.credential_id.hex(), bytes(cd), rp_id(), auth.counter, int(time.time())))
    except sqlite3.IntegrityError as e:
        raise KeyFail("Bu anahtar zaten kayıtlı") from e


# ---------------- giriş ----------------

def auth_begin(admin_id):
    opts, state = _server().authenticate_begin(_creds(usable(admin_id)), user_verification="preferred")
    return dict(opts.public_key), state


def auth_finish(admin_id, state, credential):
    """Doğrulanan anahtarın adını döndürür."""
    from fido2.webauthn import AuthenticationResponse
    data = _parse(credential)
    rows = usable(admin_id)
    try:
        cred = _server().authenticate_complete(state, _creds(rows), data)
        count = AuthenticationResponse.from_dict(data).response.authenticator_data.counter
    except Exception as e:  # noqa: BLE001
        raise KeyFail("Anahtar doğrulanamadı") from e
    row = next(r for r in rows if r["cred_id"] == cred.credential_id.hex())
    # sayaç kullanan anahtarda sayaç geri gidemez; giderse anahtarın kopyası olabilir
    if (count or row["sign_count"]) and count <= row["sign_count"]:
        raise KeyFail("Anahtar sayacı geri gitmiş")
    q("UPDATE admin_keys SET sign_count = ?, last_used = ? WHERE id = ?", (count, int(time.time()), row["id"]))
    return row["name"]
