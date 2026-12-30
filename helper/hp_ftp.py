"""Site FTP hesapları. ProFTPD, Hostpanel'in kendi ayarı ve servisiyle (hostpanel-ftp) çalışır; dağıtımın servisi açılmaz.

Hesaplar gerçek Linux kullanıcısı değildir: ad@alanadi biçimindedir, sitenin kullanıcı kimliğiyle çalışır ve seçilen klasöre
kilitlidir. Şifreler özet olarak site durumunda (st["ftp"]) durur. Her komut IP adresiyle birlikte LOG'a yazılır; oradan
detaylı loglara (hp_events) ve imzalı arşive (hp_logarc) geçer.
"""
import ipaddress
import json
import os
import pwd
import re
import signal
import socket
import threading
import time
import traceback
from pathlib import Path

import hp_db
from hp_core import (
    CONFIG_LOCK, PANEL_DOMAIN, STATE_ROOT, WEB_ROOT, HelperError, all_states, apt_update, atomic, check_bool, check_domain, load, must, run,
    save, start_job,
)

TAG = os.environ.get("HP_FTP_TAG", "")   # yalnızca testler: ayrı port, dizin ve servis; yalnızca hpftp* siteleri
if TAG and not re.fullmatch(r"[a-z]{1,20}", TAG):
    raise SystemExit("HP_FTP_TAG gecersiz")
_S = f"-{TAG}" if TAG else ""
CONF_FILE = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT))) / "ftp.json"
DIR = Path(f"/etc/hostpanel/ftp{_S}")
USERS, PCONF = DIR / "users", DIR / "proftpd.conf"
LOG_DIR = Path(f"/var/log/hostpanel-ftp{_S}")
LOG = LOG_DIR / "olay.log"
UNIT = f"hostpanel-ftp{_S}"
UNIT_FILE = Path("/run/systemd/system" if TAG else "/etc/systemd/system") / f"{UNIT}.service"
DISTRO = Path("/etc/systemd/system/proftpd.service.d/hostpanel.conf")
JAIL, JAIL_FILTER = Path("/etc/fail2ban/jail.d/hostpanel-ftp.conf"), Path("/etc/fail2ban/filter.d/hostpanel-ftp.conf")
LOGROTATE = Path("/etc/logrotate.d/hostpanel-ftp")
PORT = 2121 if TAG else 21
PASV = (41000, 41030) if TAG else (40000, 40100)
MAX_ACCOUNTS = 50
NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,31}")
DEFAULTS = {"enabled": False, "plain": False, "ufw": []}
_LOCK = threading.RLock()

# Alanlar sekmeyle ayrılır. Ziyaretçinin belirleyebildiği alanlar (kullanıcı adı, yollar) sabit alanlardan sonra gelir.
FIELDS = ("time", "pid", "proto", "ip", "port", "lip", "user", "cmd", "code", "bytes", "modified", "status", "whence", "path", "args")
LOG_FORMAT = "\t".join(("%{iso8601}", "%P", "%{protocol}", "%a", "%{remote-port}", "%L", "%U", "%m", "%s", "%b", "%{file-modified}",
                        "%{transfer-status}", "%w", "%f", "%r"))

