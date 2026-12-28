"""Güvenlik duvarı: ağ katmanı (nftables), nginx hız sınırları, otomatik engelleme ve sitelere tarayıcı doğrulaması.

Ağ kuralları kendi tablosundadır (inet hostpanel_fw) ve yalnızca paket düşürür: ufw, fail2ban ve Docker kurallarına
dokunmaz, onların kapattığı bir şeyi açmaz. Docker'a yönlenen bağlantıları da görmek için prerouting'de çalışır.
Durum firewall.json'dadır; açılışta ve tablo dışarıdan silinirse yeniden kurulur.
"""
import glob
import ipaddress
import json
import os
import re
import secrets
import threading
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path

from hp_core import (
    CONFIG_LOCK, NGX_AVAIL, STATE_ROOT, HelperError, all_states, atomic, check_domain, check_int, load as load_site, run,
)

ROOT = os.environ.get("HP_FW_ROOT", "")       # testler: dosyalar buraya yazılır, canlı servislere dokunulmaz
NETNS = os.environ.get("HP_FW_NETNS", "")     # testler: nft bu ağ alanında çalışır
LOGS = os.environ.get("HP_FW_LOGS", "/var/log/nginx/*.access.log")
STATE = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT))) / "firewall.json"
NGX_CONF = Path(f"{ROOT}/etc/nginx/conf.d/hostpanel-fw.conf")
CHALLENGE = Path(f"{ROOT}/etc/nginx/hostpanel/challenge.conf")
SYSCTL = Path("/etc/sysctl.d/90-hostpanel-fw.conf")
TABLE = "hostpanel_fw"
PORTS = "80, 443, 25, 465, 587, 993, 995"
MODES = ("off", "auto", "on")
# istek/sn, ani istek payı, eşzamanlı istek (nginx) | yeni bağlantı/sn, pay, açık bağlantı (ağ) | site saldırı eşiği istek/sn
LEVELS = {
    "low": (60, 400, 300, 100, 400, 500, 300),
    "normal": (30, 200, 150, 50, 200, 250, 150),
    "high": (15, 100, 80, 25, 100, 120, 60),
}
BAN_STEPS = (600, 3600, 6 * 3600, 86400)
BAN_HITS, BAN_WINDOW = 60, 30      # bu kadar saniyede bu kadar reddedilen istek -> ağdan engel
CALM = 600                         # site bu kadar süre sakin kalınca doğrulama kalkar
MAX_AUTO = 20000
TICK = 5
# https://www.cloudflare.com/ips-v4 ve ips-v6: bağlantılar bu adreslerden gelir, gerçek ziyaretçi başlıktadır
CLOUDFLARE = """173.245.48.0/20 103.21.244.0/22 103.22.200.0/22 103.31.4.0/22 141.101.64.0/18 108.162.192.0/18
190.93.240.0/20 188.114.96.0/20 197.234.240.0/22 198.41.128.0/17 162.158.0.0/15 104.16.0.0/13 104.24.0.0/14
172.64.0.0/13 131.0.72.0/22 2400:cb00::/32 2606:4700::/32 2803:f800::/32 2405:b500::/32 2405:8100::/32 2a06:98c0::/29
2c0f:f248::/32""".split()
CF_NETS = [ipaddress.ip_network(x) for x in CLOUDFLARE]

_LOCK = threading.RLock()
_LIVE = {"rps": 0, "sites": {}, "top": [], "error": "", "ts": 0}


# ---------------- durum ----------------

def load():
    try:
        s = json.loads(STATE.read_text())
    except (OSError, ValueError):
        s = {}
    base = {"mode": "auto", "level": "normal", "allow": [], "deny": [], "auto": {}, "trust": {}, "sites": {},
            "events": [], "strikes": {}, "tokens": [], "token_ts": 0}
    base.update({k: v for k, v in s.items() if k in base})
    if base["mode"] not in MODES:
        base["mode"] = "auto"
    if base["level"] not in LEVELS:
        base["level"] = "normal"
    return base


def store(s):
    s["events"] = s["events"][-200:]
    atomic(STATE, json.dumps(s), 0o600)


def event(s, kind, text):
    s["events"].append({"ts": int(time.time()), "kind": kind, "text": text[:300]})


def check_net(v):
    try:
        n = ipaddress.ip_network(str(v).strip(), strict=False)
    except ValueError:
        raise HelperError("gecersiz IP adresi veya ag (ornek: 203.0.113.5 ya da 203.0.113.0/24)")
    if n.version == 6 and n.network_address.ipv4_mapped:
        raise HelperError("IPv4 adresini duz yaz")
    if n.prefixlen < (8 if n.version == 4 else 24):
        raise HelperError("bu ag cok genis")
    return n


