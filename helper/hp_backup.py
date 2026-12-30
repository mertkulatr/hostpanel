"""Site yedekleri: dosyalar + veritabanları tek arşivde; geri yükleme, saklama, zamanlama."""
import gzip
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from hp_core import (
    BACKUP_DIR, CONFIG_LOCK, DOMAIN_RE, STATE_ROOT, WEB_ROOT, HelperError, all_states, atomic, check_bool, check_domain,
    check_int, domain_lock, load, must, run, save, site_ids, sp, spool_create, spool_unlink, start_job, web_dir_perms,
)
import hp_db
from hp_sites import du_forget

NAME_RE = re.compile(r"(auto|manual|pre-restore)-\d{8}-\d{6}\.tar\.gz")
MIN_FREE = 1 * 1024 ** 3


def site_dir(d):
    p = BACKUP_DIR / d
    p.mkdir(parents=True, exist_ok=True)
    os.chmod(BACKUP_DIR, 0o700)
    return p


def check_name(n):
    if not isinstance(n, str) or not NAME_RE.fullmatch(n):
        raise HelperError("gecersiz yedek adi")
    return n


def free_space():
    s = os.statvfs(BACKUP_DIR if BACKUP_DIR.exists() else "/var/backups")
    return s.f_bavail * s.f_frsize


def list_backups(d):
    p = BACKUP_DIR / d
    if not p.is_dir():
        return []
    out = []
    for f in sorted(p.glob("*.tar.gz"), reverse=True):
        if NAME_RE.fullmatch(f.name):
            st = f.stat()
            meta = {}
            mf = f.with_suffix("").with_suffix(".json")
            if mf.exists():
                try:
                    meta = json.loads(mf.read_text())
                except ValueError:
                    pass
            out.append({"name": f.name, "size": st.st_size, "time": int(st.st_mtime),
                        "kind": f.name.split("-")[0], "dbs": meta.get("dbs", []),
                        "note": meta.get("note", "")})
    return out


def create_backup(job, d, kind="manual", note=""):
    with domain_lock(d):
        st = load(d)
        if free_space() < MIN_FREE:
            raise HelperError("yedek icin yeterli disk alani yok (en az 1 GB bos olmali)")
        import hp_quota
        q = int(st.get("quota_mb") or 0)
        if q and kind != "pre-restore":
            left = hp_quota.room(st)
            if left <= 0:
                hp_quota.check_one(load(d))
                raise HelperError(f"disk kotası dolu ({q} MB): yedekler de kotadan düşer. "
                                  "Eski yedekleri veya gereksiz dosyaları silerek yer aç")
        out_dir = site_dir(d)
        ts = time.strftime("%Y%m%d-%H%M%S")
        name = f"{kind}-{ts}.tar.gz"
        final = out_dir / name
        tmp = Path(tempfile.mkdtemp(prefix=".tmp-", dir=out_dir))
        try:
            (tmp / "databases").mkdir()
            for db in st["dbs"]:
                job.log(f"Veritabani yedekleniyor: {db['name']}")
                with open(tmp / "databases" / f"{db['name']}.sql.gz", "wb") as f:
                    hp_db.dump_to(db["name"], f)
            meta = {"domain": d, "created": int(time.time()), "kind": kind, "note": note[:200],
                    "dbs": [x["name"] for x in st["dbs"]], "php": st["php"],
                    "state": st, "format": 1}
            (tmp / "meta.json").write_text(json.dumps(meta, indent=1))
            job.log("Dosyalar arsivleniyor...")
            part = out_dir / (name + ".part")
            must(["tar", "--numeric-owner", "-czf", str(part),
                  "--exclude", f"{d}/tmp/*", "--exclude", f"{d}/sessions/*",
                  "-C", str(WEB_ROOT), d, "-C", str(tmp), "databases", "meta.json"],
                 "arsivleme hatasi", timeout=7200)
            os.chmod(part, 0o600)
            os.replace(part, final)
            (out_dir / f"{kind}-{ts}.json").write_text(json.dumps(
                {k: meta[k] for k in ("domain", "created", "kind", "note", "dbs")}))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            (out_dir / (name + ".part")).unlink(missing_ok=True)
        size = final.stat().st_size
        job.log(f"Yedek hazir: {name} ({size // 1024 // 1024} MB)")
        if kind == "auto":
            prune(d, st["backup"].get("keep", 7), job)
        if q and kind != "pre-restore":
            left = hp_quota.room(st)
            if left < 0:
                delete_backup(d, name)
                job.log("Yedek kotaya sığmadı, silindi")
                cur = load(d)
                hp_quota.check_one(cur)
                hp_quota.notify_blocked(cur, f"{kind_tr(kind)} yedek ({size // 1048576} MB)",
                                        q * 1024 * 1024 - left)
                raise HelperError(f"yedek ({size // 1048576} MB) disk kotasına sığmadı: kota {q} MB, "
                                  f"yedekle birlikte {(q * 1048576 - left) // 1048576} MB olurdu. "
                                  "Eski yedekleri sil, saklanan yedek sayısını azalt veya kotanı artır")
        if q:
            hp_quota.check_one(load(d))
        return {"name": name, "size": size}


