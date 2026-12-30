"""Sunucunun adı ve IP adresleri: panelin adresi (FQDN), web IP'si, posta çıkış havuzu ve kara liste denetimi.

Müşterinin DNS'inde IP adresi bulunmaz: MX ve SPF, e-posta sunucusunun ADINI gösterir (SPF'te a:<ad>). Yönetici havuza IP ekleyince
yalnızca o adın A kayıtlarını günceller. Bir alan adının iletisi, SPF kaydının izin vermediği IP'den çıkarılmaz; böylece DNS
hazır olmadan eklenen bir IP kimsenin postasını geri döndürmez.
"""
import hashlib
import ipaddress
import json
import os
import re
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import hp_notify
import hp_sites
import hp_update
from hp_core import (
    CONF_FILE, CONFIG_LOCK, NGX_AVAIL, NGX_ENABLED, PANEL_DOMAIN, STATE_ROOT, DOMAIN_RE, HelperError, all_states, atomic, check_bool,
    must, read_kv, run, start_job,
)

CONF_DIR = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT)))
CFG = CONF_DIR / "adres.json"
STATE = CONF_DIR / "adres-durum.json"
LIVE = "HP_MAIL_ROOT" not in os.environ      # testlerde gerçek ağ ayarına ve panelin adresine dokunulmaz
EVERY = 1800
ACME = Path("/var/lib/hostpanel-acme")
OLD_HEAD = "# hostpanel eski panel adresi"
PANEL_HEAD = "# hostpanel paneli - deploy/system-setup.sh"
SKIP_DEV = re.compile(r"^(lo|docker|br-|veth|virbr|tun|tap|wg)")
# Kara listeler: bölge, ad, çıkarma adresi. Yalnızca teslimi gerçekten etkileyenler.
LISTS = (("zen.spamhaus.org", "Spamhaus", "https://check.spamhaus.org/"),
         ("b.barracudacentral.org", "Barracuda", "https://www.barracudacentral.org/rbl/removal-request"),
         ("bl.spamcop.net", "SpamCop", "https://www.spamcop.net/bl.shtml"),
         ("psbl.surriel.com", "PSBL", "https://psbl.org/remove"),
         ("bl.mailspike.net", "Mailspike", "https://mailspike.io/ip_verify"))
_LOCK = threading.RLock()
_ROUND = threading.Lock()
_WAKE = threading.Event()


def _read(f, default):
    try:
        x = json.loads(f.read_text())
        return {**default, **x} if isinstance(x, dict) else dict(default)
    except (OSError, ValueError):
        return dict(default)


def cfg():
    return _read(CFG, {"web": "", "mail": [], "mode": "dagit", "added": []})


def state():
    return _read(STATE, {"ts": 0, "ips": {}, "spf": {}, "lists": {}, "routes": {}, "default": ""})


def _save(f, x):
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    atomic(f, json.dumps(x, indent=1, ensure_ascii=False), 0o600)


# ---------------- adresler ----------------

def local_ips():
    """Sunucunun ağ kartlarındaki IPv4 adresleri: [{ip, dev}] (ilk sıradaki, varsayılan çıkış adresi)."""
    rc, out = run(["ip", "-j", "-4", "addr"], timeout=10)
    try:
        found = [{"ip": a["local"], "dev": i.get("ifname", "")} for i in json.loads(out) for a in i.get("addr_info", [])
                 if a.get("scope") == "global" and not SKIP_DEV.match(i.get("ifname", ""))]
    except (ValueError, KeyError, TypeError):
        return []
    src = default_src()
    return sorted(found, key=lambda x: x["ip"] != src)


def default_src():
    rc, out = run(["ip", "-4", "route", "get", "1.1.1.1"], timeout=10)
    m = re.search(r"\bsrc (\S+)", out)
    return m[1] if rc == 0 and m else ""


def public_of(ip):
    """Bu adresten çıkınca dışarıda görünen adres (sunucu NAT arkasındaysa farklıdır); çıkılamıyorsa boş."""
    rc, out = run(["curl", "-s4", "-m", "6", "--interface", ip, "https://api.ipify.org"], timeout=10)
    return out if rc == 0 and re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", out) else ""


def own_public():
    """Bu sunucuya ait olduğu bilinen dış adresler."""
    st = state()
    got = {x["pub"] for x in st["ips"].values() if x.get("pub") and x.get("here")}
    d = hp_sites.default_ip()
    return got | ({d} if d else set())