def show(n):
    n = ipaddress.ip_network(n)
    return str(n.network_address) if n.prefixlen == n.max_prefixlen else str(n)


def client_net(ip):
    """Engellenecek birim: IPv4'te adres, IPv6'da /64 (saldırgan aynı /64 içinde adres değiştirebilir)."""
    a = ipaddress.ip_address(ip)
    return ipaddress.ip_network(f"{ip}/{32 if a.version == 4 else 64}", strict=False)


def allowed_nets(s):
    now = time.time()
    return [ipaddress.ip_network(x["net"]) for x in s["allow"]] + [client_net(ip) for ip, t in s["trust"].items() if t > now]


def denied_nets(s):
    now = time.time()
    return ([ipaddress.ip_network(x["net"]) for x in s["deny"] if not x["until"] or x["until"] > now]
            + [ipaddress.ip_network(n) for n, t in s["auto"].items() if t > now])


def inside(net, nets):
    return any(n.version == net.version and net.overlaps(n) for n in nets)


# ---------------- ağ katmanı ----------------

def nft(script=None, *args):
    cmd = (["ip", "netns", "exec", NETNS] if NETNS else []) + ["nft", *(args or ("-f", "-"))]
    if ROOT and not NETNS:
        return 0, ""
    return run(cmd, timeout=30, input=script)


def _elements(nets, v):
    c = [str(n) for n in ipaddress.collapse_addresses([n for n in nets if n.version == v])]
    return ", ".join(c)


def _sets(s):
    return {f"{name}{v}": _elements(nets, v)
            for name, nets in (("allow", allowed_nets(s)), ("deny", denied_nets(s))) for v in (4, 6)}


def nft_table(s):
    _, _, _, rate, burst, conn, _ = LEVELS[s["level"]]
    out = [f"table inet {TABLE}", f"delete table inet {TABLE}", f"table inet {TABLE} {{"]
    out += [f"  counter {c} {{ }}" for c in ("engelli", "hiz", "baglanti", "bozuk")]
    sets = _sets(s)
    sets.update({f"cdn{v}": _elements(CF_NETS, v) for v in (4, 6)})
    for name, el in sets.items():
        typ = "ipv4_addr" if name.endswith("4") else "ipv6_addr"
        out.append(f"  set {name} {{ type {typ}; flags interval; " + (f"elements = {{ {el} }} " if el else "") + "}")
    for v, typ in ((4, "ipv4_addr"), (6, "ipv6_addr")):
        out += [f"  set rate{v} {{ type {typ}; size 131072; flags dynamic, timeout; timeout 1m; }}",
                f"  set conn{v} {{ type {typ}; size 131072; flags dynamic; }}"]
    src4, src6 = "ip saddr", "ip6 saddr and ffff:ffff:ffff:ffff::"
    out += [
        "  chain web {",
        "    ip saddr @cdn4 return", "    ip6 saddr @cdn6 return"]
    for fam, key, v in (("ipv4", src4, 4), ("ipv6", src6, 6)):
        out += [f"    meta nfproto {fam} add @rate{v} {{ {key} limit rate over {rate}/second burst {burst} packets }} counter name hiz drop",
                f"    meta nfproto {fam} add @conn{v} {{ {key} ct count over {conn} }} counter name baglanti drop"]
    out += [
        "  }",
        "  chain giris {",
        "    type filter hook prerouting priority -150; policy accept;",
        '    iifname "lo" return',
        "    ip saddr @allow4 return", "    ip6 saddr @allow6 return",
        "    ip saddr @deny4 counter name engelli drop", "    ip6 saddr @deny6 counter name engelli drop",
        "    fib daddr type != local return",
        "    tcp flags & (fin|syn) == (fin|syn) counter name bozuk drop",
        "    tcp flags & (syn|rst) == (syn|rst) counter name bozuk drop",
        "    tcp flags & (fin|syn|rst|ack|urg|psh) == 0x0 counter name bozuk drop",
        f"    tcp dport {{ {PORTS} }} ct state new jump web",
        "  }", "}"]
    return "\n".join(out) + "\n"


def net_apply(s):
    """Tabloyu baştan kurar (tek işlemde; arada korumasız an yoktur). Kapalıysa siler."""
    if s["mode"] == "off":
        nft(f"table inet {TABLE}\ndelete table inet {TABLE}\n")
        return
    rc, out = nft(nft_table(s))
    if rc:
        raise HelperError(f"ag kurallari yuklenemedi: {out[-400:]}")