def prune(d, keep, job=None):
    autos = [b for b in list_backups(d) if b["kind"] == "auto"]
    for b in autos[keep:]:
        delete_backup(d, b["name"])
        if job:
            job.log(f"Eski yedek silindi: {b['name']}")


def delete_backup(d, name):
    p = BACKUP_DIR / d / check_name(name)
    p.unlink(missing_ok=True)
    p.with_name(name[:-7] + ".json").unlink(missing_ok=True)


def a_backup_list(p):
    d = p.get("domain")
    if d:
        return list_backups(check_domain(d))
    out = []
    for st in all_states():
        bl = list_backups(st["domain"])
        out.append({"domain": st["domain"], "count": len(bl),
                    "size": sum(b["size"] for b in bl), "last": bl[0]["time"] if bl else None,
                    "auto": st["backup"].get("auto", False), "keep": st["backup"].get("keep", 7)})
    return {"sites": out, "free": free_space()}


def a_backup_create(p):
    d = check_domain(p.get("domain"))
    load(d)
    note = str(p.get("note", ""))[:200]
    return start_job("backup", f"Yedek: {d}", create_backup, d, "manual", note, domain=d)


def kind_tr(kind):
    return {"auto": "Otomatik", "manual": "Elle alınan"}.get(kind, "")


def a_backup_delete(p):
    d = check_domain(p.get("domain"))
    delete_backup(d, p.get("name"))
    st = load(d)
    if st.get("quota_mb"):
        import hp_quota
        hp_quota.check_one(st)
    return {"deleted": p.get("name")}


