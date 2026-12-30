"""Sunucu durumu, servisler, PHP sürümleri, sistem güncellemeleri, fail2ban, güvenlik duvarı."""
import json
import os
import platform
import re
import socket
import time
from pathlib import Path

from hp_core import (
    APT_ENV, GLOBAL_DIR, HelperError, all_states, apt_update, atomic, check_php, installed_php, must, run, start_job,
)
from hp_sites import INI_RULES, check_ini, fpm_reload, site_unit

SERVICES = ["nginx", "mariadb", "php8.1-fpm", "php8.2-fpm", "php8.3-fpm", "php8.4-fpm",
            "docker", "hostpanel", "hostpanel-helper", "fail2ban", "ssh", "cron", "smbd",
            "ufw", "unattended-upgrades", "postfix", "dovecot", "rspamd", "hostpanel-mailpolicy", "hostpanel-webmail",
            "hostpanel-mailimport", "hostpanel-ftp"]
# Kendi e-posta sistemimizin parçaları: birim dosyaları her sunucuya kurulur ama yalnızca o sistem seçilince etkinleşir
OWN_MAIL = {"postfix", "dovecot", "rspamd", "hostpanel-mailpolicy", "hostpanel-webmail", "hostpanel-mailimport"}
# panelden yönetilebilen servisler ve izin verilen işlemler
MANAGEABLE = {
    "nginx": {"reload", "restart"},
    "mariadb": {"restart"},
    "php8.1-fpm": {"reload", "restart"}, "php8.2-fpm": {"reload", "restart"},
    "php8.3-fpm": {"reload", "restart"}, "php8.4-fpm": {"reload", "restart"},
    "fail2ban": {"restart", "start"}, "hostpanel-ftp": {"restart"},
    "cron": {"restart"},
    "smbd": {"restart", "stop", "start"},
    "postfix": {"reload", "restart"}, "dovecot": {"reload", "restart"}, "rspamd": {"restart"},
    "hostpanel-mailpolicy": {"restart"}, "hostpanel-webmail": {"restart"}, "hostpanel-mailimport": {"restart"},
}


def _cpu_times():
    with open("/proc/stat") as f:
        parts = [int(x) for x in f.readline().split()[1:]]
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
    return idle, sum(parts)


def _meminfo():
    m = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            m[k] = int(v.split()[0]) * 1024
    return m


def ballooned(vmstat=None):
    """VMware ana makinesinin bu sunucudan geri aldığı bellek (bayt). Linux bunu 'kullanılıyor' sayar ama hiçbir programa
    ait değildir. KVM/virtio'da geri alınan bellek zaten MemTotal'dan düştüğü için burada sayılmaz."""
    if vmstat is None:
        if not Path("/sys/module/vmw_balloon").exists():
            return 0
        vmstat = Path("/proc/vmstat").read_text()
    n = {k: int(v) for k, v in re.findall(r"^(balloon_(?:in|de)flate) (\d+)$", vmstat, re.M)}
    return max(0, n.get("balloon_inflate", 0) - n.get("balloon_deflate", 0)) * os.sysconf("SC_PAGE_SIZE")


def balloon_high(total, taken):
    return bool(total) and taken * 4 >= total   # dörtte biri: küçük oynamalar uyarı üretmez


def _service_states():
    rc, out = run(["systemctl", "is-active"] + SERVICES)
    states = out.splitlines()
    res = []
    for i, s in enumerate(SERVICES):
        st = states[i] if i < len(states) else "unknown"
        if st == "inactive" and s == "ssh":
            # Ubuntu 22.10+ ssh'yi socket ile başlatır: bağlantı gelene kadar ssh.service durur ama erişim açıktır
            rc2, out2 = run(["systemctl", "is-active", "ssh.socket"])
            if out2.strip() == "active":
                st = "active"
        if st == "inactive" and (not _unit_exists(s) or s in OWN_MAIL and not _enabled(s)):
            continue   # kurulu değil ya da mailcow kullanıldığı için bilerek kapalı: arıza değildir
        res.append({"name": s, "state": st, "actions": sorted(MANAGEABLE.get(s, []))})
    res += [{"name": n, "state": st, "actions": ["restart"]} for n, st in stopped_site_units()]
    return res


def stopped_site_units():
    """Çalışmayan site PHP servisleri: [(ad, durum)]. Çalışanlar listeyi doldurmasın diye gösterilmez."""
    units = [site_unit(s["php"], s["user"]) for s in all_states()]
    if not units:
        return []
    rc, out = run(["systemctl", "is-active"] + units)
    return [(n.removesuffix(".service"), st) for n, st in zip(units, out.splitlines())
            if st not in ("active", "reloading", "activating")]


