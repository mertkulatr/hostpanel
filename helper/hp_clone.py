"""Site klonlama: dosyalar, veritabanları ve ayarlar yeni bir alan adına kopyalanır (staging)."""
import io
import os
import re
import subprocess
import tempfile

from hp_core import (
    CONFIG_LOCK, WEB_ROOT, HelperError, check_bool, check_domain, load, save, site_ids, start_job,
)
import hp_db
import hp_files
from hp_sites import a_site_create, apply_vhost, du_forget, fpm_reload, rewrite_pool
from hp_siteext import _used_names

COPY_KEYS = ("ini", "block_exec", "pool", "web")


def a_site_clone(p):
    src = check_domain(p.get("domain"))
    dst = check_domain(str(p.get("target", "")).strip().lower())
    copy_dbs = check_bool(p.get("copy_dbs"), "copy_dbs")
    load(src)
    if src == dst:
        raise HelperError("hedef alan adi kaynakla ayni olamaz")
    if dst in _used_names(src) or (WEB_ROOT / dst).exists():
        raise HelperError(f"{dst} zaten kullaniliyor")
    return start_job("clone", f"Klonlama: {src} → {dst}", _clone_job, src, dst, copy_dbs, domain=src)


def _wp_config_update(job, dst, mapping):
    """wp-config.php varsa veritabanı bilgilerini ve site adresini günceller."""
    st = load(dst)
    try:
        cfg = hp_files.worker(st, {"op": "read", "path": "public_html/wp-config.php"})["content"]
    except HelperError:
        return False
    m = re.search(r"define\(\s*'DB_NAME'\s*,\s*'([^']*)'\s*\)", cfg)
    if not m or m.group(1) not in mapping:
        job.log("wp-config.php bulundu ama veritabani eslesmedi; elle guncellenmeli")
        return False
    new = mapping[m.group(1)]
    for key, val in (("DB_NAME", new["name"]), ("DB_USER", new["user"]), ("DB_PASSWORD", new["password"])):
        cfg = re.sub(rf"define\(\s*'{key}'\s*,\s*'[^']*'\s*\)", lambda _m, k=key, v=val: f"define( '{k}', '{v}' )", cfg)
    hp_files.a_file_write({"domain": dst, "path": "public_html/wp-config.php", "content": cfg})
    hp_files.worker(st, {"op": "chmod", "path": "public_html/wp-config.php", "mode": "640"})
    prefix = re.search(r"\$table_prefix\s*=\s*'([A-Za-z0-9_]+)'", cfg)
    tp = prefix.group(1) if prefix else "wp_"
    scheme = "https" if st.get("ssl") else "http"
    try:
        hp_db.load_sql(new["name"], new["user"], io.BytesIO(
            f"UPDATE `{tp}options` SET option_value='{scheme}://{dst}' "
            f"WHERE option_name IN ('siteurl','home');\n".encode()))
        job.log(f"WordPress: wp-config.php ve siteurl/home -> {scheme}://{dst}")
    except HelperError as e:
        job.log(f"WordPress siteurl guncellenemedi: {e}")
    return True


def _copy_files(s, d):
    """public_html'i iki sitenin kendi kullanicilariyla kopyalar: root ne kaynakta link izler ne hedefe yazar."""
    hp_files.worker(d, {"op": "delete", "paths": ["public_html/index.html"]})
    (su, sg), (du, dg) = site_ids(s), site_ids(d)
    env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}
    with tempfile.TemporaryFile() as e1, tempfile.TemporaryFile() as e2:
        rd = subprocess.Popen(["tar", "-cf", "-", "-C", str(WEB_ROOT / s["domain"] / "public_html"), "."],
                              stdout=subprocess.PIPE, stderr=e1, user=su, group=sg, extra_groups=[], cwd="/", env=env)
        wr = subprocess.Popen(["tar", "-xpf", "-", "--no-same-owner", "-C", str(WEB_ROOT / d["domain"] / "public_html")],
                              stdin=rd.stdout, stdout=subprocess.DEVNULL, stderr=e2, user=du, group=dg,
                              extra_groups=[], umask=0o022, cwd="/", env=env)
        rd.stdout.close()
        try:
            wrc, rrc = wr.wait(7200), rd.wait(60)
        except subprocess.TimeoutExpired:
            wr.kill()
            rd.kill()
            raise HelperError("dosya kopyalama zaman asimina ugradi")
        if wrc or rrc not in (0, 1):  # 1: okunurken degisen dosya (calisan site)
            e1.seek(0)
            e2.seek(0)
            raise HelperError("dosyalar kopyalanamadi: "
                              + (e1.read(300) + e2.read(300)).decode("utf-8", "replace"))


def _clone_job(job, src, dst, copy_dbs):
    s = load(src)
    with CONFIG_LOCK:
        job.log(f"Yeni site olusturuluyor: {dst} (PHP {s['php']})")
        a_site_create({"domain": dst, "php": s["php"]})
        d = load(dst)
        for k in COPY_KEYS:
            if k in s:
                d[k] = s[k]
        rewrite_pool(d)
        apply_vhost(d)
        save(d)
        fpm_reload(d["php"])
    if (WEB_ROOT / src / "public_html").is_symlink():
        raise HelperError("kaynak sitenin public_html dizini sembolik link; klonlanamaz")
    job.log("Dosyalar kopyalaniyor...")
    _copy_files(s, d)
    os.chown(WEB_ROOT / dst / "public_html", os.stat(WEB_ROOT / dst / "public_html").st_uid,
             __import__("grp").getgrnam("www-data").gr_gid)
    os.chmod(WEB_ROOT / dst / "public_html", 0o750)
    du_forget(WEB_ROOT / dst)
    mapping = {}
    if copy_dbs:
        sp = hp_db.prefix(src) + "_"
        for db in s["dbs"]:
            suffix = db["name"][len(sp):] if db["name"].startswith(sp) else db["name"]
            suffix = re.sub(r"[^a-z0-9_]", "", suffix)[:32] or "db"
            with CONFIG_LOCK:
                new = hp_db.a_db_create({"domain": dst, "name": suffix})
            job.log(f"Veritabani kopyalaniyor: {db['name']} -> {new['name']}")
            dump = subprocess.Popen(["mariadb-dump", "--single-transaction", "--quick", "--routines",
                                     "--triggers", "--default-character-set=utf8mb4", db["name"]],
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            ierr = ""
            try:
                hp_db.load_sql(new["name"], new["user"], dump.stdout)
            except HelperError as e:
                ierr = str(e)
            dump.stdout.close()
            derr = dump.stderr.read().decode("utf-8", "replace")
            if dump.wait() != 0 or ierr:
                raise HelperError(f"{db['name']} kopyalanamadi: {(derr + ierr)[-400:]}")
            mapping[db["name"]] = new
        _wp_config_update(job, dst, mapping)
    creds = [{"from": k, "name": v["name"], "user": v["user"], "password": v["password"]}
             for k, v in mapping.items()]
    for c in creds:
        job.log(f"Yeni veritabani: {c['name']} / kullanici {c['user']} / sifre {c['password']}")
    job.log(f"Klon hazir: http://{dst}  (SSL gerekiyorsa sitenin Genel sekmesinden acilabilir)")
    return {"target": dst, "dbs": creds}


ACTIONS = {
    "site_clone": (a_site_clone, "free"),
}
