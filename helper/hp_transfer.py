"""Hostpanel'ler arası aktarım: siteler, veritabanları, e-posta alan adları ve kutular.

Kaynak taraf yalnızca okur (xfer_list, xfer_site, xfer_mail, xfer_webmail, xfer_stream); hiçbir şeyi değiştirmez, silmez.
Hedef taraf aktarım koduyla kaynağın paneline HTTPS üzerinden bağlanır ve seçilenleri içeri alır. Kaynaktan gelen her
değer güvenilmez sayılır: panelden girilmiş gibi aynı denetimlerden geçer, dosyalar site kullanıcısıyla açılır.

Gelen site "bekliyor" (st["incoming"]) olarak durur: zamanlanmış görevleri kapalıdır ve kaynaktan yeniden eşitlenebilir.
Alan adının DNS'i bu sunucuya dönünce (ya da elle) devreye girer; sonrasında eşitleme üstüne yazamaz.

Akış biçimi: [4 bayt uzunluk][veri]... ; 0 = düzgün bitti, 0xFFFFFFFF + [uzunluk][metin] = hata. Yarım kalan aktarım
böylece tamamlanmış sanılmaz.
"""
import base64
import gzip
import io
import json
import os
import re
import shutil
import ssl
import struct
import subprocess
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

from hp_core import (
    CONFIG_LOCK, CUSTOM_DIR, PANEL_DOMAIN, STATE_ROOT, WEB_ROOT, HelperError, Stream, all_states, atomic,
    check_domain, check_int, installed_php, load, run, save, site_ids, sp, start_job, web_dir_perms,
)
import hp_clone
import hp_cron
import hp_db
import hp_cowimport
import hp_mail
import hp_mailown as own
import hp_quota
import hp_siteext
import hp_sites
from hp_backup import as_user

CONF = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT))) / "transfer.json"
TEST = os.environ.get("HP_XFER_TEST") == "1"
CHUNK = 256 * 1024
ERR = 0xFFFFFFFF
MAX_JSON = 64 * 1024 * 1024
KEEP_FREE = 1024 ** 3
SSL_RETRY = 6 * 3600
CODE_RE = re.compile(r"hpt1\.([A-Za-z0-9_-]{40,600})")
KEY_RE = re.compile(r"hpt_[0-9a-f]{12}_[A-Za-z0-9_-]{40,60}")
URL_RE = re.compile(r"https://[a-z0-9]([a-z0-9.-]{0,250}[a-z0-9])?(:\d{1,5})?")
SHA512_RE = re.compile(r"\$6\$(rounds=\d{4,9}\$)?[./A-Za-z0-9]{1,16}\$[./A-Za-z0-9]{86}")
APR_RE = re.compile(r"\$(6|5|2y|apr1)\$[./$=A-Za-z0-9]{10,150}")
_BUSY = threading.Lock()
_CONF_LOCK = threading.Lock()


# ---------------- akış ----------------

def frames(gen):
    """Üreteci çerçeveler; hata çıkarsa karşı tarafa hata çerçevesi gider."""
    try:
        for part in gen:
            if part:
                yield struct.pack(">I", len(part)) + part
        yield struct.pack(">I", 0)
    except HelperError as e:
        msg = str(e).encode()[:2000]
        yield struct.pack(">II", ERR, len(msg)) + msg
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        msg = "kaynak sunucuda ic hata".encode()
        yield struct.pack(">II", ERR, len(msg)) + msg
    finally:
        gen.close()


class Frames(io.RawIOBase):
    """Çerçeveli akışı okur; yarıda kesilirse ya da kaynak hata bildirirse HelperError verir."""

    def __init__(self, src, tick=None):
        self.src, self.left, self.done, self.total, self.tick = src, 0, False, 0, tick

    def readable(self):
        return True

    def _exact(self, n):
        out = b""
        while len(out) < n:
            try:
                part = self.src.read(n - len(out))
            except (OSError, ValueError) as e:
                raise NetError(f"baglanti koptu: {e}")
            if not part:
                raise NetError("baglanti aktarim bitmeden kapandi")
            out += part
        return out

    def readinto(self, buf):
        if self.done:
            return 0
        if not self.left:
            self.left = struct.unpack(">I", self._exact(4))[0]
            if self.left == ERR:
                n = min(struct.unpack(">I", self._exact(4))[0], 4000)
                raise HelperError("kaynak: " + self._exact(n).decode("utf-8", "replace"))
            if self.left > 16 * 1024 * 1024:
                raise HelperError("kaynaktan gecersiz veri geldi")
            if not self.left:
                self.done = True
                return 0
        part = self._exact(min(self.left, len(buf)))
        buf[:len(part)] = part
        self.left -= len(part)
        self.total += len(part)
        if self.tick:
            self.tick(self.total)
        return len(part)


class NetError(HelperError):
    """Yeniden denenebilecek bağlantı hatası."""


def _proc(cmd, ok=(0,), pack=False):
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, cwd="/")
        z = zlib.compressobj(1, zlib.DEFLATED, 31) if pack else None
        try:
            while part := p.stdout.read(CHUNK):
                yield z.compress(part) if z else part
            rc = p.wait()
            if rc not in ok:
                err.seek(0)
                raise HelperError(f"{cmd[0]} hatasi: " + err.read(4000).decode("utf-8", "replace")[-400:])
            if z:
                yield z.flush()
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()


# ---------------- kaynak taraf (yalnızca okuma) ----------------

def _modules(v):
    rc, out = run([f"php{v}", "-m"], timeout=30)
    return sorted({x.strip().lower() for x in out.splitlines() if re.fullmatch(r"[A-Za-z0-9_ ]{2,40}", x.strip())}) if rc == 0 else []


def _own_mail():
    return hp_mail.backend() == "own" and own.load()["active"]


def a_xfer_list(p):
    sz = hp_db.sizes()
    sites = []
    for st in all_states():
        d = st["domain"]
        sites.append({"domain": d, "php": st["php"], "disk": hp_sites.disk_usage(WEB_ROOT / d, ttl=60),
                      "dbs": [{"name": x["name"], "size": sz.get(x["name"], (0, 0))[0]} for x in st["dbs"]],
                      "ssl": bool(st.get("ssl")), "suspended": bool(st.get("suspended")), "cron": len(st["cron"])})
    mails = []
    if _own_mail():
        s = own.load()
        for d in sorted(s["domains"]):
            bx = own.boxes_of(s, d)
            mails.append({"domain": d, "boxes": len(bx), "disk": hp_sites.disk_usage(own.VMAIL / d, ttl=60) if (own.VMAIL / d).is_dir() else 0})
    return {"panel": PANEL_DOMAIN, "sites": sites, "mails": mails, "mail_backend": hp_mail.backend(),
            "php": {v: _modules(v) for v in installed_php()}}


