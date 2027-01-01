"""Site yaşam döngüsü: oluşturma, silme, PHP, ini, nginx, SSL, güvenlik, loglar, DNS."""
import errno
import json
import os
import re
import shutil
import socket
import stat
import threading
import time
from pathlib import Path

from hp_core import (
    CONFIG_LOCK, CUSTOM_DIR, PANEL_DOMAIN, NGX_AVAIL, NGX_ENABLED, PHP_DIR, STATE_DIR, WEB_ROOT, BACKUP_DIR,
    HelperError, all_states, atomic, cert_end, check_bool, check_domain, check_php, check_int, installed_php, load,
    must, run, save, sp, uname, start_job,
)

INI_RULES = {
    "memory_limit": re.compile(r"-1|\d{1,5}[KMG]?"),
    "upload_max_filesize": re.compile(r"\d{1,5}[KMG]?"),
    "post_max_size": re.compile(r"\d{1,5}[KMG]?"),
    "max_execution_time": re.compile(r"\d{1,5}"),
    "max_input_time": re.compile(r"-1|\d{1,5}"),
    "max_input_vars": re.compile(r"\d{1,6}"),
    "display_errors": re.compile(r"On|Off"),
    "date.timezone": re.compile(r"[A-Za-z]+(/[A-Za-z_+-]+){0,2}"),
}
FORBIDDEN = re.compile(
    r"(^|[;{}])\s*(include|alias|root|listen|server_name|load_module|perl\w*|"
    r"js_\w+|\w*lua\w*|env|user|daemon|pid|fastcgi_pass|uwsgi_pass|scgi_pass|"
    r"ssl_certificate\w*|disable_symlinks|access_log|error_log|client_body_temp_path|proxy_temp_path)\b", re.M)
FORBIDDEN_TEXT = re.compile(r"PHP_(ADMIN_)?VALUE", re.I)
EXEC_FUNCS = "exec,passthru,shell_exec,system,proc_open,popen,pcntl_exec,dl"


# Site başına PHP ayarlarında izin verilen en yüksek değerler (sunucu geneli ayar /php sayfasından)
SITE_CAPS = {"memory_limit": 512, "upload_max_filesize": 256, "post_max_size": 256,
             "max_execution_time": 300, "max_input_time": 300, "max_input_vars": 10000}
SIZE_KEYS = ("memory_limit", "upload_max_filesize", "post_max_size")


def ini_mb(v):
    """'256M' / '1G' / '524288K' / bayt -> MB (float)."""
    v = str(v).strip().upper()
    mult = {"K": 1 / 1024, "M": 1, "G": 1024}.get(v[-1:], None)
    num = v[:-1] if mult else v
    return float(num) * (mult if mult else 1 / 1048576)


def check_caps(new, old):
    """Değişen değerler üst sınırları aşamaz (-1 = sınırsız da kabul edilmez)."""
    for k, val in new.items():
        if val is None or k not in SITE_CAPS or old.get(k) == val:
            continue
        cap = SITE_CAPS[k]
        if val.startswith("-"):
            raise HelperError(f"{k} sınırsız (-1) olamaz; en fazla {cap}{'M' if k in SIZE_KEYS else ''}")
        n = ini_mb(val) if k in SIZE_KEYS else int(val)
        if k in SIZE_KEYS and n < 1:
            raise HelperError(f"{k} en az 1M olmalı")
        if n > cap:
            raise HelperError(f"{k} en fazla {cap}{'M' if k in SIZE_KEYS else ''} olabilir")


def check_ini(ini, rules=None):
    if not isinstance(ini, dict):
        raise HelperError("gecersiz ini verisi")
    out = {}
    for k, val in ini.items():
        rule = (rules or INI_RULES).get(k)
        if rule is None:
            raise HelperError(f"izin verilmeyen ayar: {k}")
        if val is None:
            out[k] = None
            continue
        if not isinstance(val, str) or not rule.fullmatch(val):
            raise HelperError(f"gecersiz deger: {k}")
        out[k] = val
    return out


FORBIDDEN_NAME = re.compile(
    r"include|alias|root|listen|server_name|load_module|perl\w*|js_\w+|\w*lua\w*|env|user|daemon|pid|"
    r"(fastcgi|uwsgi|scgi|grpc|memcached)_pass|ssl_\w+|disable_symlinks|access_log|error_log|\w+_temp_path|\w+_store|"
    r"auth_basic_user_file|xslt_stylesheet|dav_\w+|proxy_ssl_certificate\w*")


def directive_names(text):
    """nginx'in okuduğu gibi: her direktifin adını (tırnak ve kaçışlar çözülmüş) döndürür."""
    names, word, first, i, n = [], None, True, 0, len(text)
    while i < n:
        c = text[i]
        if word is None:
            if c.isspace():
                i += 1
                continue
            if c == "#":
                while i < n and text[i] != "\n":
                    i += 1
                continue
            if c in ";{}":
                first = True
                i += 1
                continue
            word = ""
            if c in "\"'":
                i += 1
                while i < n and text[i] != c:
                    if text[i] == "\\" and i + 1 < n:
                        i += 1
                    word += text[i]
                    i += 1
                i += 1
                if first:
                    names.append(word)
                word, first = None, False
                continue
        if c.isspace() or c == ";" or (c == "{" and not word.endswith("$")):
            if first:
                names.append(word)
            word, first = None, False
            continue
        if c == "\\" and i + 1 < n:
            i += 1
            c = text[i]
        word += c
        i += 1
    if word and first:
        names.append(word)
    return names


def check_custom(text):
    if not isinstance(text, str) or len(text) > 20000 or "\x00" in text:
        raise HelperError("gecersiz icerik")
    if FORBIDDEN.search(text):
        raise HelperError("izin verilmeyen direktif (include, root, fastcgi_pass, log yollari vb.)")
    # yukarıdaki desen tırnaklı / kaçışlı yazılmış adları görmez; nginx ise kabul eder
    bad = next((x for x in directive_names(text) if FORBIDDEN_NAME.fullmatch(x.lower())), None)
    if bad:
        raise HelperError(f"izin verilmeyen direktif: {bad[:40]}")
    if FORBIDDEN_TEXT.search(text):
        raise HelperError("PHP_VALUE / PHP_ADMIN_VALUE kullanilamaz; PHP ayarlarini panelden yap")
    depth = 0
    for line in text.splitlines():
        for ch in line.split("#", 1)[0]:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    raise HelperError("dengesiz parantez")
    if depth != 0:
        raise HelperError("dengesiz parantez")