def net_sync(s):
    """Yalnızca izin/engel listelerini yeniler; sayaçlar ve hız ölçümü sıfırlanmaz."""
    if s["mode"] == "off":
        return
    lines = []
    for name, el in _sets(s).items():
        lines.append(f"flush set inet {TABLE} {name}")
        if el:
            lines.append(f"add element inet {TABLE} {name} {{ {el} }}")
    rc, out = nft("\n".join(lines) + "\n")
    if rc:
        net_apply(s)   # tablo dışarıdan silinmiş olabilir


def net_counters():
    rc, out = nft(None, "-j", "list", "counters", "table", "inet", TABLE)
    res = {"engelli": 0, "hiz": 0, "baglanti": 0, "bozuk": 0}
    if rc or not out:
        return None if rc else res
    try:
        for x in json.loads(out).get("nftables", []):
            if "counter" in x:
                res[x["counter"]["name"]] = x["counter"]["packets"]
    except (ValueError, KeyError):
        pass
    return res


# ---------------- nginx katmanı ----------------

CHALLENGE_PAGE = """<!doctype html><html lang=tr><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>
<title>Tarayıcın doğrulanıyor</title><style>body{{font:16px system-ui,sans-serif;display:grid;place-items:center;min-height:90vh;
margin:0;padding:20px;text-align:center;background:#f5f6fb;color:#1d2433}}@media(prefers-color-scheme:dark){{body{{background:#0f1420;
color:#e6e9f2}}}}</style><div><h1 style='font-size:22px'>Tarayıcın doğrulanıyor</h1><p id=m>Bu site şu an yoğun istek alıyor.
Birkaç saniye içinde kendiliğinden açılacak.</p><noscript>Devam etmek için JavaScript açık olmalı.</noscript></div>
<script>(function(){{var n=0;try{{n=+sessionStorage.hpn||0;sessionStorage.hpn=n+1}}catch(e){{}}
if(n>4){{document.getElementById('m').textContent='Doğrulanamadı. Çerezlere izin verip sayfayı yenile.';
try{{sessionStorage.hpn=0}}catch(e){{}}return}}
document.cookie='hp_ok='+'{rev}'.split('').reverse().join('')+';path=/;max-age=43200;samesite=lax';
setTimeout(function(){{location.reload()}},600+n*1500)}})()</script></html>"""


def _has_directive(name):
    """Yönetici aynı ayarı kendi dosyasında vermişse bizimki yazılmaz (nginx yinelenen ayarı hata sayar)."""
    if ROOT:
        return False
    for f in ["/etc/nginx/nginx.conf", *glob.glob("/etc/nginx/conf.d/*.conf")]:
        if f == str(NGX_CONF):
            continue
        try:
            if re.search(rf"^\s*{name}\s", Path(f).read_text(errors="replace"), re.M):
                return True
        except OSError:
            pass
    return False


def own_addresses():
    rc, out = run(["ip", "-j", "addr"], timeout=10)
    try:
        return [a["local"] for i in json.loads(out) for a in i.get("addr_info", [])
                if a.get("scope") == "global" and not ipaddress.ip_address(a["local"]).is_link_local]
    except (ValueError, KeyError):
        return []


def site_names(d):
    try:
        st = load_site(d)
    except HelperError:
        return []
    return [d, f"www.{d}"] + [a["name"] for a in st.get("aliases", []) if a["mode"] == "serve"]


