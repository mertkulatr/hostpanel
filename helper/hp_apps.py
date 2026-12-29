"""Tek tıkla uygulama kurulumu (WordPress)."""
import hashlib
import io
import os
import re
import secrets
import subprocess
import time
from pathlib import Path
from urllib.parse import urlencode

from hp_core import (
    CONFIG_LOCK, WEB_ROOT, HelperError, check_domain, load, run, site_ids, start_job,
)
import hp_db
from hp_files import worker
from hp_sites import du_forget

CACHE = Path("/var/cache/hostpanel")
WP_URL = "https://wordpress.org/latest.tar.gz"
USER_RE = re.compile(r"[A-Za-z0-9_.@-]{3,60}")
EMAIL_RE = re.compile(r"[^@\s]{1,64}@[^@\s]{3,253}")


def _wp_tarball(job):
    CACHE.mkdir(parents=True, exist_ok=True)
    os.chmod(CACHE, 0o755)
    tgz = CACHE / "wordpress-latest.tar.gz"
    if tgz.exists() and time.time() - tgz.stat().st_mtime < 86400:
        job.log("WordPress arsivi onbellekten kullaniliyor")
        return tgz
    job.log("WordPress indiriliyor...")
    part = tgz.with_suffix(".part")
    rc, out = run(["curl", "-fsSL", "-m", "300", "-o", str(part), WP_URL], timeout=320)
    if rc:
        raise HelperError("WordPress indirilemedi: " + out[-300:])
    rc, sha = run(["curl", "-fsSL", "-m", "30", WP_URL + ".sha1"], timeout=40)
    h = hashlib.sha1(part.read_bytes()).hexdigest()
    if rc or not re.fullmatch(r"[0-9a-f]{40}", sha.strip()) or sha.strip() != h:
        part.unlink(missing_ok=True)
        raise HelperError("WordPress arsivinin SHA1 dogrulamasi basarisiz")
    os.chmod(part, 0o644)
    os.replace(part, tgz)
    job.log(f"Indirildi ve dogrulandi (sha1 {h[:12]}...)")
    return tgz


