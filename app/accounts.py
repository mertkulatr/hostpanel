"""Müşteri ve bayi hesapları.

Roller: admin (sunucunun tamamı), reseller (bayi: kendi müşterileri ve kaynakları), customer (müşteri:
yalnızca kendi siteleri ve e-posta alan adları). Hepsi `admins` tablosunda durur; sahiplik `owned`
tablosunda tutulur. Sahibi olmayan site/alan adı yöneticiye aittir.

Kota paylaştırma: bir hesabın disk kotası (disk_mb) kendi kaynaklarına (site kotası + e-posta alan adı
kotası) ve alt hesaplarına (bayinin müşterileri) dağıtılır; toplam asla hesabın kotasını aşamaz.
Site ve posta kutusu sayısı (max_sites, max_mailboxes) aynı biçimde paylaştırılır. 0 = sınırsız
(yalnızca yönetici verebilir).

Ayrı e-posta alanı: hesapta mail_mb > 0 ise web ve e-posta ayrı hesaplanır. disk_mb yalnızca web
(siteler + yedekler + veritabanları) içindir, e-posta alan adlarının kotaları mail_mb'den ayrılır;
biri diğerinden yer çalmaz. mail_mb = 0 ise eski davranış: ikisi aynı disk_mb havuzunu paylaşır.

Posta kutusu başına kota (mailbox_mb): > 0 ise hesabın e-posta alan adlarında her posta kutusu en fazla bu kadar
yer kullanabilir (mailcow alan adı maxquota). Kutu kotası 0 (sınırsız) ya da daha büyük verilemez; paket
değişince mevcut kutular yeni sınıra çekilir (kullanım yeni sınırı aşıyorsa değişiklik reddedilir).

Hizmet kapsamı (services): hesabın hangi hizmetleri kullanabileceği: "web,mail" (varsayılan), yalnızca "web"
(site, e-posta alan adı yok) ya da yalnızca "mail" (e-posta alan adı, site yok). Bayinin müşterileri bayinin
kapsamı dışına çıkamaz.
"""
import contextlib
import functools
import hashlib
import re
import secrets
import sqlite3
import threading
import time

import pyotp

from core import call, ph, q

ROLES = {"admin": "Yönetici", "reseller": "Bayi", "customer": "Müşteri"}
USER_RE = re.compile(r"[a-z][a-z0-9_.-]{2,31}")
EMAIL_RE = re.compile(r"[^@\s]{1,64}@[a-z0-9.-]{3,190}")
SSO_TTL = 120
MAX_MB = 50 * 1024 * 1024


class AccountError(Exception):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS owned(kind TEXT NOT NULL, name TEXT NOT NULL, account_id INTEGER NOT NULL,
    quota_mb INTEGER DEFAULT 0, count INTEGER DEFAULT 0, created INTEGER, PRIMARY KEY(kind, name));
CREATE INDEX IF NOT EXISTS owned_acc ON owned(account_id);
CREATE TABLE IF NOT EXISTS api_keys(id TEXT PRIMARY KEY, name TEXT, secret_hash TEXT NOT NULL,
    account_id INTEGER NOT NULL, ips TEXT DEFAULT '', created INTEGER, last_used INTEGER, last_ip TEXT);
CREATE TABLE IF NOT EXISTS sso_tokens(token_hash TEXT PRIMARY KEY, account_id INTEGER NOT NULL,
    expires INTEGER NOT NULL, created_by TEXT);
