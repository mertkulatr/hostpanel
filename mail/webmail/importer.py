"""Başka bir posta sunucusundaki kutuyu klasörleriyle buraya taşıyan işçi (hostpanel-mailimport.service).

Webmail'in kendisi dış ağa çıkamaz; dışarı bağlanan tek süreç budur. İşleri webmail.db'deki imports tablosundan alır.
Kaynak kutu yalnızca okunur (EXAMINE, BODY.PEEK): orada hiçbir şey silinmez, okundu bile yapılmaz.
Yarıda kalan ya da yeniden başlatılan iş, hedefte zaten olan iletileri atlayarak sürer.
"""
import hashlib
import ipaddress
import json
import re
import socket
import ssl
import threading
import time
from collections import Counter

import imapx
import store
from imapx import AuthError, MailError, imaplib

PORTS = {"ssl": 993, "starttls": 143}
MAX_MSG = 80 * 1024 * 1024
MAX_FOLDERS = 1000
WORKERS, TRIES, BATCH = 2, 8, 200
KNOWN = {"gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com", "outlook.com": "outlook.office365.com",
         "hotmail.com": "outlook.office365.com", "live.com": "outlook.office365.com", "msn.com": "outlook.office365.com",
         "yandex.com": "imap.yandex.com", "yandex.com.tr": "imap.yandex.com.tr", "yandex.ru": "imap.yandex.com",
         "yahoo.com": "imap.mail.yahoo.com", "icloud.com": "imap.mail.me.com", "me.com": "imap.mail.me.com"}
ROLE_DEST = {"sent": "Sent", "drafts": "Drafts", "junk": "Junk", "trash": "Trash", "archive": "Archive"}
ROLE_NAMES = {
    "sent": ("sent", "sent items", "sent messages", "sent mail", "gönderilen", "gönderilenler", "gönderilmiş öğeler",
             "gönderilmiş postalar", "gönderilen öğeler", "gönderilmiş"),
    "drafts": ("drafts", "draft", "taslaklar", "taslak"),
    "junk": ("junk", "junk e-mail", "junk email", "spam", "bulk mail", "gereksiz", "gereksiz e-posta", "istenmeyen",
             "istenmeyen e-posta", "önemsiz", "önemsiz e-posta"),
    "trash": ("trash", "deleted items", "deleted messages", "deleted", "bin", "çöp", "çöp kutusu", "silinmiş öğeler", "silinen öğeler"),
    "archive": ("archive", "archives", "arşiv"),
}


class Stopped(Exception):
    """Kullanıcı durdurdu ya da kutu silindi."""


class Transient(Exception):
    """Bağlantı sorunu; iş biraz sonra kaldığı yerden sürer."""


# ---------------- kaynak sunucu ----------------

def resolve(host):
    """Yalnızca herkese açık adres: iç ağdaki servislere bu yolla ulaşılamaz."""
    try:
        ips = [a[4][0] for a in socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)]
    except (OSError, UnicodeError):
        raise MailError(f"Sunucu adı bulunamadı: {host}")
    for ip in ips:
        if ipaddress.ip_address(ip).is_global and not ipaddress.ip_address(ip).is_multicast:
            return ip
    raise MailError(f"{host} herkese açık bir adrese gitmiyor.")


class Source(imaplib.IMAP4):
    def __init__(self, host, ip, tls, loose):
        self.ip, self.tls = ip, tls
        self.ctx = ssl.create_default_context()
        if loose:  # eski sunucu ya da kendinden imzalı sertifika: kullanıcı açıkça kabul etti
            self.ctx.check_hostname, self.ctx.verify_mode = False, ssl.CERT_NONE
            self.ctx.minimum_version = ssl.TLSVersion.TLSv1
            self.ctx.set_ciphers("DEFAULT:@SECLEVEL=0")
        super().__init__(host, PORTS[tls], timeout=90)

    def _create_socket(self, timeout):
        s = socket.create_connection((self.ip, self.port), timeout)
        return self.ctx.wrap_socket(s, server_hostname=self.host) if self.tls == "ssl" else s

    def read(self, size):
        if size > MAX_MSG:
            raise self.abort("veri cok buyuk")
        return super().read(size)


def hint(host):
    if "gmail" in host or "yahoo" in host or "me.com" in host or "yandex" in host:
        return " Bu sağlayıcı normal şifreyi kabul etmez; hesap güvenlik ayarlarından bir uygulama şifresi oluşturup onu yaz."
    if "office365" in host or "outlook" in host:
        return " Microsoft bu hesaplarda şifreyle IMAP girişini kapattı; kutu buradan taşınamayabilir."
    return ""