def pool_path(v, u):
    return Path(f"/etc/php/{v}/fpm/hostpanel.d/{u}.conf")


POOL_DEFAULTS = {"max_children": 8, "idle_timeout": 20, "max_requests": 500, "request_timeout": 0}
POOL_LIMITS = {"max_children": (1, 64), "idle_timeout": (5, 600), "max_requests": (0, 100000),
               "request_timeout": (0, 3600)}


def pool_settings(st):
    out = dict(POOL_DEFAULTS)
    out.update({k: v for k, v in (st.get("pool") or {}).items() if k in POOL_DEFAULTS})
    return out


def render_pool(d, u, v, ini, block_exec=True, pool=None):
    b = f"{WEB_ROOT}/{d}"
    pl = dict(POOL_DEFAULTS)
    pl.update(pool or {})
    lines = [
        "; Hostpanel", "[global]", f"error_log = {FPM_LOG}/{u}.log", f"process_control_timeout = {FPM_WAIT}s",
        f"[{u}]", f"user = {u}", f"group = {u}",
        f"listen = {fpm_sock(v, u)}",
        "listen.owner = www-data", "listen.group = www-data", "listen.mode = 0660",
        "pm = ondemand", f"pm.max_children = {int(pl['max_children'])}",
        f"pm.process_idle_timeout = {int(pl['idle_timeout'])}s",
        f"pm.max_requests = {int(pl['max_requests'])}",
        "chdir = /", "security.limit_extensions = .php",
        f"php_admin_value[open_basedir] = {b}/:/usr/share/php/",
        f"php_admin_value[sys_temp_dir] = {b}/tmp",
        f"php_admin_value[upload_tmp_dir] = {b}/tmp",
        f"php_admin_value[session.save_path] = {b}/sessions",
        f"php_admin_value[error_log] = {b}/logs/php-error.log",
        "php_admin_flag[log_errors] = on",
    ]
    if int(pl["request_timeout"]):
        lines.append(f"request_terminate_timeout = {int(pl['request_timeout'])}s")
    if block_exec:
        lines.append("php_admin_value[disable_functions] = " + EXEC_FUNCS)
    for k, val in sorted(ini.items()):
        lines.append(f"php_value[{k}] = {val}")
    return "\n".join(lines) + "\n"


PAGES_DIR = Path("/usr/share/hostpanel/pages")
HTPASSWD_DIR = Path("/etc/nginx/hostpanel/htpasswd")


def htpasswd_path(d, pid):
    return HTPASSWD_DIR / f"{d}-{pid}"


FW_CHALLENGE = Path("/etc/nginx/hostpanel/challenge.conf")   # hp_firewall üretir; $hp_challenge onunla birlikte tanımlanır


def _php_loc(d, indent="    "):
    return [f"{indent}location ~ \\.php$ {{",
            *([f"{indent}    if ($hp_challenge) {{ rewrite ^ /.hp-challenge last; }}"] if FW_CHALLENGE.exists() else []),
            f"{indent}    include snippets/fastcgi-php.conf;",
            f"{indent}    include {PHP_DIR}/{d}.conf;",
            f"{indent}}}"]


WEB_DEFAULTS = {"gzip": False, "cache": False, "headers": False, "hsts": False}
WEB_NEW_SITE = {"gzip": True, "cache": True, "headers": True, "hsts": False}
GZIP_TYPES = ("text/plain text/css text/xml text/javascript application/javascript application/json "
              "application/xml application/rss+xml application/atom+xml image/svg+xml font/ttf font/otf")
STATIC_RE = r"\\.(?:css|js|mjs|jpg|jpeg|png|gif|webp|avif|svg|ico|woff2?|ttf|otf|eot|mp4|webm)$"


def web_settings(st):
    out = dict(WEB_DEFAULTS)
    out.update({k: bool(v) for k, v in (st.get("web") or {}).items() if k in WEB_DEFAULTS})
    return out


def _headers(web, https):
    h = []
    if web["headers"]:
        h += ['    add_header X-Content-Type-Options "nosniff" always;',
              '    add_header X-Frame-Options "SAMEORIGIN" always;',
              '    add_header Referrer-Policy "strict-origin-when-cross-origin" always;']
    if web["hsts"] and https:
        h.append('    add_header Strict-Transport-Security "max-age=31536000" always;')
    return h


# nginx www-data olarak çalışır: sahibi farklı bir dosyayı gösteren sembolik linkler izlenmez (siteler arası ayrım)
SYMLINK_GUARD = "    disable_symlinks if_not_owner;"


HIDDEN = "    location ~ /\\.(?!well-known) { deny all; }"


def _site_body(st, https=False):
    d = st["domain"] if isinstance(st, dict) else st
    st = st if isinstance(st, dict) else {}
    import hp_logarc
    import hp_usage
    archive = (hp_logarc.site_line() if hp_logarc.for_site(d) else []) + hp_usage.site_line(d)
    head = [
        f"    root {WEB_ROOT}/{d}/public_html;",
        SYMLINK_GUARD,
        "    index index.php index.html;",
        f"    access_log /var/log/nginx/{d}.access.log;",
        *archive,
        f"    error_log /var/log/nginx/{d}.error.log;",
    ]
    if st.get("suspended"):
        return head + [
            "    location ^~ /.well-known/acme-challenge/ { try_files $uri =404; }",
            "    error_page 503 /__hp_suspended.html;",
            "    location = /__hp_suspended.html {",
            f"        root {PAGES_DIR};",
            "        rewrite ^ /suspended.html break;",
            "        internal;",
            "    }",
            "    location / {",
            "        return 503;",
            "    }",
        ]
    web = web_settings(st)
    hdrs = _headers(web, https)
    body = head + hdrs
    if web["gzip"]:
        body += ["    gzip on;", "    gzip_vary on;", "    gzip_proxied any;", "    gzip_comp_level 5;",
                 "    gzip_min_length 256;", f"    gzip_types {GZIP_TYPES};"]
    body += [f"    include {CUSTOM_DIR}/{d}.conf;"]
    if FW_CHALLENGE.exists():
        body.append(f"    include {FW_CHALLENGE};")
    for pr in st.get("protected", []):
        path = pr["path"].rstrip("/")
        body += [
            f"    location = {path} {{ return 301 {path}/; }}",
            f"    location ^~ {path}/ {{",
            '        auth_basic "Korumali alan";',
            f"        auth_basic_user_file {htpasswd_path(d, pr['id'])};",
            "        try_files $uri $uri/ /index.php?$query_string;",
            "        location ~ /\\.(?!well-known) { deny all; }",
            *_php_loc(d, "        "),
            "    }",
        ]
    # gizli dosyalar (/.git, /.env) her uzantıda kapalıdır; aşağıdaki desenlerden önce gelmelidir
    body.append(HIDDEN)
    if web["cache"]:
        body += [f"    location ~* {STATIC_RE} {{",
                 "        expires 7d;",
                 '        add_header Cache-Control "public";',
                 *["    " + x for x in hdrs],
                 *(["    " + x for x in archive] or ["        access_log off;"]),
                 "        try_files $uri =404;",
                 "    }"]
    body += [
        "    location / {",
        "        try_files $uri $uri/ /index.php?$query_string;",
        "    }",
        *_php_loc(d),
    ]
    return body


