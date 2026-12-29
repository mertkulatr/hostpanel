"""Kurallar (otomatik yanıt, yönlendirme, süzgeçler) -> Sieve betiği ve küçük ManageSieve istemcisi."""
import base64
import os
import re
import socket

from imapx import MailError, check_folder

HOST = os.environ.get("HP_WM_IMAP_HOST", "127.0.0.1")
PORT = int(os.environ.get("HP_WM_SIEVE_PORT", "4190"))
NAME = "hostpanel"
EMAIL = re.compile(r"[A-Za-z0-9._+-]{1,64}@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z][A-Za-z0-9-]{0,61}[A-Za-z0-9]")
FIELDS = {"from": 'address :all{op} "from"', "to": 'address :all{op} ["to", "cc"]', "subject": 'header{op} "subject"'}
OPS = {"contains": " :contains", "is": " :is"}


def s(v):
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"'


def line(v, n, what):
    v = re.sub(r"[\x00-\x1f\x7f]+", " ", str(v or "")).strip()
    if len(v) > n:
        raise MailError(f"{what} çok uzun.")
    return v


def senders(v):
    """Adres (a@b.com) veya alan adı (@b.com) listesi"""
    v = v if isinstance(v, list) else re.split(r"[,;\s]+", str(v or ""))
    out = [a for a in dict.fromkeys(str(x).strip().lower() for x in v) if a]
    if len(out) > 300:
        raise MailError("Gönderici listesinde en fazla 300 kayıt olabilir.")
    for a in out:
        if not EMAIL.fullmatch(a if not a.startswith("@") else "x" + a):
            raise MailError(f"Geçersiz adres: {a[:80]} (alan adı için @ornek.com yaz)")
    return out


def matches(lst, addr):
    return addr in lst or "@" + addr.rpartition("@")[2] in lst


def normalize(r):
    """Gelen kural nesnesini doğrular; yalnızca bilinen alanlar kalır."""
    r = r if isinstance(r, dict) else {}
    vac, fwd = (x if isinstance(x, dict) else {} for x in (r.get("vacation"), r.get("forward")))
    out = {"vacation": {"on": bool(vac.get("on")), "subject": line(vac.get("subject"), 200, "Konu"),
                        "text": str(vac.get("text") or "").replace("\r\n", "\n").replace("\0", "")[:5000],
                        "from": "", "until": ""},
           "forward": {"on": bool(fwd.get("on")), "to": [], "keep": bool(fwd.get("keep", True))}, "filters": [],
           "blocked": senders(r.get("blocked")), "trusted": senders(r.get("trusted"))}
    for k in ("from", "until"):
        v = str(vac.get(k) or "")
        if v and not re.fullmatch(r"\d{4}-\d\d-\d\d", v):
            raise MailError("Tarih geçersiz.")
        out["vacation"][k] = v
    if out["vacation"]["on"] and not out["vacation"]["text"].strip():
        raise MailError("Otomatik yanıt metni boş olamaz.")
    to = fwd.get("to") or []
    to = to if isinstance(to, list) else re.split(r"[,;\s]+", str(to))
    out["forward"]["to"] = [a for a in dict.fromkeys(str(x).strip().lower() for x in to) if a]
    if any(not EMAIL.fullmatch(a) for a in out["forward"]["to"]):
        raise MailError("Yönlendirme adresi geçersiz.")
    if len(out["forward"]["to"]) > 3:
        raise MailError("En fazla 3 adrese yönlendirilebilir.")
    if out["forward"]["on"] and not out["forward"]["to"]:
        raise MailError("Yönlendirilecek adresi yaz.")
    fl = r.get("filters") or []
    if not isinstance(fl, list) or len(fl) > 50:
        raise MailError("En fazla 50 süzgeç eklenebilir.")
    for f in fl:
        if not isinstance(f, dict) or not all(isinstance(f.get(k), str) for k in ("field", "op", "action")):
            raise MailError("Süzgeç eksik veya geçersiz.")
        val = line(f.get("value"), 200, "Süzgeç metni")
        if f.get("field") not in FIELDS or f.get("op") not in OPS or f.get("action") not in ("move", "read", "flag", "delete") \
                or not val:
            raise MailError("Süzgeç eksik veya geçersiz.")
        x = {"field": f["field"], "op": f["op"], "value": val, "action": f["action"], "folder": "",
             "on": f.get("on") is not False}
        if x["action"] == "move":
            x["folder"] = check_folder(f.get("folder"))
        out["filters"].append(x)
    return out


