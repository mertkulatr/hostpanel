"""E-posta (mailcow seçeneği): kurulum ve mailcow API üzerinden alan adı, kutu, yönlendirme, DKIM yönetimi."""
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path

from hp_core import (
    APT_ENV, MAILCOW_CONF, NGX_AVAIL, NGX_ENABLED, STATE_ROOT, HelperError, atomic, apt_update, check_int, must, run,
    start_job,
)

MAILCOW_DIR = MAILCOW_CONF.parent
CONF = STATE_ROOT / "mailcow.json"
ADMIN_FILE = STATE_ROOT / "mailcow-yonetici.txt"   # helper /root dizinine yazamaz (ProtectHome)
REPO = "https://github.com/mailcow/mailcow-dockerized"
GB = 1024 ** 3
MIN_RAM = 3 * GB          # altında kurulmaz; tam özellik için 6 GB önerilir
MIN_DISK = 20 * GB
HTTP_PORT, HTTPS_PORT = 18080, 18443   # yalnızca 127.0.0.1; dışarıya panelin nginx'i açar
COW_PORTS = {25: "SMTP", 110: "POP3", 143: "IMAP", 465: "SMTPS", 587: "Submission", 993: "IMAPS", 995: "POP3S",
             4190: "Sieve", HTTP_PORT: "HTTP", HTTPS_PORT: "HTTPS"}
VHOST = "hostpanel-mailcow"
DOMAIN_RE = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
LOCAL_RE = re.compile(r"[a-z0-9._+-]{1,64}")
EMAIL_RE = re.compile(r"[a-z0-9._+-]{1,64}@(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
PW_RE = re.compile(r"[^\s\x00]{8,128}")


def _conf_value(key):
    try:
        for line in (MAILCOW_DIR / "mailcow.conf").read_text().splitlines():
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return None


def hostname():
    return _conf_value("MAILCOW_HOSTNAME") or "localhost"


def _cfg():
    try:
        return json.loads(CONF.read_text())
    except (FileNotFoundError, ValueError):
        return None


def api(method, path, body=None, timeout=30):
    cfg = _cfg()
    if not cfg:
        raise HelperError("mailcow API yapilandirilmamis")
    port = _conf_value("HTTPS_PORT") or "443"
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"https://127.0.0.1:{port}/api/v1/{path}", data=data,
                                 method=method)
    req.add_header("X-API-Key", cfg["key"])
    req.add_header("Host", hostname())
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
            raw = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise HelperError(f"mailcow API HTTP {e.code}: {e.read()[:200].decode('utf-8', 'replace')}")
    except (urllib.error.URLError, OSError) as e:
        raise HelperError(f"mailcow API'ye ulasilamadi: {e}")
    try:
        res = json.loads(raw) if raw else None
    except ValueError:
        raise HelperError("mailcow API gecersiz yanit: " + raw[:200])
    if isinstance(res, dict) and res.get("type") == "error":
        raise HelperError("mailcow: " + str(res.get("msg")))
    return res


def _check_result(res):
    """mailcow add/edit/delete yanıtları: [{"type": "success"|"danger"|"error", "msg": ...}]"""
    items = res if isinstance(res, list) else [res]
    errs = [i for i in items if isinstance(i, dict) and i.get("type") in ("danger", "error")]
    if errs:
        msg = errs[0].get("msg")
        raise HelperError("mailcow: " + (", ".join(map(str, msg)) if isinstance(msg, list) else str(msg)))
    return res


def check_domain(d):
    if not isinstance(d, str) or not DOMAIN_RE.fullmatch(d):
        raise HelperError("gecersiz alan adi")
    return d


def check_email(e):
    if not isinstance(e, str) or not EMAIL_RE.fullmatch(e.lower()):
        raise HelperError("gecersiz e-posta adresi")
    return e.lower()


def check_pw(pw):
    if not isinstance(pw, str) or not PW_RE.fullmatch(pw):
        raise HelperError("sifre en az 8 karakter olmali ve bosluk icermemeli")
    return pw


