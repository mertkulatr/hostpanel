"""Takvim, görev, not ve kişi kayıtlarının doğrulanması; iCalendar / vCard / CSV alıp verme."""
import csv
import io
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from imapx import MailError

COLORS = ("blue", "green", "red", "orange", "purple", "gray")
NOTE_COLORS = ("white", "yellow", "pink", "green", "blue")
REPEAT = ("", "daily", "weekly", "monthly", "yearly")
REMIND = (-1, 0, 5, 15, 30, 60, 1440)
CONTACT = {"phone": 60, "company": 120, "title": 120, "address": 300, "notes": 2000}
KINDS = ("event", "task", "note")
MAX_ITEMS = 5000


def text(v, n):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(v or "")).strip()[:n]


def multi(v, n):
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", str(v or "").replace("\r\n", "\n")).strip()[:n]


def day(v):
    try:
        return datetime.strptime(str(v or ""), "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise MailError("Tarih geçersiz.")


def moment(v):
    try:
        return datetime.strptime(str(v or ""), "%Y-%m-%dT%H:%M").strftime("%Y-%m-%dT%H:%M")
    except ValueError:
        raise MailError("Tarih veya saat geçersiz.")


def pick(v, allowed, default):
    return v if v in allowed else default


def event(d):
    allday = d.get("allday") is True
    f = day if allday else moment
    a, b = f(d.get("start")), f(d.get("end") or d.get("start"))
    if b < a:
        raise MailError("Bitiş, başlangıçtan önce olamaz.")
    title = text(d.get("title"), 200)
    if not title:
        raise MailError("Başlık yaz.")
    return {"title": title, "location": text(d.get("location"), 200), "notes": multi(d.get("notes"), 5000),
            "allday": allday, "start": a, "end": b, "color": pick(d.get("color"), COLORS, "blue"),
            "repeat": pick(d.get("repeat"), REPEAT, ""), "until": day(d["until"]) if d.get("until") else "",
            "remind": pick(d.get("remind"), REMIND, -1)}


def task(d):
    title = text(d.get("title"), 200)
    if not title:
        raise MailError("Başlık yaz.")
    pct = d.get("percent") if type(d.get("percent")) is int and 0 <= d["percent"] <= 100 else 0
    done = d.get("done") is True
    return {"title": title, "notes": multi(d.get("notes"), 5000), "due": day(d["due"]) if d.get("due") else "",
            "priority": pick(d.get("priority"), ("low", "normal", "high"), "normal"), "done": done,
            "percent": 100 if done else pct}


def note(d):
    x = {"title": text(d.get("title"), 200), "text": multi(d.get("text"), 20000),
         "color": pick(d.get("color"), NOTE_COLORS, "yellow")}
    if not x["title"] and not x["text"]:
        raise MailError("Boş not kaydedilemez.")
    return x


def normalize(kind, d):
    if kind not in KINDS:
        raise MailError("Geçersiz istek.")
    return {"event": event, "task": task, "note": note}[kind](d)


def contact(d):
    return {k: (multi if k in ("notes", "address") else text)(d.get(k), n) for k, n in CONTACT.items()}


# ---------------- dışa aktarma ----------------

def esc(v):
    return str(v).replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def fold(lines):
    """RFC 5545/6350: satır en fazla 75 sekizli; çok baytlı harf bölünmez."""
    out = []
    for ln in lines:
        cur, size = "", 0
        for ch in ln:
            n = len(ch.encode())
            if size + n > 74:
                out.append(cur)
                cur, size = " ", 1
            cur += ch
            size += n
        out.append(cur)
    return "\r\n".join(out) + "\r\n"


def to_ics(items):
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Hostpanel//Webmail//TR"]
    for i in items:
        c = lambda v: re.sub(r"[-:]", "", v)  # noqa: E731
        out += ["BEGIN:VEVENT", f"UID:hp-{i['id']}@hostpanel", f"DTSTAMP:{now}"]
        if i["allday"]:
            end = (datetime.strptime(i["end"], "%Y-%m-%d") + timedelta(days=1)).strftime("%Y%m%d")
            out += [f"DTSTART;VALUE=DATE:{c(i['start'])}", f"DTEND;VALUE=DATE:{end}"]
        else:
            out += [f"DTSTART:{c(i['start'])}00", f"DTEND:{c(i['end'])}00"]
        out.append(f"SUMMARY:{esc(i['title'])}")
        for k, n in (("location", "LOCATION"), ("notes", "DESCRIPTION")):
            if i[k]:
                out.append(f"{n}:{esc(i[k])}")
        if i["repeat"]:
            u = f";UNTIL={c(i['until'])}" + ("" if i["allday"] else "T235959") if i["until"] else ""
            out.append(f"RRULE:FREQ={i['repeat'].upper()}{u}")
        if i["remind"] >= 0:
            out += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{esc(i['title'])}", f"TRIGGER:-PT{i['remind']}M", "END:VALARM"]
        out.append("END:VEVENT")
    return fold(out + ["END:VCALENDAR"])


def to_vcf(people):
    out = []
    for p in people:
        name = p["name"] or p["email"]
        out += ["BEGIN:VCARD", "VERSION:3.0", f"FN:{esc(name)}", f"N:;{esc(name)};;;", f"EMAIL;TYPE=INTERNET:{esc(p['email'])}"]
        for k, n in (("phone", "TEL"), ("company", "ORG"), ("title", "TITLE"), ("notes", "NOTE")):
            if p.get(k):
                out.append(f"{n}:{esc(p[k])}")
        if p.get("address"):
            out.append(f"ADR:;;{esc(p['address'])};;;;")
        out.append("END:VCARD")
    return fold(out)


# ---------------- içe aktarma ----------------

def unesc(v):
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) in "nN" else m.group(1), v)