def _enabled(name):
    rc, _ = run(["systemctl", "is-enabled", "--quiet", name])
    return rc == 0


def _unit_exists(name):
    rc, out = run(["systemctl", "list-unit-files", f"{name}.service", "--no-legend"])
    return bool(out.strip())


_UPD = {"ts": 0, "data": None}


def updates_info(force=False):
    if not force and _UPD["data"] and time.time() - _UPD["ts"] < 1800:
        return _UPD["data"]
    rc, out = run(["apt-get", "-s", "-o", "Debug::NoLocking=1", "upgrade"], timeout=120,
                  env=APT_ENV)
    pkgs = []
    for line in out.splitlines():
        if line.startswith("Inst "):
            parts = line.split()
            pkgs.append({"name": parts[1],
                         "security": "security" in line.lower()})
    data = {"count": len(pkgs), "security": sum(1 for p in pkgs if p["security"]),
            "packages": pkgs[:300], "reboot": Path("/var/run/reboot-required").exists()}
    _UPD.update(ts=time.time(), data=data)
    return data


def _docker_summary():
    rc, out = run(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}"],
                  timeout=20)
    if rc:
        return None
    rows = []
    for line in out.splitlines():
        n, state, status = (line.split("\t") + ["", ""])[:3]
        rows.append({"name": n, "state": state, "status": status,
                     "healthy": "unhealthy" not in status})
    return rows


def a_sys_status(p):
    i1, t1 = _cpu_times()
    time.sleep(0.25)
    i2, t2 = _cpu_times()
    cpu = 0.0 if t2 == t1 else round(100.0 * (1 - (i2 - i1) / (t2 - t1)), 1)
    m = _meminfo()
    taken = ballooned()
    disk = os.statvfs("/")
    with open("/proc/uptime") as f:
        up = float(f.read().split()[0])
    os_name = ""
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("PRETTY_NAME="):
                os_name = line.split("=", 1)[1].strip('"')
    except OSError:
        pass
    containers = _docker_summary() if p.get("docker") else None
    return {
        "hostname": socket.gethostname(), "os": os_name, "kernel": platform.release(),
        "uptime": int(up), "load": os.getloadavg(), "cpus": os.cpu_count(), "cpu": cpu,
        "mem_total": m.get("MemTotal", 0), "mem_avail": m.get("MemAvailable", 0),
        "mem_host": taken, "mem_host_high": balloon_high(m.get("MemTotal", 0), taken),
        "swap_total": m.get("SwapTotal", 0), "swap_free": m.get("SwapFree", 0),
        "disk_total": disk.f_blocks * disk.f_frsize, "disk_free": disk.f_bavail * disk.f_frsize,
        "services": _service_states(),
        "updates": _UPD["data"],
        "containers": containers,
        "time": int(time.time()),
    }


def a_service_action(p):
    name, action = p.get("name"), p.get("action")
    if action == "restart" and any(name == site_unit(s["php"], s["user"]).removesuffix(".service") for s in all_states()):
        must(["systemctl", "restart", name], f"{name} {action} basarisiz", timeout=90)
        return {"name": name, "action": action}
    if name not in MANAGEABLE or action not in MANAGEABLE[name]:
        raise HelperError("bu servis icin izin verilmeyen islem")
    if name == "nginx":
        must(["nginx", "-t"], "nginx yapilandirmasi hatali, islem yapilmadi")
    if name.startswith("php") and name.endswith("-fpm"):
        must([f"php-fpm{name[3:6]}", "-t"], "php-fpm yapilandirmasi hatali, islem yapilmadi")
    must(["systemctl", action, name], f"{name} {action} basarisiz", timeout=90)
    return {"name": name, "action": action}


def a_updates_info(p):
    return updates_info(force=p.get("force") is True)


def a_updates_refresh(p):
    def job(j):
        j.log("apt-get update calisiyor...")
        rc, out = apt_update()
        j.log(out[-1500:])
        if rc:
            raise HelperError("apt update basarisiz")
        info = updates_info(force=True)
        j.log(f"{info['count']} guncelleme mevcut ({info['security']} guvenlik)")
        return info
    return start_job("apt", "Paket listesi yenileme", job)