def _db_hash(name, user):
    if user != name:
        return None
    try:
        return hp_db._auth(user)[0]
    except HelperError:
        return None


def a_xfer_site(p):
    d = check_domain(p.get("domain"))
    st = load(d)
    out = {k: st[k] for k in ("domain", "php", "ini", "block_exec", "pool", "web", "aliases", "cron", "backup",
                              "suspended", "suspend_note", "quota_mb", "quota_notify", "protected", "ftp") if k in st}
    out["custom"] = (CUSTOM_DIR / f"{d}.conf").read_text()
    out["dbs"] = [{"name": x["name"], "user": x["user"], "hash": _db_hash(x["name"], x["user"])} for x in st["dbs"]]
    if st.get("ssl"):
        out["ssl"] = {"www": bool(st["ssl"].get("www")), "names": hp_sites.cert_names(st), "custom": bool(st["ssl"].get("custom"))}
        try:
            c = hp_sites.cert_dir(st)
            out["ssl"].update(cert=(c / "fullchain.pem").read_text(), key=(c / "privkey.pem").read_text())
        except OSError:
            pass
    return out


BOX_KEYS = ("name", "hash", "quota_mb", "active", "created", "daily_limit", "totp", "totp_last", "codes", "web", "apps",
            "recovery", "nag")


def a_xfer_mail(p):
    hp_mail.need_own()
    d = own.check_domain(p.get("domain"))
    s = own.load()
    x = own.get_domain(s, d)
    key = own.DKIM_DIR / f"{d}.{own.SELECTOR}.key"
    return {"domain": d, "conf": {k: x[k] for k in ("mailboxes", "quota_mb", "max_quota_mb", "def_quota_mb", "active",
                                                    "daily_limit", "description") if k in x},
            "dkim": key.read_text() if key.exists() else None,
            "boxes": {a: {k: b[k] for k in BOX_KEYS if k in b} for a, b in own.boxes_of(s, d).items()},
            "aliases": [{k: a.get(k, True) for k in ("address", "goto", "active")} for a in s["aliases"]
                        if a["address"].endswith("@" + d)]}


WEBMAIL_IO = r'''
import json, os, shutil, sqlite3, sys
req = json.load(sys.stdin)
c = sqlite3.connect(req["db"], timeout=30, isolation_level=None)
u = req["user"]
if req["op"] == "get":
    s = c.execute("SELECT data FROM settings WHERE user=?", (u,)).fetchone()
    print(json.dumps({"settings": s[0] if s else None,
        "contacts": c.execute("SELECT email,name,used,saved,data FROM contacts WHERE user=?", (u,)).fetchall(),
        "items": c.execute("SELECT kind,data,updated FROM items WHERE user=? ORDER BY id", (u,)).fetchall()}))
elif req["op"] == "purge":
    base = os.path.dirname(req["db"])
    jobs = [r[0] for r in c.execute("SELECT id FROM scheduled WHERE user=?", (u,))]
    sess = [r[0] for r in c.execute("SELECT id FROM sessions WHERE user=?", (u,))]
    c.execute("BEGIN IMMEDIATE")
    for t in ("sessions", "settings", "contacts", "items", "scheduled", "imports", "owners"):
        c.execute(f"DELETE FROM {t} WHERE user=?", (u,))
    c.execute("COMMIT")
    for i in jobs:
        try:
            os.unlink(f"{base}/scheduled/{i}.eml")
        except FileNotFoundError:
            pass
    for i in sess:
        shutil.rmtree(f"{base}/uploads/{i}", ignore_errors=True)
    print("{}")
else:
    x = req["data"]
    c.execute("BEGIN IMMEDIATE")
    n = sum(c.execute(f"SELECT COUNT(*) FROM {t} WHERE user=?", (u,)).fetchone()[0] for t in ("settings", "contacts", "items"))
    if n and not req["replace"]:
        print(json.dumps({"skipped": True}))
    else:
        for t in ("settings", "contacts", "items"):
            c.execute(f"DELETE FROM {t} WHERE user=?", (u,))
        if x["settings"]:
            c.execute("INSERT INTO settings(user,data) VALUES(?,?)", (u, x["settings"]))
        c.executemany("INSERT OR IGNORE INTO contacts(user,email,name,used,saved,data) VALUES(?,?,?,?,?,?)", [(u, *r) for r in x["contacts"]])
        c.executemany("INSERT INTO items(user,kind,data,updated) VALUES(?,?,?,?)", [(u, *r) for r in x["items"]])
        c.execute("INSERT INTO owners VALUES(?,?) ON CONFLICT(user) DO UPDATE SET created=excluded.created", (u, req["created"]))
        print(json.dumps({"contacts": len(x["contacts"]), "items": len(x["items"])}))
    c.execute("COMMIT")
'''


def _webmail_io(req):
    """Webmail veritabanına kendi kullanıcısıyla erişir (root'un açması dosya sahipliğini bozar)."""
    f = own.ROOT / "var/lib/hostpanel-webmail/webmail.db"
    if not f.exists():
        return None
    who = {"user": "hpwebmail", "group": "hpwebmail", "extra_groups": []} if own.LIVE else {}
    r = subprocess.run(["/usr/bin/python3", "-I", "-c", WEBMAIL_IO], input=json.dumps({**req, "db": str(f)}), text=True,
                       capture_output=True, timeout=120, cwd="/", env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}, **who)
    if r.returncode:
        raise HelperError("webmail verisi: " + r.stderr[-300:])
    return json.loads(r.stdout)


def _box(p):
    hp_mail.need_own()
    u = own.check_email(p.get("box"))
    b = own.load()["boxes"].get(u)
    if not b:
        raise HelperError("posta kutusu bulunamadi")
    return u, b


def a_xfer_webmail(p):
    u, _ = _box(p)
    return _webmail_io({"op": "get", "user": u})


def a_xfer_stream(p):
    kind = p.get("kind")
    if kind == "files":
        d = check_domain(p.get("domain"))
        load(d)
        return Stream(frames(_proc(["tar", "-I", "gzip -1", "-cf", "-", "--warning=no-file-changed", "--exclude", "./tmp/*",
                                    "--exclude", "./sessions/*", "-C", str(WEB_ROOT / d), "."], ok=(0, 1))))
    if kind == "db":
        db = hp_db.owned(load(check_domain(p.get("domain"))), p.get("name"))
        return Stream(frames(_proc(["mariadb-dump", "--single-transaction", "--quick", "--routines", "--triggers",
                                    "--default-character-set=utf8mb4", db["name"]], pack=True)))
    if kind == "box":
        u, _ = _box(p)
        loc, _, d = u.partition("@")
        home = own.VMAIL / d / loc
        if not home.is_dir():
            return Stream(frames(_proc(["tar", "-czf", "-", "-T", "/dev/null"])))
        return Stream(frames(_proc(["tar", "-I", "gzip -1", "-cf", "-", "--warning=no-file-changed", "--warning=no-file-removed",
                                    "--exclude", "dovecot.index*", "--exclude", "dovecot.list.index*", "--exclude", "*.svbin",
                                    "--exclude", "maildirsize", "--exclude", "./.hp-aktarilan", "--exclude", "tmp/*",
                                    "-C", str(home), "."], ok=(0, 1))))
    raise HelperError("gecersiz akis turu")


