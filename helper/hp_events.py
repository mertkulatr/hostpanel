"""Detaylı loglar: kim, hangi IP'den, ne zaman, ne yaptı. Kaynaklardan toplanır, aranabilir tek veritabanında (olay.db) bir yıl saklanır.

  oturum   panel giriş ve çıkışları (panel.db session_log) + hatalı girişler
  islem    panelde yapılan diğer işlemler (panel.db audit)
  dosya    dosya oluşturma, değiştirme, silme...: panelin dosya yöneticisi ve FTP
  ftp      FTP oturumları ve hatalı girişler
  eposta   IMAP, POP3, SMTP ve webmail oturumları: başlangıç, bitiş, IP, protokol, aktarılan veri, hatalı girişler
  sistem   panelin ve posta sisteminin gönderdiği bildirim, doğrulama ve şifre sıfırlama iletileri (kod ve bağlantı yazılmaz)
  mesaj    iletiler: kuyruk numarası, Message-ID, gönderen, alıcılar, boyut, sonuç. Konu ve gövde hiçbir yerde kaydedilmez.

Bu veritabanı arama içindir; değiştirilemez özgün kayıtlar her gece imzalı arşive (hp_logarc) girer.
"""
import csv
import io
import ipaddress
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path

import hp_mailwhy as WHY
from hp_core import STATE_ROOT, WEB_ROOT, HelperError, check_domain, check_int, run, spool_create, spool_unlink

CONF_DIR = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT)))
DB_FILE = CONF_DIR / "olay.db"
PANEL_DB = Path(os.environ.get("HP_TEST_DB") or "/opt/hostpanel/data/panel.db")
JOURNAL = os.environ.get("HP_MIGRATE", "1") == "1"     # testler canlı günlüğü okumaz
KEEP = 366 * 86400      # 5651: bir yıldan az olamaz
VIEWS = ("oturum", "islem", "dosya", "ftp", "eposta", "mesaj", "sistem")
_LOCK, _LAST = threading.Lock(), [0.0]
SCHEMA = """
CREATE TABLE IF NOT EXISTS event(id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, kind TEXT NOT NULL, action TEXT, ok INTEGER DEFAULT 1, user TEXT DEFAULT '',
  domain TEXT DEFAULT '', ip TEXT DEFAULT '', lip TEXT DEFAULT '', proto TEXT DEFAULT '', detail TEXT DEFAULT '', sess TEXT DEFAULT '', end INTEGER,
  bin INTEGER, bout INTEGER);
CREATE INDEX IF NOT EXISTS event_kind ON event(kind, ts);
CREATE INDEX IF NOT EXISTS event_sess ON event(sess) WHERE sess<>'';
CREATE TABLE IF NOT EXISTS msg(id INTEGER PRIMARY KEY, qid TEXT, ts INTEGER NOT NULL, end INTEGER, proto TEXT DEFAULT '', ip TEXT DEFAULT '', user TEXT DEFAULT '',
  msgid TEXT DEFAULT '', mfrom TEXT DEFAULT '', size INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS msg_ts ON msg(ts);
CREATE INDEX IF NOT EXISTS msg_qid ON msg(qid);
CREATE INDEX IF NOT EXISTS msg_msgid ON msg(msgid);
CREATE TABLE IF NOT EXISTS rcpt(mid INTEGER, ts INTEGER, addr TEXT, orig TEXT DEFAULT '', relay TEXT DEFAULT '', dsn TEXT DEFAULT '', status TEXT, detail TEXT DEFAULT '',
  n INTEGER DEFAULT 1, UNIQUE(mid, addr));
CREATE TABLE IF NOT EXISTS wmsend(msgid TEXT PRIMARY KEY, ts INTEGER, ip TEXT);
CREATE TABLE IF NOT EXISTS cur(k TEXT PRIMARY KEY, v TEXT);
"""


def _db():
    new = not DB_FILE.exists()
    c = sqlite3.connect(f"file:{DB_FILE}", uri=True, timeout=30)
    if new:
        os.chmod(DB_FILE, 0o600)
        c.execute("PRAGMA journal_mode=WAL")
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    if not _get(c, "destek"):     # 2.28.3 ve öncesinde yönetici girişi yalnızca ayrıntı metninden belliydi
        with c:
            c.execute("UPDATE event SET action='destek' WHERE kind='eposta' AND proto='Webmail' AND ok=1 AND action='login' AND detail LIKE 'yönetici % açtı, %'")
            _set(c, "destek", 1)
    return c


def _get(c, k, default=None):
    r = c.execute("SELECT v FROM cur WHERE k=?", (k,)).fetchone()
    return json.loads(r[0]) if r else default