CONF_TEXT = """# Hostpanel tarafindan uretilir (helper/hp_ftp.py); elle duzenleme
ModulePath /usr/lib/proftpd
LoadModule mod_tls.c
ServerName "Hostpanel"
ServerIdent on "FTP"
ServerType standalone
DefaultServer on
UseIPv6 on
Port {port}
PidFile {run}/pid
ScoreboardFile {run}/scoreboard
DelayTable {run}/delay
User proftpd
Group nogroup
UseReverseDNS off

AuthOrder mod_auth_file.c
AuthUserFile {users}
RequireValidShell off
RootLogin off
UseFtpUsers off
# hesap kendi klasorune kilitlidir; yolun hicbir parcasi sembolik link olamaz
DefaultRoot ~
AllowChrootSymlinks off

Umask 022 022
AllowOverwrite on
AllowStoreRestart on
AllowRetrieveRestart on
ListOptions "-a"
MaxInstances 120
MaxClientsPerHost 15
MaxLoginAttempts 3
TimeoutLogin 60
TimeoutIdle 900
TimeoutNoTransfer 900
TimeoutStalled 300
DeferWelcome on
PassivePorts {p1} {p2}
{masq}
WtmpLog off
TransferLog NONE
SystemLog {logs}/sistem.log
LogFormat hostpanel "{fmt}"
ExtendedLog {log} ALL,CONNECT,EXIT hostpanel

TLSEngine on
TLSRequired {tls}
{cert}
TLSProtocol TLSv1.2 TLSv1.3
TLSOptions NoSessionReuseRequired
TLSRenegotiate none
{deny}"""
UNIT_TEXT = """# Hostpanel tarafindan yonetilir
[Unit]
Description=Hostpanel FTP
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=60
StartLimitBurst=10

[Service]
Type=simple
RuntimeDirectory={unit}
RuntimeDirectoryMode=0700
ExecStartPre=/usr/sbin/proftpd -t -c {conf}
ExecStart=/usr/sbin/proftpd -n -c {conf}
ExecReload=/bin/kill -HUP $MAINPID
Restart=always
RestartSec=3
NoNewPrivileges=yes
ProtectSystem=strict
ReadWritePaths=/var/www {logs}
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectKernelModules=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
RestrictNamespaces=yes
RestrictRealtime=yes
LockPersonality=yes
CapabilityBoundingSet=CAP_SETUID CAP_SETGID CAP_SYS_CHROOT CAP_NET_BIND_SERVICE CAP_DAC_READ_SEARCH CAP_DAC_OVERRIDE CAP_CHOWN CAP_FOWNER CAP_KILL

[Install]
WantedBy=multi-user.target
"""
FILTER_TEXT = """# Hostpanel tarafindan uretilir: FTP'de hatali sifre (adres, disaridan yazilabilen alanlardan once gelir)
[Definition]
failregex = ^[^\\t]*\\t\\d+\\t\\w+\\t(?:::ffff:)?<HOST>\\t\\d+\\t[^\\t]*\\t[^\\t]*\\tPASS\\t530\\t
ignoreregex =
datepattern = ^%%Y-%%m-%%d %%H:%%M:%%S,%%f
"""
JAIL_TEXT = """# Hostpanel tarafindan uretilir
[hostpanel-ftp]
enabled = true
filter = hostpanel-ftp
backend = auto
logpath = {log}
port = 21,{p1}:{p2}
ignoreip = %(default/ignoreip)s __SELF__
maxretry = 8
findtime = 10m
bantime = 1h
"""


def _jail():
    from hp_mailown import jail_text
    return jail_text(JAIL_TEXT.format(log=LOG, p1=PASV[0], p2=PASV[1]))


def load_conf():
    try:
        c = json.loads(CONF_FILE.read_text())
    except (OSError, ValueError):
        c = {}
    return {k: c.get(k, v) for k, v in DEFAULTS.items()}


def installed():
    return Path("/usr/sbin/proftpd").exists() and Path("/usr/lib/proftpd/mod_tls.so").exists()


def cert():
    """Panelin sertifikası: istemci panel adresine bağlanır, sertifika uyarısı almaz."""
    le = Path(f"/etc/letsencrypt/live/{PANEL_DOMAIN}")
    if not TAG and PANEL_DOMAIN and (le / "fullchain.pem").exists():
        return le / "fullchain.pem", le / "privkey.pem"
    c, k = DIR / "cert.pem", DIR / "key.pem"
    if not c.exists() or not k.exists():
        must(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", str(k), "-out", str(c), "-days", "3650",
              "-subj", f"/CN={PANEL_DOMAIN or socket.gethostname()}"], "sertifika olusturulamadi")
        os.chmod(k, 0o600)
    return c, k


def _cert_lines():
    """ProFTPD anahtar türüne göre ayrı ayar ister ve fullchain dosyasındaki ara sertifikayı kendisi göndermez."""
    crt, key = cert()
    kind = "EC" if "id-ecPublicKey" in must(["openssl", "x509", "-in", str(crt), "-noout", "-text"], "sertifika okunamadi") else "RSA"
    chain = crt.with_name("chain.pem")
    return "\n".join([f"TLS{kind}CertificateFile {crt}", f"TLS{kind}CertificateKeyFile {key}", *([f"TLSCertificateChainFile {chain}"] if chain.exists() else [])])