def web_ip():
    """Sitelerin A kaydına yazılacak adres: seçilen web IP'si hâlâ bu sunucudaysa o, değilse varsayılan çıkış adresi."""
    w = cfg()["web"]
    return w if w and w in own_public() else hp_sites.default_ip()


def points_here(name):
    return bool(own_public() & set(hp_sites.resolve4(name)))


def mail_ips():
    """E-posta sunucusunun adında (A kaydı) bulunması gereken dış adresler."""
    st = state()["ips"]
    got = [st[m["ip"]]["pub"] for m in cfg()["mail"] if st.get(m["ip"], {}).get("pub") and st[m["ip"]].get("here")]
    d = hp_sites.default_ip()
    return list(dict.fromkeys(got)) or ([d] if d else [])


# ---------------- DNS ----------------

class Temp(Exception):
    """Geçici DNS hatası: 'kayıt yok' ile karıştırılmamalı."""


def ask(kind, name, server=None, rec=True):
    from hp_mailown import upstream_dns
    srv = [f"@{server}"] if server else upstream_dns()
    rc, out = run(["dig", "+time=3", "+tries=2", "+noall", "+comments", "+answer", *([] if rec else ["+norec"]), *srv, kind, name], timeout=20)
    m = re.search(r"status: (\w+)", out)
    if rc or not m or m[1] not in ("NOERROR", "NXDOMAIN"):
        raise Temp(name)
    rows = []
    for line in out.splitlines():
        p = line.split(None, 4)
        if len(p) == 5 and not line.startswith(";") and p[3] == kind:
            v = p[4].strip()
            rows.append("".join(re.findall(r'"((?:[^"\\]|\\.)*)"', v)) if kind == "TXT" else v.rstrip(".").lower())
    return rows


class Spf:
    """SPF kaydının verilen IP'lere izin verip vermediği (RFC 7208'in kullanılan bölümü; en fazla 10 DNS sorgusu)."""

    def __init__(self):
        self.memo = {}

    def q(self, kind, name):
        k = (kind, name)
        if k not in self.memo:
            try:
                self.memo[k] = ask(kind, name)
            except Temp as e:
                self.memo[k] = e
        if isinstance(self.memo[k], Temp):
            raise self.memo[k]
        return self.memo[k]

    def record(self, d):
        got = [r for r in self.q("TXT", d) if re.match(r"v=spf1(\s|$)", r, re.I)]
        return got[0] if len(got) == 1 else ("" if not got else None)

    def check(self, ip, d, left=None):
        """pass | fail | none | hata"""
        left = left if left is not None else [10]
        rec = self.record(d)
        if rec is None:
            return "hata"
        if not rec:
            return "none"
        addr, redirect = ipaddress.ip_address(ip), ""

        def use():
            left[0] -= 1
            if left[0] < 0:
                raise ValueError("10 sorgu siniri")
        try:
            for t in rec.split()[1:]:
                if t.lower().startswith("redirect="):
                    redirect = t[9:]
                    continue
                m = re.fullmatch(r"([+~?-]?)(\w+)(?::([^/\s]+))?((?:/\d+)?)(?://\d+)?", t)
                if not m or "%" in t:
                    continue
                qual, mech, arg, cidr = m[1] or "+", m[2].lower(), (m[3] or d).rstrip("."), m[4]
                hit = False
                if mech == "all":
                    hit = True
                elif mech == "ip4":
                    hit = addr in ipaddress.ip_network((m[3] or "") + cidr, strict=False)
                elif mech in ("a", "mx"):
                    use()
                    names = [arg] if mech == "a" else [x.split()[-1] for x in self.q("MX", arg)][:10]
                    hit = any(addr in ipaddress.ip_network(a + cidr, strict=False) for n in names for a in self.q("A", n))
                elif mech == "include":
                    use()
                    r = self.check(ip, arg, left)
                    if r in ("none", "hata"):
                        return "hata"
                    hit = r == "pass"
                if hit:
                    return "pass" if qual == "+" else "fail"
            if redirect:
                use()
                r = self.check(ip, redirect, left)
                return "hata" if r == "none" else r
        except ValueError:
            return "hata"
        return "fail"


def spf_of(d, ips, spf=None):
    """{ok: izin verilen IP'ler, rec: kayıt} ; geçici DNS hatasında None."""
    spf = spf or Spf()
    try:
        rec = spf.record(d)
        res = {ip: spf.check(ip, d) for ip in ips}
    except Temp:
        return None
    return {"ok": sorted(ip for ip, r in res.items() if r in ("pass", "none")), "rec": "" if rec == "" else (rec or "birden fazla SPF kaydı")}


