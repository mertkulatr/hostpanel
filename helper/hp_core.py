"""Ortak yardımcılar: sabitler, hata tipi, komut çalıştırma, durum dosyaları, kilitler, işler."""
import hashlib
import fcntl
import json
import os
import pwd
import re
import secrets
import subprocess
import threading
import time
import traceback
from pathlib import Path

PANEL_USER = "hostpanel"
STATE_ROOT = Path("/var/lib/hostpanel-helper")
STATE_DIR = STATE_ROOT / "sites"
GLOBAL_DIR = STATE_ROOT / "php"
JOBS_FILE = Path(os.environ.get("HP_JOBS", str(STATE_ROOT / "jobs.json")))
WEB_ROOT = Path("/var/www")
NGX_AVAIL = Path("/etc/nginx/sites-available")
NGX_ENABLED = Path("/etc/nginx/sites-enabled")
CUSTOM_DIR = Path("/etc/nginx/hostpanel/custom")
PHP_DIR = Path("/etc/nginx/hostpanel/php")
BACKUP_DIR = Path("/var/backups/hostpanel")
SPOOL_DIR = Path("/opt/hostpanel/data/spool")
HELPER_DIR = Path(__file__).resolve().parent
ALLOWED_PHP = ["8.1", "8.2", "8.3", "8.4"]
CONF_FILE = Path(os.environ.get("HP_CONF", "/etc/hostpanel/hostpanel.conf"))
MAILCOW_CONF = Path(os.environ.get("HP_MAILCOW_CONF", "/opt/mailcow-dockerized/mailcow.conf"))


def read_kv(path):
    """KEY=VALUE biçimindeki (shell uyumlu) yapılandırma dosyasını okur."""
    out = {}
    try:
        for line in Path(path).read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    return out


CONF = read_kv(CONF_FILE)
PANEL_DOMAIN = CONF.get("PANEL_DOMAIN", "").lower()


def _protected():
    """Panelin ve (varsa) mailcow'un alan adları site olarak kullanılamaz."""
    names = {PANEL_DOMAIN, *CONF.get("PROTECTED", "").lower().split()}
    mail = read_kv(MAILCOW_CONF).get("MAILCOW_HOSTNAME", "").lower()
    if mail:
        names.add(mail)
        if mail.count(".") >= 2:
            base = mail.split(".", 1)[1]
            names |= {f"autodiscover.{base}", f"autoconfig.{base}"}
    return {n for n in names if n}


PROTECTED = _protected()


def _own_mail_host():
    """Kendi e-posta sistemimizin sunucu adı (kurulumdan sonra değişebildiği için her seferinde okunur)."""
    try:
        s = json.loads((STATE_ROOT / "mail-own.json").read_text())
        return s.get("host", "") if s.get("active") else ""
    except (OSError, ValueError):
        return ""