# ---------------- kurulum ----------------

def status(p):
    cfg = _cfg()
    st = {"configured": bool(cfg), "hostname": hostname(), "webmail": f"https://{hostname()}/", "min_pw": 8,
          "installed": (MAILCOW_DIR / "mailcow.conf").exists()}
    if cfg:
        try:
            st["version"] = (api("GET", "get/status/version", timeout=10) or {}).get("version")
            st["ok"] = True
        except HelperError as e:
            st["ok"] = False
            st["error"] = str(e)
    return st


def a_mail_setup(p):
    if not (MAILCOW_DIR / "mailcow.conf").exists():
        raise HelperError("mailcow kurulu degil")
    return start_job("mail", "mailcow API kurulumu", _setup_job)


def _setup_job(job):
    conf = MAILCOW_DIR / "mailcow.conf"
    text = conf.read_text()
    key = _conf_value("API_KEY")
    if not key or not re.fullmatch(r"[A-Za-z0-9-]{20,}", key):
        key = "-".join(secrets.token_hex(6).upper() for _ in range(5))
    backup = conf.with_name("mailcow.conf.hostpanel-bak")
    if not backup.exists():
        atomic(backup, text, 0o600)
        job.log(f"mailcow.conf yedegi: {backup}")
    allow = "127.0.0.1,::1,172.22.1.1"
    net = _conf_value("IPV4_NETWORK")
    if net and re.fullmatch(r"\d+\.\d+\.\d+", net):
        allow = f"127.0.0.1,::1,{net}.1"
    lines, seen = [], set()
    for line in text.splitlines():
        if re.match(r"^#?\s*API_KEY=", line):
            line, _ = f"API_KEY={key}", seen.add("k")
        elif re.match(r"^#?\s*API_ALLOW_FROM=", line):
            line, _ = f"API_ALLOW_FROM={allow}", seen.add("a")
        lines.append(line)
    if "k" not in seen:
        lines.append(f"API_KEY={key}")
    if "a" not in seen:
        lines.append(f"API_ALLOW_FROM={allow}")
    atomic(conf, "\n".join(lines) + "\n", 0o600)
    job.log("API anahtari mailcow.conf'a yazildi, php-fpm-mailcow yeniden olusturuluyor...")
    rc, out = run(["docker", "compose", "up", "-d", "php-fpm-mailcow"], timeout=600,
                  cwd=str(MAILCOW_DIR))
    job.log(out[-1500:])
    if rc:
        raise HelperError("docker compose basarisiz")
    atomic(CONF, json.dumps({"key": key}), 0o600)
    import time
    for i in range(30):
        time.sleep(3)
        try:
            v = api("GET", "get/status/version", timeout=10)
            job.log(f"API calisiyor, mailcow surumu: {(v or {}).get('version')}")
            return {"ok": True}
        except HelperError as e:
            last = str(e)
    raise HelperError("API yanit vermedi: " + last)


# ---------------- otomatik kurulum ----------------

VHOST_TMPL = """# mailcow web arayuzu - helper/hp_mailcow.py uretir; elle duzenleme
server {{
    listen 80;
    listen [::]:80;
    server_name {host};
    server_tokens off;
    location ^~ /.well-known/acme-challenge/ {{
        root /var/lib/hostpanel-acme;
    }}
    location / {{
        return 301 https://$host$request_uri;
    }}
}}
server {{
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name {host};
    ssl_certificate {cert};
    ssl_certificate_key {key};
    include /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;
    server_tokens off;
    client_max_body_size 128m;
    location / {{
        proxy_pass http://127.0.0.1:{port}/;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_buffers 64 256k;
        proxy_buffer_size 128k;
        proxy_busy_buffers_size 512k;
        proxy_read_timeout 3600;
    }}
}}
"""

