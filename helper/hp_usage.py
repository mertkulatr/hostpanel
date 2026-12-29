"""Görev yöneticisi: sunucunun ve her alan adının anlık CPU, bellek, ağ ve disk kullanımı, 7 günlük geçmişi ve sınır uyarıları.

Alan adı başına ölçüm kaynakları:
  CPU, bellek   sitenin kendi PHP servisinin cgroup sayaçları + site kullanıcısının oradaki olmayan süreçleri (cron, kabuk)
  veritabanı    MariaDB kullanıcı istatistikleri (userstat): sitenin veritabanı kullanıcılarının CPU süresi
  ağ            nginx'in yazdığı küçük trafik günlüğü (statik dosyalar dahil bayt ve istek sayısı)
  dış bağlantı  sitenin PHP'sinin kendi açtığı bağlantılar (systemd IPAccounting); ele geçirilmiş siteyi ele verir
Yüzdeler Windows'taki gibi bütün sunucuya göredir: 4 çekirdekten birini dolduran site %25 görünür.
"""
import json
import os
import pwd
import re
import shutil
import sqlite3
import threading
import time
import traceback
from pathlib import Path

from hp_core import (
    CONFIG_LOCK, NGX_AVAIL, STATE_ROOT, WEB_ROOT, HelperError, all_states, atomic, check_int, run,
)

TAG = os.environ.get("HP_USAGE_TAG", "")   # yalnızca testler: ayrı trafik günlüğü, yalnızca hpkul* siteleri
if TAG and not re.fullmatch(r"[a-z]{1,20}", TAG):
    raise SystemExit("HP_USAGE_TAG gecersiz")
_S = f"-{TAG}" if TAG else ""
CONF_DIR = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT)))
LIMITS_FILE, DB_FILE = CONF_DIR / "usage_limits.json", CONF_DIR / "usage.db"
LOG_DIR = Path(f"/var/log/hostpanel-trafik{_S}")
LOG = LOG_DIR / "trafik.log"
FMT = "hp_trafik" + _S.replace("-", "_")
NGX_CONF = Path(f"/etc/nginx/conf.d/hostpanel-trafik{_S}.conf")
NGX_TEXT = f"# Hostpanel gorev yoneticisi - helper/hp_usage.py uretir\nlog_format {FMT} '$server_name $request_length $bytes_sent';\n"
CG = Path("/sys/fs/cgroup")
STEP = int(os.environ.get("HP_USAGE_STEP", "300"))
KEEP = 7 * 86400
LOG_MAX = 32 * 1024 * 1024
NCPU = os.cpu_count() or 1
TICK = os.sysconf("SC_CLK_TCK")
PAGE = os.sysconf("SC_PAGE_SIZE")
SITE_UNIT_RE = re.compile(r"hostpanel-php[\d.]+@(.+)\.service")
DEFAULTS = {"cpu": 50, "mem": 30, "mbit": 50, "minutes": 15, "server_cpu": 90, "server_mem": 90}
KINDS = {"cpu": ("CPU", "%"), "mem": ("bellek", "%"), "mbit": ("ağ trafiği", " Mbit/s")}
SERVICES = {"mariadb": "MariaDB (veritabanı)", "nginx": "nginx (web sunucusu)", "hostpanel": "Hostpanel", "hostpanel-helper": "Hostpanel yardımcı servisi",
            "hostpanel-webmail": "Webmail", "hostpanel-mailimport": "E-posta aktarımı", "hostpanel-mailpolicy": "E-posta denetimi", "rspamd": "Rspamd (spam süzgeci)",
            "dovecot": "Dovecot (posta kutuları)", "postfix@-": "Postfix (e-posta gönderimi)", "fail2ban": "fail2ban", "redis-server": "Redis", "docker": "Docker",
            "systemd-journald": "Sistem günlüğü", "ssh": "SSH", "hostpanel-ftp": "FTP", "cron": "Zamanlanmış görevler"}
_TRAFFIC, _POS = {}, [None, 0]     # {ad: [gelen, giden, istek]}, [inode, konum]
_TLOCK, _LIVE_LOCK, _DB_LOCK = threading.Lock(), threading.Lock(), threading.Lock()
_LIVE = {"cur": None, "out": None}
_ACCT, _DISK = set(), {"t": 0, "d": {}}
_USERSTAT = [0]