CREATE TABLE IF NOT EXISTS pw_reset(token_hash TEXT PRIMARY KEY, account_id INTEGER NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS transfer_codes(id TEXT PRIMARY KEY, secret_hash TEXT NOT NULL, ip TEXT DEFAULT '', created INTEGER,
    expires INTEGER NOT NULL, last_used INTEGER, created_by TEXT);
"""
ADMIN_COLS = [("role", "TEXT DEFAULT 'admin'"), ("parent_id", "INTEGER"), ("email", "TEXT"),
              ("name", "TEXT"), ("disk_mb", "INTEGER DEFAULT 0"), ("max_sites", "INTEGER DEFAULT 0"),
              ("max_mailboxes", "INTEGER DEFAULT 0"), ("suspended", "INTEGER DEFAULT 0"), ("mail_mb", "INTEGER DEFAULT 0"),
              ("totp_on", "INTEGER DEFAULT 1"), ("note", "TEXT"),
              ("services", "TEXT DEFAULT 'web,mail'"), ("mailbox_mb", "INTEGER DEFAULT 0"),
              ("moved_to", "TEXT DEFAULT ''"), ("max_dbs", "INTEGER DEFAULT 0"),
              ("max_ftp", "INTEGER DEFAULT 0")]
SERVICES = {"web": "Web barındırma", "mail": "E-posta"}


def services_of(acc):
    """Hesabın (ve üst hesaplarının) izin verdiği hizmetler. Yönetici/sahipsiz: hepsi."""
    out = set(SERVICES)
    seen = 0
    while acc is not None and (acc["role"] or "admin") != "admin" and seen < 10:
        v = acc["services"] if "services" in acc.keys() else None
        out &= set((v or "web,mail").split(","))
        acc = get(acc["parent_id"]) if acc["parent_id"] else None
        seen += 1
    return out


def has_service(acc, kind):
    return acc is None or kind in services_of(acc)


def norm_services(v, parent=None):
    """'web,mail' / ['web'] -> 'mail,web' biçiminde doğrulanmış metin."""
    if v is None or v == "" or v == []:
        items = services_of(parent) if parent is not None else set(SERVICES)
    elif isinstance(v, (list, tuple, set)):
        items = {str(x).strip().lower() for x in v}
    else:
        items = {x.strip().lower() for x in str(v).split(",")}
    items.discard("")
    if not items or not items <= set(SERVICES):
        raise AccountError("hizmet kapsamı web, mail ya da ikisi olmalı")
    if parent is not None and not items <= services_of(parent):
        raise AccountError("bayinin kapsamı dışındaki bir hizmet verilemez")
    return ",".join(sorted(items))


# ---------------- temel sorgular ----------------

def role(u):
    return (u.get("role") if isinstance(u, dict) else u["role"]) or "admin"


def is_admin(u):
    return role(u) == "admin"


def uid(u):
    return u["admin_id"] if "admin_id" in u.keys() else u["id"]


def get(aid):
    return q("SELECT * FROM admins WHERE id = ?", (aid,), one=True)


def by_name(username):
    return q("SELECT * FROM admins WHERE username = ?", (username,), one=True)


def scope(u):
    """Erişilebilen hesap kimlikleri; None = hepsi (yönetici)."""
    if is_admin(u):
        return None
    me = uid(u)
    if role(u) == "reseller":
        return {me} | {r["id"] for r in q("SELECT id FROM admins WHERE parent_id = ?", (me,))}
    return {me}


def owner(kind, name):
    r = q("SELECT account_id FROM owned WHERE kind = ? AND name = ?", (kind, name), one=True)
    return r["account_id"] if r else None


def owns(u, kind, name):
    s = scope(u)
    if s is None:
        return True
    o = owner(kind, name)
    return o is not None and o in s


def names(u, kind):
    """Kullanıcının görebildiği kaynak adları; None = filtre yok."""
    s = scope(u)
    if s is None:
        return None
    marks = ",".join("?" * len(s))
    return {r["name"] for r in q(f"SELECT name FROM owned WHERE kind = ? AND account_id IN ({marks})",
                                 (kind, *s))}


def since(u, kind, name=None):
    """Kaynağın bu hesaba geçtiği an. Alan adı silinip başka müşteriye açıldığında yeni sahip, eski sahibin işlerini
    (içinde şifre olabilir), posta ve FTP kayıtlarını görmemeli. Yöneticide 0. Ad verilmezse {ad: an}."""
    s = scope(u)
    if s is None:
        return 0
    marks = ",".join("?" * len(s))
    got = {r["name"]: r["created"] or 0 for r in q(f"SELECT name, created FROM owned WHERE kind = ? AND account_id IN ({marks})", (kind, *s))}
    return got if name is None else got.get(name, int(time.time()))


def my_jobs(u, jobs):
    if is_admin(u):
        return list(jobs)
    own = since(u, "site")
    return [j for j in jobs if j.get("domain") in own and j["started"] >= own[j["domain"]]]


def visible(u, kind, items, key="domain"):
    allowed = names(u, kind)
    if allowed is None:
        return list(items)
    return [x for x in items if (x.get(key) if isinstance(x, dict) else x) in allowed]


def resources(aid):
    return q("SELECT * FROM owned WHERE account_id = ? ORDER BY kind DESC, name", (aid,))


def children(aid):
    return q("SELECT * FROM admins WHERE parent_id = ? ORDER BY username", (aid,))


def manageable(u, target):
    """u bu hesabı yönetebilir mi? (kendisi hariç)"""
    if not target or target["id"] == uid(u) or (target["role"] or "admin") == "admin":
        return False
    if is_admin(u):
        return True
    return role(u) == "reseller" and target["parent_id"] == uid(u)


def accounts_for(u):
    if is_admin(u):
        return q("SELECT * FROM admins WHERE role IN ('reseller','customer') ORDER BY role DESC, username")
    if role(u) == "reseller":
        return children(uid(u))
    return []


# ---------------- kota paylaştırma ----------------

def separate(acc):
    """Web ve e-posta alanı ayrı mı (hesapta ayrı e-posta kotası var mı)?"""
    return acc is not None and bool(acc["mail_mb"] if "mail_mb" in acc.keys() else 0)


def allocated(aid, skip=None):
    """Hesabın dağıttığı miktarlar. skip=(kind,name) veya ('account', id) hesaplamadan çıkarılır.
    disk: web payları (ayrı e-posta yoksa e-posta payları da), mail: ayrı e-posta havuzundan verilenler."""
    sep = separate(get(aid))
    disk = mail = sites = boxes = 0
    for r in resources(aid):
        if skip == (r["kind"], r["name"]):
            continue
        if r["kind"] == "site":
            disk += r["quota_mb"] or 0
            sites += 1
        else:
            if sep:
                mail += r["quota_mb"] or 0
            else:
                disk += r["quota_mb"] or 0
            boxes += r["count"] or 0
    for c in children(aid):
        if skip == ("account", c["id"]):
            continue
        disk += c["disk_mb"] or 0
        if sep:
            mail += c["mail_mb"] or 0
        else:
            disk += c["mail_mb"] or 0
        sites += c["max_sites"] or 0
        boxes += c["max_mailboxes"] or 0
    return {"disk": disk, "mail": mail, "sites": sites, "boxes": boxes}


def mail_share(acc, mb):
    """E-posta kotası hangi havuzdan düşer: fits() için {'mail': mb} ya da {'disk': mb}."""
    return {"mail": mb} if separate(acc) else {"disk": mb}


def box_cap(acc):
    """Hesabın posta kutusu başına kotası (MB); 0 = sınır yok."""
    return int((acc["mailbox_mb"] if acc is not None and "mailbox_mb" in acc.keys() else 0) or 0)


def _count(v, what):
    """Veritabanı ve FTP hesabı hakkı; 0 = sınırsız (bayinin müşterisinde yine bayinin toplam hakkı geçerli)."""
    try:
        v = int(v or 0)
    except (TypeError, ValueError):
        raise AccountError(f"geçersiz {what} sayısı")
    if not 0 <= v <= 1000:
        raise AccountError(f"{what} sayısı 0 ile 1000 arasında olmalı")
    return v


def limits(domain, col="max_dbs"):
    """Sitenin sahibinin ve bayisinin veritabanı (max_dbs) ya da FTP hesabı (max_ftp) hakları; helper sayımı kilit altında bununla yapar."""
    aid, out = owner("site", domain), []
    acc = get(aid) if aid else None
    while acc is not None and (acc["role"] or "admin") != "admin" and len(out) < 10:
        if acc[col]:
            ids = [acc["id"]] + [c["id"] for c in children(acc["id"])]
            out.append({"max": acc[col], "sites": [r["name"] for i in ids for r in resources(i) if r["kind"] == "site"]})
        acc = get(acc["parent_id"]) if acc["parent_id"] else None
    return out


def right(domain, what):
    """Sayfada gösterilen (kullanılan, hak); what: dbs | ftp. Hak sınırsızsa None."""
    aid = owner("site", domain)
    acc = get(aid) if aid else None
    return (summary(acc)[what], acc["max_" + what]) if acc is not None and acc["max_" + what] else None


def _capped(params, cap, quota_mb=None):
    """mail_domain_add/edit parametrelerine kutu başı sınırı ekle (alan adı kotasını aşamaz)."""
    if cap:
        qmb = params.get("quota_mb") or quota_mb
        c = min(cap, int(qmb)) if qmb else cap
        params["max_quota_mb"] = c
        params["def_quota_mb"] = c
    return params


def _mailbox_mb(v):
    try:
        v = int(v or 0)
    except (TypeError, ValueError):
        raise AccountError("geçersiz posta kutusu başına kota")
    if v < 0 or v > MAX_MB or 0 < v < 10:
        raise AccountError("posta kutusu başına kota en az 10 MB olmalı (0 = sınır yok)")
    return v


def check_box_quota(acc, quota_mb):
    """Müşterinin posta kutusuna verdiği kota paketteki kişi başı kotayı aşamaz (0 = sınırsız da olamaz)."""
    if acc is None:
        return
    cap = box_cap(acc)
    try:
        v = int(quota_mb)
    except (TypeError, ValueError):
        raise AccountError("geçersiz kota")
    if not cap:
        if v <= 0:
            raise AccountError("posta kutusu kotası en az 1 MB olmalı")
        return
    if v <= 0 or v > cap:
        raise AccountError(f"posta kutusu kotası 1 - {cap} MB arasında olmalı (paketinizde posta kutusu başına {cap} MB)")


def _boxes_to_cap(acc, old, new):
    """Kutu başı sınır değişince hesabın posta kutularını yeni sınıra çek. Önce hepsi kontrol edilir,
    kullanımı yeni sınırı aşan kutu varsa hiçbir şey değişmeden AccountError."""
    doms = [r["name"] for r in resources(acc["id"]) if r["kind"] == "maildomain"]
    todo = []
    for d in doms:
        for b in call("mail_mailboxes", domain=d):
            qmb, used = (b["quota"] or 0) // 1048576, -(-(b["quota_used"] or 0) // 1048576)
            if new and used > new:
                raise AccountError(f"{b['username']} posta kutusu {used} MB kullanıyor; posta kutusu başına kota {new} MB "
                                   f"olamaz. Önce bu kutudan en az {used - new} MB e-posta silin")
            if new and (qmb == 0 or qmb > new or (old and qmb == old and new > old)):
                todo.append((d, b["username"], new))
    return todo


def _shrink_boxes(mds, kids, limit):
    """Posta kutusu hakkı `limit`e düşerken e-posta alan adlarının kutu haklarını yeniden dağıt.
    Her alan adı en az var olan kutu sayısı kadar (en az 1) hak alır; artan, eski haklarına kadar sırayla
    geri verilir. Var olan kutular sığmazsa AccountError. {alan adı: yeni kutu hakkı} (değişenler) döner."""
    kid_boxes = sum(c["max_mailboxes"] or 0 for c in kids)
    used = {}
    for r in mds:
        try:
            used[r["name"]] = len(call("mail_mailboxes", domain=r["name"]) or [])
        except (RuntimeError, OSError) as e:
            raise AccountError(f"{r['name']} posta kutuları okunamadı: {e}")
    total = sum(used.values())
    new = {n: max(1, c) for n, c in used.items()}
    if kid_boxes + sum(new.values()) > limit:
        extra = f" ve alt hesaplara {kid_boxes} posta kutusu hakkı dağıtılmış" if kid_boxes else ""
        bos = " (posta kutusu olmayan her e-posta alan adı da 1 hak tutar)" if sum(new.values()) > total else ""
        raise AccountError(f"posta kutusu sayısı {limit} olamaz: hesapta şu an {total} posta kutusu var{extra}{bos}. "
                           f"Önce en az {max(1, kid_boxes + sum(new.values()) - limit)} posta kutusunu silin")
    spare = limit - kid_boxes - sum(new.values())
    for r in mds:
        add = min(spare, max(0, (r["count"] or 0) - new[r["name"]]))
        new[r["name"]] += add
        spare -= add
    return {r["name"]: new[r["name"]] for r in mds if new[r["name"]] != (r["count"] or 0)}


def fits(acc, disk=0, sites=0, boxes=0, skip=None, mail=0):
    """acc hesabına (yeni/değişen) bir pay sığar mı? Sığmazsa AccountError."""
    if acc is None or (acc["role"] or "admin") == "admin":
        return
    if not separate(acc):
        disk, mail = disk + mail, 0
    a = allocated(acc["id"], skip)
    for have, add, limit, label, unit in ((a["sites"], sites, acc["max_sites"], "site hakkı", ""),
                                          (a["boxes"], boxes, acc["max_mailboxes"], "posta kutusu hakkı", ""),
                                          (a["disk"], disk, acc["disk_mb"], "web disk kotası" if separate(acc) else "disk kotası", " MB"),
                                          (a["mail"], mail, acc["mail_mb"] if separate(acc) else 0, "e-posta disk kotası", " MB")):
        if limit and have + add > limit:
            raise AccountError(f"{acc['username']} hesabının {label} yetmiyor: kullanılan {have}{unit}, "
                               f"istenen {add}{unit}, toplam hak {limit}{unit} (boş {max(0, limit - have)}{unit})")


def live():
    """Sunucudaki sitelerin ve e-posta alan adlarının güncel hali; birden çok summary() aynı listeyi paylaşır."""
    out = []
    for action in ("site_list", "mail_domains"):
        try:
            out.append({x["domain"]: x for x in call(action)})
        except (RuntimeError, OSError):
            out.append({})
    return out


def summary(acc, lv=None):
    """Kullanım özeti: dağıtılan paylar + gerçek kullanım (site dosyaları/DB + posta)."""
    a = allocated(acc["id"])
    res = resources(acc["id"])
    used = 0
    lv = lv or live()
    sites, mdoms = lv
    items = []
    for r in res:
        if r["kind"] == "site":
            s = sites.get(r["name"], {})
            u = s.get("usage") if s.get("usage") is not None else s.get("disk", 0)
            items.append({"kind": "site", "name": r["name"], "quota_mb": r["quota_mb"], "used": u or 0,
                          "over": s.get("over_quota", False), "exists": bool(s), "ssl": s.get("ssl"),
                          "suspended": s.get("suspended"), "dbs": s.get("dbs") or 0, "ftp": s.get("ftp") or 0})
        else:
            m = mdoms.get(r["name"], {})
            u = m.get("quota_used", 0)
            items.append({"kind": "maildomain", "name": r["name"], "quota_mb": r["quota_mb"], "used": u,
                          "count": r["count"], "mailboxes": m.get("mailboxes", 0), "exists": bool(m),
                          "over": False})
        used += items[-1]["used"] or 0
    kids = []
    for c in children(acc["id"]):
        cs = summary(c, lv)
        used += cs["used"]
        kids.append(cs)
    dbs = sum(x.get("dbs", 0) for x in items) + sum(k["dbs"] for k in kids)
    ftp = sum(x.get("ftp", 0) for x in items) + sum(k["ftp"] for k in kids)
    return {"acc": acc, "alloc": a, "used": used, "items": items, "children": kids, "dbs": dbs, "ftp": ftp}


# ---------------- normal müşteri: otomatik site kotası ----------------
# Bayi olmayan, disk limiti olan müşteride site kotası elle ayarlanmaz: paketten e-posta alan adlarına
# ayrılan kota düşüldükten sonra kalan alan sitelere eşit bölünür. E-posta kotasını değiştirmek serbesttir;
# site kotası buna göre kendiliğinden küçülür/büyür (sitenin mevcut kullanımının altına inemez).

def flexible(acc):
    return acc is not None and acc["role"] == "customer" and bool(acc["disk_mb"])


def notify_for(acc):
    """Kota uyarılarının gideceği adresler: hesabın kendisi + bayisi."""
    out = []
    while acc is not None and (acc["role"] or "admin") != "admin":
        if acc["email"] and acc["email"] not in out:
            out.append(acc["email"])
        acc = get(acc["parent_id"]) if acc["parent_id"] else None
    return out[:5]


def _site_usage_mb():
    try:
        return {x["domain"]: -(-int(x.get("usage") if x.get("usage") is not None else x.get("disk") or 0)
                                // 1048576) for x in call("site_list")}
    except (RuntimeError, OSError):
        return {}


def plan(acc, disk=None, mail_change=None, new_site=None, drop=None, mail_mb=None, drop_sites=()):
    """Normal müşterinin site kotalarını hesapla. Sığmazsa AccountError. {site: kota_mb}
    Ayrı e-posta alanı varsa (mail_mb > 0) siteler web diskinin tamamını paylaşır, e-posta kotaları
    e-posta diskine sığmalıdır."""
    disk = acc["disk_mb"] if disk is None else disk
    mail_mb = (acc["mail_mb"] or 0) if mail_mb is None else mail_mb
    res = resources(acc["id"])
    mail = {r["name"]: r["quota_mb"] or 0 for r in res if r["kind"] == "maildomain"}
    sites = [r["name"] for r in res if r["kind"] == "site" and r["name"] not in drop_sites]
    if drop:
        if drop[0] == "site" and drop[1] in sites:
            sites.remove(drop[1])
        else:
            mail.pop(drop[1], None)
    if mail_change:
        mail[mail_change[0]] = mail_change[1]
    if new_site and new_site not in sites:
        sites.append(new_site)
    mtotal = sum(mail.values())
    if mail_mb:
        if mtotal > mail_mb:
            raise AccountError(f"e-posta diski yetmiyor: paketteki e-posta alanı {mail_mb} MB, "
                               f"e-posta alan adlarına istenen toplam {mtotal} MB")
        mtotal = 0
    if not sites:
        if mtotal > disk:
            raise AccountError(f"paket diski yetmiyor: paket {disk} MB, e-postaya istenen {mtotal} MB")
        return {}
    share = (disk - mtotal) // len(sites)
    if share < 50:
        raise AccountError(f"paket diski yetmiyor: paket {disk} MB, e-postaya ayrılan {mtotal} MB; "
                           f"her siteye en az 50 MB kalmalı (şu an site başına {max(share, 0)} MB kalıyor)")
    usage = _site_usage_mb()
    for name in sites:
        used = usage.get(name, 0)
        if used > share:
            raise AccountError(f"{name} şu an {used} MB kullanıyor; bu değişiklikle site kotası {share} MB'a "
                               "düşerdi. Önce sitede yer aç (eski yedekler, gereksiz dosyalar)")
    return {name: share for name in sites}


def apply_plan(acc, pl):
    to = notify_for(acc)
    for name, qmb in pl.items():
        q("UPDATE owned SET quota_mb = ? WHERE kind = 'site' AND name = ?", (qmb, name))
        try:
            call("site_quota_set", domain=name, quota_mb=qmb, notify=to)
        except (RuntimeError, OSError):
            pass


def rebalance(acc):
    """Kaynak silindikten / atandıktan sonra (yer açılır) site kotalarını yeniden dağıt."""
    if not flexible(acc):
        return
    try:
        apply_plan(acc, plan(acc))
    except AccountError:
        pass


def sync_notify(acc):
    to = notify_for(acc)
    for r in resources(acc["id"]):
        if r["kind"] == "site":
            try:
                call("site_quota_set", domain=r["name"], quota_mb=r["quota_mb"] or 0, notify=to)
            except (RuntimeError, OSError):
                pass


# ---------------- hesaplar ----------------

def _limits(disk_mb, max_sites, max_boxes, by_admin):
    vals = []
    for v, name, hi in ((disk_mb, "disk kotası", MAX_MB), (max_sites, "site sayısı", 10000),
                        (max_boxes, "posta kutusu sayısı", 100000)):
        try:
            v = int(v or 0)
        except (TypeError, ValueError):
            raise AccountError(f"geçersiz {name}")
        if v < 0 or v > hi:
            raise AccountError(f"{name} 0 ile {hi} arasında olmalı")
        if v == 0 and not by_admin:
            raise AccountError(f"{name} için sınırsız yalnızca yönetici tarafından verilebilir")
        vals.append(v)
    return vals


def strong(pw):
    return isinstance(pw, str) and len(pw) >= 12 and any(c.isdigit() for c in pw) and any(c.isalpha() for c in pw)


def gen_password():
    return secrets.token_urlsafe(12) + "7a"


def _mail_mb(v):
    try:
        v = int(v or 0)
    except (TypeError, ValueError):
        raise AccountError("geçersiz e-posta disk kotası")
    if v < 0 or v > MAX_MB:
        raise AccountError("e-posta disk kotası geçersiz")
    if 0 < v < 100:
        raise AccountError("e-posta disk kotası en az 100 MB olmalı (0 = web ile ortak)")
    return v


_TREE, _TREE_GUARD = {}, threading.Lock()


def _tree_lock(acc):
    """Bayi ağacı başına kilit: "hak yetiyor mu" denetimi ile kaydın yazılması arasına ikinci istek giremez."""
    with _TREE_GUARD:
        return _TREE.setdefault(acc["parent_id"] or acc["id"], threading.RLock())


def _serial(fn):
    """fn(actor, hesap, ...) aynı ağaçta sırayla çalışır ve hesabın güncel satırını görür (hesap None olabilir)."""
    @functools.wraps(fn)
    def wrap(actor, acc, *a, **k):
        if acc is None or (acc["role"] or "admin") == "admin":
            return fn(actor, acc, *a, **k)
        with _tree_lock(acc):
            acc = get(acc["id"])
            if acc is None:
                raise AccountError("hesap bulunamadı")
            return fn(actor, acc, *a, **k)
    return wrap


def create(actor, username, *a, **k):
    """Hesap açar: (hesap, üretilen şifre ya da None)."""
    me = None if is_admin(actor) else get(uid(actor))
    with _tree_lock(me) if me else contextlib.nullcontext():
        return _create(actor, username, *a, **k)


def _create(actor, username, email="", name="", password=None, role_="customer", disk_mb=0,
           max_sites=0, max_mailboxes=0, note="", mail_mb=0, services=None, mailbox_mb=0, max_dbs=0, max_ftp=0):
    username = (username or "").strip().lower()
    if not USER_RE.fullmatch(username):
        raise AccountError("kullanıcı adı 3-32 karakter: küçük harfle başlar, harf/rakam . _ -")
    if by_name(username):
        raise AccountError("bu kullanıcı adı zaten var")
    email = (email or "").strip().lower()[:190]
    if email and not EMAIL_RE.fullmatch(email):
        raise AccountError("geçersiz e-posta adresi")
    if role_ not in ("customer", "reseller"):
        raise AccountError("geçersiz hesap türü")
    if role_ == "reseller" and not is_admin(actor):
        raise AccountError("bayi hesabını yalnızca yönetici açabilir")
    if role(actor) == "customer":
        raise AccountError("yetki yok")
    disk_mb, max_sites, max_mailboxes = _limits(disk_mb, max_sites, max_mailboxes, is_admin(actor))
    mail_mb = _mail_mb(mail_mb)
    mailbox_mb = _mailbox_mb(mailbox_mb)
    max_dbs, max_ftp = _count(max_dbs, "veritabanı"), _count(max_ftp, "FTP hesabı")
    if mail_mb and not disk_mb:
        raise AccountError("ayrı e-posta alanı için web disk kotası da belirtilmeli")
    parent = None if is_admin(actor) else get(uid(actor))
    services = norm_services(services, parent)
    fits(parent, disk_mb, max_sites, max_mailboxes, mail=mail_mb)
    gen = None
    if not password:
        password = gen = gen_password()
    elif not strong(password):
        raise AccountError("şifre en az 12 karakter olmalı, harf ve rakam içermeli")
    now = int(time.time())
    try:
        q("INSERT INTO admins(username, pw_hash, totp_secret, created, totp_last, role, parent_id, email, name, "
          "disk_mb, max_sites, max_mailboxes, suspended, totp_on, note, mail_mb, services, mailbox_mb, max_dbs, max_ftp) "
          "VALUES(?,?,?,?,0,?,?,?,?,?,?,?,0,0,?,?,?,?,?,?)",
          (username, ph.hash(password), pyotp.random_base32(), now, role_, parent["id"] if parent else None,
           email, (name or "")[:120], disk_mb, max_sites, max_mailboxes, (note or "")[:500], mail_mb, services,
           mailbox_mb, max_dbs, max_ftp))
    except sqlite3.IntegrityError:   # aynı ad aynı anda başka bir istekte açıldı
        raise AccountError("bu kullanıcı adı zaten var")
    return by_name(username), gen


@_serial
def update(actor, target, disk_mb=None, max_sites=None, max_mailboxes=None, email=None, name=None,
           note=None, mail_mb=None, services=None, mailbox_mb=None, drop_sites=None, max_dbs=None, max_ftp=None):
    """drop_sites: paket değişikliğiyle birlikte silinecek siteler. Yeni paket bu siteler yokmuş gibi
    denetlenir; sığmıyorsa hiçbir şey silinmez. max_dbs ve max_ftp mevcut sayının altına inebilir: var olanlar durur, yenisi açılmaz. Sığıyorsa siteler silinir (arşivlenir) ve paket uygulanır."""
    if not manageable(actor, target):
        raise AccountError("bu hesabı yönetme yetkin yok")
    drop = sorted({norm_domain(x) for x in (drop_sites or []) if str(x).strip()})
    for d_ in drop:
        if owner("site", d_) != target["id"]:
            raise AccountError(f"{d_} bu hesabın sitesi değil")
    cur_sv = (target["services"] if "services" in target.keys() else None) or "web,mail"
    sv = cur_sv if services is None else norm_services(services, get(target["parent_id"]) if target["parent_id"] else None)
    if sv != cur_sv:
        # kapsamdan çıkarılan hizmette kaynak varsa (veri kaybı olmasın diye) değiştirilmez
        res_k = {r["kind"] for r in resources(target["id"]) if not (r["kind"] == "site" and r["name"] in drop)}
        for c in children(target["id"]):
            res_k |= {r["kind"] for r in resources(c["id"])}
        if "web" not in sv and "site" in res_k:
            raise AccountError("hesapta site varken yalnızca e-posta kapsamına geçilemez: önce siteleri kaldırın")
        if "mail" not in sv and "maildomain" in res_k:
            raise AccountError("hesapta e-posta alan adı varken yalnızca web kapsamına geçilemez: önce e-posta alan adlarını kaldırın")
    d = target["disk_mb"] if disk_mb is None else disk_mb
    s = target["max_sites"] if max_sites is None else max_sites
    b = target["max_mailboxes"] if max_mailboxes is None else max_mailboxes
    d, s, b = _limits(d, s, b, is_admin(actor))
    m = _mail_mb(target["mail_mb"] if mail_mb is None else mail_mb)
    if m and not d:
        raise AccountError("ayrı e-posta alanı için web disk kotası da belirtilmeli")
    old_cap = box_cap(target)
    cap = old_cap if mailbox_mb is None else _mailbox_mb(mailbox_mb)
    dbs_ = (target["max_dbs"] or 0) if max_dbs is None else _count(max_dbs, "veritabanı")
    ftp_ = (target["max_ftp"] or 0) if max_ftp is None else _count(max_ftp, "FTP hesabı")
    box_todo = _boxes_to_cap(target, old_cap, cap) if cap != old_cap else []
    # alt sınır: hesabın zaten dağıttığı paylar (yeni web/e-posta ayrımına göre)
    res = [r for r in resources(target["id"]) if not (r["kind"] == "site" and r["name"] in drop)]
    kids = children(target["id"])
    flex = target["role"] == "customer" and bool(d)
    # normal müşteride tek e-posta alan adı varsa onun kotası paketteki e-posta diskini izler
    mds = [r for r in res if r["kind"] == "maildomain"]
    # yalnızca e-posta hesabında (ortak disk) tek alan adının kotası paketin diskini izler
    mail_only = "web" not in sv
    auto_md = mds[0] if flex and (m or mail_only) and len(mds) == 1 else None
    md_q = m or d
    mail_used = sum(r["quota_mb"] or 0 for r in mds if r is not auto_md) + sum(c["mail_mb"] or 0 for c in kids)
    web_used = sum(r["quota_mb"] or 0 for r in res if r["kind"] == "site") + sum(c["disk_mb"] or 0 for c in kids)
    alloc = allocated(target["id"])
    if drop:
        dq = sum(r["quota_mb"] or 0 for r in resources(target["id"]) if r["kind"] == "site" and r["name"] in drop)
        alloc = dict(alloc, sites=alloc["sites"] - len(drop), disk=alloc["disk"] - dq)
    a = {"disk": web_used if m else web_used + mail_used, "sites": alloc["sites"], "boxes": alloc["boxes"]}
    # posta kutusu hakkı düşüyorsa: alan adlarına ayrılmış ama kullanılmayan kutu hakları geri alınır,
    # yalnızca gerçekten var olan posta kutuları sınırı aşarsa reddedilir
    box_counts = {}
    if b and a["boxes"] > b:
        box_counts = _shrink_boxes(mds, kids, b)
        a["boxes"] = b
    if m and mail_used > m:
        raise AccountError(f"e-posta disk kotası {m} MB olamaz: e-posta alan adlarına şu an {mail_used} MB ayrılmış")
    pl = plan(target, disk=d, mail_mb=m, mail_change=(auto_md["name"], md_q) if auto_md else None,
              drop_sites=drop) if flex else None
    for want, have, label in ((d, a["disk"], "disk kotası"), (s, a["sites"], "site sayısı"),
                              (b, a["boxes"], "posta kutusu sayısı")):
        if flex and label == "disk kotası":
            continue
        if want and have > want:
            raise AccountError(f"{label} {want} olamaz: hesap şu an {have} kullanıyor/dağıtmış")
    if target["parent_id"]:
        fits(get(target["parent_id"]), d, s, b, skip=("account", target["id"]), mail=m)
    email = target["email"] if email is None else email.strip().lower()[:190]
    if email and not EMAIL_RE.fullmatch(email):
        raise AccountError("geçersiz e-posta adresi")
    if drop:
        # denetim geçti: siteler şimdi silinir, paket güncel durumla baştan uygulanır
        for d_ in drop:
            remove_site(actor, target, d_)
        return update(actor, get(target["id"]), disk_mb, max_sites, max_mailboxes, email, name, note,
                      mail_mb, services, mailbox_mb, max_dbs=max_dbs, max_ftp=max_ftp)
    # sınır düşüyorsa kutular önce küçültülür (mailcow, kutusu sınırı aşan alan adını düşürmez)
    shrink = [x for x in box_todo if not old_cap or x[2] < old_cap]
    for dom_, user_, qmb_ in shrink:
        call("mail_mailbox_edit", username=user_, domain=dom_, quota_mb=qmb_)
    for dom_, cnt_ in box_counts.items():
        if auto_md and dom_ == auto_md["name"]:
            continue  # aşağıda paketle birlikte ayarlanır
        call("mail_domain_edit", domain=dom_, mailboxes=cnt_)
        q("UPDATE owned SET count = ? WHERE kind = 'maildomain' AND name = ?", (cnt_, dom_))
    if auto_md and (auto_md["quota_mb"] != md_q or (b and auto_md["count"] != b) or cap != old_cap):
        cnt = b or auto_md["count"] or 0
        params = _capped({"domain": auto_md["name"], "quota_mb": md_q}, cap)
        if cnt:
            params["mailboxes"] = cnt
        try:
            call("mail_domain_edit", **params)
        except (RuntimeError, OSError) as e:
            raise AccountError(f"e-posta alanı {md_q} MB yapılamadı: {e}")
        q("UPDATE owned SET quota_mb = ?, count = ? WHERE kind = 'maildomain' AND name = ?", (md_q, cnt, auto_md["name"]))
    if cap != old_cap:
        for r in mds:
            if r is auto_md:
                continue
            qd = r["quota_mb"] or 0
            call("mail_domain_edit", **(_capped({"domain": r["name"]}, cap, qd) if cap else
                                        {"domain": r["name"], "max_quota_mb": qd} if qd else {"domain": r["name"]}))
        for x in box_todo:
            if x not in shrink:
                call("mail_mailbox_edit", username=x[1], domain=x[0], quota_mb=x[2])
    name_v = target["name"] if name is None else name
    note_v = target["note"] if note is None else note
    q("UPDATE admins SET disk_mb=?, max_sites=?, max_mailboxes=?, email=?, name=?, note=?, mail_mb=?, services=?, "
      "mailbox_mb=?, max_dbs=?, max_ftp=? WHERE id=?", (d, s, b, email, (name_v or "")[:120], (note_v or "")[:500], m, sv, cap, dbs_, ftp_, target["id"]))
    acc = get(target["id"])
    if pl is not None:
        apply_plan(acc, pl)
    if email != target["email"]:
        sync_notify(acc)
        for c in children(acc["id"]):
            sync_notify(c)
    return acc


def set_password(actor, target, password=None):
    if not manageable(actor, target):
        raise AccountError("bu hesabı yönetme yetkin yok")
    gen = None
    if not password:
        password = gen = gen_password()
    elif not strong(password):
        raise AccountError("şifre en az 12 karakter olmalı, harf ve rakam içermeli")
    q("UPDATE admins SET pw_hash = ? WHERE id = ?", (ph.hash(password), target["id"]))
    q("DELETE FROM sessions WHERE admin_id = ?", (target["id"],))
    q("DELETE FROM pw_reset WHERE account_id = ?", (target["id"],))
    return gen


def totp_off(aid):
    """Müşteri ya da bayi hesabının 2FA'sını kapatır; eski anahtar ve kurtarma kodları geçersiz olur."""
    q("UPDATE admins SET totp_on = 0, totp_secret = ?, pending_totp = NULL, recovery = NULL, totp_last = 0 WHERE id = ? AND role IN ('customer','reseller')",
      (pyotp.random_base32(), aid))


def reset_2fa(actor, target):
    """Telefonunu kaybeden müşteri için: yalnızca hesabı yönetebilen (yönetici ya da bayisi)."""
    if not manageable(actor, target):
        raise AccountError("bu hesabı yönetme yetkin yok")
    if not target["totp_on"]:
        raise AccountError("bu hesapta 2FA zaten kapalı")
    totp_off(target["id"])


# ---------------- şifremi unuttum ----------------

RESET_TTL = 1800


def reset_find(text):
    """Kullanıcı adı ya da kayıtlı e-postaya uyan müşteri/bayi hesapları. Yöneticiler, askıdakiler ve taşınanlar hariç."""
    text = (text or "").strip().lower()[:190]
    if not text:
        return []
    return [a for a in q("SELECT * FROM admins WHERE (username = ? OR email = ?) AND role IN ('customer','reseller') ORDER BY id LIMIT 5", (text, text))
            if a["email"] and not a["suspended"] and not a["moved_to"]]


def reset_create(acc):
    """Tek kullanımlık anahtar; hesap başına saatte en fazla 3 (sınır dolduysa None)."""
    now = int(time.time())
    q("DELETE FROM pw_reset WHERE created < ?", (now - 3600,))
    if q("SELECT COUNT(*) AS n FROM pw_reset WHERE account_id = ?", (acc["id"],), one=True)["n"] >= 3:
        return None
    tok = secrets.token_urlsafe(32)
    q("INSERT INTO pw_reset(token_hash, account_id, created, expires) VALUES(?,?,?,?)", (_h(tok), acc["id"], now, now + RESET_TTL))
    return tok


def reset_use(tok, password):
    """Anahtar geçerliyse şifreyi değiştirir, bütün oturumları kapatır ve hesabı döner. 2FA açıksa açık kalır."""
    if not strong(password):
        raise AccountError("Şifre en az 12 karakter olmalı, harf ve rakam içermeli")
    # silme ve okuma tek adımda: aynı bağlantı iki istekte birden kullanılamaz
    rows = q("DELETE FROM pw_reset WHERE token_hash = ? AND expires > ? RETURNING account_id", (_h(str(tok)[:100]), int(time.time())))
    acc = get(rows[0]["account_id"]) if rows else None
    if not acc or acc["suspended"] or acc["moved_to"] or (acc["role"] or "admin") == "admin":
        raise AccountError("Bağlantı geçersiz, kullanılmış ya da süresi dolmuş. Yenisini iste.")
    q("UPDATE admins SET pw_hash = ? WHERE id = ?", (ph.hash(password), acc["id"]))
    q("DELETE FROM sessions WHERE admin_id = ?", (acc["id"],))
    q("DELETE FROM pw_reset WHERE account_id = ?", (acc["id"],))
    return acc


@_serial
def suspend(actor, target, flag, note=""):
    if not manageable(actor, target):
        raise AccountError("bu hesabı yönetme yetkin yok")
    errs = []
    # 1: hesabın kendisi askıya alındı, 2: bayisiyle birlikte kapandı (bayi açılınca yalnızca bunlar açılır)
    kids = [c for c in children(target["id"]) if (not c["suspended"] if flag else c["suspended"] == 2)]
    for acc in [target] + kids:
        q("UPDATE admins SET suspended = ? WHERE id = ?",
          ((1 if acc["id"] == target["id"] else 2) if flag else 0, acc["id"]))
        if flag:
            q("DELETE FROM sessions WHERE admin_id = ?", (acc["id"],))
        for r in resources(acc["id"]):
            try:
                if r["kind"] == "site":
                    call("site_suspend", domain=r["name"], suspended=bool(flag),
                         note=note or ("Hesap askıya alındı" if flag else ""))
                else:
                    call("mail_domain_edit", domain=r["name"], active=not flag)
            except (RuntimeError, OSError) as e:
                errs.append(f"{r['name']}: {e}")
    return errs


def mark_moved(actor, target, url):
    """Hesap başka bir Hostpanel'e taşındı: girişte buradaki eski kopya yerine yeni panelin adresi gösterilir.
    Boş adres işareti kaldırır. Bayinin müşterileri de birlikte işaretlenir."""
    if not is_admin(actor) or not manageable(actor, target):
        raise AccountError("bu işlem için yönetici yetkisi gerekir")
    url = (url or "").strip().rstrip("/").lower()
    if url and not re.fullmatch(r"https://[a-z0-9]([a-z0-9.-]{0,250}[a-z0-9])?(:\d{1,5})?", url):
        raise AccountError("yeni panelin adresi https://panel.ornek.com biçiminde olmalı")
    for acc in [target] + list(children(target["id"])):
        q("UPDATE admins SET moved_to = ? WHERE id = ?", (url, acc["id"]))
        if url:
            q("DELETE FROM sessions WHERE admin_id = ?", (acc["id"],))
    return url


def drop_row(aid):
    """Hesap satırını ona bağlı her şeyle birlikte siler (numara yeniden kullanılabilir, iz kalmasın)."""
    q("DELETE FROM sessions WHERE admin_id = ?", (aid,))
    q("DELETE FROM sso_tokens WHERE account_id = ?", (aid,))
    q("DELETE FROM pw_reset WHERE account_id = ?", (aid,))
    q("DELETE FROM api_keys WHERE account_id = ?", (aid,))
    q("DELETE FROM owned WHERE account_id = ?", (aid,))
    q("DELETE FROM admin_keys WHERE admin_id = ?", (aid,))
    q("DELETE FROM key_pending WHERE admin_id = ?", (aid,))
    q("DELETE FROM admins WHERE id = ?", (aid,))


@_serial
def delete(actor, target, delete_data=True):
    if not manageable(actor, target):
        raise AccountError("bu hesabı yönetme yetkin yok")
    if children(target["id"]):
        raise AccountError("önce bu bayinin müşteri hesaplarını sil veya başka hesaba taşı")
    errs = []
    for r in resources(target["id"]):
        if delete_data:
            try:
                if r["kind"] == "site":
                    call("site_delete", _timeout=600, domain=r["name"], delete_files=True, delete_dbs=True)
                else:
                    call("mail_domain_delete", domain=r["name"])
            except (RuntimeError, OSError) as e:
                errs.append(f"{r['name']}: {e}")
                continue
        q("DELETE FROM owned WHERE kind = ? AND name = ?", (r["kind"], r["name"]))
    if errs:
        raise AccountError("bazı kaynaklar silinemedi, hesap korunuyor: " + "; ".join(errs))
    drop_row(target["id"])


# ---------------- kaynaklar (site / e-posta alan adı) ----------------

def _all_names():
    out = set()
    try:
        for s in call("site_list"):
            out.add(s["domain"])
            out |= set(s.get("alias_names") or [])
    except (RuntimeError, OSError):
        pass
    try:
        out |= {m["domain"] for m in call("mail_domains")}
    except (RuntimeError, OSError):
        pass
    out |= {r["name"] for r in q("SELECT name FROM owned")}
    try:
        from core import PANEL_DOMAIN
        if PANEL_DOMAIN:
            out.add(PANEL_DOMAIN)
    except ImportError:
        pass
    return out


def _related(a, b):
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def claimable(actor, acc, domain, kind):
    """Yönetici olmayanlar başkasına ait bir alan adını veya onun alt/üst alan adını alamaz;
    e-posta alan adı kendi sitelerinden biri olmalı. Yönetici serbesttir."""
    if is_admin(actor):
        return
    mine = {r["name"] for r in resources(acc["id"])}
    try:
        for s in call("site_list"):
            if s["domain"] in mine:
                mine |= set(s.get("alias_names") or [])
    except (RuntimeError, OSError):
        pass
    for n in _all_names():
        if n not in mine and _related(domain, n):
            raise AccountError(f"{domain} başka bir hesaba ait bir alan adıyla ({n}) çakışıyor")
    if kind == "maildomain" and domain not in {r["name"] for r in resources(acc["id"]) if r["kind"] == "site"}:
        raise AccountError("e-posta alan adı, hesabındaki sitelerden biri olmalı")


def norm_domain(d):
    d = (d or "").strip().lower().removeprefix("http://").removeprefix("https://").strip("/")
    return d[4:] if d.startswith("www.") else d


def _quota(v, required):
    try:
        v = int(v or 0)
    except (TypeError, ValueError):
        raise AccountError("geçersiz kota")
    if v < 0 or v > MAX_MB:
        raise AccountError("kota geçersiz")
    if required and v < 50:
        raise AccountError("kota en az 50 MB olmalı")
    return v


def target_account(actor, account_id=None):
    """Kaynağın açılacağı hesap: belirtilmişse (yönetilebilir olmalı), değilse kendi hesabı.
    Yönetici kendisi için açarsa None döner (sahipsiz = yöneticinin)."""
    if account_id:
        acc = get(int(account_id))
        if not acc or not (manageable(actor, acc)):
            raise AccountError("hesap bulunamadı")
        return acc
    return None if is_admin(actor) else get(uid(actor))


@_serial
def add_site(actor, acc, domain, php="8.3", quota_mb=0):
    d = norm_domain(domain)
    if acc is not None and acc["suspended"]:
        raise AccountError("hesap askıda")
    if not has_service(acc, "web"):
        raise AccountError("bu pakette web barındırma yok (yalnızca e-posta)")
    flex = flexible(acc)
    quota_mb = 0 if flex else _quota(quota_mb, acc is not None and bool(acc["disk_mb"]))
    claimable(actor, acc, d, "site")
    pl = None
    if flex:
        fits(acc, sites=1)
        pl = plan(acc, new_site=d)
        quota_mb = pl[d]
    elif acc is not None:
        fits(acc, disk=quota_mb, sites=1)
    # müşteri sitelerinde otomatik yedek kapalı başlar: müşteri isterse açar (yedekler kotasından düşer)
    call("site_create", domain=d, php=php, backup_auto=acc is None)
    if acc is not None:
        q("INSERT OR REPLACE INTO owned(kind, name, account_id, quota_mb, count, created) VALUES('site',?,?,?,0,?)",
          (d, acc["id"], quota_mb, int(time.time())))
    if pl:
        apply_plan(acc, pl)
    elif quota_mb or acc is not None:
        try:
            call("site_quota_set", domain=d, quota_mb=quota_mb, notify=notify_for(acc))
        except (RuntimeError, OSError):
            pass
    return d


@_serial
def ensure_services(actor, acc, domain, php="8.3", want=("web", "mail")):
    """Pakete eklenen hizmetin hesabın alan adı için açılması (ör. e-posta paketinden web paketine geçiş):
    `want` içindeki ve paket kapsamındaki hizmette hesabın hiç kaynağı yoksa alan adının sitesi / e-posta
    alanı oluşturulur. Var olan kaynaklara dokunmaz. Oluşturulanları döner ("site:alan", "mail:alan")."""
    d = norm_domain(domain)
    made = []
    kinds = {r["kind"] for r in resources(acc["id"])}
    if "web" in want and has_service(acc, "web") and "site" not in kinds:
        add_site(actor, acc, d, php)
        made.append("site:" + d)
        acc = get(acc["id"])
    if "mail" in want and has_service(acc, "mail") and "maildomain" not in kinds:
        disk = acc["disk_mb"] or 0
        if separate(acc) or "web" not in services_of(acc):
            mq = (acc["mail_mb"] if separate(acc) else disk) or 1024
        else:
            # ortak diskte: sitelere ayrılmamış alan (en az 100 MB)
            used = sum(r["quota_mb"] or 0 for r in resources(acc["id"]))
            mq = max(100, disk - used) if disk else 1024
        add_maildomain(actor, acc, d, mq, acc["max_mailboxes"] or 10)
        made.append("mail:" + d)
    return made


@_serial
def add_maildomain(actor, acc, domain, quota_mb=1024, mailboxes=5, def_quota_mb=None, description=""):
    d = norm_domain(domain)
    if acc is not None and acc["suspended"]:
        raise AccountError("hesap askıda")
    if not has_service(acc, "mail"):
        raise AccountError("bu pakette e-posta hizmeti yok (yalnızca web)")
    quota_mb = _quota(quota_mb, True)
    try:
        mailboxes = int(mailboxes)
    except (TypeError, ValueError):
        raise AccountError("geçersiz posta kutusu sayısı")
    if not 1 <= mailboxes <= 1000:
        raise AccountError("posta kutusu sayısı 1-1000 olmalı")
    claimable(actor, acc, d, "maildomain")
    pl = None
    if flexible(acc):
        fits(acc, boxes=mailboxes)
        pl = plan(acc, mail_change=(d, quota_mb))
    elif acc is not None:
        fits(acc, boxes=mailboxes, **mail_share(acc, quota_mb))
    dq = min(def_quota_mb or max(100, quota_mb // max(1, mailboxes)), quota_mb)
    call("mail_domain_add", **_capped(dict(domain=d, mailboxes=mailboxes, quota_mb=quota_mb,
                                           def_quota_mb=max(10, dq), description=description, verify=True),
                                      box_cap(acc)))
    if acc is not None:
        q("INSERT OR REPLACE INTO owned(kind, name, account_id, quota_mb, count, created) "
          "VALUES('maildomain',?,?,?,?,?)", (d, acc["id"], quota_mb, mailboxes, int(time.time())))
    if pl:
        apply_plan(acc, pl)
    return d


def set_resource(actor, kind, name, quota_mb=None, count=None):
    """Kaynağın kotasını (ve e-posta için kutu sayısını) değiştir; sahibin payına sığmalı."""
    aid = owner(kind, name)
    acc = get(aid) if aid else None
    with _tree_lock(acc) if acc is not None else contextlib.nullcontext():
        _set_resource(actor, kind, name, quota_mb, count)


def _set_resource(actor, kind, name, quota_mb, count):
    r = q("SELECT * FROM owned WHERE kind = ? AND name = ?", (kind, name), one=True)
    if not r:
        if not is_admin(actor):
            raise AccountError("kaynak bulunamadı")
        acc = None
    else:
        acc = get(r["account_id"])
        if not owns(actor, kind, name):
            raise AccountError("yetki yok")
    if kind == "site" and flexible(acc):
        raise AccountError("bu hesapta site kotası paketten otomatik ayarlanır: paket diskinden e-postaya "
                           "ayrılan düşülür, kalanı sitelere verilir. Daha fazla alan için paket diskini artır")
    qmb = _quota(quota_mb if quota_mb is not None else (r["quota_mb"] if r else 0),
                 kind == "maildomain" or (acc is not None and bool(acc["disk_mb"])))
    cnt = int(count if count is not None else (r["count"] if r else 0) or 0)
    if kind == "maildomain" and count is not None and not 1 <= cnt <= 1000:
        # 0 yazılırsa payı boşalır ama sunucudaki kutu hakkı eski değerinde kalırdı
        raise AccountError("posta kutusu sayısı 1-1000 olmalı")
    pl = None
    if flexible(acc):
        fits(acc, boxes=cnt, skip=(kind, name))
        pl = plan(acc, mail_change=(name, qmb))
    elif acc is not None:
        share = {"disk": qmb} if kind == "site" else mail_share(acc, qmb)
        fits(acc, sites=1 if kind == "site" else 0, boxes=cnt if kind != "site" else 0,
             skip=(kind, name), **share)
    if kind == "site":
        params = {"notify": notify_for(acc)} if acc is not None else {}
        call("site_quota_set", domain=name, quota_mb=qmb, **params)
    else:
        params = _capped({"domain": name, "quota_mb": qmb}, box_cap(acc))
        if cnt:
            params["mailboxes"] = cnt
        call("mail_domain_edit", **params)
    if r:
        q("UPDATE owned SET quota_mb = ?, count = ? WHERE kind = ? AND name = ?", (qmb, cnt, kind, name))
    if pl:
        apply_plan(acc, pl)


@_serial
def assign(actor, acc, kind, name, quota_mb=0, count=0):
    """Mevcut (sahipsiz) bir siteyi / e-posta alan adını müşteriye ata (yalnızca yönetici)."""
    if not is_admin(actor):
        raise AccountError("yalnızca yönetici atayabilir")
    if owner(kind, name) is not None:
        raise AccountError("bu kaynak zaten bir hesaba ait")
    quota_mb = _quota(quota_mb, kind == "maildomain")
    pl = None
    if flexible(acc):
        fits(acc, sites=1 if kind == "site" else 0, boxes=count if kind != "site" else 0)
        pl = plan(acc, new_site=name) if kind == "site" else plan(acc, mail_change=(name, quota_mb))
        if kind == "site":
            quota_mb = pl[name]
    else:
        share = {"disk": quota_mb} if kind == "site" else mail_share(acc, quota_mb)
        fits(acc, sites=1 if kind == "site" else 0, boxes=count if kind != "site" else 0, **share)
    q("INSERT INTO owned(kind, name, account_id, quota_mb, count, created) VALUES(?,?,?,?,?,?)",
      (kind, name, acc["id"], quota_mb, count, int(time.time())))
    if pl:
        apply_plan(acc, pl)
    if kind == "site":
        if not pl:   # esnek hesapta site kotasını apply_plan yazdı
            call("site_quota_set", domain=name, quota_mb=quota_mb, notify=notify_for(acc))
    else:
        params = {"domain": name}
        if quota_mb:
            params["quota_mb"] = quota_mb
        if count:
            params["mailboxes"] = count
        _capped(params, box_cap(acc), quota_mb)
        if len(params) > 1:
            call("mail_domain_edit", **params)


def unassign(actor, kind, name):
    if not is_admin(actor):
        raise AccountError("yalnızca yönetici")
    aid = owner(kind, name)
    acc = get(aid) if aid else None
    q("DELETE FROM owned WHERE kind = ? AND name = ?", (kind, name))
    if kind == "site":
        try:
            call("site_quota_set", domain=name, quota_mb=0, notify=[])
        except (RuntimeError, OSError):
            pass
    if acc is not None:
        rebalance(acc)


@_serial
def remove_site(actor, acc, domain):
    """Hesabın sitesini kaldır (faturalama sisteminden, paket düşürmeden önce). Dosyalar ve veritabanı
    dökümleri yönetici için arşive taşınır (yedek klasöründe _deleted), site ve veritabanları kaldırılır."""
    d = norm_domain(domain)
    if not manageable(actor, acc):
        raise AccountError("bu hesabı yönetme yetkin yok")
    if owner("site", d) != acc["id"]:
        raise AccountError("site bu hesaba ait değil")
    r = call("site_delete", _timeout=900, domain=d, delete_files=False, delete_dbs=True, archive_dbs=True)
    forget("site", d)
    return r


def forget(kind, name):
    """Kaynak silindiğinde sahiplik kaydını kaldır (normal müşteride boşalan alan sitelere döner)."""
    aid = owner(kind, name)
    acc = get(aid) if aid else None
    q("DELETE FROM owned WHERE kind = ? AND name = ?", (kind, name))
    if acc is not None:
        rebalance(acc)


def provision(actor, username, email="", name="", password=None, role_="customer", disk_mb=0,
              max_sites=0, max_mailboxes=0, domain="", php="8.3", site_quota_mb=None, mail=False,
              mail_quota_mb=None, mailboxes=None, note="", mail_mb=0, services=None, mailbox_mb=0, max_dbs=0, max_ftp=0):
    """Hizmet satın alındığında: hesap + (isteğe bağlı) web alanı + e-posta alan adı.
    Site açılamazsa hesap geri alınır; e-posta açılamazsa hesap ve site kalır, uyarı döner."""
    acc, gen = create(actor, username, email, name, password, role_, disk_mb, max_sites, max_mailboxes, note,
                      mail_mb=mail_mb, services=services, mailbox_mb=mailbox_mb, max_dbs=max_dbs, max_ftp=max_ftp)
    out = {"account": acc, "password": gen, "site": None, "maildomain": None, "warnings": []}
    if not domain:
        return out
    disk = acc["disk_mb"] or 0
    sv = services_of(acc)
    if "web" not in sv:
        # yalnızca e-posta: site açılmaz, alan adı doğrudan e-postaya açılır (açılamazsa hesap geri alınır)
        if "mail" not in sv:
            return out
        mq = mail_quota_mb or (acc["mail_mb"] if separate(acc) else disk) or 1024
        try:
            out["maildomain"] = add_maildomain(actor, acc, domain, mq, mailboxes or acc["max_mailboxes"] or 10)
        except (AccountError, RuntimeError, OSError) as e:
            drop_row(acc["id"])
            raise AccountError(f"e-posta alan adı oluşturulamadı, hesap açılmadı: {e}")
        return out
    if "mail" not in sv:
        mail = False
    if site_quota_mb is None:
        site_quota_mb = (disk * 7 // 10 if mail and not separate(acc) else disk) if disk else 0
    try:
        out["site"] = add_site(actor, acc, domain, php, site_quota_mb)
    except (AccountError, RuntimeError, OSError) as e:
        drop_row(acc["id"])
        raise AccountError(f"web alanı oluşturulamadı, hesap açılmadı: {e}")
    if mail:
        if mail_quota_mb is None:
            mail_quota_mb = acc["mail_mb"] if separate(acc) else (max(100, disk - site_quota_mb) if disk else 1024)
        if mailboxes is None:
            mailboxes = acc["max_mailboxes"] or 10
        try:
            out["maildomain"] = add_maildomain(actor, acc, out["site"], mail_quota_mb, mailboxes)
        except (AccountError, RuntimeError, OSError) as e:
            out["warnings"].append(f"e-posta alan adı oluşturulamadı: {e}")
    return out


# ---------------- tek tıkla giriş (SSO) ----------------

def _h(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def sso_create(actor_name, target):
    if (target["role"] or "admin") == "admin":
        raise AccountError("yönetici hesaplarına tek tıkla giriş yapılamaz")
    if target["suspended"]:
        raise AccountError("hesap askıda")
    tok = secrets.token_urlsafe(32)
    now = int(time.time())
    q("DELETE FROM sso_tokens WHERE expires < ?", (now,))
    q("INSERT INTO sso_tokens(token_hash, account_id, expires, created_by) VALUES(?,?,?,?)",
      (_h(tok), target["id"], now + SSO_TTL, actor_name[:64]))
    return tok


def sso_take(tok):
    if not isinstance(tok, str) or not 20 <= len(tok) <= 100:
        return None, None
    h = _h(tok)
    # silme ve okuma tek adımda: aynı bağlantı iki istekte birden kullanılamaz
    rows = q("DELETE FROM sso_tokens WHERE token_hash = ? RETURNING *", (h,))
    row = rows[0] if rows else None
    if not row or row["expires"] < time.time():
        return None, None
    acc = get(row["account_id"])
    if not acc or acc["suspended"] or (acc["role"] or "admin") == "admin":
        return None, None
    return acc, row["created_by"]


# ---------------- API anahtarları ----------------

def api_create(actor, name, ips=""):
    if role(actor) == "customer":
        raise AccountError("yetki yok")
    ips = " ".join(x for x in re.split(r"[,\s]+", ips or "") if x)[:500]
    if ips and not re.fullmatch(r"[0-9a-fA-F:./ ]+", ips):
        raise AccountError("IP listesi geçersiz")
    kid = secrets.token_hex(6)
    sec = secrets.token_urlsafe(32)
    q("INSERT INTO api_keys(id, name, secret_hash, account_id, ips, created) VALUES(?,?,?,?,?,?)",
      (kid, (name or "API")[:60], _h(sec), uid(actor), ips, int(time.time())))
    return f"hp_{kid}_{sec}"


def api_keys(actor):
    if is_admin(actor):
        return q("SELECT k.*, a.username FROM api_keys k JOIN admins a ON a.id = k.account_id ORDER BY k.created")
    return q("SELECT k.*, a.username FROM api_keys k JOIN admins a ON a.id = k.account_id "
             "WHERE k.account_id = ? ORDER BY k.created", (uid(actor),))


def api_delete(actor, kid):
    row = q("SELECT * FROM api_keys WHERE id = ?", (kid,), one=True)
    if not row or not (is_admin(actor) or row["account_id"] == uid(actor)):
        raise AccountError("anahtar bulunamadı")
    q("DELETE FROM api_keys WHERE id = ?", (kid,))


def api_auth(header, ip):
    """'Bearer hp_<id>_<secret>' -> hesap satırı veya None."""
    import ipaddress
    m = re.fullmatch(r"Bearer hp_([0-9a-f]{12})_([A-Za-z0-9_-]{20,80})", (header or "").strip())
    if not m:
        return None
    row = q("SELECT * FROM api_keys WHERE id = ?", (m.group(1),), one=True)
    if not row or not secrets.compare_digest(row["secret_hash"], _h(m.group(2))):
        return None
    if row["ips"]:
        try:
            addr = ipaddress.ip_address(ip)
            if not any(addr in ipaddress.ip_network(n, strict=False) for n in row["ips"].split()):
                return None
        except ValueError:
            return None
    acc = get(row["account_id"])
    if not acc or acc["suspended"] or (acc["role"] or "admin") == "customer":
        return None
    q("UPDATE api_keys SET last_used = ?, last_ip = ? WHERE id = ?", (int(time.time()), ip[:64], row["id"]))
    d = dict(acc)
    d["admin_id"] = acc["id"]
    d["key_name"] = row["name"]
    return d
