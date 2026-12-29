"""Uzak yedek: yerel yedek arşivlerini SFTP sunucusuna veya S3 uyumlu depolamaya (AWS, Cloudflare R2,
Backblaze B2, Wasabi, MinIO...) rclone ile kopyalar; uzakta saklama süresi uygular; uzaktaki bir
yedeği geri yüklemek için sunucuya indirir.

Ayarlar /var/lib/hostpanel-helper/remote.json (600). SFTP için varsayılan kimlik doğrulama
panelin ürettiği SSH anahtarıdır; şifre kullanılırsa rclone'un gizlenmiş (obscured) biçiminde saklanır.
"""
import json
import os
import re
import socket
import time

from pathlib import Path as _P

from hp_core import (
    BACKUP_DIR, CONFIG_LOCK, STATE_ROOT, HelperError, atomic, check_bool, check_int, run, start_job,
)
CONF_DIR = _P(os.environ.get("HP_CONF_DIR", str(STATE_ROOT)))

CONF_FILE = CONF_DIR / "remote.json"
RCLONE_CONF = CONF_DIR / "rclone.conf"
KEY = CONF_DIR / "remote_ed25519"
KNOWN = CONF_DIR / "remote_known_hosts"
HOST_RE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
USER_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")
PATH_RE = re.compile(r"[A-Za-z0-9._/-]{0,200}")
BUCKET_RE = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
KEYID_RE = re.compile(r"[A-Za-z0-9/+=._-]{4,256}")
URL_RE = re.compile(r"https?://[A-Za-z0-9.-]+(:\d+)?/?")
REMOTE_FILE_RE = re.compile(r"([a-z0-9.-]{4,253}|_panel|_mail)/[A-Za-z0-9._-]{1,120}\.tar\.gz")
PROVIDERS = {"AWS": "Amazon S3", "Cloudflare": "Cloudflare R2", "Wasabi": "Wasabi",
             "Other": "Diğer S3 uyumlu (Backblaze B2, MinIO, Hetzner...)"}
SKIP_DIRS = ("_deploy", "_system", "_deleted")
TEST_LOCAL = os.environ.get("HP_REMOTE_TEST_LOCAL") == "1"   # yalnızca testler: yerel dizin hedefi


def default_path():
    return "hostpanel/" + re.sub(r"[^A-Za-z0-9._-]", "-", socket.gethostname())[:60]


DEFAULTS = {"enabled": False, "type": "sftp", "path": "", "keep_days": 30,
            "sftp": {"host": "", "port": 22, "user": "", "auth": "key", "pass": ""},
            "s3": {"provider": "Other", "endpoint": "", "region": "", "bucket": "",
                   "access_key": "", "secret_key": ""},
            "local": {"dir": ""}, "last": {}}


def load_conf():
    try:
        c = json.loads(CONF_FILE.read_text())
    except (OSError, ValueError):
        c = {}
    out = json.loads(json.dumps(DEFAULTS))
    for k, v in c.items():
        if isinstance(out.get(k), dict) and isinstance(v, dict):
            out[k].update(v)
        elif k in out:
            out[k] = v
    out["path"] = out["path"] or default_path()
    return out


def _save(c):
    atomic(CONF_FILE, json.dumps(c), 0o600)


def rclone_ok():
    rc, _ = run(["rclone", "version"], timeout=20)
    return rc == 0


def ensure_key():
    if not KEY.exists():
        rc, out = run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C",
                       f"hostpanel@{socket.gethostname()}", "-f", str(KEY)])
        if rc:
            raise HelperError(f"SSH anahtarı oluşturulamadı: {out[-200:]}")
        os.chmod(KEY, 0o600)
    return KEY.with_suffix(".pub").read_text().strip()


def _write_rclone(c):
    t = c["type"]
    lines = ["[hpremote]"]
    if t == "sftp":
        s = c["sftp"]
        lines += ["type = sftp", f"host = {s['host']}", f"port = {int(s['port'])}", f"user = {s['user']}"]
        if s.get("auth") == "password":
            lines.append(f"pass = {s.get('pass', '')}")
        else:
            ensure_key()
            lines.append(f"key_file = {KEY}")
        if KNOWN.exists():
            lines.append(f"known_hosts_file = {KNOWN}")
    elif t == "s3":
        s = c["s3"]
        lines += ["type = s3", f"provider = {s['provider']}", f"access_key_id = {s['access_key']}",
                  f"secret_access_key = {s['secret_key']}", "no_check_bucket = true"]
        if s.get("region"):
            lines.append(f"region = {s['region']}")
        if s.get("endpoint"):
            lines.append(f"endpoint = {s['endpoint']}")
    elif t == "local" and TEST_LOCAL:
        lines += ["type = local"]
    else:
        raise HelperError("uzak yedek türü geçersiz")
    atomic(RCLONE_CONF, "\n".join(lines) + "\n", 0o600)