def props(src):
    """(ad, parametreler, değer) satırları; katlanmış satırlar birleştirilir."""
    for ln in re.sub(r"\r?\n[ \t]", "", src).splitlines():
        m = re.match(r'(?:[\w-]+\.)?([\w-]+)((?:;[^:";]*(?:"[^"]*")?[^:";]*)*):(.*)$', ln)
        if m:
            yield m.group(1).upper(), m.group(2).upper(), m.group(3)


def ics_time(params, v, tzname, home=None):
    """(tüm gün mü, datetime): bölgeli ve UTC saatler kullanıcının bölgesine (seçilmemişse sunucununkine) çevrilir."""
    v = v.strip()
    if re.fullmatch(r"\d{8}", v):
        return True, datetime.strptime(v, "%Y%m%d")
    m = re.fullmatch(r"(\d{8}T\d{4})(?:\d\d)?(Z?)", v)
    if not m:
        raise ValueError(v)
    t = datetime.strptime(m.group(1), "%Y%m%dT%H%M")
    if m.group(2):
        t = t.replace(tzinfo=timezone.utc).astimezone(home).replace(tzinfo=None)
    elif tzname:
        try:
            t = t.replace(tzinfo=ZoneInfo(tzname)).astimezone(home).replace(tzinfo=None)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            pass
    return False, t