RENEW_HOOK = """#!/bin/sh
# hostpanel: mailcow sertifikasini yeniler
[ "$RENEWED_LINEAGE" = "/etc/letsencrypt/live/{host}" ] || exit 0
cd /opt/mailcow-dockerized || exit 0
install -m 0644 "$RENEWED_LINEAGE/fullchain.pem" data/assets/ssl/cert.pem
install -m 0600 "$RENEWED_LINEAGE/privkey.pem" data/assets/ssl/key.pem
docker compose restart postfix-mailcow dovecot-mailcow nginx-mailcow
systemctl reload nginx
"""


def check_requirements():
    """Kurulumdan önce: bellek, disk ve port denetimi."""
    import hp_mailown as own
    ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    if ram < MIN_RAM * 0.93:
        raise HelperError(f"mailcow en az 3 GB bellek ister (onerilen 6 GB), sunucuda {ram / GB:.1f} GB var")
    st = os.statvfs("/opt")
    if st.f_bavail * st.f_frsize < MIN_DISK:
        raise HelperError(f"mailcow icin en az 20 GB bos disk gerekir, {st.f_bavail * st.f_frsize / GB:.1f} GB var")
    busy = own.busy_ports(COW_PORTS)
    if busy:
        raise HelperError("bu portlar baska bir program tarafindan kullaniliyor: "
                          + ", ".join(f"{a} ({n})" for a, n in sorted(busy.items())))
    return ram


def _ssha256(pw):
    salt = secrets.token_bytes(8)
    return "{SSHA256}" + base64.b64encode(hashlib.sha256(pw.encode() + salt).digest() + salt).decode()


def _reset_admin(job):
    """mailcow herkesin bildiği varsayılan yönetici şifresiyle gelir; web arayüzü dışarı açılmadan değiştirilir."""
    pw = secrets.token_urlsafe(18)
    sql = ("DELETE FROM admin WHERE username='admin'; DELETE FROM domain_admins WHERE username='admin'; "
           f"INSERT INTO admin (username, password, superadmin, active) VALUES ('admin', '{_ssha256(pw)}', 1, 1); "
           "DELETE FROM tfa WHERE username='admin'; SELECT COUNT(*) FROM admin WHERE superadmin=1;")
    env = {**os.environ, "MYSQL_PWD": _conf_value("DBPASS") or ""}
    rc, out = 1, ""
    for _ in range(20):
        rc, cid = run(["docker", "compose", "ps", "-q", "mysql-mailcow"], cwd=str(MAILCOW_DIR))
        if rc == 0 and cid:
            rc, out = run(["docker", "exec", "-i", "-e", "MYSQL_PWD", cid.split()[0], "mysql", "-N",
                           "-u", _conf_value("DBUSER") or "mailcow", _conf_value("DBNAME") or "mailcow"],
                          env=env, input=sql)
            if rc == 0:
                break
        time.sleep(3)
    if rc:
        raise HelperError("mailcow yonetici sifresi degistirilemedi: " + out[-300:])
    atomic(ADMIN_FILE, f"mailcow yonetici arayuzu: https://{hostname()}/admin\nkullanici: admin\nsifre: {pw}\n", 0o600)
    job.log(f"mailcow yonetici sifresi degistirildi; sunucuda yalnizca root okuyabilir: {ADMIN_FILE}")


def _set_conf(values):
    f = MAILCOW_DIR / "mailcow.conf"
    lines = f.read_text().splitlines()
    for k, v in values.items():
        hit = [i for i, line in enumerate(lines) if line.startswith(k + "=")]
        if hit:
            lines[hit[0]] = f"{k}={v}"
        else:
            lines.append(f"{k}={v}")
    atomic(f, "\n".join(lines) + "\n", 0o600)