def target(c):
    path = c["path"].strip("/")
    if c["type"] == "s3":
        return f"hpremote:{c['s3']['bucket']}/{path}"
    if c["type"] == "local":
        return f"hpremote:{c['local']['dir'].rstrip('/')}/{path}"
    return f"hpremote:{path}"


def rclone(c, *args, timeout=600):
    _write_rclone(c)
    return run(["rclone", "--config", str(RCLONE_CONF), "--contimeout", "20s", "--timeout", "60s",
                "--retries", "2", "--low-level-retries", "3", *args], timeout=timeout,
               env=dict(os.environ, RCLONE_CONFIG_PASS="", HOME=str(CONF_DIR)))


def _err(out):
    low = out.lower()
    hints = [
        (("knownhosts", "key mismatch", "host key"),
         "Sunucunun SSH anahtarı kayıtlı olanla eşleşmiyor (sunucu yeniden kurulmuş veya araya giren biri var). "
         "Eminsen 'Sunucu parmak izini unut' ile sıfırla."),
        (("unable to authenticate", "permission denied", "no supported methods"),
         "SSH girişi reddedildi: panelin anahtarı uzak sunucuda ~/.ssh/authorized_keys dosyasına eklendi mi, "
         "kullanıcı adı/şifre doğru mu?"),
        (("no such host", "lookup "), "Sunucu adı çözümlenemedi (DNS)."),
        (("connection refused",), "Bağlantı reddedildi: port doğru mu, sunucu çalışıyor mu?"),
        (("i/o timeout", "timed out", "deadline exceeded"), "Bağlantı zaman aşımına uğradı (güvenlik duvarı?)."),
        (("invalidaccesskeyid", "signaturedoesnotmatch", "accessdenied", "403"),
         "S3 erişimi reddedildi: anahtarlar ve bucket izinleri doğru mu?"),
        (("nosuchbucket",), "Bucket bulunamadı: adı ve bölgesi doğru mu?"),
    ]
    for keys, msg in hints:
        if any(k in low for k in keys):
            return msg
    lines = [ln for ln in out.splitlines() if "ERROR" in ln or "Failed" in ln or "error" in ln.lower()]
    return (lines[-1] if lines else out[-300:])[-300:]


def _keyscan(c):
    s = c["sftp"]
    rc, out = run(["ssh-keyscan", "-T", "10", "-p", str(int(s["port"])), s["host"]], timeout=30)
    keys = "\n".join(ln for ln in out.splitlines() if ln and not ln.startswith("#"))
    if rc or not keys:
        raise HelperError(f"{s['host']}:{s['port']} adresine SSH ile ulaşılamadı")
    atomic(KNOWN, keys + "\n", 0o600)
    rc, fp = run(["ssh-keygen", "-lf", str(KNOWN)])
    return [ln.split()[1] + " " + ln.split()[-1] for ln in fp.splitlines() if len(ln.split()) >= 2]


# ---------------- işlemler ----------------

def a_remote_get(p):
    c = load_conf()
    out = json.loads(json.dumps(c))
    out["sftp"]["has_pass"] = bool(c["sftp"].get("pass"))
    out["sftp"]["pass"] = ""
    out["s3"]["has_secret"] = bool(c["s3"].get("secret_key"))
    out["s3"]["secret_key"] = ""
    out["pubkey"] = ensure_key()
    out["host_keys"] = []
    if KNOWN.exists():
        rc, fp = run(["ssh-keygen", "-lf", str(KNOWN)])
        out["host_keys"] = [ln.split()[1] + " " + ln.split()[-1] for ln in fp.splitlines() if len(ln.split()) >= 2]
    out["providers"] = PROVIDERS
    out["rclone"] = rclone_ok()
    out["test_local"] = TEST_LOCAL
    return out