def nginx_text(s):
    req, burst, conn, *_ = LEVELS[s["level"]]
    on = s["mode"] != "off"
    out = ["# Hostpanel guvenlik duvari tarafindan uretilir; elle duzenleme"]
    if not _has_directive("real_ip_header"):
        out += [f"set_real_ip_from {n};" for n in CLOUDFLARE] + ["real_ip_header CF-Connecting-IP;"]
    nets = {"127.0.0.1/32", "::1/128"} | {str(ipaddress.ip_network(x)) for x in own_addresses()}
    nets |= {str(n) for n in allowed_nets(s)}
    out += ["geo $hp_allow {", "    default 0;", *[f"    {n} 1;" for n in sorted(nets)], "}"]
    # IPv6'da sınır /64 ağ başınadır
    out += ["map $remote_addr $hp_net {", "    default $binary_remote_addr;",
            '    "~^(?<hp_p>[0-9a-f]+:[0-9a-f]+:[0-9a-f]+:[0-9a-f]+):" $hp_p;', "}",
            "map $hp_allow $hp_lim {", "    default $hp_net;", '    1 "";', "}",
            'map "$request_method:$uri" $hp_lim_login {', '    default "";',
            '    "~^POST:.*/(?:wp-login|xmlrpc)\\.php$" $hp_lim;', "}"]
    if on:
        out += [f"limit_req_zone $hp_lim zone=hp_all:20m rate={req}r/s;",
                "limit_req_zone $hp_lim_login zone=hp_wplogin:5m rate=20r/m;",
                "limit_conn_zone $hp_lim zone=hp_conn:20m;",
                f"limit_req zone=hp_all burst={burst} nodelay;", "limit_req zone=hp_wplogin burst=10 nodelay;",
                f"limit_conn hp_conn {conn};"]
        out += [f"{k} {v};" for k, v in (("limit_req_status", 429), ("limit_conn_status", 429),
                                         ("limit_req_log_level", "notice"), ("limit_conn_log_level", "notice"),
                                         ("client_header_timeout", "15s"), ("reset_timedout_connection", "on"))
                if not _has_directive(k)]
    names = sorted({n for d in s["sites"] for n in site_names(d)}) if s["mode"] == "auto" else []
    out += ["map $cookie_hp_ok $hp_cookie {", "    default 0;", *[f'    "{t}" 1;' for t in s["tokens"]], "}",
            "map $host $hp_attack {", f"    default {1 if s['mode'] == 'on' else 0};", *[f"    {n} 1;" for n in names], "}",
            # yalnızca sayfa açılışları doğrulanır; POST (ödeme bildirimi vb.) hız sınırıyla korunur
            'map "$hp_attack$hp_allow$hp_cookie$request_method" $hp_challenge {', "    default 0;",
            '    "100GET" 1;', '    "100HEAD" 1;', "}"]
    return "\n".join(out) + "\n"


def challenge_text(s):
    page = CHALLENGE_PAGE.format(rev=(s["tokens"][0] if s["tokens"] else "")[::-1]).replace("\n", " ")
    return ("# Hostpanel guvenlik duvari tarafindan uretilir\nlocation = /.hp-challenge {\n    internal;\n"
            "    default_type text/html;\n    charset utf-8;\n    add_header Cache-Control no-store always;\n"
            "    add_header Retry-After 10 always;\n"
            '    return 503 "' + page.replace('"', '\\"') + '";\n}\n')


def rotate_token(s):
    if not s["tokens"] or time.time() - s["token_ts"] > 12 * 3600:
        s["tokens"] = [secrets.token_hex(16)] + s["tokens"][:1]
        s["token_ts"] = int(time.time())


def nginx_apply(s):
    new = {NGX_CONF: nginx_text(s), CHALLENGE: challenge_text(s)}
    with CONFIG_LOCK:
        old = {f: f.read_text() if f.exists() else None for f in new}
        if old == new:
            return False
        for f, t in new.items():
            f.parent.mkdir(parents=True, exist_ok=True)
            atomic(f, t)
        if ROOT:
            return True
        rc, out = run(["nginx", "-t"])
        if rc:
            for f, t in old.items():
                f.unlink(missing_ok=True) if t is None else atomic(f, t)
            raise HelperError(f"nginx sinirlari uygulanamadi, eskisi geri yuklendi: {out[-400:]}")
        run(["systemctl", "reload", "nginx"])
    return True


def nginx_refresh():
    """Son durumu uygular. _LOCK tutulmadan çağrılır: uzun süren bir işlem (ör. sertifika) CONFIG_LOCK'u tutarken
    ağ engelleri ve panele giriş beklemesin."""
    with CONFIG_LOCK:
        nginx_apply(load())