def a_updates_install(p):
    def job(j):
        j.log("apt-get update...")
        rc, out = apt_update()
        if rc:
            raise HelperError("apt update basarisiz: " + out[-500:])
        j.log("apt-get upgrade (mevcut yapilandirmalar korunur)...")
        rc, out = run(["apt-get", "-y", "-o", "Dpkg::Options::=--force-confold",
                       "-o", "Dpkg::Options::=--force-confdef", "upgrade"],
                      timeout=3600, env=APT_ENV)
        j.log(out[-3000:])
        if rc:
            raise HelperError("apt upgrade basarisiz")
        rc, out = run(["nginx", "-t"])
        j.log("nginx -t: " + ("OK" if rc == 0 else out[-300:]))
        info = updates_info(force=True)
        if info["reboot"]:
            j.log("UYARI: cekirdek/sistem guncellemesi icin yeniden baslatma gerekiyor.")
        return info
    return start_job("apt", "Sistem güncellemesi", job)


# ---------------- PHP (sunucu geneli) ----------------

GLOBAL_RULES = dict(INI_RULES)
GLOBAL_RULES.update({
    "max_file_uploads": re.compile(r"\d{1,4}"),
    "expose_php": re.compile(r"On|Off"),
    "session.gc_maxlifetime": re.compile(r"\d{1,7}"),
    "opcache.enable": re.compile(r"[01]"),
    "session.upload_progress.enabled": re.compile(r"On|Off"),
    "opcache.memory_consumption": re.compile(r"\d{2,5}"),
})


def gload(v):
    try:
        return json.loads((GLOBAL_DIR / f"{v}.json").read_text())
    except FileNotFoundError:
        return {}


def php_pkgs(v):
    rc, out = run(["dpkg-query", "-W", "-f=${Package} ${db:Status-Abbrev}\n", f"php{v}-*"])
    pat = re.compile(rf"php{re.escape(v)}-[a-z0-9.+-]+")
    return [parts[0] for parts in (l.split() for l in out.splitlines())
            if len(parts) >= 2 and parts[1] == "ii" and pat.fullmatch(parts[0])]


def a_php_status(p):
    out = []
    for v in installed_php():
        rc, ver = run(["dpkg-query", "-W", "-f=${Version}", f"php{v}-fpm"])
        out.append({"version": v, "installed": ver if rc == 0 else "?", "ini": gload(v),
                    "modules": [x[len(f"php{v}-"):] for x in php_pkgs(v)]})
    return out


def a_php_check(p):
    def job(j):
        rc, o = apt_update(300)
        if rc:
            raise HelperError(f"apt update hatasi: {o[-400:]}")
        res = {}
        for v in installed_php():
            pk = php_pkgs(v)
            n = 0
            if pk:
                rc, o = run(["apt-get", "-s", "install", "--only-upgrade"] + pk, timeout=120,
                            env=APT_ENV)
                n = sum(1 for line in o.splitlines() if line.startswith("Inst "))
            res[v] = n
            j.log(f"PHP {v}: {n} guncelleme")
        return res
    return start_job("php", "PHP güncelleme denetimi", job)


def a_php_update(p):
    v = check_php(p.get("php"))

    def job(j):
        pk = php_pkgs(v)
        if not pk:
            raise HelperError("guncellenecek paket bulunamadi")
        j.log(f"{len(pk)} paket guncelleniyor...")
        rc, o = run(["apt-get", "install", "-y", "--only-upgrade",
                     "-o", "Dpkg::Options::=--force-confold"] + pk, timeout=900, env=APT_ENV)
        j.log(o[-2000:])
        if rc:
            raise HelperError("apt hatasi")
        must([f"php-fpm{v}", "-t"], "guncelleme sonrasi php-fpm yapilandirmasi hatali")
        fpm_reload(v)
        return {"updated": v}
    return start_job("php", f"PHP {v} güncellemesi", job)


PHP_MODULES = ["bcmath", "curl", "gd", "imagick", "intl", "mbstring", "mysql", "opcache",
               "redis", "soap", "sqlite3", "xml", "zip", "gmp", "imap", "ldap", "memcached",
               "pgsql", "apcu", "xdebug", "tidy", "xsl", "bz2", "readline"]


def a_php_module(p):
    v = check_php(p.get("php"))
    mod = p.get("module")
    action = p.get("action")
    if mod not in PHP_MODULES or action not in ("install", "remove"):
        raise HelperError("gecersiz modul/islem")

    def job(j):
        pkg = f"php{v}-{mod}"
        cmd = (["apt-get", "install", "-y", "--no-install-recommends", pkg] if action == "install"
               else ["apt-get", "remove", "-y", pkg])
        j.log(" ".join(cmd))
        rc, o = run(cmd, timeout=900, env=APT_ENV)
        j.log(o[-2000:])
        if rc:
            raise HelperError("apt hatasi")
        must([f"php-fpm{v}", "-t"], "php-fpm yapilandirmasi hatali")
        fpm_reload(v)
        return {"module": mod, "action": action}
    return start_job("php", f"PHP {v} modül: {mod} ({action})", job)