# ---------------- nginx trafik günlüğü ----------------

def for_site(d):
    return not TAG or d.startswith("hpkul")


def site_line(d, indent="    "):
    return [f"{indent}access_log {LOG} {FMT} buffer=16k flush=2s;"] if for_site(d) and NGX_CONF.exists() else []


def setup():
    """Trafik günlüğünü açar; hazır sitelere satırı bir kez ekler. nginx -t geçmezse hepsi geri alınır."""
    import hp_sites
    LOG_DIR.mkdir(mode=0o750, exist_ok=True)
    shutil.chown(LOG_DIR, "root", "www-data")
    os.chmod(LOG_DIR, 0o750)
    with CONFIG_LOCK:
        old = {}
        if not NGX_CONF.exists() or NGX_CONF.read_text() != NGX_TEXT:
            old[NGX_CONF] = NGX_CONF.read_text() if NGX_CONF.exists() else None
            atomic(NGX_CONF, NGX_TEXT, 0o644)
        for st in all_states():
            f = NGX_AVAIL / st["domain"]
            if f.is_file() and for_site(st["domain"]) and str(LOG) not in f.read_text():
                old[f] = f.read_text()
                atomic(f, hp_sites.render_site(st))

        def restore():
            for f, text in old.items():
                if text is None:
                    f.unlink(missing_ok=True)
                else:
                    atomic(f, text)
        if old:
            hp_sites.nginx_test_reload(restore)
        return len(old)


def _traffic():
    """Günlüğün yeni satırlarını toplar. Dosya büyüyünce boşaltılır (nginx sona ekleyerek yazdığı için güvenli)."""
    with _TLOCK:
        try:
            with open(LOG, "rb+") as f:
                st = os.fstat(f.fileno())
                if _POS[0] is None:
                    _POS[:] = [st.st_ino, st.st_size]     # yeni açılış: eski satırlar hıza karışmasın
                if _POS[0] != st.st_ino or st.st_size < _POS[1]:
                    _POS[:] = [st.st_ino, 0]
                f.seek(_POS[1])
                for line in f:
                    if not line.endswith(b"\n"):
                        break
                    _POS[1] += len(line)
                    p = line.split()
                    if len(p) == 3 and p[1].isdigit() and p[2].isdigit():
                        t = _TRAFFIC.setdefault(p[0].decode("ascii", "replace"), [0, 0, 0])
                        t[0] += int(p[1])
                        t[1] += int(p[2])
                        t[2] += 1
                if _POS[1] > LOG_MAX:
                    f.truncate(0)
                    _POS[1] = 0
        except FileNotFoundError:
            _POS[:] = [0, 0]
        return {k: list(v) for k, v in _TRAFFIC.items()}


# ---------------- sayaçlar ----------------

def _kv(path, sep=None):
    out = {}
    try:
        for line in Path(path).read_text().splitlines():
            p = line.split(sep)
            if len(p) >= 2:
                out[p[0]] = p[1]
    except OSError:
        pass
    return out


def _units(base=None, depth=0):
    """system.slice altındaki servisler ve kapsayıcılar: {ad: yol}"""
    out = {}
    try:
        with os.scandir(base or CG / "system.slice") as it:
            for e in it:
                if e.name.endswith((".service", ".scope")):
                    out[e.name] = e.path
                elif e.name.endswith(".slice") and depth < 3:
                    out.update(_units(e.path, depth + 1))
    except OSError:
        pass
    return out


def _cgroup(path):
    m = _kv(f"{path}/memory.stat")
    io = 0
    try:
        for line in Path(path, "io.stat").read_text().splitlines():
            v = dict(x.split("=") for x in line.split()[1:] if "=" in x)
            io = max(io, int(v.get("rbytes", 0)) + int(v.get("wbytes", 0)))   # aynı iş hem LVM'de hem diskte sayılır
    except (OSError, ValueError):
        pass
    return {"cpu": int(_kv(f"{path}/cpu.stat").get("usage_usec", 0)) / 1e6, "mem": int(m.get("anon", 0)) + int(m.get("shmem", 0)), "io": io}