def a_remote_save(p):
    c = load_conf()
    old = json.loads(json.dumps(c))
    t = p.get("type")
    if t not in ("sftp", "s3") and not (t == "local" and TEST_LOCAL):
        raise HelperError("uzak yedek türü geçersiz")
    c["type"] = t
    c["enabled"] = check_bool(p.get("enabled"), "enabled")
    path = str(p.get("path", "")).strip().strip("/")
    if not PATH_RE.fullmatch(path) or ".." in path.split("/"):
        raise HelperError("uzak klasör geçersiz (harf, rakam, . _ - /)")
    c["path"] = path or default_path()
    c["keep_days"] = check_int(p.get("keep_days", 30), 0, 3650, "saklama süresi")
    if t == "sftp":
        s = p.get("sftp") or {}
        host = str(s.get("host", "")).strip()
        user = str(s.get("user", "")).strip()
        if not HOST_RE.fullmatch(host):
            raise HelperError("SFTP sunucusu geçersiz")
        if not USER_RE.fullmatch(user):
            raise HelperError("SFTP kullanıcı adı geçersiz")
        auth = s.get("auth", "key")
        if auth not in ("key", "password"):
            raise HelperError("gecersiz kimlik dogrulama")
        new = {"host": host, "port": check_int(s.get("port", 22), 1, 65535, "port"), "user": user,
               "auth": auth, "pass": c["sftp"].get("pass", "")}
        pw = s.get("password")
        if auth == "password" and isinstance(pw, str) and pw:
            rc, ob = run(["rclone", "obscure", "-"], input=pw[:500])
            if rc:
                raise HelperError("şifre işlenemedi (rclone kurulu mu?)")
            new["pass"] = ob.strip()
        if auth == "password" and not new["pass"]:
            raise HelperError("SFTP şifresi gerekli")
        if (new["host"], new["port"]) != (old["sftp"]["host"], old["sftp"]["port"]):
            KNOWN.unlink(missing_ok=True)   # sunucu değişti: anahtarı yeniden öğren
        c["sftp"] = new
    elif t == "s3":
        s = p.get("s3") or {}
        prov = s.get("provider", "Other")
        if prov not in PROVIDERS:
            raise HelperError("sağlayıcı geçersiz")
        bucket = str(s.get("bucket", "")).strip()
        if not BUCKET_RE.fullmatch(bucket):
            raise HelperError("bucket adı geçersiz")
        endpoint = str(s.get("endpoint", "")).strip()
        if endpoint and not URL_RE.fullmatch(endpoint):
            raise HelperError("endpoint https://... biçiminde olmalı")
        if prov != "AWS" and not endpoint:
            raise HelperError("bu sağlayıcı için endpoint adresi gerekli")
        region = str(s.get("region", "")).strip()
        if region and not re.fullmatch(r"[a-z0-9-]{2,32}", region):
            raise HelperError("bölge geçersiz")
        ak = str(s.get("access_key", "")).strip()
        if not KEYID_RE.fullmatch(ak):
            raise HelperError("erişim anahtarı geçersiz")
        sk = s.get("secret_key")
        secret = c["s3"].get("secret_key", "")
        if isinstance(sk, str) and sk.strip():
            if not KEYID_RE.fullmatch(sk.strip()):
                raise HelperError("gizli anahtar geçersiz")
            secret = sk.strip()
        if not secret:
            raise HelperError("gizli anahtar gerekli")
        c["s3"] = {"provider": prov, "endpoint": endpoint, "region": region, "bucket": bucket,
                   "access_key": ak, "secret_key": secret}
    else:
        d = str((p.get("local") or {}).get("dir", ""))
        if not d.startswith("/tmp/") or ".." in d:
            raise HelperError("test dizini /tmp altında olmalı")
        c["local"] = {"dir": d}
    _save(c)
    return {"saved": True}


def a_remote_test(p):
    c = load_conf()
    if not rclone_ok():
        raise HelperError("rclone kurulu değil (sudo apt install rclone)")
    fps = []
    if c["type"] == "sftp":
        if not c["sftp"]["host"]:
            raise HelperError("önce ayarları kaydet")
        if not KNOWN.exists():
            fps = _keyscan(c)
    rc, out = rclone(c, "mkdir", target(c), timeout=90)
    if rc:
        raise HelperError("bağlantı başarısız: " + _err(out))
    rc, out = rclone(c, "lsf", target(c), "--max-depth", "1", timeout=90)
    if rc:
        raise HelperError("listeleme başarısız: " + _err(out))
    return {"ok": True, "entries": len([x for x in out.splitlines() if x.strip()]), "host_keys": fps}


def _filters():
    args = []
    for d in SKIP_DIRS:
        args += ["--filter", f"- /{d}/**"]
    return args + ["--filter", "+ /*/*.tar.gz", "--filter", "+ /*/*.json", "--filter", "- **"]


def _save_last(last):
    """Yalnızca son sonucu yazar: kopyalama saatler sürebilir, bu arada kaydedilen ayarlar ezilmesin."""
    with CONFIG_LOCK:
        c = load_conf()
        c["last"] = last
        _save(c)
    return last