def _acme(d):
    # pki-validation: ücretli sertifika firmaları dosyayı HTTP'den, yönlendirme izlemeden okur
    return ["    location ^~ /.well-known/pki-validation/ {",
            f"        root {WEB_ROOT}/{d}/public_html;",
            "    " + SYMLINK_GUARD,
            "    }",
            "    location ^~ /.well-known/acme-challenge/ {",
            f"        root {WEB_ROOT}/{d}/public_html;",
            "    " + SYMLINK_GUARD,
            "    }"]


def _listen(ssl):
    if ssl:
        return ["    listen 443 ssl;", "    listen [::]:443 ssl;"]
    return ["    listen 80;", "    listen [::]:80;"]


IMPORTED_TLS = Path("/etc/hostpanel/tls-aktarim")   # başka Hostpanel'den gelen sertifikalar; DNS dönünce certbot'unkiyle değişir


PAID_TLS = Path("/etc/hostpanel/tls-ozel")   # müşterinin başka firmadan aldığı sertifikalar (hp_cert)


def name_match(san, name):
    """Ad sertifikada var mı? Joker (*.ornek.com) yalnızca bir alt düzeyi kapsar."""
    return name in san or "*." + name.partition(".")[2] in san


def cert_dir(st):
    if (st.get("ssl") or {}).get("custom"):
        return PAID_TLS / st["domain"] / st["ssl"]["dir"]
    base = IMPORTED_TLS if (st.get("ssl") or {}).get("imported") else Path("/etc/letsencrypt/live")
    return base / st["domain"]


def _ssl_lines(st):
    cert = cert_dir(st)
    return [f"    ssl_certificate {cert}/fullchain.pem;",
            f"    ssl_certificate_key {cert}/privkey.pem;",
            "    include /etc/letsencrypt/options-ssl-nginx.conf;",
            "    ssl_dhparam /etc/letsencrypt/ssl-dhparams.pem;"]


def _block(lines):
    return ["server {", *lines, "}", ""]


def cert_names(st):
    """SSL sertifikasının kapsadığı adlar (eski durum dosyalarıyla uyumlu)."""
    ssl = st.get("ssl") or {}
    if not ssl:
        return []
    if ssl.get("custom"):
        d = st["domain"]
        return [n for n in [d, f"www.{d}"] + [a["name"] for a in st.get("aliases", [])] if name_match(ssl["san"], n)]
    if ssl.get("names"):
        return list(ssl["names"])
    d = st["domain"]
    return [d] + ([f"www.{d}"] if ssl.get("www") else [])


def render_site(st):
    d = st["domain"]
    aliases = st.get("aliases", [])
    serve = [d, f"www.{d}"] + [a["name"] for a in aliases if a["mode"] == "serve"]
    redirect = [a["name"] for a in aliases if a["mode"] == "redirect"]
    out = []
    if not st.get("ssl"):
        out += _block([*_listen(False), f"    server_name {' '.join(serve)};", *_site_body(st)])
        if redirect:
            out += _block([*_listen(False), f"    server_name {' '.join(redirect)};", *_acme(d),
                           "    location / {", f"        return 301 http://{d}$request_uri;", "    }"])
        return "\n".join(out)
    covered = set(cert_names(st))
    serve_cov = [n for n in serve if n in covered]
    serve_unc = [n for n in serve if n not in covered and n != f"www.{d}"]
    to_primary = ([f"www.{d}"] if f"www.{d}" not in covered else []) + redirect
    out += _block([*_listen(False), f"    server_name {' '.join(serve_cov)};", *_acme(d),
                   "    location / {", "        return 301 https://$host$request_uri;", "    }"])
    if to_primary:
        out += _block([*_listen(False), f"    server_name {' '.join(to_primary)};", *_acme(d),
                       "    location / {", f"        return 301 https://{d}$request_uri;", "    }"])
    if serve_unc:
        # sertifikada olmayan alias'lar: SSL yenilenene kadar HTTP üzerinden sunulur
        out += _block([*_listen(False), f"    server_name {' '.join(serve_unc)};", *_site_body(st)])
    out += _block([*_listen(True), f"    server_name {' '.join(serve_cov)};", *_ssl_lines(st),
                   *_site_body(st, https=True)])
    redir_cov = [n for n in redirect if n in covered]
    if redir_cov:
        out += _block([*_listen(True), f"    server_name {' '.join(redir_cov)};", *_ssl_lines(st),
                       "    location / {", f"        return 301 https://{d}$request_uri;", "    }"])
    return "\n".join(out)


def render_vhost(d):
    """Geriye dönük uyumluluk: durumu olmayan yeni site için düz HTTP vhost."""
    return render_site({"domain": d})


def apply_vhost(st):
    """Vhost'u durumdan yeniden üret; nginx -t başarısızsa eskiye döner."""
    vhost = NGX_AVAIL / st["domain"]
    old = vhost.read_text() if vhost.exists() else None

    def restore():
        if old is None:
            vhost.unlink(missing_ok=True)
        else:
            atomic(vhost, old)
    atomic(vhost, render_site(st))
    nginx_test_reload(restore)


