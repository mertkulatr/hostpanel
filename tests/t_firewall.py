"""Güvenlik duvarı testleri: gerçek nft kuralları ayrı bir ağ alanında, gerçek nginx ayrı süreçte ve yerel portta çalışır.
Canlı kurallara, canlı nginx'e ve gerçek sitelere dokunmaz."""
import concurrent.futures as cf
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

W = Path(tempfile.mkdtemp(prefix="hp-fw-"))
os.chmod(W, 0o755)
NS, NC = "hpfwsrv", "hpfwcli"
os.environ.update(HP_FW_ROOT=str(W), HP_CONF_DIR=str(W / "conf"), HP_FW_LOGS=str(W / "logs/*.access.log"), HP_FW_NETNS=NS,
                  HP_LOCK=str(W / "kilit"))
(W / "conf").mkdir()
(W / "logs").mkdir()
sys.path.insert(0, os.environ.get("HP_T") or str(Path(__file__).resolve().parent.parent / "helper"))
import hp_firewall as fw  # noqa: E402

fails = 0
fw.Watcher.notify = staticmethod(lambda d, n: None)


def check(name, cond, info=""):
    global fails
    fails += not cond
    print(("ok   " if cond else "FAIL ") + name, "" if cond else info, flush=True)


def refused(name, fn, p, text):
    try:
        fn(p)
        check(name, False, "hata gelmedi")
    except fw.HelperError as e:
        check(name, text in str(e), e)


def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True)


def nets_clean():
    for n in (NS, NC):
        for p in sh(f"ip netns pids {n}").stdout.split():
            os.kill(int(p), 9)
        sh(f"ip netns del {n}")


