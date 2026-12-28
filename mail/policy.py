#!/usr/bin/python3
"""Hostpanel gönderim sınırı servisi (postfix policy protokolü, unix soketi).

Postfix, kimliği doğrulanmış her ileti için (DATA bitiminde) sorar; kutunun saatlik / günlük ve alan adının
günlük alıcı sayısı sınırı aşmıyorsa sayılıp izin verilir, aşıyorsa reddedilir. Yetkisiz `hpmail`
kullanıcısıyla çalışır; sınırları /etc/hostpanel/mail/limits.json'dan okur (helper yazar).
"""
import json
import os
import socketserver
import sqlite3
import sys
import threading
import time

SOCK = os.environ.get("HP_POLICY_SOCK", "/run/hostpanel-mail/policy.sock")
DB = os.environ.get("HP_POLICY_DB", "/var/lib/hostpanel-mail/policy.db")
LIMITS = os.environ.get("HP_POLICY_LIMITS", "/etc/hostpanel/mail/limits.json")
KEEP_DAYS = 90
DEFAULTS = {"box_daily": 300, "box_hourly": 100, "domain_daily": 2000, "boxes": {}, "domains": {}}

_LOCK = threading.Lock()
_LIM = {"mtime": None, "data": DEFAULTS}


def limits():
    try:
        m = os.stat(LIMITS).st_mtime_ns
        if m != _LIM["mtime"]:
            with open(LIMITS) as f:
                _LIM.update(data={**DEFAULTS, **json.load(f)}, mtime=m)
    except (OSError, ValueError) as e:
        print(f"sinir dosyasi okunamadi, son bilinen kullaniliyor: {e}", file=sys.stderr, flush=True)
    return _LIM["data"]


def connect():
    c = sqlite3.connect(DB, timeout=10, isolation_level=None, check_same_thread=False)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE IF NOT EXISTS sent(day TEXT, hour INTEGER, box TEXT, domain TEXT, msgs INTEGER, "
              "rcpts INTEGER, bytes INTEGER, blocked INTEGER, PRIMARY KEY(day, hour, box))")
    c.execute("CREATE INDEX IF NOT EXISTS sent_dom ON sent(domain, day)")
    return c


class Counter:
    def __init__(self):
        self.db = connect()
        self.day = ""

    def _add(self, day, hour, box, dom, msgs, rcpts, size, blocked):
        self.db.execute(
            "INSERT INTO sent VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(day, hour, box) DO UPDATE SET msgs = msgs + ?, "
            "rcpts = rcpts + ?, bytes = bytes + ?, blocked = blocked + ?",
            (day, hour, box, dom, msgs, rcpts, size, blocked, msgs, rcpts, size, blocked))

    def check(self, box, rcpts, size, now=None):
        """(izin, sebep). Sayma ve denetim tek kilit altında: aynı anda gelen iletiler sınırı aşamaz."""
        box = box.lower()
        dom = box.rpartition("@")[2]
        t = time.localtime(now)
        day, hour = time.strftime("%Y-%m-%d", t), t.tm_hour
        lim = limits()
        b_day = int(lim["boxes"].get(box, lim["box_daily"]) or 0)
        d_day = int(lim["domains"].get(dom, lim["domain_daily"]) or 0)
        b_hour = int(lim["box_hourly"] or 0)
        with _LOCK:
            if day != self.day:
                self.day = day
                old = time.strftime("%Y-%m-%d", time.localtime(time.time() - KEEP_DAYS * 86400))
                self.db.execute("DELETE FROM sent WHERE day < ?", (old,))
            one = lambda s, a: self.db.execute(s, a).fetchone()[0] or 0  # noqa: E731
            why = ""
            if b_day and one("SELECT SUM(rcpts) FROM sent WHERE box=? AND day=?", (box, day)) + rcpts > b_day:
                why = f"gunluk gonderim sinirina ulasildi ({b_day} alici)"
            elif b_hour and one("SELECT SUM(rcpts) FROM sent WHERE box=? AND day=? AND hour=?",
                                (box, day, hour)) + rcpts > b_hour:
                why = f"saatlik gonderim sinirina ulasildi ({b_hour} alici)"
            elif d_day and one("SELECT SUM(rcpts) FROM sent WHERE domain=? AND day=?", (dom, day)) + rcpts > d_day:
                why = f"alan adinin gunluk gonderim sinirina ulasildi ({d_day} alici)"
            self._add(day, hour, box, dom, 0 if why else 1, 0 if why else rcpts, 0 if why else size, 1 if why else 0)
        return not why, why


COUNTER = None


class Handler(socketserver.StreamRequestHandler):
    timeout = 600

    def handle(self):
        while True:
            req = {}
            while True:
                try:
                    line = self.rfile.readline(4096)
                except OSError:
                    return
                if not line:
                    return
                line = line.decode("utf-8", "replace").rstrip("\n")
                if not line:
                    break
                k, _, v = line.partition("=")
                req[k] = v
            action = "DUNNO"
            user = req.get("sasl_username", "")
            if user:
                try:
                    n = max(1, int(req.get("recipient_count") or 1))
                    ok, why = COUNTER.check(user, n, int(req.get("size") or 0))
                    if not ok:
                        action = "REJECT 5.7.1 " + why
                        print(f"engellendi kutu={user} alici={n}: {why}", flush=True)
                except Exception as e:  # noqa: BLE001 - sayılamıyorsa sınırsız gönderime izin verme
                    print(f"hata: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
                    action = "DEFER 4.3.0 gonderim sayaci gecici olarak kullanilamiyor"
            self.wfile.write(f"action={action}\n\n".encode())


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    request_queue_size = 64


def main():
    global COUNTER
    COUNTER = Counter()
    try:
        os.unlink(SOCK)
    except FileNotFoundError:
        pass
    srv = Server(SOCK, Handler)
    os.chmod(SOCK, 0o666)  # dizin yalnızca postfix grubuna açık
    print("gonderim siniri servisi hazir", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