def _docker(job):
    if run(["docker", "compose", "version"])[0]:
        job.log("Docker kuruluyor...")
        rc, out = apt_update()
        if rc:
            raise HelperError("paket listesi alinamadi: " + out[-600:])
        must(["apt-get", "-o", "DPkg::Lock::Timeout=600", "install", "-y", "-q", "docker.io", "docker-compose-v2"],
             "Docker kurulamadi", 1800, env=APT_ENV)
    must(["apt-get", "-o", "DPkg::Lock::Timeout=600", "install", "-y", "-q", "git", "jq", "curl", "openssl"],
         "yardimci paketler kurulamadi", 900, env=APT_ENV)
    must(["systemctl", "enable", "--now", "docker"], "Docker baslatilamadi", 120)


def _expose(job, host):
    """Sertifika + panel nginx'i üzerinden web arayüzü."""
    import hp_mailown as own
    from hp_core import CONFIG_LOCK
    from hp_sites import nginx_test_reload

    def vhost():
        cert, key, _ = own.tls_paths(host)
        own.ACME.mkdir(parents=True, exist_ok=True)
        with CONFIG_LOCK:
            f, link = NGX_AVAIL / VHOST, NGX_ENABLED / VHOST
            atomic(f, VHOST_TMPL.format(host=host, cert=cert, key=key, port=HTTP_PORT))
            if not link.exists():
                link.symlink_to(f)

            def undo():
                link.unlink(missing_ok=True)
                f.unlink(missing_ok=True)
            nginx_test_reload(undo)
    vhost()
    if own._issue_cert(job, host, RENEW_HOOK, "hostpanel-mailcow.sh"):
        vhost()
        live = Path(f"/etc/letsencrypt/live/{host}")
        ssl_dir = MAILCOW_DIR / "data/assets/ssl"
        atomic(ssl_dir / "cert.pem", (live / "fullchain.pem").read_text(), 0o644)
        atomic(ssl_dir / "key.pem", (live / "privkey.pem").read_text(), 0o600)
        must(["docker", "compose", "restart", "postfix-mailcow", "dovecot-mailcow", "nginx-mailcow"],
             "sertifika servislere yuklenemedi", 600, cwd=str(MAILCOW_DIR))


def install_job(job, host):
    """Docker + mailcow kurulumu; yarıda kalırsa bu işin oluşturduğu her şey geri alınır."""
    ram = check_requirements()
    small = ram < 5.5 * GB
    _docker(job)
    if MAILCOW_DIR.exists():
        raise HelperError(f"{MAILCOW_DIR} zaten var; icinde baska bir kurulum olabilir, dokunulmadi")
    try:
        job.log("mailcow indiriliyor...")
        must(["git", "clone", "-q", REPO, str(MAILCOW_DIR)], "mailcow indirilemedi", 900)
        (MAILCOW_DIR / ".env").exists() or (MAILCOW_DIR / ".env").is_symlink() or \
            (MAILCOW_DIR / ".env").symlink_to("mailcow.conf")
        tz = run(["timedatectl", "show", "-p", "Timezone", "--value"])[1] or "UTC"
        env = {**os.environ, "MAILCOW_HOSTNAME": host, "MAILCOW_TZ": tz, "MAILCOW_BRANCH": "master",
               "SKIP_CLAMD": "y" if small else "n", "TERM": "dumb"}
        job.log("Ayarlar olusturuluyor..." + (" (bellek az: ClamAV ve tam metin arama kapali)" if small else ""))
        must(["bash", "./generate_config.sh"], "mailcow ayarlari olusturulamadi", 600, input="y\n" * 10, env=env,
             cwd=str(MAILCOW_DIR))
        if not MAILCOW_CONF.exists():
            raise HelperError("mailcow.conf olusmadi")
        _set_conf({"HTTP_PORT": HTTP_PORT, "HTTP_BIND": "127.0.0.1", "HTTPS_PORT": HTTPS_PORT,
                   "HTTPS_BIND": "127.0.0.1", "HTTP_REDIRECT": "n", "SKIP_LETS_ENCRYPT": "y",
                   **({"SKIP_FTS": "y"} if small else {})})
        job.log("Konteynerler indiriliyor (birkac GB, internet hizina gore 5-15 dakika)...")
        must(["docker", "compose", "pull", "-q"], "konteynerler indirilemedi", 5400, cwd=str(MAILCOW_DIR))
        job.log("Konteynerler baslatiliyor...")
        must(["docker", "compose", "up", "-d"], "mailcow baslatilamadi", 1800, cwd=str(MAILCOW_DIR))
        _setup_job(job)
        _reset_admin(job)
        _expose(job, host)
    except BaseException:
        job.log("Kurulum tamamlanamadi, yapilanlar geri aliniyor...")
        _remove_vhost()
        if MAILCOW_CONF.exists():
            run(["docker", "compose", "down", "-v", "--remove-orphans"], timeout=900, cwd=str(MAILCOW_DIR))
        shutil.rmtree(MAILCOW_DIR, ignore_errors=True)
        CONF.unlink(missing_ok=True)
        raise
    job.log(f"mailcow hazir: https://{host}/")
    return {"host": host}


