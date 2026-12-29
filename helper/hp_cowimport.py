"""Aynı sunucudaki mailcow'dan kendi e-posta sistemimize taşıma: alan adları, kutular (şifre özetiyle), yönlendirmeler,
iletiler, kişiler ve takvim.

mailcow yalnızca okunur. Posta servisleri açılmaz (aynı portları kullanırlar); hesapları okumak için yalnızca veritabanı
konteyneri kısa süre çalıştırılır. İletiler mailcow'da sıkıştırılmış ve şifrelidir: her kutunun bir kopyası çıkarılır, kopya
Dovecot ile çözülür ve kutuya eklenir. Yeniden çalıştırılabilir: daha önce gelen ileti ikinci kez eklenmez (merge_maildir).
"""
import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import time
from pathlib import Path

import hp_mailcow as cow
import hp_mailown as own
from hp_core import MAILCOW_CONF, HelperError, atomic, must, run

DOCKER = os.environ.get("HP_DOCKER", "docker")   # testlerde sahte komut
GB = 1024 ** 3
MB = 1024 ** 2
LIMIT = 6 * 3600   # tek kutu için en uzun süre
HASH_RE = re.compile(r"\{(BLF-CRYPT|SHA256-CRYPT|SHA512-CRYPT|SSHA|SSHA256|SSHA512)\}[./A-Za-z0-9$=+]{20,250}")
WEBMAIL_DIR = next((p for p in (Path(__file__).resolve().parent / "mail/webmail", Path(__file__).resolve().parent.parent / "mail/webmail") if p.is_dir()), Path("/"))
TABLES = {"domain": "SELECT * FROM domain", "mailbox": "SELECT * FROM mailbox", "alias": "SELECT * FROM alias",
          "alias_domain": "SELECT * FROM alias_domain", "sieve": "SELECT username FROM sieve_filters WHERE script_name='active'"}
DAV = ("SELECT i.c_path2 AS user, i.c_folder_type AS kind, s.c_content AS content FROM sogo_store s JOIN sogo_folder_info i "
       "ON i.c_folder_id = s.c_folder_id WHERE (s.c_deleted IS NULL OR s.c_deleted = 0) AND i.c_folder_type IN ('Contact','Appointment')")


# ---------------- mailcow'u okuma ----------------

def present():
    return MAILCOW_CONF.exists()


def _compose(*a, timeout=300, **k):
    return run([DOCKER, "compose", *a], timeout=timeout, cwd=str(cow.MAILCOW_DIR), **k)


def rows(text):
    """mysql --batch çıktısı -> sözlük listesi (satır içi sekme/satır sonu \\t \\n olarak gelir)."""
    un = lambda v: None if v == "NULL" else re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t", "0": "\0"}.get(m[1], m[1]), v)  # noqa: E731
    lines = text.split("\n")
    head = lines[0].split("\t")
    return [dict(zip(head, map(un, ln.split("\t")))) for ln in lines[1:] if ln]


def _query(cid, sql, timeout=600):
    """Şifre komut satırına yazılmaz: konteynerin içinde ortam değişkeninden okunur."""
    env = {**os.environ, "MYSQL_PWD": cow._conf_value("DBPASS") or ""}
    try:
        r = subprocess.run([DOCKER, "exec", "-i", "-e", "MYSQL_PWD", cid, "sh", "-c",
                            'c=$(command -v mariadb || command -v mysql); exec "$c" --default-character-set=utf8mb4 --batch -u "$0" "$1"',
                            cow._conf_value("DBUSER") or "mailcow", cow._conf_value("DBNAME") or "mailcow"],
                           input=sql, capture_output=True, text=True, errors="replace", timeout=timeout, env=env)
    except (subprocess.TimeoutExpired, OSError) as e:
        raise HelperError(f"mailcow veritabani okunamadi: {e}")
    if r.returncode:
        raise HelperError("mailcow veritabani okunamadi: " + r.stderr[-300:].strip())
    return rows(r.stdout)


