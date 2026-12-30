"""IMAP yardımcıları: bağlantı, klasör adları, liste / ileti okuma."""
import base64
import email
import email.policy
import imaplib
import os
import re
import socket
from datetime import datetime, timezone
from email.header import decode_header, make_header
from email.utils import getaddresses, parsedate_to_datetime

HOST = os.environ.get("HP_WM_IMAP_HOST", "127.0.0.1")
PORT = int(os.environ.get("HP_WM_IMAP_PORT", "143"))
imaplib._MAXLINE = 10_000_000


class MailError(Exception):
    """Kullanıcıya gösterilebilen hata."""


class AuthError(MailError):
    pass


def connect(user, password):
    try:
        c = imaplib.IMAP4(HOST, PORT, timeout=60)
    except OSError:
        raise MailError("Posta sunucusuna ulaşılamıyor, biraz sonra tekrar dene.")
    try:
        c.authenticate("PLAIN", lambda _: b"\0" + user.encode() + b"\0" + password.encode())
        return c
    except imaplib.IMAP4.error as e:
        close(c)
        if "UNAVAILABLE" in str(e) or "Internal" in str(e):
            raise MailError("Posta sunucusu şu an giriş kabul etmiyor, biraz sonra tekrar dene.")
        raise AuthError("E-posta adresi veya şifre hatalı.")
    except (OSError, EOFError):
        raise MailError("Posta sunucusuyla bağlantı koptu.")


def close(c):
    try:
        c.logout()
    except (imaplib.IMAP4.error, OSError, EOFError, socket.error):
        pass


# ---------------- klasör adları (modified UTF-7) ----------------

def enc7(s):
    out, buf = [], []

    def flush():
        if buf:
            b = base64.b64encode("".join(buf).encode("utf-16-be")).decode().rstrip("=").replace("/", ",")
            out.append("&" + b + "-")
            buf.clear()
    for ch in s:
        if " " <= ch <= "~":
            flush()
            out.append("&-" if ch == "&" else ch)
        else:
            buf.append(ch)
    flush()
    return "".join(out)


def dec7(s):
    def sub(m):
        b = m.group(1)
        if not b:
            return "&"
        b = b.replace(",", "/")
        try:
            return base64.b64decode(b + "=" * (-len(b) % 4)).decode("utf-16-be")
        except ValueError:
            return m.group(0)
    return re.sub(r"&([^-]*)-", sub, s)


def check_folder(name):
    if not isinstance(name, str) or not 1 <= len(name) <= 200 or re.search(r'[\x00-\x1f\x7f"\\*%]', name) \
            or name.startswith("/") or name.endswith("/") or "//" in name \
            or any(p in (".", "..") or p.startswith("~") for p in name.split("/")):
        raise MailError("Geçersiz klasör adı.")
    return "INBOX" + name[5:] if name.split("/")[0].upper() == "INBOX" else name


def quoted(name):
    return '"' + enc7(check_folder(name)) + '"'


def _q(text):
    """Arama metni: tırnaklı UTF-8"""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    return b'"' + text.replace("\\", "\\\\").replace('"', '\\"').encode() + b'"'


def ok(res, msg):
    typ, data = res
    if typ != "OK":
        detail = (data[0] or b"").decode("utf-8", "replace") if data and isinstance(data[0], bytes) else ""
        detail = re.sub(r"^\[[^\]]*\] ?", "", detail)[:150]
        raise MailError(msg + (f" ({detail})" if detail else ""))
    return data


def select(c, folder, write=False):
    ok(c.select(quoted(folder), readonly=not write), "Klasör açılamadı.")


ROLES = {"\\sent": "sent", "\\drafts": "drafts", "\\junk": "junk", "\\trash": "trash", "\\archive": "archive"}
ORDER = ["inbox", "drafts", "sent", "archive", "junk", "trash", ""]