def login(job, password):
    host, tls = job["host"], job["tls"]
    ip = resolve(host)
    try:
        c = Source(host, ip, tls, job["loose"])
        try:
            if tls == "starttls":
                if "STARTTLS" not in c.capabilities:
                    raise MailError(f"{host} şifreli bağlantıyı (STARTTLS) desteklemiyor; SSL/TLS seçeneğini dene.")
                c.starttls(c.ctx)
        except BaseException:
            imapx.close(c)
            raise
    except ssl.SSLCertVerificationError as e:
        raise MailError(f"{host} sunucusunun sertifikası doğrulanamadı ({e.verify_message}). Sunucuya güveniyorsan "
                        "\"Sertifikayı doğrulama\" seçeneğini açıp yeniden dene.")
    except ssl.SSLError as e:
        raise MailError(f"{host} ile şifreli bağlantı kurulamadı ({e.reason or 'TLS'}). Sunucu eskiyse \"Sertifikayı "
                        "doğrulama\" seçeneğini açıp yeniden dene.")
    except (OSError, EOFError, imaplib.IMAP4.error):
        raise Transient(f"{host}:{PORTS[tls]} adresine bağlanılamadı.")
    user = job["login"]
    try:
        if (user + password).isascii() and "LOGINDISABLED" not in c.capabilities:
            c.login(user, password)
        else:
            c.authenticate("PLAIN", lambda _: b"\0" + user.encode() + b"\0" + password.encode())
        return c
    except (imaplib.IMAP4.abort, OSError, EOFError):
        imapx.close(c)
        raise Transient(f"{host} giriş sırasında bağlantıyı kapattı.")
    except imaplib.IMAP4.error as e:
        imapx.close(c)
        why = re.sub(r"^b?['\"]?(\[[^]]*\])? ?", "", str(e))[:120]
        raise AuthError(f"{host} kullanıcı adını veya şifreyi kabul etmedi ({why}).{hint(host)}")


def guesses(addr):
    d = addr.rpartition("@")[2].lower()
    return [KNOWN[d]] if d in KNOWN else ["imap." + d, "mail." + d]


# ---------------- klasör planı ----------------

def list_rows(data):
    """LIST yanıtı -> [(bayraklar, ayraç, ham ad)]"""
    out = []
    for x in data or []:
        lit = None
        if isinstance(x, tuple):
            x, lit = x
        if not isinstance(x, bytes):
            continue
        m = re.match(rb'\(([^)]*)\) (?:"((?:[^"\\]|\\.)*)"|NIL) (?:"((?:[^"\\]|\\.)*)"|\{\d+\}|(\S+))', x)
        if not m:
            continue
        raw = lit if lit is not None else re.sub(rb"\\(.)", rb"\1", m.group(3)) if m.group(3) is not None else m.group(4)
        sep = re.sub(rb"\\(.)", rb"\1", m.group(2) or b"").decode("latin-1")
        if raw:
            out.append((m.group(1).decode("latin-1").lower().split(), sep, raw))
    return out


def _part(p):
    p = re.sub(r'[\x00-\x1f\x7f"\\*%/]', "_", p).strip()
    return "_" if p in ("", ".", "..") else "_" + p[1:] if p.startswith("~") else p


def _low(s, want):
    return s.replace("İ", "i").replace("I", "ı" if "ı" in want else "i").lower()