def _set(c, k, v):
    c.execute("INSERT INTO cur VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, json.dumps(v)))


def _ip(s):
    s = (s or "").strip("[]")
    return s[7:] if s.startswith("::ffff:") and "." in s else s


def _dom(user):
    return user.rpartition("@")[2].lower() if "@" in (user or "") else ""


def _add(c, ts, kind, action, **k):
    cols = {"ts": int(ts), "kind": kind, "action": action, **k}
    cols["detail"] = str(cols.get("detail", ""))[:2000]
    c.execute(f"INSERT INTO event({','.join(cols)}) VALUES({','.join('?' * len(cols))})", tuple(cols.values()))


def _end(c, sess, ts, **k):
    """Oturumun bitişini yazar; açık başlangıç kaydı yoksa bir şey yapmaz."""
    r = c.execute("SELECT id FROM event WHERE sess=? AND end IS NULL AND ok=1 AND action IN ('login','destek') ORDER BY id DESC LIMIT 1", (sess,)).fetchone()
    if r:
        sets = {"end": int(ts), **k}
        c.execute(f"UPDATE event SET {','.join(x + '=?' for x in sets)} WHERE id=?", (*sets.values(), r[0]))


# ---------------- panel ----------------

DETAIL_DOMAIN = re.compile(r"^((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9])(?=[:\s]|$)")


def _panel():
    c = sqlite3.connect(f"file:{PANEL_DB}?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def from_panel(c):
    if not PANEL_DB.exists():
        return
    last = _get(c, "audit", 0)
    p = _panel()
    try:
        rows = p.execute("SELECT id,ts,admin,ip,action,detail FROM audit WHERE id>? ORDER BY id LIMIT 200000", (last,)).fetchall()
    finally:
        p.close()
    for r in rows:
        act, det = r["action"] or "", r["detail"] or ""
        ok = not act.endswith(":HATA")
        kind = "dosya" if act.startswith("file_") else "islem"
        m = DETAIL_DOMAIN.match(det)
        if m and kind == "dosya":
            det = "/" + det[m.end():].lstrip(":").lstrip("/")
        _add(c, r["ts"], kind, act.removesuffix(":HATA"), ok=int(ok), user=r["admin"] or "", domain=m[1] if m else "", ip=_ip(r["ip"]), proto="panel", detail=det)
        last = r["id"]
    if rows:
        _set(c, "audit", last)


# ---------------- FTP ----------------

FTP_ACTIONS = {"DELE": "file_delete", "RNTO": "file_rename", "MKD": "file_mkdir", "XMKD": "file_mkdir", "RMD": "file_rmdir", "XRMD": "file_rmdir",
               "SITE CHMOD": "file_chmod", "RETR": "file_download", "APPE": "file_write"}


def ftp_line(c, line):
    from hp_ftp import FIELDS
    v = line.rstrip("\n").split("\t", len(FIELDS) - 1)
    if len(v) != len(FIELDS):
        return
    f = {k: "" if x == "-" else x for k, x in zip(FIELDS, v)}
    try:
        ts = datetime.strptime(f["time"], "%Y-%m-%d %H:%M:%S,%f").timestamp()
    except ValueError:
        return
    cmd, user = f["cmd"], f["user"].lower()
    base = {"user": user, "domain": _dom(user), "ip": _ip(f["ip"]), "lip": _ip(f["lip"]), "proto": f["proto"].upper(), "sess": f"ftp{f['pid']}-{f['port']}"}
    if cmd == "PASS" or cmd == "USER" and f["code"].startswith("5"):
        ok = f["code"].startswith("2")
        _add(c, ts, "ftp", "login", ok=int(ok), detail="" if ok else "TLS olmadan bağlanmayı denedi" if cmd == "USER" else "hatalı kullanıcı adı veya şifre", **base)
    elif cmd == "EXIT":
        t = c.execute("SELECT sum(CASE WHEN action='file_download' THEN bout END), sum(bin) FROM event WHERE sess=? AND kind='dosya'", (base["sess"],)).fetchone()
        _end(c, base["sess"], ts, bout=t[0] or 0, bin=t[1] or 0)
    elif cmd in FTP_ACTIONS or cmd in ("STOR", "STOU"):
        act = FTP_ACTIONS.get(cmd) or ("file_write" if f["modified"] == "true" else "file_create")
        root = f"{WEB_ROOT}/{base['domain']}/"
        path = f["path"].removeprefix(root) if f["path"].startswith(root) else f["path"].lstrip("/")
        det = "/" + path
        if cmd == "RNTO":
            det = f"{f['whence']} -> {det}"
        elif cmd == "SITE CHMOD":
            m = re.match(r"SITE CHMOD (\d+)", f["args"])
            det += f" ({m[1]})" if m else ""
        size = int(f["bytes"]) if f["bytes"].isdigit() else 0
        _add(c, ts, "dosya", act, ok=int(f["code"].startswith("2") and f["status"] not in ("failed", "aborted", "cancelled")), detail=det,
             **({"bin": size} if cmd in ("STOR", "STOU", "APPE") else {"bout": size} if cmd == "RETR" else {}), **base)


def from_ftp(c):
    """Günlük döndürülse de her dosyada kalınan yerden sürer (dosya, inode numarasıyla izlenir)."""
    from hp_ftp import LOG
    pos = _get(c, "ftp", {})
    new = {}
    for f in sorted(LOG.parent.glob("olay.log*"), key=lambda x: x.stat().st_mtime):
        with open(f, "rb") as fh:
            ino = str(os.fstat(fh.fileno()).st_ino)
            at = pos.get(ino, 0)
            if at > os.fstat(fh.fileno()).st_size:
                at = 0
            fh.seek(at)
            for line in fh:
                if not line.endswith(b"\n"):
                    break
                at += len(line)
                ftp_line(c, line.decode("utf-8", "replace"))
            new[ino] = at
    if new != pos:
        _set(c, "ftp", new)


# ---------------- e-posta ----------------

QID = r"(?P<qid>[0-9A-Za-z]{6,20})"
HOSTIP = r"(?P<host>[^\s\[]*)\[(?P<ip>[^\]]+)\](?::\d+)?"
P_CONN = re.compile(rf"^connect from {HOSTIP}")
P_DISC = re.compile(rf"^disconnect from {HOSTIP}(?P<cmds>.*)")
P_AUTH = re.compile(rf"^warning: {HOSTIP}: SASL (?P<m>\S+) authentication failed")
P_CLIENT = re.compile(rf"^{QID}: client={HOSTIP}(?:.*?sasl_username=(?P<user>[^\s,]+))?")
P_PICKUP = re.compile(rf"^{QID}: uid=(?P<uid>\d+) from=<(?P<from>[^>]*)>")
P_MSGID = re.compile(rf"^{QID}: (?:resent-)?message-id=(?P<id>.*)$")
P_FROM = re.compile(rf"^{QID}: from=<(?P<from>[^>]*)>, size=(?P<size>\d+)")
P_TO = re.compile(rf"^{QID}: to=<(?P<to>[^>]*)>,(?: orig_to=<(?P<orig>[^>]*)>,)? relay=(?P<relay>[^,]+),.*?dsn=(?P<dsn>[\d.]+), status=(?P<status>\w+) \((?P<detail>.*)\)$")
P_REJ = re.compile(rf"^(?:NOQUEUE|{QID}): (?:milter-)?reject: \S+ from {HOSTIP}: (?P<detail>.*?)(?:; from=<(?P<from>[^>]*)>)?(?: to=<(?P<to>[^>]*)>)?(?: proto=.*)?$")
P_REMOVED = re.compile(rf"^{QID}: removed$")
D_LOGIN = re.compile(r"^(?P<svc>imap|pop3|managesieve)-login: Login: user=<(?P<user>[^>]*)>, method=(?P<m>[^,]*), rip=(?P<rip>[^,]+), lip=(?P<lip>[^,]+),(?P<rest>.*)")
D_FAIL = re.compile(r"^(?P<svc>imap|pop3|managesieve)-login: (?P<why>(?:Disconnected|Aborted login|Connection closed)[^<]*?auth failed[^<]*?): user=<(?P<user>[^>]*)>.*?rip=(?P<rip>[^,]+), lip=(?P<lip>[^,]+)")
D_END = re.compile(r"^(?P<svc>imap|pop3|managesieve)\((?P<user>[^)>]*)\)<\d+><(?P<sess>[^>]+)>: (?P<why>(?:Disconnected|Logged out|Connection closed).*)")
D_TLS = re.compile(r"^(?P<svc>imap|pop3)-login: Disconnected.*?SSL_accept\(\) failed: (?P<err>[^(]*).*?rip=(?P<rip>[^,]+), lip=(?P<lip>[^,]+)")
P_TLS = re.compile(r"^SSL_accept error from [^\[]*\[(?P<ip>[^\]]+)\]")
D_AUTH = re.compile(r"^auth(?:-worker\(\d+\))?: (?:conn .*?\): )?(?:auth-worker<\d+>: )?\w[\w-]*\((?P<user>[^,()]*)(?:,(?P<ip>[^,()<]*))?(?:,<(?P<sess>[^>]*)>)?\): "
                    r"(?P<why>unknown user|Password mismatch|user disabled|.*[Pp]assword mismatch.*)", re.I)
SESS = re.compile(r"session=<([^>]+)>")
SVC = {"imap": "IMAP", "pop3": "POP3", "managesieve": "Sieve"}
SMTP = {"submission": "Submission (587)", "smtps": "SMTPS (465)", "webmail": "Webmail"}


def _local(ip):
    return ip in ("127.0.0.1", "::1")


def _login_why(ts, user):
    """Hatalı girişin nedeni; yalnızca yeni kayıtta kutunun bugünkü durumuna bakılır."""
    import hp_mailown
    code = "sifre"
    if time.time() - ts < 86400:
        try:
            code = WHY.login_code(hp_mailown.load(), user)
        except (HelperError, OSError):
            pass
    return WHY.LOGIN[code][0]


def _tls_fail(c, ts, ip, lip, proto):
    """Şifreli bağlantı hatası giriş adı içermez ve çoğu tarayıcı robottur: yalnızca daha önce bir kutuya girilmiş adresten gelen, saatte bir kez yazılır."""
    if _local(ip) or c.execute("SELECT 1 FROM event WHERE kind='eposta' AND action='tls' AND ip=? AND ts>?", (ip, ts - 3600)).fetchone():
        return
    r = c.execute("SELECT user, domain FROM event WHERE kind='eposta' AND action='login' AND ok=1 AND ip=? AND ts>? ORDER BY id DESC LIMIT 1", (ip, ts - 30 * 86400)).fetchone()
    if r:
        _add(c, ts, "eposta", "tls", ok=0, user=r[0], domain=r[1], ip=ip, lip=lip, proto=proto, detail=WHY.LOGIN["tls"][0])


def _msg(c, qid):
    r = c.execute("SELECT id FROM msg WHERE qid=? AND end IS NULL ORDER BY id DESC LIMIT 1", (qid,)).fetchone()
    return r[0] if r else None


def mail_line(c, st, ts, ident, pid, m, lip):
    """Bir posta satırı. `st`: süren SMTP bağlantıları ve son hatalı kimlik doğrulamalar (parçalar arasında saklanır)."""
    if ident == "dovecot":
        return _dovecot(c, st, ts, m, lip)
    if not ident.startswith("postfix"):
        return None
    part = ident.split("/")
    prog = part[-1]
    if prog in ("smtpd", "smtps", "submission"):
        proto = SMTP.get(part[1], "SMTP (25)") if len(part) > 2 else "SMTP (25)"
        key = f"{ident}:{pid}"
        if x := P_CONN.match(m):
            st["smtp"][key] = {"ts": ts, "ip": x["ip"], "user": "", "n": 0, "bad": 0}
            if len(st["smtp"]) > 5000:
                st["smtp"].pop(next(iter(st["smtp"])))
            return None
        s = st["smtp"].get(key)
        if x := P_CLIENT.match(m):
            user = (x["user"] or "").lower()
            if s:
                s["n"] += 1
                s["user"] = user or s["user"]
            c.execute("INSERT INTO msg(qid,ts,proto,ip,user) VALUES(?,?,?,?,?)", (x["qid"], ts, proto, "" if proto == "Webmail" else x["ip"], user))
            return None
        if x := P_AUTH.match(m):
            # Postfix kullanıcı adını yazmaz; hemen önce dovecot'un yazdığı hatalı doğrulamayla eşleşir
            user = ""
            # (dovecot aynı denemeyi her şifre listesi için ayrı satırla yazar; en yenisi alınır, hepsi düşülür)
            near = [a for a in st["auth"] if ts - a[0] <= 15 and a[2] in ("", x["ip"])]
            if near:
                user = near[-1][1]
                st["auth"] = [a for a in st["auth"] if a[1:] != near[-1][1:]]
            if s:
                s["bad"] += 1
            if proto != "Webmail":
                _add(c, ts, "eposta", "login", ok=0, user=user, domain=_dom(user), ip=x["ip"], lip=lip, proto=proto, detail=_login_why(ts, user))
            return None
        if x := P_REJ.match(m):
            _reject(c, ts, x, proto)
            return None
        if x := P_TLS.match(m):
            _tls_fail(c, ts, _ip(x["ip"]), lip, proto)
            return None
        if x := P_DISC.match(m):
            st["smtp"].pop(key, None)
            # yalnızca port yoklayan bağlantılar listeyi doldurmasın; özgün satırlar imzalı arşivde durur
            if s and proto != "Webmail" and (s["user"] or s["n"]):
                _add(c, s["ts"], "eposta", "login" if s["user"] else "teslim", user=s["user"], domain=_dom(s["user"]), ip=s["ip"], lip=lip, proto=proto, end=int(ts),
                     detail=f"{s['n']} ileti")
            return None
    if x := P_REJ.match(m) if prog == "cleanup" else None:
        _reject(c, ts, x, "")
    elif x := P_PICKUP.match(m):
        c.execute("INSERT INTO msg(qid,ts,proto,mfrom) VALUES(?,?,?,?)", (x["qid"], ts, "yerel (uid " + x["uid"] + ")", x["from"]))
    elif x := P_MSGID.match(m):
        mid, val = _msg(c, x["qid"]), x["id"].strip()[:500]
        if mid:
            w = c.execute("SELECT ip FROM wmsend WHERE msgid=?", (val,)).fetchone()
            c.execute("UPDATE msg SET msgid=?, ip=CASE WHEN proto='Webmail' THEN ? ELSE ip END WHERE id=?", (val, w[0] if w else "", mid))
    elif x := P_FROM.match(m):
        mid = _msg(c, x["qid"])
        if mid:
            c.execute("UPDATE msg SET mfrom=?, size=? WHERE id=?", (x["from"], int(x["size"]), mid))
        else:
            c.execute("INSERT INTO msg(qid,ts,mfrom,size) VALUES(?,?,?,?)", (x["qid"], ts, x["from"], int(x["size"])))
    elif x := P_TO.match(m):
        mid = _msg(c, x["qid"])
        if mid:
            c.execute("INSERT INTO rcpt(mid,ts,addr,orig,relay,dsn,status,detail) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(mid,addr) DO UPDATE SET ts=excluded.ts, "
                      "relay=excluded.relay, dsn=excluded.dsn, status=excluded.status, detail=excluded.detail, n=n+1",
                      (mid, ts, x["to"], x["orig"] or "", x["relay"], x["dsn"], x["status"], x["detail"][:500]))
    elif x := P_REMOVED.match(m):
        c.execute("UPDATE msg SET end=? WHERE qid=? AND end IS NULL", (ts, x["qid"]))
    return None


def _reject(c, ts, x, proto):
    """Kabul edilmeyen ileti. Kuyruk numarası varsa (sınır, içerik denetimi) bağlantı bilgisi zaten yazılmıştır, ona eklenir."""
    mid = _msg(c, x["qid"]) if x["qid"] else None
    if mid:
        c.execute("UPDATE msg SET end=?, mfrom=CASE WHEN COALESCE(mfrom,'')='' THEN ? ELSE mfrom END WHERE id=?", (ts, x["from"] or "", mid))
    else:
        u = re.search(r"not owned by user (\S+)", x["detail"])
        c.execute("INSERT INTO msg(qid,ts,end,proto,ip,mfrom,user) VALUES('',?,?,?,?,?,?)",
                  (ts, ts, proto, "" if proto == "Webmail" else x["ip"], x["from"] or "", u[1].lower() if u else ""))
        mid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
    c.execute("INSERT OR IGNORE INTO rcpt(mid,ts,addr,status,detail) VALUES(?,?,?,'rejected',?)", (mid, ts, x["to"] or "", x["detail"][:500]))


def _dovecot(c, st, ts, m, lip):
    if x := D_LOGIN.match(m):
        ip = _ip(x["rip"])
        if _local(ip):
            return      # webmail'in kendi bağlantısı; gerçek adres webmail oturumunda yazılı
        s = SESS.search(x["rest"])
        user = x["user"].lower()
        _add(c, ts, "eposta", "login", user=user, domain=_dom(user), ip=ip, lip=_ip(x["lip"]), proto=SVC[x["svc"]], sess=s[1] if s else "",
             detail=f"{x['m']}{', TLS' if 'TLS' in x['rest'] else ''}")
    elif x := D_FAIL.match(m):
        ip, user = _ip(x["rip"]), x["user"].lower()
        if not _local(ip):
            _add(c, ts, "eposta", "login", ok=0, user=user, domain=_dom(user), ip=ip, lip=_ip(x["lip"]), proto=SVC[x["svc"]], detail=_login_why(ts, user))
    elif x := D_TLS.match(m):
        _tls_fail(c, ts, _ip(x["rip"]), _ip(x["lip"]), SVC[x["svc"]])
    elif x := D_END.match(m):
        n = {k: int(v) for k, v in re.findall(r"\b(in|out)=(\d+)", x["why"])}
        _end(c, x["sess"], ts, **({"bin": n["in"]} if "in" in n else {}), **({"bout": n["out"]} if "out" in n else {}))
    elif x := D_AUTH.match(m):
        if not x["sess"]:      # IMAP/POP3 hatası kendi satırında tam olarak yazılır
            st["auth"].append([ts, x["user"].lower(), _ip(x["ip"])])
            del st["auth"][:-50]


def webmail_line(c, ts, m):
    if not m.startswith("hostpanel webmail olay "):
        x = re.match(r"hostpanel webmail login failed ip=(\S+) user=(.*)$", m)
        if x:
            _add(c, ts, "eposta", "login", ok=0, user=x[2].lower(), domain=_dom(x[2]), ip=_ip(x[1]), proto="Webmail", detail=_login_why(ts, x[2].lower()) if x[2] else "hatalı kullanıcı adı veya şifre")
        return
    try:
        v = json.loads(m.split("olay ", 1)[1])
    except ValueError:
        return
    user, ip = str(v.get("user", "")).lower(), _ip(v.get("ip"))
    if v.get("e") == "giris":
        _add(c, ts, "eposta", "destek" if v.get("yonetici") else "login", user=user, domain=_dom(user), ip=ip, proto="Webmail", sess="wm" + v["s"], detail=(f"yönetici {v['yonetici']} açtı, " if v.get("yonetici") else "") + str(v.get("ua", ""))[:200])
    elif v.get("e") == "cikis":
        _end(c, "wm" + v["s"], ts)
    elif v.get("e") == "gonder":
        c.execute("INSERT OR REPLACE INTO wmsend VALUES(?,?,?)", (v["id"], ts, ip))
        c.execute("UPDATE msg SET ip=? WHERE msgid=? AND proto='Webmail'", (ip, v["id"]))


def system_mail(r, msgid=""):
    """hp_notify'ın gönderdiği iletinin kaydı; kuyruktaki sonucu Message-ID ile bulunur."""
    c = _db()
    try:
        with c:
            for a in r["to"] or [""]:
                _add(c, r["ts"], "sistem", r["kind"], ok=int(r["ok"]), user=a, domain=_dom(a), proto=r["ch"], lip=r["from"], sess=msgid,
                     detail=r["subject"] + (f" | {r['error']}" if r["error"] else ""))
    finally:
        c.close()


def feed(c, records):
    """[(zaman, program, pid, ileti)]"""
    import hp_sites
    st = _get(c, "smtp", {"smtp": {}, "auth": []})
    lip = hp_sites.server_ip() or "" if JOURNAL else "192.0.2.1"
    for ts, ident, pid, m in records:
        if ident == "webmail":
            webmail_line(c, ts, m)
        else:
            mail_line(c, st, ts, ident, pid, m, lip)
    _set(c, "smtp", st)


def _journal(c):
    """Sistem günlüğünü kaldığı yerden okur; konum olaylarla aynı işlemde yazılır, satır ne atlanır ne iki kez işlenir."""
    at = _get(c, "journal")
    cmd = ["journalctl", "-q", "--no-pager", "-o", "json", "--output-fields=MESSAGE,SYSLOG_IDENTIFIER,SYSLOG_PID,_PID,_SYSTEMD_UNIT",
           *(["--after-cursor", at] if at else ["--since", "-366d"]), "SYSLOG_FACILITY=2", "+", "_SYSTEMD_UNIT=hostpanel-webmail.service"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    batch = []

    def flush():
        with c:
            feed(c, [x[1:] for x in batch])
            _set(c, "journal", batch[-1][0])
        batch.clear()
    try:
        for line in p.stdout:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            msg = j.get("MESSAGE")
            if isinstance(msg, list):
                msg = bytes(msg).decode("utf-8", "replace")
            ident = "webmail" if j.get("_SYSTEMD_UNIT") == "hostpanel-webmail.service" else j.get("SYSLOG_IDENTIFIER") or ""
            batch.append((j["__CURSOR"], int(j["__REALTIME_TIMESTAMP"]) // 1000000, ident, j.get("SYSLOG_PID") or j.get("_PID") or "", msg or ""))
            if len(batch) >= 5000:
                flush()
        if batch:
            flush()
    finally:
        p.stdout.close()
        p.kill()
        p.wait()
    return at


CONTAINER_LINE = re.compile(r"^(?P<t>\S+Z) (?:\w{3}\s+\d+ [\d:]{8} \S+ )?(?P<ident>postfix[\w/-]*|dovecot)(?:\[(?P<pid>\d+)\])?: (?P<m>.*)$")


def container_records(lines):
    """mailcow konteynerlerinin 'docker logs --timestamps' satırları -> [(zaman, program, pid, ileti)]"""
    out = []
    for line in lines:
        x = CONTAINER_LINE.match(line)
        if x:
            ts = datetime.fromisoformat(x["t"][:19] + "+00:00").timestamp()
            out.append((int(ts), x["ident"], x["pid"] or "", x["m"]))
    return out


def _mailcow(c):
    import shutil
    if not shutil.which("docker"):
        return
    rc, names = run(["docker", "ps", "--format", "{{.Names}}"], timeout=60)
    names = [n for n in names.split() if re.search(r"mailcow.*(postfix|dovecot)-mailcow", n)] if not rc else []
    if not names:
        return
    since, until = _get(c, "docker", int(time.time()) - 86400), int(time.time())
    recs = []
    for n in names:
        rc, out = run(["docker", "logs", "--timestamps", "--since", str(since), "--until", str(until), n], timeout=300)
        if rc:
            raise HelperError(f"{n} kaydı okunamadı")
        recs += container_records(out.splitlines())
    with c:
        feed(c, sorted(recs, key=lambda r: r[0]))
        _set(c, "docker", until)


def collect():
    """Yeni kayıtları alır. Bir kaynağın hatası ötekileri durdurmaz."""
    with _LOCK:
        c = _db()
        try:
            for fn in (from_panel, from_ftp):
                try:
                    with c:
                        fn(c)
                except (sqlite3.Error, OSError):
                    traceback.print_exc()
            if JOURNAL:
                for fn in (_journal, _mailcow):
                    try:
                        fn(c)
                    except (HelperError, OSError, sqlite3.Error):
                        traceback.print_exc()
            _LAST[0] = time.time()
            if time.time() - _get(c, "purge", 0) > 86400:
                purge(c, time.time())
        finally:
            c.close()


def purge(c, now):
    old = int(now) - KEEP
    with c:
        c.execute("DELETE FROM rcpt WHERE mid IN (SELECT id FROM msg WHERE ts<?)", (old,))
        c.execute("DELETE FROM msg WHERE ts<?", (old,))
        c.execute("DELETE FROM event WHERE ts<?", (old,))
        c.execute("DELETE FROM wmsend WHERE ts<?", (old,))
        _set(c, "purge", now)


def loop():
    time.sleep(20)
    while True:
        try:
            collect()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(60)


# ---------------- sorgu ----------------

def _filters(p):
    view = p.get("view")
    if view not in VIEWS:
        raise HelperError("geçersiz bölüm")
    try:
        a = datetime.strptime(str(p.get("from") or "2000-01-01"), "%Y-%m-%d").timestamp()
        b = datetime.strptime(str(p.get("to") or "2100-01-01"), "%Y-%m-%d").timestamp() + 86400
    except ValueError:
        raise HelperError("tarih geçersiz")
    a = max(a, check_int(p.get("since") or 0, 0, 1 << 40, "zaman"))   # alan adının önceki sahibine ait kayıtlar verilmez
    net, ip = None, str(p.get("ip") or "").strip()
    if ip:
        try:
            net = ipaddress.ip_network(ip, strict=False)
        except ValueError:
            raise HelperError("IP adresi geçersiz (örn. 203.0.113.5 ya da 203.0.113.0/24)")
    d = check_domain(p["domain"]) if p.get("domain") else ""
    res = p.get("result") or ""
    if res not in ("", "ok", "hata"):
        raise HelperError("geçersiz sonuç")
    return {"view": view, "a": int(a), "b": int(b), "net": net, "text": str(p.get("text") or "").strip()[:200], "domain": d, "result": res,
            "user": str(p.get("user") or "").strip()[:200], "customer": bool(p.get("customer"))}


def _like(s):
    return "%" + s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _select(f):
    """(FROM..WHERE bölümü, değerler, sıralama)"""
    v, w = [f["a"], f["b"]], ["ts>=?", "ts<?"]
    if f["net"]:
        w.append("inet(ip)")
    if f["view"] == "mesaj":
        src, seen, vals = "msg", "1", []
        if f["domain"]:
            # Alan adının sahibi yalnızca kendi kutularını görür: başka müşterinin giriş adı, adresi ve öteki alıcıları gizlenir.
            # Arama da bu daraltılmış görünümde yapılır, gizlenen değer aramayla da öğrenilemez.
            at = _like("@" + f["domain"])[:-1]
            src = ("(SELECT id,qid,ts,end,proto,msgid,mfrom,size, CASE WHEN user='' OR user LIKE :at ESCAPE '\\' THEN ip ELSE '' END ip, "
                   "CASE WHEN user LIKE :at ESCAPE '\\' THEN user ELSE '' END user, (user LIKE :at ESCAPE '\\' OR ip='' AND user='' AND mfrom LIKE :at ESCAPE '\\') own FROM msg)")
            src = src.replace(":at", "'" + at.replace("'", "''") + "'")
            seen = f"(own OR r.addr LIKE '{at}' ESCAPE '\\' OR r.orig LIKE '{at}' ESCAPE '\\')"
            w.append(f"(own OR id IN (SELECT mid FROM rcpt r WHERE r.addr LIKE '{at}' ESCAPE '\\' OR r.orig LIKE '{at}' ESCAPE '\\'))")
        if f["text"]:
            w.append("(user LIKE ? ESCAPE '\\' OR mfrom LIKE ? ESCAPE '\\' OR msgid LIKE ? ESCAPE '\\' OR qid LIKE ? ESCAPE '\\' OR EXISTS "
                     f"(SELECT 1 FROM rcpt r WHERE r.mid=m.id AND {seen} AND (r.addr LIKE ? ESCAPE '\\' OR r.detail LIKE ? ESCAPE '\\')))")
            vals += [_like(f["text"])] * 6
        if f["result"]:
            w.append(("" if f["result"] == "hata" else "NOT ") + f"EXISTS(SELECT 1 FROM rcpt r WHERE r.mid=m.id AND {seen} AND r.status<>'sent')")
        if f["user"]:
            w.append("user=?")
            vals.append(f["user"])
        return src + " m", w, v + vals
    if f["view"] == "oturum":
        src = ("(SELECT start ts, end, username user, ip, how detail, ua, seen, 1 ok, COALESCE(impersonator,'') via FROM p.session_log UNION ALL "
               "SELECT ts, NULL, user, ip, action, '', NULL, 0, '' FROM event WHERE kind='islem' AND ok=0 AND action IN ('login','sso') "
               "UNION ALL SELECT ts, NULL, user, ip, action, '', NULL, 0, '' FROM event WHERE kind='islem' AND action='login:askida')")
        if f["text"]:
            w.append("(user LIKE ? ESCAPE '\\' OR ua LIKE ? ESCAPE '\\')")
            v += [_like(f["text"])] * 2
    else:
        src = "event"
        if f["view"] == "ftp":
            w.append("(kind='ftp' OR kind='dosya' AND proto IN ('FTP','FTPS'))")
        else:
            w.append("kind=?")
            v.append(f["view"])
        if f.get("customer"):       # yöneticinin kutuyu açması müşterinin hizmet kaydı değildir; yalnızca yönetici görür
            w.append("action<>'destek'")
        if f["domain"]:
            w.append("domain=?")
            v.append(f["domain"])
        if f["text"]:
            w.append("(user LIKE ? ESCAPE '\\' OR detail LIKE ? ESCAPE '\\' OR action LIKE ? ESCAPE '\\' OR domain LIKE ? ESCAPE '\\' OR proto LIKE ? ESCAPE '\\')")
            v += [_like(f["text"])] * 5
    if f["user"]:
        w.append("user=?")
        v.append(f["user"])
    if f["result"]:
        w.append("ok=?")
        v.append(int(f["result"] == "ok"))
    return src, w, v


def _open(f):
    c = _db()
    net = f["net"]

    def inet(ip):
        try:
            return ipaddress.ip_address(ip) in net
        except (ValueError, TypeError):
            return False
    c.create_function("inet", 1, inet)
    if f["view"] == "oturum":
        c.execute("ATTACH ? AS p", (f"file:{PANEL_DB}?mode=ro",))
    return c


LOGIN_CODES = {v[0]: k for k, v in WHY.LOGIN.items()}


def login_why(detail):
    return WHY.login(LOGIN_CODES.get(detail, "sifre"))


def _delivery(c, r):
    """Gönderilen sistem iletisinin son durumu (posta kaydından); kayıtta yoksa None."""
    x = c.execute("SELECT status, detail, dsn FROM rcpt WHERE addr=? AND mid IN (SELECT id FROM msg WHERE msgid=? AND ts BETWEEN ? AND ?) ORDER BY ts DESC LIMIT 1",
                  (r["user"], r["sess"], r["ts"] - 300, r["ts"] + 86400)).fetchone()
    return {"status": x[0], "why": WHY.why(x[0], x[1], x[2])} if x else None


def _rows(c, f, limit=None, offset=0):
    src, w, v = _select(f)
    sql = f"SELECT * FROM {src} WHERE {' AND '.join(w)} ORDER BY ts DESC{'' if f['view'] == 'oturum' else ', id DESC'}"
    if limit:
        sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
    for r in c.execute(sql, v):
        r = dict(r)
        if f["view"] == "mesaj":
            r["rcpt"] = [dict(x) for x in c.execute("SELECT * FROM rcpt WHERE mid=? ORDER BY addr LIMIT 500", (r["id"],))
                         if not f["domain"] or r["own"] or f["domain"] in (_dom(x["addr"]), _dom(x["orig"]))]
            for x in r["rcpt"]:
                x["why"] = WHY.why(x["status"], x["detail"], x["dsn"])
        elif f["view"] == "eposta" and not r["ok"]:
            r["why"] = login_why(r["detail"])
        elif f["view"] == "sistem":
            r["subject"], _, r["error"] = r["detail"].partition(" | ")
            r["teslim"] = _delivery(c, r) if r["ok"] and r["sess"] else None
        yield r


def fresh():
    if time.time() - _LAST[0] > 5:
        collect()


def a_events_query(p):
    f = _filters(p)
    limit, page = check_int(p.get("limit", 100), 1, 500, "limit"), check_int(p.get("page", 1), 1, 100000, "sayfa")
    fresh()
    c = _open(f)
    try:
        src, w, v = _select(f)
        total = c.execute(f"SELECT count(*) FROM {src} WHERE {' AND '.join(w)}", v).fetchone()[0]
        return {"rows": list(_rows(c, f, limit, (page - 1) * limit)), "total": total, "page": page, "pages": max(1, -(-total // limit))}
    finally:
        c.close()


COLS = {
    "oturum": ["giris", "cikis", "hesap", "ip", "sonuc", "ayrinti", "adina_giren", "son_hareket", "tarayici"],
    "olay": ["zaman", "bitis", "hesap", "ip", "sunucu_ip", "protokol", "alan_adi", "islem", "sonuc", "ayrinti", "gelen_bayt", "giden_bayt", "oturum"],
    "mesaj": ["zaman", "bitis", "protokol", "ip", "hesap", "kuyruk_no", "message_id", "gonderen", "alici", "asil_alici", "boyut", "durum", "hedef_sunucu", "deneme", "ayrinti", "neden"],
    "sistem": ["zaman", "kanal", "tur", "gonderen", "alici", "konu", "sonuc", "hata", "teslim", "message_id"],
}


def _t(x):
    return datetime.fromtimestamp(x).astimezone().isoformat() if x else ""


def _table(view, r):
    if view == "oturum":
        yield [_t(r["ts"]), _t(r["end"]), r["user"], r["ip"], "basarili" if r["ok"] else "hatali", r["detail"], r["via"], _t(r["seen"]), r["ua"]]
    elif view == "mesaj":
        for x in r["rcpt"] or [{"addr": "", "orig": "", "status": "", "relay": "", "n": 0, "detail": ""}]:
            yield [_t(r["ts"]), _t(r["end"]), r["proto"], r["ip"], r["user"], r["qid"], r["msgid"], r["mfrom"], x["addr"], x["orig"], r["size"], x["status"], x["relay"],
                   x["n"], x["detail"], (x.get("why") or {}).get("title", "")]
    elif view == "sistem":
        yield [_t(r["ts"]), r["proto"], r["action"], r["lip"], r["user"], r["subject"], "gonderildi" if r["ok"] else "gonderilemedi", r["error"],
               (r["teslim"] or {}).get("status", ""), r["sess"]]
    else:
        yield [_t(r["ts"]), _t(r["end"]), r["user"], r["ip"], r["lip"], r["proto"], r["domain"], r["action"], "basarili" if r["ok"] else "hatali", r["detail"],
               r["bin"], r["bout"], r["sess"]]


def a_events_export(p):
    from hp_logarc import _cell
    f = _filters(p)
    fresh()
    token, fd = spool_create()
    n = 0
    c = _open(f)
    try:
        with os.fdopen(fd, "wb") as raw, io.TextIOWrapper(raw, "utf-8-sig", newline="") as out:
            w = csv.writer(out)
            w.writerow(COLS.get(f["view"], COLS["olay"]))
            for r in _rows(c, f):
                for row in _table(f["view"], r):
                    w.writerow([_cell("" if x is None else x) for x in row])
                    n += 1
    except BaseException:
        spool_unlink(token)
        raise
    finally:
        c.close()
    return {"token": token, "name": f"log-{f['view']}-{time.strftime('%Y%m%d-%H%M')}.csv", "rows": n}


# ---------------- sorunlar ve kutu incelemesi ----------------

def _local_box(state, r, x):
    """Satırın bizdeki tarafı: (kutu, karşı taraf). Bizimle ilgisi yoksa (geçiş denemesi) boş."""
    ours = lambda a: _dom(a) in state["domains"]  # noqa: E731
    if r["user"]:
        return (r["user"], x["addr"]) if ours(r["user"]) else ("", "")
    if ours(r["mfrom"] or ""):
        return r["mfrom"], x["addr"]
    for a in (x["orig"], x["addr"]):
        if a and ours(a):
            return a, r["mfrom"] or "<>"
    return "", ""


def problems(p):
    """Giriş ve teslim sorunları, kutu ve nedene göre gruplanmış; `domain` verilirse yalnızca o alan adının görebildikleri."""
    import hp_mailguard
    import hp_mailown as own
    days = check_int(p.get("days", 7), 1, 90, "gün")
    d = check_domain(p["domain"]) if p.get("domain") else ""
    box = str(p.get("box") or "").strip().lower()[:254]
    s, groups = own.load(), {}
    since = max(int(time.time()) - days * 86400, check_int(p.get("since") or 0, 0, 1 << 40, "zaman"))
    fresh()

    def add(b, w, kind, ts, n=1, **k):
        g = groups.setdefault((b, kind, w["code"]), {"box": b, "kind": kind, **w, "n": 0, "last": 0, "first": ts, "samples": []})
        g["n"] += n
        g["last"], g["first"] = max(g["last"], ts), min(g["first"], ts)
        if len(g["samples"]) < 5:
            g["samples"].append({"ts": ts, "n": n, **k})
    f = {"view": "mesaj", "a": since, "b": 1 << 40, "net": None, "text": box, "domain": d, "result": "hata", "user": ""}
    c = _open(f)
    try:
        q = ("SELECT user, detail, proto, ip, action, count(*) n, max(ts) ts FROM event e WHERE kind='eposta' AND ok=0 AND ts>=?"
             + (" AND domain=?" if d else "") + (" AND user=?" if box else "") + " GROUP BY user, detail, proto, ip, action ORDER BY ts DESC LIMIT 3000")
        for r in c.execute(q, (since, *([d] if d else []), *([box] if box else []))).fetchall():
            if _dom(r["user"]) not in s["domains"]:
                continue        # internetten rastgele adres deneyen robotlar
            known = c.execute("SELECT 1 FROM event WHERE kind='eposta' AND ok=1 AND user=? AND ip=? LIMIT 1", (r["user"], r["ip"])).fetchone()
            add(r["user"], login_why(r["detail"]), "giris", r["ts"], r["n"], ip=r["ip"], proto=r["proto"], known=bool(known))
        for r in _rows(c, f, 3000):
            for x in r["rcpt"]:
                b, peer = _local_box(s, r, x)
                if x["why"] and b and (not box or box in (b, r["mfrom"])):
                    add(b, x["why"], "ileti", x["ts"] or r["ts"], peer=peer, detail=x["detail"], proto=r["proto"], ip=r["ip"])
    finally:
        c.close()
    rows = sorted(groups.values(), key=lambda g: -g["last"])
    return {"now": hp_mailguard.box_states(s, d, box), "rows": rows[:300], "total": len(rows), "days": days}


def box_report(p):
    """Tek kutunun gönderim incelemesi: nereden bağlanıldı, kime, ne zaman, ne oldu."""
    import hp_mailguard
    import hp_mailown as own
    u = own.check_email(p.get("box"))
    s = own.load()
    if u not in s["boxes"]:
        raise HelperError("posta kutusu bulunamadi")
    days = check_int(p.get("days", 1), 1, 30, "gün")
    since = int(time.time()) - days * 86400
    fresh()
    f = {"view": "mesaj", "a": since, "b": 1 << 40, "net": None, "text": "", "domain": "", "result": "", "user": u}
    c = _open(f)
    try:
        stat = dict(c.execute("SELECT r.status, count(*) FROM rcpt r JOIN msg m ON m.id=r.mid WHERE m.user=? AND m.ts>=? GROUP BY r.status", (u, since)).fetchall())
        doms = [tuple(r) for r in c.execute("SELECT substr(r.addr, instr(r.addr,'@')+1) dom, count(*), sum(r.status='sent') FROM rcpt r JOIN msg m ON m.id=r.mid "
                                            "WHERE m.user=? AND m.ts>=? AND r.addr<>'' GROUP BY dom ORDER BY 2 DESC LIMIT 12", (u, since))]
        ips = [dict(r) for r in c.execute("SELECT ip, proto, count(*) n, min(ts) first, max(ts) last FROM msg WHERE user=? AND ts>=? GROUP BY ip, proto ORDER BY n DESC LIMIT 15", (u, since))]
        for r in ips:
            r["old"] = bool(c.execute("SELECT 1 FROM event WHERE kind='eposta' AND ok=1 AND user=? AND ip=? AND ts<? LIMIT 1", (u, r["ip"], since)).fetchone())
        total = c.execute("SELECT count(*) FROM msg WHERE user=? AND ts>=?", (u, since)).fetchone()[0]
        rows = list(_rows(c, f, 200))
    finally:
        c.close()
    return {"box": u, "days": days, "status": stat, "domains": doms, "ips": ips, "total": total, "rows": rows, **hp_mailguard.box_info(s, u),
            "problems": [g for g in problems({"box": u, "days": days})["rows"]]}


ACTIONS = {
    "mail_problems": (problems, "free"),
    "mail_box_report": (box_report, "free"),
    "events_query": (a_events_query, "free"),
    "events_export": (a_events_export, "free"),
}