def _processes():
    out = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            uid = os.stat(f"/proc/{pid}").st_uid
            with open(f"/proc/{pid}/stat") as f:
                s = f.read()
            with open(f"/proc/{pid}/cgroup") as f:
                unit = f.read().strip().rsplit("/", 1)[-1]
        except (OSError, ProcessLookupError):
            continue
        name = s[s.index("(") + 1:s.rindex(")")]
        v = s[s.rindex(")") + 2:].split()
        rss = int(v[21]) * PAGE
        if rss:     # çekirdek iş parçacıkları listelenmez
            out[int(pid), int(v[19])] = {"name": name, "uid": uid, "cpu": (int(v[11]) + int(v[12])) / TICK, "mem": rss, "unit": unit}
    return out


def _outbound(units):
    """Site servislerinin kendi açtığı bağlantıların baytı. Sayaç yalnızca açık olan servislerde tutulur; ilk görülende açılır."""
    out = {}
    if not units:
        return out
    for u in units:
        if u not in _ACCT:
            run(["systemctl", "set-property", "--runtime", u, "IPAccounting=yes"], timeout=20)
            _ACCT.add(u)
    _ACCT.intersection_update(units)
    rc, text = run(["systemctl", "show", "-p", "Id,IPIngressBytes,IPEgressBytes", *units], timeout=20)
    for part in text.split("\n\n") if not rc else []:
        v = dict(x.split("=", 1) for x in part.splitlines() if "=" in x)
        n = [int(v[k]) if v.get(k, "").isdigit() and len(v[k]) < 20 else 0 for k in ("IPIngressBytes", "IPEgressBytes")]
        out[v.get("Id")] = sum(n)
    return out


def _db_cpu():
    import hp_db
    try:
        if time.time() - _USERSTAT[0] > 300:     # MariaDB yeniden başlarsa ayar düşer
            hp_db.sql("SET GLOBAL userstat=1", timeout=5)
            _USERSTAT[0] = time.time()
        return {u: float(c) for u, c in hp_db.sql("SELECT USER, CPU_TIME FROM information_schema.USER_STATISTICS", timeout=5)}
    except (HelperError, ValueError, OSError):
        return {}


def _system():
    with open("/proc/stat") as f:
        cores = [[int(x) for x in line.split()[1:]] for line in f if line.startswith("cpu")]
    net = {}
    with open("/proc/net/dev") as f:
        for line in f.readlines()[2:]:
            name, data = line.split(":", 1)
            name = name.strip()
            if name != "lo" and not name.startswith(("docker", "br-", "veth", "lxdbr", "virbr")):
                v = data.split()
                net[name] = [int(v[0]), int(v[8])]
    disk = [0, 0, 0]
    with open("/proc/diskstats") as f:
        for line in f:
            v = line.split()
            if re.fullmatch(r"(sd|vd|xvd|hd)[a-z]+|nvme\d+n\d+", v[2]):
                disk = [disk[0] + int(v[5]) * 512, disk[1] + int(v[9]) * 512, max(disk[2], int(v[12]))]
    return {"cores": [(sum(c[:8]) - c[3] - c[4], sum(c[:8]), c[7]) for c in cores], "net": net, "disk": disk}


def counters():
    units = _units()
    sites = {}
    for st in all_states():
        sites[st["user"]] = {"domain": st["domain"], "names": [st["domain"], f"www.{st['domain']}"] + [a["name"] for a in st.get("aliases", [])],
                             "dbs": [x.get("user") or x["name"] for x in st.get("dbs", []) if isinstance(x, dict)]}
    c = {"t": time.time(), "sites": sites, "units": {}, "site_units": {}, "sys": _system(), "proc": _processes(), "traffic": _traffic(), "db": _db_cpu()}
    for name, path in units.items():
        m = SITE_UNIT_RE.fullmatch(name.replace("\\x2d", "-"))
        g = _cgroup(path)
        if m and m[1] in sites:
            c["site_units"].setdefault(m[1], {})[name] = g
        else:
            c["units"][name] = g
    if (CG / "user.slice").is_dir():
        c["units"]["user.slice"] = _cgroup(CG / "user.slice")
    c["out"] = _outbound([u for x in c["site_units"].values() for u in x])
    uids = {}
    for u in sites:
        try:
            uids[pwd.getpwnam(u).pw_uid] = u
        except KeyError:
            pass
    c["uids"] = uids
    return c


