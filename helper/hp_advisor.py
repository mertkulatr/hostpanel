"""Güvenlik danışmanı: sunucuyu salt okunur tarar, bulguları önem sırasıyla ve nasıl düzeltileceğiyle
döndürür. Hiçbir ayarı değiştirmez (yanlış bir güvenlik duvarı/SSH değişikliği sunucuyu kilitleyebilir)."""
import re
import time
from pathlib import Path

from hp_core import all_states, run

# Bilinen, dışa açık olması normal portlar (web, e-posta, SSH)
KNOWN_PORTS = {22: "SSH", 25: "SMTP", 80: "HTTP", 443: "HTTPS", 110: "POP3", 143: "IMAP", 465: "SMTPS",
               587: "Submission", 993: "IMAPS", 995: "POP3S", 4190: "Sieve"}
RISKY_PORTS = {139: "Samba/NetBIOS", 445: "Samba (SMB)", 3306: "MariaDB/MySQL", 5432: "PostgreSQL",
               6379: "Redis", 11211: "Memcached", 27017: "MongoDB", 9200: "Elasticsearch",
               2375: "Docker API (şifresiz!)", 21: "FTP (şifresiz)", 23: "Telnet"}
WEIGHT = {"bad": 15, "warn": 6, "info": 0, "ok": 0}
_CACHE = {"ts": 0, "data": None}


def _own_ftp():
    import hp_ftp
    c = hp_ftp.load_conf()
    return bool(c["enabled"] and not c["plain"])


def _sshd():
    rc, out = run(["sshd", "-T"], timeout=15)
    if rc:
        return {}
    cfg = {}
    for line in out.splitlines():
        k, _, v = line.partition(" ")
        cfg.setdefault(k.lower(), v.strip().lower())
    return cfg


def _firewall():
    rc, out = run(["ufw", "status"], timeout=15)
    if rc == 0 and "status: active" in out.lower():
        return "ufw"
    rc, out = run(["nft", "list", "ruleset"], timeout=15)
    if rc == 0 and re.search(r"hook input .*policy drop", out):
        return "nftables"
    rc, out = run(["iptables", "-S", "INPUT"], timeout=15)
    if rc == 0 and ("-P INPUT DROP" in out or re.search(r"-A INPUT .*-j (DROP|REJECT)\s*$", out, re.M)):
        return "iptables"
    return None


def _public_ports():
    rc, out = run(["ss", "-ltnH"], timeout=15)
    ports = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        addr = parts[3]
        host, _, port = addr.rpartition(":")
        host = host.strip("[]").split("%")[0]
        if host in ("0.0.0.0", "::", "*") and port.isdigit():
            ports.add(int(port))
    return ports