def refresh_vhosts():
    """Eski sürümde üretilmiş vhost'lara sembolik link korumasını (2.12.6) ve gizli dosya kuralının yeni yerini (2.28)
    uygular; nginx -t başarısızsa hepsi geri alınır."""
    with CONFIG_LOCK:
        old = {}
        for st in all_states():
            f = NGX_AVAIL / st["domain"]
            text = f.read_text() if f.is_file() else ""
            if text and (SYMLINK_GUARD.strip() not in text or not st.get("suspended") and "\n" + HIDDEN + "\n" not in text):
                old[f] = text
                atomic(f, render_site(st))

        def restore():
            for f, text in old.items():
                atomic(f, text)
        if old:
            nginx_test_reload(restore)
        return [f.name for f in old]


FPM_WAIT = 10   # sn; php-fpm yeniden yüklenirken süren isteklerin bitmesi için tanınan süre


def ensure_fpm_wait(v):
    """Varsayılan (0) sürede php-fpm, yeniden yüklenirken o sürümdeki bütün sitelerin süren isteklerini keser.
    Paketin php-fpm.conf dosyasına dokunmamak için ayar pool.d içinde ayrı dosyada durur. Değiştiyse True döner."""
    f = Path(f"/etc/php/{v}/fpm/pool.d/00-hostpanel.conf")
    text = f"; Hostpanel\n[global]\nprocess_control_timeout = {FPM_WAIT}s\n"
    if f.exists() and f.read_text() == text:
        return False
    old = f.read_text() if f.exists() else None
    atomic(f, text)
    rc, out = run([f"php-fpm{v}", "-t"])
    if rc:
        if old is None:
            f.unlink(missing_ok=True)
        else:
            atomic(f, old)
        raise HelperError(f"php-fpm hatasi: {out[-500:]}")
    return True


def fpm_wait_all():
    """Açılışta bir kez: kurulu sürümlerde bekleme süresi yoksa ekler."""
    n = 0
    for v in installed_php():
        with CONFIG_LOCK:
            if ensure_fpm_wait(v):
                fpm_reload(v)
                n += 1
    return n


def fpm_wait_ready(log, pos):
    """Süren istekler bitip yeni yapılandırma devreye girene kadar bekler. pos: yeniden yüklemeden önceki günlük boyu."""
    end = time.monotonic() + FPM_WAIT + 3
    while time.monotonic() < end:
        try:
            with open(log, "rb") as fh:
                if os.fstat(fh.fileno()).st_size < pos:   # günlük döndürüldü
                    pos = 0
                fh.seek(pos)
                if b"ready to handle connections" in fh.read():
                    return True
        except OSError:
            pass
        time.sleep(0.05)
    return False


def _reload(unit, log):
    pos = log.stat().st_size if log.exists() else 0
    must(["systemctl", "reload-or-restart", unit], "php-fpm yuklenemedi")
    fpm_wait_ready(log, pos)


def fpm_reload(v):
    """Sürümün ana servisini yeniden yükler; systemd bunu o sürümdeki bütün site servislerine de iletir."""
    ensure_fpm_wait(v)   # sonradan kurulan PHP sürümü için
    _reload(f"php{v}-fpm", Path(f"/var/log/php{v}-fpm.log"))


# ---------------- site başına PHP servisi ----------------
# Her sitenin kendi php-fpm ana süreci vardır: bir sitenin ayarı değişince ötekiler beklemez, kesilmez, opcache'i de ayrıdır.
# Sürümün ana servisine (phpX.Y-fpm) bağlıdırlar: PHP paketi güncellenip servis yeniden başlatılınca onlar da başlar.

FPM_LOG = Path("/var/log/hostpanel-php")
UNIT_DIR = Path("/etc/systemd/system")
SITE_UNIT = """# Hostpanel tarafindan yonetilir
[Unit]
Description=Hostpanel PHP {v} (%i)
PartOf=php{v}-fpm.service
After=network.target php{v}-fpm.service
ReloadPropagatedFrom=php{v}-fpm.service
StartLimitIntervalSec=60
StartLimitBurst=10

[Service]
Type=notify
ExecStart=/usr/sbin/php-fpm{v} --nodaemonize --fpm-config /etc/php/{v}/fpm/hostpanel.d/%i.conf
ExecReload=/bin/kill -USR2 $MAINPID
KillMode=mixed
KillSignal=SIGQUIT
TimeoutStopSec={stop}
Restart=on-failure
RestartSec=2
ProtectSystem=full
PrivateDevices=true
ProtectKernelModules=true
ProtectKernelTunables=true
ProtectControlGroups=true
RestrictRealtime=true
RestrictAddressFamilies=AF_INET AF_INET6 AF_NETLINK AF_UNIX
RestrictNamespaces=true

[Install]
WantedBy=php{v}-fpm.service
"""
LOGROTATE = """# Hostpanel tarafindan yonetilir
/var/log/hostpanel-php/*.log {
    monthly
    rotate 3
    missingok
    notifempty
    compress
    copytruncate
}
"""


def site_unit(v, u):
    return f"hostpanel-php{v}@{u}.service"


def fpm_sock(v, u):
    return f"/run/php/php{v}-site-{u}.sock"


def ensure_site_unit(v):
    pool_path(v, "x").parent.mkdir(mode=0o755, exist_ok=True)
    FPM_LOG.mkdir(mode=0o750, exist_ok=True)
    rot = Path("/etc/logrotate.d/hostpanel-php")
    if not rot.exists() or rot.read_text() != LOGROTATE:
        atomic(rot, LOGROTATE)
    f = UNIT_DIR / f"hostpanel-php{v}@.service"
    text = SITE_UNIT.format(v=v, stop=FPM_WAIT + 5)
    if not f.exists() or f.read_text() != text:
        atomic(f, text)
        must(["systemctl", "daemon-reload"], "systemd yenilenemedi")


def pool_test(v, u):
    must([f"php-fpm{v}", "-t", "-y", str(pool_path(v, u))], "php-fpm yapilandirmasi hatali")


def pool_start(v, u):
    """Servisi açılışta da başlayacak şekilde çalıştırır. Type=notify olduğundan döndüğünde soket hazırdır."""
    ensure_site_unit(v)
    unit = site_unit(v, u)
    run(["systemctl", "reset-failed", unit])
    must(["systemctl", "enable", "--now", unit], "sitenin PHP servisi baslatilamadi", timeout=60)


