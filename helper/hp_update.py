"""Panel sürüm kontrolü ve panelden güncelleme.

Kaynak depo (varsayılan /opt/hostpanel-src, hostpanel.conf'ta SRC_DIR) git ile GitHub'dan çekilir.
Güncelleme helper'ı da yeniden başlattığı için update.sh, systemd-run ile helper'dan bağımsız
geçici bir birimde (hostpanel-update) çalıştırılır; çıktısı /var/log/hostpanel-update.log'a yazılır.
"""
import json
import os
import pwd
import re
import time
from pathlib import Path

from hp_core import CONF, STATE_ROOT, HelperError, atomic, run

CONF_DIR = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT)))

SRC = Path(CONF.get("SRC_DIR", "/opt/hostpanel-src"))
LIVE_CORE = Path("/opt/hostpanel/app/core.py")
LOG = Path(os.environ.get("HP_UPDATE_LOG", "/var/log/hostpanel-update.log"))
UNIT = os.environ.get("HP_UPDATE_UNIT", "hostpanel-update")
STATE = CONF_DIR / "update.json"
CHECK_EVERY = 6 * 3600
VER_RE = re.compile(r'^VERSION\s*=\s*"([0-9][0-9A-Za-z.+-]*)"', re.M)


def _git(*args, timeout=60):
    st = os.stat(SRC)
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    cmd = ["git", "-c", f"safe.directory={SRC}", "-C", str(SRC), *args]
    if st.st_uid != 0:
        # Depo bir kullanıcıya aitse git'i o kullanıcıyla çalıştır (root'a ait nesne dosyaları oluşmasın)
        pw = pwd.getpwuid(st.st_uid)
        # helper ProtectHome=yes ile çalışır: ev dizini okunamaz, git uyarı basar. Var olmayan bir
        # dizin göster (uyarısız), kullanıcı ayarları zaten gerekmiyor.
        env.update(HOME="/nonexistent", XDG_CONFIG_HOME="/nonexistent")
        cmd = ["runuser", "-u", pw.pw_name, "--"] + cmd
    return run(cmd, timeout=timeout, env=env)


def _git_ok(*args, timeout=60):
    rc, out = _git(*args, timeout=timeout)
    if rc:
        raise HelperError(f"git {args[0]}: {out[-300:]}")
    return out.strip()


def live_version():
    try:
        m = VER_RE.search(LIVE_CORE.read_text())
        return m.group(1) if m else "?"
    except OSError:
        return "?"


def _clean_url(u):
    return re.sub(r"//[^/@]+@", "//", u or "")


def _load():
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def check(force=False):
    """Uzak depoyu kontrol eder (önbellek: 6 saat). Ağ hatasında son bilinen durumu döndürür."""
    data = _load()
    if not force and data.get("checked", 0) > time.time() - CHECK_EVERY and "behind" in data:
        data["version"] = live_version()
        return data
    data = {"supported": (SRC / ".git").is_dir(), "src": str(SRC), "version": live_version(),
            "checked": int(time.time()), "error": ""}
    if not data["supported"]:
        data["error"] = f"{SRC} bir git deposu değil; panelden güncelleme kullanılamaz."
        atomic(STATE, json.dumps(data), 0o600)
        return data
    try:
        branch = _git_ok("rev-parse", "--abbrev-ref", "HEAD")
        rc, url = _git("remote", "get-url", "origin")
        if rc:
            raise HelperError("origin uzak deposu tanımlı değil")
        data.update(branch=branch, remote=_clean_url(url.strip()))
        rc, out = _git("fetch", "-q", "origin", branch, timeout=120)
        if rc:
            data["error"] = "GitHub'a ulaşılamadı: " + out[-200:]
        ref = f"origin/{branch}"
        data["head"] = _git_ok("rev-parse", "--short", "HEAD")
        data["remote_head"] = _git_ok("rev-parse", "--short", ref)
        data["behind"] = int(_git_ok("rev-list", "--count", f"HEAD..{ref}"))
        data["ahead"] = int(_git_ok("rev-list", "--count", f"{ref}..HEAD"))
        log = _git_ok("log", "--format=%h%x09%ct%x09%s", f"HEAD..{ref}", "-n", "40")
        data["commits"] = [dict(zip(("hash", "time", "subject"), ln.split("\t", 2)))
                           for ln in log.splitlines() if ln.count("\t") >= 2]
        rc, core = _git("show", f"{ref}:app/core.py")
        m = VER_RE.search(core) if rc == 0 else None
        data["remote_version"] = m.group(1) if m else ""
        rc, core = _git("show", "HEAD:app/core.py")
        m = VER_RE.search(core) if rc == 0 else None
        data["src_version"] = m.group(1) if m else ""
        rc, dirty = _git("status", "--porcelain", "--untracked-files=no")
        data["dirty"] = bool(dirty.strip()) if rc == 0 else False
    except HelperError as e:
        data["error"] = str(e)
    # kaynak depo güncel olsa da (ör. değişiklik bu sunucuda yapılıp gönderildiyse) çalışan sürüm eskiyse yayın gerekir
    data["pending"] = bool(data.get("src_version")) and data["src_version"] != data["version"]
    data["available"] = (bool(data.get("behind")) or data["pending"]) and not data.get("dirty")
    atomic(STATE, json.dumps(data), 0o600)
    return data