def _masquerade():
    """Sunucu modemin/NAT'ın arkasındaysa pasif bağlantı için dış adres bildirilir."""
    if TAG or not PANEL_DOMAIN:
        return ""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            return f"MasqueradeAddress {PANEL_DOMAIN}" if ipaddress.ip_address(s.getsockname()[0]).is_private else ""
    except (OSError, ValueError):
        return ""


def _mine(st):
    return st["domain"].startswith("hpftp") if TAG else not st["domain"].endswith(".invalid")


def _put(path, text, mode):
    if not path.exists() or path.read_text() != text:
        atomic(path, text, mode)
        return True
    return False


def _deny():
    """Çekirdek kotası kapalı sunucuda kotası dolan site FTP ile de yazamaz; silerek yer açabilir."""
    full = [f"  DenyUser {a['name']}@{st['domain']}" for st in all_states() if st.get("over_quota") and _mine(st) for a in st.get("ftp", [])]
    return "\n".join(["", "<Limit STOR STOU APPE MKD XMKD>", *full, "</Limit>", ""]) if full else ""


def rebuild():
    """Hesap dosyasını site durumlarından üretir. Askıdaki sitenin hesapları yazılmaz, giriş yapamaz."""
    if not DIR.is_dir():
        return
    with _LOCK:
        lines = []
        for st in all_states():
            if st.get("suspended") or not st.get("ftp") or not _mine(st):
                continue
            try:
                pw = pwd.getpwnam(st["user"])
            except KeyError:
                continue
            for a in st["ftp"]:
                home = WEB_ROOT / st["domain"] / a["dir"] if a["dir"] else WEB_ROOT / st["domain"]
                lines.append(f"{a['name']}@{st['domain']}:{a['hash']}:{pw.pw_uid}:{pw.pw_gid}::{home}:/usr/sbin/nologin")
        _put(USERS, "\n".join(lines) + "\n", 0o600)


def _write_conf(c):
    DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(DIR, 0o700)
    LOG_DIR.mkdir(mode=0o750, exist_ok=True)
    rebuild()
    return _put(PCONF, CONF_TEXT.format(port=PORT, run=f"/run/{UNIT}", users=USERS, p1=PASV[0], p2=PASV[1], masq=_masquerade(), logs=LOG_DIR, log=LOG,
                                   fmt=LOG_FORMAT, tls="off" if c["plain"] else "on", cert=_cert_lines(), deny=_deny()), 0o600)


def _write_unit():
    if _put(UNIT_FILE, UNIT_TEXT.format(unit=UNIT, conf=PCONF, logs=LOG_DIR), 0o644):
        run(["systemctl", "daemon-reload"])
        return True
    return False


def kick(st, only=None):
    """Sitenin açık FTP bağlantılarını keser (hesap silindi, şifre değişti, site askıya alındı)."""
    try:
        uid = pwd.getpwnam(st["user"]).pw_uid
        pids = Path(f"/sys/fs/cgroup/system.slice/{UNIT}.service/cgroup.procs").read_text().split()
    except (KeyError, OSError):
        return
    for pid in pids:
        try:
            ids = re.search(r"^Uid:\s+(\d+)\s+(\d+)", Path(f"/proc/{pid}/status").read_text(), re.M)
            if ids and str(uid) in ids.groups():
                os.kill(int(pid), signal.SIGTERM)
        except OSError:
            pass


def _ufw(c, on):
    if TAG:
        return
    rc, out = run(["ufw", "status"])
    rules = ["21/tcp", f"{PASV[0]}:{PASV[1]}/tcp"]
    if on and rc == 0 and "Status: active" in out:
        for r in rules:
            if not re.search(rf"^{re.escape(r)}\s+ALLOW", out, re.M):
                run(["ufw", "allow", r, "comment", "Hostpanel FTP"])
                c["ufw"] = sorted({*c["ufw"], r})
    elif not on:
        for r in c["ufw"]:
            run(["ufw", "delete", "allow", r])
        c["ufw"] = []


def _port_owner():
    rc, out = run(["ss", "-Hltnp", f"sport = :{PORT}"])
    m = re.search(r'users:\(\("([^"]+)"', out)
    return m[1] if m else ""