def pool_reload(st):
    _reload(site_unit(st["php"], st["user"]), FPM_LOG / f"{st['user']}.log")


def pool_stop(v, u):
    unit = site_unit(v, u)
    run(["systemctl", "disable", "--now", unit], timeout=60)
    for _ in range(5):   # php o anda yeniden yükleniyorsa durdurma isteği düşebilir; ayarı silinen servis sürekli açılmaya çalışır
        if run(["systemctl", "is-active", unit])[1].strip() in ("inactive", "failed", "unknown"):
            break
        time.sleep(0.5)
        run(["systemctl", "stop", unit], timeout=60)
    run(["systemctl", "reset-failed", unit])
    pool_path(v, u).unlink(missing_ok=True)
    Path(fpm_sock(v, u)).unlink(missing_ok=True)


def split_pools():
    """2.18 öncesinde bir sürümdeki bütün siteler tek php-fpm'deydi; her birini kendi servisine taşır.
    Önce yeni servis açılır, sonra nginx ona geçer, eski havuz en son kapanır: site bu sırada yanıt vermeyi sürdürür."""
    moved, old_versions, errors = [], set(), []
    for d in [s["domain"] for s in all_states()]:
        with CONFIG_LOCK:
            if not sp(d).exists():   # liste alındıktan sonra silinmiş
                continue
            try:
                st = load(d)
                v, u = st["php"], st["user"]
                legacy = Path(f"/etc/php/{v}/fpm/pool.d/{u}.conf")
                snip, want = PHP_DIR / f"{d}.conf", f"fastcgi_pass unix:{fpm_sock(v, u)};\n"
                if not legacy.exists() and pool_path(v, u).exists() and snip.read_text() == want:
                    ensure_site_unit(v)
                    continue
                ensure_site_unit(v)
                atomic(pool_path(v, u), render_pool(d, u, v, st["ini"], st.get("block_exec", True), pool_settings(st)))
                pool_test(v, u)
                pool_start(v, u)
                old = snip.read_text()
                atomic(snip, want)
                workers = nginx_workers()
                nginx_test_reload(lambda: atomic(snip, old))
                nginx_switched(workers)
                if legacy.exists():
                    legacy.unlink()
                    old_versions.add(v)
                moved.append(d)
            except Exception as e:  # noqa: BLE001  (bir sitenin sorunu ötekileri durdurmasın)
                errors.append(f"{d}: {e}")
    for v in old_versions:
        with CONFIG_LOCK:
            fpm_reload(v)
    if errors:
        raise HelperError("; ".join(errors)[:800])
    return moved


def nginx_test_reload(restore=None):
    """nginx -t; hata olursa restore() çağrılır ve hata fırlatılır."""
    rc, out = run(["nginx", "-t"])
    if rc:
        if restore:
            restore()
        raise HelperError(f"nginx hatasi: {out[-500:]}")
    must(["systemctl", "reload", "nginx"], "nginx yuklenemedi")


def nginx_workers():
    """İstek almayı sürdüren nginx işçileri (kapanmakta olanlar sayılmaz)."""
    rc, out = run(["ps", "-C", "nginx", "-o", "pid=,args="])
    return {ln.split()[0] for ln in out.splitlines() if "worker process" in ln and "shutting down" not in ln}


def nginx_switched(before):
    """"systemctl reload nginx" hemen döner; eski işçiler kısa süre daha eski ayarla istek alır. before'daki işçiler
    bırakana kadar bekler ki kapatılacak PHP soketine yeni istek gitmesin."""
    end = time.monotonic() + 8
    while before & nginx_workers() and time.monotonic() < end:
        time.sleep(0.05)
    time.sleep(0.3)


def rewrite_pool(st):
    path = pool_path(st["php"], st["user"])
    old = path.read_text()
    atomic(path, render_pool(st["domain"], st["user"], st["php"], st["ini"],
                             st.get("block_exec", True), pool_settings(st)))
    try:
        pool_test(st["php"], st["user"])
    except HelperError:
        atomic(path, old)
        raise


# ---------------- disk kullanımı (önbellekli) ----------------

_DU = {}
_DU_LOCK = threading.Lock()


def disk_usage(path, ttl=600):
    now = time.time()
    with _DU_LOCK:
        hit = _DU.get(str(path))
        if hit and now - hit[1] < ttl:
            return hit[0]
    _, out = run(["du", "-sb", "--", str(path)], timeout=60)
    # okunurken silinen dosya du'yu hatayla bitirir ama toplam yine yazılır
    got = [int(x.split("\t")[0]) for x in out.splitlines() if x.split("\t")[0].isdigit()]
    size = got[-1] if got else (hit[0] if hit else 0)
    with _DU_LOCK:
        _DU[str(path)] = (size, now)
    return size


def du_forget(path):
    with _DU_LOCK:
        _DU.pop(str(path), None)


# ---------------- SSL bilgisi ----------------

def ssl_expiry(d, st):
    if not st.get("ssl"):
        return None
    return cert_end(cert_dir(st) / "fullchain.pem")


# ---------------- DNS ----------------

def resolve4(name):
    try:
        return sorted({a[4][0] for a in socket.getaddrinfo(name, 80, socket.AF_INET,
                                                            proto=socket.IPPROTO_TCP)})
    except OSError:
        return []


_PUBIP = {"ip": None, "ts": 0}


def server_ip():
    """Sitelerin A kaydına yazılacak adres (Ayarlar > Adres ve IP'de seçilen web IP'si ya da varsayılan)."""
    import hp_addr
    return hp_addr.web_ip()


def points_here(ips):
    """Bu adreslerden biri sunucuya ait mi? Web ve posta ayrı IP'lerde olabilir."""
    import hp_addr
    return bool(hp_addr.own_public() & set(ips))


def default_ip():
    if time.time() - _PUBIP["ts"] < 3600 and _PUBIP["ip"]:
        return _PUBIP["ip"]
    ip = None
    rc, out = run(["curl", "-s4", "-m", "5", "https://api.ipify.org"], timeout=10)
    if rc == 0 and re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", out):
        ip = out
    else:
        ips = resolve4(PANEL_DOMAIN) if PANEL_DOMAIN else []
        ip = ips[0] if ips else None
    _PUBIP.update(ip=ip, ts=time.time())
    return ip