def _d(cur, prev, key, field=None):
    """Sayaç farkı; yeniden başlayan servisin sıfırlanan sayacı eksi hız üretmez."""
    if key not in cur:
        return 0
    a, b = (cur[key], prev.get(key)) if field is None else (cur[key][field], (prev.get(key) or {}).get(field))
    if b is None:
        return 0
    return a - b if a >= b else a


def rates(prev, cur):
    from hp_system import _meminfo, ballooned, balloon_high
    dt = max(0.2, cur["t"] - prev["t"])
    pct = lambda sec: round(100.0 * sec / dt / NCPU, 1)  # noqa: E731
    mi = _meminfo()
    total = mi.get("MemTotal", 0)
    sites = []
    for u, st in cur["sites"].items():
        cu, pu = cur["site_units"].get(u, {}), prev["site_units"].get(u, {})
        cpu = sum(_d(cu, pu, n, "cpu") for n in cu)
        mem, io, nproc = sum(x["mem"] for x in cu.values()), sum(_d(cu, pu, n, "io") for n in cu), 0
        for k, p in cur["proc"].items():
            if cur["uids"].get(p["uid"]) == u:
                nproc += 1
                if p["unit"] not in cu:
                    old = prev["proc"].get(k)
                    cpu += p["cpu"] - old["cpu"] if old else 0
                    mem += p["mem"]
        tr = [sum(_diff(cur, prev, n, i) for n in st["names"]) for i in range(3)]
        db = sum(_d(cur["db"], prev["db"], n) for n in set(st["dbs"])) if prev["db"] else 0
        sites.append({"d": st["domain"], "cpu": min(100.0, pct(cpu)), "db": min(100.0, pct(db)), "mem": mem, "mem_pct": round(100.0 * mem / total, 1) if total else 0,
                      "rx": int(tr[0] / dt), "tx": int(tr[1] / dt), "req": round(tr[2] / dt, 2), "out": int(sum(_d(cur["out"], prev["out"], n) for n in cu) / dt),
                      "io": int(io / dt), "procs": nproc, "disk": _DISK["d"].get(st["domain"])})
    services, docker = [], {"cpu": 0, "mem": 0, "io": 0, "n": 0}
    for n, g in cur["units"].items():
        row = {"cpu": _d(cur["units"], prev["units"], n, "cpu"), "mem": g["mem"], "io": _d(cur["units"], prev["units"], n, "io")}
        if n.startswith("docker-") and n.endswith(".scope"):
            docker = {k: docker[k] + row.get(k, 1) for k in docker}
            continue
        base = n.removesuffix(".service")
        php = re.fullmatch(r"php([\d.]+)-fpm", base)
        label = "Oturumlar (SSH ve yönetim)" if n == "user.slice" else f"PHP {php[1]} (ana servis)" if php else SERVICES.get(base, base.replace("\\x2d", "-"))
        services.append({"n": label, "cpu": pct(row["cpu"]), "mem": g["mem"], "io": int(row["io"] / dt)})
    if docker["n"]:
        services.append({"n": f"Docker konteynerleri ({docker['n']})", "cpu": pct(docker["cpu"]), "mem": docker["mem"], "io": int(docker["io"] / dt)})
    procs = []
    names = {}
    for k, p in cur["proc"].items():
        old = prev["proc"].get(k)
        if p["uid"] not in names:
            try:
                names[p["uid"]] = pwd.getpwuid(p["uid"]).pw_name
            except KeyError:
                names[p["uid"]] = str(p["uid"])
        site = cur["uids"].get(p["uid"])
        procs.append({"pid": k[0], "n": p["name"], "u": cur["sites"][site]["domain"] if site else names[p["uid"]], "site": bool(site),
                      "cpu": pct(p["cpu"] - old["cpu"]) if old else 0.0, "mem": p["mem"]})
    top = {p["pid"]: p for key in ("cpu", "mem") for p in sorted(procs, key=lambda x: x[key], reverse=True)[:25]}
    a, b = cur["sys"], prev["sys"]
    share = lambda x, y, i: round(max(0.0, min(100.0, 100.0 * (x[i] - y[i]) / (x[1] - y[1]))), 1) if x[1] > y[1] else 0.0  # noqa: E731
    fs = os.statvfs("/")
    taken = ballooned()
    return {
        "t": int(cur["t"]), "ncpu": NCPU, "cpu": share(a["cores"][0], b["cores"][0], 0), "steal": share(a["cores"][0], b["cores"][0], 2),
        "cores": [share(x, y, 0) for x, y in zip(a["cores"][1:], b["cores"][1:])], "load": [round(x, 2) for x in os.getloadavg()],
        "mem": {"total": total, "avail": mi.get("MemAvailable", 0), "cached": mi.get("Cached", 0) + mi.get("Buffers", 0) + mi.get("SReclaimable", 0),
                "host": taken, "host_high": balloon_high(total, taken), "swap_total": mi.get("SwapTotal", 0), "swap_used": mi.get("SwapTotal", 0) - mi.get("SwapFree", 0)},
        "net": {"rx": int(sum(_step(a["net"], b["net"], n, 0) for n in a["net"]) / dt),
                "tx": int(sum(_step(a["net"], b["net"], n, 1) for n in a["net"]) / dt)},
        "disk": {"read": int(max(0, a["disk"][0] - b["disk"][0]) / dt), "write": int(max(0, a["disk"][1] - b["disk"][1]) / dt),
                 "busy": round(min(100.0, max(0, a["disk"][2] - b["disk"][2]) / dt / 10), 1), "total": fs.f_blocks * fs.f_frsize, "free": fs.f_bavail * fs.f_frsize},
        "sites": sites, "services": sorted(services, key=lambda x: (-x["cpu"], -x["mem"]))[:40], "procs": list(top.values()), "nproc": len(procs),
    }