def a_php_ini_save(p):
    v = check_php(p.get("php"))
    new = check_ini(p.get("ini"), GLOBAL_RULES)
    ini = gload(v)
    for k, val in new.items():
        if val is None:
            ini.pop(k, None)
        else:
            ini[k] = val
    f = Path(f"/etc/php/{v}/fpm/conf.d/99-hostpanel.ini")
    old = f.read_text() if f.exists() else None
    atomic(f, "; hostpanel tarafindan yonetilir\n"
           + "".join(f"{k} = {val}\n" for k, val in sorted(ini.items())))
    rc, out = run([f"php-fpm{v}", "-t"])
    if rc:
        if old is None:
            f.unlink(missing_ok=True)
        else:
            atomic(f, old)
        raise HelperError(f"php-fpm hatasi: {out[-500:]}")
    atomic(GLOBAL_DIR / f"{v}.json", json.dumps(ini), 0o600)
    fpm_reload(v)
    return {"ini": ini}


# ---------------- güvenlik: fail2ban / ufw ----------------

IP_RE = re.compile(r"[0-9a-fA-F:.]{3,45}")


def _f2b_socket():
    """Engel listeleri doğrudan servisin soketinden: her bölüm için ayrı komut başlatmak bir saniyeyi aşıyordu.
    Kitaplık yoksa ya da yanıt beklenen biçimde değilse None döner, komut satırına düşülür."""
    try:
        from fail2ban.client.csocket import CSocket
        s = CSocket("/var/run/fail2ban/fail2ban.sock", timeout=5)
        try:
            jails = []
            for name in [x.strip() for x in dict(s.send(["status"])[1])["Jail list"].split(",") if x.strip()]:
                r = {k: dict(v) for k, v in s.send(["status", name])[1]}
                jails.append({"name": name, "banned": [str(x) for x in r["Actions"]["Banned IP list"]], "total": int(r["Actions"]["Total banned"]),
                              "failed": int(r["Filter"]["Currently failed"])})
            return jails
        finally:
            s.close()
    except Exception:  # noqa: BLE001 - kitaplığın sürümüne göre değişen hatalar
        return None


def a_security_status(p):
    out = {"fail2ban": None, "ufw": None}
    out["fail2ban"] = _f2b_socket()
    rc, o = run(["fail2ban-client", "status"]) if out["fail2ban"] is None else (1, "")
    if rc == 0:
        jails = []
        m = re.search(r"Jail list:\s*(.*)", o)
        for name in [x.strip() for x in (m.group(1) if m else "").split(",") if x.strip()]:
            rc2, o2 = run(["fail2ban-client", "status", name])
            banned = re.search(r"Banned IP list:\s*(.*)", o2)
            total = re.search(r"Total banned:\s*(\d+)", o2)
            failed = re.search(r"Currently failed:\s*(\d+)", o2)
            jails.append({"name": name,
                          "banned": (banned.group(1).split() if banned else []),
                          "total": int(total.group(1)) if total else 0,
                          "failed": int(failed.group(1)) if failed else 0})
        out["fail2ban"] = jails
    rc, o = run(["ufw", "status", "verbose"])
    if rc == 0:
        out["ufw"] = o
    return out


def a_fail2ban_unban(p):
    jail, ip = p.get("jail"), p.get("ip")
    if not isinstance(jail, str) or not re.fullmatch(r"[a-z0-9_-]{1,40}", jail) \
            or not isinstance(ip, str) or not IP_RE.fullmatch(ip):
        raise HelperError("gecersiz parametre")
    must(["fail2ban-client", "set", jail, "unbanip", ip], "ban kaldirilamadi")
    return {"unbanned": ip}


ACTIONS = {
    "sys_status": (a_sys_status, "free"),
    "service_action": (a_service_action, "lock"),
    "updates_info": (a_updates_info, "free"),
    "updates_refresh": (a_updates_refresh, "free"),
    "updates_install": (a_updates_install, "free"),
    "php_status": (a_php_status, "free"),
    "php_check": (a_php_check, "free"),
    "php_update": (a_php_update, "free"),
    "php_module": (a_php_module, "free"),
    "php_ini_save": (a_php_ini_save, "lock"),
    "security_status": (a_security_status, "free"),
    "fail2ban_unban": (a_fail2ban_unban, "free"),
}
