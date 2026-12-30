"""Site disk kotaları.

Her site kendi Linux kullanıcısıyla çalışır. Dosya sisteminde kullanıcı kotası (journaled quota) açıksa
kota çekirdek tarafından sert biçimde uygulanır (setquota). Açık değilse kullanım saatlik ölçülür,
kotayı aşan sitede panelden dosya yükleme / düzenleme / içe aktarma engellenir (yumuşak kota).
Kullanım = site dizini + sitenin veritabanları + sitenin yedekleri (/var/backups/hostpanel/<site>).
Veritabanlarını çekirdek saymaz (dosyaları mysql'indir): guard() 5 saniyede bir bakar, kotası dolan sitenin veritabanı
kullanıcılarından yazma yetkisini alır (okuma, satır ve tablo silme açık kalır), yer açılınca geri verir.
Kullanım %90'ı geçince ve kota dolunca yöneticiye ve site sahibine (quota_notify) e-posta gider.
"""
import os
import pwd
import shutil
import threading
import time
import traceback
from pathlib import Path

from hp_core import (
    BACKUP_DIR, CONFIG_LOCK, HelperError, STATE_DIR, check_domain, check_int, domain_lock, load, must, run, save, sp,
    start_job,
)

WEB_ROOT = Path(os.environ.get("HP_WEB_ROOT", "/var/www"))
MNT = os.environ.get("HP_QUOTA_MNT", "")
FSTAB = Path(os.environ.get("HP_FSTAB", "/etc/fstab"))
OPTS = "usrjquota=aquota.user,jqfmt=vfsv1"
_LOCK = threading.Lock()
MYSQL_DIR = Path("/var/lib/mysql")
TICK = int(os.environ.get("HP_QUOTA_TICK", "5"))


def mountpoint():
    if MNT:
        return MNT
    rc, out = run(["findmnt", "-no", "TARGET", "--target", str(WEB_ROOT)], timeout=10)
    return out.strip() if rc == 0 and out.strip() else "/"


def fstype(mnt):
    rc, out = run(["findmnt", "-no", "FSTYPE", mnt], timeout=10)
    return out.strip() if rc == 0 else ""


def hard_on(mnt=None):
    if not shutil.which("quotaon"):
        return False
    rc, out = run(["quotaon", "-pu", mnt or mountpoint()], timeout=15)
    # "user quota on / (/dev/...) is on" ; kapalıyken rc=0 ve "is off"
    return "is on" in out


def _tree(path):
    n = 0
    with os.scandir(path) as it:
        for f in it:
            try:
                n += f.stat(follow_symlinks=False).st_blocks * 512
            except OSError:
                pass
    return n


def _db_sizes():
    """Veritabanlarının diskte kapladığı yer. Silinen satırların boşluğu da sayılır; yoksa tabloları sırayla doldurup
    boşaltarak kota aşılabilirdi (boşluğu compact() geri verir)."""
    try:
        with os.scandir(MYSQL_DIR) as it:
            return {x.name: _tree(x.path) for x in it if x.is_dir(follow_symlinks=False)}
    except OSError:
        pass
    rc, out = run(["mariadb", "--batch", "--skip-column-names", "-e",
                   "SELECT table_schema, COALESCE(SUM(data_length+index_length),0) "
                   "FROM information_schema.tables GROUP BY table_schema"], timeout=60)
    sizes = {}
    if rc == 0:
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) == 2 and parts[1].isdigit():
                sizes[parts[0]] = int(parts[1])
    return sizes


WARN_PCT = 90


def backups_size(d):
    p = BACKUP_DIR / d
    total = 0
    try:
        for f in p.iterdir():
            if f.is_file():
                total += f.stat().st_size
    except OSError:
        pass
    return total