def plan(rows, prefix=""):
    """Kaynak klasörleri buradaki adlarına eşler: [{raw, name, to, role, on}], üst klasör altındakilerden önce."""
    items = []
    for flags, sep, raw in rows:
        try:
            name = imapx.dec7(raw.decode("ascii"))
        except UnicodeDecodeError:
            name = raw.decode("utf-8", "replace")
        items.append({"flags": flags, "sep": sep, "raw": raw, "name": name})
    top = [i for i in items if i["name"].upper() != "INBOX"]
    if not prefix and top and all(i["sep"] and i["name"].upper().startswith("INBOX" + i["sep"]) for i in top):
        names = {n for v in ROLE_NAMES.values() for n in v}
        if any(i["name"][6:].lower() in names or set(i["flags"]) & set(imapx.ROLES) for i in top):
            prefix = "INBOX" + top[0]["sep"]  # cPanel / Courier: her şey INBOX'ın altında görünür
    used, roles = {"INBOX"}, {}
    for i in items:
        n = i["name"]
        if prefix and n.upper() != "INBOX" and n.upper().startswith(prefix.upper()):
            n = n[len(prefix):]
        i["parts"] = [p for p in (n.split(i["sep"]) if i["sep"] else [n])] or [n]
        if i["parts"][0].upper() == "INBOX":
            i["parts"][0] = "INBOX"
        i["role"] = "all" if "\\all" in i["flags"] else "view" if {"\\flagged", "\\important"} & set(i["flags"]) else \
            next((imapx.ROLES[f] for f in i["flags"] if f in imapx.ROLES), "")
        if i["role"] in ROLE_DEST:
            roles.setdefault(i["role"], i)
    for role, names in ROLE_NAMES.items():
        for want in names:
            for i in items:
                if role not in roles and len(i["parts"]) == 1 and _low(i["parts"][0], want) == want:
                    roles[role] = i
    for role, i in roles.items():
        i["role"] = role
        i["to"] = ROLE_DEST[role]
        used.add(i["to"])
    items.sort(key=lambda i: (i["role"] == "all", i["parts"] != ["INBOX"], len(i["parts"]), [p.lower() for p in i["parts"]]))
    at, out = {}, []
    for i in items:
        if "to" not in i:
            if i["parts"] == ["INBOX"]:
                i["to"], i["role"] = "INBOX", "inbox"
            elif i["role"] == "all":
                i["to"] = "Archive"
            else:
                up = at.get(tuple(i["parts"][:-1]))
                base = to = "/".join([up] if up else [_part(p) for p in i["parts"][:-1]]) + ("/" if len(i["parts"]) > 1 else "") + _part(i["parts"][-1])
                n = 2
                while to in used:
                    to, n = f"{base} ({n})", n + 1
                i["to"] = to
                used.add(to)
        at[tuple(i["parts"])] = i["to"]
        if not {"\\noselect", "\\nonexistent"} & set(i["flags"]):
            out.append({"raw": i["raw"].decode("latin-1"), "name": i["name"], "to": i["to"], "on": i["role"] != "view",
                        "role": i["role"]})
    return out


def raw_name(f):
    return b'"' + re.sub(rb'(["\\])', rb"\\\1", f["raw"].encode("latin-1")) + b'"'


def survey(c):
    prefix = ""
    if "NAMESPACE" in c.capabilities:
        try:
            m = re.match(rb'\(\("((?:[^"\\]|\\.)*)"', (c.namespace()[1] or [b""])[0] or b"")
            prefix = imapx.dec7(m.group(1).decode("latin-1")) if m else ""
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error:
            pass
    out = plan(list_rows(imapx.ok(c.list('""', '"*"'), "Klasörler okunamadı.")), prefix)
    if len(out) > MAX_FOLDERS:
        raise MailError(f"Kutuda {MAX_FOLDERS} klasörden fazlası var.")
    for f in out:
        f["total"] = 0
        try:
            m = re.search(rb"MESSAGES (\d+)", b" ".join(x for x in c.status(raw_name(f), "(MESSAGES)")[1] if isinstance(x, bytes)))
            f["total"] = int(m.group(1)) if m else 0
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error:
            pass
    return out


# ---------------- kopyalama ----------------

HEAD = "(UID RFC822.SIZE BODY.PEEK[HEADER.FIELDS (MESSAGE-ID DATE FROM SUBJECT)])"


def key_of(raw):
    """Aynı iletiyi tanıyan anahtar: Message-ID; yoksa tarih, gönderen ve konu."""
    h = {}
    for k, v in re.findall(rb"^([\w-]+):((?:.*(?:\r?\n[ \t].*)*))", raw, re.M):
        h.setdefault(k.lower(), re.sub(rb"\s+", b" ", v).strip())
    mid = h.get(b"message-id")
    return hashlib.sha1(mid or b"|".join(h.get(k, b"") for k in (b"date", b"from", b"subject"))).digest()


def heads(c, uids):
    """{uid: (anahtar, boyut, başlık)}"""
    out = {}
    data = imapx.ok(c.uid("FETCH", ",".join(map(str, uids)), HEAD), "İletiler okunamadı.")
    for meta, lits in imapx.fetch_groups(data):
        m, s = re.search(rb"UID (\d+)", meta), re.search(rb"RFC822\.SIZE (\d+)", meta)
        if m:
            raw = lits[0][1] if lits else b""
            out[int(m.group(1))] = (key_of(raw), int(s.group(1)) if s else 0, raw)
    return out