def tune():
    """Selde ilk tükenen sınırları yükseltir: nginx bağlantı sayısı ve çekirdek SYN kuyruğu. Yüksek değerler düşürülmez."""
    if ROOT:
        return
    want = {"net.ipv4.tcp_syncookies": 1, "net.ipv4.tcp_max_syn_backlog": 8192, "net.core.somaxconn": 4096}
    lines = []
    for k, v in want.items():
        rc, out = run(["sysctl", "-n", k])
        if rc == 0 and out.strip().isdigit() and (int(out) < v or SYSCTL.exists() and k in SYSCTL.read_text()):
            lines.append(f"{k} = {max(v, int(out))}")
    lines += ["net.ipv4.tcp_synack_retries = 3"]
    text = "# Hostpanel guvenlik duvari\n" + "\n".join(lines) + "\n"
    if not SYSCTL.exists() or SYSCTL.read_text() != text:
        atomic(SYSCTL, text)
        run(["sysctl", "-q", "-p", str(SYSCTL)])
    conf, extra = Path("/etc/nginx/nginx.conf"), Path("/etc/nginx/modules-enabled/99-hostpanel.conf")
    with CONFIG_LOCK:
        old = conf.read_text()
        m = re.search(r"worker_connections\s+(\d+)\s*;", old)
        text = old[:m.start()] + "worker_connections 8192;" + old[m.end():] if m and int(m.group(1)) < 8192 else old
        limits = "worker_rlimit_nofile" not in old and extra.parent.is_dir() and not extra.exists() \
            and "modules-enabled/" in old
        if text == old and not limits:
            return
        if text != old:
            atomic(conf, text)
        if limits:
            atomic(extra, "# Hostpanel: baglanti sayisina yetecek dosya siniri\nworker_rlimit_nofile 65535;\n")
        rc, _ = run(["nginx", "-t"])
        if rc:
            atomic(conf, old)
            if limits:
                extra.unlink(missing_ok=True)
            return
        run(["systemctl", "reload", "nginx"])


def protect_vhosts():
    """Eski sitelerin nginx dosyasına doğrulama satırlarını ekler."""
    import hp_sites
    with CONFIG_LOCK:
        old = {}
        for st in all_states():
            f = NGX_AVAIL / st["domain"]
            if f.is_file() and not st.get("suspended") and "$hp_challenge" not in f.read_text():
                old[f] = f.read_text()
                atomic(f, hp_sites.render_site(st))
        if old:
            hp_sites.nginx_test_reload(lambda: [atomic(f, t) for f, t in old.items()])
        return len(old)


def setup():
    """Açılışta: kuralları kurar, sınırları yükseltir, eski siteleri yeniler."""
    with _LOCK:
        s = load()
        tune()
        rotate_token(s)
        store(s)
        nginx_apply(s)
        net_apply(s)
        store(s)
    return {"mod": s["mode"], "site": 0 if ROOT else protect_vhosts()}


# ---------------- saldırı takibi ----------------

LINE_RE = re.compile(rb'^(\S+) \S+ .*?\] "[^"]*" (\d{3}) ')


