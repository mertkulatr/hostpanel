"""İmzalı log arşivi: erişim kayıtlarını günlük paketler, birbirine zincirler, zaman damgalar ve uzağa kopyalar.

Her gece bir önceki gün için üç dosya oluşur (ARCHIVE/YYYY/):
  GÜN.tar.gz   kayıtlar: web.jsonl (bütün siteler, panel, webmail), mail.log, giris.jsonl, ssh.log, panel.log
  GÜN.json     tutanak: paketin ve içindeki dosyaların SHA-256 özetleri + bir önceki günün tutanağının özeti
  GÜN.tsr      tutanağın RFC 3161 zaman damgası (Kamu SM hesabı girilmişse)
Bir gün değiştirilir ya da silinirse sonraki günlerin zinciri bozulur; damga da bütün zincirin o tarihte var olduğunu
kanıtlar. Bu yüzden günde tek damga yeter ve damgasız geçen günler sonraki damganın kapsamına girer.

Kamu SM'ye yalnızca tutanağın özeti gider, kayıtların kendisi gitmez.
"""
import csv
import datetime as dt
import hashlib
import http.client
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import tarfile
import tempfile
import threading
import time
import traceback
import urllib.parse
import zipfile
from pathlib import Path

from hp_core import (
    CONFIG_LOCK, NGX_AVAIL, PANEL_DOMAIN, STATE_ROOT, HelperError, all_states, atomic, check_bool, check_int, run,
    spool_create, spool_unlink, start_job,
)

TAG = os.environ.get("HP_LOGARC_TAG", "")   # yalnızca testler: ayrı dizinler ve nginx dosyası
if TAG and not re.fullmatch(r"[a-z]{1,20}", TAG):
    raise SystemExit("HP_LOGARC_TAG gecersiz")
_S = f"-{TAG}" if TAG else ""
CONF_FILE = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT))) / "logarc.json"
ROOT = Path(f"/var/lib/hostpanel-log{_S}")
ARCHIVE, STATE_FILE, COMMIT = ROOT / "arsiv", ROOT / "durum.json", ROOT / "islem.json"
LOG_DIR = Path(f"/var/log/hostpanel-5651{_S}")
WEB_LOG = LOG_DIR / "web.log"
FMT = "hp_5651" + _S.replace("-", "_")
NGX_CONF = Path(f"/etc/nginx/conf.d/hostpanel-log{_S}.conf")
PANEL_DB = Path(os.environ.get("HP_TEST_DB") if TAG else "/opt/hostpanel/data/panel.db")
CA_FILE = Path(os.environ["HP_LOGARC_CA"]) if TAG == "logarc" else Path(__file__).with_name("kamusm-kok.pem")
TSA_URL = os.environ["HP_LOGARC_TSA"] if TAG and "HP_LOGARC_TSA" in os.environ else "http://zd.kamusm.gov.tr"
KEEP_MIN, KEEP_MAX = 365, 730   # 5651 sayılı Kanun md. 5: bir yıldan az, iki yıldan fazla olamaz
DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
TIME_PRE = b'{"zaman":"'
OID_SIGNED = bytes.fromhex("06092a864886f70d010702")
_LOCK = threading.RLock()     # durum dosyası ve paketleme
DEFAULTS = {"enabled": False, "keep_days": KEEP_MIN, "remote": False, "exclude": [], "tsa": {"enabled": False, "user": "", "password": ""}}


# ---------------- ayar ve durum ----------------

def load_conf():
    try:
        c = json.loads(CONF_FILE.read_text())
    except (OSError, ValueError):
        c = {}
    out = json.loads(json.dumps(DEFAULTS))
    out.update({k: v for k, v in c.items() if k in out and k != "tsa"})
    out["tsa"].update(c.get("tsa") or {})
    return out


def _state():
    s = {"days": [], "segments": {}, "first": "", "off": "", "gaps": [], "pruned": None, "errors": {}, "verify": None}
    try:
        s.update(json.loads(STATE_FILE.read_text()))
    except FileNotFoundError:
        pass
    return s


def _store(s):
    atomic(STATE_FILE, json.dumps(s), 0o600)


def _dirs():
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    ARCHIVE.mkdir(mode=0o700, exist_ok=True)
    # nginx işçileri dosyayı www-data olarak yeniden açar; site kullanıcıları dizine giremez
    LOG_DIR.mkdir(mode=0o750, parents=True, exist_ok=True)
    shutil.chown(LOG_DIR, "root", "www-data")
    os.chmod(LOG_DIR, 0o750)


def _today():
    return dt.date.today()


def _day(s):
    return dt.date.fromisoformat(s)


def _path(day, ext):
    return ARCHIVE / day[:4] / f"{day}.{ext}"


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while part := f.read(1024 * 1024):
            h.update(part)
    return h.hexdigest()


# ---------------- nginx ----------------

NGX_TEXT = f"""# Hostpanel imzali log arsivi - helper/hp_logarc.py uretir; elle duzenleme
log_format {FMT} escape=json '{{"zaman":"$time_iso8601","an":"$msec","kaynak_ip":"$remote_addr","kaynak_port":"$remote_port",'
    '"baglanan_ip":"$realip_remote_addr","baglanan_port":"$realip_remote_port","hedef_ip":"$server_addr","hedef_port":"$server_port",'
    '"alan":"$host","islem":"$request_method","sayfa":"$request_uri","protokol":"$server_protocol","sonuc":"$status","bayt":"$bytes_sent",'
    '"yonlendiren":"$http_referer","tarayici":"$http_user_agent"}}';
access_log {WEB_LOG} {FMT};
"""


def site_line(indent="    "):
    """Sitelerin nginx dosyasına eklenen satır (arşiv kapalıysa boş)."""
    return [f"{indent}access_log {WEB_LOG} {FMT};"] if NGX_CONF.exists() else []