def a_backup_settings(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    st["backup"] = {"auto": check_bool(p.get("auto"), "auto"),
                    "keep": check_int(p.get("keep", 7), 1, 60, "saklama sayisi")}
    save(st)
    return st["backup"]


def a_backup_download(p):
    d = check_domain(p.get("domain"))
    name = check_name(p.get("name"))
    src = BACKUP_DIR / d / name
    if not src.is_file():
        raise HelperError("yedek bulunamadi")
    token, fd = spool_create()
    try:
        with open(src, "rb") as s, os.fdopen(fd, "wb") as out:
            shutil.copyfileobj(s, out, 4 * 1024 * 1024)
    except Exception:
        spool_unlink(token)
        raise
    return {"token": token, "name": f"{d}-{name}"}


def a_backup_restore(p):
    d = check_domain(p.get("domain"))
    load(d)
    name = check_name(p.get("name"))
    files = check_bool(p.get("files"), "files")
    dbs = check_bool(p.get("dbs"), "dbs")
    if not files and not dbs:
        raise HelperError("dosya veya veritabani sec")
    if not (BACKUP_DIR / d / name).is_file():
        raise HelperError("yedek bulunamadi")
    return start_job("restore", f"Geri yükleme: {d} ({name})", _restore_job, d, name, files,
                     dbs, p.get("limits"), domain=d)


def _add_db(st, name):
    """Veritabanını sitenin güncel durumuna ekler (st, uzun süren işin elindeki eski kopyadır)."""
    with CONFIG_LOCK:
        cur = load(st["domain"])
        if not any(x["name"] == name for x in cur["dbs"]):
            cur["dbs"].append({"name": name, "user": name})
            save(cur)
    st["dbs"] = cur["dbs"]


def _restore_job(job, d, name, files, dbs, limits=None):
    job.log("Guvenlik icin once mevcut durumun yedegi aliniyor...")
    create_backup(job, d, "pre-restore", f"{name} geri yuklemesinden once")
    with domain_lock(d):
        st = load(d)
        src = BACKUP_DIR / d / name
        # site kullanıcısının okuyabileceği (ama listeleyemeyeceği) geçici dizin; yedek dizini root'a kapalı kalır
        tmp = Path(tempfile.mkdtemp(prefix=".hp-restore-", dir=WEB_ROOT))
        os.chown(tmp, 0, site_ids(st)[1])
        os.chmod(tmp, 0o710)
        try:
            job.log("Arsiv aciliyor...")
            must(["tar", "--numeric-owner", "-xzf", str(src), "-C", str(tmp)],
                 "arsiv acilamadi", timeout=7200)
            if files:
                srcdir = tmp / d
                if not srcdir.is_dir():
                    raise HelperError("arsivde site dosyalari yok")
                job.log("Dosyalar geri yukleniyor (rsync)...")
                u = st["user"]
                must(["chown", "-R", f"{u}:{u}", str(srcdir)], "sahiplik ayarlanamadi", timeout=1200)
                must(["chown", "-R", f"{u}:{u}", str(WEB_ROOT / d)], "sahiplik ayarlanamadi", timeout=1200)
                must(["chmod", "-R", "u+rwX", str(srcdir)], "izinler ayarlanamadi", timeout=1200)
                # site kullanicisi olarak: calisan site bu sirada dizinleri degistirse bile disari yazilamaz
                as_user(st, ["rsync", "-a", "--no-owner", "--no-group", "--omit-dir-times", "--delete",
                             "--exclude=/tmp/", "--exclude=/sessions/", f"{srcdir}/", f"{WEB_ROOT / d}/"],
                        "rsync hatasi")
                for sub in ("", "public_html"):
                    path = WEB_ROOT / d / sub
                    if path.is_dir() and not path.is_symlink():
                        web_dir_perms(path)
                du_forget(WEB_ROOT / d)
                job.log("Dosyalar geri yuklendi.")
            if dbs:
                import hp_quota
                hp_quota.db_unlock(d)
                dbdir = tmp / "databases"
                current = {x["name"] for x in st["dbs"]}
                for f in sorted(dbdir.glob("*.sql.gz")) if dbdir.is_dir() else []:
                    dbname = f.name[:-7]
                    if not hp_db.FULL_RE.fullmatch(dbname):
                        continue
                    if dbname not in current:
                        if hp_db.db_exists(dbname):
                            job.log(f"ATLANDI: {dbname} baska bir siteye/sahipsiz olarak mevcut")
                            continue
                        try:
                            with CONFIG_LOCK:
                                hp_db.room(limits)
                        except HelperError as e:
                            job.log(f"ATLANDI: {dbname} geri yuklenmedi: {e}")
                            continue
                        pw = hp_db.gen_password()
                        hp_db.sql(f"CREATE DATABASE `{dbname}` CHARACTER SET utf8mb4 "
                                  f"COLLATE utf8mb4_unicode_ci;\n"
                                  f"CREATE USER IF NOT EXISTS '{dbname}'@'localhost' "
                                  f"IDENTIFIED BY '{pw}';\n"
                                  f"{hp_db.grant_sql(dbname)}")
                        _add_db(st, dbname)
                        job.log(f"{dbname} yeniden olusturuldu. YENI kullanici sifresi: {pw}")
                    job.log(f"Veritabani geri yukleniyor: {dbname}")
                    hp_db.sql(f"DROP DATABASE IF EXISTS `{dbname}`; CREATE DATABASE `{dbname}` "
                              f"CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
                    dbuser = next(x["user"] for x in st["dbs"] if x["name"] == dbname)
                    try:
                        with gzip.open(f, "rb") as dump:
                            hp_db.load_sql(dbname, dbuser, dump)
                    except HelperError as e:
                        raise HelperError(f"{dbname} geri yuklenemedi: {e}")
                job.log("Veritabanlari geri yuklendi.")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    return {"restored": name}


def as_user(st, cmd, msg, timeout=7200):
    """Komutu site kullanicisi yetkisiyle calistirir."""
    uid, gid = site_ids(st)
    r = subprocess.run(cmd, cwd="/", user=uid, group=gid, extra_groups=[], umask=0o022, timeout=timeout,
                       stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                       env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"})
    if r.returncode:
        raise HelperError(f"{msg}: {(r.stderr or r.stdout)[-400:]}")


# ---------------- silinen sitelerin arşivi ----------------
# _deleted/<alan>-<zaman>                 dosyalar
# _deleted/<alan>-<zaman>-veritabanlari   veritabanı dökümleri
# _deleted/<alan>-<zaman>-yedekler        sitenin eski yedekleri
# _deleted/<alan>-<zaman>-loglar          ziyaretçi ve hata kayıtları
RETENTION_CONF = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT))) / "retention.json"
DELETED_RE = re.compile(r"(?P<domain>[a-z0-9.-]+)-(?P<ts>\d{8}-\d{6})(?:-(?P<kind>veritabanlari|yedekler|loglar))?")
DAY = 86400