def _remove_vhost():
    from hp_core import CONFIG_LOCK
    Path("/etc/letsencrypt/renewal-hooks/deploy/hostpanel-mailcow.sh").unlink(missing_ok=True)
    with CONFIG_LOCK:
        if (NGX_AVAIL / VHOST).exists() or (NGX_ENABLED / VHOST).is_symlink():
            (NGX_ENABLED / VHOST).unlink(missing_ok=True)
            (NGX_AVAIL / VHOST).unlink(missing_ok=True)
            run(["systemctl", "reload", "nginx"])


def disable_job(job):
    must(["docker", "compose", "down"], "mailcow durdurulamadi", 900, cwd=str(MAILCOW_DIR))
    _remove_vhost()
    job.log("mailcow durduruldu. Kutular ve iletiler (Docker birimleri) silinmedi; yeniden acarsan geri gelir.")
    return {"active": False}


def enable_job(job):
    must(["docker", "compose", "up", "-d"], "mailcow baslatilamadi", 1800, cwd=str(MAILCOW_DIR))
    if not _cfg():
        _setup_job(job)
    if _conf_value("HTTP_BIND") == "127.0.0.1" and _conf_value("HTTP_PORT") == str(HTTP_PORT):
        _expose(job, hostname())
    job.log("mailcow yeniden calisiyor.")
    return {"host": hostname()}


# ---------------- alan adları ----------------

MB = 1024 * 1024


def domains(p):
    res = api("GET", "get/domain/all") or []
    out = []
    for d in res if isinstance(res, list) else []:
        out.append({"domain": d.get("domain_name"), "active": str(d.get("active")) == "1",
                    "mailboxes": int(d.get("mboxes_in_domain") or 0),
                    "max_mailboxes": int(d.get("max_num_mboxes_for_domain") or 0),
                    "aliases": int(d.get("aliases_in_domain") or 0),
                    "quota_used": int(d.get("bytes_total") or 0),
                    "quota": int(d.get("max_quota_for_domain") or 0),
                    "def_quota": int(d.get("def_quota_for_mbox") or 0),
                    "max_quota_mbox": int(d.get("max_quota_for_mbox") or 0),
                    "description": d.get("description") or ""})
    return out


def domain_add(p):
    d = check_domain(p.get("domain"))
    mboxes = check_int(p.get("mailboxes", 10), 1, 1000, "posta kutusu sayisi")
    quota = check_int(p.get("quota_mb", 10240), 100, 1024 * 1024, "toplam kota")
    # max_quota_mb: posta kutusu başına üst sınır (paketteki kişi başı kota); yoksa toplam kota
    maxq = check_int(p.get("max_quota_mb") or quota, 10, quota, "posta kutusu basina kota")
    defq = check_int(min(int(p.get("def_quota_mb") or 2048), maxq), 10, maxq, "varsayilan kota")
    body = {"domain": d, "description": str(p.get("description", ""))[:100],
            "aliases": 400, "mailboxes": mboxes, "defquota": defq, "maxquota": maxq,
            "quota": quota, "active": 1, "rl_value": "", "rl_frame": "s", "backupmx": 0,
            "relay_all_recipients": 0, "restart_sogo": 1}
    _check_result(api("POST", "add/domain", body))
    try:
        _check_result(api("POST", "add/dkim", {"domains": d, "dkim_selector": "dkim",
                                                 "key_size": 2048}))
    except HelperError:
        pass
    return {"domain": d}