class Watcher:
    def __init__(self):
        self.pos, self.hits = {}, defaultdict(list)
        self.hot, self.calm = Counter(), {}

    def read(self):
        """Her günlüğün yeni satırları: {site: [(ip, durum)]}. Geride kalırsa eskiler atlanır."""
        res = {}
        for f in glob.glob(LOGS):
            try:
                with open(f, "rb") as fh:
                    st = os.fstat(fh.fileno())
                    ino, off = self.pos.get(f, (st.st_ino, st.st_size))
                    if ino != st.st_ino or off > st.st_size:
                        off = 0
                    lost = max(0, st.st_size - off - 4 * 1024 * 1024)
                    fh.seek(off + lost)
                    data = fh.read(4 * 1024 * 1024)
            except OSError:
                continue
            end = data.rfind(b"\n") + 1
            self.pos[f] = (st.st_ino, off + lost + end)
            if end:
                rows = [m.groups() for m in map(LINE_RE.match, data[:end].split(b"\n")) if m]
                # atlanan bölüm de sayıya katılır ki hız olduğundan düşük görünmesin
                res[os.path.basename(f)[:-len(".access.log")]] = (rows, 1 + lost / max(1, len(data)))
        return res

    def tick(self, now=None, span=TICK):
        now = now or time.time()
        logs = self.read()
        with _LOCK:
            s = load()
            before = json.dumps([s["auto"], s["trust"], s["deny"], s["strikes"], s["sites"]], sort_keys=True)
            sites_before = sorted(s["sites"])
            allow = allowed_nets(s)
            total, tops, rates = 0, Counter(), {}
            for site, (rows, scale) in logs.items():
                n = len(rows) * scale / span
                total += n
                bad = sum(1 for _, c in rows if c in (b"502", b"504")) * scale / span
                rates[site] = (n, bad)
                for ip, code in rows:
                    tops[ip] += 1
                    if code == b"429":
                        self.hits[ip].append(now)
            _LIVE.update(rps=round(total, 1), ts=int(now), sites={k: round(v[0], 1) for k, v in rates.items() if v[0] >= 0.1},
                         top=[(ip.decode("ascii", "replace"), n) for ip, n in tops.most_common(8)])
            if s["mode"] != "off":
                self.ban(s, now, allow)
            if s["mode"] == "auto":
                self.sites(s, now, rates)
            self.expire(s, now)
            tokens = list(s["tokens"])
            if s["mode"] == "on" or s["sites"]:
                rotate_token(s)
            if before != json.dumps([s["auto"], s["trust"], s["deny"], s["strikes"], s["sites"]], sort_keys=True):
                store(s)
                net_sync(s)
            web = sorted(s["sites"]) != sites_before or tokens != s["tokens"]
            if web:
                store(s)
        if web:
            nginx_refresh()
        return s

    def ban(self, s, now, allow):
        for ip in list(self.hits):
            self.hits[ip] = [t for t in self.hits[ip] if now - t < BAN_WINDOW]
            if not self.hits[ip]:
                del self.hits[ip]
                continue
            if len(self.hits[ip]) < BAN_HITS or len(s["auto"]) >= MAX_AUTO:
                continue
            n = len(self.hits.pop(ip))
            try:
                net = client_net(ip.decode())
            except ValueError:
                continue
            if net.is_loopback or inside(net, allow) or inside(net, CF_NETS) or str(net) in s["auto"]:
                continue
            k = s["strikes"].get(str(net), [0, 0])[0]
            dur = BAN_STEPS[min(k, len(BAN_STEPS) - 1)]
            s["auto"][str(net)] = int(now + dur)
            s["strikes"][str(net)] = [k + 1, int(now)]
            event(s, "ban", f"{show(str(net))} {dur // 60} dk engellendi ({BAN_WINDOW} sn içinde {n} aşırı istek)")

    def sites(self, s, now, rates):
        limit = LEVELS[s["level"]][6]
        names = {st["domain"] for st in all_states()}
        for d in names:
            n, bad = rates.get(d, (0, 0))
            hot = n >= limit or bad >= 20
            self.hot[d] = self.hot[d] + 1 if hot else 0
            cur = s["sites"].get(d)
            if self.hot[d] >= 3 and not cur:
                s["sites"][d] = {"since": int(now), "until": 0, "by": "auto"}
                event(s, "site", f"{d} saldırı altında ({n:.0f} istek/sn); tarayıcı doğrulaması açıldı")
                self.calm[d] = now
                self.notify(d, n)
            elif cur and cur["by"] == "auto":
                if n >= limit / 4 or d not in self.calm:
                    self.calm[d] = now
                elif now - self.calm[d] >= CALM:
                    del s["sites"][d]
                    event(s, "site", f"{d} sakinleşti; doğrulama kapatıldı")
        for d in [x for x in s["sites"] if x not in names]:
            del s["sites"][d]

    @staticmethod
    def notify(d, n):
        import hp_notify
        threading.Thread(target=hp_notify.alert, daemon=True, args=(
            "attack", f"attack:{d}", f"{d} saldırı altında",
            f"{d} saniyede yaklaşık {n:.0f} istek alıyor. Hostpanel siteye tarayıcı doğrulaması koydu ve aşırı istek\n"
            "gönderen adresleri engelliyor. Ayrıntı panelde Güvenlik duvarı sayfasında.", 3600)).start()

    @staticmethod
    def expire(s, now):
        s["auto"] = {k: v for k, v in s["auto"].items() if v > now}
        s["trust"] = {k: v for k, v in s["trust"].items() if v > now}
        s["deny"] = [x for x in s["deny"] if not x["until"] or x["until"] > now]
        s["strikes"] = {k: v for k, v in s["strikes"].items() if now - v[1] < 2 * 86400}
        for d, x in list(s["sites"].items()):
            if x["until"] and x["until"] <= now:
                del s["sites"][d]
                event(s, "site", f"{d} doğrulama süresi doldu")


def loop():
    w, last = Watcher(), 0
    while True:
        try:
            w.tick()
            _LIVE["error"] = ""
            if time.time() - last > 60:
                last = time.time()
                with _LOCK:
                    s = load()
                    if s["mode"] != "off" and net_counters() is None:   # tablo dışarıdan silinmiş
                        net_apply(s)
        except Exception as e:  # noqa: BLE001
            if _LIVE["error"] != str(e):
                traceback.print_exc()
            _LIVE["error"] = str(e)[:300]
        time.sleep(TICK)


# ---------------- açık portlar (ufw) ----------------

def _ssh_ports():
    rc, out = run(["sshd", "-T"], timeout=10)
    return set(re.findall(r"^port (\d+)$", out, re.M)) or {"22"}


