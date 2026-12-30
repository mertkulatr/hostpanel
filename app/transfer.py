"""Hostpanel'ler arası aktarım: aktarım kodları (kaynak) ve müşteri hesaplarının taşınması (hedef).

Kod, süresi boyunca bu sunucudaki bütün siteleri, posta kutularını ve müşteri hesaplarını okuyabilir. Yalnızca özeti
saklanır, ilk kullanan IP'ye kilitlenir ve istenildiğinde iptal edilir. Yönetici hesapları hiçbir zaman aktarılmaz.
"""
import base64
import json
import re
import secrets
import time

import accounts as A
from core import call, pref, pref_set, q

HOURS = {1: "1 saat", 24: "24 saat", 72: "3 gün", 168: "7 gün"}
COLS = ("username", "role", "email", "name", "pw_hash", "totp_secret", "totp_on", "disk_mb", "mail_mb", "max_sites", "max_mailboxes",
        "mailbox_mb", "max_dbs", "max_ftp", "suspended", "note", "services", "theme", "created")

# ---------------- kaynak: kodlar ----------------

def code_create(actor, url, hours, ip=""):
    import ipaddress
    if hours not in HOURS:
        raise A.AccountError("geçersiz süre")
    ip = ip.strip()
    if ip:
        try:
            ip = str(ipaddress.ip_address(ip))
        except ValueError:
            raise A.AccountError("hedef sunucunun IP adresi geçersiz")
    if not url.startswith("https://") and not url.startswith("http://127.0.0.1:"):
        raise A.AccountError("aktarım için bu panelin https:// ile açılan bir alan adı olmalı")
    kid, sec, now = secrets.token_hex(6), secrets.token_urlsafe(32), int(time.time())
    q("DELETE FROM transfer_codes WHERE expires < ?", (now,))
    q("INSERT INTO transfer_codes(id, secret_hash, ip, created, expires, created_by) VALUES(?,?,?,?,?,?)",
      (kid, A._h(sec), ip, now, now + hours * 3600, actor["username"]))
    raw = json.dumps({"u": url, "k": f"hpt_{kid}_{sec}"}, separators=(",", ":")).encode()
    return "hpt1." + base64.urlsafe_b64encode(raw).decode().rstrip("=")


def codes():
    return q("SELECT id, ip, created, expires, last_used, created_by FROM transfer_codes WHERE expires > ? ORDER BY created DESC", (int(time.time()),))


def code_delete(kid):
    q("DELETE FROM transfer_codes WHERE id = ?", (kid,))


def code_auth(header, ip):
    """Kod kaydı (ilk kullanımda IP'ye kilitlenir) ya da hata metni."""
    m = re.fullmatch(r"Bearer hpt_([0-9a-f]{12})_([A-Za-z0-9_-]{20,80})", (header or "").strip())
    row = q("SELECT * FROM transfer_codes WHERE id = ?", (m.group(1),), one=True) if m else None
    now = int(time.time())
    if not row or not secrets.compare_digest(row["secret_hash"], A._h(m.group(2))) or row["expires"] < now:
        return None, "aktarım kodunun süresi dolmuş ya da kod iptal edilmiş; kaynak panelde yeni kod oluştur"
    # tek adımda kilitle: aynı anda iki sunucu ilk kullanan olamaz
    q("UPDATE transfer_codes SET ip = ? WHERE id = ? AND ip = ''", (ip, row["id"]))
    q("UPDATE transfer_codes SET last_used = ? WHERE id = ? AND ip = ?", (now, row["id"], ip))
    row = q("SELECT * FROM transfer_codes WHERE id = ?", (row["id"],), one=True)
    if not row or row["ip"] != ip:
        return None, f"bu aktarım kodu başka bir IP adresine kilitli, istek {ip} adresinden geldi; kaynak panelde yeni kod oluştur"
    return row, ""


# ---------------- kaynak: hesaplar ----------------

def _owners():
    return {(r["kind"], r["name"]): r["username"] for r in
            q("SELECT o.kind, o.name, a.username FROM owned o JOIN admins a ON a.id = o.account_id")}


def manifest():
    m = call("xfer_list")
    own = _owners()
    for x in m["sites"]:
        x["owner"] = own.get(("site", x["domain"]))
    for x in m["mails"]:
        x["owner"] = own.get(("maildomain", x["domain"]))
    m["accounts"] = [{"username": a["username"], "role": a["role"], "email": a["email"] or "", "name": a["name"] or "",
                      "suspended": bool(a["suspended"]), "parent": a["parent"]} for a in _accounts()]
    return m


def _accounts():
    return q("SELECT a.*, p.username AS parent FROM admins a LEFT JOIN admins p ON p.id = a.parent_id "
             "WHERE a.role IN ('customer', 'reseller') ORDER BY a.role DESC, a.username")