@contextlib.contextmanager
def _database(job):
    """Yalnızca mailcow'un veritabanı konteynerini açar; iş bitince eski haline döner."""
    rc, before = _compose("ps", "-aq")
    if rc:
        raise HelperError("Docker'a ulasilamadi: " + before[-300:])
    rc, up = _compose("ps", "-q", "--status", "running", "mysql-mailcow")
    was_up = rc == 0 and bool(up.strip())
    try:
        if not was_up:
            job.log("mailcow veritabanı kısa süre açılıyor (posta servisleri kapalı kalır)...")
            rc, out = _compose("up", "-d", "--no-deps", "mysql-mailcow", timeout=900)
            if rc:
                raise HelperError("mailcow veritabani acilamadi: " + out[-400:])
        rc, cid = _compose("ps", "-q", "mysql-mailcow")
        if rc or not cid.strip():
            raise HelperError("mailcow veritabani konteyneri bulunamadi")
        cid, last = cid.split()[0], ""
        for _ in range(60):
            try:
                _query(cid, "SELECT COUNT(*) AS n FROM mailbox;", 30)
                break
            except HelperError as e:
                last = e
                time.sleep(2 if own.LIVE else 0.1)
        else:
            raise HelperError(str(last))
        yield cid
    finally:
        if not was_up:
            _compose("stop", "mysql-mailcow") if before.strip() else _compose("down")


def _volumes():
    rc, out = _compose("config", "--format", "json", timeout=60)
    try:
        names = {k: v["name"] for k, v in json.loads(out[out.index("{"):])["volumes"].items()}
        res = {}
        for k in ("vmail-vol-1", "crypt-vol-1"):
            res[k] = Path(must([DOCKER, "volume", "inspect", "-f", "{{.Mountpoint}}", names[k]], "mailcow birimi bulunamadi").strip())
    except (ValueError, KeyError, TypeError, AttributeError):
        raise HelperError("mailcow birimleri okunamadi: " + out[-300:])
    if not res["vmail-vol-1"].is_dir():
        raise HelperError("mailcow ileti dizini bulunamadi")
    return res


def read(job):
    """Hesaplar, kişi ve takvim kayıtları + birimlerin yeri."""
    if not present():
        raise HelperError("bu sunucuda mailcow yok")
    vol = _volumes()
    with _database(job) as cid:
        db = {k: _query(cid, q + ";") for k, q in TABLES.items() if k not in ("alias_domain", "sieve")}
        for k in ("alias_domain", "sieve"):
            try:
                db[k] = _query(cid, TABLES[k] + ";")
            except HelperError:
                db[k] = []
        try:
            db["dav"] = _query(cid, DAV + ";")
        except HelperError as e:   # SOGo kapalı kurulum
            db["dav"] = []
            job.log(f"   Kişi ve takvim okunamadı, atlanıyor: {str(e)[-150:]}")
    db["vol"] = vol
    return db


# ---------------- hesaplar ----------------