def _zone_server(zone):
    """Spamhaus, Google gibi ortak DNS sunucularından gelen sorguyu yanıtlamaz; listenin kendi sunucusuna sorulur."""
    if not zone.endswith("spamhaus.org"):
        return None
    for ns in ask("NS", zone)[:4]:
        got = ask("A", ns)
        if got:
            return got[0]
    raise Temp(zone)


def _codes(zone, rows):
    """Yanıt kodları -> listelenme nedeni; 127.255.255.x sorgu reddidir, Mailspike'ta 13 ve üstü kötü sayılmaz."""
    if any(r.startswith("127.255.") for r in rows):
        raise Temp(zone)
    n = {int(r.rsplit(".", 1)[1]) for r in rows if r.startswith("127.0.0.")}
    if zone == "bl.mailspike.net":
        n = {x for x in n if x in (2, 10, 11, 12)}
    if not n:
        return ""
    if zone == "zen.spamhaus.org":
        kinds = [k for k, s in (("SBL", {2, 9}), ("CSS", {3}), ("XBL", set(range(4, 8))), ("PBL", {10, 11})) if n & s]
        return ", ".join(kinds) or "listede"
    return "listede"


def blacklists(ips):
    """({ip: {liste: neden}}, {liste: çalışıyor mu}). Her listenin deneme kaydı (127.0.0.2) da sorulur; yanıt vermeyen liste 'temiz' sayılmaz."""
    def one(row):
        zone = row[0]
        try:
            srv = _zone_server(zone)
            rec = srv is None
            if not _codes(zone, ask("A", f"2.0.0.127.{zone}", srv, rec)):
                return zone, None
            return zone, {ip: _codes(zone, ask("A", ".".join(reversed(ip.split("."))) + "." + zone, srv, rec)) for ip in ips}
        except (Temp, ValueError):
            return zone, None
    with ThreadPoolExecutor(len(LISTS)) as ex:
        res = dict(ex.map(one, LISTS))
    return ({ip: {z: r[ip] for z, r in res.items() if r and r[ip]} for ip in ips}, {z: r is not None for z, r in res.items()})


# ---------------- posta yönlendirmesi ----------------

def transport(ip):
    return "hpout-" + ip.replace(".", "-")


def pick(d, c, st):
    """Alan adının (boşsa genel) çıkış adresi. Öncelik: SPF izni, sonra kara listede olmamak, sonra ters DNS kaydı."""
    ips = st["ips"]
    pool = [m["ip"] for m in c["mail"] if ips.get(m["ip"], {}).get("here")]
    if not pool:
        return ""
    spf = st["spf"].get(d) if d else None
    allowed = (lambda ip: ips[ip]["pub"] in spf["ok"]) if spf else (lambda ip: True)
    clean = lambda ip: not ips[ip].get("bad")  # noqa: E731
    ready = lambda ip: ips[ip].get("ptr_ok")  # noqa: E731
    for test in (lambda ip: allowed(ip) and clean(ip) and ready(ip), lambda ip: allowed(ip) and clean(ip), allowed):
        good = [ip for ip in pool if test(ip)]
        if good:
            # dağıtımda bir alan adı hep aynı IP'den çıkar (itibarı dalgalanmaz); havuz değişince yalnızca gerekenler taşınır
            if c["mode"] == "dagit" and d:
                return max(good, key=lambda ip: hashlib.sha256(f"{d}|{ip}".encode()).digest())
            return good[0]
    # SPF'i havuzdaki hiçbir adrese izin vermiyor: sunucunun izin verdiği başka bir adresi varsa (ör. eski ortak IP) oradan çıkar
    rest = [ip for ip, x in ips.items() if x.get("here") and ip not in pool and allowed(ip)]
    return (sorted(rest, key=lambda ip: not clean(ip)) or [pick("", c, st)])[0]


def routing(domains):
    """Postfix için: (varsayılan taşıyıcı, {alan adı: taşıyıcı}, master.cf satırları). Havuz boşsa her şey eskisi gibidir."""
    c, st = cfg(), state()
    main = pick("", c, st)
    if not main:
        return "smtp", {}, ""
    helo = {m["ip"]: m.get("helo") for m in c["mail"]}
    here = [ip for ip, x in st["ips"].items() if x.get("here")]
    lines = "".join(f"{transport(ip)} unix - - n - - smtp\n  -o smtp_bind_address={ip}\n  -o inet_protocols=ipv4\n"
                    + (f"  -o smtp_helo_name={helo[ip]}\n" if helo.get(ip) else "") for ip in sorted(here))
    return transport(main), {d: transport(ip) for d in domains for ip in [pick(d, c, st)] if ip != main}, lines