def folders(c):
    typ, data = c._simple_command("LIST", '""', '"*"', "RETURN", "(SPECIAL-USE STATUS (MESSAGES UNSEEN UIDNEXT))")
    if typ != "OK":
        raise MailError("Klasörler okunamadı.")
    _, lst = c._untagged_response(typ, data, "LIST")
    _, sts = c._untagged_response(typ, data, "STATUS")
    stat = {}
    for s in sts or []:
        m = re.match(rb'(?:"((?:[^"\\]|\\.)*)"|(\S+)) \((.*)\)', s if isinstance(s, bytes) else b"")
        if m:
            kv = dict(re.findall(rb"(MESSAGES|UNSEEN|UIDNEXT) (\d+)", m.group(3)))
            stat[m.group(1) or m.group(2)] = (int(kv.get(b"MESSAGES", 0)), int(kv.get(b"UNSEEN", 0)), int(kv.get(b"UIDNEXT", 0)))
    out = []
    for x in lst or []:
        m = re.match(rb'\(([^)]*)\) (?:"(?:[^"\\]|\\.)*"|NIL) (?:"((?:[^"\\]|\\.)*)"|(\S+))', x if isinstance(x, bytes) else b"")
        if not m:
            continue
        flags = m.group(1).decode().lower().split()
        raw = m.group(2) or m.group(3)
        name = dec7(re.sub(rb"\\(.)", rb"\1", raw).decode("ascii", "replace"))
        role = "inbox" if name.upper() == "INBOX" else next((ROLES[f] for f in flags if f in ROLES), "")
        n, unseen, nxt = stat.get(raw, (0, 0, 0))
        out.append({"name": name, "role": role, "total": n, "unseen": unseen, "next": nxt, "noselect": "\\noselect" in flags})
    # alt klasörler üst klasörün hemen altında gelir (özel klasörlerin altındakiler de)
    roles = {f["name"]: ORDER.index(f["role"]) for f in out if f["role"]}
    out.sort(key=lambda f: [(roles.get(f["name"].split("/")[0], len(ORDER)) if i == 0 else 0, p.lower())
                            for i, p in enumerate(f["name"].split("/"))])
    return out


def role_folder(c, role):
    """Özel klasör adı; yoksa oluşturur."""
    default = {"sent": "Sent", "drafts": "Drafts", "junk": "Junk", "trash": "Trash", "archive": "Archive"}[role]
    typ, data = c._simple_command("LIST", "(SPECIAL-USE)", '""', '"*"')
    _, lst = c._untagged_response(typ, data, "LIST")
    for x in lst or []:
        m = re.match(rb'\(([^)]*)\) (?:"[^"]*"|NIL) (?:"([^"]*)"|(\S+))', x if isinstance(x, bytes) else b"")
        if m and ("\\" + role) in m.group(1).decode().lower().split():
            return dec7((m.group(2) or m.group(3)).decode("ascii", "replace"))
    c.create(quoted(default))
    c.subscribe(quoted(default))
    return default


def quota(c):
    try:
        typ, data = c.getquotaroot("INBOX")
        m = re.search(rb"STORAGE (\d+) (\d+)", b" ".join(x for x in data[1] if isinstance(x, bytes)))
        return {"used": int(m.group(1)) * 1024, "total": int(m.group(2)) * 1024} if m else None
    except (imaplib.IMAP4.error, IndexError, TypeError):
        return None


# ---------------- iletiler ----------------

def parse(raw):
    """İleti; başlığa kodlanmadan yazılmış UTF-8 / Türkçe (cp1254) harfler de okunur."""
    msg = email.message_from_bytes(raw, policy=email.policy.compat32)

    def fix(v):
        b = v.encode("ascii", "surrogateescape")
        try:
            return b.decode("utf-8")
        except UnicodeDecodeError:
            return b.decode("cp1254", "replace")
    msg._headers = [(k, fix(v) if isinstance(v, str) and re.search("[\udc80-\udcff]", v) else v) for k, v in msg.raw_items()]
    return msg


def header(v):
    if not v:
        return ""
    try:
        s = str(make_header(decode_header(str(v))))
    except (ValueError, LookupError, UnicodeError):
        s = str(v)
    return re.sub(r"[\x00-\x1f\x7f]+", " ", s.encode("utf-8", "replace").decode("utf-8", "replace")).strip()


def addrs(v):
    vals = v if isinstance(v, list) else [v]
    out = []
    for n, a in getaddresses([re.sub(r"[\r\n]+", " ", str(x)) for x in vals if x]):
        if a or n:
            out.append({"name": header(n), "email": a[:320]})
    return out