def all_uids(c):
    data = imapx.ok(c.uid("SEARCH", "ALL"), "İletiler okunamadı.")
    return sorted({int(x) for d in data if isinstance(d, bytes) for x in d.split() if x.isdigit()})


def present(c, folder):
    """Hedef klasörde zaten olanlar."""
    imapx.ok(c.select(imapx.quoted(folder), readonly=True), "Klasör açılamadı.")
    uids, have = all_uids(c), Counter()
    for i in range(0, len(uids), BATCH):
        have.update(k for k, _, _ in heads(c, uids[i:i + BATCH]).values())
    return have


KEEP = {"\\seen": "\\Seen", "\\answered": "\\Answered", "\\flagged": "\\Flagged", "\\draft": "\\Draft", "$forwarded": "$Forwarded"}


def body(c, uid):
    data = imapx.ok(c.uid("FETCH", str(uid), "(UID FLAGS INTERNALDATE BODY.PEEK[])"), "İleti okunamadı.")
    for meta, lits in imapx.fetch_groups(data):
        if lits and re.search(rb"UID (\d+)", meta):
            fl = (re.search(rb"FLAGS \(([^)]*)\)", meta) or [b"", b""])[1].decode("latin-1").lower().split()
            d = re.search(rb'INTERNALDATE ("[ \d]\d-\w{3}-\d{4} \d\d:\d\d:\d\d [+-]\d{4}")', meta)
            return lits[0][1], "(" + " ".join(KEEP[f] for f in fl if f in KEEP) + ")", d.group(1).decode() if d else None
    raise MailError("İleti sunucudan alınamadı.")


class Copy:
    def __init__(self, job):
        self.job, self.folders, self.errors = job, json.loads(job["folders"]), json.loads(job["errors"])
        self.saved, self.moved = 0, False

    def save(self, force=False):
        if force or time.time() - self.saved > 1:
            self.saved = time.time()
            if not store.imp_set(self.job["id"], "run", folders=json.dumps(self.folders), errors=json.dumps(self.errors),
                                 **({"tries": 0} if self.moved else {})):
                raise Stopped()

    def bad(self, f, head, why):
        f["bad"] += 1
        if len(self.errors) < 100:
            m = imapx.parse(head)
            self.errors.append({"folder": f["to"], "subject": imapx.header(m.get("Subject"))[:150], "why": str(why)[:200]})

    def run(self, src, dst):
        todo = [f for f in self.folders if f["on"]]
        seen = None
        for f in todo:
            if f.get("fin"):
                continue
            f["now"] = True
            self.save(True)
            if f["to"] != "INBOX":
                typ, d = dst.create(imapx.quoted(f["to"]))
                if typ != "OK" and b"EXIST" not in (d[0] or b"").upper():
                    self.errors.append({"folder": f["to"], "subject": "", "why": "Klasör oluşturulamadı: " + (d[0] or b"").decode("utf-8", "replace")[:150]})
                    f["bad"], f["fin"], f["now"] = f["total"], True, False
                    continue
                dst.subscribe(imapx.quoted(f["to"]))
            if f["role"] == "all":  # Gmail "Tüm Postalar": yalnızca başka klasörde olmayanlar
                seen = Counter()
                for x in imapx.folders(dst):
                    if not x["noselect"]:
                        seen.update(present(dst, x["name"]))
            self.folder(src, dst, f, seen if f["role"] == "all" else present(dst, f["to"]))
            f["fin"], f["now"] = True, False
            f.pop("stuck", None)
        self.save(True)

    def folder(self, src, dst, f, have):
        typ, _ = src.select(raw_name(f), readonly=True)
        if typ != "OK":
            self.errors.append({"folder": f["to"], "subject": "", "why": "Kaynak klasör açılamadı."})
            f["bad"] = f["total"]
            return
        uids, before, found = all_uids(src), f["copied"], 0
        f["total"], f["bad"] = len(uids), 0
        self.errors = [e for e in self.errors if e["folder"] != f["to"]]
        for i in range(0, len(uids), BATCH):
            chunk = uids[i:i + BATCH]
            info = heads(src, chunk)
            for uid in chunk:
                key, size, head = info.get(uid, (None, 0, b""))
                if key is None:  # bu arada kaynaktan silinmiş
                    f["total"] -= 1
                elif have[key] > 0:
                    if f["role"] != "all":
                        have[key] -= 1
                    found += 1
                    f["same"] = max(0, found - before)
                elif uid in f.get("skip", []):
                    self.bad(f, head, "Sunucu bu iletide bağlantıyı kesti.")
                elif size > MAX_MSG:
                    self.bad(f, head, f"İleti çok büyük ({size // 1048576} MB).")
                else:
                    self.one(src, dst, f, uid, head, key, have)
                self.save()

    def one(self, src, dst, f, uid, head, key, have):
        try:
            raw, flags, date = body(src, uid)
            typ, d = dst.append(imapx.quoted(f["to"]), flags, date, raw)
        except (imaplib.IMAP4.abort, OSError, EOFError):
            # aynı ileti bağlantıyı üç kez keserse atlanır; yoksa iş hiç ilerlemez
            st = f.get("stuck") or [0, 0]
            f["stuck"] = [uid, st[1] + 1 if st[0] == uid else 1]
            if f["stuck"][1] >= 3:
                f.setdefault("skip", []).append(uid)
            self.save(True)
            raise
        except (MailError, imaplib.IMAP4.error) as e:
            return self.bad(f, head, e)
        if typ != "OK":
            why = (d[0] or b"").decode("utf-8", "replace")
            if "OVERQUOTA" in why.upper() or "quota" in why.lower():
                raise MailError("Kutunun kotası doldu. Taşınan iletiler duruyor; yer açılınca yeniden başlatırsan kaldığı yerden sürer.")
            return self.bad(f, head, why)
        f["copied"] += 1
        f["bytes"] += len(raw)
        self.moved = True
        if f["role"] == "all":
            have[key] += 1