# ---------------- denetim turu ----------------

def _ptr(pub, helo):
    """(ters kayıt, uygun mu): ters kayıttaki ad yine bu IP'yi göstermeli ve sunucunun kendini tanıttığı adla aynı olmalı."""
    rows = ask("PTR", ".".join(reversed(pub.split("."))) + ".in-addr.arpa")
    if not rows:
        return "", False
    good = [n for n in rows if n == helo and pub in ask("A", n)]
    return (good or rows)[0], bool(good)


def mail_domains():
    import hp_mailown as own
    s = own.load()
    return s, [d for d, x in s["domains"].items() if x.get("active", True) and not x.get("pending")]


def check_round():
    """Adresleri, ters DNS'i, kara listeleri ve alan adlarının SPF kayıtlarını denetler; gerekiyorsa çıkışı değiştirir."""
    with _ROUND:
        ensure_added()
        c, old = cfg(), state()
        s, domains = mail_domains()
        pool = {m["ip"]: m.get("helo") or s["host"] for m in c["mail"]}
        ips = {}
        for x in local_ips():
            was = old["ips"].get(x["ip"], {})
            pub = public_of(x["ip"])
            if not pub and not was.get("pub") and not ipaddress.ip_address(x["ip"]).is_private:
                pub = x["ip"]
            ips[x["ip"]] = {"pub": pub or was.get("pub", ""), "dev": x["dev"], "here": True, "out": bool(pub), "bad": was.get("bad", False),
                            "clean": was.get("clean", 0), "ptr": was.get("ptr", ""), "ptr_ok": was.get("ptr_ok", False), "bl": was.get("bl", {})}
        for m in c["mail"]:      # sunucudan kalkmış adres listede görünsün ama kullanılmasın
            ips.setdefault(m["ip"], {"pub": old["ips"].get(m["ip"], {}).get("pub", ""), "here": False})
        first = next(iter(ips), "")
        watch = {ip: h for ip, h in (pool or ({first: s["host"]} if s["host"] and first else {})).items() if ips[ip].get("here") and ips[ip]["pub"]}
        bl, up = blacklists(sorted({ips[ip]["pub"] for ip in watch})) if watch else ({}, {})
        events = []
        for ip, helo in watch.items():
            x = ips[ip]
            try:
                x["ptr"], x["ptr_ok"] = _ptr(x["pub"], helo)
            except Temp:
                pass
            got = bl[x["pub"]]
            # yanıt vermeyen listenin son bilinen sonucu korunur: liste sustu diye kötü IP geri dönmesin
            keep = {z: r for z, r in x["bl"].items() if not up.get(z)}
            x["stale"] = old["ips"].get(ip, {}).get("stale", 0) + 1 if keep else 0
            x["bl"] = {**(keep if x["stale"] <= 48 else {}), **got}      # bir gün yanıt vermeyen listenin eski sonucu düşer
            if x["bl"]:
                x["clean"] = 0
                if not x["bad"]:
                    x["bad"] = True
                    events.append((ip, True))
            elif x["bad"] and any(up.values()):
                x["clean"] += 1
                if x["clean"] >= 2:      # tek temiz sonuçla dönülmez
                    x["bad"] = False
                    events.append((ip, False))
        a_rec = None
        if s["host"]:
            try:
                a_rec = ask("A", s["host"])
            except Temp:
                a_rec = old.get("host_a")
        spf, res = Spf(), {}
        pubs = sorted({x["pub"] for x in ips.values() if x.get("here") and x["pub"]})
        if pubs and domains:
            with ThreadPoolExecutor(8) as ex:
                for d, r in zip(domains, ex.map(lambda d: spf_of(d, pubs, spf), domains)):
                    r = r or old["spf"].get(d)
                    if r:
                        res[d] = r
        new = {"ts": int(time.time()), "ips": ips, "spf": res, "lists": up, "host_a": a_rec, "routes": old["routes"], "default": old["default"],
               "key": old.get("key")}
        with _LOCK:
            if cfg() != c:      # denetim sürerken ayar değişti: sonuç yeni ayara göre yeniden üretilir
                _WAKE.set()
            _save(STATE, new)
        apply()
        for ip, bad in events:
            _tell(ip, bad, pool)
    return new