def _enable(job, plain):
    with _LOCK:
        c = load_conf()
        c["plain"] = plain
        if run(["systemctl", "is-active", "--quiet", UNIT])[0] and _port_owner():
            raise HelperError(f"{PORT} numaralı portu başka bir program kullanıyor: {_port_owner()}")
        if not installed():
            job.log("ProFTPD kuruluyor")
            # paketin kendi servisi (sistem kullanıcılarına açık FTP) kurulum ve güncellemelerde başlamaz
            atomic(DISTRO, "# Hostpanel: FTP hostpanel-ftp.service ile calisir; paketin kendi servisi acilmaz\n"
                           "[Unit]\nConditionPathExists=/etc/hostpanel/ftp/paket-servisi-acik\n")
            run(["systemctl", "daemon-reload"])
            env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
            apt_update(300)
            must(["apt-get", "install", "-y", "-q", "--no-install-recommends", "-o", "DPkg::Lock::Timeout=180", "proftpd-core", "proftpd-mod-crypto"],
                 "ProFTPD kurulamadi", timeout=900, env=env)
        job.log("Ayarlar yazılıyor")
        _write_conf(c)
        Path(f"/run/{UNIT}").mkdir(mode=0o700, exist_ok=True)
        must(["proftpd", "-t", "-c", str(PCONF)], "FTP ayari hatali")
        _write_unit()
        if not TAG:
            must(["systemctl", "enable", UNIT], "FTP servisi etkinlestirilemedi")
        must(["systemctl", "restart", UNIT], "FTP servisi baslatilamadi")
        for _ in range(50):
            if _port_owner():
                break
            time.sleep(0.1)
        else:
            raise HelperError("FTP servisi açılmadı: " + run(["journalctl", "-u", UNIT, "-n", "5", "--no-pager", "-o", "cat"])[1][-300:])
        if not TAG:
            LOG.touch(mode=0o640)
            atomic(LOGROTATE, f"{LOG_DIR}/olay.log {LOG_DIR}/sistem.log {{\n    weekly\n    maxsize 200M\n    rotate 8\n    missingok\n    notifempty\n    "
                              f"create 0640 root root\n    sharedscripts\n    postrotate\n        systemctl kill -s HUP --kill-who=main {UNIT} || true\n    endscript\n}}\n", 0o644)
            if Path("/etc/fail2ban/jail.d").is_dir():
                atomic(JAIL_FILTER, FILTER_TEXT, 0o644)
                _put(JAIL, _jail(), 0o644)
                run(["fail2ban-client", "reload"], timeout=60)
        _ufw(c, True)
        c["enabled"] = True
        atomic(CONF_FILE, json.dumps(c), 0o600)
    job.log(f"FTP açık: port {PORT}, pasif portlar {PASV[0]}-{PASV[1]}")
    return {"enabled": True}


def a_ftp_enable(p):
    return start_job("ftp", "FTP sunucusunu aç", _enable, check_bool(p.get("plain"), "plain"))


def a_ftp_disable(p):
    with _LOCK:
        c = load_conf()
        run(["systemctl", "disable", "--now", UNIT], timeout=60)
        UNIT_FILE.unlink(missing_ok=True)
        run(["systemctl", "daemon-reload"])
        if JAIL.exists() and not TAG:
            JAIL.unlink()
            run(["fail2ban-client", "reload"], timeout=60)
        _ufw(c, False)
        c["enabled"] = False
        atomic(CONF_FILE, json.dumps(c), 0o600)
    return {"enabled": False}


def status():
    c = load_conf()
    return {"enabled": c["enabled"], "active": c["enabled"] and run(["systemctl", "is-active", "--quiet", UNIT])[0] == 0, "plain": c["plain"],
            "host": PANEL_DOMAIN or socket.gethostname(), "port": PORT, "pasv": f"{PASV[0]}-{PASV[1]}", "nat": bool(_masquerade())}


def a_ftp_status(p):
    n = [{"domain": st["domain"], "n": len(st["ftp"])} for st in all_states() if st.get("ftp")]
    return {**status(), "sites": n}


# ---------------- hesaplar ----------------