def ports():
    """None: ufw kapalı ya da yok."""
    if ROOT:
        return []
    rc, out = run(["ufw", "status"], timeout=15)
    if rc or "Status: active" not in out:
        return None
    import hp_mailown
    keep = _ssh_ports() | {"80", "443"} | ({str(p) for p in hp_mailown.PORTS} if hp_mailown.load().get("active") else set())
    rows = {}
    for line in out.splitlines():
        m = re.match(r"(\d+(?::\d+)?(?:,\d+)*)(?:/(tcp|udp))?(?: \(v6\))?\s+(ALLOW|LIMIT|DENY|REJECT)(?: IN)?\s+(.+?)(?:\s+#\s*(.*))?$", line)
        if m:
            port, proto, act, src, note = m.groups()
            src = "" if src.startswith("Anywhere") else src.split()[0]
            rows[(port, proto or "", act, src)] = {"port": port, "proto": proto or "", "action": act, "src": src,
                                                   "note": note or "", "locked": port in keep and not src}
    return list(rows.values())


def a_fw_port(p):
    op, port, proto, src = p.get("op"), str(p.get("port", "")), p.get("proto"), str(p.get("src") or "").strip()
    if op not in ("open", "close") or proto not in ("tcp", "udp", ""):
        raise HelperError("gecersiz islem")
    if not re.fullmatch(r"\d{1,5}(:\d{1,5})?", port) or not all(1 <= int(x) <= 65535 for x in port.split(":")) \
            or (":" in port and (not proto or int(port.split(":")[0]) >= int(port.split(":")[1]))):
        raise HelperError("gecersiz port (ornek: 8080 ya da 30000:30100)")
    if src:
        src = str(check_net(src))
    cur = ports()
    if cur is None:
        raise HelperError("ufw etkin degil; portlar panelden yonetilemez")
    if op == "close":
        row = [x for x in cur if x["port"] == port and x["proto"] == proto and x["src"] == (show(src) if src else "")]
        if not row:
            raise HelperError("boyle bir kural yok")
        if row[0]["locked"]:
            raise HelperError("SSH, web ve e-posta portlari panelden kapatilamaz")
    rule = (["proto", proto] if proto else []) + ["from", src or "any", "to", "any", "port", port]
    cmd = ["ufw", "allow", *rule, "comment", "hostpanel"] if op == "open" else ["ufw", "delete", "allow", *rule]
    if op == "close" and not src:
        cmd = ["ufw", "delete", "allow", port + (f"/{proto}" if proto else "")]
    if not ROOT:
        rc, out = run(cmd, timeout=30)
        if rc:
            raise HelperError(f"ufw: {out[-200:]}")
    with _LOCK:
        s = load()
        event(s, "port", f"{port}/{proto or 'tcp+udp'} {'açıldı' if op == 'open' else 'kapatıldı'}" + (f" ({show(src)})" if src else ""))
        store(s)
    return {"port": port}


# ---------------- işlemler ----------------

def a_fw_status(p):
    s = load()
    now = time.time()
    return {"mode": s["mode"], "level": s["level"], "counters": net_counters() if s["mode"] != "off" else None,
            "allow": [dict(x, show=show(x["net"])) for x in s["allow"]],
            "trust": [{"ip": k, "until": v} for k, v in s["trust"].items() if v > now],
            "deny": [dict(x, show=show(x["net"])) for x in s["deny"]],
            "auto": [{"net": k, "show": show(k), "until": v} for k, v in sorted(s["auto"].items(), key=lambda x: -x[1])[:200]],
            "auto_count": len(s["auto"]), "sites": s["sites"], "events": s["events"][::-1][:50], "live": dict(_LIVE),
            "ports": ports(), "limits": dict(zip(("req", "burst", "conn", "newconn", "nburst", "open", "site"), LEVELS[s["level"]])),
            "names": sorted(st["domain"] for st in all_states())}


def a_fw_set(p):
    mode, level = p.get("mode"), p.get("level")
    if mode not in MODES or level not in LEVELS:
        raise HelperError("gecersiz ayar")
    with _LOCK:
        s = load()
        old = dict(s)
        s["mode"], s["level"] = mode, level
        rotate_token(s)
        if mode != "auto":
            s["sites"] = {}
        try:
            nginx_apply(s)
            net_apply(s)
        except HelperError:
            nginx_apply(old)
            net_apply(old)
            raise
        event(s, "mode", {"off": "Koruma kapatıldı", "auto": "Otomatik koruma açık", "on": "Bütün siteler doğrulamaya alındı"}[mode]
              + {"low": " (rahat)", "normal": " (normal)", "high": " (sıkı)"}[level])
        store(s)
    return {"mode": mode, "level": level}