def _step(cur, prev, n, i):
    return max(0, cur[n][i] - prev[n][i]) if n in prev else 0


def _diff(cur, prev, n, i):
    a = cur["traffic"].get(n)
    return max(0, a[i] - prev["traffic"].get(n, (0, 0, 0))[i]) if a else 0


# ---------------- geçmiş ----------------

def _db():
    new = not DB_FILE.exists()
    c = sqlite3.connect(DB_FILE, timeout=20)
    if new:
        os.chmod(DB_FILE, 0o600)
    c.execute("CREATE TABLE IF NOT EXISTS usage(t INTEGER, d TEXT, cpu REAL, mem REAL, membytes INTEGER, rx INTEGER, tx INTEGER, out INTEGER, req INTEGER, sec INTEGER)")
    c.execute("CREATE INDEX IF NOT EXISTS usage_t ON usage(t)")
    c.execute("CREATE INDEX IF NOT EXISTS usage_d ON usage(d,t)")
    c.execute("CREATE TABLE IF NOT EXISTS event(id INTEGER PRIMARY KEY, start INTEGER, last INTEGER, end INTEGER, d TEXT, kind TEXT, value REAL, lim REAL)")
    return c


def limits():
    try:
        c = json.loads(LIMITS_FILE.read_text())
    except (OSError, ValueError):
        c = {}
    return {k: c.get(k, v) for k, v in DEFAULTS.items()}


def store(r, sec):
    """5 dakikalık ortalamaları yazar. Bayt ve istekler toplam olarak saklanır. d='' sunucunun tamamıdır."""
    t = r["t"]
    rows = [(t, s["d"], s["cpu"] + s["db"], s["mem_pct"], s["mem"], int(s["rx"] * sec), int(s["tx"] * sec), int(s["out"] * sec), round(s["req"] * sec), int(sec)) for s in r["sites"]]
    used = r["mem"]["total"] - r["mem"]["avail"]
    rows.append((t, "", r["cpu"], round(100.0 * used / (r["mem"]["total"] or 1), 1), used, int(r["net"]["rx"] * sec), int(r["net"]["tx"] * sec), 0, 0, int(sec)))
    with _DB_LOCK:
        c = _db()
        try:
            with c:
                c.executemany("INSERT INTO usage VALUES(?,?,?,?,?,?,?,?,?,?)", rows)
                c.execute("DELETE FROM usage WHERE t<?", (t - KEEP,))
                c.execute("DELETE FROM event WHERE last<?", (t - 30 * 86400,))
        finally:
            c.close()