def retention():
    """days: 0 = süresiz. since: süre en erken bu andan işler; güncellemeden önce birikmiş arşiv ilk gece silinmesin."""
    try:
        c = json.loads(RETENTION_CONF.read_text())
        return {"days": int(c["days"]), "since": int(c["since"])}
    except FileNotFoundError:
        c = {"days": 30, "since": int(time.time())}
        atomic(RETENTION_CONF, json.dumps(c), 0o600)
        return c
    except (ValueError, KeyError, TypeError):
        return {"days": 0, "since": int(time.time())}   # bozuk ayarla hiçbir şey silinmez


def deleted_items():
    c, out = retention(), []
    root = BACKUP_DIR / "_deleted"
    for p in root.iterdir() if root.is_dir() else []:
        m = DELETED_RE.fullmatch(p.name)
        if not m or not DOMAIN_RE.fullmatch(m["domain"]) or p.is_symlink() or not p.is_dir():
            continue   # adı tanınmayan (elle konmuş) bir şeye dokunulmaz
        try:
            ts = int(time.mktime(time.strptime(m["ts"], "%Y%m%d-%H%M%S")))
        except (ValueError, OverflowError):
            continue
        out.append({"name": p.name, "domain": m["domain"], "kind": m["kind"] or "dosyalar", "time": ts,
                    "expires": max(ts, c["since"]) + c["days"] * DAY if c["days"] else None})
    return sorted(out, key=lambda x: x["time"], reverse=True)


def retire(d, stamp=None):
    """Silinen sitenin yedekleri arşive taşınır: aynı alan adını sonra alan başka biri eskisinin yedeklerini görmesin."""
    src = BACKUP_DIR / d
    if src.is_symlink() or not src.is_dir():
        return None
    if not any(src.iterdir()):
        src.rmdir()
        return None
    arch = BACKUP_DIR / "_deleted"
    arch.mkdir(parents=True, exist_ok=True)
    dst = arch / f"{d}-{stamp or time.strftime('%Y%m%d-%H%M%S')}-yedekler"
    os.chmod(src, 0o700)
    src.rename(dst)
    return dst.name