def cached():
    """Ağa çıkmadan son kontrol sonucu (genel bakış için)."""
    data = _load()
    data["version"] = live_version()
    return data


def running():
    rc, _ = run(["systemctl", "is-active", "--quiet", UNIT])
    return rc == 0


def a_update_status(p):
    data = check(force=bool(p.get("force")))
    data["running"] = running()
    return data


def a_update_cached(p):
    return cached()


def a_update_apply(p):
    if running():
        raise HelperError("güncelleme zaten çalışıyor")
    data = check(force=True)
    if not data.get("supported"):
        raise HelperError(data.get("error") or "güncelleme desteklenmiyor")
    if data.get("dirty"):
        raise HelperError("kaynak depoda kaydedilmemiş değişiklikler var; güncelleme durduruldu")
    if not data.get("behind") and not data.get("pending") and not p.get("redeploy"):
        raise HelperError("zaten güncel")
    script = SRC / "update.sh"
    if not script.is_file():
        raise HelperError("update.sh bulunamadı")
    LOG.parent.mkdir(parents=True, exist_ok=True)
    atomic(LOG, f"== {time.strftime('%d.%m.%Y %H:%M:%S')} güncelleme başladı ({data.get('version')} -> "
                f"{data.get('remote_version') or data.get('remote_head')})\n", 0o600)
    inner = f'bash "{script}" >> "{LOG}" 2>&1; echo "EXIT=$?" >> "{LOG}"'
    rc, out = run(["systemd-run", f"--unit={UNIT}", "--collect", "--quiet",
                   "--description=Hostpanel guncellemesi", "/bin/bash", "-c", inner])
    if rc:
        raise HelperError(f"güncelleme başlatılamadı: {out[-300:]}")
    return {"started": True}


def a_update_log(p):
    try:
        lines = LOG.read_text(errors="replace").splitlines()[-300:]
    except OSError:
        lines = []
    ex = None
    for ln in reversed(lines):
        if ln.startswith("EXIT="):
            ex = int(ln[5:]) if ln[5:].isdigit() else 1
            break
    is_running = running()
    if ex is not None and not is_running:
        # bitti: bir sonraki görüntülemede yeni sürüm bilgisini tazele
        try:
            STATE.unlink()
        except OSError:
            pass
    clean = [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in lines]
    return {"running": is_running, "exit": ex, "log": clean, "version": live_version()}


ACTIONS = {
    "update_status": (a_update_status, "free"),
    "update_cached": (a_update_cached, "free"),
    "update_apply": (a_update_apply, "free"),
    "update_log": (a_update_log, "free"),
}