def forget_ip():
    _PUBIP.update(ip=None, ts=0)


def a_server_info(p):
    return {"ip": server_ip(), "hostname": socket.gethostname()}


def a_dns_check(p):
    d = check_domain(p.get("domain"))
    ip = server_ip()
    out = {"server_ip": ip, "records": []}
    for n in (d, f"www.{d}"):
        ips = resolve4(n)
        out["records"].append({"name": n, "ips": ips, "ok": points_here(ips)})
    return out


# ---------------- işlemler ----------------

def a_php_versions(p):
    return installed_php()


def a_site_create(p):
    d = check_domain(p.get("domain"))
    v = check_php(p.get("php", "8.3"))
    auto_bk = check_bool(p.get("backup_auto", True), "backup_auto")
    u, base = uname(d), WEB_ROOT / d
    if sp(d).exists() or (NGX_AVAIL / d).exists():
        raise HelperError("site zaten var")
    for st in all_states():
        if any(a.get("name") == d for a in st.get("aliases", []) if isinstance(a, dict)):
            raise HelperError(f"{d}, {st['domain']} sitesinin ek alan adi olarak kullaniliyor; once oradan kaldir")
    if base.exists():
        raise HelperError(f"{base} dizini zaten var (eski bir siteden kalmis olabilir)")
    undo = []
    try:
        must(["useradd", "-M", "-d", str(base), "-s", "/usr/sbin/nologin", "-U", u],
             "kullanici olusturulamadi")
        undo.append(lambda: run(["userdel", u]))
        base.mkdir(mode=0o750)
        undo.append(lambda: shutil.rmtree(base, ignore_errors=True))
        shutil.chown(base, u, "www-data")
        os.chmod(base, 0o750)
        for sub, grp in (("public_html", "www-data"), ("tmp", u),
                         ("sessions", u), ("logs", u)):
            (base / sub).mkdir(mode=0o750)
            shutil.chown(base / sub, u, grp)
            os.chmod(base / sub, 0o750)
        idx = base / "public_html" / "index.html"
        idx.write_text(WELCOME.replace("{d}", d))
        shutil.chown(idx, u, "www-data")
        os.chmod(idx, 0o644)

        ensure_site_unit(v)
        undo.append(lambda: pool_stop(v, u))
        atomic(pool_path(v, u), render_pool(d, u, v, {}))
        pool_test(v, u)
        pool_start(v, u)

        custom, snip, vhost = CUSTOM_DIR / f"{d}.conf", PHP_DIR / f"{d}.conf", NGX_AVAIL / d
        atomic(custom, "client_max_body_size 64m;\n")
        undo.append(lambda: custom.unlink(missing_ok=True))
        atomic(snip, f"fastcgi_pass unix:{fpm_sock(v, u)};\n")
        undo.append(lambda: snip.unlink(missing_ok=True))
        atomic(vhost, render_site({"domain": d, "web": dict(WEB_NEW_SITE)}))
        undo.append(lambda: vhost.unlink(missing_ok=True))
        (NGX_ENABLED / d).symlink_to(vhost)
        undo.append(lambda: (NGX_ENABLED / d).unlink(missing_ok=True))
        must(["nginx", "-t"], "nginx yapilandirmasi hatali")

        save({"domain": d, "user": u, "php": v, "ini": {}, "block_exec": True, "web": dict(WEB_NEW_SITE),
              "dbs": [], "cron": [], "backup": {"auto": auto_bk, "keep": 7},
              "created": int(time.time())})
        must(["systemctl", "reload", "nginx"], "nginx yuklenemedi")
        run(["fail2ban-client", "reload", "hostpanel-scan"], timeout=30)  # yeni logu izlemeye al
    except Exception:
        for fn in reversed(undo):
            try:
                fn()
            except Exception:
                pass
        sp(d).unlink(missing_ok=True)
        raise
    return {"domain": d, "user": u, "php": v}


def a_site_delete(p):
    import hp_db  # döngüsel içe aktarmayı önlemek için burada
    d = check_domain(p.get("domain"))
    st = load(d)
    u, v = st["user"], st["php"]
    delete_files = p.get("delete_files") is True
    delete_dbs = p.get("delete_dbs") is True
    stamp = time.strftime('%Y%m%d-%H%M%S')
    if delete_dbs and p.get("archive_dbs") is True and st.get("dbs"):
        # veritabanları silinmeden önce arşive dökülür; döküm alınamazsa site hiç silinmez
        dbdir = BACKUP_DIR / "_deleted" / f"{d}-{stamp}-veritabanlari"
        dbdir.mkdir(parents=True, exist_ok=True)
        os.chmod(BACKUP_DIR, 0o700)
        os.chmod(dbdir, 0o700)
        for db in st["dbs"]:
            with open(dbdir / f"{db['name']}.sql.gz", "wb") as fh:
                hp_db.dump_to(db["name"], fh)
    (NGX_ENABLED / d).unlink(missing_ok=True)
    for f in (NGX_AVAIL / d, CUSTOM_DIR / f"{d}.conf", PHP_DIR / f"{d}.conf"):
        f.unlink(missing_ok=True)
    run(["systemctl", "reload", "nginx"])
    run(["crontab", "-r", "-u", u])
    run(["pkill", "-u", u])   # silinen sitenin süren istekleri beklenmez
    pool_stop(v, u)
    (FPM_LOG / f"{u}.log").unlink(missing_ok=True)
    run(["pkill", "-u", u])
    time.sleep(0.5)
    try:
        import hp_quota
        hp_quota.clear(u)
    except Exception:  # noqa: BLE001
        pass
    run(["userdel", u])
    if Path(f"/etc/letsencrypt/renewal/{d}.conf").exists() or (st.get("ssl") and not {"imported", "custom"} & set(st["ssl"])):
        run(["certbot", "delete", "--cert-name", d, "--non-interactive"], timeout=120)
    shutil.rmtree(PAID_TLS / d, ignore_errors=True)
    if st.get("ssl"):
        shutil.rmtree(IMPORTED_TLS / d, ignore_errors=True)
    for f in HTPASSWD_DIR.glob(f"{d}-*"):
        f.unlink(missing_ok=True)
    if delete_dbs:
        for db in list(st.get("dbs", [])):
            hp_db.drop_db(db["name"])
    base = WEB_ROOT / d
    moved = None
    if base.exists() and not base.is_symlink() and base.resolve() == WEB_ROOT / d:
        if delete_files:
            shutil.rmtree(base)
        else:
            arch = BACKUP_DIR / "_deleted"
            arch.mkdir(parents=True, exist_ok=True)
            os.chmod(BACKUP_DIR, 0o700)
            moved = arch / f"{d}-{stamp}"
            shutil.move(str(base), str(moved))
            run(["chown", "-R", "root:root", str(moved)])
    sp(d).unlink(missing_ok=True)
    import hp_backup
    try:
        hp_backup.retire(d, stamp)
    except OSError as e:   # site silindi sayılır; yedekler gece temizliğinde arşive alınır
        print(f"{d}: yedekler arsive tasinamadi: {e}", flush=True)
    import hp_ftp
    hp_ftp.rebuild()
    import hp_siteext
    hp_siteext.forget_stats(d)
    try:
        if hp_backup.retire_logs(d, stamp):
            run(["fail2ban-client", "reload", "hostpanel-scan"], timeout=30)
    except OSError as e:
        print(f"{d}: ziyaretci kayitlari arsive tasinamadi: {e}", flush=True)
    du_forget(base)
    return {"deleted": d, "archived_to": str(moved) if moved else None}