def for_site(d):
    """Sitenin istekleri arşive yazılır mı? Yöneticinin arşiv dışı bıraktığı siteler yalnızca kendi günlük dosyalarını tutar."""
    return (not TAG or d.startswith("hplog")) and d not in load_conf()["exclude"]   # test, başka testlerin sitelerine dokunmaz


def _nginx(on):
    """Kaydı açar/kapatır: ortak dosya ve bütün siteler tek seferde değişir, nginx -t geçmezse hepsi geri alınır."""
    import hp_sites
    with CONFIG_LOCK:
        old = {NGX_CONF: NGX_CONF.read_text() if NGX_CONF.exists() else None}
        if on:
            atomic(NGX_CONF, NGX_TEXT, 0o644)
        else:
            NGX_CONF.unlink(missing_ok=True)
        for st in all_states():
            f = NGX_AVAIL / st["domain"]
            if f.is_file() and (not TAG or st["domain"].startswith("hplog")):
                text = hp_sites.render_site(st)
                if text != f.read_text():
                    old[f] = f.read_text()
                    atomic(f, text)

        def restore():
            for f, text in old.items():
                if text is None:
                    f.unlink(missing_ok=True)
                else:
                    atomic(f, text)
        if any((f.read_text() if f.exists() else None) != t for f, t in old.items()):
            hp_sites.nginx_test_reload(restore)


def _rotate():
    """web.log'u kenara alır; nginx yenisini açar. Eski işçilerin son satırları _split'te ertesi güne eklenir."""
    if not WEB_LOG.exists() or not WEB_LOG.stat().st_size:
        return
    os.rename(WEB_LOG, LOG_DIR / f"web-{time.time_ns()}.log")
    run(["nginx", "-s", "reopen"])
    for _ in range(50):
        if WEB_LOG.exists():
            break
        time.sleep(0.1)
    time.sleep(1)


def _split(day, out, carry, segments):
    """Bekleyen parçalardan o güne (ve öncesine) ait satırları ayırır; sonraki günlerinkini carry'ye yazar.
    Okunan yer kaydedilir: dosya hemen silinmez, sonradan eklenen satır bir sonraki pakete girer."""
    n, new, done, key = 0, {}, [], day.encode()
    for f in sorted(LOG_DIR.glob("web-*.log")):
        pos = segments.get(f.name, 0)
        with open(f, "rb") as src:
            src.seek(pos)
            for line in src:
                if not line.endswith(b"\n"):
                    break   # yazımı sürüyor
                pos += len(line)
                d = line[len(TIME_PRE):len(TIME_PRE) + 10]
                if line.startswith(TIME_PRE) and d > key and DAY_RE.fullmatch(d.decode("ascii", "replace")):
                    carry.write(line)
                else:
                    out.write(line)
                    n += 1
        if f.name in segments and f.stat().st_size == pos:
            done.append(f.name)      # ikinci okumada yeni satır yoksa silinebilir
        else:
            new[f.name] = pos
    return n, new, done


# ---------------- diğer kayıtlar ----------------

def _journal(day, out, *match):
    """O günün journal kayıtları; satır başında saat dilimli tam zaman bulunur."""
    nxt = (_day(day) + dt.timedelta(days=1)).isoformat()
    n = 0
    with tempfile.TemporaryFile() as err:
        p = subprocess.Popen(["journalctl", "--no-pager", "-q", "-o", "short-iso-precise", "--since", f"{day} 00:00:00",
                              "--until", f"{nxt} 00:00:00", *match], stdout=subprocess.PIPE, stderr=err, env=dict(os.environ, LC_ALL="C.UTF-8"))
        keep = False
        for line in p.stdout:
            if not line[:1].isspace():     # çok satırlı kaydın devamı boşlukla başlar
                keep = line.startswith(day.encode())
            if keep:
                out.write(line)
                n += 1
        if p.wait():
            err.seek(0)
            raise HelperError("journal okunamadı: " + err.read(500).decode("utf-8", "replace"))
    return n