def apply(force=False):
    """Çıkış düzeni değiştiyse Postfix'e uygular; hata olursa eski düzen geri gelir."""
    import hp_mailown as own
    with own.MAIL_LOCK, _LOCK:
        s, domains = mail_domains()
        main, routes, lines = routing(domains)
        st = state()
        key = [main, routes, hashlib.sha256(lines.encode()).hexdigest()[:12]]
        if not s["active"] or (st.get("key") == key and not force) or (not st.get("key") and main == "smtp"):
            return False
        files = [own.PF / "main.cf", own.PF / "master.cf"]
        old = [f.read_text() for f in files]
        try:
            own.render_maps(s)
            own.render_postfix(s)
            if own.LIVE:
                must(["postfix", "check"], "postfix ayarlari hatali")
                must(["systemctl", "reload", "postfix"], "postfix yenilenemedi", timeout=60)
        except Exception:
            for f, t in zip(files, old):
                atomic(f, t)
            if own.LIVE:
                run(["systemctl", "reload", "postfix"], timeout=60)
            raise
        st.update(key=key, default=main, routes=routes)
        _save(STATE, st)
    if own.LIVE:
        run(["postqueue", "-f"], timeout=30)      # eski adresten çıkamayan iletiler yenisinden denensin
    print(f"posta cikisi: varsayilan {main}, ozel {len(routes)} alan adi", flush=True)
    return True


def _tell(ip, bad, pool):
    st = state()
    x, now = st["ips"][ip], st["default"]
    pub, day = x["pub"], time.strftime("%Y-%m-%d")
    if not bad:
        hp_notify.alert("mail", f"ip:{pub}:temiz:{day}", f"{pub} kara listeden çıktı", f"{pub} artık denetlenen kara listelerde yok"
                        + (" ve yeniden kullanıma alındı.\n" if ip in pool else ".\n"))
        return
    urls = {z: (n, u) for z, n, u in LISTS}
    where = "\n".join(f"- {urls[z][0]} ({r}): {urls[z][1]}" for z, r in x["bl"].items())
    left = [i for i in pool if i != ip and st["ips"][i].get("here") and not st["ips"][i].get("bad")]
    body = f"E-posta sunucusunun {pub} adresi şu kara listelerde görünüyor:\n{where}\n\n"
    body += ("İletiler kendiliğinden temiz adreslerden gönderilmeye başladı: " + ", ".join(st["ips"][i]["pub"] for i in left) + ".\n"
             "SPF kaydı bu adreslere izin vermeyen alan adları eski adresten çıkmayı sürdürür; Ayarlar > Adres ve IP sayfasında listelenir.\n"
             if left else "Geçilecek başka temiz adres yok; iletiler bu adresten gitmeyi sürdürüyor ve bazı alıcılar reddedebilir.\n")
    body += "\nÖnce E-posta > Sorunlar bölümünden çok ileti gönderen kutu olup olmadığına bak, sonra yukarıdaki adreslerden çıkarma isteği gönder."
    hp_notify.alert("mail", f"ip:{pub}:{day}", f"{pub} kara listeye girdi", body)
    print(f"kara liste: {pub} {x['bl']} (cikis {now})", flush=True)


def loop():
    time.sleep(20)
    while True:
        _WAKE.clear()
        try:
            check_round()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        _WAKE.wait(EVERY)


# ---------------- sunucuya IP ekleme ----------------

def ensure_added():
    """Panelden eklenen adresler yeniden başlatmada kaybolur; açılışta geri eklenir."""
    c = cfg()
    if not LIVE or not c["added"]:
        return
    have = {x["ip"] for x in local_ips()}
    for x in c["added"]:
        if x["ip"] not in have:
            rc, out = run(["ip", "addr", "add", f"{x['ip']}/32", "dev", x["dev"]], timeout=10)
            print(f"ek adres {x['ip']} ({x['dev']}): {'eklendi' if rc == 0 else out[-200:]}", flush=True)