def sync(job, c=None):
    """Yerel yedekleri uzağa kopyalar ve eski uzak yedekleri siler. Hata yükseltir."""
    c = c or load_conf()
    if not rclone_ok():
        raise HelperError("rclone kurulu değil")
    if c["type"] == "sftp" and not KNOWN.exists():
        _keyscan(c)
    tgt = target(c)
    job.log(f"Uzak hedef: {tgt.split(':', 1)[1]} ({c['type']})")
    started = time.time()
    age = ["--max-age", f"{c['keep_days']}d"] if c["keep_days"] else []   # silineni geri yükleme
    rc, out = rclone(c, "copy", str(BACKUP_DIR), tgt, *_filters(), *age, "--stats-one-line", "--stats", "0",
                     "-v", timeout=6 * 3600)
    copied = len(re.findall(r": Copied \(new\)", out))
    if rc:
        msg = _err(out)
        _save_last({"ts": int(time.time()), "ok": False, "msg": msg})
        raise HelperError("uzak kopyalama başarısız: " + msg)
    job.log(f"{copied} yeni dosya kopyalandı ({int(time.time() - started)} sn)")
    deleted = 0
    if c["keep_days"]:
        rc, out = rclone(c, "delete", tgt, "--min-age", f"{c['keep_days']}d", "--include", "*.tar.gz",
                         "--include", "*.json", "-v", timeout=3600)
        deleted = len(re.findall(r": Deleted", out))
        if deleted:
            job.log(f"Uzakta {c['keep_days']} günden eski {deleted} dosya silindi")
    rc, out = rclone(c, "size", tgt, "--json", timeout=600)
    size = {}
    if rc == 0:
        try:
            size = json.loads(out[out.index("{"):])
        except ValueError:
            size = {}
    last = _save_last({"ts": int(time.time()), "ok": True, "copied": copied, "deleted": deleted,
                       "files": size.get("count"), "bytes": size.get("bytes"),
                       "msg": f"{copied} yeni dosya"})
    job.log(f"Uzakta toplam: {size.get('count', '?')} dosya, {(size.get('bytes') or 0) // 1024 ** 2} MB")
    return last


def a_remote_sync(p):
    c = load_conf()
    if not c["enabled"]:
        raise HelperError("uzak yedek kapalı")
    return start_job("remote", "Uzak yedek eşitleme", lambda job: sync(job))


def a_remote_list(p):
    c = load_conf()
    if not c["enabled"]:
        return {"files": []}
    rc, out = rclone(c, "lsjson", target(c), "-R", "--files-only", "--include", "*.tar.gz", timeout=300)
    if rc:
        raise HelperError("uzak liste alınamadı: " + _err(out))
    try:
        items = json.loads(out[out.index("["):])
    except ValueError:
        items = []
    files = [{"path": it["Path"], "size": it.get("Size", 0), "time": it.get("ModTime", "")[:19]}
             for it in items if REMOTE_FILE_RE.fullmatch(it.get("Path", ""))]
    files.sort(key=lambda f: f["time"], reverse=True)
    return {"files": files[:500]}


def _fetch(job, c, path):
    site, name = path.split("/", 1)
    dest = BACKUP_DIR / site
    dest.mkdir(parents=True, exist_ok=True)
    os.chmod(BACKUP_DIR, 0o700)
    if (dest / name).exists():
        raise HelperError("bu yedek sunucuda zaten var")
    job.log(f"İndiriliyor: {path}")
    tgt = target(c)
    rc, out = rclone(c, "copyto", f"{tgt}/{path}", str(dest / name), timeout=6 * 3600)
    if rc:
        raise HelperError("indirme başarısız: " + _err(out))
    meta = name[:-len(".tar.gz")] + ".json"
    rclone(c, "copyto", f"{tgt}/{site}/{meta}", str(dest / meta), timeout=300)
    for f in (dest / name, dest / meta):
        if f.exists():
            os.chmod(f, 0o600)
    job.log("İndirildi. Sitenin Yedekler sekmesinden geri yükleyebilirsin." if site != "_panel"
            else "Panel yapılandırma yedeği indirildi: " + str(dest / name))
    return {"site": site, "name": name}


def a_remote_fetch(p):
    c = load_conf()
    path = str(p.get("path", ""))
    if not REMOTE_FILE_RE.fullmatch(path) or ".." in path:
        raise HelperError("geçersiz uzak dosya")
    site = path.split("/", 1)[0]
    return start_job("remote", f"Uzak yedeği indir: {path}", _fetch, c, path,
                     domain=None if site == "_panel" else site)


def a_remote_newkey(p):
    KEY.unlink(missing_ok=True)
    KEY.with_suffix(".pub").unlink(missing_ok=True)
    return {"pubkey": ensure_key()}


def a_remote_forget_host(p):
    KNOWN.unlink(missing_ok=True)
    return {"ok": True}


ACTIONS = {
    "remote_get": (a_remote_get, "free"),
    "remote_save": (a_remote_save, "lock"),
    "remote_test": (a_remote_test, "free"),
    "remote_sync": (a_remote_sync, "free"),
    "remote_list": (a_remote_list, "free"),
    "remote_fetch": (a_remote_fetch, "free"),
    "remote_newkey": (a_remote_newkey, "lock"),
    "remote_forget_host": (a_remote_forget_host, "lock"),
}
