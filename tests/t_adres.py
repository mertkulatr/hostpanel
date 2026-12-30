"""Panelin adresi, posta IP havuzu, SPF değerlendirmesi, kara liste geçişi. DNS taklit edilir; gönderim, ayrı bir Postfix
kopyasıyla 127.0.0.x adresleri üzerinden gerçekten yapılır. Canlı ayarlara ve servislere dokunmaz."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="hp-adres-"))
os.chmod(TMP, 0o755)
os.environ.update(HP_CONF_DIR=str(TMP / "conf"), HP_MAIL_ROOT=str(TMP / "root"), HP_LOCK=str(TMP / "lock"))
(TMP / "conf").mkdir()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "helper"))
import hp_addr as A  # noqa: E402
import hp_mailown as O  # noqa: E402
import hp_notify  # noqa: E402
import hp_sites  # noqa: E402

fails = 0


def check(name, cond, extra=""):
    global fails
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  -> {str(extra)[:700]}"))
    fails += not cond


def err(fn, *a, **k):
    try:
        fn(*a, **k)
        return ""
    except A.HelperError as e:
        return str(e)


I1, I2, I3 = "203.0.113.1", "203.0.113.2", "203.0.113.3"
H = "posta.ornek.com"
DNS, DOWN = {}, set()
rev = lambda ip: ".".join(reversed(ip.split(".")))  # noqa: E731


def ask(kind, name, server=None, rec=True):
    if name in DOWN or any(name.endswith("." + z) for z in DOWN):
        raise A.Temp(name)
    if name.startswith("2.0.0.127."):
        return ["127.0.0.10"] if "mailspike" in name else ["127.0.0.2"]
    return DNS.get((kind, name), [])


A.ask = ask
A._zone_server = lambda z: None
sent = []
hp_notify.alert = lambda kind, key, subj, body, every=0: sent.append((subj, body))
A.local_ips = lambda: [{"ip": i, "dev": "eth0"} for i in (I1, I2, I3)]
A.public_of = lambda ip: ip
hp_sites.default_ip = lambda: I1
A.default_src = lambda: I1
STATE = {"active": True, "host": H, "domains": {}, "boxes": {}, "aliases": [], "limits": {}}
for p in (O.PFH, O.DCH):
    p.mkdir(parents=True, exist_ok=True)


def domains(*ds):
    STATE["domains"] = {d: {"active": True} for d in ds}
    O.store(STATE)


def spf(d, text):
    DNS[("TXT", d)] = [text, "baska kayit"]


try:
    # ---- SPF değerlendirmesi ----
    DNS[("A", H)] = [I1, I2]
    DNS[("MX", "mx.com")] = [f"10 {H}"]
    T = lambda d, ip: A.Spf().check(ip, d)  # noqa: E731
    spf("a.com", f"v=spf1 mx a:{H} -all")
    check("spf: ad uzerinden izin, yeni IP eklenince musteri kaydi degismez", T("a.com", I1) == T("a.com", I2) == "pass" and T("a.com", I3) == "fail")
    DNS[("A", H)] = [I1, I2, I3]
    check("spf: yalniz sunucunun A kaydi guncellenince yeni IP de izinli", T("a.com", I3) == "pass")
    spf("b.com", f"v=spf1 ip4:{I1} -all")
    spf("c.com", "v=spf1 include:_spf.c.com ~all")
    spf("_spf.c.com", "v=spf1 ip4:203.0.113.2/31 -all")
    spf("d.com", "v=spf1 redirect=b.com")
    spf("mx.com", "v=spf1 mx -all")
    spf("dongu.com", "v=spf1 include:dongu.com -all")
    spf("eksi.com", f"v=spf1 -ip4:{I1} +all")
    DNS[("TXT", "iki.com")] = ["v=spf1 -all", "v=spf1 +all"]
    check("spf: ip4, include, redirect, mx, eksi isareti", [T("b.com", I1), T("b.com", I2), T("c.com", I2), T("c.com", I1), T("d.com", I1), T("mx.com", I3), T("eksi.com", I1), T("eksi.com", I2)]
          == ["pass", "fail", "pass", "fail", "pass", "pass", "fail", "pass"])
    check("spf: kayit yok, iki kayit ve sonsuz dongu", [T("yok.com", I1), T("iki.com", I1), T("dongu.com", I1)] == ["none", "hata", "hata"])
    DOWN.add("b.com")
    check("spf: gecici DNS hatasi 'izin yok' sayilmaz", A.spf_of("b.com", [I1]) is None)
    DOWN.clear()

    # ---- kara liste yanıtları ----
    DNS[("A", f"{rev(I1)}.zen.spamhaus.org")] = ["127.0.0.3", "127.0.0.4"]
    DNS[("A", f"{rev(I1)}.bl.mailspike.net")] = ["127.0.0.14"]
    DOWN.add("bl.spamcop.net")
    bl, up = A.blacklists([I1, I2])
    check("kara liste: neden okunur, notr itibar ve yanit vermeyen liste ayirt edilir", bl == {I1: {"zen.spamhaus.org": "CSS, XBL"}, I2: {}} and up["bl.spamcop.net"] is False and up["zen.spamhaus.org"], (bl, up))
    DNS[("A", f"{rev(I1)}.zen.spamhaus.org")] = ["127.255.255.254"]
    check("kara liste: sorgu reddi listede sayilmaz", A.blacklists([I1])[0] == {I1: {}} and A.blacklists([I1])[1]["zen.spamhaus.org"] is False)
    DNS.pop(("A", f"{rev(I1)}.zen.spamhaus.org"))
    DNS.pop(("A", f"{rev(I1)}.bl.mailspike.net"))
    DOWN.clear()

    # ---- havuz boşken hiçbir şey değişmez ----
    domains("a.com", "b.com")
    A.check_round()
    O.render_maps(O.load())
    O.render_postfix(O.load())
    main = (O.PF / "main.cf").read_text()
    check("IP secilmemisken posta eskisi gibi cikar", "default_transport = smtp\n" in main and "hpout" not in (O.PF / "master.cf").read_text() and (O.PFH / "cikis").read_text().strip() == "")

    # ---- ayar denetimi ----
    base = {"web": "", "mode": "yedek", "mail": [{"ip": I1, "helo": ""}, {"ip": I2, "helo": "mail2.ornek.com"}]}
    check("ayar: yabanci IP, bozuk ad, yinelenen IP reddedilir", "sunucuda değil" in err(A.a_ip_set, {**base, "mail": [{"ip": "9.9.9.9"}]})
          and "geçersiz" in err(A.a_ip_set, {**base, "mail": [{"ip": I1, "helo": "x y\n  -o a=b"}]}) and "iki kez" in err(A.a_ip_set, {**base, "mail": [{"ip": I1}, {"ip": I1}]})
          and "web IP" in err(A.a_ip_set, {**base, "web": "9.9.9.9"}))
    A.a_ip_set({**base, "web": I3})
    check("web IP'si postadan ayri secilir", hp_sites.server_ip() == I3 and hp_sites.points_here([I2]) and not hp_sites.points_here(["9.9.9.9"]))
    # PTR: I1 tamam, I2 yok
    DNS[("PTR", f"{rev(I1)}.in-addr.arpa")] = [H]
    A.check_round()
    st = A.state()
    check("ters DNS'i olmayan IP hazir sayilmaz", st["ips"][I1]["ptr_ok"] and not st["ips"][I2]["ptr_ok"] and st["default"] == A.transport(I1), st["ips"])
    DNS[("PTR", f"{rev(I2)}.in-addr.arpa")] = ["mail2.ornek.com"]
    DNS[("A", "mail2.ornek.com")] = [I2]
    A.check_round()
    check("yedekli kipte hep ilk siradaki", A.state()["ips"][I2]["ptr_ok"] and A.state()["routes"] == {} and A.state()["default"] == A.transport(I1), A.state()["routes"])
    ms = (O.PF / "master.cf").read_text()
    check("Postfix'e her IP icin ayri cikis yazildi", f"{A.transport(I2)} unix" in ms and f"smtp_bind_address={I2}" in ms and "smtp_helo_name=mail2.ornek.com" in ms and f"default_transport = {A.transport(I1)}" in (O.PF / "main.cf").read_text())

    # ---- kara listeye girince geçiş ----
    sent.clear()
    DNS[("A", f"{rev(I1)}.b.barracudacentral.org")] = ["127.0.0.2"]
    A.check_round()
    st = A.state()
    check("kara listedeki IP'den otomatik cikilir", st["default"] == A.transport(I2) and st["ips"][I1]["bad"], st)
    check("SPF'i yalniz eski IP'ye izin veren alan adi orada kalir", st["routes"] == {"b.com": A.transport(I1)} and f"@b.com {A.transport(I1)}:" in (O.PFH / "cikis").read_text(), st["routes"])
    check("yoneticiye neden ve cikarma adresi bildirilir", len(sent) == 1 and I1 in sent[0][0] and "Barracuda" in sent[0][1] and "removal" in sent[0][1] and I2 in sent[0][1], sent)
    before = (O.PF / "main.cf").stat().st_mtime_ns
    A.check_round()
    check("ayni durum yeniden bildirilmez, Postfix bosuna yenilenmez", len(sent) == 1 and (O.PF / "main.cf").stat().st_mtime_ns == before)
    DNS.pop(("A", f"{rev(I1)}.b.barracudacentral.org"))
    DOWN.add("b.barracudacentral.org")
    A.check_round()
    A.check_round()
    check("liste yanit vermezse kotu IP geri alinmaz", A.state()["default"] == A.transport(I2) and A.state()["ips"][I1]["bad"])
    DOWN.clear()
    A.check_round()
    one = A.state()["default"]
    A.check_round()
    check("iki temiz denetimden sonra geri donulur", one == A.transport(I2) and A.state()["default"] == A.transport(I1) and len(sent) == 2 and "çıktı" in sent[1][0], (one, sent))
    for i in (I1, I2):
        DNS[("A", f"{rev(i)}.zen.spamhaus.org")] = ["127.0.0.2"]
    A.check_round()
    check("hepsi kara listedeyse posta durmaz, durum bildirilir", A.state()["default"] == A.transport(I1) and "temiz adres yok" in sent[-1][1])
    for i in (I1, I2):
        DNS.pop(("A", f"{rev(i)}.zen.spamhaus.org"))
    A.check_round()
    A.check_round()

    # ---- dağıtım ----
    ds = [f"m{i}.com" for i in range(60)]
    for d in ds:
        spf(d, f"v=spf1 a:{H} -all")
    domains(*ds)
    A.a_ip_set({"web": "", "mode": "dagit", "mail": [{"ip": I1}, {"ip": I2, "helo": "mail2.ornek.com"}]})
    A.check_round()
    where = {d: A.state()["routes"].get(d, A.state()["default"]) for d in ds}
    n = list(where.values()).count(A.transport(I1))
    check("alan adlari IP'lere dagitilir", 15 <= n <= 45 and set(where.values()) == {A.transport(I1), A.transport(I2)}, n)
    DNS[("PTR", f"{rev(I3)}.in-addr.arpa")] = [H]
    A.a_ip_set({"web": "", "mode": "dagit", "mail": [{"ip": I1}, {"ip": I2, "helo": "mail2.ornek.com"}, {"ip": I3}]})
    A.check_round()
    now = {d: A.state()["routes"].get(d, A.state()["default"]) for d in ds}
    moved = [d for d in ds if now[d] != where[d]]
    check("yeni IP eklenince yalnizca ona gecenler tasinir", 5 < len(moved) < 40 and all(now[d] == A.transport(I3) for d in moved), len(moved))
    DNS[("A", H)] = [I1, I2]
    A.check_round()
    s = A.a_addr_status({})
    check("A kaydi eklenmemis IP'den kimse gonderilmez, sayfada eksik gorunur", A.transport(I3) not in set(A.state()["routes"].values()) and len(s["spf_miss"]) == 60 and s["spf_miss"][0]["ips"] == [I3]
          and [x["in_host"] for x in s["ips"]] == [True, True, False], s["spf_miss"][:1])
    A.local_ips = lambda: [{"ip": I2, "dev": "eth0"}]
    A.check_round()
    check("sunucudan kalkan IP kullanilmaz", set(A.state()["routes"].values()) | {A.state()["default"]} == {A.transport(I2)}, A.state()["routes"])
    A.a_ip_set({"web": "", "mode": "dagit", "mail": []})
    A.check_round()
    check("havuz bosaltilinca eski duzene donulur", "default_transport = smtp\n" in (O.PF / "main.cf").read_text() and "hpout" not in (O.PF / "master.cf").read_text())

    # ---- müşterinin göreceği DNS kayıtları ----
    A.local_ips = lambda: [{"ip": i, "dev": "eth0"} for i in (I1, I2, I3)]
    A.a_ip_set({**base})
    A.check_round()
    domains("a.com")
    real = O.run
    O.run = lambda c, **k: (0, "\n".join(f'"{x}"' for x in DNS.get((c[-2], c[-1]), []))) if c[0] == "dig" else real(c, **k)
    if shutil.which("openssl"):
        O.DKIM_DIR.mkdir(parents=True, exist_ok=True)
        r = O.dns({"domain": "a.com"})["records"]
        cust = [x for x in r if not (x["type"] in ("A", "PTR"))]
        check("musterinin kayitlarinda IP yok", not any(i in x["value"] for x in cust for i in (I1, I2, I3)) and [x["value"] for x in r if x["type"] == "A"] == [I1, I2]
              and {x["name"]: x["value"] for x in r if x["type"] == "PTR"} == {I1: H, I2: "mail2.ornek.com"}, r)
        spf("a.com", "v=spf1 ip4:203.0.113.0/30 -all")
        row = next(x for x in O.dns({"domain": "a.com"})["records"] if x["type"] == "TXT" and x["name"] == "a.com")
        check("farkli yazilmis ama yeterli SPF dogru sayilir", row["ok"] and row["current"].startswith("v=spf1"), row)
    O.run = real

    # ---- IP ekleme ve panel adresi korumaları ----
    check("IP ekleme: bozuk, yerel ve var olan adres reddedilir", "geçerli" in err(A.a_ip_add, {"ip": "1.2.3.4; reboot"}) and "eklenemez" in err(A.a_ip_add, {"ip": "127.0.0.5"}) and "zaten" in err(A.a_ip_add, {"ip": I1}))
    check("panelden eklenmemis IP kaldirilamaz", "buradan eklenen" in err(A.a_ip_remove, {"ip": I1}))
    calls, A.LIVE = [], True
    A.run = lambda c, **k: calls.append(c) or ((1, "") if c[0] == "ping" else (0, "8.8.4.9 dev eth0 lladdr aa:bb:cc:dd:ee:ff REACHABLE" if "neigh" in c else ""))
    A.must = lambda c, m, **k: calls.append(c) or ""
    check("baska cihazin kullandigi IP alinmaz", "başka bir cihaz" in err(A.a_ip_add, {"ip": "8.8.4.9"}) and not any("add" in c for c in calls))
    A.run = lambda c, **k: calls.append(c) or ((1, "") if c[0] == "ping" else (0, ""))
    A.public_of = lambda ip: I1
    e = err(A.a_ip_add, {"ip": "8.8.4.9"})
    check("yonlendirilmemis IP geri alinir", "geri alındı" in e and calls[-1][:3] == ["ip", "addr", "del"] and not A.cfg()["added"], (e, calls[-1:]))
    A.public_of = lambda ip: ip
    A.a_ip_add({"ip": "8.8.4.9"})
    check("calisan IP eklenir ve hatirlanir", A.cfg()["added"] == [{"ip": "8.8.4.9", "dev": "eth0"}])
    calls.clear()
    A.ensure_added()
    check("yeniden baslatmada geri eklenir", ["ip", "addr", "add", "8.8.4.9/32", "dev", "eth0"] in calls, calls)
    A.a_ip_remove({"ip": "8.8.4.9"})

    ng = TMP / "nginx"
    ng.mkdir()
    A.NGX_AVAIL = A.NGX_ENABLED = ng
    A.PANEL_DOMAIN = "panel.ornek.com"
    (ng / "panel.ornek.com").write_text(A.PANEL_HEAD + "\n")
    (ng / "baska.ornek.com").write_text("server {}\n")
    A.all_states = lambda: [{"domain": "site.com", "aliases": [{"name": "ek.com"}]}]
    DNS[("A", "yeni.ornek.com")] = [I1]
    DNS[("A", "baska.ornek.com")] = [I1]
    DNS[("A", "uzak.ornek.com")] = ["9.9.9.9"]
    F = lambda n: err(A.check_fqdn, n)  # noqa: E731
    check("adres: uygunsuz adlar reddedilir", all((F("bozuk ad;x"), F("localhost"), "zaten" in F("panel.ornek.com"), "e-posta" in F(H), "site" in F("site.com"), "site" in F("www.site.com"), "site" in F("ek.com"),
          "başka bir nginx" in F("baska.ornek.com"), "9.9.9.9" in F("uzak.ornek.com"), "hiçbir adresi" in F("yok.ornek.com"))))
    check("adres: uygun ad kabul edilir", A.check_fqdn(" HTTPS://Yeni.Ornek.com/giris ") == "yeni.ornek.com")
    # geçiş sırası ve geri alma
    conf = TMP / "hostpanel.conf"
    A.CONF_FILE = conf
    A.CONFIG_LOCK = threading.RLock()
    A.hp_update.SRC = Path(__file__).resolve().parent.parent
    A.time = type("T", (), {"sleep": staticmethod(lambda s: None), "time": time.time, "strftime": time.strftime})

    class Job:
        log = staticmethod(lambda t: None)

    def scenario(cert=0, http="200"):
        conf.write_text('PANEL_DOMAIN=panel.ornek.com\nPANEL_CERT=letsencrypt\nPROTECTED="x.com"\n')
        calls.clear()

        def run(c, **k):
            calls.append(c)
            if c[0] == "certbot":
                return cert, ""
            if c[0] == "curl":
                return 0, http
            return 0, ""
        A.run = run
        return err(A.fqdn_job, Job, "yeni.ornek.com")
    e = scenario(cert=1)
    check("sertifika alinamazsa panel adresi degismez", "değişmedi" in e and "PANEL_DOMAIN=panel.ornek.com" in conf.read_text() and not (ng / "yeni.ornek.com").exists() and not any("--rename" in c for c in calls), e)
    e = scenario(http="502")
    check("yeni adres acilmazsa eskisi geri yuklenir", "geri yüklendi" in e and conf.read_text().startswith("PANEL_DOMAIN=panel.ornek.com") and sum("--rename" in c for c in calls) == 2 and not any(c[0] == "systemctl" and "restart" in c for c in calls), e)
    e = scenario()
    check("basarili geciste ayar yazilir, servisler sonra yenilenir", e == "" and "PANEL_DOMAIN=yeni.ornek.com" in conf.read_text() and 'PROTECTED="x.com"' in conf.read_text() and calls[-1][:2] == ["systemctl", "restart"] or calls[-1][0] == "systemd-run", (e, calls[-1]))

    # ---- gerçek Postfix: iletiler doğru IP'den ve doğru adla çıkıyor mu ----
    if shutil.which("postfix"):
        P1, P2 = "127.0.0.2", "127.0.0.3"
        seen, srv = [], socket.create_server(("127.0.0.1", 0))
        port = srv.getsockname()[1]

        def sink():
            while True:
                try:
                    c, peer = srv.accept()
                except OSError:
                    return
                with c, c.makefile("rb") as f:
                    c.sendall(b"220 sink ESMTP\r\n")
                    helo = frm = ""
                    for line in f:
                        t = line.decode("latin-1").strip()
                        if t[:4].upper() in ("EHLO", "HELO"):
                            helo = t[5:]
                        elif t.upper().startswith("MAIL FROM"):
                            frm = t.split("<")[1].split(">")[0]
                        elif t.upper() == "DATA":
                            c.sendall(b"354 ok\r\n")
                            while f.readline().strip() != b".":
                                pass
                            seen.append((peer[0], helo, frm))
                        elif t.upper() == "QUIT":
                            c.sendall(b"221 bye\r\n")
                            break
                        c.sendall(b"250 ok\r\n")
        threading.Thread(target=sink, daemon=True).start()
        A._save(A.CFG, {"web": "", "mode": "yedek", "mail": [{"ip": P1, "helo": ""}, {"ip": P2, "helo": "mail2.ornek.com"}], "added": []})
        ipst = {i: {"pub": i, "here": True, "ptr_ok": True, "bad": False} for i in (P1, P2)}
        A._save(A.STATE, {"ts": 1, "ips": ipst, "spf": {"a.com": {"ok": [P1, P2], "rec": ""}, "b.com": {"ok": [P2], "rec": ""}}, "routes": {}, "default": ""})
        pc = TMP / "pf"
        (pc / "hostpanel").mkdir(parents=True)
        (TMP / "q").mkdir()
        (TMP / "data").mkdir()
        shutil.chown(TMP / "data", "postfix")
        _, _, lines = A.routing(())
        main, routes, _ = A.routing(["a.com", "b.com"])
        db = O._dbtype()
        (pc / "hostpanel/cikis").write_text("".join(f"@{d} {t}:\n" for d, t in routes.items()))
        subprocess.run(["postmap", f"{db}:{pc}/hostpanel/cikis"], check=True)
        (pc / "main.cf").write_text(f"compatibility_level = 2\nmyhostname = {H}\nmydestination =\ninet_interfaces = loopback-only\ninet_protocols = ipv4\nqueue_directory = {TMP}/q\n"
                                    f"data_directory = {TMP}/data\nsyslog_name = hptestpf\nrelayhost = [127.0.0.1]:{port}\nalias_maps =\nimport_environment = MAIL_CONFIG={pc}\n"
                                    f"default_transport = {main}\nsender_dependent_default_transport_maps = {db}:{pc}/hostpanel/cikis\n")
        keep = [x for x in O.MASTER_CF.format(sub="", out=lines).replace("pcre:", "regexp:").split("\n")]
        body, skip = [], False
        for x in keep:      # ağ dinleyicileri alınmaz
            if x and x[0] not in " #":
                skip = " inet " in x
            if not skip and "header_checks" not in x:
                body.append(x)
        (pc / "master.cf").write_text(re.sub(r"(pickup +unix.*?)60( +1 +pickup)", r"\g<1>1 \2", "\n".join(body)))      # saniyede bir baksın
        env = {"PATH": os.environ["PATH"], "MAIL_CONFIG": str(pc)}
        r = subprocess.run(["postfix", "-c", str(pc), "start"], capture_output=True, text=True, timeout=60, env=env)
        try:
            time.sleep(1)
            for d in ("a.com", "b.com"):
                subprocess.run(["sendmail", "-C", str(pc), "-f", f"kutu@{d}", "alici@example.com"], input=f"From: kutu@{d}\nSubject: t\n\nx\n", text=True, env=env, timeout=30, check=True)
            for _ in range(60):
                if len(seen) >= 2:
                    break
                time.sleep(0.25)
            check("gercek gonderim: her alan adi kendi IP'sinden ve adiyla cikar", sorted(seen) == [(P1, H, "kutu@a.com"), (P2, "mail2.ornek.com", "kutu@b.com")], (seen, r.stderr[-300:]))
        finally:
            subprocess.run(["postfix", "-c", str(pc), "stop"], capture_output=True, timeout=60, env=env)
            srv.close()
finally:
    shutil.rmtree(TMP, ignore_errors=True)
print("\nSONUC:", "HEPSI GECTI" if fails == 0 else f"{fails} HATA")
sys.stdout.flush()
os._exit(1 if fails else 0)