def domain_edit(p):
    d = check_domain(p.get("domain"))
    attr = {}
    if "active" in p:
        attr["active"] = 1 if p.get("active") else 0
    if "mailboxes" in p:
        attr["mailboxes"] = check_int(p["mailboxes"], 1, 1000, "posta kutusu sayisi")
    if "quota_mb" in p:
        attr["quota"] = attr["maxquota"] = check_int(p["quota_mb"], 100, 1024 * 1024, "kota")
    if p.get("max_quota_mb"):
        attr["maxquota"] = check_int(p["max_quota_mb"], 10, attr.get("quota") or 1024 * 1024, "posta kutusu basina kota")
    if "def_quota_mb" in p:
        attr["defquota"] = check_int(p["def_quota_mb"], 10, 1024 * 1024, "varsayilan kota")
    _check_result(api("POST", "edit/domain", {"items": [d], "attr": attr}))
    return {"domain": d}


def domain_delete(p):
    d = check_domain(p.get("domain"))
    _check_result(api("POST", "delete/domain", [d]))
    return {"deleted": d}


# ---------------- posta kutuları ----------------

def mailboxes(p):
    d = check_domain(p.get("domain"))
    res = api("GET", f"get/mailbox/all/{d}") or []
    out = []
    for m in res if isinstance(res, list) else []:
        out.append({"username": m.get("username"), "name": m.get("name") or "",
                    "active": str(m.get("active")) == "1" or m.get("active") is True
                    or str(m.get("active_int")) == "1",
                    "quota": int(m.get("quota") or 0), "quota_used": int(m.get("quota_used") or 0),
                    "messages": int(m.get("messages") or 0),
                    "last_login": (m.get("last_imap_login") or 0)})
    return out


def mailbox_add(p):
    d = check_domain(p.get("domain"))
    local = str(p.get("local_part", "")).lower()
    if not LOCAL_RE.fullmatch(local):
        raise HelperError("gecersiz kullanici adi (harf, rakam . _ + -)")
    pw = check_pw(p.get("password"))
    quota = check_int(p.get("quota_mb", 2048), 0, 1024 * 1024, "kota")
    body = {"local_part": local, "domain": d, "name": str(p.get("name", ""))[:100],
            "quota": quota, "password": pw, "password2": pw, "active": "1",
            "force_pw_update": "0", "tls_enforce_in": "0", "tls_enforce_out": "0"}
    _check_result(api("POST", "add/mailbox", body))
    return {"username": f"{local}@{d}"}


def _bound(p):
    """Müşteri hesapları için: posta kutusu verilen alan adına ait olmalı."""
    u = check_email(p.get("username"))
    if p.get("domain") is not None and not u.endswith("@" + check_domain(p.get("domain"))):
        raise HelperError("bu posta kutusu bu alan adina ait degil")
    return u


def mailbox_edit(p):
    u = _bound(p)
    attr = {}
    if p.get("password"):
        pw = check_pw(p["password"])
        attr["password"] = attr["password2"] = pw
    if "quota_mb" in p and p["quota_mb"] not in (None, ""):
        attr["quota"] = check_int(p["quota_mb"], 0, 1024 * 1024, "kota")
    if "active" in p:
        attr["active"] = "1" if p.get("active") else "0"
    if "name" in p and p["name"] is not None:
        attr["name"] = str(p["name"])[:100]
    if not attr:
        raise HelperError("degisiklik yok")
    _check_result(api("POST", "edit/mailbox", {"items": [u], "attr": attr}))
    return {"username": u}


