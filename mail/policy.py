#!/usr/bin/python3
"""Hostpanel gönderim sınırı servisi (postfix policy protokolü, unix soketi).

Postfix, kimliği doğrulanmış her ileti için (DATA bitiminde) sorar; kutunun saatlik / günlük ve alan adının
günlük alıcı sayısı sınırı aşmıyorsa sayılıp izin verilir, aşıyorsa reddedilir. Birkaç dakikada olağan dışı sayıda alıcıya
yazan kutunun gönderimi bir süre durdurulur (held tablosu); helper bunu görüp bildirir, yönetici erken açabilir. Yetkisiz `hpmail`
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
DEFAULTS = {"box_daily": 300, "box_hourly": 100, "domain_daily": 2000, "boxes": {}, "domains": {},
            "burst_rcpt": 60, "burst_min": 10, "burst_hold": 60, "trusted": [], "held": [], "released": {}}
FOREVER = 9999999999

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
    # until=since: yalnızca uyarı, kısıtlama yok
    c.execute("CREATE TABLE IF NOT EXISTS held(id INTEGER PRIMARY KEY, box TEXT, since INTEGER, until INTEGER, rcpts INTEGER, minutes INTEGER)")
    c.execute("CREATE INDEX IF NOT EXISTS held_box ON held(box, since)")
    return c


class Counter:
    def __init__(self):
        self.db = connect()
        self.day = ""
        self.recent = {}      # kutu -> [(zaman, alıcı)]: son birkaç dakika

    def _burst(self, box, rcpts, now, lim):
        """Kısıtlı mı ya da bu iletiyle kısıtlanacak mı; değilse iletiyi pencereye ekler."""
        if box in lim["held"]:
            return True
        if box in lim["trusted"]:
            self.recent.pop(box, None)
            return False
        free = int(lim["released"].get(box) or 0)
        r = self.db.execute("SELECT since, until FROM held WHERE box=? AND until>? ORDER BY id DESC LIMIT 1", (box, now)).fetchone()
        if r and r[0] >= free:
            return True
        top, mins = int(lim["burst_rcpt"] or 0), int(lim["burst_min"] or 10)
        if not top:
            return False
        seen = [x for x in self.recent.get(box, []) if x[0] > now - mins * 60 and x[0] >= free]
        total = sum(n for _, n in seen) + rcpts
        if total <= top or not seen:        # çok alıcılı tek bir duyuru geçer, ardından gelen denetlenir
            self.recent[box] = seen + [(now, rcpts)]
            return False
        self.recent.pop(box, None)
        hold = int(lim["burst_hold"])       # dakika; 0: yalnızca uyar, -1: yönetici açana kadar
        again = hold > 0 and self.db.execute("SELECT 1 FROM held WHERE box=? AND since>? AND since>=? AND until>since", (box, now - 86400, free)).fetchone()
        until = now if hold == 0 else FOREVER if hold < 0 or again else now + hold * 60     # bir günde ikinci kez: kendiliğinden açılmaz
        self.db.execute("INSERT INTO held(box, since, until, rcpts, minutes) VALUES(?,?,?,?,?)", (box, now, until, total, mins))
        print(f"ani gonderim kutu={box} alici={total} dakika={mins} kisitlama={'yok' if until == now else 'suresiz' if until == FOREVER else hold}", flush=True)
        return until > now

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
                self.db.execute("DELETE FROM held WHERE since < ?", (int(time.time()) - 366 * 86400,))
                self.recent = {b: v for b, v in self.recent.items() if v and v[-1][0] > time.time() - 7200}
            one = lambda s, a: self.db.execute(s, a).fetchone()[0] or 0  # noqa: E731
            why = ""
            if b_day and one("SELECT SUM(rcpts) FROM sent WHERE box=? AND day=?", (box, day)) + rcpts > b_day:
                why = f"gunluk gonderim sinirina ulasildi ({b_day} alici)"
            elif b_hour and one("SELECT SUM(rcpts) FROM sent WHERE box=? AND day=? AND hour=?",
                                (box, day, hour)) + rcpts > b_hour:
                why = f"saatlik gonderim sinirina ulasildi ({b_hour} alici)"
            elif d_day and one("SELECT SUM(rcpts) FROM sent WHERE domain=? AND day=?", (dom, day)) + rcpts > d_day:
                why = f"alan adinin gunluk gonderim sinirina ulasildi ({d_day} alici)"
            elif self._burst(box, rcpts, int(now or time.time()), lim):
                why = "gonderim kisitlandi: kisa surede cok sayida ileti gonderildi, yoneticine basvur"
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