def _int(v, d=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return d


def _attr(m):
    try:
        a = json.loads(m.get("attributes") or "{}")
        return a if isinstance(a, dict) else {}
    except ValueError:
        return {}


def password(m):
    """Kutunun şifre özeti; taşınamıyorsa None (rastgele şifre verilir, yönetici yenisini belirler)."""
    h = str(m.get("password") or "")
    if (m.get("authsource") or "mailcow") != "mailcow" or not HASH_RE.fullmatch(h):
        return None
    plain = h.partition("}")[2]
    if h.startswith("{SHA512-CRYPT}") and re.fullmatch(r"\$6\$[./A-Za-z0-9]{1,16}\$[./A-Za-z0-9]{86}", plain):
        return plain
    return h


def accounts(job, s, db):
    """mailcow hesaplarını duruma ekler; burada var olan kutu, şifre ve yönlendirme değişmez. İletileri alınacak kutuları döndürür."""
    now, take, reset = int(time.time()), [], []
    boxes = {}
    for m in db["mailbox"]:
        u = str(m.get("username") or "").lower()
        loc, _, d = u.partition("@")
        if m.get("kind"):   # toplantı odası / ekipman
            job.log(f"   Atlandı (kaynak kaydı, posta kutusu değil): {u[:100]}")
        elif not own.EMAIL_RE.fullmatch(u) or not own.LOCAL_RE.fullmatch(loc) or ".." in loc or not own.DOMAIN_RE.fullmatch(d):
            job.log(f"   UYARI: adı desteklenmeyen kutu atlandı: {u[:100]}")
        else:
            boxes.setdefault(d, {})[u] = m
    twin = {str(x["alias_domain"]).lower(): str(x["target_domain"]).lower() for x in db["alias_domain"] if _int(x.get("active"), 1)}
    known = {}
    for r in db["domain"]:
        known[str(r.get("domain") or "").lower()] = r
    for d, r in sorted(known.items()):
        mine = boxes.get(d, {})
        if not own.DOMAIN_RE.fullmatch(d) or d == s["host"]:
            job.log(f"   UYARI: alan adı taşınamıyor: {d[:100]}" + (" (e-posta sunucusunun kendi adı)" if d == s["host"] else ""))
            boxes.pop(d, None)
            continue
        if _int(r.get("backupmx")) and not mine:
            job.log(f"   Atlandı (yalnızca yedek MX): {d}")
            continue
        _domain(s, d, {**own.boxes_of(s, d), **{u: {"quota_mb": _int(m.get("quota")) // MB} for u, m in mine.items() if u not in s["boxes"]}}, r, now)
    held = {a["address"] for a in s["aliases"]}
    for d, mine in sorted(boxes.items()):
        if d not in s["domains"]:
            continue
        for u, m in sorted(mine.items()):
            if u in held:
                job.log(f"   UYARI: {u} burada yönlendirme olarak kullanılıyor, kutu atlandı")
                continue
            if u not in s["boxes"]:
                h = password(m)
                if not h:
                    reset.append(u)
                s["boxes"][u] = {"name": own._name(m.get("name")), "hash": h or own.hash_pw(secrets.token_urlsafe(24)),
                                 "quota_mb": _int(m.get("quota")) // MB, "active": _int(m.get("active"), 1) != 0, "created": now}
            take.append(u)
    n = _aliases(job, s, db["alias"], twin, now)
    rules = len({r["username"] for r in db["sieve"]})
    job.log(f"Hesaplar hazır: {len(take)} kutu, {n} yönlendirme.")
    if reset:
        job.log("   Şifresi taşınamadı, panelden yeni şifre ver: " + ", ".join(reset))
    if rules:
        job.log(f"   {rules} kutunun mailcow süzgeci var; süzgeçler taşınmaz, webmail'den yeniden yazılmalı.")
    paths = {str(m["username"]).lower(): m for x in boxes.values() for m in x.values()}
    return [(u, paths[u]) for u in take], reset


def _domain(s, d, bx, r, now):
    """Alan adını sınırlarıyla ekler; sınırlar gelen kutulara yetmiyorsa yükseltilir."""
    cap = 1024 * 1024
    quotas = [min(b.get("quota_mb") or 0, cap) for b in bx.values()]
    cur = s["domains"].get(d)
    old = cur or {"mailboxes": _int(r.get("mailboxes"), 10), "quota_mb": _int(r.get("quota"), 10240),
                  "max_quota_mb": _int(r.get("maxquota"), 10240), "def_quota_mb": _int(r.get("defquota"), 2048)}
    total = min(cap, max(old["quota_mb"], sum(quotas), 100))
    top = total if 0 in quotas else min(total, max(old["max_quota_mb"], *quotas, 10))
    v = own._domain_values({"mailboxes": min(1000, max(old["mailboxes"], len(bx), 1)), "quota_mb": total, "max_quota_mb": top,
                            "def_quota_mb": max(10, min(old["def_quota_mb"], top))}, cur)
    if cur is None:
        v.update(active=_int(r.get("active"), 1) != 0, description=str(r.get("description") or "")[:100], created=now)
    s["domains"][d] = v
    own.dkim_key(d)


def _aliases(job, s, items, twin, now):
    held, added, full = {a["address"] for a in s["aliases"]}, 0, set()

    def add(addr, goto, active=True):
        nonlocal added
        d = addr.rpartition("@")[2]
        if addr in held or addr in s["boxes"] or d not in s["domains"]:
            return
        if sum(a["address"].endswith("@" + d) for a in s["aliases"]) >= 400:
            full.add(d)
            return
        s["aliases"].append({"id": s["next_alias"], "address": addr, "goto": goto, "active": active})
        s["next_alias"] += 1
        held.add(addr)
        added += 1
    for a in items:
        addr = str(a.get("address") or "").lower()
        goto = list(dict.fromkeys(g.strip().lower() for g in str(a.get("goto") or "").split(",") if g.strip()))
        if addr in s["boxes"]:
            if goto != [addr]:
                job.log(f"   UYARI: {addr} hem kutu hem yönlendirme; yönlendirmesi taşınmadı (webmail'den kurulabilir)")
            continue
        good = [g for g in goto if own.EMAIL_RE.fullmatch(g)]
        if not (addr[1:] if addr.startswith("@") else addr) or not (own.DOMAIN_RE.fullmatch(addr[1:]) if addr.startswith("@") else own.EMAIL_RE.fullmatch(addr)) \
                or not good or good == [addr] or len(good) > 50:
            job.log(f"   Atlandı (karşılığı yok): {addr[:80]} → {','.join(goto)[:80]}")
            continue
        add(addr, good, _int(a.get("active"), 1) != 0)
    # mailcow'un "alan adı takma adı": karşılığı, hedefteki her adres için bir yönlendirme
    for d, target in sorted(twin.items()):
        if not own.DOMAIN_RE.fullmatch(d) or target not in s["domains"] or d == s["host"]:
            job.log(f"   Atlandı (hedefi yok): {d[:80]} → {target[:80]}")
            continue
        if d not in s["domains"]:
            _domain(s, d, {}, {"mailboxes": 1, "description": f"{target} takma adı"}, now)
        for u in [*own.boxes_of(s, target), *[a["address"] for a in s["aliases"] if a["address"].endswith("@" + target)]]:
            to = next((a["goto"] for a in s["aliases"] if a["address"] == u), [u])
            add(u.rpartition("@")[0] + "@" + d, list(to))
    for d in sorted(full):
        job.log(f"   UYARI: {d} için 400 yönlendirme sınırı doldu, kalanlar taşınmadı")
    return added


# ---------------- iletiler ----------------

# maildir_copy_with_hardlinks kapalı olmalı: açıkken izinleri aynı olan dosyalar çözülmeden, şifreli halde bağlanır
READ_CONF = """base_dir = {tmp}/run
log_path = /dev/stderr
mail_home = {tmp}/ev
mail_plugins = zlib mail_crypt listescape
ssl = no
first_valid_uid = 1
mail_location = maildir:{tmp}/kaynak
maildir_copy_with_hardlinks = no
namespace inbox {{
  inbox = yes
  separator = /
}}
plugin {{
  mail_crypt_global_private_key = <{tmp}/anahtar.pem
  mail_crypt_save_version = 0
}}
"""


def _give(*paths):
    for p in paths:
        must(["chown", "-R", "-h", "vmail:vmail", str(p)], "kopya hazirlanamadi", timeout=LIMIT)


def source_dir(vol, m):
    """Kutunun birim içindeki Maildir'i; kutuya hiç ileti gelmemişse None."""
    u = str(m["username"]).lower()
    loc, _, d = u.partition("@")
    fmt = str(_attr(m).get("mailbox_format") or "maildir:")
    if not fmt.startswith("maildir"):
        raise HelperError(f"ileti biçimi desteklenmiyor ({fmt.rstrip(':')})")
    pre = str(m.get("mailbox_path_prefix") or "/var/vmail/")
    sub = pre[len("/var/vmail/"):].strip("/") if pre.startswith("/var/vmail/") else ""
    if ".." in sub.split("/"):
        raise HelperError("kutu yolu geçersiz")
    home = vol / sub / d / loc
    names = [cow._conf_value("MAILDIR_SUB") or "", "Maildir", ""]
    for n in names:
        p = home / n if n else home
        if (p / "cur").is_dir() or (p / "new").is_dir():
            if vol.resolve() not in p.resolve().parents:
                raise HelperError("kutu yolu geçersiz")
            return p
    return None


def _count(root):
    return sum(len(files) for path, _, files in os.walk(root) if os.path.basename(path) in ("cur", "new"))


def keep_names(root):
    """Çözülen dosyalara mailcow'daki kalıcı adlarını geri verir: ikinci aktarımda aynı ileti tanınır. İleti numaraları
    (UID) korunduğu için posta programları ve POP3 kullananlar iletileri baştan indirmez."""
    for f in [root, *[x for x in root.iterdir() if x.is_dir() and x.name.startswith(".")]]:
        lst = f / "dovecot-uidlist"
        if not lst.exists():
            continue
        new, out = {}, []
        for i, ln in enumerate(lst.read_text(errors="surrogateescape").split("\n")):
            head, sep, name = ln.partition(" :")
            g = re.search(r"(?:^| )G([^ /]+)", head)
            if i and sep and g:
                size = re.search(r"(,S=\d+)?(,W=\d+)?$", name.partition(":2,")[0])[0]
                want = g[1].partition(",S=")[0] + size
                new[name.partition(":2,")[0]] = want
                ln = f"{head} :{want}"
            out.append(ln)
        for sub in ("cur", "new"):
            for n in os.listdir(f / sub) if (f / sub).is_dir() else []:
                base, sep, flags = n.partition(":2,")
                want = new.get(base)
                if want and want != base and not (f / sub / (want + sep + flags)).exists():
                    os.rename(f / sub / n, f / sub / (want + sep + flags))
        lst.write_text("\n".join(out), errors="surrogateescape")
        for x in f.glob("dovecot.index*"):
            x.unlink()
    for x in root.glob("dovecot.list.index*"):
        x.unlink()


def box(job, u, src, key):
    """Bir kutunun iletileri: kopyala, çöz, birleştir. (eklenen, kaynaktaki sayı, okunamayan) döndürür."""
    import hp_transfer
    loc, _, d = u.partition("@")
    home, tmp, work = own.VMAIL / d / loc, own.VMAIL / d / f".aktarim-{loc}", own.VMAIL / d / f".mailcow-{loc}"
    size = int(must(["du", "-sb", str(src)], "boyut okunamadi", timeout=1800).split()[0])
    total = _count(src)
    own.VMAIL.mkdir(parents=True, exist_ok=True)
    st = os.statvfs(own.VMAIL)
    # kopya + çözülmüş hali (sıkıştırma açılınca büyür) + pay
    if st.f_bavail * st.f_frsize < size * 3 + GB:
        raise HelperError(f"diskte yer yetmiyor: bu kutu için yaklaşık {(size * 3 + GB) / GB:.1f} GB gerekli")
    try:
        for p in (tmp, work):
            shutil.rmtree(p, ignore_errors=True)
            p.mkdir(parents=True, mode=0o700)
        (work / "run").mkdir()
        (work / "ev").mkdir()
        must(["cp", "-r", "-P", "--preserve=timestamps", "--reflink=auto", "--", str(src), str(work / "kaynak")], "kutu kopyalanamadi", timeout=LIMIT)
        for path, dirs, files in os.walk(work / "kaynak"):   # bağlantı ve özel dosyalar kopyada kalmasın
            for n in dirs + files:
                p = Path(path) / n
                if p.is_symlink() or not (p.is_dir() or p.is_file()):
                    p.unlink()
        for f in [work / "kaynak", *[x for x in (work / "kaynak").iterdir() if x.is_dir() and x.name.startswith(".")]]:
            for sub in ("cur", "new", "tmp") if (f / "cur").is_dir() or (f / "new").is_dir() else ():
                (f / sub).mkdir(exist_ok=True)
        must(["chmod", "-R", "u+rwX,go-rwx", str(work / "kaynak")], "kopya hazirlanamadi", timeout=1800)
        atomic(work / "anahtar.pem", key, 0o600)
        atomic(work / "oku.conf", READ_CONF.format(tmp=work), 0o600)
        shutil.chown(own.VMAIL / d, "vmail", "vmail")
        _give(tmp, work)
        rc, err = _decode(u, work, tmp / "Maildir")
        if not (tmp / "Maildir").is_dir():
            raise HelperError("iletiler çözülemedi: " + (err[-300:] or "bilinmeyen hata"))
        keep_names(tmp / "Maildir")
        _give(tmp)
        for f in (tmp / "Maildir").rglob("*"):   # çözülmemiş ileti hiçbir durumda kutuya girmesin
            if f.parent.name in ("cur", "new") and f.is_file():
                with open(f, "rb") as fh:
                    if fh.read(9) == b"CRYPTED\x03\x07":
                        raise HelperError("iletiler çözülemedi (şifreli kaldı)")
        got = _count(tmp / "Maildir")
        subs = tmp / "Maildir/subscriptions"
        subs = subs.read_text() if subs.exists() else ""
        added = hp_transfer.merge_maildir(tmp, home)
        _subscribe(home / "Maildir/subscriptions", subs)
    except subprocess.TimeoutExpired:
        raise HelperError("kutu çok uzun sürdü")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    if own.LIVE:
        run(["doveadm", "quota", "recalc", "-u", u], timeout=600)
    if got < total or rc:
        job.log(f"   UYARI: {u}: {max(0, total - got)} ileti okunamadı" + (f" ({err[-200:]})" if err else ""))
    if rc:
        raise HelperError(f"kutunun bir bölümü alınamadı ({added} ileti eklendi)")
    return added, total, max(0, total - got)


def _decode(u, work, dest):
    """Kopyayı çözer. Dovecot okuyamadığı ilk iletide o klasörü bırakır: bozuk dosya kopyadan ayrılıp kaldığı yerden sürdürülür."""
    cmd = ["doveadm", "-c", str(work / "oku.conf"), "backup", f"maildir:{dest}"]
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "USER": u, "HOME": str(work / "ev")}
    first = ""
    for n in range(500):
        r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=LIMIT, cwd="/", env=env,
                           user="vmail", group="vmail", extra_groups=[])
        err = (r.stdout + r.stderr).strip()
        first = first or err
        if not r.returncode:
            return 0, first
        broken = {Path(x) for x in re.findall(r"(" + re.escape(str(work / "kaynak")) + r"(?:/[^\n/]*)?/(?:cur|new)/[^/\s()]+)", err)}
        broken = [x for x in broken if x.is_file()]
        # hiç ileti çözülemiyorsa sorun dosyada değil anahtardadır
        if not broken or (n >= 20 and not (dest.is_dir() and _count(dest))):
            break
        for x in broken:
            x.unlink()
    return r.returncode, first


def _subscribe(f, text):
    """Kutu burada zaten varsa kaynaktaki klasör abonelikleri de eklenir."""
    have = f.read_text().split("\n") if f.exists() else []
    if not have or not text.startswith("V\t2") or have[0] != "V\t2":
        return
    more = [x for x in text.split("\n")[2:] if x and x not in have]
    if more:
        atomic(f, "\n".join([x for x in have if x or x is have[1]][:2] + [x for x in have[2:] if x] + more) + "\n", 0o600)
        if own.LIVE:
            shutil.chown(f, "vmail", "vmail")


# ---------------- kişiler ve takvim ----------------

DAV_IO = r'''
import json, sqlite3, sys, time
req = json.load(sys.stdin)
sys.path.insert(0, req["code"])
import pim, sieve
c = sqlite3.connect(req["db"], timeout=30, isolation_level=None)
c.row_factory = sqlite3.Row
u, now, out = req["user"], int(time.time()), {"contacts": 0, "events": 0, "simple": 0, "skipped": 0}
people, events = {}, []
for t in req["cards"]:
    for p in pim.from_people(t):
        a = str(p.get("email", "")).lower()
        if sieve.EMAIL.fullmatch(a):
            people.setdefault(a, p)
        elif p:
            out["skipped"] += 1
for t in req["events"]:
    e, bad, simple = pim.from_ics(t)
    events += e
    out["skipped"] += bad
    out["simple"] += simple
c.execute("BEGIN IMMEDIATE")
o = c.execute("SELECT created FROM owners WHERE user=?", (u,)).fetchone()
if o and o["created"] != req["created"]:   # kutu silinip yeniden açılmış: eski sahibinin kayıtları kalmaz (store.bind ile aynı)
    for t in ("settings", "contacts", "items"):
        c.execute(f"DELETE FROM {t} WHERE user=?", (u,))
c.execute("INSERT INTO owners VALUES(?,?) ON CONFLICT(user) DO UPDATE SET created=excluded.created", (u, req["created"]))
have = {r["email"] for r in c.execute("SELECT email FROM contacts WHERE user=? AND saved=1", (u,))}
for a, p in people.items():
    if a in have or len(have) >= 5000:
        continue
    have.add(a)
    c.execute("INSERT INTO contacts(user,email,name,used,saved,data) VALUES(?,?,?,?,1,?) ON CONFLICT(user,email) DO UPDATE SET "
              "name=excluded.name,saved=1,data=excluded.data", (u, a, pim.text(p.get("name"), 100), 0, json.dumps(pim.contact(p), ensure_ascii=False)))
    out["contacts"] += 1
key = lambda e: (e["title"], e["start"], e["end"])
have = {key(json.loads(r["data"])) for r in c.execute("SELECT data FROM items WHERE user=? AND kind='event'", (u,))}
n = c.execute("SELECT COUNT(*) FROM items WHERE user=?", (u,)).fetchone()[0]
for e in events:
    if key(e) in have or n >= pim.MAX_ITEMS:
        continue
    have.add(key(e))
    n += 1
    c.execute("INSERT INTO items(user,kind,data,updated) VALUES(?,'event',?,?)", (u, json.dumps(e, ensure_ascii=False), now))
    out["events"] += 1
c.execute("COMMIT")
print(json.dumps(out))
'''


def dav(u, created, items):
    """SOGo kişileri ve takvimi. Metinler webmail'in kendi kullanıcısıyla ayrıştırılır (root'la değil)."""
    f = own.ROOT / "var/lib/hostpanel-webmail/webmail.db"
    if not items or not f.exists():
        return None
    who = {"user": "hpwebmail", "group": "hpwebmail", "extra_groups": []} if own.LIVE else {}
    req = {"db": str(f), "code": str(WEBMAIL_DIR), "user": u, "created": created,
           "cards": [t for k, t in items if k == "Contact"], "events": [t for k, t in items if k == "Appointment"]}
    r = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", DAV_IO], input=json.dumps(req), text=True, capture_output=True, timeout=300,
                       cwd="/", env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}, **who)
    if r.returncode:
        raise HelperError(r.stderr[-200:])
    return json.loads(r.stdout)


# ---------------- iş ----------------

def messages(job, db, take, reset):
    """Hesaplar hazır olduktan sonra iletiler, kişiler ve takvim."""
    try:
        key = (db["vol"]["crypt-vol-1"] / "ecprivkey.pem").read_text()
    except OSError as e:
        raise HelperError(f"mailcow ileti anahtari okunamadi: {e}")
    personal = {}
    for r in db["dav"]:
        personal.setdefault(str(r.get("user") or "").lower(), []).append((r["kind"], r.get("content") or ""))
    total, lost, failed = 0, 0, []
    for i, (u, m) in enumerate(take, 1):
        b = own.load()["boxes"].get(u)
        if not b:
            continue
        note = ""
        try:
            src = source_dir(db["vol"]["vmail-vol-1"], m)
            added, n, miss = box(job, u, src, key) if src else (0, 0, 0)
            total += added
            lost += miss
            note = f"{added} ileti eklendi" + (f" ({n - added - miss} tanesi zaten vardı)" if n - added - miss > 0 else "")
        except (HelperError, OSError, subprocess.SubprocessError) as e:
            failed.append(u)
            job.log(f"   HATA: {u}: {str(e)[-400:]}")
        try:
            w = dav(u, b.get("created", 0), personal.get(u))
            if w and (w["contacts"] or w["events"]):
                note += (", " if note else "") + f"{w['contacts']} kişi, {w['events']} etkinlik"
                if w["simple"]:
                    note += f" ({w['simple']} etkinliğin yinelemesi sadeleşti)"
        except (HelperError, OSError, ValueError, subprocess.SubprocessError) as e:
            job.log(f"   UYARI: {u}: kişi ve takvim alınamadı: {str(e)[-200:]}")
        if note:
            job.log(f"   [{i}/{len(take)}] {u}: {note}")
    with own.MAIL_LOCK:
        s = own.load()
        s["cow"] = {"at": int(time.time()), "boxes": len(take), "messages": total, "lost": lost, "failed": failed, "reset": reset}
        own.store(s)
    job.log(f"{len(take) - len(failed)} kutu, {total} ileti alındı. mailcow'daki veriler yerinde duruyor.")
    if failed:
        raise HelperError("alınamayan kutular: " + ", ".join(failed) + ". Düzeltip yeniden çalıştırabilirsin, gelen iletiler çiftlenmez")
    return {"boxes": len(take), "messages": total}


def import_job(job):
    db = read(job)
    with own.change() as s:
        take, reset = accounts(job, s, db)
    return messages(job, db, take, reset)