def a_site_set_php(p):
    d = check_domain(p.get("domain"))
    v = check_php(p.get("php"))
    st = load(d)
    old_v, u = st["php"], st["user"]
    if v == old_v:
        return {"php": v}
    snip = PHP_DIR / f"{d}.conf"
    old_snip = snip.read_text()
    ensure_site_unit(v)
    atomic(pool_path(v, u), render_pool(d, u, v, st["ini"], st.get("block_exec", True), pool_settings(st)))
    try:
        pool_test(v, u)
        pool_start(v, u)
    except HelperError:
        pool_stop(v, u)
        raise
    atomic(snip, f"fastcgi_pass unix:{fpm_sock(v, u)};\n")

    def restore():
        atomic(snip, old_snip)
        pool_stop(v, u)
    workers = nginx_workers()
    nginx_test_reload(restore)
    nginx_switched(workers)
    st["php"] = v
    save(st)
    pool_stop(old_v, u)
    return {"php": v}


def a_site_set_ini(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    new = check_ini(p.get("ini"))
    check_caps(new, st["ini"])
    ini = dict(st["ini"])
    for k, val in new.items():
        if val is None:
            ini.pop(k, None)
        else:
            ini[k] = val
    st["ini"] = ini
    rewrite_pool(st)
    save(st)
    pool_reload(st)
    return {"ini": ini}


def a_site_set_hardening(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    st["block_exec"] = check_bool(p.get("block_exec"))
    rewrite_pool(st)
    save(st)
    pool_reload(st)
    return {"block_exec": st["block_exec"]}


def a_nginx_custom_save(p):
    d = check_domain(p.get("domain"))
    load(d)
    content = p.get("content")
    check_custom(content)
    path = CUSTOM_DIR / f"{d}.conf"
    old = path.read_text()
    atomic(path, content)
    nginx_test_reload(lambda: atomic(path, old))
    return {"saved": d}


def a_site_list(p):
    out = []
    for f in sorted(STATE_DIR.glob("*.json")):
        try:
            st = json.loads(f.read_text())
            d = st["domain"]
            out.append({"domain": d, "php": st["php"], "ssl": bool(st.get("ssl")),
                        "ssl_expires": ssl_expiry(d, st),
                        "disk": disk_usage(WEB_ROOT / d),
                        "dbs": len(st.get("dbs", [])), "ftp": len(st.get("ftp", [])),
                        "created": st.get("created"),
                        "auto_backup": st.get("backup", {}).get("auto", False),
                        "suspended": bool(st.get("suspended")),
                        "aliases": len(st.get("aliases", [])),
                        "alias_names": [x.get("name") for x in st.get("aliases", []) if isinstance(x, dict)],
                        "quota_mb": st.get("quota_mb", 0), "usage": st.get("usage_bytes"),
                        "over_quota": bool(st.get("over_quota"))})
        except Exception:
            pass
    return out


def a_site_lock(p):
    """Silme koruması: site, dosyaları, veritabanları ve ayarları panelden silinemez ve değiştirilemez."""
    st = load(check_domain(p.get("domain")))
    st["locked"] = True
    save(st)
    return {"locked": True}


def a_site_unlock(p):   # helper.dispatch yalnızca root'a izin verir
    st = load(check_domain(p.get("domain")))
    st.pop("locked", None)
    save(st)
    return {"locked": False}


def a_site_get(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    return {"domain": d, "user": st["user"], "php": st["php"], "ini": st["ini"],
            "block_exec": st.get("block_exec", True),
            "ssl": st.get("ssl"), "ssl_expires": ssl_expiry(d, st),
            "custom": (CUSTOM_DIR / f"{d}.conf").read_text(),
            "versions": installed_php(), "dbs": st["dbs"], "backup": st["backup"], "cron": st["cron"],
            "aliases": st.get("aliases", []), "suspended": bool(st.get("suspended")), "locked": st.get("locked") is True,
            "quota_mb": st.get("quota_mb", 0), "usage": st.get("usage_bytes"),
            "over_quota": bool(st.get("over_quota")),
            "usage_parts": st.get("usage_parts"), "quota_level": int(st.get("quota_level") or 0),
            "suspended_at": st.get("suspended_at"), "suspend_note": st.get("suspend_note", ""),
            "protected": [{"id": x["id"], "path": x["path"], "users": sorted(x["users"])}
                          for x in st.get("protected", [])],
            "pool": pool_settings(st), "cert_names": cert_names(st), "web": web_settings(st),
            "disk": disk_usage(WEB_ROOT / d), "created": st.get("created")}


def a_site_ssl_issue(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    expand = p.get("expand") is True
    paid = bool((st.get("ssl") or {}).get("custom"))
    if st.get("ssl") and not expand and not (paid and p.get("replace") is True):
        raise HelperError("SSL zaten etkin")
    if expand and paid:
        raise HelperError("ücretli sertifikaya buradan alan adı eklenemez; sertifikayı aldığın firmadan yeni adla yeniden çıkar")
    if expand and not st.get("ssl"):
        raise HelperError("SSL etkin degil")
    www = bool(st["ssl"].get("www")) if expand else check_bool(p.get("www"), "www")
    for f in ("/etc/letsencrypt/options-ssl-nginx.conf", "/etc/letsencrypt/ssl-dhparams.pem"):
        if not Path(f).exists():
            raise HelperError("certbot nginx ayar dosyalari eksik")
    names = [d] + ([f"www.{d}"] if www else [])
    for n in names:
        if not resolve4(n):
            raise HelperError(f"{n} icin DNS kaydi bulunamadi")
    ip = server_ip()
    skipped = []
    for a in st.get("aliases", []):
        ips = resolve4(a["name"])
        if ips and (not ip or points_here(ips)):
            names.append(a["name"])
        else:
            skipped.append(a["name"])
    title = f"SSL sertifikası {'genişletme' if expand else ''}: {d}".replace("  ", " ")
    return start_job("ssl", title, _ssl_job, d, www, names, skipped, domain=d)


def _ssl_job(job, d, www, names, skipped=()):
    ip = server_ip()
    for n in skipped:
        job.log(f"ATLANDI: {n} (DNS bu sunucuyu gostermiyor; DNS duzelince 'SSL'i genislet' ile eklenebilir)")
    for n in names:
        ips = resolve4(n)
        job.log(f"{n} -> {', '.join(ips) or 'yok'}" + ("" if not ip or points_here(ips)
                                                        else f"  (UYARI: sunucu IP {ip})"))
    cmd = ["certbot", "certonly", "--webroot", "-w", str(WEB_ROOT / d / "public_html"),
           "--cert-name", d]
    for n in names:
        cmd += ["-d", n]
    cmd += ["--non-interactive", "--agree-tos", "--keep-until-expiring",
            "--register-unsafely-without-email", "--expand", "--deploy-hook", "systemctl reload nginx"]
    job.log("certbot calisiyor...")
    rc, out = run(cmd, timeout=300)
    job.log(out[-1500:])
    if rc:
        raise HelperError("certbot basarisiz (yukaridaki ciktiya bak)")
    with CONFIG_LOCK:
        st = load(d)
        if (st.get("ssl") or {}).get("custom"):
            st["ssl_off"] = st["ssl"]   # ücretli sertifika ve anahtarı durur, geri dönülebilir
        st["ssl"] = {"www": www, "names": list(names)}
        apply_vhost(st)
        save(st)
        shutil.rmtree(IMPORTED_TLS / d, ignore_errors=True)
    job.log("HTTPS etkinlestirildi.")
    return {"ssl": True}


def a_site_ssl_disable(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    if not st.get("ssl"):
        raise HelperError("SSL zaten kapali")
    old = st.pop("ssl")
    if old.get("custom"):
        st["ssl_off"] = old
    (st.get("moved") or {}).pop("ssl", None)   # taşınan sitede elle kapatılan HTTPS kendiliğinden açılmasın
    apply_vhost(st)
    save(st)
    shutil.rmtree(IMPORTED_TLS / d, ignore_errors=True)
    return {"ssl": False}


# ---------------- loglar ----------------

LOG_KINDS = {
    "access": lambda d: Path(f"/var/log/nginx/{d}.access.log"),
    "error": lambda d: Path(f"/var/log/nginx/{d}.error.log"),
    "php": lambda d: WEB_ROOT / d / "logs" / "php-error.log",
}


def open_nofollow(base, *parts):
    """base altindaki dosyayi, yolun hicbir parcasinda sembolik link izlemeden acar (site sahibi dizini
    baska bir yere yonlendiremesin). Boru ve aygit dosyalarini reddeder."""
    fd = os.open(base, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for i, name in enumerate(parts):
            last = i == len(parts) - 1
            new = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | (0 if last else os.O_DIRECTORY),
                          dir_fd=fd)
            os.close(fd)
            fd = new
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "duz dosya degil")
        return fd
    except BaseException:
        os.close(fd)
        raise


def tail_file(path, lines, max_bytes=512 * 1024):
    try:
        if path.is_relative_to(WEB_ROOT):
            rel = path.relative_to(WEB_ROOT).parts
            fd = open_nofollow(WEB_ROOT / rel[0], *rel[1:])
        else:
            fd = open_nofollow(path.parent, path.name)
    except FileNotFoundError:
        return ""
    except OSError as e:
        raise HelperError(f"log okunamadi: {e.strerror}")
    with os.fdopen(fd, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        f.seek(max(0, size - max_bytes))
        data = f.read()
    text = data.decode("utf-8", "replace").splitlines()
    return "\n".join(text[-lines:])


def a_log_tail(p):
    d = check_domain(p.get("domain"))
    load(d)
    kind = p.get("kind")
    if kind not in LOG_KINDS:
        raise HelperError("gecersiz log turu")
    n = check_int(p.get("lines", 200), 10, 2000, "satir")
    return {"kind": kind, "text": tail_file(LOG_KINDS[kind](d), n)}


WELCOME = """<!doctype html>
<html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{d}</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;font:16px system-ui,sans-serif;background:#0f172a;color:#e2e8f0}
main{text-align:center;padding:24px}h1{font-size:28px;margin:0 0 8px}p{color:#94a3b8;margin:0}</style></head>
<body><main><h1>{d}</h1><p>Bu site hazır. İçeriği yüklemek için paneldeki dosya yöneticisini kullanabilirsin.</p></main></body></html>
"""

ACTIONS = {
    "php_versions": (a_php_versions, "free"),
    "server_info": (a_server_info, "free"),
    "dns_check": (a_dns_check, "free"),
    "site_list": (a_site_list, "free"),
    "site_get": (a_site_get, "free"),
    "site_create": (a_site_create, "lock"),
    "site_delete": (a_site_delete, "lock"),
    "site_lock": (a_site_lock, "lock"),
    "site_unlock": (a_site_unlock, "lock"),
    "site_set_php": (a_site_set_php, "lock"),
    "site_set_ini": (a_site_set_ini, "lock"),
    "site_set_hardening": (a_site_set_hardening, "lock"),
    "nginx_custom_save": (a_nginx_custom_save, "lock"),
    "site_ssl_issue": (a_site_ssl_issue, "free"),
    "site_ssl_disable": (a_site_ssl_disable, "lock"),
    "log_tail": (a_log_tail, "free"),
}