NGINX_LOGS = Path("/var/log/nginx")


def retire_logs(d, stamp=None):
    """Silinen sitenin nginx kayıtları arşive taşınır: aynı alan adını sonra açan başka biri eski ziyaretçileri görmesin."""
    files = [f for k in ("access", "error") for f in NGINX_LOGS.glob(f"{d}.{k}.log*") if f.is_file() and not f.is_symlink()]
    if d.endswith(".invalid") or not any(f.stat().st_size for f in files):   # deneme sitesi ya da hiç ziyaret yok
        for f in files:
            f.unlink(missing_ok=True)
        return len(files)
    dst = BACKUP_DIR / "_deleted" / f"{d}-{stamp or time.strftime('%Y%m%d-%H%M%S')}-loglar"
    dst.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(BACKUP_DIR, 0o700)
    for f in files:
        shutil.move(str(f), str(dst / f.name))
    return len(files)


def orphan_logs():
    """Önceki sürümlerde silinmiş sitelerden kalan kayıtlar. Başka bir nginx ayarının kullandığı dosyaya dokunulmaz."""
    conf = "\n".join(f.read_text(errors="replace") for f in Path("/etc/nginx").glob("*-enabled/*") if f.is_file())
    names = {f.name.split(".access.log")[0] for f in NGINX_LOGS.glob("*.access.log*")}
    return [d for d in sorted(names) if DOMAIN_RE.fullmatch(d) and not sp(d).exists() and f"/{d}.access.log" not in conf]


def prune_deleted(job):
    """Süresi dolan arşivi siler; kaydı kalmamış sitelerin yedeklerini arşive alır (süreleri o anda başlar)."""
    root, n = BACKUP_DIR / "_deleted", 0
    with CONFIG_LOCK:
        for p in list(BACKUP_DIR.iterdir()) if BACKUP_DIR.is_dir() else []:
            # yeni indirilmiş uzak yedek, site yeniden açılana kadar bir hafta yerinde bekler
            if (DOMAIN_RE.fullmatch(p.name) and not p.is_symlink() and p.is_dir() and not sp(p.name).exists()
                    and not (WEB_ROOT / p.name).exists() and time.time() - p.stat().st_mtime > 7 * DAY and retire(p.name)):
                job.log(f"Silinmiş sitenin yedekleri arşive alındı: {p.name}")
        for d in orphan_logs():
            if retire_logs(d):
                job.log(f"Silinmiş sitenin ziyaretçi kayıtları arşive alındı: {d}")
    for x in deleted_items():
        if x["expires"] and x["expires"] <= time.time():
            shutil.rmtree(root / x["name"])
            job.log(f"Silinen sitenin arşivi süresi dolduğu için silindi: {x['name']}")
            n += 1
    return n


def a_deleted_list(p):
    out = deleted_items()
    for x in out:
        rc, du = run(["du", "-sb", str(BACKUP_DIR / "_deleted" / x["name"])], timeout=300)
        x["size"] = int(du.split()[0]) if rc == 0 and du else 0
        x["attachable"] = x["kind"] == "yedekler" and sp(x["domain"]).exists()
    return {"days": retention()["days"], "items": out}


def a_deleted_settings(p):
    c = {"days": check_int(p.get("days"), 0, 3650, "saklama süresi"), "since": retention()["since"]}
    atomic(RETENTION_CONF, json.dumps(c), 0o600)
    return {"days": c["days"]}


def a_deleted_attach(p):
    """Arşivdeki yedekleri, aynı alan adıyla yeniden açılmış siteye geri bağlar."""
    x = next((i for i in deleted_items() if i["name"] == p.get("name") and i["kind"] == "yedekler"), None)
    if not x:
        raise HelperError("arşiv bulunamadı")
    load(x["domain"])
    src, dst, n = BACKUP_DIR / "_deleted" / x["name"], site_dir(x["domain"]), 0
    for f in list(src.iterdir()):
        if f.is_file() and not f.is_symlink() and not (dst / f.name).exists():
            f.rename(dst / f.name)
            n += f.name.endswith(".tar.gz")
    if not any(src.iterdir()):
        src.rmdir()
    return {"domain": x["domain"], "count": n}