def _mailcow(day, out):
    """mailcow kuruluysa posta kayıtları konteynerlerdedir."""
    if not shutil.which("docker"):
        return 0
    rc, names = run(["docker", "ps", "--format", "{{.Names}}"], timeout=60)
    if rc:
        return 0
    a = dt.datetime.combine(_day(day), dt.time()).astimezone()
    b = dt.datetime.combine(_day(day) + dt.timedelta(days=1), dt.time()).astimezone()
    n = 0
    for name in names.split():
        if re.search(r"mailcow.*(postfix|dovecot|sogo)-mailcow", name):
            p = subprocess.Popen(["docker", "logs", "--timestamps", "--since", a.isoformat(), "--until", b.isoformat(), name],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            for line in p.stdout:
                out.write(name.encode() + b" " + line)
                n += 1
            if p.wait():
                raise HelperError(f"{name} kaydı okunamadı")
    return n


def _logins(day, out):
    """Panel işlem kaydı: giriş yapan hesap, adres, zaman, işlem."""
    if not PANEL_DB.exists():
        return 0
    a = int(dt.datetime.combine(_day(day), dt.time()).timestamp())
    b = int(dt.datetime.combine(_day(day) + dt.timedelta(days=1), dt.time()).timestamp())
    c = sqlite3.connect(f"file:{PANEL_DB}?mode=ro", uri=True, timeout=30)
    try:
        n = 0
        for ts, who, ip, act, det in c.execute("SELECT ts,admin,ip,action,detail FROM audit WHERE ts>=? AND ts<? ORDER BY id", (a, b)):
            row = {"zaman": dt.datetime.fromtimestamp(ts).astimezone().isoformat(), "hesap": who, "kaynak_ip": ip, "islem": act, "ayrinti": det}
            out.write(json.dumps(row, ensure_ascii=False).encode() + b"\n")
            n += 1
        return n
    finally:
        c.close()


def _mail(day, out):
    return _journal(day, out, "SYSLOG_FACILITY=2") + _mailcow(day, out)


def _sessions(day, out):
    """Panel oturumları: o gün açılan ya da kapanan her oturum; giriş ve çıkış zamanı, IP, tarayıcı."""
    if not PANEL_DB.exists():
        return 0
    a = int(dt.datetime.combine(_day(day), dt.time()).timestamp())
    b = int(dt.datetime.combine(_day(day) + dt.timedelta(days=1), dt.time()).timestamp())
    iso = lambda t: dt.datetime.fromtimestamp(t).astimezone().isoformat() if t else None  # noqa: E731
    c = sqlite3.connect(f"file:{PANEL_DB}?mode=ro", uri=True, timeout=30)
    try:
        n = 0
        for u, ip, ua, start, end, how, by in c.execute("SELECT username,ip,ua,start,end,how,impersonator FROM session_log WHERE start>=? AND start<? OR end>=? AND end<? ORDER BY start",
                                                        (a, b, a, b)):
            row = {"hesap": u, "kaynak_ip": ip, "giris": iso(start), "cikis": iso(end) if end and end < b else None, "cikis_turu": how if end and end < b else None,
                   "adina_giren": by, "tarayici": ua}
            out.write(json.dumps(row, ensure_ascii=False).encode() + b"\n")
            n += 1
        return n
    finally:
        c.close()


def _ftp(day, out):
    import hp_ftp
    n = 0
    for f in sorted(hp_ftp.LOG.parent.glob("olay.log*"), key=lambda x: x.stat().st_mtime):
        with open(f, "rb") as src:
            for line in src:
                if line.startswith(day.encode()):
                    out.write(line)
                    n += 1
    return n


SOURCES = {
    "mail.log": ("E-posta sunucusu", _mail),
    "giris.jsonl": ("Panel girişleri ve işlemleri", _logins),
    "oturum.jsonl": ("Panel oturumları", _sessions),
    "ftp.log": ("FTP", _ftp),
    "ssh.log": ("SSH bağlantıları", lambda d, o: _journal(d, o, "SYSLOG_IDENTIFIER=sshd")),
    "panel.log": ("Panel ve webmail servisleri", lambda d, o: _journal(d, o, "_SYSTEMD_UNIT=hostpanel.service", "+", "_SYSTEMD_UNIT=hostpanel-webmail.service")),
}


# ---------------- paketleme ----------------

def _finish():
    """Yarım kalmış paketlemeyi tamamlar. Taşınacaklar ve yeni durum önce tek dosyaya yazıldığından, elektrik kesilse
    bile gün ya hiç paketlenmemiş ya tam paketlenmiş olur."""
    if not COMMIT.exists():
        shutil.rmtree(ROOT / "gecici", ignore_errors=True)
        return
    c = json.loads(COMMIT.read_text())
    for a, b in c["move"]:
        if os.path.exists(a):
            os.makedirs(os.path.dirname(b), mode=0o700, exist_ok=True)
            os.replace(a, b)
    _store(c["state"])
    for n in c["delete"]:
        (LOG_DIR / n).unlink(missing_ok=True)
    COMMIT.unlink()
    shutil.rmtree(ROOT / "gecici", ignore_errors=True)


def pending(s, enabled):
    """Paketlenmemiş, bitmiş günler."""
    if not s["first"]:
        return []
    end = _today() - dt.timedelta(days=1)
    if not enabled:
        if not s["off"]:
            return []
        end = min(end, _day(s["off"]))
    last = s["days"][-1]["day"] if s["days"] else (s["pruned"] or {}).get("day")
    d = _day(last) + dt.timedelta(days=1) if last else _day(s["first"])
    out = []
    while d <= end:
        iso = d.isoformat()
        if not any(a < iso < b for a, b in s["gaps"]):
            out.append(iso)
        d += dt.timedelta(days=1)
    return out


def seal(day, s):
    tmp = ROOT / "gecici"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(mode=0o700)
    files, warn = [], []
    carry_name = f"web-{time.time_ns()}-devir.log"
    # devreden satırlar aynı bölümde beklesin ki yeniden adlandırma tek adım olsun
    carry_tmp = LOG_DIR / f".{carry_name}"
    for f in LOG_DIR.glob(".web-*"):
        f.unlink()
    with open(tmp / "web.jsonl", "wb") as out, open(carry_tmp, "wb") as carry:
        os.fchmod(carry.fileno(), 0o600)
        n, segments, delete = _split(day, out, carry, s["segments"])
        carried = carry.tell()
        os.fsync(carry.fileno())
    counts = {"web.jsonl": n}
    for name, (label, fn) in SOURCES.items():
        with open(tmp / name, "wb") as out:
            try:
                counts[name] = fn(day, out)
            except (HelperError, OSError, sqlite3.Error, subprocess.SubprocessError) as e:
                counts[name] = 0
                warn.append(f"{label}: {e}"[:300])   # tutanağa yazılır; eksik kayıt gizlenmez
    pack = tmp / f"{day}.tar.gz"
    with tarfile.open(pack, "w:gz", compresslevel=6) as t:
        for name in counts:
            f = tmp / name
            t.add(f, arcname=f"{day}/{name}", filter=lambda ti: _owner(ti))
            files.append({"ad": name, "sha256": sha_file(f), "bayt": f.stat().st_size, "satir": counts[name]})
    prev = s["days"][-1] if s["days"] else s["pruned"]
    man = {"surum": 1, "gun": day, "sunucu": socket.gethostname(), "panel": PANEL_DOMAIN, "olusturma": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
           "paket": pack.name, "paket_sha256": sha_file(pack), "paket_bayt": pack.stat().st_size, "dosyalar": files, "uyarilar": warn,
           "onceki_gun": prev["day"] if prev else None, "onceki_tutanak_sha256": prev["sha"] if prev else None}
    if day == s["first"]:
        man["not"] = "arşivin ilk günü; kayıt gün içinde başladı"
    mf = tmp / f"{day}.json"
    mf.write_text(json.dumps(man, ensure_ascii=False, indent=1) + "\n")
    for f in (pack, mf):
        os.chmod(f, 0o400)
        with open(f, "rb") as fh:
            os.fsync(fh.fileno())
    rec = {"day": day, "sha": sha_file(mf), "size": man["paket_bayt"], "lines": sum(counts.values()), "warn": len(warn), "stamp": None, "remote": 0}
    new = json.loads(json.dumps(s))
    new["days"].append(rec)
    new["segments"] = segments
    move = [[str(pack), str(_path(day, "tar.gz"))], [str(mf), str(_path(day, "json"))]]
    if carried:
        move.append([str(carry_tmp), str(LOG_DIR / carry_name)])
    else:
        carry_tmp.unlink()
    atomic(COMMIT, json.dumps({"move": move, "delete": delete, "state": new}), 0o600)
    _finish()
    return new


def _owner(ti):
    ti.uid = ti.gid = 0
    ti.uname = ti.gname = "root"
    ti.mode = 0o400
    return ti


def prune(s, keep):
    limit = (_today() - dt.timedelta(days=keep)).isoformat()
    n = 0
    while len(s["days"]) > 1 and s["days"][0]["day"] < limit:
        d = s["days"].pop(0)
        s["pruned"] = {"day": d["day"], "sha": d["sha"]}
        _store(s)      # önce durum: silme yarım kalırsa zincir yine doğru yerden başlar
        for ext in ("tar.gz", "json", "tsr"):
            _path(d["day"], ext).unlink(missing_ok=True)
        n += 1
    return n


# ---------------- Kamu SM zaman damgası ----------------

def _der(tag, body):
    n = len(body)
    size = bytes([n]) if n < 128 else (lambda b: bytes([0x80 | len(b)]) + b)(n.to_bytes((n.bit_length() + 7) // 8, "big"))
    return bytes([tag]) + size + body


def _der_int(n):
    return _der(2, n.to_bytes(n.bit_length() // 8 + 1, "big"))


def identity(user, password, imprint):
    """Kamu SM'nin kimlik başlığı (ESYAReqEx): özet, paroladan türetilen anahtarla şifrelenir. 100 tur protokolün
    kendisidir, değiştirilemez; bağlantı da http olduğundan uzun parola kullanılmalıdır."""
    try:
        from cryptography.hazmat.backends import default_backend
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError:
        raise HelperError("python3-cryptography kurulu değil (sudo apt install python3-cryptography)")
    iv = secrets.token_bytes(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), iv, 100, 32)
    pad = 16 - len(imprint) % 16
    e = Cipher(algorithms.AES(key), modes.CBC(iv), default_backend()).encryptor()
    enc = e.update(imprint + bytes([pad]) * pad) + e.finalize()
    return _der(0x30, _der_int(int(user)) + _der(4, iv) + _der_int(100) + _der(4, iv) + _der(4, enc)).hex()


def _post(body, headers):
    u = urllib.parse.urlsplit(TSA_URL)
    c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=30)
    try:
        c.request("POST", "/", body=body, headers={"Content-Type": "application/timestamp-query", "User-Agent": "Hostpanel", **headers})
        r = c.getresponse()
        data = r.read(65536)
    except (OSError, http.client.HTTPException) as e:
        raise HelperError(f"Kamu SM'ye ulaşılamadı: {e}")
    finally:
        c.close()
    if r.status != 200:
        raise HelperError(f"Kamu SM yanıt vermedi (HTTP {r.status})")
    return data


def _text(body):
    """Hata yanıtındaki okunabilir metin (ör. 'User 999 is not known')."""
    found = [m.decode() for m in re.findall(rb"[\x20-\x7e]{4,300}", body) if re.search(rb"[A-Za-z]{3}", m)]
    return (": " + " ".join(found)[:300]) if found else ""


def _der_len(b, i):
    n = b[i + 1]
    if n < 128:
        return i + 2, n
    k = n & 127
    return i + 2 + k, int.from_bytes(b[i + 2:i + 2 + k], "big")


def _response(body):
    """Yanıtı TimeStampResp'e çevirir; yalnızca imzalı belirteç geldiyse 'verildi' durumuyla sarar."""
    pos = body.find(OID_SIGNED)
    if pos < 0:
        raise HelperError("Kamu SM damga vermedi" + _text(body))
    start, _ = _der_len(body, 0)
    if body[start:start + 1] == b"\x30":
        return body
    if start == pos:
        return _der(0x30, _der(0x30, _der_int(0)) + body)
    raise HelperError("Kamu SM yanıtı çözülemedi")


def credits(t):
    ms = str(int(time.time() * 1000))
    body = _post(b"", {"identity": identity(t["user"], t["password"], hashlib.sha1((t["user"] + ms).encode()).digest()),
                       "credit_req": t["user"], "credit_req_time": ms})
    m = re.search(rb"\d+", body)
    if not m or not re.fullmatch(rb"[\x20-\x7e\s]*", body) or re.search(rb"error|hata|unknown|not known|invalid", body, re.I):
        raise HelperError("Kamu SM hesabı doğrulanamadı" + _text(body))
    return int(m[0])


def _tsinfo(tsr):
    rc, out = run(["openssl", "ts", "-reply", "-in", str(tsr), "-text"])
    t, n = re.search(r"^Time stamp:\s*(.+)$", out, re.M), re.search(r"^Serial number:\s*(\S+)", out, re.M)
    if rc or not t or not n:
        raise HelperError("zaman damgası okunamadı")
    ts = dt.datetime.strptime(re.sub(r"\.\d+", "", t[1]).replace(" GMT", "").strip(), "%b %d %H:%M:%S %Y")
    return int(ts.replace(tzinfo=dt.timezone.utc).timestamp()), n[1]


def _tsverify(tsr, *what):
    """Damga bu veriye mi ait ve Kamu SM köküne zincirleniyor mu. Süre, damganın atıldığı ana göre denetlenir:
    imzacı sertifikası sonradan dolsa da eski damga geçerli kalır."""
    ts, _ = _tsinfo(tsr)
    rc, out = run(["openssl", "ts", "-verify", *what, "-in", str(tsr), "-CAfile", str(CA_FILE), "-attime", str(ts)])
    if rc == 0 and "Verification: OK" in out:
        return ""
    m = re.findall(r"error:[^\n]*|unable to[^\n]*|[^\n]*mismatch[^\n]*", out)
    return (m[-1] if m else out.strip())[-200:] or "doğrulanamadı"


def _belongs(tsr, digest, nonce):
    """Özet ve tek kullanımlık sayı isteğimizdekiyle aynı mı (imza zincirinden bağımsız)."""
    rc, out = run(["openssl", "ts", "-reply", "-in", str(tsr), "-text"])
    dump = "".join(re.findall(r"^\s+[0-9a-f]{4} - ((?:[0-9a-f]{2}[ -]?){1,16})", out, re.M))
    n = re.search(r"^Nonce:\s*0x([0-9A-Fa-f]+)", out, re.M)
    return rc == 0 and digest in re.sub(r"[ -]", "", dump) and bool(n) and int(n[1], 16) == nonce


def stamp(day, t):
    """GÜN.json tutanağını damgalar. Kök tanınmasa da damga saklanır (kontör boşa gitmez) ama 'güvenilir' sayılmaz."""
    man = _path(day, "json")
    digest = sha_file(man)
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        qf, rf = Path(tmp, "q"), Path(tmp, "r")
        rc, out = run(["openssl", "ts", "-query", "-digest", digest, "-sha256", "-cert", "-out", str(qf)])
        rc2, text = run(["openssl", "ts", "-query", "-in", str(qf), "-text"])
        m = re.search(r"^Nonce:\s*0x([0-9A-Fa-f]+)", text, re.M)
        if rc or rc2 or not m:
            raise HelperError("damga isteği hazırlanamadı: " + out[-200:])
        rf.write_bytes(_response(_post(qf.read_bytes(), {"identity": identity(t["user"], t["password"], bytes.fromhex(digest))})))
        ts, serial = _tsinfo(rf)
        if not _belongs(rf, digest, int(m[1], 16)):
            raise HelperError("gelen damga bu tutanağa ait değil")
        err = _tsverify(rf, "-queryfile", str(qf))
        _write(_path(day, "tsr"), rf.read_bytes())
    return {"ts": ts, "serial": serial, "ok": not err, "err": err}


def _write(dst, data):
    tmp = dst.with_name("." + dst.name)
    with open(tmp, "wb") as f:
        os.fchmod(f.fileno(), 0o400)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, dst)


def stamp_last(c, s):
    """Son paket damgasızsa damgalar; öncekiler zincirle bu damganın kapsamına girer."""
    if not c["tsa"]["enabled"] or not s["days"] or s["days"][-1]["stamp"]:
        return False
    d = s["days"][-1]
    d["stamp"] = stamp(d["day"], c["tsa"])
    d["remote"] = 0
    _store(s)
    return True


# ---------------- harici kopya ----------------

def _remote_conf():
    """Uzak yedekteki bağlantı; kendi klasöründe durur, uzak yedeğin saklama süresi buraya işlemez."""
    import hp_remote
    r = hp_remote.load_conf()
    ready = {"sftp": r["sftp"]["host"], "s3": r["s3"]["bucket"], "local": r["local"]["dir"]}.get(r["type"])
    if not ready:
        return None
    r["path"] = r["path"].strip("/") + "-log"
    return r


def push(c, s):
    import hp_remote
    todo = [d for d in s["days"] if not d["remote"]]
    if not c["remote"] or not todo:
        return 0
    r = _remote_conf()
    if not r:
        raise HelperError("harici sunucu tanımlı değil (Ayarlar > Uzak yedek)")
    if not hp_remote.rclone_ok():
        raise HelperError("rclone kurulu değil")
    if r["type"] == "sftp" and not hp_remote.KNOWN.exists():
        hp_remote._keyscan(r)
    # --immutable: uzaktaki kopya hiçbir zaman değiştirilmez; burada oynanmış bir dosya oradakinin üstüne yazılamaz
    rc, out = hp_remote.rclone(r, "copy", str(ARCHIVE), hp_remote.target(r), "--immutable", "--filter", "- .*", "--filter", "+ *.tar.gz",
                               "--filter", "+ *.json", "--filter", "+ *.tsr", "--filter", "- *", timeout=6 * 3600)
    if rc:
        raise HelperError("harici kopya: " + ("uzaktaki dosya buradakinden farklı, üstüne yazılmadı" if "immutable" in out else hp_remote._err(out)))
    now = int(time.time())
    for d in todo:
        d["remote"] = now
    _store(s)
    hp_remote.rclone(r, "delete", hp_remote.target(r), "--min-age", f"{c['keep_days'] + 2}d", timeout=3600)
    return len(todo)


# ---------------- doğrulama ----------------

def verify(s, days=None, tick=None):
    """Bütün zinciri, özetleri ve damgaları denetler; `days` verilirse yalnızca son o kadar paketin içeriği okunur."""
    bad, stamped = [], 0
    prev = s["pruned"]
    full_from = len(s["days"]) - days if days else 0
    for i, d in enumerate(s["days"]):
        day, man = d["day"], _path(d["day"], "json")
        if tick and i % 30 == 29:
            tick(i + 1)
        try:
            if sha_file(man) != d["sha"]:
                bad.append(f"{day}: tutanak değiştirilmiş")
            m = json.loads(man.read_text())
            if (m["onceki_tutanak_sha256"], m["onceki_gun"]) != ((prev["sha"], prev["day"]) if prev else (None, None)):
                bad.append(f"{day}: önceki günle zinciri kopuk")
            if i >= full_from and sha_file(_path(day, "tar.gz")) != m["paket_sha256"]:
                bad.append(f"{day}: kayıt paketi değiştirilmiş")
        except FileNotFoundError as e:
            bad.append(f"{day}: {os.path.basename(str(e.filename))} dosyası yok")
        except (OSError, ValueError, KeyError, TypeError) as e:
            bad.append(f"{day}: tutanak okunamadı ({type(e).__name__})")
        if prev:
            x = _day(prev["day"]) + dt.timedelta(days=1)
            while x.isoformat() < day:
                if not any(a < x.isoformat() < b for a, b in s["gaps"]):
                    bad.append(f"{x.isoformat()}: gün eksik")
                x += dt.timedelta(days=1)
        if d["stamp"]:
            try:
                err = _tsverify(_path(day, "tsr"), "-digest", d["sha"])
            except (HelperError, OSError):
                err = "damga dosyası yok ya da bozuk"
            if err:
                bad.append(f"{day}: zaman damgası doğrulanamadı ({err})")
            else:
                stamped += 1
                d["stamp"].update(ok=True, err="")
        prev = d
    return {"ts": int(time.time()), "days": len(s["days"]), "stamped": stamped, "full": not days, "bad": bad[:200]}


# ---------------- zamanlanmış çalışma ----------------

def _step(s, name, fn):
    """Bir adımın hatası ötekileri durdurmaz; ne zamandan beri sürdüğü saklanır."""
    try:
        r = fn()
        if s["errors"].pop(name, None):
            _store(s)
        return r
    except Exception as e:  # noqa: BLE001
        if not isinstance(e, HelperError):
            traceback.print_exc()
        old = s["errors"].get(name) or {}
        s["errors"][name] = {"since": old.get("since") or int(time.time()), "last": int(time.time()), "msg": str(e)[:400] or type(e).__name__}
        _store(s)
        return None


def work(log=lambda m: None, force=False):
    """Biten günleri paketler, damgalar, uzağa kopyalar, süresi dolanı siler."""
    with _LOCK:
        c = load_conf()
        if not ROOT.is_dir():
            return
        _finish()
        s = _state()
        todo = pending(s, c["enabled"])
        if todo and time.time() - _midnight() > 240 or todo and (force or len(todo) > 1):
            _rotate()
            for day in todo:
                log(f"{day} paketleniyor")
                new = _step(s, "paket", lambda day=day, s=s: seal(day, s))
                if not new:
                    log("HATA: " + s["errors"]["paket"]["msg"])
                    break
                s = new
                if s["errors"].pop("paket", None):
                    _store(s)
                log(f"   {s['days'][-1]['lines']} kayıt, {s['days'][-1]['size'] / 1024:.0f} KB")
        ready = lambda k: force or time.time() - s["errors"].get(k, {}).get("last", 0) > 3500  # noqa: E731
        if ready("damga") and _step(s, "damga", lambda: stamp_last(c, s)):
            log(f"{s['days'][-1]['day']} zaman damgası alındı")
        if ready("uzak"):
            n = _step(s, "uzak", lambda: push(c, s))
            if n:
                log(f"{n} gün harici sunucuya kopyalandı")
        prune(s, c["keep_days"])
        if s["days"] and (not s["verify"] or time.time() - s["verify"]["ts"] > 7 * 86400):
            s["verify"] = verify(s, days=30)
            _store(s)
        return s


def _midnight():
    return dt.datetime.combine(_today(), dt.time()).timestamp()


def loop():
    time.sleep(60)
    while True:
        try:
            work()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(300)


def problems():
    """Bildirimler ve sayfa için süren sorunlar: [(anahtar, metin)]"""
    c = load_conf()
    if not c["enabled"] or not ROOT.is_dir():
        return []
    try:
        s = _state()
    except (OSError, ValueError):
        return [("durum", "arşivin durum dosyası okunamıyor")]
    out, now = [], time.time()
    if len(pending(s, True)) > 1 or pending(s, True) and now - _midnight() > 6 * 3600:
        out.append(("paket", "dünün kayıtları paketlenemedi" + (": " + s["errors"]["paket"]["msg"] if "paket" in s["errors"] else "")))
    for k, label in (("damga", "zaman damgası alınamıyor"), ("uzak", "harici sunucuya kopyalanamıyor")):
        e = s["errors"].get(k)
        if e and now - e["since"] > 6 * 3600:
            out.append((k, f"{label}: {e['msg']}"))
    if s["verify"] and s["verify"]["bad"]:
        out.append(("dogrulama", f"doğrulama {len(s['verify']['bad'])} sorun buldu: {s['verify']['bad'][0]}"))
    if not NGX_CONF.exists():
        out.append(("nginx", "web kaydı kapalı: nginx ayar dosyası silinmiş"))
    return out


# ---------------- dışa aktarma ----------------

README = """HOSTPANEL IMZALI LOG ARSIVI - DISA AKTARMA
===========================================
Sunucu     : {host}
Donem      : {a} - {b}
Suzgec     : {f}
Hazirlanma : {now}

sonuclar/   suzgece uyan kayitlar (okumak icin; ozgun kayit degildir)
tutanak/    her gunun tutanagi (.json) ve varsa zaman damgasi (.tsr)
paket/      ozgun gunluk paketler ("ozgun paketler" secildiyse)
kamusm-kok.pem  Kamu SM kok sertifikalari

NASIL DOGRULANIR? (Hostpanel gerekmez)
1) Paket degismemis mi:     sha256sum paket/GUN.tar.gz   -> tutanaktaki "paket_sha256" ile ayni olmali
2) Zincir:                  sha256sum tutanak/GUN.json   -> ertesi gunun tutanagindaki "onceki_tutanak_sha256" ile ayni olmali
3) Zaman damgasi:           openssl ts -verify -data tutanak/GUN.json -in tutanak/GUN.tsr -CAfile kamusm-kok.pem
   Damgasiz bir gun, zincirle bagli oldugu sonraki ilk damganin kapsamindadir.
Damganin zamani:            openssl ts -reply -in tutanak/GUN.tsr -text

Bu dosya kisisel veri icerir; yalnizca yetkili kisi ve kurumlarla paylasilmalidir.
"""
COLS = ["zaman", "kaynak_ip", "kaynak_port", "baglanan_ip", "baglanan_port", "hedef_ip", "hedef_port", "alan", "islem", "sayfa", "protokol",
        "sonuc", "bayt", "yonlendiren", "tarayici"]


def _cell(v):
    v = str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v   # hesap tablosunda formül olarak çalışmasın


def _filters(p):
    a, b = str(p.get("from", "")), str(p.get("to", ""))
    try:
        if not DAY_RE.fullmatch(a) or not DAY_RE.fullmatch(b) or _day(a) > _day(b):
            raise ValueError
    except ValueError:
        raise HelperError("tarih aralığı geçersiz")
    net, ip = None, str(p.get("ip", "")).strip()
    if ip:
        try:
            net = ipaddress.ip_network(ip, strict=False)
        except ValueError:
            raise HelperError("IP adresi geçersiz")
    text = str(p.get("text", "")).strip().lower()
    if not re.fullmatch(r"[^\s\"'\\]{0,253}", text):
        raise HelperError("alan adı / e-posta adresi geçersiz")
    return a, b, net, text


IP_TOKEN = re.compile(r"(?<![\w.:])(?:\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F:]*:[0-9a-fA-F:.]+)(?![\w:])")


def _in(net, value):
    try:
        ip = ipaddress.ip_address(value)
        return ip in net or getattr(ip, "ipv4_mapped", None) is not None and ip.ipv4_mapped in net
    except (ValueError, TypeError):
        return False


def _match(line, net, text):
    """Satır metni süzgece uyuyor mu (posta, giriş ve ssh kayıtları)."""
    return (not text or text in line.lower()) and (not net or any(_in(net, x) for x in IP_TOKEN.findall(line)))


def _export(job, a, b, net, text, full):
    days = [d["day"] for d in _state()["days"] if a <= d["day"] <= b]
    if not days:
        raise HelperError("bu aralıkta paketlenmiş gün yok (bugünün kayıtları gece paketlenir)")
    token, fd = spool_create()
    total = 0
    try:
        with os.fdopen(fd, "wb") as raw, zipfile.ZipFile(raw, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("BENIOKU.txt", README.format(host=PANEL_DOMAIN or socket.gethostname(), a=a, b=b, now=dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                                                    f=", ".join(filter(None, [f"IP {net}" if net else "", text])) or "yok (butun kayitlar)"))
            z.write(CA_FILE, "kamusm-kok.pem")
            for day in days:
                job.log(f"{day} taranıyor")
                pack = _path(day, "tar.gz")
                if sha_file(pack) != json.loads(_path(day, "json").read_text())["paket_sha256"]:
                    job.log(f"   UYARI: {day} paketinin özeti tutanakla uyuşmuyor")
                with tarfile.open(pack) as t:
                    for m in t:
                        name = m.name.split("/")[-1]
                        n, web = 0, name == "web.jsonl"
                        with z.open(f"sonuclar/{day}-{name.replace('.jsonl', '.csv') if web else name}", "w", force_zip64=True) as out:
                            if web:
                                out.write("\ufeff".encode() + _csv(COLS))
                            for line in t.extractfile(m):
                                s = line.decode("utf-8", "replace")
                                if web:
                                    try:
                                        r = json.loads(s)
                                    except ValueError:
                                        continue
                                    if net and not (_in(net, r.get("kaynak_ip")) or _in(net, r.get("baglanan_ip"))):
                                        continue
                                    if text and text != r.get("alan", "").lower() and not r.get("alan", "").lower().endswith("." + text):
                                        continue
                                    out.write(_csv([r.get(k, "") for k in COLS]))
                                elif _match(s, net, text):
                                    out.write(line)
                                else:
                                    continue
                                n += 1
                        total += n
                        job.log(f"   {name}: {n} kayıt")
                for ext in ("json", "tsr"):
                    if _path(day, ext).exists():
                        z.write(_path(day, ext), f"tutanak/{day}.{ext}")
                if full:
                    z.write(pack, f"paket/{pack.name}", zipfile.ZIP_STORED)
    except BaseException:
        spool_unlink(token)
        raise
    return {"token": token, "name": f"log-{a}_{b}.zip", "lines": total}


def _csv(row):
    f = io.StringIO()
    csv.writer(f).writerow([_cell(v) for v in row])
    return f.getvalue().encode()


# ---------------- işlemler ----------------

def a_logarc_get(p):
    c = load_conf()
    c["tsa"]["has_password"] = bool(c["tsa"].pop("password"))
    out = {"conf": c, "keep_min": KEEP_MIN, "keep_max": KEEP_MAX, "days": [], "problems": problems(), "size": 0, "total": 0}
    r = _remote_conf()
    out["remote"] = {"type": r["type"], "path": r["path"]} if r else None
    if ROOT.is_dir():
        s = _state()
        cover = None
        days = []
        for d in reversed(s["days"]):   # damgasız gün, sonraki ilk güvenilir damganın kapsamındadır
            if d["stamp"] and d["stamp"]["ok"]:
                cover = d["day"]
            days.append({**d, "cover": cover})
        n = check_int(p.get("limit", 60), 1, KEEP_MAX + 10, "limit")
        out.update(days=days[:n], total=len(days), size=sum(d["size"] for d in days), errors=s["errors"], verify=s["verify"], first=s["first"], off=s["off"],
                   today=WEB_LOG.stat().st_size if WEB_LOG.exists() else 0, pending=len(pending(s, c["enabled"])))
    return out


def a_logarc_exclude(p):
    """Tek siteyi arşivin dışına alır ya da geri ekler. Arşivde duran eski kayıtlara dokunmaz."""
    d, on = str(p.get("domain", "")), check_bool(p.get("excluded"), "excluded")
    if d not in {st["domain"] for st in all_states()}:
        raise HelperError("site bulunamadı")
    if not _LOCK.acquire(timeout=20):
        raise HelperError("arşiv şu anda paketleme ya da kopyalama yapıyor; birkaç dakika sonra yeniden dene")
    try:
        c = load_conf()
        old = json.dumps(c)
        c["exclude"] = sorted(set(c["exclude"]) - {d} | ({d} if on else set()))
        atomic(CONF_FILE, json.dumps(c), 0o600)
        try:
            _nginx(c["enabled"])
        except Exception:
            atomic(CONF_FILE, old, 0o600)
            raise
    finally:
        _LOCK.release()
    return {"exclude": c["exclude"]}


def a_logarc_save(p):
    enabled, remote = check_bool(p.get("enabled"), "enabled"), check_bool(p.get("remote"), "remote")
    keep = check_int(p.get("keep_days"), KEEP_MIN, KEEP_MAX, "saklama süresi")
    t = p.get("tsa") or {}
    user, pw = str(t.get("user", "")).strip(), t.get("password")
    on = check_bool(t.get("enabled"), "tsa")
    if user and not re.fullmatch(r"\d{1,9}", user):
        raise HelperError("Kamu SM müşteri numarası yalnızca rakamdan oluşur")
    if remote and not _remote_conf():
        raise HelperError("harici kopya için önce Ayarlar > Uzak yedek bölümünde hedef sunucuyu tanımla")
    if not _LOCK.acquire(timeout=20):    # ilk harici kopya uzun sürebilir
        raise HelperError("arşiv şu anda paketleme ya da kopyalama yapıyor; birkaç dakika sonra yeniden dene")
    try:
        c = load_conf()
        was = c["enabled"]
        old_user = c["tsa"]["user"]
        if isinstance(pw, str) and pw:
            if len(pw) > 200:
                raise HelperError("parola çok uzun")
            c["tsa"]["password"] = pw
        elif user != old_user:
            c["tsa"]["password"] = ""     # başka hesabın parolası yeni numarayla gönderilmesin
        if on and not (user and c["tsa"]["password"]):
            raise HelperError("zaman damgası için Kamu SM müşteri numarası ve parolası gerekli")
        c["tsa"].update(enabled=on, user=user)
        c.update(enabled=enabled, keep_days=keep, remote=remote)
        if enabled or ROOT.is_dir():
            _dirs()
            _finish()
            s = _state()
            today = _today().isoformat()
            if enabled and not was:
                _nginx(True)
                if not s["first"]:
                    s["first"] = today
                elif s["off"] and s["off"] < today:
                    s["gaps"].append([s["off"], today])     # kapalı kalınan günler zincirde bilinçli boşluktur
                s["off"] = ""
            elif was and not enabled:
                _nginx(False)
                s["off"] = today
            if not on:
                s["errors"].pop("damga", None)
            if not remote:
                s["errors"].pop("uzak", None)
            _store(s)
        atomic(CONF_FILE, json.dumps(c), 0o600)
    finally:
        _LOCK.release()
    return {"enabled": enabled}


def a_logarc_test(p):
    """Kontör sorgusu ücretsizdir; hesabın doğru olduğunu damga harcamadan gösterir."""
    t = load_conf()["tsa"]
    if not t["user"] or not t["password"]:
        raise HelperError("önce Kamu SM müşteri numarası ve parolasını kaydet")
    return {"credits": credits(t)}


def _run_job(job):
    s = work(job.log, force=True)
    if not s:
        raise HelperError("arşiv açık değil")
    if s["errors"]:
        raise HelperError("; ".join(f"{k}: {e['msg']}" for k, e in s["errors"].items()))
    if not s["days"]:
        job.log("Henüz bitmiş gün yok; ilk paket bu gece yarısından sonra oluşur.")
    return {"days": len(s["days"])}


def a_logarc_run(p):
    return start_job("logarc", "Log arşivi: paketle, damgala, kopyala", _run_job)


def _verify_job(job):
    with _LOCK:
        s = _state()
        r = s["verify"] = verify(s, tick=lambda n: job.log(f"{n} gün denetlendi"))
        _store(s)
    for b in r["bad"]:
        job.log("SORUN: " + b)
    if r["bad"]:
        raise HelperError(f"{len(r['bad'])} sorun bulundu")
    job.log(f"{r['days']} günün paketi ve zinciri sağlam, {r['stamped']} zaman damgası geçerli")
    return r


def a_logarc_verify(p):
    if not ROOT.is_dir():
        raise HelperError("henüz arşiv yok")
    return start_job("logarc", "Log arşivi doğrulama", _verify_job)


def a_logarc_export(p):
    if not ROOT.is_dir():
        raise HelperError("henüz arşiv yok")
    a, b, net, text = _filters(p)
    return start_job("logexport", f"Log dışa aktarma: {a} - {b}", _export, a, b, net, text, p.get("full") is True)


ACTIONS = {
    "logarc_get": (a_logarc_get, "free"),
    "logarc_save": (a_logarc_save, "free"),
    "logarc_exclude": (a_logarc_exclude, "free"),
    "logarc_test": (a_logarc_test, "free"),
    "logarc_run": (a_logarc_run, "free"),
    "logarc_verify": (a_logarc_verify, "free"),
    "logarc_export": (a_logarc_export, "free"),
}