def msg_ts(v, fallback=0):
    try:
        d = parsedate_to_datetime(str(v))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return int(d.timestamp())
    except (TypeError, ValueError, IndexError, OverflowError):
        return fallback


CATS = ("red", "blue", "purple", "yellow", "orange", "green")
CAT = "hpc-"
FILTERS = {"unseen": [b"UNSEEN"], "seen": [b"SEEN"], "flagged": [b"FLAGGED"], "answered": [b"ANSWERED"],
           "unanswered": [b"UNANSWERED"], "attach": [b"HEADER", b"Content-Type", b'"multipart/mixed"'],
           "nocat": [x for c in CATS for x in (b"UNKEYWORD", (CAT + c).encode())],
           **{"cat-" + c: [b"KEYWORD", (CAT + c).encode()] for c in CATS}}
SORTS = {"date": "ARRIVAL", "from": "DISPLAYFROM", "subject": "SUBJECT", "size": "SIZE"}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def criteria(q="", flt="", since="", before=""):
    out = list(FILTERS.get(flt, []))
    for k, v in ((b"SENTSINCE", since), (b"SENTBEFORE", before)):
        if v:
            try:
                d = datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                raise MailError("Tarih geçersiz.")
            out += [k, f"{d.day}-{MONTHS[d.month - 1]}-{d.year}".encode()]
    keys = {"from": b"FROM", "kimden": b"FROM", "to": b"TO", "kime": b"TO", "subject": b"SUBJECT", "konu": b"SUBJECT",
            "body": b"BODY", "metin": b"BODY"}
    for m in re.finditer(r'(?:(\w+):)?(?:"([^"]*)"|(\S+))', (q or "")[:300]):
        k, word = (m.group(1) or "").lower(), m.group(2) or m.group(3) or ""
        if not word:
            continue
        if k in keys:
            out += [keys[k], _q(word)]
        else:
            w = _q((m.group(1) + ":" if m.group(1) else "") + word)
            out += [b"OR", b"OR", b"FROM", w, b"TO", w, b"OR", b"SUBJECT", w, b"BODY", w]
    return out or [b"ALL"]


def search(c, q="", flt="", since="", before="", sort="date", asc=False):
    key = ("" if asc else "REVERSE ") + SORTS.get(sort, "ARRIVAL") + ("" if sort in ("", "date") else " REVERSE ARRIVAL")
    data = ok(c.uid("SORT", f"({key})", "UTF-8", *criteria(q, flt, since, before)), "Arama yapılamadı.")
    return [int(x) for x in (data[0] or b"").split()]


def fetch_groups(data):
    """imaplib FETCH yanıtını ileti başına (üst veri, [literal'ler]) gruplarına ayırır."""
    groups = []
    for item in data or []:
        meta, lit = item if isinstance(item, tuple) else (item, None)
        if not isinstance(meta, bytes):
            continue
        if re.match(rb"^\d+ \(", meta):
            groups.append([b"", []])
        if not groups:
            continue
        groups[-1][0] += meta
        if lit is not None:
            groups[-1][1].append((meta, lit))
    return groups


HDRS = "BODY.PEEK[HEADER.FIELDS (FROM TO SUBJECT DATE CONTENT-TYPE X-PRIORITY)]"