def _dir(st, value):
    """Hesabın klasörü: sitenin içinde, var olan, sembolik linksiz bir dizin."""
    rel = str(value or "").strip().strip("/")
    if len(rel) > 300 or re.search(r"[:\x00-\x1f\x7f]", rel) or any(x in ("", ".", "..") for x in rel.split("/") if rel):
        raise HelperError("klasör geçersiz")
    base = WEB_ROOT / st["domain"]
    full = base / rel if rel else base
    if not full.is_dir() or os.path.realpath(full) != str(full):
        raise HelperError("klasör bulunamadı (sembolik link de olamaz)")
    if full.stat().st_uid != pwd.getpwnam(st["user"]).pw_uid:
        raise HelperError("klasör bu siteye ait değil")
    return rel


def _hash(pw):
    from hp_siteext import hash_password
    if isinstance(pw, str) and len(pw) < 10:
        raise HelperError("FTP şifresi en az 10 karakter olmalı")
    return hash_password(pw)


def view(st):
    return [{"name": a["name"], "login": f"{a['name']}@{st['domain']}", "dir": a["dir"], "created": a.get("created")} for a in st.get("ftp", [])]


def a_ftp_list(p):
    st = load(check_domain(p.get("domain")))
    return {"accounts": view(st), "server": status(), "suspended": bool(st.get("suspended"))}


def _find(st, name):
    a = next((x for x in st.get("ftp", []) if x["name"] == name), None)
    if not a:
        raise HelperError("FTP hesabı bulunamadı")
    return a


def a_ftp_add(p):
    d, name = check_domain(p.get("domain")), str(p.get("name", "")).strip().lower()
    if not NAME_RE.fullmatch(name):
        raise HelperError("hesap adı küçük harf, rakam, nokta, tire ve alt çizgiden oluşur (en fazla 32)")
    if not load_conf()["enabled"]:
        raise HelperError("FTP sunucusu kapalı; yönetici açmalı")
    with CONFIG_LOCK:
        st = load(d)
        if any(x["name"] == name for x in st.get("ftp", [])):
            raise HelperError("bu adla bir FTP hesabı zaten var")
        if len(st.get("ftp", [])) >= MAX_ACCOUNTS:
            raise HelperError(f"site başına en fazla {MAX_ACCOUNTS} FTP hesabı olabilir")
        hp_db.room(p.get("limits"), key="ftp", what="FTP hesabı")
        rel = _dir(st, p.get("dir", "public_html"))
        st.setdefault("ftp", []).append({"name": name, "hash": _hash(p.get("password")), "dir": rel, "created": int(time.time())})
        save(st)
        rebuild()
    return {"login": f"{name}@{d}", "dir": rel}


def a_ftp_password(p):
    with CONFIG_LOCK:
        st = load(check_domain(p.get("domain")))
        _find(st, p.get("name"))["hash"] = _hash(p.get("password"))
        save(st)
        rebuild()
    kick(st)
    return {"changed": True}


def a_ftp_delete(p):
    with CONFIG_LOCK:
        st = load(check_domain(p.get("domain")))
        st["ftp"].remove(_find(st, p.get("name")))
        save(st)
        rebuild()
    kick(st)
    return {"deleted": True}


def loop():
    """Güncellemede değişen ayarı, dolan kotayı ve yenilenen sertifikayı uygular, hesapları site durumlarıyla eşitler."""
    seen = None
    while True:
        try:
            c = load_conf()
            if c["enabled"]:
                with _LOCK:
                    unit, conf = _write_unit(), _write_conf(c)
                    now = Path(os.path.realpath(cert()[0])).stat().st_mtime_ns
                    if unit:
                        run(["systemctl", "restart", UNIT], timeout=60)
                    elif conf or seen and seen != now:
                        run(["systemctl", "reload", UNIT], timeout=60)
                    seen = now
                    if not TAG and JAIL.exists() and _put(JAIL, _jail(), 0o644):
                        run(["fail2ban-client", "reload"], timeout=60)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(120)


ACTIONS = {
    "ftp_enable": (a_ftp_enable, "free"),
    "ftp_disable": (a_ftp_disable, "free"),
    "ftp_status": (a_ftp_status, "free"),
    "ftp_list": (a_ftp_list, "free"),
    "ftp_add": (a_ftp_add, "free"),
    "ftp_password": (a_ftp_password, "free"),
    "ftp_delete": (a_ftp_delete, "free"),
}