def a_ip_add(p):
    try:
        ip = ipaddress.IPv4Address(str(p.get("ip") or "").strip())
    except ValueError:
        raise HelperError("geçerli bir IPv4 adresi yaz (ör. 203.0.113.10)")
    if ip.is_loopback or ip.is_multicast or ip.is_unspecified or ip.is_link_local or ip.is_reserved:
        raise HelperError("bu adres sunucuya eklenemez")
    ip = str(ip)
    with _LOCK:
        have = local_ips()
        if not have:
            raise HelperError("sunucunun ağ kartı okunamadı")
        if ip in {x["ip"] for x in have}:
            raise HelperError(f"{ip} zaten bu sunucuda")
        if not LIVE:
            raise HelperError("deneme ortamında ağ ayarı değiştirilmez")
        dev = have[0]["dev"]
        # başkasının kullandığı adresi almak iki sunucuyu da bozar
        up = run(["ping", "-c", "2", "-W", "1", ip], timeout=10)[0] == 0
        nb = run(["ip", "-4", "neigh", "show", ip], timeout=10)[1]
        if up or "lladdr" in nb and "FAILED" not in nb:
            raise HelperError(f"{ip} şu anda ağda başka bir cihaz tarafından kullanılıyor")
        must(["ip", "addr", "add", f"{ip}/32", "dev", dev], "adres eklenemedi")
        pub = public_of(ip) or public_of(ip)
        if not pub or not ipaddress.ip_address(ip).is_private and pub != ip:
            run(["ip", "addr", "del", f"{ip}/32", "dev", dev], timeout=10)
            raise HelperError(f"{ip} üzerinden internete çıkılamadı; adres geri alındı. Sunucu sağlayıcının bu IP'yi bu sunucuya tanımladığından emin ol")
        c = cfg()
        c["added"] = [x for x in c["added"] if x["ip"] != ip] + [{"ip": ip, "dev": dev}]
        _save(CFG, c)
    _WAKE.set()
    return {"ip": ip, "pub": pub}


def a_ip_remove(p):
    ip = str(p.get("ip") or "")
    with _LOCK:
        c = cfg()
        row = next((x for x in c["added"] if x["ip"] == ip), None)
        if not row:
            raise HelperError("yalnızca buradan eklenen adres kaldırılabilir")
        if any(m["ip"] == ip for m in c["mail"]) or c["web"] and c["web"] == state()["ips"].get(ip, {}).get("pub"):
            raise HelperError("bu adres kullanılıyor; önce web ve posta seçiminden çıkar")
        run(["ip", "addr", "del", f"{ip}/32", "dev", row["dev"]], timeout=10)
        c["added"].remove(row)
        _save(CFG, c)
    _WAKE.set()
    return {"removed": ip}


# ---------------- ayar ----------------

def a_ip_set(p):
    """{web, mode, mail: [{ip, helo}]} ; sıralama önceliktir."""
    have = {x["ip"] for x in local_ips()}
    mode, web, mail = p.get("mode"), str(p.get("web") or ""), []
    if mode not in ("dagit", "yedek"):
        raise HelperError("geçersiz dağıtım seçimi")
    if web and web not in own_public():
        raise HelperError("seçilen web IP'si bu sunucuda değil")
    known = {m["ip"] for m in cfg()["mail"]}
    for m in p.get("mail") or []:
        ip, helo = str(m.get("ip") or ""), str(m.get("helo") or "").strip().lower().rstrip(".")
        if ip not in have and ip not in known:
            raise HelperError(f"{ip} bu sunucuda değil")
        if helo and not DOMAIN_RE.fullmatch(helo):
            raise HelperError(f"{ip} için sunucu adı geçersiz: {helo[:80]}")
        if ip in {x["ip"] for x in mail}:
            raise HelperError(f"{ip} iki kez seçilmiş")
        mail.append({"ip": ip, "helo": helo})
    if len(mail) > 20:
        raise HelperError("en fazla 20 posta adresi")
    with _LOCK:
        c = cfg()
        c.update(web=web, mode=mode, mail=mail)
        _save(CFG, c)
    if LIVE:
        _WAKE.set()
    return {"saved": True}


def a_ip_check(p):
    if _ROUND.locked():
        return {"busy": True}
    check_round()
    return {"busy": False}