def listing(c, uids):
    if not uids:
        return []
    data = ok(c.uid("FETCH", ",".join(map(str, uids)), f"(UID FLAGS RFC822.SIZE INTERNALDATE PREVIEW {HDRS})"),
              "İletiler okunamadı.")
    res = {}
    for meta, lits in fetch_groups(data):
        m = re.search(rb"UID (\d+)", meta)
        if not m:
            continue
        uid = int(m.group(1))
        flags = (re.search(rb"FLAGS \(([^)]*)\)", meta) or [b"", b""])[1].decode("ascii", "replace").lower().split()
        raw, prev = b"", ""
        for mt, lit in lits:
            if mt.rstrip().endswith(b"}") and re.search(rb"PREVIEW (?:\(FUZZY\) )?\{\d+\}$", mt.rstrip()):
                prev = lit.decode("utf-8", "replace")
            else:
                raw = lit
        pm = re.search(rb'PREVIEW (?:\(FUZZY\) )?"((?:[^"\\]|\\.)*)"', meta)
        if pm:
            prev = re.sub(rb"\\(.)", rb"\1", pm.group(1)).decode("utf-8", "replace")
        h = parse(raw)
        idate = re.search(rb'INTERNALDATE "([^"]+)"', meta)
        ts = 0
        if idate:
            ts = int(datetime.strptime(idate.group(1).decode().strip(), "%d-%b-%Y %H:%M:%S %z").timestamp())
        size = re.search(rb"RFC822.SIZE (\d+)", meta)
        res[uid] = {"uid": uid, "seen": "\\seen" in flags, "flagged": "\\flagged" in flags,
                    "answered": "\\answered" in flags, "draft": "\\draft" in flags,
                    "forwarded": "$forwarded" in flags, "cats": cats(flags), "priority": priority(h), "from": addrs(h.get_all("From") or [])[:3],
                    "to": addrs(h.get_all("To") or [])[:5], "subject": header(h.get("Subject")), "ts": ts,
                    "size": int(size.group(1)) if size else 0, "preview": prev[:200],
                    "attach": "multipart/mixed" in str(h.get("Content-Type", "")).lower()}
    return [res[u] for u in uids if u in res]


def cats(flags):
    return [c for c in CATS if CAT + c in flags]


def priority(h):
    m = re.match(r"\s*([1-5])", str(h.get("X-Priority") or ""))
    return {"1": "high", "2": "high", "4": "low", "5": "low"}.get(m.group(1) if m else "", "")


def fetch_raw(c, uid):
    data = ok(c.uid("FETCH", str(int(uid)), "(FLAGS BODY.PEEK[])"), "İleti okunamadı.")
    for meta, lits in fetch_groups(data):
        if lits:
            flags = (re.search(rb"FLAGS \(([^)]*)\)", meta) or [b"", b""])[1].decode("ascii", "replace").lower().split()
            return lits[0][1], flags
    raise MailError("İleti bulunamadı; taşınmış veya silinmiş olabilir.")


def leaf_parts(msg, depth=0):
    """Gösterilebilir parçalar; eklenmiş ileti (message/rfc822) tek ek sayılır."""
    if depth > 30:
        return
    if msg.get_content_maintype() == "multipart":
        for p in msg.get_payload() if isinstance(msg.get_payload(), list) else []:
            yield from leaf_parts(p, depth + 1)
    else:
        yield msg


def part_bytes(p):
    if p.get_content_type() == "message/rfc822":
        inner = p.get_payload()
        return inner[0].as_bytes() if isinstance(inner, list) and inner else b""
    return p.get_payload(decode=True) or b""


def part_text(p):
    raw = part_bytes(p)
    for cs in (p.get_content_charset(), "utf-8", "cp1254"):
        try:
            return raw.decode(cs or "utf-8")
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("latin-1")


def part_name(p, i):
    name = header(p.get_filename()) or ""
    if not name and p.get_content_type() == "message/rfc822":
        name = "ileti.eml"
    name = re.sub(r'[\x00-\x1f\x7f/\\"<>|:*?\u202a-\u202e\u2066-\u2069]', "_", name).strip(". ")[:180]
    return name or f"ek-{i}"


def split(raw):
    """(ileti, html, metin, ekler, cid haritası)"""
    msg = parse(raw)
    html, text, files, cids = "", "", [], {}
    for i, p in enumerate(leaf_parts(msg)):
        ct = p.get_content_type()
        disp = str(p.get("Content-Disposition", "")).lower().strip()
        attached = disp.startswith("attachment") or bool(p.get_filename())
        if ct == "text/html" and not attached:
            html += part_text(p)
        elif ct == "text/plain" and not attached:
            text += ("\n" if text else "") + part_text(p)
        else:
            cid = str(p.get("Content-ID", "")).strip().strip("<>")
            if cid and ct.startswith("image/"):
                cids[cid] = p
            files.append({"part": i, "name": part_name(p, i), "type": ct, "size": len(part_bytes(p)),
                          "inline": bool(cid) and not disp.startswith("attachment"), "cid": cid})
    return msg, html, text, files, cids


def get_part(raw, idx):
    msg = parse(raw)
    for i, p in enumerate(leaf_parts(msg)):
        if i == idx:
            return part_name(p, i), p.get_content_type(), part_bytes(p)
    raise MailError("Ek bulunamadı.")