# ---------------- hedef taraf: bağlantı ----------------

def _conf():
    try:
        c = json.loads(CONF.read_text())
    except (OSError, ValueError):
        c = {}
    c.setdefault("sources", {})
    return c


def _store(c):
    CONF.parent.mkdir(parents=True, exist_ok=True)
    atomic(CONF, json.dumps(c, indent=1), 0o600)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def _open(src, path, body=None, timeout=300):
    """Kaynağın aktarım API'sine istek. Sertifika denetlenir, yönlendirme izlenmez."""
    req = urllib.request.Request(src["url"] + "/api/v1/transfer/" + path, method="POST",
                                 data=json.dumps(body or {}).encode(),
                                 headers={"Authorization": "Bearer " + src["key"], "Content-Type": "application/json",
                                          "User-Agent": "Hostpanel"})
    op = urllib.request.build_opener(_NoRedirect, urllib.request.ProxyHandler({}),
                                     urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        return op.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        raw = e.read(4000)
        try:
            msg = json.loads(raw)["error"]
        except (ValueError, KeyError, TypeError):
            msg = "kaynak panel bu özelliği tanımıyor; önce onu 2.20.0 veya üstüne güncelle" if e.code in (401, 404, 405) \
                else f"HTTP {e.code}"
        cls = NetError if e.code in (429, 502, 503, 504) else HelperError
        raise cls(f"kaynak: {str(msg)[:400]}")
    except urllib.error.URLError as e:
        if isinstance(e.reason, ssl.SSLError):
            raise HelperError(f"kaynak panelin SSL sertifikası doğrulanamadı: {e.reason}")
        raise NetError(f"kaynak panele ulaşılamadı: {e.reason}")
    except OSError as e:
        raise NetError(f"kaynak panele ulaşılamadı: {e}")


def _get(src, path, **body):
    for n in range(3):
        try:
            return _get_once(src, path, body)
        except NetError:   # kısa kesinti ya da kaynağın istek sınırı
            if n == 2:
                raise
            time.sleep(0.2 if TEST else 3 + 7 * n)


def _get_once(src, path, body):
    with _open(src, path, body) as r:
        try:
            raw = r.read(MAX_JSON + 1)
        except OSError as e:
            raise NetError(f"baglanti koptu: {e}")
    if len(raw) > MAX_JSON:
        raise HelperError("kaynağın yanıtı çok büyük")
    try:
        d = json.loads(raw)
        if d["ok"] is not True:
            raise HelperError("kaynak: " + str(d.get("error"))[:400])
        return d["data"]
    except (ValueError, KeyError, TypeError):
        raise HelperError("kaynaktan beklenmeyen yanıt geldi")


def _source(sid):
    s = _conf()["sources"].get(sid) if isinstance(sid, str) else None
    if not s:
        raise HelperError("aktarım bağlantısı bulunamadı; kodu yeniden gir")
    return s


def _host(url):
    return urllib.parse.urlsplit(url).hostname or ""


def a_xfer_connect(p):
    m = CODE_RE.fullmatch("".join(str(p.get("code", "")).split()))
    try:
        raw = json.loads(base64.urlsafe_b64decode(m[1] + "=" * (-len(m[1]) % 4)))
        url, key = raw["u"], raw["k"]
        if not KEY_RE.fullmatch(key) or not (URL_RE.fullmatch(url) or (TEST and re.fullmatch(r"http://127\.0\.0\.1:\d+", url))):
            raise ValueError
    except (TypeError, ValueError, KeyError):
        raise HelperError("aktarım kodu geçersiz; kaynak paneldeki kodun tamamını kopyala")
    if not TEST and _host(url) == PANEL_DOMAIN:
        raise HelperError("bu kod bu sunucunun kendisine ait; kodu diğer sunucunun panelinde kullan")
    src = {"url": url, "key": key, "host": _host(url), "added": int(time.time())}
    _get(src, "manifest")
    sid = key.split("_")[1]
    with _CONF_LOCK:
        c = _conf()
        c["sources"][sid] = src
        _store(c)
    return {"id": sid, "host": src["host"]}


def a_xfer_sources(p):
    return [{"id": k, "host": s["host"], "added": s["added"]} for k, s in sorted(_conf()["sources"].items(), key=lambda x: -x[1]["added"])]


def a_xfer_forget(p):
    with _CONF_LOCK:
        c = _conf()
        c["sources"].pop(p.get("id"), None)
        _store(c)
    return {"forgotten": True}


def _site_state(d, host):
    """new: alınabilir, resync: bu kaynaktan gelmiş ve henüz devrede değil, exists: dokunulmaz"""
    if sp(d).exists():
        try:
            return "resync" if (load(d).get("incoming") or {}).get("from") == host else "exists"
        except HelperError:
            return "exists"
    return "exists" if (WEB_ROOT / d).exists() else "new"


def _mail_state(s, d, host):
    x = s["domains"].get(d)
    return "new" if not x else "resync" if x.get("from") == host else "exists"


def _need(n):
    return int(n) if isinstance(n, (int, float)) and 0 <= n < 2 ** 50 else 0


def _free(path):
    while not path.exists():
        path = path.parent
    s = os.statvfs(path)
    return s.f_bavail * s.f_frsize


def a_xfer_manifest(p):
    src = _source(p.get("id"))
    m = _get(src, "manifest")
    ok_mail = _own_mail()
    s = own.load() if ok_mail else {"domains": {}}
    here = installed_php()
    names = hp_siteext._used_names("")
    out = {"id": p["id"], "host": src["host"], "sites": [], "mails": [], "accounts": [], "mail_here": ok_mail,
           "mail_there": m.get("mail_backend"), "free": _free(WEB_ROOT)}
    for x in m["sites"]:
        d = x.get("domain")
        try:
            check_domain(d)
        except HelperError:
            continue
        state = _site_state(d, src["host"])
        if state == "new" and d in names:
            state = "exists"
        out["sites"].append({"domain": d, "php": str(x.get("php"))[:8], "disk": _need(x.get("disk")),
                             "dbs": [{"name": str(b.get("name"))[:64], "size": _need(b.get("size"))} for b in x.get("dbs", [])],
                             "ssl": bool(x.get("ssl")), "owner": x.get("owner"), "state": state, "php_ok": x.get("php") in here})
    for x in m["mails"]:
        d = x.get("domain")
        if isinstance(d, str) and own.DOMAIN_RE.fullmatch(d):
            out["mails"].append({"domain": d, "boxes": _need(x.get("boxes")), "disk": _need(x.get("disk")), "owner": x.get("owner"),
                                 "state": _mail_state(s, d, src["host"]) if ok_mail else "off"})
    out["accounts"] = m.get("accounts", [])
    out["php_missing"] = {v: miss for v, mods in (m.get("php") or {}).items() if v in here
                          and (miss := sorted(set(mods) - set(_modules(v))))}
    return out


def a_xfer_accounts(p):
    """Seçilen hesapların kayıtları (şifre özetleriyle); hesapları panel oluşturur."""
    names = p.get("names")
    if not isinstance(names, list) or len(names) > 5000:
        raise HelperError("gecersiz hesap listesi")
    return _get(_source(p.get("id")), "accounts", names=names)


# ---------------- hedef taraf: site ----------------

def _stream(job, src, label, use, **body):
    """Akışı açar, use(okuyucu) ile işler; bağlantı koparsa baştan dener."""
    for n in range(3):
        last = [time.time()]

        def tick(total):
            if time.time() - last[0] > 20:
                last[0] = time.time()
                job.log(f"   {label}: {total / 1048576:.0f} MB alındı")
        try:
            with _open(src, "stream", body) as r:
                f = Frames(r, tick)
                res = use(io.BufferedReader(f, CHUNK))
                while f.read(CHUNK):   # sıkıştırma sonundaki dolgu; bitiş çerçevesi mutlaka görülmeli
                    pass
                return f.total, res
        except NetError as e:
            if n == 2:
                raise
            job.log(f"   {label}: {e}; yeniden deneniyor")
            time.sleep(1 if TEST else 15)


def _untar(reader, dest, who, umask):
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(["tar", "-xzpf", "-", "--no-same-owner", "--delay-directory-restore", "-C", str(dest)],
                             stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, cwd="/", umask=umask,
                             env={"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8"}, **who)
        try:
            try:
                while part := reader.read(CHUNK):
                    p.stdin.write(part)
                p.stdin.close()
            except BrokenPipeError:
                pass
            rc = p.wait(3600)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
        if rc:
            err.seek(0)
            raise HelperError("dosyalar açılamadı: " + err.read(4000).decode("utf-8", "replace")[-400:])


def _soft(job, what, fn):
    """Tek bir ayar alınamazsa site aktarımı durmaz; işe not düşülür."""
    try:
        return fn()
    except (HelperError, KeyError, TypeError, ValueError, AttributeError) as e:
        job.log(f"   UYARI: {what} alınamadı: {e}")
        return None


def _pick_php(job, v):
    have = installed_php()
    if not have:
        raise HelperError("bu sunucuda PHP kurulu değil")
    if v in have:
        return v
    new = next((x for x in have if x > str(v)), have[-1])
    job.log(f"   UYARI: PHP {v} bu sunucuda kurulu değil, site PHP {new} ile açılıyor")
    return new


def _import_cert(d, x):
    """Kaynağın sertifikasını DNS dönene kadar kullanmak üzere yazar; eşleşmeyen anahtar reddedilir."""
    cert, key = x["cert"], x["key"]
    if len(cert) > 100000 or len(key) > 20000 or not Path("/etc/letsencrypt/options-ssl-nginx.conf").exists():
        raise HelperError("sertifika kullanılamıyor")
    if x.get("custom") is True:   # ücretli sertifika kalıcıdır, DNS dönünce Let's Encrypt ile değiştirilmez
        import hp_cert
        return hp_cert.imported(d, x)
    rc, a = run(["openssl", "x509", "-noout", "-pubkey"], input=cert)
    rc2, b = run(["openssl", "pkey", "-pubout"], input=key)
    if rc or rc2 or "BEGIN PUBLIC KEY" not in a or a.strip() != b.strip():
        raise HelperError("sertifika ile anahtarı eşleşmiyor")
    c = hp_sites.IMPORTED_TLS / d
    c.mkdir(parents=True, exist_ok=True)
    os.chmod(hp_sites.IMPORTED_TLS, 0o700)
    atomic(c / "fullchain.pem", cert, 0o644)
    atomic(c / "privkey.pem", key, 0o600)
    names = [n for n in x.get("names", []) if isinstance(n, str) and hp_siteext.DOMAIN_RE.fullmatch(n)]
    if d not in names:
        raise HelperError("sertifika bu alan adına ait değil")
    return {"www": bool(x.get("www")), "names": names, "imported": True}


def _settings(job, d, x):
    """Kaynaktaki ayarları, panelden girilmiş gibi denetleyerek uygular."""
    st = load(d)

    def ini():
        v = {k: a for k, a in hp_sites.check_ini(x.get("ini") or {}).items() if a is not None}
        hp_sites.check_caps(v, {})
        st["ini"] = v
    _soft(job, "PHP ayarları", ini)
    st["block_exec"] = x.get("block_exec", True) is not False
    if x.get("pool"):
        _soft(job, "PHP işlem sınırları", lambda: st.__setitem__("pool", {
            k: check_int(x["pool"].get(k, hp_sites.POOL_DEFAULTS[k]), lo, hi, k) for k, (lo, hi) in hp_sites.POOL_LIMITS.items()}))
    web = x.get("web") or {}
    st["web"] = {k: web.get(k) is True for k in hp_sites.WEB_DEFAULTS}
    used, al = hp_siteext._used_names(d), []
    for a in (x.get("aliases") or [])[:hp_siteext.MAX_ALIASES]:
        n = str(a.get("name"))
        if not hp_siteext.DOMAIN_RE.fullmatch(n) or a.get("mode") not in ("serve", "redirect") or n in used:
            job.log(f"   UYARI: ek alan adı atlandı: {n[:80]} (bu sunucuda kullanılıyor ya da geçersiz)")
            continue
        al.append({"name": n, "mode": a["mode"], "added": int(time.time())})
    st["aliases"] = al
    prot = []
    for pr in (x.get("protected") or [])[:hp_siteext.MAX_PROTECTED]:
        def one(pr=pr):
            if not re.fullmatch(r"[0-9a-f]{8}", pr["id"]):
                raise HelperError("gecersiz kimlik")
            us = {u: h for u, h in pr["users"].items() if hp_siteext.USER_RE.fullmatch(u) and APR_RE.fullmatch(h)}
            v = {"id": pr["id"], "path": hp_siteext.check_path(pr["path"]), "users": us}
            if not us:
                raise HelperError("kullanıcısı yok")
            hp_siteext.write_htpasswd(d, v)
            prot.append(v)
        _soft(job, "şifreli dizin", one)
    st["protected"] = prot
    import hp_ftp
    ftp = {}
    for a in (x.get("ftp") or [])[:hp_ftp.MAX_ACCOUNTS]:
        def one_ftp(a=a):
            if not hp_ftp.NAME_RE.fullmatch(a["name"]) or not re.fullmatch(r"\$6\$[./0-9A-Za-z$=]{20,200}", a["hash"]):
                raise HelperError("geçersiz hesap")
            rel = str(a["dir"])
            if len(rel) > 300 or re.search(r"[:\x00-\x1f\x7f]", rel) or rel and any(p in ("", ".", "..") for p in rel.split("/")):
                raise HelperError("geçersiz klasör")
            ftp[a["name"]] = {"name": a["name"], "hash": a["hash"], "dir": rel, "created": int(time.time())}
        _soft(job, "FTP hesabı", one_ftp)
    st["ftp"] = list(ftp.values())
    st["suspended"] = x.get("suspended") is True
    if st["suspended"]:
        st["suspend_note"], st["suspended_at"] = str(x.get("suspend_note", ""))[:200], int(time.time())
    b = x.get("backup") or {}
    _soft(job, "yedek ayarı", lambda: st.__setitem__("backup", {"auto": b.get("auto") is True, "keep": check_int(b.get("keep", 7), 1, 60, "saklama")}))
    cron, on = [], []
    for j in (x.get("cron") or [])[:50]:
        def add(j=j):
            if not re.fullmatch(r"[0-9a-f]{8}", str(j.get("id"))):
                raise HelperError("gecersiz kimlik")
            cron.append({"id": j["id"], "schedule": hp_cron.check_schedule(j["schedule"]), "command": hp_cron.check_command(j["command"]),
                         "enabled": False, "note": str(j.get("note", ""))[:100]})
            if j.get("enabled", True):
                on.append(j["id"])
        _soft(job, "zamanlanmış görev", add)
    st["cron"] = cron
    st["incoming"]["cron"] = on
    st.pop("ssl", None)
    st["incoming"]["ssl"] = bool(x.get("ssl"))
    if x.get("ssl"):
        if x["ssl"].get("cert"):
            c = _soft(job, "SSL sertifikası", lambda: _import_cert(d, x["ssl"]))
            if c:
                st["ssl"] = c
    if not st.get("ssl"):
        st["web"]["hsts"] = False
    hp_sites.rewrite_pool(st)
    try:
        hp_sites.apply_vhost(st)
    except HelperError as e:
        if not st.pop("ssl", None):
            raise
        st["web"]["hsts"] = False
        job.log(f"   UYARI: sertifika nginx'te kullanılamadı, site HTTP ile açıldı: {e}")
        hp_sites.apply_vhost(st)
    hp_cron.install(st)
    save(st)
    hp_sites.pool_reload(st)
    if isinstance(x.get("custom"), str):
        _soft(job, "özel nginx ayarı", lambda: hp_sites.a_nginx_custom_save({"domain": d, "content": x["custom"]}))


def _files(job, src, d):
    st = load(d)
    base = WEB_ROOT / d
    uid, gid = site_ids(st)
    who = {"user": uid, "group": gid, "extra_groups": []}

    def use(reader):
        # yalnızca devreye girmemiş sitede çalışır: içerik site kullanıcısıyla boşaltılıp yeniden açılır
        as_user(st, ["find", str(base), "-mindepth", "1", "-delete"], "eski kopya silinemedi")
        _untar(reader, base, who, 0o022)
    n, _ = _stream(job, src, "dosyalar", use, kind="files", domain=d)
    as_user(st, ["mkdir", "-p", *(str(base / s) for s in ("public_html", "tmp", "sessions", "logs"))], "dizinler açılamadı")
    as_user(st, ["chmod", "750", *(str(base / s) for s in ("tmp", "sessions", "logs"))], "izinler ayarlanamadı")
    for s in ("", "public_html"):
        f = base / s
        if f.is_dir() and not f.is_symlink():
            web_dir_perms(f)
    hp_sites.du_forget(base)
    job.log(f"   dosyalar tamam ({n / 1048576:.1f} MB aktarıldı)")


def _db_target(job, d, x, dbmap):
    """Veritabanının buradaki adını ve (değiştiyse) yeni girişini döndürür. Ad boşsa ad, kullanıcı ve şifre aynen korunur."""
    name = x["name"]
    if not hp_db.FULL_RE.fullmatch(name) or name in hp_db.SYSTEM_DBS:
        raise HelperError("geçersiz veritabanı adı")
    st = load(d)
    mine = {b["name"]: b for b in st["dbs"]}
    if name in dbmap and dbmap[name] in mine:
        dst = dbmap[name]
        return dst, hp_db.a_db_password({"domain": d, "name": dst}) if dst != name else None
    free = not hp_db.db_exists(name) and not hp_db.sql(f"SELECT 1 FROM mysql.user WHERE User='{name}';")
    h = x.get("hash") if isinstance(x.get("hash"), str) and re.fullmatch(hp_db.HASH, x["hash"]) else None
    if free and h:
        grant = hp_db.grant_sql(name)
        hp_db.sql(f"CREATE DATABASE `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;\n"
                  f"CREATE USER '{name}'@'localhost' IDENTIFIED BY PASSWORD '{h}';\n{grant}\nFLUSH PRIVILEGES;")
        st["dbs"].append({"name": name, "user": name})
        save(st)
        return name, None
    pre = hp_db.prefix(d) + "_"
    suffix = re.sub(r"[^a-z0-9_]", "", name.removeprefix(pre))[:28] or "db"
    for i in range(1, 50):
        try:
            new = hp_db.a_db_create({"domain": d, "name": suffix if i == 1 else f"{suffix}_{i}"})
            return new["name"], new
        except HelperError as e:
            if "zaten var" not in str(e):
                raise
    raise HelperError("boş veritabanı adı bulunamadı")


def _databases(job, src, d, x):
    creds = {}
    for b in x.get("dbs") or []:
        name = str(b.get("name"))
        with CONFIG_LOCK:
            dbmap = load(d)["incoming"].get("dbmap", {})
            dst, new = _db_target(job, d, b, dbmap)
            st = load(d)
            st["incoming"].setdefault("dbmap", {})[name] = dst
            save(st)

        # önce sıkıştırılmış döküm iner: yükleme uzun sürerken bağlantı beklemekten kopmaz, yarım döküm de yüklenmez
        with tempfile.TemporaryFile(dir=STATE_ROOT) as dump:
            def use(reader, dump=dump):
                dump.seek(0)
                dump.truncate()
                shutil.copyfileobj(reader, dump, CHUNK)
            n, _ = _stream(job, src, name, use, kind="db", domain=d, name=name)
            dump.seek(0)
            hp_quota.db_unlock(d)
            hp_db.sql(f"DROP DATABASE IF EXISTS `{dst}`; CREATE DATABASE `{dst}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
            with gzip.GzipFile(fileobj=dump) as g:
                hp_db.load_sql(dst, dst, io.BufferedReader(g, CHUNK))
        job.log(f"   veritabanı {name}" + (f" -> {dst}" if dst != name else "") + f" tamam ({n / 1048576:.1f} MB aktarıldı)")
        if new:
            creds[name] = new
    if creds and not hp_clone._wp_config_update(job, d, creds, url=False):
        for k, v in creds.items():
            job.log(f"   ELLE DÜZELT: {k} adı burada dolu olduğu için veritabanının girişi değişti. Sitenin ayar dosyasına yaz: "
                    f"veritabanı {v['name']}, kullanıcı {v['user']}, şifre {v['password']}")


def _import_site(job, src, d):
    state = _site_state(d, src["host"])
    if state == "exists":
        raise HelperError("bu sunucuda zaten var, dokunulmadı")
    x = _get(src, "site", domain=d)
    if x.get("domain") != d:
        raise HelperError("kaynaktan beklenmeyen yanıt geldi")
    with CONFIG_LOCK:
        if state == "new":
            if d in hp_siteext._used_names(""):
                raise HelperError("bu alan adı bu sunucuda başka bir yerde kullanılıyor")
            hp_sites.a_site_create({"domain": d, "php": _pick_php(job, x.get("php")), "backup_auto": False})
        st = load(d)
        if state == "resync" and not st.get("incoming"):
            raise HelperError("site bu arada devreye alındı, dokunulmadı")
        inc = st.get("incoming") or {}
        st["incoming"] = {"from": src["host"], "started": int(time.time()), "done": 0, "dbmap": inc.get("dbmap", {}), "cron": inc.get("cron", [])}
        save(st)
        _settings(job, d, x)
    _files(job, src, d)
    _databases(job, src, d, x)
    with CONFIG_LOCK:
        st = load(d)
        st["incoming"]["done"] = int(time.time())
        st["quota_mb"] = _soft(job, "disk kotası", lambda: check_int(x.get("quota_mb", 0), 0, 50 * 1024 * 1024, "kota")) or 0
        st["quota_notify"] = _soft(job, "kota bildirimi", lambda: hp_quota.check_emails(x.get("quota_notify") or [])) or []
        save(st)
    if st["quota_mb"]:
        hp_quota.apply(st)
        hp_quota.check_one(load(d))


# ---------------- hedef taraf: e-posta ----------------

def _clean_box(b):
    """Kaynaktan gelen kutu kaydı: Dovecot şifre dosyasına yazılacağı için her alan sıkı denetlenir."""
    if not SHA512_RE.fullmatch(str(b.get("hash"))) and not hp_cowimport.HASH_RE.fullmatch(str(b.get("hash"))):
        raise HelperError("şifre biçimi tanınmadı")
    out = {"name": own._name(b.get("name", "")), "hash": b["hash"], "quota_mb": check_int(b.get("quota_mb") or 0, 0, 1024 * 1024, "kota"),
           "active": b.get("active", True) is not False, "created": check_int(b.get("created") or 0, 0, 2 ** 40, "tarih"),
           "nag": b.get("nag", True) is not False}
    if b.get("daily_limit"):
        out["daily_limit"] = check_int(b["daily_limit"], 0, 1000000, "gunluk gonderim siniri")
    if b.get("recovery"):
        out["recovery"] = own.check_email(b["recovery"])
    if b.get("totp"):
        if not re.fullmatch(r"[A-Z2-7]{16,64}", str(b["totp"])) or not re.fullmatch(r"[A-Za-z0-9_-]{20,64}", str(b.get("web"))):
            raise HelperError("iki adımlı doğrulama kaydı geçersiz")
        out.update(totp=b["totp"], web=b["web"], totp_last=check_int(b.get("totp_last") or 0, 0, 2 ** 40, "sayac"),
                   codes=[c for c in b.get("codes", [])[:20] if re.fullmatch(r"[0-9a-f]{64}", str(c))],
                   apps=[{"id": str(a["id"]), "name": own._name(a.get("name", "")), "created": check_int(a.get("created") or 0, 0, 2 ** 40, "tarih"),
                          "hash": a["hash"]} for a in b.get("apps", [])[:own.APP_SLOTS]
                         if re.fullmatch(r"[0-9a-f]{64}", str(a.get("hash"))) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", str(a.get("id")))])
    return out


def _dkim(d, pem):
    if not isinstance(pem, str) or len(pem) > 10000:
        raise HelperError("anahtar yok")
    rc, out = run(["openssl", "rsa", "-check", "-noout"], input=pem)
    if rc:
        raise HelperError("anahtar geçersiz")
    own.DKIM_DIR.mkdir(parents=True, exist_ok=True)
    f = own.DKIM_DIR / f"{d}.{own.SELECTOR}.key"
    atomic(f, pem, 0o640)
    own._own(f, "_rspamd", 0o640)


BASE = lambda n: n.partition(":2,")[0]  # noqa: E731 - bayrak eki değişse de ileti aynıdır


def _messages(folder):
    return {BASE(n) for sub in ("cur", "new") if (folder / sub).is_dir() for n in os.listdir(folder / sub)}


def merge_maildir(tmp, home):
    """tmp'deki kutuyu home ile birleştirir: buradaki iletilere dokunmaz, yalnızca eksikleri ekler. Daha önce aktarılmış
    ama burada silinmiş/taşınmış iletiler .hp-aktarilan listesinden bilinir, geri getirilmez."""
    for f in tmp.rglob("*"):   # dışarıyı gösteren bağlantı kalmasın
        if f.is_symlink():
            t = os.readlink(f)
            if t.startswith("/") or ".." in t.split("/"):
                f.unlink()
    src = tmp / "Maildir"
    folders = [f for f in ([src] + sorted(src.glob(".*"))) if f.is_dir() and not f.is_symlink()] if src.is_dir() else []
    arrived = set().union(*(_messages(f) for f in folders))
    ledger = home / ".hp-aktarilan"
    if not (home / "Maildir").is_dir():
        home.parent.mkdir(parents=True, exist_ok=True)
        if home.is_dir():
            shutil.rmtree(home)
        os.rename(tmp, home)
        added = len(arrived)
        seen = arrived
    else:
        seen = set(ledger.read_text().split("\n")) if ledger.exists() else set()
        added = 0
        for f in folders:
            dst = home / "Maildir" / f.relative_to(src)
            if dst.is_symlink():
                continue
            if not dst.is_dir():
                os.rename(f, dst)
                added += len(_messages(dst) - seen)
                continue
            have = _messages(dst)
            for sub in ("cur", "new"):
                if not (f / sub).is_dir() or not (dst / sub).is_dir():
                    continue
                for n in os.listdir(f / sub):
                    if BASE(n) not in have and BASE(n) not in seen:
                        os.rename(f / sub / n, dst / sub / n)
                        added += 1
        shutil.rmtree(tmp)
    atomic(ledger, "\n".join(sorted((seen | arrived) - {""})), 0o600)
    if own.LIVE:
        shutil.chown(ledger, "vmail", "vmail")
    return added


def _box_mail(job, src, u):
    loc, _, d = u.partition("@")
    home, tmp = own.VMAIL / d / loc, own.VMAIL / d / f".aktarim-{loc}"
    who = {"user": "vmail", "group": "vmail", "extra_groups": []} if own.LIVE else {}

    def use(reader):
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True, mode=0o700)
        if own.LIVE:
            for f in (tmp.parent, tmp):
                shutil.chown(f, "vmail", "vmail")
        _untar(reader, tmp, who, 0o077)
    try:
        n, _ = _stream(job, src, u, use, kind="box", box=u)
        added = merge_maildir(tmp, home)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if own.LIVE:
        run(["doveadm", "quota", "recalc", "-u", u], timeout=300)
    return n, added


def _import_mail(job, src, d):
    if not _own_mail():
        raise HelperError("bu sunucuda Hostpanel'in kendi e-posta sistemi kurulu değil")
    x = _get(src, "mail", domain=d)
    if x.get("domain") != d:
        raise HelperError("kaynaktan beklenmeyen yanıt geldi")
    state = _mail_state(own.load(), d, src["host"])
    if state == "exists":
        raise HelperError("bu sunucuda zaten var, dokunulmadı")
    boxes = {}
    for a, b in (x.get("boxes") or {}).items():
        loc, _, dom = a.partition("@")
        if dom != d or not own.LOCAL_RE.fullmatch(loc) or ".." in loc:
            job.log(f"   UYARI: geçersiz kutu adı atlandı: {a[:80]}")
            continue
        c = _soft(job, f"{a} kutusu", lambda b=b: _clean_box(b))
        if c:
            boxes[a] = c
    here = own.mx_here(own.load(), d)
    with own.change() as s:
        if d == s["host"]:
            raise HelperError("e-posta sunucusunun kendi adı alan adı olarak alınamaz")
        cur = s["domains"].get(d)
        # MX hâlâ eski sunucudayken alan adı posta akışına girmez; kayıt dönünce kendiliğinden açılır (verify_pending)
        waiting = cur is None or bool(cur.get("pending"))
        if waiting:
            v = own._domain_values({k: a for k, a in (x.get("conf") or {}).items() if k in ("mailboxes", "quota_mb", "max_quota_mb", "def_quota_mb")})
            v.update(active=(x["conf"].get("active", True) is not False), description=str(x["conf"].get("description", ""))[:100],
                     created=(cur or {}).get("created", int(time.time())))
            if x["conf"].get("daily_limit"):
                v["daily_limit"] = check_int(x["conf"]["daily_limit"], 0, 1000000, "gunluk gonderim siniri")
            v["from"] = src["host"]
            if not here:
                v["pending"] = True
            s["domains"][d] = v
            _soft(job, "DKIM anahtarı", lambda: _dkim(d, x.get("dkim")))
            own.dkim_key(d)
        addrs = {a["address"] for a in s["aliases"]}
        for a, b in boxes.items():
            if a not in s["boxes"] and a in addrs:
                job.log(f"   UYARI: {a} burada yönlendirme olarak kullanılıyor, kutu atlandı")
            elif a not in s["boxes"] or waiting:
                s["boxes"][a] = b
        for al in (x.get("aliases") or [])[:400]:
            def add(al=al):
                addr = str(al["address"]).lower()
                if addr != "@" + d and not own.check_email(addr).endswith("@" + d):
                    raise HelperError("alan adı uyuşmuyor")
                if addr in addrs or addr in s["boxes"]:
                    return
                goto = [own.check_email(g) for g in al["goto"][:50]]
                if goto:
                    s["aliases"].append({"id": s["next_alias"], "address": addr, "goto": goto, "active": al.get("active", True) is not False})
                    s["next_alias"] += 1
            _soft(job, "yönlendirme", add)
    failed = []
    for a in boxes:
        if a not in own.load()["boxes"]:
            continue
        try:
            n, added = _box_mail(job, src, a)
            w = _soft(job, f"{a} kişi ve takvimi", lambda: _webmail(src, a, boxes[a]["created"], waiting))
            job.log(f"   {a}: {added} ileti ({n / 1048576:.1f} MB aktarıldı)"
                    + (f", {w['contacts']} kişi, {w['items']} takvim/not kaydı" if w and "contacts" in w else ""))
        except HelperError as e:
            failed.append(a)
            job.log(f"   HATA: {a}: {e}")
    if failed:
        raise HelperError("alınamayan kutular: " + ", ".join(failed))


def _webmail(src, u, created, replace):
    x = _get(src, "webmail", box=u)
    if not x:
        return None
    s = lambda v: v if v is None or isinstance(v, (str, int)) else str(v)  # noqa: E731
    data = {"settings": x["settings"] if isinstance(x.get("settings"), str) else None,
            "contacts": [[s(v) for v in r] for r in x["contacts"] if len(r) == 5], "items": [[s(v) for v in r] for r in x["items"] if len(r) == 3]}
    for t in [data["settings"]] + [r[4] for r in data["contacts"]] + [r[1] for r in data["items"]]:
        if t is not None:
            json.loads(t)
    return _webmail_io({"op": "put", "user": u, "created": created, "replace": replace, "data": data})


# ---------------- hedef taraf: iş ----------------

def _names(v, rx, what):
    if not isinstance(v, list) or len(v) > 5000 or not all(isinstance(d, str) and rx.fullmatch(d) for d in v):
        raise HelperError(f"gecersiz {what} listesi")
    return sorted(set(v))


def a_xfer_start(p):
    src = _source(p.get("id"))
    sites = _names(p.get("sites") or [], own.DOMAIN_RE, "site")
    mails = _names(p.get("mails") or [], own.DOMAIN_RE, "e-posta")
    if not sites and not mails:
        raise HelperError("aktarılacak bir şey seçilmedi")
    if _BUSY.locked():
        raise HelperError("süren bir aktarım var; bitmesini bekle")
    return start_job("transfer", f"Aktarım: {src['host']} ({len(sites)} site, {len(mails)} e-posta alan adı)", _job, src, sites, mails)


def _job(job, src, sites, mails):
    if not _BUSY.acquire(blocking=False):
        raise HelperError("süren bir aktarım var; bitmesini bekle")
    try:
        m = _get(src, "manifest")
        size = sum(_need(x.get("disk")) + sum(_need(b.get("size")) for b in x.get("dbs", [])) for x in m["sites"] if x["domain"] in sites)
        msize = sum(_need(x.get("disk")) for x in m["mails"] if x["domain"] in mails)
        job.log(f"Kaynak: {src['host']}; yaklaşık {(size + msize) / 1048576:.0f} MB. Kaynak sunucuda hiçbir şey değiştirilmez.")
        if min(_free(WEB_ROOT), _free(own.VMAIL)) < size + msize + KEEP_FREE:
            raise HelperError(f"yeterli disk alanı yok: {(size + msize + KEEP_FREE) // 1048576} MB gerekli")
        res = {"sites": [], "mails": [], "failed": [], "from": src["host"]}
        for kind, names, fn in (("sites", sites, _import_site), ("mails", mails, _import_mail)):
            for d in names:
                job.log(f"{'Site' if kind == 'sites' else 'E-posta'}: {d}")
                try:
                    fn(job, src, d)
                    res[kind].append(d)
                except Exception as e:  # noqa: BLE001 - biri başarısızsa diğerleri sürer
                    if not isinstance(e, HelperError):
                        traceback.print_exc()
                    res["failed"].append(d)
                    job.log(f"   HATA: {e}")
        job.log(f"{len(res['sites'])} site, {len(res['mails'])} e-posta alan adı alındı."
                + (" Şimdi DNS kayıtlarını bu sunucuya çevir." if res["sites"] or res["mails"] else ""))
        if res["failed"]:
            job.rec["result"] = res
            raise HelperError("alınamayanlar: " + ", ".join(res["failed"]) + ". Aynı seçimle yeniden denersen kaldığı yerden sürer")
        return res
    finally:
        _BUSY.release()


# ---------------- devreye alma ----------------

def a_xfer_waiting(p):
    """Bu sunucuya alınmış, DNS'i henüz dönmemiş siteler ve e-posta alan adları; son devreye girenler."""
    ip = hp_sites.server_ip()
    sites, live = [], []
    for st in all_states():
        i, m = st.get("incoming"), st.get("moved")
        if i:
            ips = hp_sites.resolve4(st["domain"])
            sites.append({"domain": st["domain"], "from": i["from"], "done": i.get("done", 0), "ips": ips, "here": bool(ip and ip in ips),
                          "cron": len(i.get("cron", [])), "ssl": bool(st.get("ssl")), "renamed": {k: v for k, v in i.get("dbmap", {}).items() if k != v}})
        elif m:
            live.append({"domain": st["domain"], "from": m["from"], "at": m["at"], "cert": bool((st.get("ssl") or {}).get("imported"))})
    mails = [{"domain": d, "from": x["from"], "pending": bool(x.get("pending"))} for d, x in sorted(own.load()["domains"].items()) if x.get("from")]
    return {"ip": ip, "sites": sites, "live": sorted(live, key=lambda x: -x["at"])[:20], "mails": mails, "busy": _BUSY.locked()}


def activate(d):
    with CONFIG_LOCK:
        st = load(d)
        i = st.get("incoming")
        if not i:
            raise HelperError("bu site beklemede değil")
        if not i.get("done"):
            raise HelperError("bu sitenin aktarımı yarım kalmış; önce yeniden eşitle")
        for j in st["cron"]:
            if j["id"] in i.get("cron", []):
                j["enabled"] = True
        hp_cron.install(st)
        st.pop("incoming")
        st["moved"] = {"from": i["from"], "at": int(time.time()), "ssl": i.get("ssl", False)}
        save(st)
    return st


def a_xfer_activate(p):
    st = activate(check_domain(p.get("domain")))
    threading.Thread(target=_ssl_auto, args=(st["domain"],), daemon=True).start()
    return {"active": st["domain"]}


def _ssl_auto(d):
    """Taşınan site HTTPS kullanıyorduysa DNS dönünce kendi sertifikasını alır (Let's Encrypt)."""
    st = load(d)
    m = st.get("moved") or {}
    if not ((st.get("ssl") or {}).get("imported") or (m.get("ssl") and not st.get("ssl"))) or time.time() - m.get("ssl_try", 0) < SSL_RETRY:
        return
    ip = hp_sites.server_ip()
    here = lambda n: bool(ip) and ip in hp_sites.resolve4(n)  # noqa: E731
    if not here(d):
        return
    with CONFIG_LOCK:
        st = load(d)
        st["moved"]["ssl_try"] = int(time.time())
        save(st)
    www = here(f"www.{d}")
    al = [a["name"] for a in st.get("aliases", [])]
    names = [d] + ([f"www.{d}"] if www else []) + [n for n in al if here(n)]
    start_job("ssl", f"SSL sertifikası: {d}", hp_sites._ssl_job, d, www, names, [n for n in al if n not in names], domain=d)


def check_live():
    """DNS'i bu sunucuya dönen siteleri devreye alır. Kaynakla aynı IP'deyse (aynı ağ) DNS'ten anlaşılamaz; elle alınır."""
    ip = hp_sites.server_ip()
    done = []
    for st in all_states():
        i = st.get("incoming")
        if i and i.get("done") and ip and ip in hp_sites.resolve4(st["domain"]) and ip not in hp_sites.resolve4(i["from"]) and not _BUSY.locked():
            activate(st["domain"])
            done.append(st["domain"])
        if st.get("moved") or st["domain"] in done:
            _ssl_auto(st["domain"])
    return done


def loop():
    time.sleep(90)
    while True:
        try:
            check_live()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(600)


ACTIONS = {
    "xfer_list": (a_xfer_list, "free"),
    "xfer_site": (a_xfer_site, "free"),
    "xfer_mail": (a_xfer_mail, "free"),
    "xfer_webmail": (a_xfer_webmail, "free"),
    "xfer_stream": (a_xfer_stream, "free"),
    "xfer_connect": (a_xfer_connect, "free"),
    "xfer_sources": (a_xfer_sources, "free"),
    "xfer_forget": (a_xfer_forget, "free"),
    "xfer_manifest": (a_xfer_manifest, "free"),
    "xfer_accounts": (a_xfer_accounts, "free"),
    "xfer_start": (a_xfer_start, "free"),
    "xfer_waiting": (a_xfer_waiting, "free"),
    "xfer_activate": (a_xfer_activate, "free"),
}
