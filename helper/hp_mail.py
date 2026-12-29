"""E-posta: seçilen sisteme (kendi sistemimiz veya mailcow) yönlendiren ortak arayüz ve kurulumları."""
import json
import os
import threading
import time
import traceback
from pathlib import Path

import hp_cowimport
import hp_mailcow as cow
import hp_mailguard as guard
import hp_mailown as own
import hp_mailsec as sec
from hp_core import (
    MAILCOW_CONF, STATE_ROOT, HelperError, atomic, check_bool, start_job,
)

CONF_DIR = Path(os.environ.get("HP_CONF_DIR", str(STATE_ROOT)))
CHOICE = CONF_DIR / "mail-backend.json"
_INSTALL = threading.Lock()


def backend():
    """'own' | 'mailcow' | '' (henüz seçilmedi). Seçim yoksa kurulu mailcow kendiliğinden tanınır."""
    try:
        b = json.loads(CHOICE.read_text()).get("backend", "")
    except (OSError, ValueError):
        b = None
    if b in ("own", "mailcow", ""):
        return b  # "" bilerek durdurulmuş demektir
    return "mailcow" if MAILCOW_CONF.exists() else ""


def choose(b):
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    atomic(CHOICE, json.dumps({"backend": b, "ts": int(time.time())}), 0o600)


def mod():
    b = backend()
    if not b:
        raise HelperError("e-posta sistemi kurulu degil")
    return own if b == "own" else cow


def need_own():
    if backend() != "own":
        raise HelperError("bu ozellik yalnizca kendi e-posta sistemimizde var")
    return own


def route(name):
    return lambda p: getattr(mod(), name)(p)


def only_own(name):
    return lambda p: getattr(need_own(), name)(p)


def a_mail_status(p):
    b = backend()
    if not b:
        return {"backend": "", "installed": False, "configured": False, "hostname": "", "webmail": ""}
    st = mod().status(p)
    st["backend"] = b
    return st


# ---------------- seçim ekranı ----------------

def a_mail_options(p):
    with open("/proc/meminfo") as f:
        mem = {k: int(v.split()[0]) * 1024 for k, v in (x.split(":", 1) for x in f)}
    st = os.statvfs("/opt")
    return {"backend": backend(), "suggest": cow.hostname() if MAILCOW_CONF.exists() else own.suggest_host(), "busy": own.busy_ports(),
            "ram": mem.get("MemTotal", 0), "ram_free": mem.get("MemAvailable", 0),
            "disk_free": st.f_bavail * st.f_frsize, "cow_ram": cow.MIN_RAM, "cow_disk": cow.MIN_DISK,
            "own_data": bool(own.load()["domains"]), "cow_present": MAILCOW_CONF.exists(), "cow_done": own.load().get("cow")}


def _guarded(kind, title, fn, *args):
    """Aynı anda tek kurulum / kaldırma işi."""
    if not _INSTALL.acquire(blocking=False):
        raise HelperError("zaten calisan bir e-posta kurulum isi var")

    def job(j):
        try:
            return fn(j, *args)
        finally:
            _INSTALL.release()
    try:
        return start_job(kind, title, job)
    except BaseException:
        _INSTALL.release()
        raise


def _live():
    if not own.LIVE:
        raise HelperError("test ortaminda kurulum yapilmaz")


def a_own_install(p):
    host = own.check_host(p.get("host"))
    if backend() == "mailcow":
        raise HelperError("mailcow kurulu; iki sistem ayni portlari kullandigi icin birlikte calisamaz")
    move = check_bool(p.get("move", False), "tasima")
    if move and not hp_cowimport.present():
        raise HelperError("bu sunucuda mailcow yok")
    _live()

    def job(j):
        # Hesaplar okunamazsa kurulum hiç başlamaz; servisler açıldığında kutular hazır olur
        db, got = hp_cowimport.read(j) if move else None, []
        res = own.install_job(j, host, (lambda s: got.append(hp_cowimport.accounts(j, s, db))) if move else None)
        choose("own")
        if move:
            j.log("İletiler taşınıyor; bu sırada kutular açık, yeni posta gelebilir...")
            res.update(hp_cowimport.messages(j, db, *got[0]))
        return res
    return _guarded("mail", f"E-posta sistemi kurulumu: {host}", job)