def a_addr_status(p):
    c, st = cfg(), state()
    s, domains = mail_domains()
    sel = {m["ip"]: m for m in c["mail"]}
    names = {z: n for z, n, _ in LISTS}
    urls = {z: u for z, _, u in LISTS}
    now = {x["ip"]: x["dev"] for x in local_ips()}
    added = {x["ip"] for x in c["added"]}
    rows = []
    for ip in [*sel, *(i for i in now if i not in sel)]:
        x = st["ips"].get(ip, {})
        used = [d for d in domains if st["routes"].get(d, st["default"]) == transport(ip)]
        rows.append({"ip": ip, "pub": x.get("pub", ""), "dev": now.get(ip, ""), "here": ip in now, "mail": ip in sel, "added": ip in added,
                     "helo": sel.get(ip, {}).get("helo", ""), "ptr": x.get("ptr", ""), "ptr_ok": bool(x.get("ptr_ok")), "bad": bool(x.get("bad")),
                     "checked": ip in st["ips"] and (ip in sel or not sel and ip == next(iter(now), "")), "bl": [{"name": names.get(z, z), "why": r, "url": urls.get(z, "")} for z, r in x.get("bl", {}).items()],
                     "in_host": x.get("pub") in (st.get("host_a") or []), "domains": len(used)})
    want = mail_ips()
    miss = [{"domain": d, "rec": r["rec"], "ips": [i for i in want if i not in r["ok"]]} for d, r in sorted(st["spf"].items())
            if d in domains and any(i not in r["ok"] for i in want)]
    old = []
    for f in sorted(NGX_AVAIL.glob("*")) if NGX_AVAIL.is_dir() else []:
        try:
            if f.is_file() and f.open().readline().startswith(OLD_HEAD):
                old.append(f.name)
        except (OSError, UnicodeDecodeError):
            pass
    return {"panel": PANEL_DOMAIN, "old": old, "mail_host": s["host"] if s["active"] else "", "web": c["web"], "web_now": web_ip(), "mode": c["mode"],
            "ips": rows, "publics": sorted(own_public()), "ts": st["ts"], "busy": _ROUND.locked() or _WAKE.is_set(), "want": want, "host_a": st.get("host_a") or [],
            "spf_miss": miss, "spf_value": f"v=spf1 mx a:{s['host']} -all" if s["active"] else "",
            "lists": [{"name": n, "ok": st["lists"].get(z)} for z, n, _ in LISTS]}


# ---------------- panelin adresi (FQDN) ----------------

def _set_conf(**kv):
    text = CONF_FILE.read_text()
    for k, v in kv.items():
        text, n = re.subn(rf"(?m)^{k}=.*$", lambda _m, k=k, v=v: f"{k}={v}", text)
        if not n:
            text = text.rstrip("\n") + f"\n{k}={v}\n"
    atomic(CONF_FILE, text, os.stat(CONF_FILE).st_mode & 0o777)


def check_fqdn(name):
    name = str(name or "").strip().lower().rstrip(".")
    name = re.sub(r"^https?://", "", name).split("/")[0]
    if not DOMAIN_RE.fullmatch(name) or name.count(".") < 1:
        raise HelperError("geçerli bir alan adı yaz (ör. panel.ornek.com)")
    if name == PANEL_DOMAIN:
        raise HelperError("panel zaten bu adreste")
    s, _ = mail_domains()
    if s["active"] and name == s["host"]:
        raise HelperError("bu ad e-posta sunucusunun adı; panel için ayrı bir ad seç")
    for st in all_states():
        if name in {st["domain"], "www." + st["domain"], *(a["name"] for a in st.get("aliases", []))}:
            raise HelperError(f"{name} bir site olarak kullanılıyor; panel için ayrı bir ad seç")
    f = NGX_AVAIL / name
    if f.exists() and not f.read_text(errors="replace").startswith(OLD_HEAD):
        raise HelperError(f"{name} için sunucuda başka bir nginx ayarı var")
    cur = NGX_AVAIL / PANEL_DOMAIN
    if not cur.is_file() or not cur.read_text(errors="replace").startswith(PANEL_HEAD):
        raise HelperError("panelin nginx dosyası elle düzenlenmiş; adres buradan değiştirilemez")
    try:
        got = ask("A", name)
    except Temp:
        raise HelperError(f"{name} için DNS sorgulanamadı; biraz sonra yeniden dene")
    own = own_public()
    if not got or not set(got) <= own:
        now = f"DNS'te {', '.join(got)} adresini gösteriyor" if got else "için DNS'te A kaydı yok"
        raise HelperError(f"{name} {now}. Önce A kaydını {web_ip()} yap, yayılınca yeniden dene")
    return name


def a_fqdn_set(p):
    if not check_bool(p.get("confirm"), "onay"):
        raise HelperError("Onay kutusunu işaretle")
    name = check_fqdn(p.get("domain"))
    if not LIVE:
        raise HelperError("deneme ortamında panelin adresi değiştirilmez")
    return start_job("fqdn", f"Panelin adresi: {name}", fqdn_job, name)