def mailbox_delete(p):
    u = _bound(p)
    _check_result(api("POST", "delete/mailbox", [u]))
    return {"deleted": u}


# ---------------- yönlendirmeler (alias) ----------------

def aliases(p):
    d = check_domain(p.get("domain"))
    res = api("GET", "get/alias/all") or []
    out = []
    for a in res if isinstance(res, list) else []:
        addr = a.get("address", "")
        if addr.endswith("@" + d) or addr == "@" + d:
            out.append({"id": a.get("id"), "address": addr, "goto": a.get("goto", ""),
                        "active": str(a.get("active")) == "1" or str(a.get("active_int")) == "1"})
    return out


def alias_add(p):
    d = check_domain(p.get("domain"))
    addr = str(p.get("address", "")).lower().strip()
    if addr.startswith("@"):
        if addr != "@" + d:
            raise HelperError("catch-all adresi bu alan adina ait olmali")
    else:
        addr = check_email(addr)
        if not addr.endswith("@" + d):
            raise HelperError("adres bu alan adina ait olmali")
    gotos = [g.strip().lower() for g in re.split(r"[,\s]+", str(p.get("goto", ""))) if g.strip()]
    if not gotos or len(gotos) > 50:
        raise HelperError("en az bir hedef adres gir")
    for g in gotos:
        check_email(g)
    _check_result(api("POST", "add/alias", {"address": addr, "goto": ",".join(gotos),
                                             "active": "1"}))
    return {"address": addr}


def alias_delete(p):
    aid = p.get("id")
    if not isinstance(aid, (int, str)) or not str(aid).isdigit():
        raise HelperError("gecersiz id")
    if p.get("domain") is not None:
        d = check_domain(p.get("domain"))
        if not any(str(a["id"]) == str(aid) for a in aliases({"domain": d})):
            raise HelperError("bu yonlendirme bu alan adina ait degil")
    _check_result(api("POST", "delete/alias", [str(aid)]))
    return {"deleted": aid}


# ---------------- DKIM / DNS ----------------

def dns(p):
    d = check_domain(p.get("domain"))
    host = hostname()
    dkim = None
    try:
        res = api("GET", f"get/dkim/{d}")
        if isinstance(res, dict) and res.get("dkim_txt"):
            dkim = {"selector": res.get("dkim_selector", "dkim"), "txt": res["dkim_txt"],
                    "length": res.get("length")}
    except HelperError:
        pass
    recs = [
        {"type": "MX", "name": d, "value": f"10 {host}"},
        {"type": "TXT", "name": d, "value": f"v=spf1 mx a:{host} -all"},
        {"type": "TXT", "name": f"_dmarc.{d}", "value": f"v=DMARC1; p=quarantine; rua=mailto:postmaster@{d}"},
        {"type": "CNAME", "name": f"autodiscover.{d}", "value": host},
        {"type": "CNAME", "name": f"autoconfig.{d}", "value": host},
        {"type": "SRV", "name": f"_autodiscover._tcp.{d}", "value": f"0 1 443 {host}"},
    ]
    if dkim:
        recs.append({"type": "TXT", "name": f"{dkim['selector']}._domainkey.{d}",
                     "value": dkim["txt"]})
    # mevcut kayıtları kontrol et
    for r in recs:
        if r["type"] in ("MX", "TXT", "CNAME"):
            rc, out = run(["dig", "+short", r["type"], r["name"]], timeout=10)
            r["current"] = out.replace('"', "").replace("\n", " | ") if rc == 0 else ""
    return {"records": recs, "dkim": bool(dkim), "hostname": host}


def dkim_generate(p):
    d = check_domain(p.get("domain"))
    _check_result(api("POST", "add/dkim", {"domains": d, "dkim_selector": "dkim",
                                             "key_size": 2048}))
    return {"domain": d}