# ---------------- zamanlanmış yedekler ----------------

def _scheduled(job):
    sites = [st for st in all_states() if st["backup"].get("auto")]
    job.log(f"{len(sites)} site icin otomatik yedek")
    failed = []
    for st in sites:
        try:
            create_backup(job, st["domain"], "auto")
        except Exception as e:
            failed.append(st["domain"])
            job.log(f"{st['domain']}: HATA {e}")
    panel_backup(job)
    try:
        prune_deleted(job)
    except Exception as e:  # noqa: BLE001 - arşiv temizliği yedeklemeyi durdurmasın
        failed.append("silinen site arşivi")
        job.log(f"Silinen sitelerin arşivi temizlenemedi: {e}")
    try:
        import hp_mail
        hp_mail.nightly_backup(job, BACKUP_DIR)
    except Exception as e:  # noqa: BLE001 - e-posta yedeği hatası diğerlerini durdurmasın
        failed.append("e-posta")
        job.log(f"E-posta yedeği HATA: {e}")
    import hp_notify
    import hp_remote
    remote = None
    rc_conf = hp_remote.load_conf()
    if rc_conf["enabled"]:
        job.log("Uzak yedeğe kopyalanıyor...")
        try:
            remote = hp_remote.sync(job, rc_conf)
        except HelperError as e:
            job.log(f"Uzak yedek HATA: {e}")
            failed.append("uzak yedek")
            hp_notify.alert("backup", "remote", "Uzak yedek başarısız",
                            f"Yedekler uzak hedefe kopyalanamadı:\n{e}\n\nPanelde Ayarlar > Uzak yedek "
                            "bölümünden bağlantıyı test edebilirsin.", every=20 * 3600)
    if failed:
        hp_notify.alert("backup", "backup:" + ",".join(failed), "Otomatik yedekleme başarısız",
                        "Gece yedeklemesinde hata olan: " + ", ".join(failed)
                        + "\n\nAyrıntılar panelde İşler sayfasında.", every=20 * 3600)
        raise HelperError("basarisiz: " + ", ".join(failed))
    return {"sites": len(sites), "remote": remote}


def panel_backup(job):
    out = BACKUP_DIR / "_panel"
    out.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d-%H%M%S")
    tmpdb = out / f".panel-{ts}.db"
    rc, msg = run(["sqlite3", "/opt/hostpanel/data/panel.db", f".backup '{tmpdb}'"])
    items = ["var/lib/hostpanel-helper", "etc/nginx/hostpanel", "etc/nginx/sites-available"]
    target = out / f"panel-{ts}.tar.gz"
    cmd = ["tar", "-czf", str(target), "-C", "/"] + items
    if rc == 0:
        cmd += ["-C", str(out), tmpdb.name]
    must(cmd, "panel yedegi alinamadi")
    tmpdb.unlink(missing_ok=True)
    os.chmod(target, 0o600)
    for old in sorted(out.glob("panel-*.tar.gz"), reverse=True)[14:]:
        old.unlink()
    job.log(f"Panel yapilandirma yedegi: {target.name}")


def a_backup_scheduled(p):
    return start_job("backup", "Zamanlanmış yedekleme", _scheduled)


ACTIONS = {
    "backup_list": (a_backup_list, "free"),
    "backup_create": (a_backup_create, "free"),
    "backup_delete": (a_backup_delete, "free"),
    "backup_settings": (a_backup_settings, "lock"),
    "backup_download": (a_backup_download, "free"),
    "backup_restore": (a_backup_restore, "free"),
    "backup_scheduled": (a_backup_scheduled, "free"),
    "deleted_list": (a_deleted_list, "free"),
    "deleted_settings": (a_deleted_settings, "lock"),
    "deleted_attach": (a_deleted_attach, "lock"),
}