def _files(st):
    """Site dosyalarının diskte kapladığı yer (çekirdek kotasıyla aynı ölçü). Ölçülemezse son bilinen değer; 0 sayılmaz."""
    import hp_sites
    path = WEB_ROOT / st["domain"]
    hp_sites.du_forget(path)
    _, out = run(["du", "-s", "-B1", "--", str(path)], timeout=900)
    got = [int(x.split()[0]) for x in out.splitlines() if x.split("\t")[0].isdigit()]
    if got:
        return got[-1]
    return int((st.get("usage_parts") or {}).get("files") or 0) if path.exists() else 0


def parts(st, dbsizes=None):
    files = _files(st)
    dbsizes = _db_sizes() if dbsizes is None else dbsizes
    dbs = sum(dbsizes.get(x["name"], 0) for x in st.get("dbs", []) if isinstance(x, dict))
    return {"files": files, "dbs": dbs, "backups": backups_size(st["domain"])}


def usage(st, dbsizes=None):
    return sum(parts(st, dbsizes).values())


def room(st):
    """Kotada kalan bayt (sınırsızsa None)."""
    q = int(st.get("quota_mb") or 0)
    if not q:
        return None
    return q * 1024 * 1024 - usage(st)


def apply(st, mnt=None, pt=None):
    """Kotayı çekirdeğe uygular (sert mod açıksa). Çekirdek yalnızca site kullanıcısının dosyalarını sayar;
    veritabanları ve yedekler de kotadan düştüğü için dosya sınırı = kota - (veritabanı + yedek)."""
    mnt = mnt or mountpoint()
    if not hard_on(mnt):
        return False
    q = int(st.get("quota_mb") or 0)
    kb = q * 1024
    if q:
        pt = pt or parts(st)
        other = pt["dbs"] + pt["backups"]
        kb = max(q * 1024 - other // 1024, 1)   # 0 sınırsız demektir
    must(["setquota", "-u", st["user"], str(kb), str(kb), "0", "0", mnt], "kota uygulanamadi")
    return True


def clear(user):
    """Site silinirken kullanıcının kotasını sıfırla (aynı uid sonra başka siteye verilirse)."""
    if shutil.which("setquota") and hard_on():
        run(["setquota", "-u", user, "0", "0", "0", "0", mountpoint()], timeout=15)


def _mb(b):
    return int(b // (1024 * 1024))


def notify_level(st, level, used, q, pt):
    """Seviye yükseldiğinde (1 = %90, 2 = dolu) yöneticiye ve site sahibine e-posta."""
    import hp_notify
    d = st["domain"]
    pct = int(100 * used / (q * 1024 * 1024)) if q else 0
    detail = (f"Kullanım: {_mb(used)} MB / {q} MB (%{pct})\n"
              f"  Dosyalar: {_mb(pt['files'])} MB\n  Veritabanları: {_mb(pt['dbs'])} MB\n"
              f"  Yedekler: {_mb(pt['backups'])} MB\n")
    if level >= 2:
        subj = f"{d} disk kotası doldu"
        body = (f"{d} sitesinin disk kotası doldu.\n\n{detail}\n"
                "Kota dolduğu için siteye yeni dosya yazılamaz, panelden yükleme ve yedek alma kapalıdır. "
                "Gereksiz dosyaları veya eski yedekleri silerek yer açabilir, daha fazla alan için "
                "hizmet sağlayıcınızla iletişime geçebilirsiniz.")
    else:
        subj = f"{d} disk kotası %{pct} dolu"
        body = (f"{d} sitesinin disk kotası dolmak üzere.\n\n{detail}\n"
                "Kota dolduğunda siteye yeni dosya yazılamaz (yükleme, önbellek, oturum dosyaları, yedek). "
                "Gereksiz dosyaları veya eski yedekleri silerek yer açabilir, daha fazla alan için "
                "hizmet sağlayıcınızla iletişime geçebilirsiniz.")
    try:
        hp_notify.alert("quota", f"quota:{d}:{level}", subj, body)
        hp_notify.send_to("quota", st.get("quota_notify") or [], subj, body,
                          footer="Bu e-posta barındırma panelinizin disk kotası uyarısıdır.\n")
    except Exception:  # noqa: BLE001
        traceback.print_exc()


_BLOCKED = {}


def notify_blocked(st, what, would):
    """Bir işlem kotayı aşacağı için engellendiğinde (ör. yedek) yöneticiye ve site sahibine bildir.
    Aynı site için en fazla saatte bir e-posta."""
    import hp_notify
    d = st["domain"]
    if time.time() - _BLOCKED.get(d, 0) < 3600:
        return
    _BLOCKED[d] = time.time()
    q = int(st.get("quota_mb") or 0)
    subj = f"{d}: disk kotası yetmedi"
    body = (f"{d} sitesinde {what} disk kotasına sığmadığı için oluşturulmadı.\n\n"
            f"Kota: {q} MB, işlemle birlikte {_mb(would)} MB olacaktı.\n\n"
            "Eski yedekleri veya gereksiz dosyaları silerek yer açabilir, daha fazla alan için "
            "hizmet sağlayıcınızla iletişime geçebilirsiniz.")
    try:
        hp_notify.alert("quota", f"quota-block:{d}", subj, body, every=6 * 3600)
        hp_notify.send_to("quota", st.get("quota_notify") or [], subj, body,
                          footer="Bu e-posta barındırma panelinizin disk kotası uyarısıdır.\n")
    except Exception:  # noqa: BLE001
        traceback.print_exc()


def check_one(st, dbsizes=None, hard_mnt=None):
    pt = parts(st, dbsizes)
    used = sum(pt.values())
    # ölçüm uzun sürebilir: bu arada panelden yapılan değişiklik (veritabanı, cron, kota...) ezilmesin diye
    # güncel durum kilit altında yeniden okunur ve yalnızca ölçüm alanları yazılır
    with CONFIG_LOCK:
        cur = load(st["domain"])
        q = int(cur.get("quota_mb") or 0)
        over = bool(q) and used >= q * 1024 * 1024
        level = 0
        if q:
            pct = 100 * used / (q * 1024 * 1024)
            level = 2 if over else (1 if pct >= WARN_PCT else 0)
        was = int(cur.get("quota_level") or 0)
        cur.update(usage_bytes=used, usage_parts=pt, usage_ts=int(time.time()), over_quota=over, quota_level=level)
        save(cur)
    st.clear()
    st.update(cur)
    if q and hard_mnt is not False:
        try:
            apply(st, hard_mnt, pt)
        except HelperError:
            traceback.print_exc()
    db_guard(st)
    if level > was:
        notify_level(st, level, used, q, pt)
    return {"domain": st["domain"], "quota_mb": q, "usage": used, "over_quota": over, "level": level,
            "parts": pt}


# ---------------- veritabanı yazma kilidi ----------------

DB_WRITE = ("INSERT, UPDATE, CREATE, ALTER, INDEX, CREATE VIEW, CREATE ROUTINE, ALTER ROUTINE, TRIGGER, EVENT, "
            "CREATE TEMPORARY TABLES, REFERENCES")


def _db_set(name, user, locked):
    import hp_db
    grant = hp_db.grant_sql(name, user)
    if not locked:
        return hp_db.sql(grant)
    # açık bağlantılar eski yetkiyle sürer; kapatılınca yarım kalan yazma da geri alınır
    return hp_db.sql(grant.replace("GRANT ALL PRIVILEGES ON", f"REVOKE {DB_WRITE} ON").replace(" TO ", " FROM ")
                     + f"\nKILL CONNECTION USER '{user}'@'localhost';")


def db_guard(st):
    """Kota dolu/açık durumunu veritabanı yetkilerine uygular. Geri yükleme gibi süren işlerin ortasında dokunmaz."""
    want = {x["name"] for x in st.get("dbs", []) if isinstance(x, dict)} if st.get("over_quota") else set()
    if want == set(st.get("db_locked") or []):
        return
    lock = domain_lock(st["domain"])
    if not lock.acquire(blocking=False):
        return
    try:
        with CONFIG_LOCK:
            cur = load(st["domain"])
            over, have = bool(cur.get("over_quota")), set(cur.get("db_locked") or [])
            now = set()
            for x in cur["dbs"]:
                n = x["name"]
                try:
                    if over != (n in have):
                        _db_set(n, x["user"], over)
                    if over:
                        now.add(n)
                except HelperError as e:
                    print(f"kota: {n} yetkisi degistirilemedi: {e}", flush=True)
                    if n in have:
                        now.add(n)
            cur["db_locked"] = sorted(now)
            if not now:
                cur.pop("db_locked")
            save(cur)
            st["db_locked"] = sorted(now)
    finally:
        lock.release()


def db_unlock(d):
    """Geri yükleme ve aktarım veritabanını siteye ait kullanıcıyla yazar; önce kilit kalkar (iş bitince guard yeniden bakar)."""
    with CONFIG_LOCK:
        st = load(d)
        for x in st["dbs"]:
            if x["name"] in (st.get("db_locked") or []):
                _db_set(x["name"], x["user"], False)
        if st.pop("db_locked", None) is not None:
            save(st)


_COMPACT, _RECHECK, _APPLIED = {}, {}, {}


def compact(st, excess):
    """Silinen satırların boşluğu diske geri verilirse kota açılacaksa tabloları sıkıştırır."""
    import hp_db
    d = st["domain"]
    if time.time() - _COMPACT.get(d, 0) < 600 or not st.get("dbs"):
        return False
    names = ",".join(f"'{x['name']}'" for x in st["dbs"] if hp_db.FULL_RE.fullmatch(x["name"]))
    rows = hp_db.sql("SELECT table_schema, table_name, data_free, data_length+index_length FROM information_schema.tables "
                     f"WHERE table_schema IN ({names}) AND engine IN ('InnoDB','Aria','MyISAM') AND data_free >= 8388608;")
    if sum(int(r[2]) for r in rows) < excess:
        return False
    _COMPACT[d] = time.time()
    free = shutil.disk_usage(MYSQL_DIR).free
    for db, t, _, size in rows:
        if int(size) + (1 << 30) < free:
            hp_db.sql(f"OPTIMIZE TABLE `{db}`.`{t.replace('`', '``')}`;", timeout=3600)
    return True


def _kernel(mnt):
    """Kullanıcı başına kullanılan bayt (çekirdeğin sayacı, disk taranmaz)."""
    rc, out = run(["repquota", "-un", "-O", "csv", mnt], timeout=30)
    rows = [x.split(",") for x in out.splitlines() if x.startswith("#")] if rc == 0 else []
    return {int(r[0][1:]): int(r[3]) * 1024 for r in rows if len(r) > 3 and r[3].isdigit()}


def tick():
    """Hızlı denetim: veritabanı büyüdükçe dosya sınırını daraltır, kota dolunca/açılınca check_one ile durumu günceller."""
    mnt = mountpoint()
    hard = hard_on(mnt)
    kern, dbsizes = _kernel(mnt) if hard else {}, _db_sizes()
    for f in sorted(STATE_DIR.glob("*.json")):
        try:
            st = load(f.stem)
            d, q = st["domain"], int(st.get("quota_mb") or 0) * 1024 * 1024
            if not q and not st.get("db_locked"):
                continue
            files = (st.get("usage_parts") or {}).get("files") or 0
            if hard:
                try:
                    files = kern.get(pwd.getpwnam(st["user"]).pw_uid, files)
                except KeyError:   # site şu anda siliniyor
                    continue
            pt = {"files": files, "dbs": sum(dbsizes.get(x["name"], 0) for x in st["dbs"]), "backups": backups_size(d)}
            used, other = sum(pt.values()), pt["dbs"] + pt["backups"]
            over = bool(q) and used >= q
            if hard and q and abs(other - _APPLIED.get(d, 0)) >= 1024 * 1024:
                apply(st, mnt, pt)
                _APPLIED[d] = other
            if over and compact(st, used - q):
                _RECHECK.pop(d, None)
                continue
            locked = set(st.get("db_locked") or [])
            if over and (not st.get("over_quota") or locked != {x["name"] for x in st["dbs"]}):
                check_one(st, dbsizes, mnt if hard else False)
            elif not over and (st.get("over_quota") or locked) and time.time() - _RECHECK.get(d, 0) > 300:
                _RECHECK[d] = time.time()
                check_one(st, dbsizes, mnt if hard else False)
        except Exception:  # noqa: BLE001
            if sp(f.stem).exists():
                traceback.print_exc()


def guard():
    time.sleep(20)
    while True:
        try:
            tick()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(TICK)


def ensure_on():
    """Sert kota açılmıştı ama (ör. çekirdek güncellemesinden sonra) çalışmıyorsa yeniden açar; olmazsa haber verir."""
    mnt = mountpoint()
    if OPTS.split(",")[0] not in _fstab_line(mnt)[1] or hard_on(mnt):
        return
    rc, out = run(["quotaon", "-u", mnt], timeout=120)
    if rc or not hard_on(mnt):
        import hp_notify
        hp_notify.alert("quota", "quota:kapali", "Disk kotası çalışmıyor",
                        f"{mnt} dosya sisteminde disk kotası ayarlı ama açılamadı; siteler kotasını aşabilir.\n{out[-300:]}\n\n"
                        "Panelde Ayarlar > Disk kotası sayfasından yeniden etkinleştir.")


def check_all():
    out = []
    dbsizes = _db_sizes()
    mnt = mountpoint()
    hard = mnt if hard_on(mnt) else False
    with _LOCK:
        for f in sorted(STATE_DIR.glob("*.json")):
            try:
                st = load(f.stem)
                out.append(check_one(st, dbsizes, hard))
            except Exception:  # noqa: BLE001
                if sp(f.stem).exists():   # ölçüm sürerken silinen site hata değildir
                    traceback.print_exc()
    return out


def loop():
    time.sleep(int(os.environ.get("HP_QUOTA_DELAY", "120")))
    while True:
        try:
            ensure_on()
            check_all()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(3600)


# ---------------- eylemler ----------------

def check_emails(v):
    import hp_notify
    if not isinstance(v, list) or len(v) > 5:
        raise HelperError("gecersiz bildirim adresleri")
    out = []
    for x in v:
        if not isinstance(x, str) or not hp_notify.EMAIL_RE.fullmatch(x.strip()):
            raise HelperError("gecersiz e-posta adresi")
        if x.strip().lower() not in out:
            out.append(x.strip().lower())
    return out


def a_site_quota_set(p):
    d = check_domain(p.get("domain"))
    mb = check_int(p.get("quota_mb", 0), 0, 50 * 1024 * 1024, "kota (MB)")
    st = load(d)
    st["quota_mb"] = mb
    if "notify" in p:
        st["quota_notify"] = check_emails(p.get("notify"))
    save(st)
    hard = apply(st)
    import hp_sites
    hp_sites.du_forget(WEB_ROOT / d)
    res = check_one(load(d))
    res["hard"] = hard
    return res


def a_quota_check(p):
    if p.get("domain"):
        return check_one(load(check_domain(p["domain"])))
    return check_all()


def a_quota_status(p):
    mnt = mountpoint()
    fs = fstype(mnt)
    return {"mount": mnt, "fs": fs, "hard": hard_on(mnt), "tools": bool(shutil.which("setquota")),
            "supported": fs in ("ext4", "ext3"), "fstab_set": OPTS.split(",")[0] in _fstab_line(mnt)[1]}


def _fstab_line(mnt):
    try:
        lines = FSTAB.read_text().splitlines()
    except OSError:
        return -1, ""
    for i, line in enumerate(lines):
        parts = line.split()
        if len(parts) >= 4 and not line.lstrip().startswith("#") and parts[1] == mnt:
            return i, line
    return -1, ""


def _enable(job):
    mnt = mountpoint()
    fs = fstype(mnt)
    if fs not in ("ext4", "ext3"):
        raise HelperError(f"{mnt} dosya sistemi {fs or '?'}: yalnızca ext4 destekleniyor")
    if not shutil.which("setquota"):
        job.log("quota paketi kuruluyor")
        must(["apt-get", "install", "-y", "-q", "-o", "DPkg::Lock::Timeout=300", "quota"],
             "quota paketi kurulamadi", timeout=900)
    idx, line = _fstab_line(mnt)
    if idx < 0:
        raise HelperError(f"/etc/fstab içinde {mnt} satırı bulunamadı")
    if "usrjquota=" not in line:
        parts = line.split()
        opts = [o for o in parts[3].split(",") if not o.startswith(("usrquota", "usrjquota", "jqfmt"))]
        parts[3] = ",".join(opts + OPTS.split(","))
        lines = FSTAB.read_text().splitlines()
        lines[idx] = "\t".join(parts)
        backup = FSTAB.with_name(FSTAB.name + f".hostpanel-{int(time.time())}")
        shutil.copy2(FSTAB, backup)
        FSTAB.write_text("\n".join(lines) + "\n")
        rc, out = run(["findmnt", "--verify", "--tab-file", str(FSTAB)], timeout=30)
        if rc != 0 and "error" in out.lower():
            shutil.copy2(backup, FSTAB)
            raise HelperError("fstab doğrulaması başarısız, eski hali geri yüklendi: " + out[-300:])
        job.log(f"fstab güncellendi (yedek: {backup})")
        if FSTAB == Path("/etc/fstab"):
            run(["systemctl", "daemon-reload"], timeout=60)
    job.log(f"{mnt} kota seçenekleriyle yeniden bağlanıyor")
    must(["mount", "-o", f"remount,{OPTS}", mnt], "yeniden baglama basarisiz", timeout=120)
    job.log("kota dosyası oluşturuluyor (disk taranıyor, birkaç dakika sürebilir)")
    must(["quotacheck", "-ucm", mnt], "quotacheck basarisiz", timeout=3600)
    if not hard_on(mnt):
        must(["quotaon", "-u", mnt], "quotaon basarisiz", timeout=120)
    n = 0
    for f in sorted(STATE_DIR.glob("*.json")):
        st = load(f.stem)
        if st.get("quota_mb"):
            apply(st, mnt)
            n += 1
    job.log(f"sert kota etkin; {n} siteye uygulandı")
    return {"hard": True, "sites": n}


def a_quota_enable(p):
    if p.get("confirm") is not True:
        raise HelperError("onay gerekli")
    return {"job": start_job("quota", "Disk kotası etkinleştiriliyor", _enable)}


def a_quota_blocked(p):
    """Panel bir işlemi (ör. dosya yükleme) kotaya sığmadığı için reddettiğinde bildirim."""
    d = check_domain(p.get("domain"))
    st = load(d)
    what = str(p.get("what", "işlem"))[:120]
    would = check_int(p.get("would", 0), 0, 1 << 50, "would")
    notify_blocked(st, what, would)
    return {"ok": True}


ACTIONS = {
    "quota_blocked": (a_quota_blocked, "free"),
    "site_quota_set": (a_site_quota_set, "lock"),
    "quota_check": (a_quota_check, "free"),
    "quota_status": (a_quota_status, "free"),
    "quota_enable": (a_quota_enable, "lock"),
}