def over(now, lim, domains):
    """Sınırı `minutes` boyunca her ölçümde aşanlar: {(alan adı, tür): (ortalama, sınır)}. Anlık sıçrama uyarı üretmez."""
    need_n = max(1, round(lim["minutes"] * 60 / STEP))
    with _DB_LOCK:
        c = _db()
        try:
            rows = c.execute("SELECT d,cpu,mem,8.0*(rx+tx+out)/1e6/max(sec,1) FROM usage WHERE t>? ORDER BY t DESC", (now - need_n * STEP - STEP // 2,)).fetchall()
        finally:
            c.close()
    by = {}
    for d, *v in rows:
        by.setdefault(d, []).append(v)
    out = {}
    for d, vals in by.items():
        if d and d not in domains:
            continue
        for i, (kind, limit) in enumerate((("cpu", lim["cpu" if d else "server_cpu"]), ("mem", lim["mem" if d else "server_mem"]), ("mbit", lim["mbit"] if d else 0))):
            v = [x[i] for x in vals[:need_n]]
            if limit and len(v) >= need_n and min(v) >= limit:
                out[d, kind] = (round(sum(v) / len(v), 1), limit)
    return out


def _text(d, kind, value, limit, minutes):
    label, unit = KINDS[kind]
    val = f"%{value:g}" if unit == "%" else f"{value:g}{unit}"
    lim = f"%{limit:g}" if unit == "%" else f"{limit:g}{unit}"
    return f"{d or 'Sunucu'}: {label} {minutes} dakikadır yüksek ({val})", lim


def watch(now, domains):
    """Aşımları olay olarak kaydeder, biteni kapatır, e-posta gönderir (aynı sorun için günde bir)."""
    import hp_notify
    lim = limits()
    cur = over(now, lim, domains)
    with _DB_LOCK:
        c = _db()
        try:
            with c:
                opened = {(d, k): i for i, d, k in c.execute("SELECT id,d,kind FROM event WHERE end IS NULL")}
                for key, i in opened.items():
                    if key not in cur:
                        c.execute("UPDATE event SET end=? WHERE id=?", (now, i))
                for (d, k), (v, x) in cur.items():
                    if (d, k) in opened:
                        c.execute("UPDATE event SET last=?, value=max(value,?) WHERE id=?", (now, v, opened[d, k]))
                    else:
                        c.execute("INSERT INTO event(start,last,end,d,kind,value,lim) VALUES(?,?,NULL,?,?,?,?)", (now - lim["minutes"] * 60, now, d, k, v, x))
        finally:
            c.close()
    for (d, k), (v, x) in cur.items():
        subject, lt = _text(d, k, v, x, lim["minutes"])
        tip = {"cpu": "Ağır eklentiler, bot trafiği veya sonsuz döngüye giren bir betik olabilir.",
               "mem": "Çok sayıda PHP işlemi ya da büyük dosya işleyen bir betik olabilir.",
               "mbit": "Yoğun ziyaret, büyük dosya indirme veya ele geçirilmiş bir site olabilir."}[k]
        hp_notify.alert("usage", f"usage:{k}:{d}", subject,
                        f"{subject}\nBelirlediğin sınır: {lt}\n\n{tip}\nAyrıntı panelde Görev yöneticisi sayfasında; sınırları da oradan değiştirebilirsin.")
    return cur


def _refresh_disk():
    if time.time() - _DISK["t"] > 3600 or any(s["domain"] not in _DISK["d"] for s in all_states()):
        import hp_quota
        import hp_sites
        try:
            sizes = hp_quota._db_sizes()
        except HelperError:
            sizes = {}
        out = {}
        for st in all_states():
            f = hp_sites.disk_usage(WEB_ROOT / st["domain"], ttl=3600)
            db = sum(sizes.get(x["name"], 0) for x in st.get("dbs", []) if isinstance(x, dict))
            bk = hp_quota.backups_size(st["domain"])
            out[st["domain"]] = {"files": f, "dbs": db, "backups": bk, "sum": f + db + bk}
        _DISK.update(t=time.time(), d=out)


_PREV = [None]


def record():
    cur, prev = counters(), _PREV[0]
    _PREV[0] = cur
    _refresh_disk()
    if not prev or not 1 <= cur["t"] - prev["t"] <= 3 * STEP + 60:
        return None
    r = rates(prev, cur)
    store(r, cur["t"] - prev["t"])
    watch(r["t"], {s["d"] for s in r["sites"]})
    return r


def loop():
    ready = False
    while True:
        try:
            ready = ready or setup() is not None
        except Exception as e:  # noqa: BLE001
            print(f"trafik gunlugu acilamadi, yeniden denenecek: {e}", flush=True)
        try:
            record()
        except Exception:  # noqa: BLE001 - ölçüm hatası helper'ı durdurmasın
            traceback.print_exc()
        time.sleep(STEP - time.time() % STEP if STEP >= 60 else STEP)


# ---------------- işlemler ----------------

def a_usage_live(p):
    """Son çağrıdan bu yana geçen sürenin hızları. Aynı anda birkaç kişi izlese de ölçüm 1,5 saniyede bir yapılır."""
    with _LIVE_LOCK:
        now = time.time()
        if _LIVE["out"] and now - _LIVE["cur"]["t"] < 1.5:
            return _LIVE["out"]
        prev = _LIVE["cur"]
        if not prev or now - prev["t"] > 20:
            prev = counters()
            time.sleep(1)
        cur = counters()
        _LIVE.update(cur=cur, out=rates(prev, cur))
        return _LIVE["out"]


def a_usage_get(p):
    span = {"24h": 86400, "7d": KEEP}.get(p.get("range", "24h"))
    if not span:
        raise HelperError("gecersiz aralik")
    now = int(time.time())
    names = {s["domain"] for s in all_states()}
    with _DB_LOCK:
        c = _db()
        try:
            rows = c.execute("SELECT d,avg(cpu),max(cpu),avg(membytes),max(membytes),sum(rx),sum(tx),sum(out),sum(req) FROM usage WHERE t>? AND d<>'' GROUP BY d", (now - span,)).fetchall()
            ev = c.execute("SELECT start,last,end,d,kind,value,lim FROM event ORDER BY end IS NOT NULL, last DESC LIMIT 20").fetchall()
        finally:
            c.close()
    keys = ("d", "cpu", "cpu_max", "mem", "mem_max", "rx", "tx", "out", "req")
    hist = sorted((dict(zip(keys, r)) for r in rows if r[0] in names), key=lambda x: -(x["rx"] + x["tx"]))
    return {"limits": limits(), "history": hist, "events": [dict(zip(("start", "last", "end", "d", "kind", "value", "lim"), e)) for e in ev],
            "notify": _notify_on(), "sites": len(names), "ready": NGX_CONF.exists()}


def _notify_on():
    import hp_notify
    c = hp_notify.load_conf()
    return bool(c.get("enabled") and c["events"].get("usage"))


def active():
    """Süren aşımlar (Genel bakıştaki uyarılar için)."""
    if not DB_FILE.exists():
        return []
    with _DB_LOCK:
        c = _db()
        try:
            rows = c.execute("SELECT d,kind,value,lim,start FROM event WHERE end IS NULL AND last>?", (time.time() - 3 * STEP,)).fetchall()
        finally:
            c.close()
    now = time.time()
    return [_text(d, k, v, x, max(1, int((now - s) / 60)))[0] for d, k, v, x, s in rows]


def a_usage_limits(p):
    c = {"cpu": check_int(p.get("cpu"), 0, 100, "CPU sınırı"), "mem": check_int(p.get("mem"), 0, 100, "bellek sınırı"),
         "mbit": check_int(p.get("mbit"), 0, 100000, "ağ sınırı"), "minutes": check_int(p.get("minutes"), 5, 240, "süre"),
         "server_cpu": check_int(p.get("server_cpu"), 0, 100, "sunucu CPU sınırı"), "server_mem": check_int(p.get("server_mem"), 0, 100, "sunucu bellek sınırı")}
    atomic(LIMITS_FILE, json.dumps(c), 0o600)
    return c


def a_usage_active(p):
    return active()


ACTIONS = {
    "usage_live": (a_usage_live, "free"),
    "usage_get": (a_usage_get, "free"),
    "usage_limits": (a_usage_limits, "free"),
    "usage_active": (a_usage_active, "free"),
}