def a_cow_import(p):
    need_own()
    if not hp_cowimport.present():
        raise HelperError("bu sunucuda mailcow yok")
    return _guarded("mail", "mailcow kutularını taşıma", hp_cowimport.import_job)


def a_own_disable(p):
    if check_bool(p.get("confirm"), "onay") is not True:
        raise HelperError("onay gerekli")
    need_own()
    _live()

    def job(j):
        res = own.disable_job(j)
        choose("")
        return res
    return _guarded("mail", "E-posta sistemini durdurma", job)


def a_own_ssl(p):
    need_own()
    _live()
    return _guarded("mail", "E-posta sunucusu SSL sertifikası", own.ssl_job)


def a_cow_install(p):
    if backend() == "own":
        raise HelperError("kendi e-posta sistemimiz etkin; once onu durdur (kutular silinmez)")
    if backend() == "mailcow":
        raise HelperError("mailcow zaten kurulu")
    present = MAILCOW_CONF.exists()
    host = cow.hostname() if present else own.check_host(p.get("host"))
    _live()
    if not present:
        cow.check_requirements()

    def job(j):
        res = cow.enable_job(j) if present else cow.install_job(j, host)
        choose("mailcow")
        return res
    return _guarded("mail", f"mailcow kurulumu: {host}", job)


def a_cow_disable(p):
    if check_bool(p.get("confirm"), "onay") is not True:
        raise HelperError("onay gerekli")
    if backend() != "mailcow":
        raise HelperError("mailcow etkin degil")
    _live()

    def job(j):
        res = cow.disable_job(j)
        choose("")
        return res
    return _guarded("mail", "mailcow durdurma", job)


def a_mail_setup(p):
    if backend() == "own":
        raise HelperError("yalnizca mailcow icin")
    return cow.a_mail_setup(p)


# ---------------- arka plan ----------------

def watch_loop():
    time.sleep(120)
    while True:
        try:
            if backend() == "own":
                own.watch()
                sec.watch()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(300)


def nightly_backup(job, out_root):
    if own.load()["domains"]:
        return own.backup(job, out_root)
    return None


ACTIONS = {
    "mail_status": (a_mail_status, "free"),
    "mail_options": (a_mail_options, "free"),
    "mail_own_install": (a_own_install, "free"),
    "mail_own_disable": (a_own_disable, "free"),
    "mail_own_ssl": (a_own_ssl, "free"),
    "mail_cow_install": (a_cow_install, "free"),
    "mail_cow_disable": (a_cow_disable, "free"),
    "mail_cow_import": (a_cow_import, "free"),
    "mail_setup": (a_mail_setup, "free"),
    "mail_usage": (lambda p: need_own().usage(only=own.check_domain(p["domain"]) if p.get("domain") else None), "free"),
    "mail_limits_set": (only_own("limits_set"), "free"),
    "mail_log": (only_own("log"), "free"),
    "mail_queue": (only_own("queue"), "free"),
    "mail_queue_action": (only_own("queue_action"), "free"),
    "mail_hold": (lambda p: need_own() and guard.hold_action(p), "free"),
    "mail_support": (lambda p: need_own() and guard.support_open(p), "free"),
}
for _a, _fn in {"mail_domains": "domains", "mail_domain_add": "domain_add", "mail_domain_edit": "domain_edit",
                "mail_domain_delete": "domain_delete", "mail_mailboxes": "mailboxes",
                "mail_mailbox_add": "mailbox_add", "mail_mailbox_edit": "mailbox_edit",
                "mail_mailbox_delete": "mailbox_delete", "mail_aliases": "aliases", "mail_alias_add": "alias_add",
                "mail_alias_delete": "alias_delete", "mail_dns": "dns", "mail_dkim_generate": "dkim_generate"}.items():
    ACTIONS[_a] = (route(_fn), "free")