def export_accounts(names):
    names = set(names)
    out = []
    for a in _accounts():
        if a["username"] in names:
            d = {k: a[k] for k in COLS}
            d["parent"] = a["parent"]
            d["owned"] = [{"kind": r["kind"], "name": r["name"], "quota_mb": r["quota_mb"], "count": r["count"]} for r in A.resources(a["id"])]
            out.append(d)
    return {"accounts": out}


# ---------------- hedef: hesaplar ----------------

def _same(row, x):
    """Aynı kullanıcı adı ancak e-posta ve tür de aynıysa aynı müşteri sayılır."""
    return row["role"] == x.get("role") and (row["email"] or "") and (row["email"] or "").lower() == str(x.get("email") or "").lower()


def account_state(x):
    row = A.by_name(str(x.get("username")))
    return "new" if not row else "same" if _same(row, x) else "rename"


def _int(v, hi=A.MAX_MB):
    return v if isinstance(v, int) and 0 <= v <= hi else 0


def import_accounts(rows, allowed):
    """Hesapları şifre ve paketleriyle açar, `allowed`daki (tür, ad) kaynakları onlara bağlar. İşlem özetini döndürür."""
    ids, log = {}, []
    for x in sorted(rows, key=lambda r: r.get("role") != "reseller"):   # önce bayiler
        user = str(x.get("username"))
        if x.get("role") not in ("customer", "reseller") or not A.USER_RE.fullmatch(user) \
                or not re.fullmatch(r"\$argon2id?\$[A-Za-z0-9+/=,$]{40,300}", str(x.get("pw_hash"))) \
                or not re.fullmatch(r"[A-Z2-7]{16,64}", str(x.get("totp_secret"))):
            log.append(f"{user[:40]}: hesap kaydı geçersiz, atlandı")
            continue
        state = account_state(x)
        name = user
        if state == "same":
            ids[user] = A.by_name(user)["id"]
            log.append(f"{user}: burada zaten var, kaynakları ona bağlanıyor")
            continue
        if state == "rename":
            name = next(n for i in range(2, 1000) if not A.by_name(n := f"{user[:28]}-{i}"))
            log.append(f"{user}: bu ad burada başkasına ait, {name} adıyla açıldı")
        email = str(x.get("email") or "").lower()
        try:
            sv = A.norm_services(x.get("services"))
        except A.AccountError:
            sv = "mail,web"
        parent = ids.get(x.get("parent"))
        q("INSERT INTO admins(username, pw_hash, totp_secret, created, totp_last, role, parent_id, email, name, disk_mb, max_sites, "
          "max_mailboxes, suspended, totp_on, note, mail_mb, services, mailbox_mb, max_dbs, max_ftp) VALUES(?,?,?,?,0,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
          (name, x["pw_hash"], x["totp_secret"], _int(x.get("created"), 2 ** 40) or int(time.time()), x["role"], parent,
           email if A.EMAIL_RE.fullmatch(email) else "", str(x.get("name") or "")[:120], _int(x.get("disk_mb")), _int(x.get("max_sites")),
           _int(x.get("max_mailboxes")), int(bool(x.get("suspended"))), int(bool(x.get("totp_on"))), str(x.get("note") or "")[:500],
           _int(x.get("mail_mb")), sv, _int(x.get("mailbox_mb")), _int(x.get("max_dbs"), 1000), _int(x.get("max_ftp"), 1000)))
        ids[user] = A.by_name(name)["id"]
        if x.get("parent") and not parent:
            log.append(f"{name}: bayisi ({str(x['parent'])[:40]}) aktarılmadığı için doğrudan sana bağlandı")
    now, added = int(time.time()), []
    for x in rows:
        aid = ids.get(x.get("username"))
        for r in x.get("owned") or []:
            key = (r.get("kind"), r.get("name"))
            if aid and key in allowed and A.owner(*key) is None:
                q("INSERT INTO owned(kind, name, account_id, quota_mb, count, created) VALUES(?,?,?,?,?,?)",
                  (*key, aid, _int(r.get("quota_mb")), _int(r.get("count"), 1000), now))
                added.append(key)
    pref_set("transfer_owned", json.dumps(added + _written()))
    return log


def _written():
    return [tuple(x) for x in json.loads(pref("transfer_owned", "") or "[]")]


def tidy():
    """Aktarımdan önce yazılmış sahiplik kayıtlarından, sitesi / alan adı alınamamış olanları siler."""
    todo = _written()
    if not todo:
        return
    have = {("site", s["domain"]) for s in call("site_list")}
    try:
        have |= {("maildomain", m["domain"]) for m in call("mail_domains")}
    except (RuntimeError, OSError):
        if any(k == "maildomain" for k, _ in todo):
            return
    for key in todo:
        if key not in have:
            q("DELETE FROM owned WHERE kind = ? AND name = ?", key)
    pref_set("transfer_owned", "[]")
