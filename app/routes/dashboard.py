from fastapi import APIRouter, Request

from core import call, need, q, render

router = APIRouter()


@router.get("/")
def dashboard(request: Request, range: str = "24h"):
    u = need(request)
    if (u["role"] or "admin") != "admin":
        return customer_dashboard(request, u)
    rng = range if range in ("24h", "7d") else "24h"
    err = ""
    sysst, sites, jobs, info = None, [], [], {}
    try:
        sysst = call("sys_status", docker=True)
        sites = call("site_list")
        jobs = call("job_list", limit=6)
        info = call("server_info")
    except (RuntimeError, OSError) as e:
        err = f"Helper hatası: {e}"
    try:
        sec = call("security_status").get("fail2ban") or []
    except (RuntimeError, OSError):
        sec = []
    try:
        met = call("metrics_get", range=rng)
    except (RuntimeError, OSError):
        met = None
    try:
        upd = call("update_cached")
    except (RuntimeError, OSError):
        upd = {}
    events = q("SELECT * FROM audit ORDER BY id DESC LIMIT 8")
    fails24 = q("SELECT COUNT(*) AS n FROM audit WHERE action='login:HATA' AND ts > strftime('%s','now') - 86400",
                one=True)["n"]
    containers = (sysst or {}).get("containers") or []
    mailcow = [c for c in containers if "mailcow" in c["name"]]
    warn = []
    if sysst and sysst.get("mem_host_high"):
        warn.append(f"Bu sunucunun çalıştığı VMware ana makinesi, belleğin {sysst['mem_host'] / 1024 ** 3:.1f} GB'ını geri almış. "
                    "Bellek programlarda değil, ana makinede yetmiyor. Çözüm: sanal makineye bellek rezervasyonu tanımlamak ya da sağlayıcıdan istemek.")
    for s in sites:
        if s["ssl"] and s.get("ssl_expires"):
            from core import f_days
            left = f_days(s["ssl_expires"])
            if left is not None and left < 14:
                warn.append(f"{s['domain']} SSL sertifikası {left} gün içinde bitiyor.")
    if sysst:
        bad = [x["name"] for x in sysst["services"] if x["state"] not in ("active",)
               and x["name"] not in ("fail2ban", "ufw")]
        if bad:
            warn.append("Çalışmayan servisler: " + ", ".join(bad))
        try:
            over = call("usage_active")
        except (RuntimeError, OSError):
            over = []
        warn += [f"{x}. Ayrıntı: Görev yöneticisi." for x in over[:5]]
        if sysst["disk_total"] and sysst["disk_free"] / sysst["disk_total"] < 0.1:
            warn.append("Disk alanı %10'un altında.")
    return render(request, "dashboard.html", u, s=sysst, sites=sites, jobs=jobs, info=info,
                  events=events, fails24=fails24, sec=sec, upd=upd, met=met, rng=rng, mailcow=mailcow, warn=warn,
                  err=err or request.query_params.get("err", ""))


def customer_dashboard(request, u):
    import accounts as A
    acc = A.get(u["admin_id"])
    sm = A.summary(acc)
    try:
        jobs = [j for j in call("job_list", limit=30) if j.get("domain") in (A.names(u, "site") or set())][:6]
    except (RuntimeError, OSError):
        jobs = []
    events = q("SELECT * FROM audit WHERE admin = ? ORDER BY id DESC LIMIT 8", (u["username"],))
    return render(request, "dash_customer.html", u, sm=sm, acc=acc, jobs=jobs, events=events)