def fqdn_job(job, name):
    """Sıra önemlidir: yeni adın sertifikası alınmadan panelin çalışan adresine dokunulmaz."""
    setup = hp_update.SRC / "deploy/system-setup.sh"
    if not setup.is_file():
        raise HelperError(f"{setup} bulunamadı")
    f, link = NGX_AVAIL / name, NGX_ENABLED / name
    fresh = not f.exists()
    if fresh:      # sertifika doğrulaması için geçici dosya
        with CONFIG_LOCK:
            atomic(f, f"{OLD_HEAD} - gecici\nserver {{\n    listen 80;\n    listen [::]:80;\n    server_name {name};\n    server_tokens off;\n"
                      f"    location ^~ /.well-known/acme-challenge/ {{ root {ACME}; }}\n    location / {{ return 302 https://{PANEL_DOMAIN}/; }}\n}}\n")
            link.unlink(missing_ok=True)
            link.symlink_to(f)
            rc, out = run(["nginx", "-t"])
            if rc:
                _drop(f, link)
                raise HelperError(f"nginx ayarı geçersiz: {out[-300:]}")
            run(["systemctl", "reload", "nginx"])
    job.log(f"{name} için SSL sertifikası isteniyor...")
    mail = read_kv(CONF_FILE).get("ADMIN_EMAIL", "")
    rc, out = run(["certbot", "certonly", "--webroot", "-w", str(ACME), "-d", name, "--cert-name", name, "--non-interactive", "--agree-tos",
                   "--keep-until-expiring", *(["--email", mail] if mail else ["--register-unsafely-without-email"]),
                   "--deploy-hook", "systemctl reload nginx"], timeout=300)
    if rc:
        if fresh:
            _drop(f, link)
        job.log(out[-900:])
        raise HelperError("sertifika alınamadı; panelin adresi değişmedi")
    job.log("Sertifika hazır.")
    old = CONF_FILE.read_text()
    with CONFIG_LOCK:
        _set_conf(PANEL_DOMAIN=name, PANEL_CERT="letsencrypt")
        rc, out = run(["bash", str(setup), "--rename"], timeout=120)
        if rc == 0:
            for _ in range(10):
                rc, code = run(["curl", "-s", "-o", "/dev/null", "-m", "8", "-w", "%{http_code}", "--resolve", f"{name}:443:127.0.0.1", f"https://{name}/login"], timeout=15)
                if code == "200":
                    break
                time.sleep(1)
            rc = 0 if code == "200" else 1
            out = f"yeni adres yanıt vermedi ({code})"
        if rc:
            # setup.sh'nin eklediği korumalı ad da eski içerikle geri alınır
            atomic(CONF_FILE, old, os.stat(CONF_FILE).st_mode & 0o777)
            run(["bash", str(setup), "--rename"], timeout=120)
            atomic(CONF_FILE, old, os.stat(CONF_FILE).st_mode & 0o777)
            if fresh:
                _drop(f, link)
            raise HelperError(f"yeni adrese geçilemedi, eskisi geri yüklendi: {out[-300:]}")
    job.log(f"Panel artık https://{name} adresinde. Eski adres ({PANEL_DOMAIN}) buraya yönlendirir; oradan yapılan API bağlantıları da çalışmayı sürdürür.")
    job.log("Servisler birkaç saniye içinde yeniden başlayacak. Bu sayfa yanıt vermezse yeni adresten giriş yap.")
    must(["systemd-run", "--on-active=4", "--collect", "--quiet", "--description=Hostpanel adres degisikligi",
          "systemctl", "restart", "hostpanel-helper", "hostpanel"], "yeniden başlatma planlanamadı; servisleri elle yeniden başlat")
    return {"url": f"https://{name}/"}


def _drop(f, link):
    link.unlink(missing_ok=True)
    f.unlink(missing_ok=True)
    if run(["nginx", "-t"])[0] == 0:
        run(["systemctl", "reload", "nginx"])


ACTIONS = {
    "addr_status": (a_addr_status, "free"),
    "addr_set": (a_ip_set, "free"),
    "addr_check": (a_ip_check, "free"),
    "addr_ip_add": (a_ip_add, "free"),
    "addr_ip_remove": (a_ip_remove, "free"),
    "addr_fqdn": (a_fqdn_set, "free"),
}