def check(job, password):
    hosts, last = [job["host"]] if job["host"] else guesses(job["login"]), None
    for h in hosts:
        job["host"] = h
        try:
            c = login(job, password)
        except AuthError:
            raise
        except (MailError, Transient) as e:
            last = last if last and "bulunamadı" in str(e) else e  # adı bulunan sunucunun hatası daha açıklayıcı
            continue
        try:
            return survey(c)
        finally:
            imapx.close(c)
    raise MailError(str(last) + ("" if len(hosts) == 1 else " IMAP sunucusunun adını elle yaz."))


def work(job):
    jid, was = job["id"], job["state"]
    try:
        pw = store.unseal(job["secret"])
        if was == "checking":
            folders = [{**f, "copied": 0, "same": 0, "bad": 0, "bytes": 0} for f in check(job, pw)]
            store.imp_set(jid, was, state="ready", host=job["host"], folders=json.dumps(folders))
            return
        src = dst = None
        try:
            src = login(job, pw)
            try:
                dst = imapx.connect(job["user"], store.unseal(job["dest"]))
            except AuthError:
                raise MailError("Hedef kutuya girilemedi; webmail şifresi değişmiş olabilir.")
            except MailError as e:
                raise Transient(str(e))
            Copy(job).run(src, dst)
        finally:
            for c in (src, dst):
                if c:
                    imapx.close(c)
        store.imp_end(jid, "done")
    except Stopped:
        pass
    except (Transient, imaplib.IMAP4.error, OSError, EOFError) as e:
        print(f"tasima baglanti sorunu: {type(e).__name__}: {str(e)[:200]}", flush=True)
        text = str(e) if isinstance(e, Transient) else "Bağlantı koptu."
        tries = store.imp_tries(jid)
        if was == "checking" or tries >= TRIES:
            store.imp_end(jid, "failed", text)
        else:
            store.imp_set(jid, "run", state="wait", at=int(time.time()) + min(600, 15 * 2 ** tries), error=text)
    except MailError as e:
        store.imp_end(jid, "failed", str(e))
    except Exception as e:  # noqa: BLE001 - iş "sürüyor" durumunda asılı kalmasın
        print(f"tasima hatasi: {type(e).__name__}: {str(e)[:300]}", flush=True)
        store.imp_end(jid, "failed", "Beklenmeyen bir sorun oldu; yeniden başlatırsan kaldığı yerden sürer.")


def main():
    store.db()
    store.imp_recover()
    busy, clean = [], 0
    while True:
        try:
            busy = [t for t in busy if t.is_alive()]
            if len(busy) < WORKERS and (job := store.imp_take()):
                busy.append(threading.Thread(target=work, args=(job,), daemon=True))
                busy[-1].start()
                continue
            if time.time() - clean > 300:
                clean = time.time()
                store.imp_expire()
        except Exception as e:  # noqa: BLE001
            print(f"tasima dongusu: {type(e).__name__}: {str(e)[:200]}", flush=True)
        time.sleep(1.5)


if __name__ == "__main__":
    main()