def a_wp_install(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    title = str(p.get("title") or d)[:100]
    admin = str(p.get("admin_user") or "admin")
    if not USER_RE.fullmatch(admin) or admin.lower() in ("admin", "administrator", "root"):
        raise HelperError("yonetici kullanici adi 3-60 karakter olmali ve 'admin' olmamali")
    email = str(p.get("admin_email") or "")
    if not EMAIL_RE.fullmatch(email):
        raise HelperError("gecerli bir yonetici e-postasi gir")
    pw = str(p.get("admin_password") or "") or secrets.token_urlsafe(14)
    if len(pw) < 10:
        raise HelperError("yonetici sifresi en az 10 karakter olmali")
    listing = worker(st, {"op": "list", "path": "public_html"})
    names = {i["name"] for i in listing["items"]} - {"index.html", ".well-known"}
    if names:
        raise HelperError("public_html bos degil; once dosyalari temizle veya baska bir site kullan")
    hp_db.room(p.get("limits"))
    return start_job("wordpress", f"WordPress kurulumu: {d}", _wp_job, d, title, admin, email, pw, p.get("limits"),
                     domain=d)


def _wp_job(job, d, title, admin, email, pw, limits=None):
    st = load(d)
    tgz = _wp_tarball(job)
    with CONFIG_LOCK:
        name = None
        for suffix in ["wp"] + [f"wp{i}" for i in range(2, 10)]:
            cand = f"{hp_db.prefix(d)}_{suffix}"
            if not hp_db.db_exists(cand):
                name = suffix
                break
        if not name:
            raise HelperError("uygun veritabani adi bulunamadi")
        db = hp_db.a_db_create({"domain": d, "name": name, "limits": limits})
    job.log(f"Veritabani olusturuldu: {db['name']}")
    uid, gid = site_ids(st)
    pub = WEB_ROOT / d / "public_html"
    job.log("Dosyalar aciliyor (site kullanicisi olarak)...")
    r = subprocess.run(["tar", "-xzf", str(tgz), "--strip-components=1", "--no-same-owner",
                        "-C", str(pub)], user=uid, group=gid, extra_groups=[], umask=0o022,
                       capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise HelperError("arsiv acilamadi: " + r.stderr[-300:])
    worker(st, {"op": "delete", "paths": ["public_html/index.html"]})
    sample = worker(st, {"op": "read", "path": "public_html/wp-config-sample.php"})["content"]
    cfg = (sample.replace("database_name_here", db["name"])
           .replace("username_here", db["user"])
           .replace("password_here", db["password"])
           .replace("'localhost'", "'localhost'"))
    salts = "\n".join(
        f"define( '{k}', '{secrets.token_urlsafe(48)}' );"
        for k in ("AUTH_KEY", "SECURE_AUTH_KEY", "LOGGED_IN_KEY", "NONCE_KEY",
                  "AUTH_SALT", "SECURE_AUTH_SALT", "LOGGED_IN_SALT", "NONCE_SALT"))
    cfg = re.sub(r"define\(\s*'AUTH_KEY'.*?define\(\s*'NONCE_SALT',\s*'put your unique phrase here'\s*\);",
                 lambda m: salts, cfg, flags=re.S)
    extra = ("define( 'FS_METHOD', 'direct' );\n"
             "define( 'DISALLOW_FILE_EDIT', true );\n"
             "if ( isset( $_SERVER['HTTP_X_FORWARDED_PROTO'] ) && $_SERVER['HTTP_X_FORWARDED_PROTO'] === 'https' ) { $_SERVER['HTTPS'] = 'on'; }\n")
    cfg = cfg.replace("/* That's all, stop editing!", extra + "\n/* That's all, stop editing!")
    import hp_files
    hp_files.a_file_write({"domain": d, "path": "public_html/wp-config.php", "content": cfg})
    worker(st, {"op": "chmod", "path": "public_html/wp-config.php", "mode": "640"})
    job.log("wp-config.php olusturuldu (benzersiz anahtarlarla)")
    du_forget(WEB_ROOT / d)

    scheme = "https" if st.get("ssl") else "http"
    port = "443" if scheme == "https" else "80"
    url = f"{scheme}://{d}"
    job.log("WordPress kurulumu tamamlaniyor...")
    # form stdin'den gider: komut satirindaki sifreyi sunucudaki baska kullanicilar gorebilirdi
    form = urlencode({"weblog_title": title, "user_name": admin, "admin_password": pw, "admin_password2": pw,
                      "pw_weak": "1", "admin_email": email, "blog_public": "1", "language": ""})
    ok = False
    for i in range(3):
        # Başka bir site açılırken PHP yeniden yüklenirse istek yarıda kesilebilir; WordPress eksik kurulumu kaldığı yerden tamamlar
        if i:
            time.sleep(2)
        rc, out = run(["curl", "-sk", "-m", "120", "--resolve", f"{d}:{port}:127.0.0.1",
                       "-o", "/dev/null", "-w", "%{http_code}", "--data-binary", "@-",
                       f"{url}/wp-admin/install.php?step=2"], timeout=150, input=form)
        if rc == 0 and out.strip() == "200":
            try:
                n = hp_db.load_sql(db["name"], db["user"], io.BytesIO(b"SELECT COUNT(*) FROM `wp_users`;\n")).strip()
                ok = n.isdigit() and int(n) >= 1
            except HelperError:
                ok = False
        if ok:
            break
        job.log(f"Kurulum istegi tamamlanamadi (HTTP {out.strip()[-60:]}), deneme {i + 1}/3")
    if ok:
        job.log(f"Kurulum tamam. Yonetim: {url}/wp-admin/  Kullanici: {admin}")
    else:
        job.log(f"Otomatik kurulum adimi tamamlanamadi (HTTP {out.strip()}). "
                f"{url}/wp-admin/install.php adresinden bitirebilirsin.")
    return {"url": url, "admin_url": f"{url}/wp-admin/", "admin_user": admin,
            "admin_password": pw, "db": db["name"], "auto_install": ok}


ACTIONS = {
    "wp_install": (a_wp_install, "free"),
}
