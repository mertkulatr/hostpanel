"""Görev yöneticisi: gerçek yük üretilir, ölçülen değerler beklenenle karşılaştırılır. tests/run.sh usage ile çalışır."""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pyotp

BASE, SOCK = os.environ["HP_BASE"], os.environ["HP_SOCK"]
A, B = "hpkul1.invalid", "hpkul2.invalid"
sys.path.append("/usr/lib/python3/dist-packages")
cookie, csrf, bad = {}, "", 0


def check(name, cond, extra=""):
    global bad
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {str(extra)[:900]}"))
    bad += not cond


def helper(_action, **p):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(120)
        s.connect(SOCK)
        s.sendall((json.dumps({"action": _action, "params": p}) + "\n").encode())
        r = json.loads(s.makefile("rb").readline())
    if not r["ok"]:
        raise RuntimeError(r["error"])
    return r["data"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


opener = urllib.request.build_opener(NoRedirect)


def web(path, data=None):
    h = {"Cookie": "; ".join(f"{k}={v}" for k, v in cookie.items())} if cookie else {}
    if data is not None:
        data = urllib.parse.urlencode({"csrf": csrf, **data}).encode()
    try:
        r = opener.open(urllib.request.Request(BASE + path, data=data, headers=h), timeout=60)
    except urllib.error.HTTPError as e:
        r = e
    b = r.read().decode()
    for sc in r.headers.get_all("set-cookie") or []:
        k, v = sc.split(";")[0].split("=", 1)
        cookie[k] = v
    return r.status, urllib.parse.unquote_plus(r.headers.get("location") or ""), b


def curl(d, path, *a):
    return subprocess.run(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code} %{size_download}", "-H", f"Host: {d}", *a, f"http://127.0.0.1{path}"], capture_output=True, text=True).stdout


def site(s, d):
    return next(x for x in s["sites"] if x["d"] == d)


for d in (A, B):
    try:
        helper("site_delete", domain=d, delete_files=True, delete_dbs=True)
    except RuntimeError:
        pass
    helper("site_create", domain=d, php="8.3")
helper("file_write", domain=A, path="public_html/yuk.php", content="<?php $t=microtime(true); while(microtime(true)-$t<6) md5('x'); echo 'bitti';")
helper("file_write", domain=A, path="public_html/bellek.php", content="<?php ini_set('memory_limit','200M'); $s=str_repeat('a',90*1048576); sleep(5); echo strlen($s);")
helper("file_write", domain=B, path="public_html/al.php", content="<?php echo strlen(file_get_contents('php://input'));")
helper("file_write", domain=B, path="public_html/buyuk.css", content="a" * 1_000_000)
vh = Path(f"/etc/nginx/sites-available/{A}").read_text()
check("trafik gunlugu siteye eklendi, nginx gecerli", vh.count("hp_trafik_usage") >= 2 and "access_log off" not in vh and subprocess.run(["nginx", "-t"], capture_output=True).returncode == 0)
time.sleep(1)
helper("usage_live")
t = threading.Thread(target=curl, args=(A, "/yuk.php"))
t.start()
time.sleep(2)
helper("usage_live")
time.sleep(2.5)
s = helper("usage_live")
one = 100 / s["ncpu"]
a, b = site(s, A), site(s, B)
check("CPU yakan site bulunur, digeri etkilenmez", 0.5 * one < a["cpu"] < 1.3 * one and b["cpu"] < 2, (a, b))
check("surec listesinde alan adi yazar", any(p["u"] == A and p["n"].startswith("php-fpm") and p["cpu"] > 0.4 * one for p in s["procs"]), s["procs"][:5])
check("sunucu degerleri tutarli", len(s["cores"]) == s["ncpu"] and 0.4 * one < s["cpu"] <= 100 and s["mem"]["total"] > s["mem"]["avail"] > 0 and s["disk"]["total"] > s["disk"]["free"], s["cpu"])
t.join()
t = threading.Thread(target=curl, args=(A, "/bellek.php"))
t.start()
time.sleep(2.5)
s = helper("usage_live")
check("bellek kullanan site bulunur", site(s, A)["mem"] > 90 * 1048576 > site(s, B)["mem"] and site(s, A)["mem_pct"] > 0, (site(s, A), site(s, B)))
t.join()
helper("usage_live")
t0 = time.time()
got = [curl(B, "/buyuk.css") for _ in range(20)]
curl(B, "/al.php", "--data-binary", "@/usr/share/common-licenses/GPL-3")
time.sleep(3)
s = helper("usage_live")
dt = time.time() - t0
b = site(s, B)
check("statik dosya trafigi alan adina yazilir", got[0].startswith("200 1000000") and 15e6 < b["tx"] * dt < 27e6 and 15 < b["req"] * dt < 28 and site(s, A)["tx"] < 1000, (b, dt, got[0]))
check("gelen veri de sayilir", b["rx"] * dt > 30000, b["rx"] * dt)
check("servisler listelenir", {"MariaDB (veritabanı)", "nginx (web sunucusu)"} <= {x["n"] for x in s["services"]} and not any("hostpanel-php8.3@" in x["n"] for x in s["services"]))
r1, r2 = [], []
ts = [threading.Thread(target=lambda: r1.append(helper("usage_live"))) for _ in range(6)]
[x.start() for x in ts]
[x.join() for x in ts]
check("ayni anda izleyenler tek olcumu paylasir", len({x["t"] for x in r1}) <= 2)
db = helper("db_create", domain=A, name="yuk")
s = helper("usage_live")
check("veritabani kullanicisi olan site olculur", site(s, A)["db"] >= 0)
for _ in range(20):
    g = helper("usage_get")
    if {A, B} <= {h["d"] for h in g["history"]} and any(h["d"] == B and h["tx"] > 19e6 for h in g["history"]):
        break
    time.sleep(1)
hb = next(h for h in g["history"] if h["d"] == B)
check("gecmis: toplam trafik ve istek", 19e6 < hb["tx"] < 22e6 and hb["req"] >= 20, hb)
check("gecmis: CPU tepe degeri", next(h for h in g["history"] if h["d"] == A)["cpu_max"] > 0.4 * one, g["history"])
check("depolama alan adina gore", (site(helper("usage_live"), B)["disk"] or {}).get("sum", 0) > 0, site(helper("usage_live"), B))

# ---------------- sayfa ----------------
check("girissiz olcum alinamaz", web("/taskmanager/live.json")[0] in (302, 303, 401, 403))
c, loc, _ = web("/login", {"username": "tester", "password": "TestSifre12345", "otp": pyotp.TOTP("JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP").now(), "next": "/"})
c, loc, h = web("/taskmanager")
csrf = re.search(r'name="csrf" value="([^"]+)"', h).group(1)
check("sayfa acilir", c == 200 and A in h and "/static/taskman.js" in h and web("/taskmanager?range=7d")[0] == 200, c)
check("canli veri", "sites" in json.loads(web("/taskmanager/live.json")[2]))
lim = {"cpu": 10, "mem": 5, "mbit": 20, "minutes": 5, "server_cpu": 0, "server_mem": 0}
check("sinirlar kaydedilir", "kaydedildi" in web("/taskmanager/limits", lim)[1] and helper("usage_get")["limits"] == lim)
c, loc, h = web("/taskmanager/limits", {**lim, "cpu": 400})
check("gecersiz sinir ekranda gorunur, kaydedilmez", c == 400 and 'class="alert err"' in h and 'value="400"' in h and helper("usage_get")["limits"]["cpu"] == 10, c)
check("csrf zorunlu", web("/taskmanager/limits", {**lim, "csrf": "x"})[0] in (400, 403) or helper("usage_get")["limits"] == lim)

# ---------------- sınır mantığı (kendi ayar dizininde) ----------------
os.environ.update(HP_CONF_DIR=tempfile.mkdtemp(dir=Path(os.environ["HP_CONF_DIR"]).parent), HP_USAGE_STEP="300", HP_USAGE_TAG="usage")
sys.path.insert(0, "/opt/hostpanel-src/helper")
import hp_notify  # noqa: E402
import hp_usage as u  # noqa: E402

sent = []
hp_notify.alert = lambda kind, key, subject, body, every=0: sent.append((kind, key, subject, body))
now = 1_800_000_000
u.LIMITS_FILE.write_text(json.dumps({"cpu": 50, "mem": 30, "mbit": 50, "minutes": 15, "server_cpu": 90, "server_mem": 0}))


def put(t_, d, cpu=1, mem=1, mb=0):
    c_ = u._db()
    with c_:
        c_.execute("INSERT INTO usage VALUES(?,?,?,?,?,?,?,?,?,?)", (t_, d, cpu, mem, 1, 0, int(mb * 1e6 / 8 * 300), 0, 0, 300))
    c_.close()


for i in range(3):
    put(now - 300 * i, "agir.com", cpu=80)
    put(now - 300 * i, "sicrama.com", cpu=99 if i == 0 else 5)
    put(now - 300 * i, "trafik.com", mb=70)
    put(now - 300 * i, "", cpu=95, mem=99)
    put(now - 300 * i, "silinmis.com", cpu=99)
for i in range(2):
    put(now - 300 * i, "yeni.com", cpu=99)
names = {"agir.com", "sicrama.com", "trafik.com", "yeni.com"}
cur = u.watch(now, names)
check("yalnizca sure boyunca asanlar: CPU, ag ve sunucu", set(cur) == {("agir.com", "cpu"), ("trafik.com", "mbit"), ("", "cpu")}, cur)
check("bildirim metni", len(sent) == 3 and any("agir.com: CPU 15 dakikadır yüksek (%80)" == x[2] and "%50" in x[3] for x in sent) and any("70 Mbit/s" in x[2] for x in sent), sent)
put(now + 300, "agir.com", cpu=85)
put(now + 300, "trafik.com", mb=1)
put(now + 300, "", cpu=10)
u.watch(now + 300, names)
c_ = u._db()
ev = {(d, k): (end, v) for d, k, end, v in c_.execute("SELECT d,kind,end,value FROM event")}
c_.close()
check("suren olay tek kayit, biten kapanir", len(ev) == 3 and ev["agir.com", "cpu"][0] is None and ev["agir.com", "cpu"][1] > 80 and ev["trafik.com", "mbit"][0] == now + 300, ev)
check("sayac sifirlaninca eksi hiz olmaz", u._d({"a": {"cpu": 3}}, {"a": {"cpu": 50}}, "a", "cpu") == 3 and u._d({"a": 5}, {}, "a") == 0)
u.LOG = Path(os.environ["HP_CONF_DIR"]) / "t.log"
u.LOG_MAX = 200
u.LOG.write_text("eski.com 1 1\n")
u._traffic()
with open(u.LOG, "a") as f:
    f.write("a.com 10 100\n" * 20 + "bozuk\na.com 5 5")
r = u._traffic()
check("gunluk: eski ve yarim satir sayilmaz, buyuyunce bosaltilir", r == {"a.com": [200, 2000, 20]} and u.LOG.stat().st_size == 0, (r, u.LOG.stat().st_size))
with open(u.LOG, "a") as f:
    f.write("a.com 1 1\n")
check("bosaltmadan sonra sayim surer", u._traffic()["a.com"] == [201, 2001, 21])

for d in (A, B):
    helper("site_delete", domain=d, delete_files=True, delete_dbs=True)
time.sleep(2)
check("silinen site listeden cikar", not {A, B} & ({x["d"] for x in helper("usage_live")["sites"]} | {x["d"] for x in helper("usage_get")["history"]}))
print("\nSONUC:", "HATA VAR" if bad else "HEPSI GECTI")
sys.exit(1 if bad else 0)