def a_fw_list(p):
    """İzin veya engel listesine ekler / çıkarır."""
    which, op, net = p.get("list"), p.get("op"), check_net(p.get("net"))
    if which not in ("allow", "deny") or op not in ("add", "del"):
        raise HelperError("gecersiz islem")
    note = re.sub(r"[\x00-\x1f]", " ", str(p.get("note") or ""))[:80]
    hours = check_int(p.get("hours") or 0, 0, 24 * 365, "sure")
    with _LOCK:
        s = load()
        if op == "add":
            if len(s["allow"]) + len(s["deny"]) >= 5000:
                raise HelperError("liste dolu")
            if which == "deny":
                try:
                    me = [client_net(str(p.get("client")))]
                except ValueError:   # adres bilinmiyor
                    me = []
                if inside(net, me):
                    raise HelperError("bu aralik su an panele baglandigin adresi iceriyor; kendini engellersin")
                if net.is_loopback or inside(net, CF_NETS) or inside(net, [ipaddress.ip_network(x) for x in own_addresses()]):
                    raise HelperError("bu adres engellenemez (sunucunun kendisi veya Cloudflare)")
                if inside(net, allowed_nets(s)):
                    raise HelperError("bu adres izin listesinde ya da son 7 gunde yonetici girisi yapilmis; once oradan cikar")
            s[which] = [x for x in s[which] if x["net"] != str(net)]
            s[which].append({"net": str(net), "note": note, "ts": int(time.time()),
                             **({"until": int(time.time() + hours * 3600) if hours else 0} if which == "deny" else {})})
            if which == "allow":
                s["auto"] = {k: v for k, v in s["auto"].items() if not inside(ipaddress.ip_network(k), [net])}
        else:
            s[which] = [x for x in s[which] if x["net"] != str(net)]
            if which == "deny":
                s["auto"].pop(str(net), None)
                s["strikes"].pop(str(net), None)
            else:
                s["trust"] = {k: v for k, v in s["trust"].items() if not inside(client_net(k), [net])}
        event(s, which, f"{show(str(net))} " + {"allowadd": "izin listesine eklendi", "allowdel": "izin listesinden çıkarıldı",
                                                "denyadd": "engellendi", "denydel": "engeli kaldırıldı"}[which + op])
        net_sync(s)
        if which == "allow":
            nginx_apply(s)
        store(s)
    return {"net": str(net)}


def a_fw_site(p):
    """Siteyi elle doğrulamaya alır (süreli) ya da çıkarır."""
    d, hours = check_domain(p.get("domain")), check_int(p.get("hours", 1), 0, 72, "sure")
    load_site(d)
    with _LOCK:
        s = load()
        if s["mode"] != "auto":
            raise HelperError("site bazinda dogrulama yalnizca otomatik kipte kullanilir")
        if hours:
            s["sites"][d] = {"since": int(time.time()), "until": int(time.time() + hours * 3600), "by": "elle"}
            rotate_token(s)
        else:
            s["sites"].pop(d, None)
        event(s, "site", f"{d} " + (f"{hours} saat doğrulamaya alındı" if hours else "doğrulamadan çıkarıldı"))
        nginx_apply(s)
        store(s)
    return {"domain": d}


def a_fw_trust(p):
    """Yönetici girişi yapılan adres 7 gün engellenmez: koruma, sahibini dışarıda bırakmasın."""
    try:
        ip = str(ipaddress.ip_address(str(p.get("ip"))))
    except ValueError:
        raise HelperError("gecersiz IP")
    with _LOCK:
        s = load()
        fresh = s["trust"].get(ip, 0) < time.time()
        s["trust"][ip] = int(time.time() + 7 * 86400)
        s["auto"].pop(str(client_net(ip)), None)
        store(s)
        if fresh:
            net_sync(s)
    if fresh:
        threading.Thread(target=nginx_refresh, daemon=True).start()
    return {"ip": ip}


ACTIONS = {
    "fw_status": (a_fw_status, "free"),
    "fw_set": (a_fw_set, "free"),
    "fw_list": (a_fw_list, "free"),
    "fw_site": (a_fw_site, "free"),
    "fw_trust": (a_fw_trust, "free"),
    "fw_port": (a_fw_port, "free"),
}