DOMAIN_RE = re.compile(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
APT_ENV = dict(os.environ, LC_ALL="C", DEBIAN_FRONTEND="noninteractive")

# Yapılandırma (nginx/php-fpm/kullanıcı) değiştiren işlemler bu kilidi alır.


class _ConfigLock:
    """nginx / php-fpm / kullanıcı değişiklikleri için kilit: hem iş parçacıkları hem süreçler arası
    (ör. testler çalışırken panelden yapılan işlem yarım kalmış bir yapılandırmayı görmez)."""

    def __init__(self, path):
        self._lock, self._path, self._depth, self._fd = threading.RLock(), path, 0, -1

    def __enter__(self):
        self._lock.acquire()
        try:
            if self._depth == 0:
                self._fd = os.open(self._path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
                fcntl.flock(self._fd, fcntl.LOCK_EX)
            self._depth += 1
        except BaseException:
            if self._depth == 0 and self._fd >= 0:
                os.close(self._fd)
                self._fd = -1
            self._lock.release()
            raise
        return self

    def __exit__(self, *exc):
        self._depth -= 1
        if self._depth == 0:
            os.close(self._fd)
            self._fd = -1
        self._lock.release()


CONFIG_LOCK = _ConfigLock(os.environ.get("HP_LOCK", "/run/hostpanel/config.lock"))
_DOMAIN_LOCKS = {}
_DL_GUARD = threading.Lock()


class HelperError(Exception):
    pass


class Stream:
    """İşlem bunu döndürürse yanıt satırından sonra üreteçten gelen ham veri soketten akıtılır (diske yazılmaz)."""

    def __init__(self, gen):
        self.gen = gen


def domain_lock(d):
    with _DL_GUARD:
        return _DOMAIN_LOCKS.setdefault(d, threading.Lock())


def run(cmd, timeout=120, env=None, input=None, cwd=None):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           env=env, input=input, cwd=cwd)
    except subprocess.TimeoutExpired:
        return 124, f"zaman asimi ({timeout} sn): {cmd[0]}"
    except FileNotFoundError:
        return 127, f"komut bulunamadi: {cmd[0]}"
    return r.returncode, (r.stdout + r.stderr).strip()


def apt_update(timeout=600):
    """Paket listesini yeniler. Depo sahibi yalnızca görünen adını (Label) değiştirdiğinde apt onay bekleyip durur; bu kabul edilir.
    İmza, kaynak (Origin) ve sürüm adı denetimleri aynen kalır."""
    return run(["apt-get", "-o", "DPkg::Lock::Timeout=600", "-o", "Acquire::AllowReleaseInfoChange::Label=true", "update", "-q"],
               timeout=timeout, env=APT_ENV)


def must(cmd, msg, timeout=120, input=None, env=None, cwd=None):
    rc, out = run(cmd, timeout=timeout, input=input, env=env, cwd=cwd)
    if rc != 0:
        raise HelperError(f"{msg}: {out[-600:]}")
    return out


def atomic(path, text, mode=0o644):
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def web_dir_perms(path):
    """Site dizinini nginx'in okuyabileceği hale getirir. Dizinin sahibi site olduğundan yol adıyla değil açılmış dizinle
    çalışılır: site tam o anda dizini bir bağlantıyla değiştirse bile başka bir yerin sahipliği değişmez."""
    import grp
    gid = grp.getgrnam("www-data").gr_gid
    up = os.path.dirname(path)
    parent = os.open(up, os.O_RDONLY | os.O_DIRECTORY | (0 if up == str(WEB_ROOT) else os.O_NOFOLLOW))
    try:
        fd = os.open(os.path.basename(path), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
    except OSError:
        raise HelperError(f"{path} bir dizin degil")
    finally:
        os.close(parent)
    try:
        os.fchown(fd, -1, gid)
        os.fchmod(fd, 0o750)
    finally:
        os.close(fd)


def uname(d):
    return "s_" + hashlib.sha1(d.encode()).hexdigest()[:10]


def check_domain(d):
    if not isinstance(d, str) or not DOMAIN_RE.fullmatch(d):
        raise HelperError("gecersiz alan adi")
    if d in PROTECTED or d.startswith("www.") or d == _own_mail_host():
        raise HelperError("bu alan adi korumali")
    return d


def check_bool(v, name="deger"):
    if not isinstance(v, bool):
        raise HelperError(f"gecersiz {name}")
    return v


def check_int(v, lo, hi, name="deger"):
    try:
        v = int(v)
    except (TypeError, ValueError):
        raise HelperError(f"gecersiz {name}")
    if not lo <= v <= hi:
        raise HelperError(f"{name} {lo}-{hi} araliginda olmali")
    return v


def installed_php():
    return [v for v in ALLOWED_PHP if Path(f"/etc/php/{v}/fpm").is_dir()]


def check_php(v):
    if v not in installed_php():
        raise HelperError("php surumu kurulu degil")
    return v


_CERT_END = {}


def cert_end(path):
    """Sertifikanın bitiş zamanı (epoch) ya da None. Dosya değişmedikçe openssl yeniden çalıştırılmaz."""
    try:
        s = os.stat(path)
    except OSError:
        return None
    key = (s.st_ino, s.st_mtime_ns, s.st_size)
    hit = _CERT_END.get(str(path))
    if hit and hit[0] == key:
        return hit[1]
    rc, out = run(["openssl", "x509", "-enddate", "-noout", "-in", str(path)])
    if rc:
        return None
    rc, ts = run(["date", "-d", out.replace("notAfter=", ""), "+%s"])
    if rc or not ts.isdigit():
        return None
    _CERT_END[str(path)] = (key, int(ts))
    return int(ts)


def sp(d):
    return STATE_DIR / f"{d}.json"


def is_locked(d):
    """Site silme koruması altında mı? (bilinmeyen ad: hayır)"""
    if not DOMAIN_RE.fullmatch(d):
        return False
    try:
        return json.loads(sp(d).read_text()).get("locked") is True
    except FileNotFoundError:
        return False


def load(d):
    try:
        st = json.loads(sp(d).read_text())
    except FileNotFoundError:
        raise HelperError("site bulunamadi")
    if st.get("user") != uname(d):
        raise HelperError("durum dosyasi tutarsiz")
    st.setdefault("ini", {})
    st.setdefault("dbs", [])
    st.setdefault("cron", [])
    st.setdefault("backup", {"auto": False, "keep": 7})
    return st


def save(st):
    atomic(sp(st["domain"]), json.dumps(st, indent=1), 0o600)


def all_states():
    out = []
    for f in sorted(STATE_DIR.glob("*.json")):
        try:
            out.append(load(f.stem))
        except Exception:
            pass
    return out


def site_ids(st):
    pw = pwd.getpwnam(st["user"])
    return pw.pw_uid, pw.pw_gid


def panel_uid():
    return pwd.getpwnam(PANEL_USER).pw_uid


# ---------------- spool (panel <-> helper dosya aktarımı) ----------------

TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{16,64}")


def _spool_dirfd():
    fd = os.open(SPOOL_DIR, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    st = os.fstat(fd)
    if st.st_uid != panel_uid():
        os.close(fd)
        raise HelperError("spool dizini sahibi hatali")
    return fd


def spool_open_read(token):
    """Panelin yüklediği dosyayı güvenle aç (symlink takibi yok)."""
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        raise HelperError("gecersiz dosya anahtari")
    dfd = _spool_dirfd()
    try:
        fd = os.open(token, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dfd)
        st = os.fstat(fd)
        if st.st_uid != panel_uid() or not (st.st_mode & 0o170000 == 0o100000):
            os.close(fd)
            raise HelperError("gecersiz yukleme dosyasi")
        return fd
    except FileNotFoundError:
        raise HelperError("yuklenen dosya bulunamadi")
    finally:
        os.close(dfd)


def spool_unlink(token):
    if isinstance(token, str) and TOKEN_RE.fullmatch(token):
        dfd = _spool_dirfd()
        try:
            os.unlink(token, dir_fd=dfd)
        except FileNotFoundError:
            pass
        finally:
            os.close(dfd)


def spool_create():
    """Panelin okuyabileceği yeni bir spool dosyası oluştur, (token, fd) döndür."""
    token = secrets.token_urlsafe(24)
    dfd = _spool_dirfd()
    try:
        fd = os.open(token, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600,
                     dir_fd=dfd)
    finally:
        os.close(dfd)
    os.fchown(fd, panel_uid(), -1)
    return token, fd


# ---------------- arka plan işleri ----------------

JOBS = {}
_JOBS_LOCK = threading.Lock()
MAX_JOBS = 200


def _persist_jobs():
    with _JOBS_LOCK:
        items = sorted(JOBS.values(), key=lambda j: j["started"])[-MAX_JOBS:]
        data = json.dumps(items)
    try:
        atomic(JOBS_FILE, data, 0o600)
    except OSError:
        pass


def load_jobs():
    try:
        for j in json.loads(JOBS_FILE.read_text()):
            if j.get("status") == "running":
                j["status"] = "failed"
                j["log"].append("Helper yeniden basladi, is yarida kaldi.")
            JOBS[j["id"]] = j
    except (FileNotFoundError, ValueError):
        pass


class Job:
    def __init__(self, rec):
        self.rec = rec

    def log(self, msg):
        line = time.strftime("%H:%M:%S ") + str(msg)
        with _JOBS_LOCK:
            self.rec["log"].append(line[:2000])
            if len(self.rec["log"]) > 500:
                del self.rec["log"][:100]


def start_job(kind, title, fn, *args, domain=None):
    jid = secrets.token_hex(8)
    rec = {"id": jid, "kind": kind, "title": title, "domain": domain, "status": "running",
           "started": int(time.time()), "finished": None, "log": [], "result": None}
    with _JOBS_LOCK:
        if domain and any(j["status"] == "running" and j.get("domain") == domain
                          and j["kind"] in ("backup", "restore", "wordpress")
                          and kind in ("backup", "restore", "wordpress")
                          for j in JOBS.values()):
            raise HelperError("bu site icin zaten calisan bir yedek/geri yukleme isi var")
        JOBS[jid] = rec
        done = sorted((j for j in JOBS.values() if j["status"] != "running"), key=lambda j: j["started"])
        for j in done[:max(0, len(JOBS) - MAX_JOBS)]:
            del JOBS[j["id"]]
    job = Job(rec)

    def target():
        try:
            res = fn(job, *args)
            rec["result"] = res
            rec["status"] = "done"
            job.log("Tamamlandi.")
        except HelperError as e:
            rec["status"] = "failed"
            job.log(f"HATA: {e}")
        except Exception as e:  # noqa
            traceback.print_exc()
            rec["status"] = "failed"
            job.log(f"Ic hata: {type(e).__name__}: {e}")
        rec["finished"] = int(time.time())
        _persist_jobs()

    _persist_jobs()
    threading.Thread(target=target, daemon=True, name=f"job-{kind}").start()
    return {"job": jid}


def a_job_get(p):
    j = JOBS.get(p.get("id"))
    if not j:
        raise HelperError("is bulunamadi")
    with _JOBS_LOCK:
        return json.loads(json.dumps(j))


def a_job_list(p):
    with _JOBS_LOCK:
        items = sorted(JOBS.values(), key=lambda j: j["started"], reverse=True)
        lim = check_int(p.get("limit", 50), 1, MAX_JOBS, "limit")
        return [{k: j[k] for k in ("id", "kind", "title", "domain", "status", "started", "finished")}
                for j in items[:lim]]


def a_job_clear(p):
    """Bitmiş test işlerini (*.invalid alan adları) geçmişten siler."""
    with _JOBS_LOCK:
        drop = [k for k, j in JOBS.items() if j["status"] != "running"
                and (j.get("domain") or "").endswith(".invalid")]
        for k in drop:
            del JOBS[k]
    _persist_jobs()
    return {"removed": len(drop)}


ACTIONS = {
    "job_clear": (a_job_clear, "free"),
    "job_get": (a_job_get, "free"),
    "job_list": (a_job_list, "free"),
}
