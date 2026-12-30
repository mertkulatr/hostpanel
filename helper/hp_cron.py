"""Site başına zamanlanmış görevler (site kullanıcısının crontab'ı)."""
import re
import secrets

from hp_core import HelperError, check_domain, load, must, save

FIELD = re.compile(r"[0-9*/,\-]{1,40}|[A-Za-z]{3}(-[A-Za-z]{3})?")
SPECIAL = {"@hourly", "@daily", "@weekly", "@monthly", "@yearly", "@reboot"}


def check_schedule(s):
    if not isinstance(s, str):
        raise HelperError("gecersiz zamanlama")
    s = " ".join(s.split())
    if s in SPECIAL:
        return s
    parts = s.split(" ")
    if len(parts) != 5 or not all(FIELD.fullmatch(x) for x in parts):
        raise HelperError(f"gecersiz zamanlama: {s!r} (orn. '*/5 * * * *' veya @daily)")
    return s


def check_command(c):
    if not isinstance(c, str) or not c.strip() or len(c) > 1000 or any(ch in c for ch in "\r\n\x00"):
        raise HelperError("komut tek satir ve en fazla 1000 karakter olmali")
    return c.strip()


def render(st):
    lines = ["# hostpanel tarafindan yonetilir - elle duzenleme",
             'MAILTO=""', "SHELL=/bin/sh", f"HOME=/var/www/{st['domain']}",
             "PATH=/usr/local/bin:/usr/bin:/bin", ""]
    for j in ([] if st.get("suspended") else st["cron"]):   # askıdaki sitenin görevleri de durur, askı kalkınca geri gelir
        line = f"{j['schedule']} {j['command']}"
        lines.append(line if j.get("enabled", True) else "#DISABLED " + line)
    return "\n".join(lines) + "\n"


def install(st):
    must(["crontab", "-u", st["user"], "-"], "crontab yazilamadi", input=render(st))


def a_cron_list(p):
    st = load(check_domain(p.get("domain")))
    return st["cron"]


def a_cron_add(p):
    st = load(check_domain(p.get("domain")))
    if len(st["cron"]) >= 50:
        raise HelperError("en fazla 50 gorev")
    job = {"id": secrets.token_hex(4), "schedule": check_schedule(p.get("schedule")),
           "command": check_command(p.get("command")), "enabled": True,
           "note": str(p.get("note", ""))[:100]}
    st["cron"].append(job)
    install(st)
    save(st)
    return job


def _find(st, jid):
    for j in st["cron"]:
        if j["id"] == jid:
            return j
    raise HelperError("gorev bulunamadi")


def a_cron_toggle(p):
    st = load(check_domain(p.get("domain")))
    j = _find(st, p.get("id"))
    j["enabled"] = not j.get("enabled", True)
    install(st)
    save(st)
    return j


def a_cron_delete(p):
    st = load(check_domain(p.get("domain")))
    _find(st, p.get("id"))
    st["cron"] = [j for j in st["cron"] if j["id"] != p.get("id")]
    install(st)
    save(st)
    return {"deleted": p.get("id")}


ACTIONS = {
    "cron_list": (a_cron_list, "free"),
    "cron_add": (a_cron_add, "lock"),
    "cron_toggle": (a_cron_toggle, "lock"),
    "cron_delete": (a_cron_delete, "lock"),
}