def from_ics(src, home=None):
    """(etkinlikler, atlanan sayısı, yinelemesi sadeleştirilen sayısı)"""
    out, cur, depth, bad, simple = [], None, 0, 0, 0
    raw_tz = {}
    for ln in re.sub(r"\r?\n[ \t]", "", src).splitlines():
        m = re.match(r'(DTSTART|DTEND)[^:]*;TZID="?([^":;]+)', ln, re.I)
        if m:
            raw_tz[ln.partition(":")[2].strip() + m.group(1).upper()] = m.group(2)
    for name, params, v in props(src):
        if name == "BEGIN":
            if v.strip().upper() == "VEVENT":
                cur, depth = {}, 0
            elif cur is not None:
                depth += 1
        elif name == "END" and cur is not None:
            if v.strip().upper() != "VEVENT":
                depth -= 1
                continue
            try:
                allday, a = ics_time(*cur["DTSTART"], raw_tz.get(cur["DTSTART"][1].strip() + "DTSTART"), home)
                if "DTEND" in cur:
                    b = ics_time(*cur["DTEND"], raw_tz.get(cur["DTEND"][1].strip() + "DTEND"), home)[1]
                    b = b - timedelta(days=1) if allday else b
                else:
                    b = a if allday else a + timedelta(hours=1)
                fmt = "%Y-%m-%d" if allday else "%Y-%m-%dT%H:%M"
                e = {"title": unesc(cur.get("SUMMARY", ("", ""))[1]) or "(başlıksız)", "allday": allday, "start": a.strftime(fmt),
                     "end": max(a, b).strftime(fmt), "location": unesc(cur.get("LOCATION", ("", ""))[1]),
                     "notes": unesc(cur.get("DESCRIPTION", ("", ""))[1])}
                r = dict(x.split("=", 1) for x in cur.get("RRULE", ("", ""))[1].upper().split(";") if "=" in x)
                if r:
                    if r.get("FREQ", "").lower() in REPEAT and r.get("INTERVAL", "1") == "1" and "COUNT" not in r \
                            and not [k for k in r if k.startswith("BY")]:
                        e["repeat"] = r["FREQ"].lower()
                        if re.match(r"\d{8}", r.get("UNTIL", "")):
                            e["until"] = datetime.strptime(r["UNTIL"][:8], "%Y%m%d").strftime("%Y-%m-%d")
                    else:
                        simple += 1
                out.append(event(e))
            except (KeyError, ValueError, OverflowError, MailError):
                bad += 1
            cur = None
        elif cur is not None and depth == 0:
            cur.setdefault(name, (params, v))
    return out, bad, simple


HEAD = {"email": ("email", "e-mail", "e-posta", "eposta", "mail"), "phone": ("phone", "telefon", "mobile", "cep"),
        "company": ("company", "organization", "şirket", "firma"), "title": ("job title", "title", "unvan", "meslek"),
        "notes": ("notes", "notlar", "not"), "address": ("address", "adres")}


def from_people(src):
    """vCard ya da başlık satırlı CSV -> kişi listesi"""
    out = []
    if re.search(r"^BEGIN:VCARD", src, re.I | re.M):
        cur = {}
        for name, _, raw in props(src):
            v = unesc(raw).strip()
            parts = ", ".join(x for x in (unesc(x).strip() for x in re.split(r"(?<!\\);", raw)) if x)
            if name == "BEGIN":
                cur = {}
            elif name == "END":
                out.append(cur)
            elif name in ("EMAIL", "FN", "TEL", "TITLE", "NOTE"):
                cur.setdefault({"EMAIL": "email", "FN": "name", "TEL": "phone", "TITLE": "title", "NOTE": "notes"}[name], v)
            elif name == "ORG":
                cur.setdefault("company", parts)
            elif name == "ADR":
                cur.setdefault("address", parts)
        return out
    first = src.lstrip("\ufeff").split("\n", 1)[0]
    rows = csv.DictReader(io.StringIO(src.lstrip("\ufeff")), delimiter=";" if first.count(";") > first.count(",") else ",")
    try:
        for r in rows:
            low = {str(k).strip().lower(): str(v or "").strip() for k, v in r.items() if k and isinstance(v, (str, type(None)))}
            p = {"name": low.get("name") or low.get("ad soyad") or low.get("display name") or " ".join(
                x for x in (low.get("first name") or low.get("ad"), low.get("last name") or low.get("soyad")) if x)}
            for k, names in HEAD.items():
                p[k] = next((v for n in names for h, v in low.items() if v and (h == n or h.startswith(n + " ") and "type" not in h
                                                                                and "label" not in h)), "")
            out.append(p)
    except csv.Error:
        raise MailError("Dosya okunamadı.")
    return out
