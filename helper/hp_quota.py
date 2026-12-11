"""Site disk kotaları.

Her site kendi Linux kullanıcısıyla çalışır. Dosya sisteminde kullanıcı kotası (journaled quota) açıksa
kota çekirdek tarafından sert biçimde uygulanır (setquota). Açık değilse kullanım saatlik ölçülür,
kotayı aşan sitede panelden dosya yükleme / düzenleme / içe aktarma engellenir (yumuşak kota).
Kullanım = site dizini + sitenin veritabanları.
"""
import os
import shutil
import threading
import time
import traceback
from pathlib import Path

from hp_core import HelperError, STATE_DIR, check_domain, check_int, load, must, run, save, start_job

WEB_ROOT = Path(os.environ.get("HP_WEB_ROOT", "/var/www"))
MNT = os.environ.get("HP_QUOTA_MNT", "")
FSTAB = Path(os.environ.get("HP_FSTAB", "/etc/fstab"))
OPTS = "usrjquota=aquota.user,jqfmt=vfsv1"
_LOCK = threading.Lock()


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


def _db_sizes():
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


def usage(st, dbsizes=None):
    import hp_sites
    hp_sites.du_forget(WEB_ROOT / st["domain"])
    files = hp_sites.disk_usage(WEB_ROOT / st["domain"])
    dbsizes = _db_sizes() if dbsizes is None else dbsizes
    dbs = sum(dbsizes.get(x["name"], 0) for x in st.get("dbs", []) if isinstance(x, dict))
    return files + dbs


def apply(st, mnt=None):
    """Kotayı çekirdeğe uygular (sert mod açıksa)."""
    mnt = mnt or mountpoint()
    if not hard_on(mnt):
        return False
    kb = int(st.get("quota_mb") or 0) * 1024
    must(["setquota", "-u", st["user"], str(kb), str(kb), "0", "0", mnt], "kota uygulanamadi")
    return True


def clear(user):
    """Site silinirken kullanıcının kotasını sıfırla (aynı uid sonra başka siteye verilirse)."""
    if shutil.which("setquota") and hard_on():
        run(["setquota", "-u", user, "0", "0", "0", "0", mountpoint()], timeout=15)


def check_one(st, dbsizes=None):
    used = usage(st, dbsizes)
    q = int(st.get("quota_mb") or 0)
    st["usage_bytes"] = used
    st["usage_ts"] = int(time.time())
    over = bool(q) and used > q * 1024 * 1024
    was = bool(st.get("over_quota"))
    st["over_quota"] = over
    save(st)
    if over and not was:
        try:
            import hp_notify
            hp_notify.alert("disk", f"quota:{st['domain']}", f"{st['domain']} disk kotasını aştı",
                            f"{st['domain']} sitesi {used // (1024 * 1024)} MB kullanıyor, kotası {q} MB.\n"
                            "Panelden dosya yükleme ve düzenleme kota altına inene kadar kapalı.")
        except Exception:  # noqa: BLE001
            pass
    return {"domain": st["domain"], "quota_mb": q, "usage": used, "over_quota": over}


def check_all():
    out = []
    dbsizes = _db_sizes()
    with _LOCK:
        for f in sorted(STATE_DIR.glob("*.json")):
            try:
                st = load(f.stem)
                out.append(check_one(st, dbsizes))
            except Exception:  # noqa: BLE001
                traceback.print_exc()
    return out


def loop():
    time.sleep(int(os.environ.get("HP_QUOTA_DELAY", "120")))
    while True:
        try:
            check_all()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(3600)


# ---------------- eylemler ----------------

def a_site_quota_set(p):
    d = check_domain(p.get("domain"))
    mb = check_int(p.get("quota_mb", 0), 0, 50 * 1024 * 1024, "kota (MB)")
    st = load(d)
    st["quota_mb"] = mb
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


ACTIONS = {
    "site_quota_set": (a_site_quota_set, "lock"),
    "quota_check": (a_quota_check, "free"),
    "quota_status": (a_quota_status, "free"),
    "quota_enable": (a_quota_enable, "lock"),
}