SITES = [{"domain": "a.invalid"}, {"domain": "b.invalid"}]
fw.all_states = lambda: SITES
fw.load_site = lambda d: next(x for x in SITES if x["domain"] == d)
ngx = None
try:
    # ---------------- ağ katmanı ----------------
    nets_clean()
    r = sh(f"""set -e; ip netns add {NS}; ip netns add {NC}
ip link add hpfw0 netns {NS} type veth peer name hpfw1 netns {NC}
ip -n {NS} addr add 10.250.0.1/24 dev hpfw0; ip -n {NS} addr add fd00:250::1/48 dev hpfw0 nodad
ip -n {NC} addr add 10.250.0.2/24 dev hpfw1; ip -n {NC} addr add 10.250.0.3/24 dev hpfw1; ip -n {NC} addr add 10.250.0.4/24 dev hpfw1
ip -n {NC} addr add fd00:250::2/48 dev hpfw1 nodad
ip -n {NS} link set hpfw0 up; ip -n {NC} link set hpfw1 up; ip -n {NS} link set lo up""")
    check("deneme agi kuruldu", r.returncode == 0, r.stderr)
    srv = subprocess.Popen(["ip", "netns", "exec", NS, "python3", "-c", """
import socket,threading
def run(fam,a,p):
    s=socket.socket(fam); s.setsockopt(1,2,1); s.bind((a,p)); s.listen(1024); keep=[]
    while True: keep.append(s.accept()[0])
for fam,a in ((socket.AF_INET,'0.0.0.0'),(socket.AF_INET6,'fd00:250::1')):
    for p in (80,2222): threading.Thread(target=run,args=(fam,a,p)).start()
"""])

    def connect(src, n, port=80, dst="10.250.0.1", t=0.4):
        code = f"""
import socket
ok=0; keep=[]; fam=socket.AF_INET6 if ':' in '{dst}' else socket.AF_INET
import errno,select,time
ss=[]
for i in range({n}):
    s=socket.socket(fam); s.bind(('{src}',0)); s.setblocking(False); s.connect_ex(('{dst}',{port})); ss.append(s)
time.sleep({t})
print(sum(1 for s in ss if select.select([],[s],[],0)[1] and s.getsockopt(1,4)==0))
"""
        r = sh(f"ip netns exec {NC} python3 -c \"{code}\"")
        return int(r.stdout or -1)

    time.sleep(0.8)
    s = fw.load()
    fw.net_apply(s)
    check("kurallar yuklendi", fw.net_counters() == {"engelli": 0, "hiz": 0, "baglanti": 0, "bozuk": 0}, fw.net_counters())
    check("olagan ziyaretci baglanir", connect("10.250.0.2", 30) == 30)
    n = connect("10.250.0.2", 700)
    check("baglanti seli kesilir", 100 <= n <= 260, n)
    check("baska ziyaretci bu sirada etkilenmez", connect("10.250.0.3", 20) == 20)
    check("web disi porta (ssh) sinir uygulanmaz", connect("10.250.0.2", 400, 2222) == 400)
    c = fw.net_counters()
    check("kesilen baglanti sayilir", c["hiz"] + c["baglanti"] > 100, c)
    n = connect("fd00:250::2", 700, dst="fd00:250::1")
    check("ipv6 seli de kesilir", 100 <= n <= 260, n)
    fw.a_fw_list({"list": "deny", "op": "add", "net": "10.250.0.4", "note": "x"})
    check("engelli adres hicbir porta ulasamaz", connect("10.250.0.4", 3) == 0 and connect("10.250.0.4", 3, 2222) == 0)
    fw.a_fw_list({"list": "deny", "op": "del", "net": "10.250.0.4"})
    check("engel kalkinca ulasir", connect("10.250.0.4", 3) == 3)
    fw.a_fw_list({"list": "allow", "op": "add", "net": "10.250.0.4"})
    n = connect("10.250.0.4", 700, t=0.8)
    check("izinli adrese sinir uygulanmaz", n == 700, n)
    refused("izinli adres engellenemez", fw.a_fw_list, {"list": "deny", "op": "add", "net": "10.250.0.0/24"}, "izin listesinde")
    refused("kendi adresini engelleyemez", fw.a_fw_list, {"list": "deny", "op": "add", "net": "203.0.113.0/24", "client": "203.0.113.9"}, "kendini")
    fw.a_fw_list({"list": "deny", "op": "add", "net": "203.0.113.200", "client": "?"})
    check("istemci adresi bilinmese de engellenir", any(x["net"] == "203.0.113.200/32" for x in fw.load()["deny"]))
    refused("cok genis ag reddedilir", fw.a_fw_list, {"list": "deny", "op": "add", "net": "0.0.0.0/0"}, "genis")
    refused("cloudflare engellenemez", fw.a_fw_list, {"list": "deny", "op": "add", "net": "104.16.0.1"}, "engellenemez")
    refused("bozuk adres reddedilir", fw.a_fw_list, {"list": "deny", "op": "add", "net": "1.2.3.4; drop"}, "gecersiz")
    # iç içe geçen ağlar nft'de hata üretmemeli
    for x in ("192.0.2.0/24", "192.0.2.7", "192.0.0.0/16", "2001:db8::/32", "2001:db8::1"):
        fw.a_fw_list({"list": "deny", "op": "add", "net": x})
    out = sh(f"ip netns exec {NS} nft list set inet {fw.TABLE} deny4").stdout
    check("ic ice aglar birlesir", "192.0.0.0/16" in out and "192.0.2.7" not in out, out)
    fw.a_fw_trust({"ip": "198.51.100.7"})
    refused("yonetici adresi engellenemez", fw.a_fw_list, {"list": "deny", "op": "add", "net": "198.51.100.7"}, "yonetici")
    sh(f"ip netns exec {NS} nft delete table inet {fw.TABLE}")
    check("silinen tablo fark edilir", fw.net_counters() is None)
    fw.net_sync(fw.load())
    check("silinen tablo geri kurulur", fw.net_counters() is not None)

    # ---------------- nginx katmanı ----------------
    port = 18080
    (W / "www").mkdir()
    (W / "www/index.html").write_text("DURAGAN")
    fw.own_addresses = lambda: []
    st = fw.load()
    fw.rotate_token(st)
    fw.store(st)

    def servers():
        out = ""
        for d in ("a", "b"):
            out += f"""server {{ listen 127.0.0.1:{port}; server_name {d}.invalid www.{d}.invalid; root {W}/www;
 access_log {W}/logs/{d}.invalid.access.log; include {fw.CHALLENGE};
 location ~ \\.php$ {{ if ($hp_challenge) {{ rewrite ^ /.hp-challenge last; }} proxy_pass http://127.0.0.1:{port + 1}; }} }}
"""
        return out

    def ngx_conf():
        (W / "nginx.conf").write_text(f"""pid {W}/pid; error_log {W}/err.log; worker_processes 2; daemon off;
worker_rlimit_nofile 8192; events {{ worker_connections 4096; }}
http {{ include {fw.NGX_CONF}; {servers()}
server {{ listen 127.0.0.1:{port + 1}; access_log off; location / {{ return 200 "PHP $remote_addr"; }} }} }}
""")

    def reload():
        ngx_conf()
        r = sh(f"nginx -t -c {W}/nginx.conf")
        check("nginx ayari gecerli", r.returncode == 0, r.stderr)
        if ngx:
            ngx.send_signal(1)
            time.sleep(0.7)

    def get(host, path="/x.php", src="127.0.0.9", method="GET", headers=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5, source_address=(src, 0))
        try:
            c.request(method, path, headers={"Host": host, **(headers or {})})
            r = c.getresponse()
            return r.status, r.read().decode("utf-8", "replace")
        finally:
            c.close()

    def flood(host, src, n, **k):
        with cf.ThreadPoolExecutor(40) as ex:
            return [x[0] for x in ex.map(lambda _: get(host, src=src, **k), range(n))]
    fw.nginx_apply(st)
    reload()
    ngx = subprocess.Popen(["nginx", "-c", f"{W}/nginx.conf"], stderr=subprocess.DEVNULL)
    time.sleep(0.6)
    w = fw.Watcher()
    w.tick()
    check("olagan ziyaretci sayfayi alir", get("a.invalid")[0] == 200)
    res = flood("a.invalid", "127.0.0.20", 600)
    check("istek seli 429 alir", res.count(429) > 200 and res.count(200) >= 200, (res.count(200), res.count(429)))
    check("selde baska ziyaretci sayfayi alir", get("a.invalid", src="127.0.0.21")[0] == 200)
    res = flood("a.invalid", "127.0.0.1", 600)
    check("sunucunun kendisine sinir yok", set(res) == {200}, set(res))
    res = flood("a.invalid", "127.0.0.22", 40, path="/wp-login.php", method="POST")
    check("wp-login denemesi yavaslatilir", 8 <= res.count(200) <= 14, res.count(200))
    c1 = get("a.invalid", headers={"CF-Connecting-IP": "9.9.9.9"})[1]
    check("sahte cloudflare basligi yok sayilir", "9.9.9.9" not in c1, c1)

    # otomatik engel: 127.* geri dongu sayildigindan gunluge dis adres yazilir
    def log(site, ip, code, n):
        with open(W / f"logs/{site}.access.log", "a") as fh:
            fh.write(f'{ip} - - [28/Dec/2026:10:00:00 +0300] "GET /x.php HTTP/1.1" {code} 10 "-" "x"\n' * n)
    log("a.invalid", "203.0.113.50", 429, 80)
    log("a.invalid", "203.0.113.51", 200, 80)
    log("a.invalid", "198.51.100.7", 429, 200)
    log("a.invalid", "2001:4860:1:2::abcd", 429, 80)
    s = w.tick()
    check("asiri istek gonderen engellenir", "203.0.113.50/32" in s["auto"], s["auto"])
    check("ipv6 saldirgan /64 olarak engellenir", "2001:4860:1:2::/64" in s["auto"], s["auto"])
    check("olagan ziyaretci engellenmez", "203.0.113.51/32" not in s["auto"])
    check("yonetici adresi otomatik engellenmez", "198.51.100.7/32" not in s["auto"])
    out = sh(f"ip netns exec {NS} nft list set inet {fw.TABLE} deny4").stdout
    check("otomatik engel ag kuralina yazildi", "203.0.113.50" in out, out)
    first = s["auto"]["203.0.113.50/32"] - time.time()
    s = w.tick(now=time.time() + 700)
    check("sure dolunca engel kalkar", "203.0.113.50/32" not in s["auto"])
    log("a.invalid", "203.0.113.50", 429, 80)
    s = w.tick()
    check("yinelenen saldirgan daha uzun engellenir", s["auto"]["203.0.113.50/32"] - time.time() > first * 3)
    fw.a_fw_list({"list": "deny", "op": "del", "net": "203.0.113.50"})
    check("otomatik engel elle kaldirilir", "203.0.113.50/32" not in fw.load()["auto"])

    # dagitik saldiri: cok adres, hicbiri tek basina siniri asmiyor
    for _ in range(3):
        for i in range(200):
            log("a.invalid", f"100.64.{i}.1", 200, 6)
        s = w.tick()
    check("dagitik saldiri fark edilir", list(s["sites"]) == ["a.invalid"], s["sites"])
    reload()
    code, page = get("a.invalid", src="127.0.0.30")
    check("saldiridaki site dogrulama sayfasi verir", code == 503 and "doğrulanıyor" in page and "hp_ok=" in page, (code, page[:200]))
    check("oteki site etkilenmez", get("b.invalid", src="127.0.0.30")[0] == 200)
    check("duragan dosya dogrulanmaz", get("a.invalid", "/index.html", src="127.0.0.30")[1] == "DURAGAN")
    check("POST (odeme bildirimi) dogrulanmaz", get("a.invalid", src="127.0.0.30", method="POST")[0] == 200)
    check("dogrulama sayfasi dogrudan acilamaz", get("a.invalid", "/.hp-challenge", src="127.0.0.30")[0] == 404)
    tok = fw.load()["tokens"][0]
    check("belirtec sayfada duz yazmaz", tok not in page and tok[::-1] in page)
    check("dogrulanan tarayici sayfayi alir", get("a.invalid", src="127.0.0.30", headers={"Cookie": f"hp_ok={tok}"})[0] == 200)
    check("yanlis cerez gecmez", get("a.invalid", src="127.0.0.30", headers={"Cookie": "hp_ok=1"})[0] == 503)
    now = time.time()
    w.tick(now=now)
    s = w.tick(now=now + fw.CALM + 60)
    check("sakinlesince dogrulama kalkar", s["sites"] == {}, s["sites"])
    for m, want in (("on", 503), ("off", 200), ("auto", 200)):
        fw.a_fw_set({"mode": m, "level": "normal"})
        reload()
        check(f"kip {m}", get("b.invalid", src="127.0.0.31")[0] == want)
        check(f"kip {m} ag kurallari", (fw.net_counters() is None) == (m == "off"))
    refused("gecersiz kip", fw.a_fw_set, {"mode": "x", "level": "normal"}, "gecersiz")
    for lv in fw.LEVELS:
        fw.a_fw_set({"mode": "auto", "level": lv})
        reload()
    refused("gecersiz port", fw.a_fw_port, {"op": "open", "port": "80;ls", "proto": "tcp"}, "port")
    refused("ters port araligi", fw.a_fw_port, {"op": "open", "port": "300:200", "proto": "tcp"}, "port")
    # ufw ciktisi
    fw.ROOT, real = "", fw.run
    fw.run = lambda cmd, **k: ((0, "port 22\n") if cmd[0] == "sshd" else (0, "Status: active\n22/tcp  ALLOW  Anywhere  # SSH\n8080/tcp  ALLOW  "
                                                                              "10.0.0.0/8\n22/tcp (v6)  ALLOW  Anywhere (v6)  # SSH\n") if cmd[1] == "status" else (0, ""))
    ps = fw.ports()
    check("ufw kurallari okunur", [(p["port"], p["src"], p["locked"]) for p in ps] == [("22", "", True), ("8080", "10.0.0.0/8", False)], ps)
    refused("ssh portu kapatilamaz", fw.a_fw_port, {"op": "close", "port": "22", "proto": "tcp"}, "kapatilamaz")
    fw.a_fw_port({"op": "close", "port": "8080", "proto": "tcp", "src": "10.0.0.0/8"})
    fw.run, fw.ROOT = real, str(W)
finally:
    if ngx:
        ngx.terminate()
        ngx.wait()
    nets_clean()
    shutil.rmtree(W, ignore_errors=True)
print()
print("SONUC:", "HEPSI GECTI" if not fails else f"{fails} HATA")
sys.exit(1 if fails else 0)