def script(r, addresses):
    """Doğrulanmış kurallardan Sieve betiği."""
    out = ['# hostpanel webmail tarafindan uretilir',
           'require ["fileinto", "mailbox", "copy", "vacation", "imap4flags", "date", "relational"];', ""]
    for test, lst in (('address :is "from"', [a for a in r["blocked"] if a[0] != "@"]),
                      ('address :domain :is "from"', [a[1:] for a in r["blocked"] if a[0] == "@"])):
        if lst:
            out.append(f'if {test} [{", ".join(s(a) for a in lst)}] {{ fileinto :create "Junk"; stop; }}')
    for f in r["filters"]:
        if not f["on"]:
            continue
        act = {"move": f"fileinto :create {s(f['folder'])}; stop;", "read": 'addflag "\\\\Seen";',
               "flag": 'addflag "\\\\Flagged";', "delete": 'fileinto :create "Trash"; stop;'}[f["action"]]
        test = FIELDS[f["field"]].format(op=OPS[f["op"]])
        out.append(f"if {test} {s(f['value'])} {{ {act} }}")
    v = r["vacation"]
    if v["on"]:
        tests = ['not header :contains "X-Spam" "Yes"']
        if v["from"]:
            tests.append(f'currentdate :value "ge" "date" {s(v["from"])}')
        if v["until"]:
            tests.append(f'currentdate :value "le" "date" {s(v["until"])}')
        subj = f" :subject {s(v['subject'])}" if v["subject"] else ""
        adr = ", ".join(s(a) for a in addresses)
        out.append(f"if allof({', '.join(tests)}) {{\n  vacation :days 1{subj} :addresses [{adr}] {s(v['text'])};\n}}")
    if r["forward"]["on"]:
        for i, a in enumerate(r["forward"]["to"]):
            last = i == len(r["forward"]["to"]) - 1
            out.append(f"redirect{'' if last and not r['forward']['keep'] else ' :copy'} {s(a)};")
    return "\n".join(out) + "\n"


class Client:
    def __init__(self, user, password):
        try:
            self.sock = socket.create_connection((HOST, PORT), timeout=30)
        except OSError:
            raise MailError("Kural servisine ulaşılamıyor.")
        self.f = self.sock.makefile("rb")
        self._reply("bağlantı")
        tok = base64.b64encode(b"\0" + user.encode() + b"\0" + password.encode()).decode()
        self.cmd(f'AUTHENTICATE "PLAIN" "{tok}"', "giriş")

    def _reply(self, what):
        out = []
        while True:
            ln = self.f.readline(65536)
            if not ln:
                raise MailError("Kural servisi bağlantıyı kapattı.")
            m = re.search(rb"\{(\d+)\+?\}\r\n$", ln)
            lit = self.f.read(min(int(m.group(1)), 1_000_000)) if m else b""
            if re.match(rb"(OK|NO|BYE)\b", ln, re.I):
                if ln[:2].upper() != b"OK":
                    detail = (lit or ln[3:]).decode("utf-8", "replace").strip()
                    raise MailError(f"Kurallar kaydedilemedi ({what}): {detail[:300]}")
                return out
            out.append(ln + lit)

    def cmd(self, text, what):
        self.sock.sendall(text.encode() + b"\r\n")
        return self._reply(what)

    def put(self, body):
        b = body.encode()
        self.sock.sendall(f'PUTSCRIPT "{NAME}" {{{len(b)}+}}\r\n'.encode() + b + b"\r\n")
        self._reply("betik")
        self.cmd(f'SETACTIVE "{NAME}"', "etkinleştirme")

    def close(self):
        try:
            self.sock.sendall(b"LOGOUT\r\n")
            self.sock.close()
        except OSError:
            pass