def scan():
    f = []

    def add(level, key, title, detail="", fix=""):
        f.append({"level": level, "key": key, "title": title, "detail": detail, "fix": fix})

    # --- güvenlik duvarı ve portlar
    fw = _firewall()
    ports = _public_ports()
    ftp = _own_ftp()   # panelin FTP sunucusu TLS'yi zorunlu tutuyorsa 21 şifresiz sayılmaz
    risky = sorted(p for p in ports if p in RISKY_PORTS and not (p == 21 and ftp))
    other = sorted(p for p in ports if p not in KNOWN_PORTS and p not in RISKY_PORTS)
    if fw:
        add("ok", "firewall", f"Güvenlik duvarı etkin ({fw})")
    else:
        add("bad" if risky else "warn", "firewall", "Güvenlik duvarı kapalı",
            "Dinleyen her servis internetten erişilebilir.",
            "Önce SSH'yi açıp sonra etkinleştir: ufw allow 22/tcp; ufw allow 80,443/tcp; "
            "(e-posta varsa) ufw allow 25,465,587,993,995,110,143,4190/tcp; ufw enable")
    if risky:
        names = ", ".join(f"{p} ({RISKY_PORTS[p]})" for p in risky)
        add("info" if fw else "bad", "risky_ports", "Hassas servisler tüm arayüzlerde dinliyor", names,
            "Sunucu modem/NAT arkasındaysa ve bu portlar yönlendirilmiyorsa risk düşer; yine de bu servisler "
            "internete açık olmamalı. Yalnızca 127.0.0.1 / yerel ağ adresinde dinlet "
            "veya güvenlik duvarıyla kapat." + (" Güvenlik duvarı etkin; kurallarda açık olmadıklarını doğrula."
                                                if fw else ""))
    if other:
        add("info", "other_ports", "Diğer açık portlar", ", ".join(str(p) for p in other[:20]),
            "Tanımadığın bir port varsa hangi programa ait olduğuna bak: ss -ltnp")

    # --- SSH
    s = _sshd()
    if s:
        prl = s.get("permitrootlogin", "")
        if prl == "yes":
            add("bad", "ssh_root", "root şifreyle SSH'ye girebiliyor", "PermitRootLogin yes",
                "/etc/ssh/sshd_config: PermitRootLogin prohibit-password (anahtarla giriş sürer)")
        else:
            add("ok", "ssh_root", "root şifreyle SSH'ye giremiyor", f"PermitRootLogin {prl}")
        if s.get("passwordauthentication") == "yes":
            add("warn", "ssh_pass", "SSH'de şifreyle giriş açık",
                "Kaba kuvvet denemelerine karşı fail2ban koruyor, ancak anahtarla giriş çok daha güvenli.",
                "Kendi anahtarını ~/.ssh/authorized_keys'e ekleyip anahtarla girebildiğini doğruladıktan sonra "
                "PasswordAuthentication no yap ve 'systemctl reload ssh' çalıştır.")
        else:
            add("ok", "ssh_pass", "SSH yalnızca anahtarla giriş kabul ediyor")
        try:
            mat = int(s.get("maxauthtries", "6"))
        except ValueError:
            mat = 6
        if mat > 6:
            add("info", "ssh_tries", f"SSH deneme sınırı yüksek ({mat})", "", "MaxAuthTries 4")

    # --- saldırı koruması
    import hp_firewall
    if hp_firewall.load()["mode"] == "off":
        add("warn", "ddos", "Saldırı koruması kapalı", "İstek seline karşı hız sınırı ve otomatik engel çalışmıyor.",
            "Güvenlik duvarı sayfasından Otomatik koruma seç.")
    else:
        add("ok", "ddos", "Saldırı koruması açık")

    # --- fail2ban
    rc, out = run(["fail2ban-client", "status"], timeout=15)
    if rc == 0:
        m = re.search(r"Jail list:\s*(.*)", out)
        jails = [x.strip() for x in (m.group(1) if m else "").split(",") if x.strip()]
        if any("ssh" in j for j in jails):
            add("ok", "fail2ban", "fail2ban çalışıyor", ", ".join(jails))
        else:
            add("warn", "fail2ban", "fail2ban SSH'yi korumuyor", ", ".join(jails) or "kural yok",
                "/etc/fail2ban/jail.d altında sshd kuralını etkinleştir.")
    else:
        add("bad", "fail2ban", "fail2ban çalışmıyor", "", "systemctl enable --now fail2ban")

    # --- güncellemeler
    rc, _ = run(["systemctl", "is-enabled", "--quiet", "unattended-upgrades"], timeout=15)
    auto = Path("/etc/apt/apt.conf.d/20auto-upgrades")
    on = rc == 0 and auto.exists() and re.search(r'Unattended-Upgrade\s+"1"', auto.read_text())
    if on:
        add("ok", "autoupd", "Güvenlik güncellemeleri otomatik kuruluyor")
    else:
        add("warn", "autoupd", "Otomatik güvenlik güncellemesi kapalı", "",
            "apt install unattended-upgrades && dpkg-reconfigure -plow unattended-upgrades")
    try:
        import hp_system
        upd = hp_system.updates_info()
    except Exception:  # noqa: BLE001
        upd = None
    if upd:
        if upd.get("security"):
            add("warn", "secupd", f"{upd['security']} güvenlik güncellemesi bekliyor",
                f"toplam {upd['count']} paket", "Sistem sayfasından güncellemeleri kur.")
        if upd.get("reboot"):
            add("warn", "reboot", "Yeniden başlatma gerekiyor",
                "Çekirdek veya kütüphane güncellemesi ancak yeniden başlatmadan sonra etkin olur.",
                "Uygun bir zamanda sunucuyu yeniden başlat.")

    # --- veritabanı
    rc, out = run(["mariadb", "--batch", "--skip-column-names", "-e",
                   "SELECT CONCAT(user,'@',host) FROM mysql.user WHERE user='' OR (user='root' AND host NOT IN "
                   "('localhost','127.0.0.1','::1'))"], timeout=15)
    if rc == 0:
        bad = [x for x in out.split() if x]
        if bad:
            add("bad", "db_users", "Riskli veritabanı kullanıcıları", ", ".join(bad[:10]),
                "Anonim kullanıcıları ve uzaktan root erişimini kaldır (mariadb-secure-installation).")
        else:
            add("ok", "db_users", "Veritabanında anonim / uzak root kullanıcı yok")

    # --- siteler
    try:
        states = list(all_states())
    except Exception:  # noqa: BLE001
        states = []
    nossl = sorted(st.get("domain", "?") for st in states if not st.get("ssl"))
    if nossl:
        add("warn", "site_ssl", f"{len(nossl)} site HTTPS kullanmıyor", ", ".join(nossl[:10]),
            "Site sayfasında 'SSL al' ile ücretsiz Let's Encrypt sertifikası kur.")
    elif states:
        add("ok", "site_ssl", "Tüm siteler HTTPS kullanıyor")
    soon = []
    try:
        import hp_notify
        import hp_sites
        for st in states:
            if st.get("ssl"):
                left = hp_notify._days_left(str(hp_sites.cert_dir(st) / "fullchain.pem"))
                if left is not None and left < 14:
                    soon.append(f"{st['domain']} ({max(left, 0)} gün)")
    except Exception:  # noqa: BLE001
        pass
    if soon:
        add("warn", "ssl_exp", "Yakında süresi dolacak sertifikalar", ", ".join(soon[:10]),
            "Yenileme otomatik çalışmalı; alan adının DNS'i hâlâ bu sunucuyu gösteriyor mu?")

    # --- yedek ve bildirim
    try:
        import hp_remote
        rcfg = hp_remote.load_conf()
        if rcfg.get("enabled"):
            last = rcfg.get("last") or {}
            if last.get("ok") is False:
                add("warn", "remote", "Son uzak yedek başarısız", str(last.get("msg", ""))[:200],
                    "Ayarlar > Uzak yedek sayfasından bağlantıyı test et.")
            else:
                add("ok", "remote", "Yedekler başka bir yere de kopyalanıyor")
        else:
            add("warn", "remote", "Uzak yedek kapalı",
                "Yedekler yalnızca bu sunucuda; disk bozulur veya sunucu silinirse yedekler de gider.",
                "Ayarlar > Uzak yedek: SFTP sunucusu veya S3 depolama tanımla.")
    except Exception:  # noqa: BLE001
        pass
    try:
        import hp_notify
        if hp_notify.load_conf().get("enabled"):
            add("ok", "notify", "E-posta bildirimleri açık")
        else:
            add("info", "notify", "E-posta bildirimleri kapalı",
                "SSL bitişi, disk dolması veya durmuş servis fark edilmeyebilir.",
                "Ayarlar > Bildirimler sayfasından SMTP bilgilerini gir.")
    except Exception:  # noqa: BLE001
        pass

    order = {"bad": 0, "warn": 1, "info": 2, "ok": 3}
    f.sort(key=lambda x: order[x["level"]])
    score = max(0, 100 - sum(WEIGHT[x["level"]] for x in f))
    counts = {k: sum(1 for x in f if x["level"] == k) for k in order}
    return {"score": score, "findings": f, "counts": counts, "time": int(time.time())}


def a_advisor_scan(p):
    if p.get("force") or not _CACHE["data"] or time.time() - _CACHE["ts"] > 600:
        _CACHE.update(ts=time.time(), data=scan())
    return _CACHE["data"]


ACTIONS = {"advisor_scan": (a_advisor_scan, "free")}
