from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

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
    try:
        down = [(d, h) for d, h in call("health_get").items() if h["firm"]]
    except (RuntimeError, OSError):
        down = []
    warn += [f"{d} açılmıyor: {h['why']}." for d, h in down[:5]]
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
        jobs = A.my_jobs(u, call("job_list", limit=30))[:6]
    except (RuntimeError, OSError):
        jobs = []
    events = q("SELECT * FROM audit WHERE admin = ? AND ts >= ? ORDER BY id DESC LIMIT 8", (u["username"], acc["created"] or 0))
    return render(request, "dash_customer.html", u, sm=sm, acc=acc, jobs=jobs, events=events)


PAGES = [("Genel bakış", "/", "home", ""), ("Hesabım", "/account", "user", "şifre 2fa tema görünüm")]
WEB_PAGES = [("Siteler", "/sites", "globe", "web alan adı"), ("Veritabanları", "/databases", "db", "mysql mariadb")]
ADMIN_PAGES = [
    ("Yedekler", "/backups", "archive", "geri yükleme"), ("Görev yöneticisi", "/taskmanager", "activity", "cpu bellek ram ağ disk kullanım"),
    ("Sistem", "/system", "server", "servis güncelleme yeniden başlat"), ("PHP", "/php", "code", "sürüm eklenti php.ini"), ("İşler", "/jobs", "list", "arka plan"),
    ("Müşteriler", "/customers", "users", "bayi hesap paket"), ("API anahtarları ve müşteri oturumu", "/customers/api", "key", "paymenter faturalama"),
    ("Sunucu aktarımı", "/transfer", "server", "taşıma birleştirme"), ("Log arşivi", "/logarchive", "file", "5651 kayıt"),
    ("Detaylı loglar", "/logarchive/detail", "list", "giriş ftp dosya e-posta kayıt"), ("Güvenlik duvarı", "/firewall", "shield", "ip engelle saldırı ddos"),
    ("Güvenlik", "/security", "lock", "fail2ban oturum işlem kaydı"), ("Yöneticiler", "/admins", "user", "admin ekle"),
    ("Güncelleme", "/settings/update", "refresh", "ayarlar sürüm"), ("Adres ve IP", "/settings/address", "globe", "ayarlar fqdn mta posta ip"),
    ("Bildirimler", "/settings/notify", "mail", "ayarlar smtp uyarı"), ("Uzak yedek", "/settings/remote", "archive", "ayarlar sftp s3"),
    ("Disk kotası", "/settings/quota", "archive", "ayarlar"), ("FTP sunucusu", "/settings/ftp", "upload", "ayarlar")]
SITE_TABS = [("Dosyalar", "/files", "folder"), ("FTP", "/ftp", "upload"), ("Veritabanı", "/databases", "db"), ("SSL", "/ssl", "shield"), ("PHP", "/php", "code"),
             ("Yedekler", "/backups", "archive"), ("İstatistik", "/stats", "activity"), ("Loglar", "/logs", "terminal")]


@router.get("/search.json")
def search_json(request: Request):
    """Hızlı arama (Ctrl+K) listesi: kullanıcının görebildiği sayfalar, siteler, e-posta alan adları ve hesaplar."""
    import accounts as A
    u = need(request)
    adm, sv = A.is_admin(u), {"web", "mail"} if A.is_admin(u) else A.services_of(u)
    pages = PAGES + (WEB_PAGES if "web" in sv else []) + ([("E-posta", "/mail", "mail", "kutu webmail")] if "mail" in sv else [])
    pages += ADMIN_PAGES if adm else [("İşler", "/jobs", "list", "arka plan")] + ([("Müşterilerim", "/customers", "users", "bayi")] if u["role"] == "reseller" else [])
    out = [{"t": t, "u": x, "i": i, "k": k, "g": "Sayfa"} for t, x, i, k in pages]
    try:
        for s in A.visible(u, "site", call("site_list")) if "web" in sv else []:
            d = s["domain"]
            out.append({"t": d, "u": f"/sites/{d}", "i": "globe", "k": " ".join(x or "" for x in s.get("alias_names") or []), "g": "Site",
                        "sub": [{"t": t, "u": f"/sites/{d}{x}", "i": i} for t, x, i in SITE_TABS]})
        for m in A.visible(u, "maildomain", call("mail_domains")) if "mail" in sv else []:
            out.append({"t": m["domain"], "u": f"/mail/{m['domain']}", "i": "mail", "k": "posta", "g": "E-posta"})
    except (RuntimeError, OSError):
        pass
    out += [{"t": a["username"], "u": f"/customers/{a['id']}", "i": "users", "k": f"{a['name'] or ''} {a['email'] or ''}", "g": "Hesap"} for a in A.accounts_for(u)]
    return JSONResponse(out)
